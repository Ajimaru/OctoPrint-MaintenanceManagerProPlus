"""Reads the speeds of the counted fans and hands them to the tracking service."""

import logging
import threading

from octoprint.util import RepeatedTimer

from octoprint_MaintenanceManagerProPlus.utils import fantime, moonraker
from octoprint_MaintenanceManagerProPlus.utils.printersetup import (
    CONNECTOR_BAMBU,
    CONNECTOR_MOONRAKER,
    CONNECTOR_SERIAL,
)


class FanService:
    # Seconds between two reads; a fan's run time is exact to about this much.
    POLL_INTERVAL = 5.0
    MOONRAKER_TIMEOUT = 4.0

    def __init__(self, plugin, trackingService, setupService, logger=None):
        self._plugin = plugin
        self._trackingService = trackingService
        self._setupService = setupService
        self._logger = logger or logging.getLogger(__name__)
        # Serialises reading the serial state and handing it on, so an older read
        # never follows a newer one.
        self._lock = threading.RLock()
        # Serial: fan id -> speed from M106/M107, and the assumed hotend fans.
        self._gcodeSpeeds = {}
        self._hotendSpeeds = {}
        # Moonraker: Klipper object names by lower-case name, read once per connection.
        self._objectNames = None
        self._timer = None

    def start(self):
        self._timer = RepeatedTimer(self.POLL_INTERVAL, self.poll, daemon=True)
        self._timer.start()

    def shutdown(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._emit({})

    # ~~ events

    def connected(self):
        """A new connection: fans start stopped, Klipper names are read again."""
        with self._lock:
            self._gcodeSpeeds = {}
            self._hotendSpeeds = {}
            self._objectNames = None
        self._emit({})

    def disconnected(self):
        self.connected()

    def noteGCode(self, line):
        """Takes a G-code line sent to a serial printer; M106/M107 change a fan at once."""
        parsed = fantime.parseFanCommand(line)
        if parsed is None:
            return
        fanId, speed = parsed
        index = fantime.serialFanIndex(fanId)
        if index:
            self._setupService.noteSerialFan(index)
        with self._lock:
            if self._gcodeSpeeds.get(fanId) == speed:
                return
            self._gcodeSpeeds[fanId] = speed
            self._emitSerial()

    def noteTemperatures(self, data):
        """Takes a temperature update; a serial hotend fan follows its hotend."""
        if self._connector() != CONNECTOR_SERIAL:
            return
        fans = [fan for fan in self._countedFans() if fan.get("assumed")]
        if not fans:
            return
        speeds = fantime.hotendFanSpeeds(data, fans)
        with self._lock:
            if speeds == self._hotendSpeeds:
                return
            self._hotendSpeeds = speeds
            self._emitSerial()

    # ~~ reading

    def poll(self):
        """Reads every counted fan once; runs on the timer."""
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            if self._connector() == CONNECTOR_SERIAL:
                with self._lock:
                    self._emitSerial()
                return
            self._emit(self.readSpeeds())
        except Exception:
            self._logger.exception("Reading the fans failed")
            self._emit({})

    def readSpeeds(self):
        """The speeds of the counted fans of a Bambu or Moonraker printer."""
        connection = self._connection()
        fans = self._countedFans()
        if connection is None or not fans:
            return {}
        connector = getattr(connection, "connector", None)
        if connector == CONNECTOR_BAMBU:
            client = getattr(connection, "_client", None)
            climate = getattr(getattr(client, "printer_state", None), "climate", None)
            return fantime.bambuFanSpeeds(climate, fans) if climate is not None else {}
        if connector == CONNECTOR_MOONRAKER:
            return self._readMoonraker(connection, fans)
        return {}

    def _readMoonraker(self, connection, fans):
        names = self._moonrakerNames(connection)
        objects = {}
        for fan in fans:
            source = fan.get("source") or ""
            objects[names.get(source, source)] = ["speed"]
        status = moonraker.queryObjects(
            connection, objects, timeout=self.MOONRAKER_TIMEOUT, logger=self._logger
        )
        if status is None:
            return {}
        return fantime.klipperFanSpeeds(status, fans, names)

    def _moonrakerNames(self, connection):
        with self._lock:
            names = self._objectNames
        if names is not None:
            return names
        listed = moonraker.listObjects(
            connection, timeout=self.MOONRAKER_TIMEOUT, logger=self._logger
        )
        if listed is None:
            return {}
        names = {name.lower(): name for name in listed}
        with self._lock:
            self._objectNames = names
        return names

    def _serialSpeeds(self):
        speeds = {}
        for fan in self._countedFans():
            if fan.get("assumed"):
                speeds[fan["id"]] = self._hotendSpeeds.get(fan["id"], 0.0)
            else:
                speeds[fan["id"]] = self._gcodeSpeeds.get(fan["id"], 0.0)
        return speeds

    # ~~ helpers

    def _emitSerial(self):
        # Called with _lock held.
        self._emit(self._serialSpeeds())

    def _emit(self, speeds):
        with self._lock:
            self._trackingService.processFanSpeeds(speeds)

    def _connection(self):
        printer = getattr(self._plugin, "_printer", None)
        return getattr(printer, "current_connection", None)

    def _connector(self):
        return getattr(self._connection(), "connector", None)

    def _countedFans(self):
        try:
            return self._setupService.countedFans()
        except Exception:
            self._logger.exception("Could not read the counted fans")
            return []
