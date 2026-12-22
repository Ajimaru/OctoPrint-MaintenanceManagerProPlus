"""Reads the fan speeds and hands them to the tracking service and the air filters.

The fans the air filters run on are read as well; only the counted fans reach the
fan run time. Klipper objects the air filters and the chamber heater need come with
the same query.
"""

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
    """Track fan run times from G-code, Klipper or the printer's reported fan speeds."""

    # Seconds between two reads; a fan's run time is exact to about this much.
    POLL_INTERVAL = 5.0
    MOONRAKER_TIMEOUT = 4.0

    def __init__(
        self,
        plugin,
        trackingService,
        setupService,
        logger=None,
        airFilters=None,
        klipperReaders=(),
    ):
        self._plugin = plugin
        self._trackingService = trackingService
        self._setupService = setupService
        self._airFilters = airFilters
        # Each has klipperObjects() and noteKlipperStatus(status, names).
        self._klipperReaders = tuple(
            reader for reader in (airFilters, *klipperReaders) if reader is not None
        )
        self._logger = logger or logging.getLogger(__name__)
        # Serialises reading the serial state and handing it on, so an older read
        # never follows a newer one.
        self._lock = threading.RLock()
        # Serial: fan id -> speed from M106/M107.
        self._gcodeSpeeds = {}
        # Serial and Bambu: the assumed hotend fans.
        self._hotendSpeeds = {}
        # Moonraker: Klipper object names by lower-case name, read once per connection.
        self._objectNames = None
        self._timer = None

    def start(self):
        """Start polling the fan speeds."""
        self._timer = RepeatedTimer(self.POLL_INTERVAL, self.poll, daemon=True)
        self._timer.start()

    def shutdown(self):
        """Stop polling and report all fans as stopped."""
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
        """The printer went away: all fans count as stopped, as on a new connection."""
        self.connected()

    def noteGCode(self, line):
        """Takes a G-code line sent to a serial printer; M106/M107 change a fan at
        once."""
        parsed = fantime.parseFanCommand(line)
        if parsed is not None:
            self.noteFans(dict([parsed]))

    def noteFans(self, speeds):
        """Takes speeds of M106 fans by id, sent or read in the file the printer
        prints."""
        for fanId in speeds:
            index = fantime.serialFanIndex(fanId)
            if index:
                self._setupService.noteSerialFan(index)
        with self._lock:
            if all(self._gcodeSpeeds.get(fanId) == speeds[fanId] for fanId in speeds):
                return
            self._gcodeSpeeds.update(speeds)
            self._emitSerial()

    def noteTemperatures(self, data):
        """Takes a temperature update; an assumed hotend fan follows its hotend."""
        connector = self._connector()
        if connector not in (CONNECTOR_SERIAL, CONNECTOR_BAMBU):
            return
        fans = [fan for fan in self._readFans()[0] if fan.get("assumed")]
        if not fans:
            return
        speeds = fantime.hotendFanSpeeds(data, fans)
        with self._lock:
            if speeds == self._hotendSpeeds:
                return
            self._hotendSpeeds = speeds
            # On Bambu the next poll hands it on, together with the other fans.
            if connector == CONNECTOR_SERIAL:
                self._emitSerial()

    # ~~ reading

    def poll(self):
        """Reads every counted fan once; runs on the timer."""
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            if self._connector() == CONNECTOR_SERIAL:
                self._noteKlipper(None)
                with self._lock:
                    self._emitSerial()
                return
            self._emit(self.readSpeeds())
        except Exception:
            self._logger.exception("Reading the fans failed")
            self._noteKlipper(None)
            self._emit({})

    def readSpeeds(self):
        """The speeds of the fans to read of a Bambu or Moonraker printer."""
        connection = self._connection()
        connector = getattr(connection, "connector", None)
        if connector != CONNECTOR_MOONRAKER:
            self._noteKlipper(None)
        fans = self._readFans()[0]
        if connection is None:
            return {}
        if connector == CONNECTOR_BAMBU:
            if not fans:
                return {}
            client = getattr(connection, "_client", None)
            climate = getattr(getattr(client, "printer_state", None), "climate", None)
            if climate is None:
                return {}
            return {**fantime.bambuFanSpeeds(climate, fans), **self._hotendSpeeds}
        if connector == CONNECTOR_MOONRAKER:
            return self._readMoonraker(connection, fans)
        return {}

    def _readMoonraker(self, connection, fans):
        extra = self._klipperObjects()
        if not fans and not extra:
            self._noteKlipper(None)
            return {}
        names = self._moonrakerNames(connection)
        objects = {}
        for fan in fans:
            source = fan.get("source") or ""
            objects[names.get(source, source)] = ["speed"]
        for name, fields in extra.items():
            objects[names.get(name, name)] = list(fields)
        status = moonraker.queryObjects(
            connection, objects, timeout=self.MOONRAKER_TIMEOUT, logger=self._logger
        )
        self._noteKlipper(status, names)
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
        for fan in self._readFans()[0]:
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
            counted = self._readFans()[1]
            self._trackingService.processFanSpeeds(
                {fanId: speed for fanId, speed in speeds.items() if fanId in counted}
            )
            if self._airFilters is not None:
                try:
                    self._airFilters.noteFanSpeeds(speeds)
                except Exception:
                    self._logger.exception("Handing the fan speeds on failed")

    def _noteKlipper(self, status, names=None):
        for reader in self._klipperReaders:
            try:
                reader.noteKlipperStatus(status, names)
            except Exception:
                self._logger.exception("Handing Klipper's status on failed")

    def _klipperObjects(self):
        objects = {}
        for reader in self._klipperReaders:
            try:
                for name, fields in (reader.klipperObjects() or {}).items():
                    merged = objects.setdefault(name, [])
                    merged.extend(field for field in fields if field not in merged)
            except Exception:
                self._logger.exception("Could not read which Klipper objects to query")
        return objects

    def _connection(self):
        printer = getattr(self._plugin, "_printer", None)
        return getattr(printer, "current_connection", None)

    def _connector(self):
        return getattr(self._connection(), "connector", None)

    def _readFans(self):
        """(fans to read, ids of the counted ones): the counted fans and the air
        filters' fans."""
        try:
            counted = self._setupService.countedFans()
        except Exception:
            self._logger.exception("Could not read the counted fans")
            counted = []
        countedIds = {fan["id"] for fan in counted}
        wanted = set()
        if self._airFilters is not None:
            try:
                wanted = set(self._airFilters.sourceFanIds()) - countedIds
            except Exception:
                self._logger.exception("Could not read the air filters' fans")
        if not wanted:
            return counted, countedIds
        try:
            extra = [fan for fan in self._setupService.fans() if fan["id"] in wanted]
        except Exception:
            self._logger.exception("Could not read the fans")
            extra = []
        return counted + extra, countedIds
