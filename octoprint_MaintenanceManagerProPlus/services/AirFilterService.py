"""Air filters: their definitions, what their sources report and when they run."""

import logging
import threading
import time

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils import filtertime
from octoprint_MaintenanceManagerProPlus.utils.heatertime import isHeaterOn
from octoprint_MaintenanceManagerProPlus.utils.tasks import FILTER_PREFIX, filterKey


class FilterNotFound(KeyError):
    """This instance has no air filter with that id."""


class FilterNotManual(ValueError):
    """The air filter is not switched by hand."""


class FiltersReadOnly(RuntimeError):
    """The stored counters could not be read, so no filter can be stored."""


class AirFilterService:
    """Track air filters: their run time from fan, temperature or Panda Breath inputs."""

    # Inputs older than this many seconds count as missing.
    STALE = 60.0
    PANDA_PLUGIN = "pandabreath"

    def __init__(
        self,
        plugin,
        database,
        trackingService,
        logger=None,
        clock=time.monotonic,
    ):
        self._plugin = plugin
        self._database = database
        self._tracking = trackingService
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock
        # Guards the definitions and the inputs; never held while calling out.
        self._lock = threading.RLock()
        # Serialises the ticks, and the changes among themselves.
        self._tickLock = threading.Lock()
        self._writeLock = threading.Lock()
        self._filters = {}
        # Counted filter ids (printer setup); None counts every filter.
        self._counted = None
        # Inputs as (monotonic time, value).
        self._speeds = None
        self._temperatures = None
        self._klipperPanda = None
        self._pluginPanda = None
        # A printer counter reading not handed on yet: (time, seconds).
        self._purifier = None
        self._lastOn = frozenset()
        self._receiver = None
        self._closed = False

    def initialize(self):
        """Load the stored air filters from the database."""
        with self._lock:
            try:
                filters = self._database.loadFilters()
            except DatabaseUnavailable as error:
                self._logger.warning("The air filters are not loaded yet: %s", error)
                return
            except Exception:
                self._logger.exception("Could not read the air filters")
                return
            self._filters = {airFilter["id"]: airFilter for airFilter in filters}
            return True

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
        self._tracking.processFilterStates(frozenset())

    # ~~ reading

    def definitions(self):
        """Every air filter, oldest first."""
        with self._lock:
            return [
                dict(self._filters[filterId])
                for filterId in sorted(self._filters, key=int)
            ]

    def get(self, filterId):
        """Return a copy of an air filter, or None if it does not exist."""
        with self._lock:
            airFilter = self._filters.get(str(filterId))
            return dict(airFilter) if airFilter is not None else None

    def info(self):
        """The filters for the UI and MQTT: id, name, place, source, ref, manual,
        running."""
        with self._lock:
            running = self._lastOn
            return [
                {
                    "id": airFilter["id"],
                    "name": airFilter["name"],
                    "place": airFilter["place"],
                    "source": airFilter["source"],
                    "ref": airFilter["ref"],
                    "manual": bool(airFilter["manualOn"])
                    if airFilter["source"] == filtertime.SOURCE_MANUAL
                    else None,
                    "running": airFilter["id"] in running,
                }
                for airFilter in self._sorted()
            ]

    def sourceFanIds(self):
        """The fans counted filters run on; they are read even when not counted."""
        with self._lock:
            return {
                airFilter["ref"]
                for airFilter in self._countedFilters()
                if airFilter["source"] == filtertime.SOURCE_FAN and airFilter["ref"]
            }

    def klipperObjects(self):
        """The Klipper objects the counted filters need, with their fields."""
        with self._lock:
            sources = {airFilter["source"] for airFilter in self._countedFilters()}
        objects = {}
        if filtertime.SOURCE_PANDA_BREATH in sources:
            objects[filtertime.KLIPPER_PANDA] = list(
                filtertime.KLIPPER_FIELDS[filtertime.KLIPPER_PANDA]
            )
        if filtertime.SOURCE_PRINTER_COUNTER in sources:
            objects[filtertime.KLIPPER_PURIFIER] = list(
                filtertime.KLIPPER_FIELDS[filtertime.KLIPPER_PURIFIER]
            )
        return objects

    # ~~ inputs; only stored here, the tick works them out

    def noteFanSpeeds(self, speeds):
        """Store the latest fan speeds with their time."""
        with self._lock:
            self._speeds = (self._clock(), dict(speeds or {}))

    def noteTemperatures(self, data):
        """Takes a temperature update: heaters with a target and the bed temperature."""
        try:
            heatersOn = frozenset(
                name
                for name, values in (data or {}).items()
                if isinstance(name, str) and isHeaterOn(values)
            )
            bed = (data or {}).get("bed")
            actual = bed.get("actual") if isinstance(bed, dict) else None
            bedActual = float(actual) if filtertime.isNumber(actual) else None
        except Exception:
            self._logger.debug("Could not read a temperature update", exc_info=True)
            return
        with self._lock:
            self._temperatures = (self._clock(), heatersOn, bedActual)

    def noteKlipperStatus(self, status, names=None):
        """Takes what Klipper reported for klipperObjects(); None when nothing came."""
        if status is None:
            with self._lock:
                self._klipperPanda = None
            return
        names = names or {}

        def values(name):
            entry = status.get(names.get(name, name))
            return entry if isinstance(entry, dict) else None

        panda = filtertime.pandaFromKlipper(values(filtertime.KLIPPER_PANDA))
        seconds = filtertime.purifierSeconds(values(filtertime.KLIPPER_PURIFIER))
        now = self._clock()
        with self._lock:
            self._klipperPanda = (now, panda) if panda is not None else None
            if seconds is not None:
                self._purifier = (now, seconds)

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
                self._pluginPanda = (self._clock(), panda)
        except Exception:
            self._logger.debug("Could not read a Panda Breath status", exc_info=True)

    def connected(self):
        """A new connection: what the printer reported before no longer counts."""
        with self._lock:
            self._speeds = None
            self._temperatures = None
            self._klipperPanda = None
            self._purifier = None

    def disconnected(self):
        """The printer went away: forget what it reported, as on a new connection."""
        self.connected()

    def setActive(self, active):
        """Takes the counted keys of the printer setup; None counts every filter.

        A switched-off filter forgets its printer counter reading, so the time it was
        off is not counted when it comes back.
        """
        counted = (
            None
            if active is None
            else frozenset(
                key[len(FILTER_PREFIX) :]
                for key in active
                if key.startswith(FILTER_PREFIX)
            )
        )
        with self._lock:
            before = self._counted
            self._counted = counted
            known = set(self._filters)
        if counted is None:
            return
        for filterId in known - counted:
            if before is None or filterId in before:
                self._tracking.forgetFilterBase(filterId)

    # ~~ timer

    def tick(self):
        """Works out which filters run and hands that on; runs every second."""
        if self._closed:
            return
        with self._tickLock:
            with self._lock:
                filters = self._countedFilters()
                inputs = self._inputs(self._clock())
                on = filtertime.runningIds(filters, inputs)
                readings = {}
                purifier, self._purifier = self._purifier, None
                if purifier is not None and inputs["connected"]:
                    readings = {
                        airFilter["id"]: purifier[1]
                        for airFilter in filters
                        if airFilter["source"] == filtertime.SOURCE_PRINTER_COUNTER
                    }
                changed = on != self._lastOn
                self._lastOn = on
            self._tracking.processFilterStates(on, readings)
            if changed:
                self._tracking.requestPush()

    def _inputs(self, now):
        # Called with _lock held.
        speeds = self._fresh(self._speeds, now)
        temperatures = self._fresh(self._temperatures, now)
        heatersOn, bedActual = temperatures if temperatures is not None else ((), None)
        return {
            "connected": self._connected(),
            "speeds": speeds or {},
            "heatersOn": heatersOn,
            "printing": self._printing(),
            "panda": self._panda(now),
            "bedActual": bedActual,
        }

    def _panda(self, now):
        # Called with _lock held. Klipper's state comes first: the plugin does not
        # learn what Klipper switches. Without a link to the device Klipper knows
        # nothing, so the plugin's state counts.
        klipper = self._fresh(self._klipperPanda, now)
        if klipper is not None and klipper["connected"]:
            return klipper
        return self._fresh(self._pluginPanda, now)

    def _fresh(self, entry, now):
        if entry is None or now - entry[0] > self.STALE:
            return None
        return entry[1] if len(entry) == 2 else entry[1:]

    def _connected(self):
        printer = getattr(self._plugin, "_printer", None)
        return getattr(printer, "current_connection", None) is not None

    def _printing(self):
        # A paused print keeps its filters running, one the printer does not work on not.
        state = getattr(self._tracking, "currentTrackingState", None)
        if state is None or getattr(self._tracking, "suspended", False):
            return False
        return state != self._tracking.TRACKING_STATE_STOPPED

    def _sorted(self):
        return [self._filters[filterId] for filterId in sorted(self._filters, key=int)]

    def _countedFilters(self):
        counted = self._counted
        return [
            airFilter
            for airFilter in self._sorted()
            if counted is None or airFilter["id"] in counted
        ]

    # ~~ changes

    def create(self, fields):
        """Adds a filter from validated fields (utils/filtertime.validateFilter)."""
        self._requireWritable()
        with self._writeLock:
            airFilter = self._database.createFilter(
                {
                    "name": fields["name"],
                    "place": fields["place"],
                    "source": fields["source"],
                    "ref": fields["ref"],
                    "manualOn": False,
                }
            )
            with self._lock:
                self._filters[airFilter["id"]] = airFilter
            self._tracking.addFilter(airFilter["id"])
        self._logger.info(
            "Air filter %r added, running on %s",
            airFilter["name"],
            self._describe(airFilter),
        )
        self._changed()
        return airFilter

    def update(self, filterId, fields):
        """Changes a filter's name, place and source; its run time stays."""
        filterId = str(filterId)
        self._requireWritable()
        with self._writeLock:
            current = self.get(filterId)
            if current is None:
                raise FilterNotFound(filterId)
            newSource = (fields["source"], fields["ref"]) != (
                current["source"],
                current["ref"],
            )
            values = {
                "name": fields["name"],
                "place": fields["place"],
                "source": fields["source"],
                "ref": fields["ref"],
            }
            if fields["source"] != filtertime.SOURCE_MANUAL:
                values["manualOn"] = False
            airFilter = self._database.updateFilter(
                filterId, values, forgetBase=newSource
            )
            if airFilter is None:
                with self._lock:
                    self._filters.pop(filterId, None)
                raise FilterNotFound(filterId)
            with self._lock:
                self._filters[filterId] = airFilter
            if newSource:
                self._tracking.forgetFilterBase(filterId)
        if newSource:
            self._logger.info(
                "Air filter %r runs on %s now",
                airFilter["name"],
                self._describe(airFilter),
            )
        self._changed()
        return airFilter

    def delete(self, filterId):
        """Deletes a filter and its run time."""
        filterId = str(filterId)
        self._requireWritable()
        with self._writeLock:
            current = self.get(filterId)
            if current is None or not self._database.deleteFilter(filterId):
                with self._lock:
                    self._filters.pop(filterId, None)
                raise FilterNotFound(filterId)
            with self._lock:
                self._filters.pop(filterId, None)
            self._tracking.removeFilter(filterId)
        self._forgetSwitch(filterKey(filterId))
        self._logger.info("Air filter %r deleted", current["name"])
        self._changed()
        return current

    def setManual(self, filterId, on):
        """Switches a filter run by hand; returns whether it changed."""
        filterId = str(filterId)
        on = bool(on)
        self._requireWritable()
        with self._writeLock:
            current = self.get(filterId)
            if current is None:
                raise FilterNotFound(filterId)
            if current["source"] != filtertime.SOURCE_MANUAL:
                raise FilterNotManual(filterId)
            if bool(current["manualOn"]) == on:
                return False
            airFilter = self._database.updateFilter(filterId, {"manualOn": on})
            if airFilter is None:
                with self._lock:
                    self._filters.pop(filterId, None)
                raise FilterNotFound(filterId)
            with self._lock:
                self._filters[filterId] = airFilter
        self._logger.info(
            "Air filter %r switched %s", airFilter["name"], "on" if on else "off"
        )
        # The time so far counts with the old state; the switch shows at once.
        self.tick()
        self._tracking.requestPush()
        self._tracking.republish()
        return True

    def _requireWritable(self):
        if getattr(self._tracking, "readOnly", False):
            raise FiltersReadOnly()

    def _changed(self):
        # The printer setup decides which filters count; it hands the counted keys on.
        setupService = getattr(self._plugin, "setupService", None)
        changed = False
        if setupService is not None:
            try:
                changed = setupService.apply()
            except Exception:
                self._logger.exception("Applying the printer setup failed")
        if not changed:
            self._tracking.requestPush()
            self._tracking.republish()

    def _forgetSwitch(self, key):
        # A deleted filter's id never comes back, so its switch setting goes too.
        settings = getattr(self._plugin, "_settings", None)
        if settings is None:
            return
        try:
            disabled = settings.get(["disabledCounters"]) or []
            if key in disabled:
                settings.set(["disabledCounters"], [k for k in disabled if k != key])
                settings.save()
        except Exception:
            self._logger.exception("Could not drop the switch of %s", key)

    @staticmethod
    def _describe(airFilter):
        ref = airFilter.get("ref")
        return "%s %s" % (airFilter["source"], ref) if ref else airFilter["source"]


__all__ = [
    "AirFilterService",
    "FilterNotFound",
    "FilterNotManual",
    "FiltersReadOnly",
]
