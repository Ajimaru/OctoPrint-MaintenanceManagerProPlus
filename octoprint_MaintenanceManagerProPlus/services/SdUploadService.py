"""Keeps the support points of G-code files uploaded to a serial printer's SD card.

The serial connector cannot read a file on the card back, so the upload is copied on
its way through OctoPrint (wrapUpload). FILE_ADDED tells where it went: a copy for the
card is analysed in the background (utils/sdprint.py), any other copy is dropped. The
result is kept per file on the card, across restarts.

OctoPrint fires FILE_ADDED when the transfer to the card starts, so the analysis may
still run when the print starts; isPending() tells that apart from an unknown file.
"""

import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
import threading
import time
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils import sdprint, slicerplate

STORAGE_PRINTER = "printer"


class TeeStream(io.RawIOBase):
    """Passes a stream on and writes a copy of everything read to copyFile.

    onEnd(complete) is called once: True when the source ran dry, False when the
    stream was closed before.
    """

    def __init__(self, source, copyFile, onEnd):
        super().__init__()
        self._source = source
        self._copyFile = copyFile
        self._onEnd = onEnd
        self._ended = False

    def readable(self):
        """Return True: the stream can be read."""
        return True

    def readinto(self, buffer):
        """Read into ``buffer`` and write a copy of the data to the copy file.

        Returns:
            The number of bytes read; 0 at the end of the source.
        """
        data = self._source.read(len(buffer))
        if not data:
            self._end(True)
            return 0
        buffer[: len(data)] = data
        self._copyFile.write(data)
        return len(data)

    def close(self):
        """Close the source and end the copy as incomplete, if not ended yet."""
        if not self.closed:
            try:
                self._source.close()
            except Exception:
                pass
            self._end(False)
        super().close()

    def _end(self, complete):
        if self._ended:
            return
        self._ended = True
        try:
            self._copyFile.close()
        finally:
            self._onEnd(complete)


class SdUploadService:
    """Analyse G-code files copied to the printer's SD card for travel counting."""

    # Analyses kept; the oldest go first.
    MAX_FILES = 100
    # How long a copy waits for the FILE_ADDED event that says where it went (s).
    PENDING_TIMEOUT = 600.0

    def __init__(self, trackingService, folder, logger=None, clock=None):
        self._trackingService = trackingService
        self._folder = folder
        self._copies = os.path.join(folder, "copies")
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock or time.time
        self._lock = threading.Lock()
        # Upload path (lower case) -> {"path", "copyPath", "complete", "startedAt"}.
        self._pending = {}
        # Files on the card (lower case) whose copy is analysed right now.
        self._analysing = set()
        # Files on the card (lower case) -> time their transfer failed.
        self._failed = {}

    def start(self):
        """Removes copies left by uploads OctoPrint did not see end."""
        shutil.rmtree(self._copies, ignore_errors=True)

    # ~~ upload

    def wrapUpload(self, path, fileObject):
        """Takes a copy of an upload; returns the file object to hand on."""
        self._dropStale()
        os.makedirs(self._copies, exist_ok=True)
        copyFile = tempfile.NamedTemporaryFile(
            dir=self._copies, prefix="upload-", suffix=".gcode", delete=False
        )
        key = _key(path)
        entry = {
            "path": path,
            "copyPath": copyFile.name,
            "complete": False,
            "startedAt": self._clock(),
        }
        with self._lock:
            replaced = self._pending.pop(key, None)
            self._pending[key] = entry
        if replaced is not None:
            self._removeCopy(replaced)

        diskPath = getattr(fileObject, "path", None)
        if diskPath and os.path.isfile(diskPath):
            # The storage moves the file away later, so it is copied now.
            try:
                with copyFile, open(diskPath, "rb") as source:
                    shutil.copyfileobj(source, copyFile)
                entry["complete"] = True
            except Exception:
                self._logger.exception("Could not copy the upload %s", path)
                self._forget(key, entry)
            return fileObject

        def onEnd(complete):
            if complete:
                entry["complete"] = True
            else:
                self._forget(key, entry)

        from octoprint.filemanager.util import StreamWrapper

        return StreamWrapper(
            fileObject.filename, TeeStream(fileObject.stream(), copyFile, onEnd)
        )

    def onFileAdded(self, storage, path):
        """Analyses the copy of a file that went to the card, drops any other."""
        if not path:
            return
        self._dropStale()
        with self._lock:
            entry = self._pending.pop(_key(path), None)
            if entry is None and storage == STORAGE_PRINTER:
                # The card may keep the file under a shorter name (8.3).
                entry = self._popNewestComplete()
            analyse = (
                entry is not None and storage == STORAGE_PRINTER and entry["complete"]
            )
            if analyse:
                self._analysing.add(_key(path))
        if entry is None:
            return
        if not analyse:
            self._removeCopy(entry)
            return
        self._spawn(self._analyse, path, entry)

    def onTransferFailed(self, path):
        """The file never got onto the card complete; its analysis is dropped."""
        if not path:
            return
        key = _key(path)
        with self._lock:
            self._failed[key] = self._clock()
        if self._delete(key):
            self._logger.info("Transfer of %s to the SD card failed", path)

    def onFileRemoved(self, storage, path):
        """Delete the stored analysis of a file removed from the printer."""
        if storage == STORAGE_PRINTER and path:
            self._delete(_key(path))

    # ~~ lookup

    def lookup(self, path):
        """The analysis of a file on the card, or None."""
        if not path:
            return None
        try:
            with open(self._storePath(_key(path)), encoding="utf-8") as source:
                stored = json.load(source)
        except FileNotFoundError:
            return None
        except Exception as error:
            self._logger.warning("Could not read the analysis of %s: %s", path, error)
            return None
        analysis = stored.get("analysis") if isinstance(stored, dict) else None
        return analysis if isinstance(analysis, dict) else None

    def isPending(self, path):
        """Whether the upload of this file is still copied or analysed."""
        if not path:
            return False
        key = _key(path)
        with self._lock:
            return key in self._analysing or key in self._pending

    # ~~ analysis

    def _analyse(self, path, entry):
        key = _key(path)
        try:
            tools, changer = self._trackingService.toolConfig()
            analysis = sdprint.analyse(
                entry["copyPath"],
                tools,
                changer,
                motorModel=self._trackingService.motorModel(),
                g90Extruder=self._trackingService.g90Extruder(),
            )
            # The card cannot hand the file back, so the plate is read now.
            try:
                analysis["plate"] = slicerplate.readPlateInfo(entry["copyPath"])
            except Exception:
                self._logger.exception("Could not read the build plate of %s", path)
        except Exception:
            self._logger.exception("Could not analyse the upload %s", path)
            with self._lock:
                self._analysing.discard(key)
            return
        finally:
            self._removeCopy(entry)

        try:
            with self._lock:
                failedAt = self._failed.pop(key, None)
            if failedAt is not None and failedAt >= entry["startedAt"]:
                self._logger.info("Transfer of %s to the SD card failed", path)
                return
            self._store(key, path, analysis)
        finally:
            # Cleared only once stored, so lookup() has it when isPending() is False.
            with self._lock:
                self._analysing.discard(key)
        self._logger.info(
            "Analysed the upload %s to the SD card: %d lines, %d support points",
            path,
            analysis["lines"],
            len(analysis["points"]),
        )

    def _store(self, key, path, analysis):
        os.makedirs(self._folder, exist_ok=True)
        target = self._storePath(key)
        temporary = target + ".tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as out:
                json.dump(
                    {
                        "path": path,
                        "analysedAt": datetime.now().isoformat(),
                        "analysis": analysis,
                    },
                    out,
                    separators=(",", ":"),
                )
            os.replace(temporary, target)
        except Exception as error:
            self._logger.warning("Could not save the analysis of %s: %s", path, error)
            return
        self._prune()

    def _prune(self):
        try:
            stored = [
                os.path.join(self._folder, name)
                for name in os.listdir(self._folder)
                if name.endswith(".json")
            ]
            stored.sort(key=os.path.getmtime)
        except OSError:
            return
        for path in stored[: max(0, len(stored) - self.MAX_FILES)]:
            self._removeFile(path)

    def _delete(self, key):
        path = self._storePath(key)
        if not os.path.exists(path):
            return False
        self._removeFile(path)
        return True

    def _storePath(self, key):
        name = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return os.path.join(self._folder, name + ".json")

    # ~~ pending copies

    def _forget(self, key, entry):
        with self._lock:
            if self._pending.get(key) is entry:
                del self._pending[key]
        self._removeCopy(entry)

    def _popNewestComplete(self):
        # Called with _lock held.
        complete = [
            (entry["startedAt"], key)
            for key, entry in self._pending.items()
            if entry["complete"]
        ]
        if not complete:
            return None
        return self._pending.pop(max(complete)[1])

    def _dropStale(self):
        threshold = self._clock() - self.PENDING_TIMEOUT
        with self._lock:
            stale = [
                self._pending.pop(key)
                for key in [
                    key
                    for key, entry in self._pending.items()
                    if entry["startedAt"] < threshold
                ]
            ]
            for key in [key for key, at in self._failed.items() if at < threshold]:
                del self._failed[key]
        for entry in stale:
            self._removeCopy(entry)

    def _removeCopy(self, entry):
        self._removeFile(entry["copyPath"])

    def _removeFile(self, path):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError as error:
            self._logger.warning("Could not remove %s: %s", path, error)

    def _spawn(self, target, *args):
        threading.Thread(
            target=target, args=args, name="MMPP SD upload", daemon=True
        ).start()


def _key(path):
    """Files on the card by name: without a leading slash, in lower case."""
    return path.strip().lstrip("/").lower()
