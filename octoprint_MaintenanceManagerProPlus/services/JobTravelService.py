"""Counts axis and extruder travel of prints whose G-code OctoPrint does not send.

Bambu and Moonraker pass on no G-code, so the job's file is fetched and followed up
to the point the printer has reached: Klipper's byte position, Bambu's layer. A
serial printer printing from its SD card reports its byte position too; its file
cannot be fetched, so the support points kept from the upload stand in for it. The
fan commands of such a file go to FanService, as OctoPrint does not send them.
Moves sent by hand (jog, terminal) are not counted on Bambu and Moonraker. The tool
changes in the file are left out where the printer counts them itself, see
ToolChangeService.
"""

import logging
import os
import shutil
import threading
import time

from octoprint.util import RepeatedTimer

from octoprint_MaintenanceManagerProPlus.utils import (
    gcodefile,
    moonraker,
    printerfiles,
    sdprint,
)
from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer
from octoprint_MaintenanceManagerProPlus.utils.printersetup import (
    CONNECTOR_BAMBU,
    CONNECTOR_MOONRAKER,
    CONNECTOR_SERIAL,
)

CONNECTORS = (CONNECTOR_BAMBU, CONNECTOR_MOONRAKER)
# A serial print from the printer's SD card.
SD_CARD = "sdcard"
# Jobs whose progress is a byte position in the file.
POSITION_KINDS = (CONNECTOR_MOONRAKER, SD_CARD)
# OctoPrint's name for files on the printer.
STORAGE_PRINTER = "printer"
# The Bambu connector's job before it knows the file.
UNKNOWN_PATH = "???"
# Progress fields: Klipper's byte position, Bambu's layer and percentage.
MARKS = ("position", "layer", "percent")


class _Job:
    def __init__(self, connection, connector, number):
        # Names the job's files, so a job still fetching never meets the next one's.
        self.number = number
        self.connection = connection
        # The connector, or SD_CARD.
        self.connector = connector
        # The print's file as it was started, on an SD card with its size there.
        self.path = None
        self.size = None
        # Paths at which the printer has no such file.
        self.refused = set()
        # The progress reached; it never goes back within a job.
        self.marks = dict.fromkeys(MARKS, 0)
        # Values read at the start that may belong to the print before; they
        # count only once the printer reports something else.
        self.stale = {}
        # Marks of a print found running: followed from there, without counting.
        self.skip = None
        self.cursor = None
        # Fans the file on the SD card switched: id -> speed.
        self.fans = {}
        self.layers = None
        self.failed = False
        # "done" counts the whole file, "stopped" up to the last position.
        self.ending = None


class JobTravelService:
    """Count the travel of prints on Bambu and Moonraker printers from their files."""

    # Seconds between two reads of the print's progress.
    POLL_INTERVAL = 5.0
    # Fetching the file: tries and the wait between them, in seconds.
    FETCH_ATTEMPTS = 24
    FETCH_DELAY = 5.0
    # Seconds after the start before a Bambu printer is asked for the file. Its connector
    # reads files at the start itself, on the thread that keeps the connection alive, and
    # the printer serves hardly more than one transfer at a time.
    BAMBU_START_DELAY = 15.0
    # Waiting for the analysis of an SD upload: tries, FETCH_DELAY apart.
    ANALYSIS_ATTEMPTS = 120
    MOONRAKER_TIMEOUT = 4.0
    # A Moonraker print printing longer than this (s) when seen first was running.
    RUNNING_SECONDS = 60.0
    # A Bambu print past this layer, seen this soon (s) after connecting, was running.
    RUNNING_LAYER = 1
    CONNECT_GRACE = 60.0

    def __init__(
        self,
        plugin,
        trackingService,
        folder,
        logger=None,
        clock=None,
        sdUploads=None,
        buildPlates=None,
        fans=None,
        toolChanges=None,
    ):
        self._plugin = plugin
        # BuildPlateService: reads the plate the print asks for from the same file.
        self._buildPlates = buildPlates
        self._trackingService = trackingService
        # SdUploadService: the support points of files uploaded to an SD card.
        self._sdUploads = sdUploads
        # FanService: takes the fan commands of SD card prints.
        self._fans = fans
        # ToolChangeService: whether the printer counts its tool changes itself.
        self._toolChanges = toolChanges
        self._folder = folder
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock or time.monotonic
        self._sleep = time.sleep
        # Guards the job; held while the file is followed.
        self._lock = threading.RLock()
        self._job = None
        self._timer = None
        self._jobs = 0
        self._connectedAt = self._clock()

    def start(self):
        """Clear the working folder and start polling the print progress."""
        self._clearFolder()
        self._timer = RepeatedTimer(self.POLL_INTERVAL, self.poll, daemon=True)
        self._timer.start()

    def shutdown(self):
        """Stop polling and book the travel the running print reached so far."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        # What the printer reached so far still counts.
        self.jobStopped()

    # ~~ events

    def connected(self):
        """Note the time of a new printer connection."""
        self._connectedAt = self._clock()

    def jobStarted(self, path=None):
        """A print of the file at path started; on Bambu and Moonraker it is fetched and
        followed, from a serial printer's SD card its upload's support points."""
        connection = self._connection()
        connector = _jobKind(connection)
        if connector is None:
            return
        self._jobs += 1
        job = _Job(connection, connector, self._jobs)
        job.path = path
        if connector == SD_CARD:
            printJob = getattr(connection, "current_job", None)
            job.path = getattr(printJob, "path", None)
            job.size = getattr(printJob, "size", None)
        marks = self._progress(job)
        if self._wasRunning(job, marks):
            job.skip = marks
            job.marks.update(marks)
        else:
            job.stale = marks
        with self._lock:
            previous = self._job
            self._job = job
            if previous is not None:
                self._close(previous)
        self._spawn(self._prepare, job)

    def isFollowing(self):
        """Whether a print is followed, or its file still fetched for that."""
        with self._lock:
            return self._job is not None

    # Both book at once, so the job counter ends with the print's travel.

    def jobDone(self):
        """A print finished; book its full travel."""
        self._end("done")

    def jobStopped(self):
        """A print failed, was cancelled or the printer went away."""
        self._end("stopped")

    def startOver(self, delete, load=False):
        """Has the counters start over, see TrackingService.startOver(); a print that has
        ended does not count any more, although its file may still be fetched."""
        # Held throughout, so no travel is booked in between.
        with self._lock:
            result = self._trackingService.startOver(delete, load)
            if self._job is not None:
                self._drop(self._job)
        return result

    # ~~ following

    def poll(self):
        """Follows the file to the printer's progress; runs on the timer."""
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            with self._lock:
                job = self._job
                if job is None:
                    return
                if job.ending is None:
                    self._update(job)
                if job.cursor is None:
                    if job.failed:
                        self._drop(job)
                    return
                self._follow(job)
                if job.ending is not None:
                    self._drop(job)
        except Exception:
            self._logger.exception("Counting the travel of the print failed")
            with self._lock:
                if self._job is not None:
                    self._drop(self._job)

    def _follow(self, job):
        # Called with _lock held.
        cursor = job.cursor
        if job.skip is not None:
            start = self._target(job, job.skip)
            cursor.skipTo(start)
            job.skip = None
            self._logger.info(
                "Print already running: travel counted from byte %d on", start
            )
        if job.ending == "done":
            cursor.advanceToEnd()
        else:
            cursor.advanceTo(self._target(job, job.marks))
        x, y, z, extrusion, toolChanges, filamentChanges, motors = cursor.take()
        if self._printerCountsChanges(job):
            toolChanges = ()
        if x or y or z or any(extrusion) or any(toolChanges) or filamentChanges or motors:
            self._trackingService.addTravel(
                x, y, z, extrusion, toolChanges, filamentChanges, motors
            )
        if job.connector == SD_CARD:
            self._followFans(job)

    def _printerCountsChanges(self, job):
        """Whether the job's printer counts its tool changes itself; its number has those
        in the file as well."""
        return self._toolChanges is not None and self._toolChanges.isCounting(
            job.connection
        )

    def _followFans(self, job):
        """Hands on the fan commands the printer has passed in the file on its card."""
        # Called with _lock held.
        if self._fans is None:
            return
        if job.ending == "stopped":
            # Cancelling stops the fans; a command read late must not start one again.
            speeds = {fanId: 0.0 for fanId, speed in job.fans.items() if speed}
        else:
            speeds = job.cursor.takeFans()
        if not speeds:
            return
        job.fans.update(speeds)
        try:
            self._fans.noteFans(speeds)
        except Exception:
            self._logger.exception("Counting the fans of the SD print failed")

    def _target(self, job, marks):
        """The byte offset the printer has reached."""
        if job.connector in POSITION_KINDS:
            return marks["position"]
        if job.layers:
            return gcodefile.layerOffset(job.layers, marks["layer"])
        return int(job.cursor.size * marks["percent"] / 100.0)

    # ~~ progress

    def _update(self, job):
        """Takes the printer's progress into the job's marks."""
        for key, value in self._progress(job).items():
            if key in job.stale:
                if value == job.stale[key]:
                    continue
                del job.stale[key]
            if value > job.marks[key]:
                job.marks[key] = value

    def _progress(self, job):
        """The progress the printer reports now; missing fields are left out."""
        marks = {}
        try:
            if job.connector in POSITION_KINDS:
                progress = getattr(job.connection, "job_progress", None)
                position = getattr(progress, "pos", None)
                if _isNumber(position):
                    marks["position"] = int(position)
                return marks
            client = getattr(job.connection, "_client", None)
            info = getattr(client, "active_job_info", None)
            layer = getattr(info, "current_layer", None)
            if _isNumber(layer):
                marks["layer"] = int(layer)
            percent = getattr(info, "print_percentage", None)
            if _isNumber(percent):
                marks["percent"] = float(min(max(percent, 0), 100))
        except Exception:
            self._logger.debug("Reading the print's progress failed", exc_info=True)
        return marks

    def _wasRunning(self, job, marks):
        """Whether the print ran before it was seen, e.g. across a restart."""
        if job.connector in POSITION_KINDS:
            progress = getattr(job.connection, "job_progress", None)
            elapsed = getattr(progress, "elapsed", None)
            return _isNumber(elapsed) and elapsed > self.RUNNING_SECONDS
        # Right after a new print the layer may still be the last one's.
        return (
            marks.get("layer", 0) > self.RUNNING_LAYER
            and self._clock() - self._connectedAt < self.CONNECT_GRACE
        )

    # ~~ fetching

    def _prepare(self, job):
        """Fetches the print's G-code and opens it; runs on its own thread."""
        if job.connector == SD_CARD:
            self._prepareSdCard(job)
            return
        try:
            path = self._fetch(job)
        except Exception:
            self._logger.exception("Fetching the print file failed")
            path = None
        if path is not None:
            self._notePlate(job, lambda plates: plates.noteFile(path))
        with self._lock:
            if self._job is not job:
                self._remove(path)
                return
            if path is None:
                job.failed = True
                self._logger.warning(
                    "Could not fetch the print file; axis and extruder travel of "
                    "this print are not counted"
                )
            else:
                job.cursor = gcodefile.GCodeCursor(path, self._odometer(job))
                if job.connector == CONNECTOR_BAMBU:
                    job.layers = gcodefile.layerOffsets(path)
                self._logger.info(
                    "Counting axis and extruder travel from the print file (%d bytes)",
                    job.cursor.size,
                )
        self.poll()

    def _prepareSdCard(self, job):
        """Takes the support points kept from the upload; runs on its own thread."""
        try:
            analysis = self._waitForAnalysis(job)
        except Exception:
            self._logger.exception("Reading the analysis of the SD file failed")
            analysis = None
        plate = (analysis or {}).get("plate")
        if isinstance(plate, dict):
            self._notePlate(job, lambda plates: plates.plateInfo(plate))
        with self._lock:
            if self._job is not job:
                return
            end = sdprint.lineEnd(analysis, job.size) if analysis else None
            if analysis is None:
                job.failed = True
                self._logger.info(
                    "The SD file %s was not uploaded through OctoPrint; axis and "
                    "extruder travel of this print are not counted",
                    job.path,
                )
            elif end is None:
                job.failed = True
                self._logger.warning(
                    "The SD file %s (%s bytes) is not the one uploaded through "
                    "OctoPrint; axis and extruder travel of this print are not counted",
                    job.path,
                    job.size,
                )
            else:
                job.cursor = sdprint.PointCursor(analysis, end)
                self._logger.info(
                    "Counting axis and extruder travel of the SD print %s from its "
                    "upload (%d support points)",
                    job.path,
                    len(analysis.get("points") or ()),
                )
                if not job.cursor.hasFans:
                    self._logger.info(
                        "The upload of %s was analysed without its fan commands; "
                        "upload it again to count the fan run time",
                        job.path,
                    )
        self.poll()

    def _notePlate(self, job, call):
        """Hands the print's file on to the build plate check, while it is the job."""
        plates = self._buildPlates
        if plates is None:
            return
        with self._lock:
            if self._job is not job:
                return
        try:
            call(plates)
        except Exception:
            self._logger.exception("Checking the build plate of the print failed")

    def _waitForAnalysis(self, job):
        """The analysis of the job's SD file; waits while its upload is analysed."""
        uploads = self._sdUploads
        if uploads is None or not job.path:
            return None
        for attempt in range(self.ANALYSIS_ATTEMPTS):
            with self._lock:
                if self._job is not job:
                    return None
            if attempt:
                self._sleep(self.FETCH_DELAY)
            analysis = uploads.lookup(job.path)
            if analysis is not None or not uploads.isPending(job.path):
                return analysis
        return None

    def _fetch(self, job):
        """The path of the job's G-code on disk, or None."""
        os.makedirs(self._folder, exist_ok=True)
        raw = os.path.join(self._folder, "job%d.download" % job.number)
        target = os.path.join(self._folder, "job%d.gcode" % job.number)
        if job.connector == CONNECTOR_BAMBU:
            self._sleep(self.BAMBU_START_DELAY)
        for attempt in range(self.FETCH_ATTEMPTS):
            # A print that ended meanwhile is still fetched, to count it.
            with self._lock:
                if self._job is not job:
                    return None
            if attempt:
                self._sleep(self.FETCH_DELAY)
            plate = self._download(job, raw)
            if plate is None:
                continue
            try:
                return gcodefile.extractGcode(raw, plate, target)
            finally:
                self._remove(raw)
        return None

    def _download(self, job, target):
        """Saves the job's file to target; returns its plate, or None to try again."""
        connection = job.connection
        if job.connector == CONNECTOR_MOONRAKER:
            # The file Klipper prints, so the byte positions match.
            status = moonraker.queryObjects(
                connection,
                {"print_stats": ["filename"]},
                timeout=self.MOONRAKER_TIMEOUT,
                logger=self._logger,
            )
            filename = ((status or {}).get("print_stats") or {}).get("filename")
            if not filename:
                return None
            if not moonraker.downloadFile(
                connection, filename, target, logger=self._logger
            ):
                return None
            return 1

        printJob = getattr(connection, "current_job", None)
        path = getattr(printJob, "path", None)
        if not path or path == UNKNOWN_PATH:
            return None
        plate = getattr(printJob, "plate", None) or 1
        storage = getattr(printJob, "storage", None)
        if storage == STORAGE_PRINTER:
            place = self._placeOnPrinter(job, path)
            if place is None:
                return None
            try:
                data = connection.download_printer_file(place)
            except Exception as error:
                self._logger.debug("Downloading %s failed: %s", place, error)
                if printerfiles.isRefused(error):
                    job.refused.add(place)
                return None
            if place != path:
                self._logger.info("The print file %s is %s on the printer", path, place)
            with open(target, "wb") as out:
                shutil.copyfileobj(data, out, gcodefile.COPY_CHUNK)
            return plate
        local = getattr(printJob, "path_on_disk", None)
        if not local:
            local = self._plugin._file_manager.path_on_disk(storage, path)
        shutil.copyfile(local, target)
        return plate

    def _placeOnPrinter(self, job, path):
        """Where the printer keeps the file the connector names, or None."""
        # The print may have been started from a folder the connector leaves out.
        place = job.path if printerfiles.isSameFile(path, job.path) else path
        if place in job.refused:
            place = printerfiles.find(job.connection, path, job.refused)
        return place

    def _odometer(self, job):
        """A fresh odometer with the printer's tool heads and motors; on Bambu T<n>
        always selects a filament slot, even on a printer with two nozzles."""
        tools, changer = self._trackingService.toolConfig()
        if job.connector == CONNECTOR_BAMBU:
            tools = 1
        return Odometer(
            tools=tools,
            filamentChanger=changer,
            kinematicsModel=self._trackingService.motorModel(),
        )

    # ~~ helpers

    def _end(self, ending):
        with self._lock:
            job = self._job
            if job is None or job.ending is not None:
                return
            # The last position before the printer forgets it.
            self._update(job)
            job.ending = ending
        # A file still being fetched is followed once it is there.
        self.poll()

    def _drop(self, job):
        # Called with _lock held.
        if self._job is job:
            self._job = None
        self._close(job)

    def _close(self, job):
        cursor = job.cursor
        job.cursor = None
        if cursor is not None:
            cursor.close()
            self._remove(cursor.path)

    def _remove(self, path):
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def _clearFolder(self):
        """Removes files left by a print that OctoPrint did not see end."""
        if os.path.isdir(self._folder):
            shutil.rmtree(self._folder, ignore_errors=True)

    def _spawn(self, target, *args):
        threading.Thread(
            target=target, args=args, name="MMPP job travel", daemon=True
        ).start()

    def _connection(self):
        printer = getattr(self._plugin, "_printer", None)
        return getattr(printer, "current_connection", None)


def _jobKind(connection):
    """The connector of a job followed here, SD_CARD, or None."""
    connector = getattr(connection, "connector", None)
    if connector in CONNECTORS:
        return connector
    if connector == CONNECTOR_SERIAL:
        printJob = getattr(connection, "current_job", None)
        if getattr(printJob, "storage", None) == STORAGE_PRINTER:
            return SD_CARD
    return None


def _isNumber(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)
