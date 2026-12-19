"""Chamber heater on-time from a source OctoPrint's temperatures do not carry.

A Klipper heater picked by name is read with the fan query (FanService); a Panda
Breath run by the OctoPrint-PandaBreath plugin is followed by its status messages.
A chamber heater OctoPrint reports itself counts from its temperature updates.
"""

import logging
import threading
import time

from octoprint_MaintenanceManagerProPlus.utils import filtertime
from octoprint_MaintenanceManagerProPlus.utils import printersetup as setup
from octoprint_MaintenanceManagerProPlus.utils.heatertime import isHeaterOn


class ChamberHeaterService:
    """Track the chamber heater's run time from Klipper or Panda Breath inputs."""

    # Inputs older than this many seconds count as unknown.
    STALE = 60.0
    PANDA_PLUGIN = "pandabreath"
    KLIPPER_FIELDS = ["target"]

    def __init__(self, plugin, trackingService, chamberHeater, logger=None, clock=None):
        """chamberHeater returns the counted chamber heater (PrinterSetupService)."""
        self._plugin = plugin
        self._tracking = trackingService
        self._chamberHeater = chamberHeater
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        # Inputs as (monotonic time, value).
        self._klipper = None
        self._panda = None
        self._bedActual = None
        # Whether the last tick handed a state on, so a stop is handed on once.
        self._feeding = False
        self._receiver = None
        self._closed = False

    def start(self):
        """Listens to the Panda Breath plugin's status messages."""
        receiver = self.onPluginMessage
        try:
            self._plugin._plugin_manager.register_message_receiver(receiver)
        except Exception:
            self._logger.exception("Could not listen to other plugins' messages")
            return
        self._receiver = receiver

    def shutdown(self):
        """Unregister the Panda Breath message receiver and stop tracking."""
        receiver, self._receiver = self._receiver, None
        if receiver is not None:
            try:
                self._plugin._plugin_manager.unregister_message_receiver(receiver)
            except Exception:
                self._logger.debug("Could not stop listening", exc_info=True)
        self._closed = True
        # Books the time up to now; nothing runs after the shutdown.
        self._tracking.processChamber(None)

    # ~~ inputs; only stored here, the tick works them out

    def _source(self):
        try:
            return self._chamberHeater() or {}
        except Exception:
            self._logger.exception("Could not read the chamber heater")
            return {}

    def klipperObjects(self):
        """The Klipper heater to read with the fans, with its fields."""
        source = self._source()
        if source.get("kind") != setup.CHAMBER_KLIPPER or not source.get("name"):
            return {}
        return {setup.KLIPPER_HEATER_PREFIX + source["name"]: list(self.KLIPPER_FIELDS)}

    def noteKlipperStatus(self, status, names=None):
        """Takes what Klipper reported for klipperObjects(); None when nothing came."""
        source = self._source()
        if status is None or source.get("kind") != setup.CHAMBER_KLIPPER:
            with self._lock:
                self._klipper = None
            return
        # Klipper's configuration names sections in lower case; names maps them back.
        objectName = setup.KLIPPER_HEATER_PREFIX + (source.get("name") or "")
        entry = status.get((names or {}).get(objectName, objectName))
        with self._lock:
            self._klipper = (
                (self._clock(), source["name"], isHeaterOn(entry))
                if isinstance(entry, dict)
                else None
            )

    def noteTemperatures(self, data):
        """Takes a temperature update; the Panda Breath's auto mode follows the bed."""
        try:
            bed = (data or {}).get("bed")
            actual = bed.get("actual") if isinstance(bed, dict) else None
        except Exception:
            self._logger.debug("Could not read a temperature update", exc_info=True)
            return
        if filtertime.isNumber(actual):
            with self._lock:
                self._bedActual = (self._clock(), float(actual))

    def onPluginMessage(self, plugin, data, permissions=None):
        """Takes the Panda Breath plugin's status; called for every plugin's messages."""
        if plugin != self.PANDA_PLUGIN:
            return
        try:
            if not isinstance(data, dict) or data.get("kind") != "status":
                return
            panda = filtertime.pandaFromPlugin(data.get("snapshot"))
            if panda is None:
                return
            with self._lock:
                self._panda = (self._clock(), panda)
        except Exception:
            self._logger.debug("Could not read a Panda Breath status", exc_info=True)

    def connected(self):
        """A new connection: what the printer reported before no longer counts."""
        with self._lock:
            self._klipper = None
            self._bedActual = None

    def disconnected(self):
        """The printer went away: forget what it reported, as on a new connection."""
        self.connected()

    # ~~ timer

    def state(self):
        """Whether the chamber heater read here is on; None when unknown or not read
        here."""
        source = self._source()
        kind = source.get("kind")
        now = self._clock()
        with self._lock:
            if kind == setup.CHAMBER_KLIPPER:
                entry = self._fresh(self._klipper, now)
                if entry is None or entry[0] != source.get("name"):
                    return None
                return entry[1]
            if kind == setup.CHAMBER_PANDA_PLUGIN:
                panda = self._fresh(self._panda, now)
                if panda is None:
                    return None
                bed = self._fresh(self._bedActual, now)
                return filtertime.pandaRunning(panda, bed)
        return None

    def tick(self):
        """Hands the chamber heater's state on; runs every second."""
        if self._closed:
            return
        kind = self._source().get("kind")
        if kind not in (setup.CHAMBER_KLIPPER, setup.CHAMBER_PANDA_PLUGIN):
            # Counted from the temperature updates or not at all: closes what ran here.
            if self._feeding:
                self._feeding = False
                self._tracking.processChamber(None)
            return
        self._feeding = True
        self._tracking.processChamber(self.state())

    def _fresh(self, entry, now):
        if entry is None or now - entry[0] > self.STALE:
            return None
        return entry[1] if len(entry) == 2 else entry[1:]
