"""Printer setup: detects the parts of the connected printer and which counters count."""

import dataclasses
import logging
import threading
import time
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils import filtertime, moonraker
from octoprint_MaintenanceManagerProPlus.utils import printersetup as setup
from octoprint_MaintenanceManagerProPlus.utils.tasks import FAN_PREFIX, HEATER_PREFIX

# Seconds between the reads after a connect; connectors fill in their data later.
DETECT_DELAYS = (2, 3, 5, 10, 10)


class PrinterSetupService:
    """Work out which counters apply to the printer from its profile and capabilities."""

    # Seconds to wait for the printer's own air filter counter in the settings dialog.
    PURIFIER_TIMEOUT = 3.0

    def __init__(
        self,
        plugin,
        database,
        logger=None,
        sleep=time.sleep,
        filters=None,
        countsToolChanges=None,
    ):
        self._plugin = plugin
        self._database = database
        self._logger = logger or logging.getLogger(__name__)
        self._sleep = sleep
        # Returns the air filters; their counters belong to the setup.
        self._filters = filters or (lambda: [])
        # Whether the printer of a connection counts its tool changes itself.
        self._countsToolChanges = countsToolChanges or (lambda connection: False)
        # Guards the facts and the active counters.
        self._lock = threading.RLock()
        self._facts = {}
        self._detectedAt = None
        self._active = None
        self._toolConfig = None
        # Tool heads counted apart, see printersetup.countedHeads().
        self._countedHeads = 0
        # Motor model for the odometer (utils/kinematics.py), None for axes only.
        self._motorModel = None
        # The counted chamber heater (printersetup.chamberHeaterSource).
        self._chamber = None
        # The serial firmware's capability report, by capability; None until it came.
        self._capabilities = None
        # A newer connect stops the reads of an older one.
        self._generation = 0
        # M106 fan indices above 0 seen on a serial printer; kept with the facts.
        self._serialFanIndices = set()

    def initialize(self):
        """Load the stored printer setup from the database."""
        try:
            stored = self._database.loadPrinterSetup()
        except DatabaseUnavailable as error:
            self._logger.warning("The stored printer setup is not loaded yet: %s", error)
            stored = None
        except Exception:
            self._logger.exception("Could not read the stored printer setup")
            stored = None
        if stored:
            with self._lock:
                self._facts = stored["facts"]
                self._detectedAt = stored["detectedAt"]
                self._serialFanIndices = {
                    index
                    for index in self._facts.get("fanIndices") or []
                    if isinstance(index, int) and index > 0
                }
        self.apply()

    # ~~ settings

    def profile(self):
        """Return the current printer profile, or an empty dict if it cannot be read."""
        try:
            return self._plugin._printer_profile_manager.get_current_or_default() or {}
        except Exception:
            self._logger.exception("Could not read the printer profile")
            return {}

    def disabled(self):
        """Return the counters the user disabled."""
        return setup.cleanDisabled(self._plugin._settings.get(["disabledCounters"]))

    def enabled(self):
        """Return the counters the user enabled."""
        return setup.cleanEnabled(self._plugin._settings.get(["enabledCounters"]))

    def overrides(self):
        """Return the user's overrides of the detected setup."""
        return setup.cleanOverrides(self._plugin._settings.get(["setupOverrides"]))

    # ~~ counters

    def facts(self):
        """Return a copy of the detected printer facts."""
        with self._lock:
            return dict(self._facts)

    def activeCounters(self):
        """The counted keys in display order; None before the first apply."""
        with self._lock:
            return list(self._active) if self._active is not None else None

    def toolConfig(self):
        """(tool heads, filament changer) as last applied; one head before that."""
        with self._lock:
            return self._toolConfig or (1, False)

    def countedHeads(self):
        """How many tool heads count print time and prints apart, as last applied."""
        with self._lock:
            return self._countedHeads

    def hasFilamentChanger(self):
        """Whether the printer has a filament changer, as detected or set by the user."""
        return setup.hasFilamentChanger(self.facts(), self.overrides())

    def countsUnloading(self):
        """Whether a filament unloading the printer reports is a filament change."""
        return setup.countsUnloading(self.facts(), self.overrides())

    def motorModel(self):
        """The motor model as last applied; None counts the axes only."""
        with self._lock:
            return self._motorModel

    def countedHeaters(self):
        """The OctoPrint heater names whose on-time is counted from its temperatures.

        A chamber heater read by the plugin itself is left out here.
        """
        active = self.activeCounters() or []
        names = {
            key[len(HEATER_PREFIX) :] for key in active if key.startswith(HEATER_PREFIX)
        }
        if self.chamberHeater()["kind"] != setup.CHAMBER_PRINTER:
            names.discard("chamber")
        return names

    def chamberHeater(self):
        """The counted chamber heater as last applied: kind, name, value, ...

        Its kind is None when no chamber heater is counted.
        """
        with self._lock:
            chamber = self._chamber
        if chamber is None:
            return {"kind": None, "name": None}
        active = self.activeCounters() or []
        if HEATER_PREFIX + "chamber" not in active:
            return {**chamber, "kind": None, "name": None}
        return dict(chamber)

    def fans(self):
        """Every fan of the printer, in display order."""
        return setup.fanList(self.facts(), self.profile())

    def countedFans(self):
        """The fans whose run time is counted."""
        active = set(self.activeCounters() or [])
        return [fan for fan in self.fans() if FAN_PREFIX + fan["id"] in active]

    def airFilters(self):
        """Return the configured air filters, or an empty list if they cannot be read."""
        try:
            return list(self._filters() or [])
        except Exception:
            self._logger.exception("Could not read the air filters")
            return []

    def filterChoices(self):
        """The sources an air filter can run on with this printer."""
        return setup.filterChoices(self.facts(), self.profile())

    def apply(self):
        """Works the counted counters out anew; hands them on when they changed."""
        profile = self.profile()
        facts = self.facts()
        overrides = self.overrides()
        active = setup.activeCounters(
            profile,
            facts,
            self.disabled(),
            self.enabled(),
            overrides,
            self.airFilters(),
        )
        tools = setup.toolConfig(profile, facts, overrides)
        heads = setup.countedHeads(profile, facts)
        motorModel = setup.motorModel(facts, overrides)
        chamber = setup.chamberHeaterSource(facts, overrides, profile)
        with self._lock:
            chamberChanged = chamber != self._chamber
            changed = (
                active != self._active
                or tools != self._toolConfig
                or heads != self._countedHeads
                or motorModel != self._motorModel
                or chamberChanged
            )
            self._active = active
            self._toolConfig = tools
            self._countedHeads = heads
            self._motorModel = motorModel
            self._chamber = chamber
        if chamberChanged:
            self._logger.info("Chamber heater: %s", self._describeChamber(chamber))
        if changed:
            self._logger.info("Counted: %s", ", ".join(active) or "nothing")
            self._plugin.on_counters_changed(active)
        return changed

    @staticmethod
    def _describeChamber(chamber):
        if chamber["missing"]:
            return "%s (not on this printer)" % chamber["value"]
        if chamber["kind"] == setup.CHAMBER_KLIPPER:
            return "Klipper heater %s" % chamber["name"]
        if chamber["kind"] == setup.CHAMBER_PANDA_PLUGIN:
            return "Panda Breath (OctoPrint-PandaBreath)"
        if chamber["kind"] == setup.CHAMBER_PRINTER:
            return "reported by the printer"
        return "none"

    # ~~ detection

    def noteCapabilities(self, capabilities):
        """Takes the serial firmware's capability report and reads the setup again."""
        with self._lock:
            self._capabilities = {
                str(name): bool(enabled) for name, enabled in (capabilities or {}).items()
            }
        self.detectSoon()

    def noteSerialFan(self, index):
        """A serial printer used a further M106 fan; it is listed from now on."""
        with self._lock:
            if index in self._serialFanIndices or not isinstance(index, int) or index < 1:
                return False
            self._serialFanIndices.add(index)
        thread = threading.Thread(
            target=self._detectQuietly,
            name="MaintenanceManagerProPlus printer setup",
            daemon=True,
        )
        thread.start()
        return True

    def _detectQuietly(self):
        try:
            self.detect()
        except Exception:
            self._logger.exception("Detecting the printer setup failed")

    def detectSoon(self):
        """Reads the connector's data a few times after a connect, until complete."""
        with self._lock:
            self._generation += 1
            generation = self._generation
        thread = threading.Thread(
            target=self._detectLoop,
            args=(generation,),
            name="MaintenanceManagerProPlus printer setup",
            daemon=True,
        )
        thread.start()
        return thread

    def _detectLoop(self, generation):
        for delay in DETECT_DELAYS:
            self._sleep(delay)
            with self._lock:
                if generation != self._generation:
                    return
            try:
                facts = self.detect()
            except Exception:
                self._logger.exception("Detecting the printer setup failed")
                return
            if facts is None or facts.get("complete"):
                return

    def detect(self):
        """Reads what the connected printer tells; None while none is connected."""
        facts = self._gather()
        if facts is None:
            return None
        detectedAt = datetime.now()
        with self._lock:
            changed = facts != self._facts
            self._facts = facts
            self._detectedAt = detectedAt
        try:
            self._database.savePrinterSetup(facts, detectedAt)
        except DatabaseUnavailable as error:
            self._logger.warning("The printer setup is not saved: %s", error)
        except Exception:
            self._logger.exception("Saving the printer setup failed")
        if changed:
            self._logger.info(
                "Printer setup: %s, %s",
                facts.get("connectorName") or facts.get("connector"),
                self._logFacts(facts),
            )
        self.apply()
        return facts

    @staticmethod
    def _logFacts(facts):
        # Fans by id only; a Klipper printer can have a dozen.
        shown = {
            key: value
            for key, value in facts.items()
            if key not in ("connector", "connectorName")
        }
        if setup.fantime.isFanList(shown.get("fans")):
            shown["fans"] = [fan["id"] for fan in shown["fans"]]
        return shown

    def _gather(self):
        printer = self._plugin._printer
        connection = getattr(printer, "current_connection", None)
        if connection is None:
            return None
        connector = getattr(connection, "connector", None)
        info = {
            "connector": connector,
            "connectorName": getattr(connection, "name", None),
        }
        try:
            firmware = printer.firmware_info
        except Exception:
            firmware = None
        if isinstance(firmware, dict) and firmware.get("name"):
            info["firmware"] = firmware["name"]

        parts = [setup.fromProfile(self.profile())]
        if connector == setup.CONNECTOR_MOONRAKER:
            parts.append(setup.fromMoonraker(self._moonrakerSettings(connection)))
        elif connector == setup.CONNECTOR_BAMBU:
            parts.append(self._bambuFacts(connection, firmware))
        elif connector == setup.CONNECTOR_SERIAL:
            with self._lock:
                capabilities = self._capabilities
            data = firmware.get("data") if isinstance(firmware, dict) else None
            with self._lock:
                fanIndices = set(self._serialFanIndices)
            parts.append(
                {
                    **setup.fromSerial(data, capabilities),
                    **setup.serialFanFacts(self.profile(), fanIndices),
                    "complete": bool(info.get("firmware")) and capabilities is not None,
                }
            )
        parts.append(setup.fromPandaBreathPlugin(self._pandaBreathConfigured()))
        return {**setup.mergeFacts(*parts), **info}

    def _moonrakerSettings(self, connection):
        # The connector keeps Klipper's configuration; asked directly only without it.
        client = getattr(connection, "_client", None)
        configfile = getattr(client, "_current_configfile", None)
        settings = getattr(configfile, "settings", None)
        if isinstance(settings, dict) and settings:
            return settings
        return self._queryMoonraker(connection)

    def _queryMoonraker(self, connection):
        status = moonraker.queryObjects(
            connection, {"configfile": ["settings"]}, logger=self._logger
        )
        settings = ((status or {}).get("configfile") or {}).get("settings")
        if not isinstance(settings, dict):
            self._logger.debug("Could not read Klipper's configuration")
            return None
        return settings

    @staticmethod
    def _bambuFacts(connection, firmware):
        client = getattr(connection, "_client", None)
        config = getattr(client, "config", None)
        model = getattr(getattr(config, "printer_model", None), "value", None)
        if model is None and isinstance(firmware, dict):
            model = (firmware.get("data") or {}).get("model")
        capabilities = getattr(config, "capabilities", None)
        try:
            capabilities = (
                dataclasses.asdict(capabilities)
                if dataclasses.is_dataclass(capabilities)
                else {}
            )
        except Exception:
            capabilities = {}
        state = getattr(client, "printer_state", None)
        try:
            units = getattr(state, "ams_units", None) or []
        except Exception:
            units = []
        amsModels = [
            getattr(getattr(unit, "model", None), "name", None) for unit in units
        ]
        return setup.fromBambu(
            model,
            capabilities,
            [name for name in amsModels if name],
            PrinterSetupService._amsConnected(state),
        )

    @staticmethod
    def _amsConnected(state):
        # The printer's mask of attached AMS units, as an int or a hex string.
        try:
            bits = getattr(state, "ams_exist_bits", None)
            if isinstance(bits, str):
                bits = int(bits, 16)
            if isinstance(bits, bool) or not isinstance(bits, int) or bits < 0:
                return None
            return bin(bits).count("1")
        except Exception:
            return None

    def _pandaBreathConfigured(self):
        try:
            info = self._plugin._plugin_manager.get_plugin_info("pandabreath")
        except Exception:
            info = None
        if info is None or not getattr(info, "loaded", False):
            return False
        get = self._plugin._settings.global_get
        transport = get(["plugins", "pandabreath", "transport"]) or "client"
        host = str(get(["plugins", "pandabreath", "client_host"]) or "").strip()
        return transport != "client" or bool(host)

    def _purifierSeconds(self, connection, facts):
        # The printer's own air filter count, to start a new filter from.
        if not facts.get("purifier") or connection is None:
            return None
        if getattr(connection, "connector", None) != setup.CONNECTOR_MOONRAKER:
            return None
        try:
            status = moonraker.queryObjects(
                connection,
                {
                    filtertime.KLIPPER_PURIFIER: [filtertime.PURIFIER_SECONDS],
                },
                timeout=self.PURIFIER_TIMEOUT,
                logger=self._logger,
            )
        except Exception:
            self._logger.debug("Could not read the purifier", exc_info=True)
            return None
        return filtertime.purifierSeconds((status or {}).get(filtertime.KLIPPER_PURIFIER))

    # ~~ settings dialog

    def payload(self, taskUsage=None):
        """What the settings tab shows: connection, profile, properties and parts."""
        facts = self.facts()
        profile = self.profile()
        filters = self.airFilters()
        overrides = self.overrides()
        with self._lock:
            detectedAt = self._detectedAt
        connection = getattr(self._plugin._printer, "current_connection", None)
        # Seen while the printer is read, not in what it tells at the connect.
        facts["toolChangeCounter"] = self._countsToolChanges(connection)
        extruder = profile.get("extruder") or {}
        return {
            "connected": connection is not None,
            "connector": facts.get("connector"),
            "connectorName": facts.get("connectorName"),
            "firmware": facts.get("firmware"),
            "model": facts.get("model") or profile.get("model") or None,
            "detectedAt": detectedAt.timestamp() if detectedAt else None,
            "profile": {
                "id": profile.get("id"),
                "name": profile.get("name"),
                "model": profile.get("model"),
                "tools": setup.profileTools(profile),
                "extruders": extruder.get("count"),
                "sharedNozzle": bool(extruder.get("sharedNozzle")),
                "heatedBed": bool(profile.get("heatedBed")),
                "heatedChamber": bool(profile.get("heatedChamber")),
            },
            "properties": setup.propertiesPayload(facts),
            # What the printer reports itself (Klipper), None where it cannot tell.
            "heatedBedDetected": facts.get("heatedBed"),
            "toolsDetected": facts.get("tools"),
            "chamberHeater": setup.chamberHeaterPayload(facts, overrides, profile),
            "fans": setup.fanList(facts, profile),
            "parts": setup.buildParts(
                profile,
                facts,
                self.disabled(),
                taskUsage,
                self.enabled(),
                overrides,
                filters,
            ),
            "warnings": setup.profileWarnings(profile, facts, overrides),
            "airFilters": {
                "filters": [
                    {
                        name: airFilter.get(name)
                        for name in ("id", "name", "place", "source", "ref")
                    }
                    for airFilter in filters
                ],
                "choices": setup.filterChoices(facts, profile),
                "suggestions": setup.filterSuggestions(
                    facts, profile, filters, overrides
                ),
                "printerCounterSeconds": self._purifierSeconds(connection, facts),
            },
        }
