# coding=utf-8
from __future__ import absolute_import

import json
import logging
import os
import shutil
import threading
from datetime import datetime
from time import perf_counter as now

from octoprint.util import RepeatedTimer

from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer, Vector3D


class TrackingService:
    # Timer tick; it also drives the MQTT publishing.
    STORAGE_TIMER_INTERVAL = 1.0
    # Changed counters are written at most this often (seconds), state changes at once.
    SAVE_INTERVAL = 60.0
    # Default for the same rule on MQTT; the plugin sets publishInterval from its settings.
    PUBLISH_INTERVAL = 60.0

    STORAGE_FILENAME = "trackingValues.json"
    BACKUP_SUFFIX = ".bak"
    TEMP_SUFFIX = ".tmp"
    DAMAGED_SUFFIX = ".damaged-"

    TRACKING_STATE_STOPPED = "stopped"
    TRACKING_STATE_TRACKING = "tracking"
    TRACKING_STATE_PAUSE = "pause"

    def __init__(self, plugin_reference):
        self.currentTrackingState = self.TRACKING_STATE_STOPPED
        self.trackingStartedDateTime = None
        self.startTime = None
        self.odometer = None

        self.pluginDataFolder = None
        self.totalDuration = 0
        self.axisTraveling = None
        self.extrusionTraveling = None

        self._isInitiallized = False
        self._logger = logging.getLogger(__name__)
        # Guards the tracking state and the file against the timer thread.
        self._lock = threading.RLock()
        self._storageTimer = None
        self._lastSavedValues = None
        self._lastSaveTime = None

        self.publishInterval = self.PUBLISH_INTERVAL
        # Serialises publishing; never taken while _lock is held.
        self._publishLock = threading.Lock()
        self._lastPublishedValues = None
        self._lastPublishTime = None
        self._forcedPublishPending = False

        self.maintenance_manager = plugin_reference

    def initialize(self, pluginDataFolder, logger=None):
        if logger is not None:
            self._logger = logger
        self.pluginDataFolder = pluginDataFolder

        self._loadInitialValues()
        self.odometer = Odometer(
            totalAxisTraveling=self.axisTraveling,
            totalExtrusionTraveleing=self.extrusionTraveling,
        )
        if self.trackingStartedDateTime is None:
            self.trackingStartedDateTime = datetime.now()

        # Also writes a missing or restored file right away.
        self._saveValues(force=True)
        self._initStorageTimer()
        self._isInitiallized = True

    def shutdown(self):
        if self._storageTimer is not None:
            self._storageTimer.cancel()
            self._storageTimer = None
        if self._isInitiallized:
            self._saveValues(force=True)

    # ~~ tracking state

    def startTracking(self):
        if not self._isInitiallized:
            raise AssertionError("Call 'initialize' before tracking")
        with self._lock:
            if self.currentTrackingState != self.TRACKING_STATE_STOPPED:
                self._logger.warning(
                    "Print started while tracking is %s, ignored",
                    self.currentTrackingState,
                )
                return
            self.currentTrackingState = self.TRACKING_STATE_TRACKING
            self.startTime = now()
        self._logger.info("Tracking started")

    def pauseTracking(self):
        with self._lock:
            if self.currentTrackingState != self.TRACKING_STATE_TRACKING:
                self._logger.warning(
                    "Print paused while tracking is %s, ignored",
                    self.currentTrackingState,
                )
                return
            self.totalDuration = self._calcTotalDuration()
            self.currentTrackingState = self.TRACKING_STATE_PAUSE
            self.startTime = None
            self._saveValues(force=True)
        self._logger.info("Tracking paused")
        self._publishValues(force=True)

    def resumeTracking(self):
        with self._lock:
            if self.currentTrackingState != self.TRACKING_STATE_PAUSE:
                self._logger.warning(
                    "Print resumed while tracking is %s, ignored",
                    self.currentTrackingState,
                )
                return
            self.currentTrackingState = self.TRACKING_STATE_TRACKING
            self.startTime = now()
        self._logger.info("Tracking resumed")

    def stopTracking(self):
        with self._lock:
            if self.currentTrackingState == self.TRACKING_STATE_STOPPED:
                # Expected: OctoPrint follows a cancel with a PrintFailed event.
                self._logger.debug("Print ended while tracking is stopped, ignored")
                return
            # A pause has already added the last active segment.
            if self.currentTrackingState == self.TRACKING_STATE_TRACKING:
                self.totalDuration = self._calcTotalDuration()
            self.currentTrackingState = self.TRACKING_STATE_STOPPED
            self.startTime = None
            self._saveValues(force=True)
        self._logger.info("Tracking stopped")
        self._publishValues(force=True)

    def processGCodeLine(self, gcodeLine: str):
        # if (self.currentTrackingState != self.TRACKING_STATE_TRACKING):
        #     raise AssertionError("Process Tracking not possible, because tracking is currently not tracking. Current state: "+self.currentTrackingState)
        # print("Process Tracking ")
        self.odometer.processGCodeLine(gcodeLine)

    def getTrackingSince(self):
        return self.trackingStartedDateTime

    # Closed segments only; use getCurrentTotalDuration() while a print is running.
    def getTotalDuration(self):
        return self.totalDuration

    def getCurrentTotalDuration(self):
        with self._lock:
            if (
                self.currentTrackingState != self.TRACKING_STATE_TRACKING
                or self.startTime is None
            ):
                return self.totalDuration
            return self._calcTotalDuration()

    def getAxisTraveling(self):
        return self.odometer.getTotalAxisTraveling()

    def getExtrusionTraveling(self):
        return self.odometer.getTotalExtrusionTraveling()

    def _calcTotalDuration(self):
        return self.totalDuration + int(now()) - int(self.startTime)

    # ~~ timer

    def _initStorageTimer(self):
        self._storageTimer = RepeatedTimer(
            self.STORAGE_TIMER_INTERVAL, self._storageTimerFunction
        )
        self._storageTimer.start()

    def _storageTimerFunction(self):
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            self._saveValues()
            self._publishValues()
        except Exception:
            self._logger.exception("Saving or publishing the counters failed")

    def _publishSnapshot(self):
        axis = self.getAxisTraveling()
        return {
            "trackingStarted": self.trackingStartedDateTime,
            "printTime": self.getCurrentTotalDuration(),
            "axisX": axis.x,
            "axisY": axis.y,
            "axisZ": axis.z,
            "extrusion": list(self.getExtrusionTraveling()),
        }

    def _publishValues(self, force=False):
        """Publishes changed counters; without force at most once per publishInterval."""
        with self._publishLock:
            force = force or self._forcedPublishPending
            values = self._publishSnapshot()
            if values == self._lastPublishedValues:
                self._forcedPublishPending = False
                return
            if (
                not force
                and self._lastPublishTime is not None
                and now() - self._lastPublishTime < self.publishInterval
            ):
                return

            if not self.maintenance_manager.update_maintenance_stats(values):
                # No MQTT plugin or broker offline: retried on the next tick.
                self._forcedPublishPending = force
                return
            self._forcedPublishPending = False
            self._lastPublishedValues = values
            self._lastPublishTime = now()

    # ~~ storage

    def _storagePath(self, suffix=""):
        return os.path.join(self.pluginDataFolder, self.STORAGE_FILENAME + suffix)

    def _loadInitialValues(self):
        damaged = False
        for suffix in ("", self.BACKUP_SUFFIX):
            path = self._storagePath(suffix)
            if not os.path.exists(path):
                continue
            try:
                values = self._readValues(path)
            except Exception as error:
                damaged = True
                self._moveAside(path, error)
                continue

            self.trackingStartedDateTime = values["trackingStartedDateTime"]
            self.totalDuration = values["totalDuration"]
            self.axisTraveling = values["axisTraveling"]
            self.extrusionTraveling = values["extrusionTraveling"]
            if suffix:
                self._logger.warning("Counters restored from %s", path)
            return

        if damaged:
            self._logger.error("No readable counter file left, counting starts at zero")

    @staticmethod
    def _readValues(path):
        with open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)

        started = data["trackingStartedDateTime"]
        extrusion = [float(value) for value in data["extrusionTraveling"]]
        if not extrusion:
            raise ValueError("no extrusion values")
        return {
            "trackingStartedDateTime": (
                datetime.fromisoformat(started) if started else None
            ),
            "totalDuration": int(data["totalDuration"]),
            "axisTraveling": Vector3D(
                float(data["axisTraveling.x"]),
                float(data["axisTraveling.y"]),
                float(data["axisTraveling.z"]),
            ),
            "extrusionTraveling": extrusion,
        }

    def _moveAside(self, path, error):
        # An unreadable file is kept for manual recovery instead of being overwritten.
        target = "{}{}{}".format(
            path, self.DAMAGED_SUFFIX, datetime.now().strftime("%Y%m%d-%H%M%S")
        )
        try:
            os.replace(path, target)
        except OSError:
            self._logger.exception(
                "Counter file %s is unreadable (%s) and could not be moved aside",
                path,
                error,
            )
            return
        self._logger.error(
            "Counter file %s is unreadable (%s), kept as %s", path, error, target
        )

    def _currentValues(self):
        axis = self.getAxisTraveling()
        return {
            "trackingStartedDateTime": self.trackingStartedDateTime.isoformat(),
            "totalDuration": self.getCurrentTotalDuration(),
            "axisTraveling.x": axis.x,
            "axisTraveling.y": axis.y,
            "axisTraveling.z": axis.z,
            "extrusionTraveling": list(self.getExtrusionTraveling()),
        }

    def _saveValues(self, force=False):
        """Writes changed counters; without force at most once per SAVE_INTERVAL."""
        with self._lock:
            values = self._currentValues()
            if values == self._lastSavedValues:
                return
            if (
                not force
                and self._lastSaveTime is not None
                and now() - self._lastSaveTime < self.SAVE_INTERVAL
            ):
                return

            # A failed write is retried after SAVE_INTERVAL, not on every tick.
            self._lastSaveTime = now()
            try:
                self._writeValues(values)
            except Exception:
                self._logger.exception(
                    "Writing the counters to %s failed", self._storagePath()
                )
                return
            self._lastSavedValues = values

    def _writeValues(self, values):
        """Replaces the file atomically and keeps the previous version as backup."""
        path = self._storagePath()
        tempPath = self._storagePath(self.TEMP_SUFFIX)
        with open(tempPath, "wt", encoding="utf-8") as f:
            json.dump(values, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            # The backup is best effort and must not block the write itself.
            try:
                shutil.copyfile(path, self._storagePath(self.BACKUP_SUFFIX))
            except OSError:
                self._logger.warning(
                    "Could not update the backup of %s", path, exc_info=True
                )
        os.replace(tempPath, path)
