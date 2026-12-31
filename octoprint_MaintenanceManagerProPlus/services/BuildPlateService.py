"""Build plates: reads which plate a print asks for and checks it against the bed.

The plate comes from the print file (utils/slicerplate.py). Files that OctoPrint
streams itself are read here; the files of Bambu, Moonraker and SD card prints
reach this service through JobTravelService, which fetches them anyway. When the
file asks for another plate than the installed one, the browsers get a lasting
warning, or the plate is swapped for the print (setting buildPlateMode). When no
plate fits the file, there is nothing to swap and both modes warn.
"""

import json
import logging
import os
import threading

from octoprint_MaintenanceManagerProPlus.utils import buildplate, dbcopy, slicerplate
from octoprint_MaintenanceManagerProPlus.utils.buildplate import (
    KNOWN_BED_TYPES,
    MODE_OFF,
    MODE_SWAP,
    STATUS_MISMATCH,
    STATUS_UNKNOWN,
    cleanMode,
    installedPlates,
)
from octoprint_MaintenanceManagerProPlus.utils.parts import INSTALLED

STATE_FILE = "buildplate.json"
# OctoPrint's name for files on the printer.
STORAGE_PRINTER = "printer"
# Fields of a detection kept for the setup, the report and the warning.
INFO_FIELDS = ("bedType", "plateRef", "refSource", "slicer")


class BuildPlateService:
    """Track the installed build plate and warn when a print expects another one."""

    def __init__(self, plugin, partService, trackingService, folder, logger=None):
        self._plugin = plugin
        self._parts = partService
        self._tracking = trackingService
        self._path = os.path.join(folder, STATE_FILE)
        self._logger = logger or logging.getLogger(__name__)
        # Guards the state; never held while calling out.
        self._lock = threading.RLock()
        # lastDetected: what the last print asked for; mismatch: the open warning.
        self._state = {"lastDetected": None, "mismatch": None}
        # Start time (Unix) and file of the print being checked.
        self._jobStartedAt = None
        self._jobPath = None

    def initialize(self):
        """Load the stored build plate state from its JSON file."""
        try:
            with open(self._path, encoding="utf-8") as source:
                stored = json.load(source)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            self._logger.warning("Could not read the build plate state: %s", error)
            return
        if isinstance(stored, dict):
            with self._lock:
                for key in self._state:
                    if isinstance(stored.get(key), dict):
                        self._state[key] = stored[key]

    def mode(self):
        """Return the configured build plate mode."""
        return cleanMode(self._plugin._settings.get(["buildPlateMode"]))

    def usesSlicerType(self):
        """Whether the slicer's plate type counts; else only the user's mark."""
        value = self._plugin._settings.get_boolean(["buildPlateSlicerType"])
        return value is not False

    # ~~ prints

    def jobStarted(self, connection):
        """A print started; its file is read here when OctoPrint has it on disk."""
        start = self._tracking.jobStart()
        printJob = getattr(connection, "current_job", None)
        with self._lock:
            self._jobStartedAt = start[0].timestamp() if start else None
            self._jobPath = getattr(printJob, "path", None)
        if self.mode() == MODE_OFF or self._jobStartedAt is None:
            return
        if not self._readsLocally(connection, printJob):
            return
        path = getattr(printJob, "path_on_disk", None)
        if not path:
            try:
                path = self._plugin._file_manager.path_on_disk(
                    getattr(printJob, "storage", None), self._jobPath
                )
            except Exception:
                self._logger.debug("No local file for the print", exc_info=True)
                return
        threading.Thread(
            target=self._readFile,
            args=(path, self._jobStartedAt),
            name="MMPP build plate",
            daemon=True,
        ).start()

    @staticmethod
    def _readsLocally(connection, printJob):
        # Bambu, Moonraker and SD card prints come through JobTravelService.
        from octoprint_MaintenanceManagerProPlus.services.JobTravelService import (
            _jobKind,
        )

        if printJob is None or _jobKind(connection) is not None:
            return False
        return getattr(printJob, "storage", None) != STORAGE_PRINTER

    def _readFile(self, path, startedAt):
        try:
            info = slicerplate.readPlateInfo(path)
        except Exception:
            self._logger.exception("Could not read the build plate from %s", path)
            return
        self.plateInfo(info, startedAt)

    def noteFile(self, path):
        """The G-code of the running print, fetched elsewhere (JobTravelService)."""
        if self.mode() == MODE_OFF:
            return
        try:
            info = slicerplate.readPlateInfo(path)
        except Exception:
            self._logger.exception("Could not read the build plate of the print")
            return
        self.plateInfo(info)

    def plateInfo(self, info, startedAt=None):
        """What the print file asks for (slicerplate.readPlateInfo); startedAt names
        the print it belongs to, None the running one."""
        start = self._tracking.jobStart()
        with self._lock:
            current = self._jobStartedAt
            path = self._jobPath
        if start is None or current is None:
            return
        if startedAt is not None and startedAt != current:
            return
        if self.mode() == MODE_OFF:
            return
        info = dict(info or {})
        if not self.usesSlicerType():
            info["bedType"] = None
        try:
            self._check(info, current, start[1], path)
        except Exception:
            self._logger.exception("Checking the build plate failed")

    def _check(self, info, startedAt, baseline, path):
        parts = self._parts.records()
        result = buildplate.match(info, parts)
        detected = {
            **{key: info.get(key) for key in INFO_FIELDS},
            **result,
            "startedAt": startedAt,
            "path": path,
        }
        mode = self.mode()
        self._logger.info(
            "Build plate of %s: plate type %s, mark %s -> %s%s",
            path,
            info.get("bedType"),
            info.get("plateRef"),
            result["status"],
            " #%s" % result["partId"] if result["partId"] else "",
        )
        if result["conflict"]:
            self._logger.info(
                "The mark %r names another plate than the slicer's plate type %r; "
                "the plate type wins",
                info.get("plateRef"),
                info.get("bedType"),
            )
        mismatch = None
        swapped = None
        if result["status"] == STATUS_MISMATCH:
            if mode == MODE_SWAP:
                swapped = self._swap(result["partId"], baseline, startedAt)
            if swapped is None:
                mismatch = self._mismatch(detected, parts)
        elif result["status"] == STATUS_UNKNOWN:
            mismatch = self._mismatch(detected, parts)
        with self._lock:
            self._state["lastDetected"] = detected
            self._state["mismatch"] = mismatch
        self._save()
        self._push(swapped=swapped)

    def _swap(self, partId, baseline, startedAt):
        """Swaps the plate for the print; the swap, or None when it failed."""
        try:
            out = self._parts.swapPlate(partId, baseline, startedAt)
        except Exception as error:
            self._logger.warning("Could not swap the build plate: %s", error)
            return None
        part = self._parts.get(partId) or {}
        return {
            "in": {"id": partId, "name": part.get("name")},
            "out": [{"id": item["id"], "name": item["name"]} for item in out],
        }

    @staticmethod
    def _mismatch(detected, parts):
        """The open warning; expected is None when no plate fits the file."""
        expected = None
        if detected["partId"] is not None:
            byId = {part["id"]: part for part in parts}
            part = byId.get(detected["partId"]) or {}
            expected = {"id": detected["partId"], "name": part.get("name")}
        return {
            **detected,
            "expected": expected,
            "installed": [
                {"id": part["id"], "name": part["name"]}
                for part in installedPlates(parts)
            ],
        }

    # ~~ changes

    def partsChanged(self):
        """Drops the warning once the plate it asks for is installed. When no plate
        fitted, the parts are compared again: one may have the plate type now."""
        with self._lock:
            mismatch = self._state["mismatch"]
        if mismatch is None:
            return
        changed = None
        if mismatch["expected"] is None:
            # Without the database there are no parts to compare with yet.
            if not self._parts.loaded:
                return
            parts = self._parts.records()
            result = buildplate.match(mismatch, parts)
            if result["status"] == STATUS_UNKNOWN:
                return
            if result["status"] == STATUS_MISMATCH:
                changed = self._mismatch({**mismatch, **result}, parts)
        else:
            part = self._parts.get(mismatch["expected"]["id"])
            # A deleted plate cannot be installed any more.
            if part is not None and part["status"] != INSTALLED:
                return
        with self._lock:
            if self._state["mismatch"] is not mismatch:
                return
            self._state["mismatch"] = changed
        self._save()
        self._push()

    def dismiss(self):
        """Closes the warning; False when there is none."""
        with self._lock:
            if self._state["mismatch"] is None:
                return False
            self._state["mismatch"] = None
        self._logger.info("Build plate warning dismissed")
        self._save()
        self._push()
        return True

    def remap(self, maps):
        """The parts got other numbers with an import: maps as from
        utils/dbcopy.copyInstance(). A warning for a plate that is gone is dropped."""
        with self._lock:
            state = dbcopy.remapBuildPlate(self._state, maps)
            expected = (state["mismatch"] or {}).get("expected")
            if expected is not None and expected["id"] is None:
                state["mismatch"] = None
            self._state = state
        self._save()

    # ~~ reading

    def payload(self):
        """For the browsers: mode, plates at the bed, last detection, open warning."""
        with self._lock:
            lastDetected = self._state["lastDetected"]
            mismatch = self._state["mismatch"]
        return {
            "mode": self.mode(),
            "slicerType": self.usesSlicerType(),
            "installed": [
                {"id": part["id"], "name": part["name"], "bedTypes": part["bedTypes"]}
                for part in installedPlates(self._parts.records())
            ],
            "lastDetected": lastDetected,
            "mismatch": mismatch,
            "knownBedTypes": list(KNOWN_BED_TYPES),
        }

    def reportFor(self, job):
        """The plate a finished print asked for, for its maintenance report."""
        startedAt = (job or {}).get("startedAt")
        with self._lock:
            detected = self._state["lastDetected"]
        if detected is None or startedAt is None:
            return None
        if detected.get("startedAt") != startedAt.timestamp():
            return None
        return {
            **{key: detected.get(key) for key in INFO_FIELDS},
            "status": detected.get("status"),
            "partId": detected.get("partId"),
        }

    # ~~ helpers

    def _save(self):
        with self._lock:
            state = dict(self._state)
        temporary = self._path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(temporary, "w", encoding="utf-8") as out:
                json.dump(state, out, separators=(",", ":"))
            os.replace(temporary, self._path)
        except OSError as error:
            self._logger.warning("Could not save the build plate state: %s", error)

    def _push(self, swapped=None):
        message = {"buildPlate": self.payload()}
        if swapped is not None:
            message["buildPlateSwapped"] = swapped
        try:
            self._plugin._plugin_manager.send_plugin_message(
                self._plugin._identifier, message
            )
        except Exception:
            self._logger.exception("Sending the build plate to the browsers failed")
