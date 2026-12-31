"""Printer setup: the parts a printer has and the counter each part feeds.

The counted parts follow the printer profile, as OctoPrint reports temperatures
by it; the connector adds what the profile cannot say (kinematics, filament
changer, air filter, fans) and decides which counters it can feed at all.
"""

import re

from octoprint_MaintenanceManagerProPlus.utils import fantime, filtertime, kinematics
from octoprint_MaintenanceManagerProPlus.utils.heatertime import profileHeaters
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    EXTRUSION_PREFIX,
    FAN_PREFIX,
    FILAMENT_CHANGES,
    HEATER_PREFIX,
    MOTOR_PREFIX,
    POWER_ON,
    PRINTS,
    TOOL_CHANGES_PREFIX,
    extrusionKey,
    filterKey,
    toolChangesKey,
)

AUTO = "auto"

# Properties the user can set when detection gets them wrong or cannot tell.
PROPERTY_VALUES = {
    "kinematics": ("cartesian", "corexy", "delta", "other"),
    "filamentChanger": ("none", "ams", "mmu", "other"),
    "externalChamberHeater": ("none", "pandaBreath", "dragonBreath", "other"),
    "airFilter": ("none", "present"),
}
PROPERTIES = tuple(PROPERTY_VALUES)

# The chamber heater whose on-time counts as "heater:chamber". Its choices depend on
# the printer: none, the heater OctoPrint reports, the Panda Breath plugin or one of
# Klipper's heaters by name ("klipper:<name>").
CHAMBER_HEATER = "chamberHeater"
CHAMBER_NONE = "none"
CHAMBER_PRINTER = "printer"
CHAMBER_PANDA_PLUGIN = "pandaBreath"
CHAMBER_KLIPPER = "klipper"
CHAMBER_KLIPPER_PREFIX = CHAMBER_KLIPPER + ":"

DEFAULT_OVERRIDES = {**{name: AUTO for name in PROPERTIES}, CHAMBER_HEATER: AUTO}

CONNECTOR_SERIAL = "serial"
CONNECTOR_BAMBU = "bambu"
CONNECTOR_MOONRAKER = "moonraker"

# Fed by OctoPrint's G-code sent hook, which only the serial connector calls; on
# Bambu and Moonraker worked out from the print file instead. Extrusion and tool
# changes of the other heads and filament changes come the same way.
GCODE_COUNTERS = ("axisX", "axisY", "axisZ", "extrusion")
GCODE_CONNECTORS = (CONNECTOR_SERIAL, CONNECTOR_BAMBU, CONNECTOR_MOONRAKER)
FILE_CONNECTORS = (CONNECTOR_BAMBU, CONNECTOR_MOONRAKER)
REASON_CONNECTOR = "connector"
# Note on a counter taken from the print file: manual moves are not counted.
NOTE_PRINT_FILE = "printFile"
# Note on a serial printer with an SD card: its prints count only files uploaded
# through OctoPrint.
NOTE_SD_UPLOAD = "sdUpload"
# Note on the filament changes of a printer without a filament changer: it reports them.
NOTE_FILAMENT_UNLOADED = "filamentUnloaded"
# Note on the tool changes of a printer that counts them itself.
NOTE_PRINTER_COUNTER = "printerCounter"
# Note on an air filter whose source this printer does not offer (now).
NOTE_SOURCE_MISSING = "sourceMissing"

SOURCE_PROFILE = "profile"
SOURCE_PRINTER = "printer"
SOURCE_PLUGIN = "plugin"

# Klipper kinematics by the value shown here.
KLIPPER_KINEMATICS = {
    "cartesian": "cartesian",
    "limited_cartesian": "cartesian",
    "corexy": "corexy",
    "limited_corexy": "corexy",
    "hybrid_corexy": "corexy",
    "corexz": "corexy",
    "limited_corexz": "corexy",
    "hybrid_corexz": "corexy",
    "delta": "delta",
    "rotary_delta": "delta",
    "deltesian": "delta",
}
# Section prefixes of Klipper filament changers.
KLIPPER_CHANGER_PREFIXES = ("mmu", "afc", "ercf", "tradrack")
KLIPPER_FAN_PREFIXES = (
    "fan_generic ",
    "heater_fan ",
    "controller_fan ",
    "temperature_fan ",
)
KLIPPER_FILTER_WORDS = ("purifier", "filter", "nevermore", "bento", "scrubber")
EXTRUDER_SECTION = re.compile(r"^extruder\d*$")
KLIPPER_HEATER_PREFIX = "heater_generic "
# Klipper heaters of external chamber heaters: the Panda Breath's own Klipper module
# and the DragonBreath firmware's (its sensor type names it under any heater name).
KLIPPER_PANDA_HEATER = "panda_breath"
KLIPPER_DRAGON_BREATH = "dragonbreath"
# Kinds of Klipper heaters, in the order Auto picks the chamber heater.
HEATER_KIND_CHAMBER = "chamber"
HEATER_KIND_DRAGON_BREATH = "dragonBreath"
HEATER_KIND_PANDA_BREATH = "pandaBreath"
HEATER_KIND_OTHER = "other"
CHAMBER_KIND_ORDER = (
    HEATER_KIND_CHAMBER,
    HEATER_KIND_DRAGON_BREATH,
    HEATER_KIND_PANDA_BREATH,
)

# Bambu models by PrinterModel value: name, kinematics, chamber heater, nozzles.
BAMBU_MODELS = {
    "a1_mini": ("A1 mini", "cartesian", False, 1),
    "a1": ("A1", "cartesian", False, 1),
    "p1p": ("P1P", "corexy", False, 1),
    "p1s": ("P1S", "corexy", False, 1),
    "p2s": ("P2S", "corexy", False, 1),
    "x1": ("X1", "corexy", False, 1),
    "x1c": ("X1 Carbon", "corexy", False, 1),
    "x1e": ("X1E", "corexy", True, 1),
    "h2s": ("H2S", "corexy", True, 1),
    "h2d": ("H2D", "corexy", True, 2),
}
BAMBU_AMS_MODELS = {
    "ams_1": "AMS",
    "ams_lite": "AMS lite",
    "ams_2_pro": "AMS 2 Pro",
    "ams_ht": "AMS HT",
}


# Marlin's default MACHINE_TYPE, which names no model.
GENERIC_MACHINE_TYPES = ("3d printer", "unknown")


def fact(value, source, detail=None):
    """Return a detected fact with its value, source and optional detail."""
    return {"value": value, "source": source, "detail": detail}


# ~~ detection


def fromProfile(profile):
    """What the printer profile says beyond the heaters.

    A round bed means a delta; a rectangular one is taken as Cartesian, marked
    as assumed, since serial firmware does not report its kinematics. Several
    extruders on a shared nozzle mean a filament changer.
    """
    if not profile:
        return {}
    facts = {}
    volume = profile.get("volume") or {}
    if volume.get("formFactor") == "circular":
        facts["kinematics"] = fact("delta", SOURCE_PROFILE)
    else:
        facts["kinematics"] = {**fact("cartesian", SOURCE_PROFILE), "assumed": True}
    extruder = profile.get("extruder") or {}
    try:
        count = int(extruder.get("count", 1))
    except (TypeError, ValueError):
        count = 1
    shared = extruder.get("sharedNozzle") and count > 1
    facts["filamentChanger"] = fact("other" if shared else "none", SOURCE_PROFILE)
    return facts


def fromSerial(firmwareData=None, capabilities=None):
    """Facts from the firmware's M115 answer and its capability report."""
    data = firmwareData if isinstance(firmwareData, dict) else {}
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    facts = {}
    try:
        tools = int(data.get("EXTRUDER_COUNT"))
    except (TypeError, ValueError):
        tools = None
    if tools and tools > 0:
        facts["tools"] = tools
    machine = str(data.get("MACHINE_TYPE") or "").strip()
    if machine and machine.lower() not in GENERIC_MACHINE_TYPES:
        facts["model"] = machine
    if "CHAMBER_TEMPERATURE" in capabilities:
        facts["chamberHeater"] = (
            "chamber" if capabilities["CHAMBER_TEMPERATURE"] else None
        )
    if "SDCARD" in capabilities:
        facts["sdCard"] = bool(capabilities["SDCARD"])
    return facts


def serialFanFacts(profile, indices=()):
    """The fans of a serial printer: per printer profile tool, plus M106 fans seen."""
    indices = sorted(
        {int(index) for index in (indices or ()) if isinstance(index, int) and index > 0}
    )
    return {
        "fans": fantime.serialFans(profileTools(profile), indices),
        "fanIndices": indices,
    }


def fromMoonraker(settings):
    """Facts from Klipper's configuration (configfile.settings, lower-case sections)."""
    if not isinstance(settings, dict) or not settings:
        return {}
    facts = {"complete": True}

    kinematics = str((settings.get("printer") or {}).get("kinematics") or "").lower()
    if kinematics:
        facts["kinematics"] = fact(
            KLIPPER_KINEMATICS.get(kinematics, "other"), SOURCE_PRINTER, kinematics
        )

    facts["tools"] = sum(1 for name in settings if EXTRUDER_SECTION.match(name)) or None
    facts["heatedBed"] = "heater_bed" in settings

    heaters = klipperHeaters(settings)
    facts["klipperHeaters"] = heaters
    facts["chamberHeater"] = next(
        (
            heater["name"]
            for kind in CHAMBER_KIND_ORDER
            for heater in heaters
            if heater["kind"] == kind
        ),
        None,
    )

    changers = [
        name
        for name in settings
        if name.split(" ")[0].startswith(KLIPPER_CHANGER_PREFIXES)
    ]
    facts["filamentChanger"] = (
        fact("mmu", SOURCE_PRINTER, changers[0].split(" ")[0])
        if changers
        else fact("none", SOURCE_PRINTER)
    )

    kinds = {heater["kind"]: heater["name"] for heater in reversed(heaters)}
    if KLIPPER_DRAGON_BREATH in settings or HEATER_KIND_DRAGON_BREATH in kinds:
        facts["externalChamberHeater"] = fact(
            "dragonBreath",
            SOURCE_PRINTER,
            kinds.get(HEATER_KIND_DRAGON_BREATH, KLIPPER_DRAGON_BREATH),
        )
    elif KLIPPER_PANDA_HEATER in settings or HEATER_KIND_PANDA_BREATH in kinds:
        facts["externalChamberHeater"] = fact(
            "pandaBreath", SOURCE_PRINTER, KLIPPER_PANDA_HEATER
        )

    facts["fans"] = fantime.klipperFans(settings)

    filters = [
        name.split(" ", 1)[-1]
        for name in settings
        if any(word in name for word in KLIPPER_FILTER_WORDS)
        and (name == "purifier" or name.startswith(KLIPPER_FAN_PREFIXES))
    ]
    facts["airFilter"] = (
        fact("present", SOURCE_PRINTER, ", ".join(filters))
        if filters
        else fact("none", SOURCE_PRINTER)
    )
    # Klipper objects an air filter can read: the purifier's own run time counter
    # and the Panda Breath's state.
    facts["purifier"] = filtertime.KLIPPER_PURIFIER in settings
    facts["pandaBreathObject"] = filtertime.KLIPPER_PANDA in settings
    return facts


def klipperHeaterKind(name, section=None):
    """What a Klipper heater_generic is: chamber, dragonBreath, pandaBreath or other."""
    sensor = str((section or {}).get("sensor_type") or "").strip().lower()
    if name == KLIPPER_DRAGON_BREATH or sensor == KLIPPER_DRAGON_BREATH:
        return HEATER_KIND_DRAGON_BREATH
    if name == KLIPPER_PANDA_HEATER:
        return HEATER_KIND_PANDA_BREATH
    if "chamber" in name:
        return HEATER_KIND_CHAMBER
    return HEATER_KIND_OTHER


def klipperHeaters(settings):
    """Every heater_generic of Klipper's configuration: name and kind, as configured."""
    return [
        {
            "name": name[len(KLIPPER_HEATER_PREFIX) :],
            "kind": klipperHeaterKind(
                name[len(KLIPPER_HEATER_PREFIX) :],
                section if isinstance(section, dict) else None,
            ),
        }
        for name, section in (settings or {}).items()
        if isinstance(name, str)
        and name.startswith(KLIPPER_HEATER_PREFIX)
        and name[len(KLIPPER_HEATER_PREFIX) :].strip()
    ]


def bambuModel(value):
    """The bpm model key ("a1_mini") of a PrinterModel value or name."""
    if value is None:
        return None
    key = str(value).strip().lower()
    return key if key in BAMBU_MODELS else None


def fromBambu(model, capabilities=None, amsModels=None, amsConnected=None):
    """Facts from the Bambu connector: model, capabilities and AMS units.

    amsConnected is the number of AMS units the printer reports as attached, None
    where unknown. The has_ams capability only says the printer sends AMS data,
    which it does without an AMS too; it counts only without that number.
    """
    capabilities = capabilities or {}
    key = bambuModel(model)
    if key is None and not capabilities:
        return {}
    facts = {"complete": key is not None}
    if key is not None:
        name, kinematics, chamber, nozzles = BAMBU_MODELS[key]
        facts["model"] = "Bambu Lab " + name
        facts["kinematics"] = fact(kinematics, SOURCE_PRINTER)
        facts["tools"] = nozzles
        facts["chamberHeater"] = "chamber" if chamber else None
        facts["fans"] = fantime.bambuFans(key)
    if capabilities.get("has_dual_extruder"):
        facts["tools"] = 2

    names = []
    for value in amsModels or []:
        label = BAMBU_AMS_MODELS.get(str(value).lower())
        if label and label not in names:
            names.append(label)
    if names:
        facts["filamentChanger"] = fact("ams", SOURCE_PRINTER, ", ".join(names))
    elif amsConnected is not None:
        facts["filamentChanger"] = fact(
            "ams" if amsConnected > 0 else "none", SOURCE_PRINTER
        )
    elif capabilities.get("has_ams"):
        facts["filamentChanger"] = fact("ams", SOURCE_PRINTER)
    elif key is not None:
        facts["filamentChanger"] = fact("none", SOURCE_PRINTER)

    if capabilities.get("has_air_filtration"):
        facts["airFilter"] = fact("present", SOURCE_PRINTER)
    elif key is not None and capabilities:
        facts["airFilter"] = fact("none", SOURCE_PRINTER)
    return facts


def fromPandaBreathPlugin(configured):
    """A Panda Breath set up in the OctoPrint-PandaBreath plugin."""
    if not configured:
        return {}
    return {"externalChamberHeater": fact("pandaBreath", SOURCE_PLUGIN)}


def mergeFacts(*parts):
    """Later facts win, except that a printer source beats a plugin source."""
    facts = {}
    for part in parts:
        for key, value in (part or {}).items():
            old = facts.get(key)
            if (
                isinstance(old, dict)
                and isinstance(value, dict)
                and old.get("source") == SOURCE_PRINTER
                and value.get("source") == SOURCE_PLUGIN
            ):
                facts[key] = {**old, "plugin": True}
                continue
            if (
                isinstance(old, dict)
                and isinstance(value, dict)
                and old.get("source") == SOURCE_PLUGIN
                and value.get("source") == SOURCE_PRINTER
            ):
                facts[key] = {**value, "plugin": True}
                continue
            facts[key] = value
    return facts


# ~~ parts and counters


def cleanOverrides(overrides):
    """The stored overrides with unknown values replaced by auto.

    A chamber heater picked by name stays, even while this printer has no such
    heater; the setup then says it is missing.
    """
    overrides = overrides if isinstance(overrides, dict) else {}
    clean = {}
    for name, values in PROPERTY_VALUES.items():
        value = overrides.get(name)
        clean[name] = value if value in values else AUTO
    chamber = overrides.get(CHAMBER_HEATER)
    clean[CHAMBER_HEATER] = chamber if isChamberChoice(chamber) else AUTO
    return clean


def isChamberChoice(value):
    """Whether value is a chamber heater choice of any printer (auto excluded)."""
    if not isinstance(value, str):
        return False
    if value in (CHAMBER_NONE, CHAMBER_PRINTER, CHAMBER_PANDA_PLUGIN):
        return True
    return value.startswith(CHAMBER_KLIPPER_PREFIX) and bool(
        value[len(CHAMBER_KLIPPER_PREFIX) :].strip()
    )


def cleanDisabled(disabled):
    """Return the disabled counters as set of strings; anything else counts as none."""
    if not isinstance(disabled, (list, tuple, set)):
        return set()
    return {key for key in disabled if isinstance(key, str)}


# Same shape: the counters switched on that are off by default.
cleanEnabled = cleanDisabled

FAN_ROLE_ORDER = (
    fantime.ROLE_PART,
    fantime.ROLE_HOTEND,
    fantime.ROLE_AUX,
    fantime.ROLE_CHAMBER,
    fantime.ROLE_OTHER,
)


def fanList(facts, profile=None):
    """The fans of the facts, tool fans by tool first, then the others as found.

    A serial printer's hotend fans follow the printer profile, so with a profile
    they are worked out from it. Facts stored by versions before fans were counted
    hold names only; they count as no fans until the printer is detected again.
    """
    facts = facts or {}
    if facts.get("connector") == CONNECTOR_SERIAL and profile:
        fans = serialFanFacts(profile, facts.get("fanIndices"))["fans"]
    else:
        fans = facts.get("fans")
    if not fantime.isFanList(fans):
        return []

    def order(item):
        index, fan = item
        tool = fan.get("tool")
        role = fan.get("role")
        return (
            tool is None,
            tool if isinstance(tool, int) else 0,
            FAN_ROLE_ORDER.index(role) if role in FAN_ROLE_ORDER else len(FAN_ROLE_ORDER),
            index,
        )

    return [fan for _, fan in sorted(enumerate(fans), key=order)]


# ~~ air filters

HEATER_ORDER = {"bed": 1, "chamber": 2}


def _heaterOrder(name):
    if name.startswith("tool") and name[4:].isdigit():
        return (0, int(name[4:]))
    return (HEATER_ORDER.get(name, 3), 0)


def filterChoices(facts, profile=None):
    """The sources an air filter can run on with this printer.

    fans and heaters list what a fan or heater source may name; the other sources
    map to whether this printer offers them.
    """
    facts = facts or {}
    heater = propertiesPayload(facts)["externalChamberHeater"]
    panda = heater["value"] == "pandaBreath" and bool(
        facts.get("pandaBreathObject")
        or heater["source"] == SOURCE_PLUGIN
        or heater["plugin"]
    )
    return {
        "fans": [fan["id"] for fan in fanList(facts, profile)],
        "heaters": sorted(profileHeaters(profile) or {"tool0"}, key=_heaterOrder),
        filtertime.SOURCE_PRINT: True,
        filtertime.SOURCE_MANUAL: True,
        filtertime.SOURCE_PANDA_BREATH: panda,
        filtertime.SOURCE_PRINTER_COUNTER: bool(facts.get("purifier")),
    }


def filterSourceAvailable(airFilter, choices):
    """Whether this printer offers what the filter runs on."""
    source = airFilter.get("source")
    if source == filtertime.SOURCE_FAN:
        return airFilter.get("ref") in (choices.get("fans") or ())
    if source == filtertime.SOURCE_HEATER:
        return airFilter.get("ref") in (choices.get("heaters") or ())
    return bool(choices.get(source))


def filterSuggestions(facts, profile=None, filters=(), overrides=None):
    """Air filters the printer reports, with the source to count them by.

    kind tells the UI how to name one: purifier (the printer's own counter), filterFan
    (a Klipper fan named like a filter), exhaust (a Bambu printer's chamber fan) or
    pandaBreath. A suggestion goes once a filter runs on its source; none are made
    while the air filter property is set to none.
    """
    facts = facts or {}
    if cleanOverrides(overrides).get("airFilter") == "none":
        return []
    choices = filterChoices(facts, profile)
    filters = list(filters or ())
    taken = {(entry.get("source"), entry.get("ref")) for entry in filters}
    takenSources = {entry.get("source") for entry in filters}
    suggestions = []

    def add(kind, source, ref=None, detail=None):
        if ref is None and source in takenSources:
            return
        if ref is not None and (source, ref) in taken:
            return
        suggestions.append(
            {
                "key": "%s:%s" % (source, ref or ""),
                "kind": kind,
                "source": source,
                "ref": ref,
                "detail": detail,
            }
        )

    if choices[filtertime.SOURCE_PRINTER_COUNTER]:
        add("purifier", filtertime.SOURCE_PRINTER_COUNTER, detail="purifier")
    for fan in fanList(facts, profile):
        section = str(fan.get("source") or "").lower()
        if section.startswith(KLIPPER_FAN_PREFIXES) and any(
            word in section for word in KLIPPER_FILTER_WORDS
        ):
            add("filterFan", filtertime.SOURCE_FAN, fan["id"], section)
    airFilter = propertiesPayload(facts)["airFilter"]
    if (
        facts.get("connector") == CONNECTOR_BAMBU
        and airFilter["value"] == "present"
        and airFilter["source"] == SOURCE_PRINTER
        and "chamber" in choices["fans"]
    ):
        add("exhaust", filtertime.SOURCE_FAN, "chamber")
    if choices[filtertime.SOURCE_PANDA_BREATH]:
        add("pandaBreath", filtertime.SOURCE_PANDA_BREATH)
    return suggestions


# ~~ chamber heater


def pandaPluginConfigured(facts):
    """Whether a Panda Breath is set up in the OctoPrint-PandaBreath plugin."""
    heater = (facts or {}).get("externalChamberHeater")
    return (
        isinstance(heater, dict)
        and heater.get("value") == "pandaBreath"
        and (heater.get("source") == SOURCE_PLUGIN or bool(heater.get("plugin")))
    )


def _klipperHeaterList(facts):
    # Klipper's heaters, or None where Klipper's configuration was not read.
    heaters = (facts or {}).get("klipperHeaters")
    if not isinstance(heaters, list):
        return None
    return [
        heater
        for heater in heaters
        if isinstance(heater, dict) and isinstance(heater.get("name"), str)
    ]


def chamberHeaterChoices(facts):
    """The chamber heaters this printer offers, as override values (without auto).

    The printer's own heater is what OctoPrint reports as "chamber"; on Klipper its
    heaters are read by name instead, since the Moonraker connector reports only one
    named "chamber".
    """
    choices = [CHAMBER_NONE]
    heaters = _klipperHeaterList(facts)
    if heaters is None:
        choices.append(CHAMBER_PRINTER)
    if pandaPluginConfigured(facts):
        choices.append(CHAMBER_PANDA_PLUGIN)
    for heater in heaters or ():
        choices.append(CHAMBER_KLIPPER_PREFIX + heater["name"])
    return choices


def autoChamberHeater(facts, profile=None):
    """The chamber heater Auto counts.

    Klipper's chamber heater as detected; elsewhere the printer's own heater where the
    printer profile has a heated chamber or the Bambu model has one (a serial
    firmware reports a chamber sensor, not a heater); else a Panda Breath set up in
    its plugin.
    """
    facts = facts or {}
    heaters = _klipperHeaterList(facts)
    if heaters is not None:
        names = {heater["name"] for heater in heaters}
        if facts.get("chamberHeater") in names:
            return CHAMBER_KLIPPER_PREFIX + facts["chamberHeater"]
    elif (profile or {}).get("heatedChamber") or (
        facts.get("connector") == CONNECTOR_BAMBU and facts.get("chamberHeater")
    ):
        return CHAMBER_PRINTER
    if pandaPluginConfigured(facts):
        return CHAMBER_PANDA_PLUGIN
    return CHAMBER_NONE


def chamberHeaterSource(facts, overrides=None, profile=None):
    """The chamber heater counted: the choice in use and where it is read from.

    kind is printer (OctoPrint's temperature updates), klipper (read by name), pandaBreath
    (the plugin's status) or None; missing marks a choice this printer does not offer.
    external tells whether it is a Panda Breath or DragonBreath.
    """
    override = cleanOverrides(overrides)[CHAMBER_HEATER]
    value = override if override != AUTO else autoChamberHeater(facts, profile)
    missing = value not in chamberHeaterChoices(facts)
    kind = None
    name = None
    external = False
    if not missing:
        if value == CHAMBER_PRINTER:
            kind = CHAMBER_PRINTER
        elif value == CHAMBER_PANDA_PLUGIN:
            kind = CHAMBER_PANDA_PLUGIN
            external = True
        elif value.startswith(CHAMBER_KLIPPER_PREFIX):
            kind = CHAMBER_KLIPPER
            name = value[len(CHAMBER_KLIPPER_PREFIX) :]
            heaterKind = next(
                (
                    heater["kind"]
                    for heater in _klipperHeaterList(facts) or ()
                    if heater["name"] == name
                ),
                None,
            )
            external = heaterKind in (HEATER_KIND_PANDA_BREATH, HEATER_KIND_DRAGON_BREATH)
    return {
        "value": value,
        "manual": override != AUTO,
        "kind": kind,
        "name": name,
        "missing": missing,
        "external": external,
    }


def chamberHeaterPayload(facts, overrides=None, profile=None):
    """The chamber heater for the settings tab: choices, detected value and the one in
    use."""
    source = chamberHeaterSource(facts, overrides, profile)
    return {
        **source,
        "override": cleanOverrides(overrides)[CHAMBER_HEATER],
        "detected": autoChamberHeater(facts, profile),
        "choices": chamberHeaterChoices(facts),
        "heaters": {
            heater["name"]: heater.get("kind")
            for heater in _klipperHeaterList(facts) or ()
        },
    }


def isGcodeCounter(key):
    """Whether the counter is worked out from G-code, sent or in the print file."""
    return (
        key in GCODE_COUNTERS
        or key == FILAMENT_CHANGES
        or key.startswith(MOTOR_PREFIX)
        or key.startswith(EXTRUSION_PREFIX)
        or key.startswith(TOOL_CHANGES_PREFIX)
    )


def counterAvailable(key, connector):
    """Whether this connection can feed the counter; an unknown one feeds all."""
    if not isGcodeCounter(key):
        return True
    if connector and connector not in GCODE_CONNECTORS:
        return False
    # A Bambu file names filament slots only, never the nozzle.
    if connector == CONNECTOR_BAMBU and (
        key.startswith(EXTRUSION_PREFIX) or key.startswith(TOOL_CHANGES_PREFIX)
    ):
        return False
    return True


def counterNote(key, connector, facts=None):
    """What to know about where the counter comes from on this connection, or None."""
    if not isGcodeCounter(key) and not _isSerialFanCounter(key, connector):
        return None
    if key.startswith(TOOL_CHANGES_PREFIX) and (facts or {}).get("toolChangeCounter"):
        return NOTE_PRINTER_COUNTER
    if connector in FILE_CONNECTORS:
        return NOTE_PRINT_FILE
    # Shown unless the firmware reports that it has no SD card.
    if connector == CONNECTOR_SERIAL and (facts or {}).get("sdCard") is not False:
        return NOTE_SD_UPLOAD
    return None


def _isSerialFanCounter(key, connector):
    """Whether the counter is a fan of a serial printer switched by M106/M107."""
    return (
        connector == CONNECTOR_SERIAL
        and key.startswith(FAN_PREFIX)
        and fantime.serialFanIndex(key[len(FAN_PREFIX) :]) is not None
    )


def effectiveProperty(facts, overrides, name):
    """A property's value: the user's choice, else as detected (see propertiesPayload)."""
    value = cleanOverrides(overrides).get(name, AUTO)
    if value != AUTO:
        return value
    return propertiesPayload(facts)[name]["value"]


def hasFilamentChanger(facts, overrides=None):
    """Return whether the printer has a filament changer, overrides included."""
    return effectiveProperty(facts, overrides, "filamentChanger") not in (None, "none")


def countsUnloading(facts, overrides=None):
    """Whether each filament unloading the printer reports is a filament change: on a
    Bambu printer known to have no filament changer, whose print files name no slots."""
    facts = facts or {}
    isKnown = "filamentChanger" in facts or (
        cleanOverrides(overrides).get("filamentChanger", AUTO) != AUTO
    )
    return (
        facts.get("connector") == CONNECTOR_BAMBU
        and isKnown
        and not hasFilamentChanger(facts, overrides)
    )


def motorModel(facts, overrides=None):
    """The motor model for the odometer (utils/kinematics.py), None for axes only.

    Klipper's own kinematics name tells CoreXZ and hybrid kinematics apart from
    CoreXY; it is used as long as the kinematics in use is the detected one.
    """
    detected = propertiesPayload(facts)["kinematics"]
    value = effectiveProperty(facts, overrides, "kinematics")
    detail = None
    if value == detected["value"] and detected["source"] == SOURCE_PRINTER:
        detail = detected["detail"]
    return kinematics.modelOf(value, detail)


def toolConfig(profile, facts, overrides=None):
    """(tool heads, filament changer) for the odometer, see Odometer.setTools()."""
    return profileTools(profile), hasFilamentChanger(facts, overrides)


def countedHeads(profile, facts):
    """How many tool heads count print time and prints apart, 0 for none.

    Takes several heads and a connection that tells which one prints: a Bambu print file
    names filament slots only, never the nozzle.
    """
    tools = profileTools(profile)
    connector = (facts or {}).get("connector")
    if tools < 2 or not counterAvailable(extrusionKey(1), connector) or not connector:
        return 0
    return tools


def profileTools(profile):
    """Return the number of tool heads of a printer profile; a shared nozzle counts as
    1.
    """
    extruder = (profile or {}).get("extruder") or {}
    try:
        count = max(1, int(extruder.get("count", 1)))
    except (TypeError, ValueError):
        count = 1
    return 1 if extruder.get("sharedNozzle") else count


def buildParts(
    profile,
    facts,
    disabled=(),
    taskUsage=None,
    enabled=(),
    overrides=None,
    filters=(),
):
    """The counted parts with their counters, in display order.

    Each counter: key, available (the connection feeds it), reason when not,
    note on where a counter comes from on this connection, defaultOn, enabled
    (available and switched on) and the number of open tasks on it; a motor counter
    also has the axes it follows (formula), an air filter counter its filter. A
    counter that is on by default is switched on unless in disabled, one that is off
    by default only when in enabled. The air filter part is always there, so filters
    can be added.
    """
    facts = facts or {}
    disabled = cleanDisabled(disabled)
    enabled = cleanEnabled(enabled)
    taskUsage = taskUsage or {}
    connector = facts.get("connector")
    heaters = profileHeaters(profile) or {"tool0"}

    def counter(key, defaultOn=True, **extra):
        available = counterAvailable(key, connector)
        switchedOn = key not in disabled if defaultOn else key in enabled
        return {
            "key": key,
            "available": available,
            "reason": None if available else REASON_CONNECTOR,
            "note": counterNote(key, connector, facts),
            "defaultOn": defaultOn,
            "enabled": available and switchedOn,
            "tasks": int(taskUsage.get(key, 0)),
            **extra,
        }

    motion = [counter("axisX"), counter("axisY"), counter("axisZ")]
    for motor, coefficients in kinematics.motors(motorModel(facts, overrides)):
        motion.append(
            counter(MOTOR_PREFIX + motor, formula=kinematics.formula(coefficients))
        )
    tools = profileTools(profile)
    whole = [counter("printTime"), counter(POWER_ON), counter(PRINTS)]
    unloading = []
    if countsUnloading(facts, overrides):
        unloading.append(counter(FILAMENT_CHANGES, note=NOTE_FILAMENT_UNLOADED))
    # With several heads the printer's stage does not tell which one it unloads.
    if tools > 1:
        whole += unloading
    parts = [
        {
            "key": "printer",
            "source": SOURCE_PROFILE,
            "detail": facts.get("model") or (profile or {}).get("model") or None,
            "counters": whole,
        },
        {
            "key": "motion",
            "source": SOURCE_PROFILE,
            "detail": None,
            "counters": motion,
        },
    ]
    for index in range(tools):
        counters = []
        name = "tool%d" % index
        if name in heaters:
            counters.append(counter(HEATER_PREFIX + name))
        counters.append(counter(extrusionKey(index)))
        # A head is picked up only where there are several.
        if tools > 1:
            counters.append(counter(toolChangesKey(index)))
        else:
            counters += unloading
        parts.append(
            {
                "key": name,
                "index": index,
                "source": SOURCE_PROFILE,
                "detail": None,
                "counters": counters,
            }
        )
    if "bed" in heaters:
        parts.append(
            {
                "key": "bed",
                "source": SOURCE_PROFILE,
                "detail": None,
                "counters": [counter(HEATER_PREFIX + "bed")],
            }
        )
    chamber = chamberHeaterSource(facts, overrides, profile)
    if chamber["kind"] is not None or chamber["missing"]:
        source = SOURCE_PROFILE
        if chamber["kind"] == CHAMBER_KLIPPER or (
            chamber["kind"] == CHAMBER_PRINTER and connector == CONNECTOR_BAMBU
        ):
            source = SOURCE_PRINTER
        elif chamber["kind"] == CHAMBER_PANDA_PLUGIN:
            source = SOURCE_PLUGIN
        parts.append(
            {
                "key": "chamber",
                "source": source,
                "detail": chamber["name"],
                "heater": chamber["kind"],
                "missing": chamber["missing"],
                # A chosen heater this printer lacks counts nothing.
                "counters": []
                if chamber["missing"]
                else [counter(HEATER_PREFIX + "chamber")],
            }
        )
    # Bambu selects filament slots on every nozzle; elsewhere only one nozzle takes
    # filament from a changer.
    if hasFilamentChanger(facts, overrides) and (
        tools == 1 or connector == CONNECTOR_BAMBU
    ):
        parts.append(
            {
                "key": "filamentChanger",
                "source": SOURCE_PRINTER,
                "detail": None,
                "counters": [counter(FILAMENT_CHANGES)],
            }
        )
    fans = fanList(facts, profile)
    if fans:
        parts.append(
            {
                "key": "fans",
                "source": SOURCE_PRINTER,
                "detail": None,
                "counters": [
                    counter(
                        FAN_PREFIX + fan["id"],
                        defaultOn=bool(fan.get("defaultOn")),
                        assumed=bool(fan.get("assumed")),
                    )
                    for fan in fans
                ],
            }
        )
    choices = filterChoices(facts, profile)
    filterCounters = []
    for airFilter in filters or ():
        entry = counter(
            filterKey(airFilter["id"]),
            filter={
                name: airFilter.get(name)
                for name in ("id", "name", "place", "source", "ref")
            },
        )
        # A filter stays counted when its source is gone for now; it shows why it stands.
        if not filterSourceAvailable(airFilter, choices):
            entry["note"] = NOTE_SOURCE_MISSING
        filterCounters.append(entry)
    parts.append(
        {
            "key": "airFilter",
            "source": None,
            "detail": None,
            "counters": filterCounters,
        }
    )
    return parts


def activeCounters(profile, facts, disabled=(), enabled=(), overrides=None, filters=()):
    """The keys of every counter that is counted, shown and published."""
    return [
        entry["key"]
        for part in buildParts(
            profile,
            facts,
            disabled,
            enabled=enabled,
            overrides=overrides,
            filters=filters,
        )
        for entry in part["counters"]
        if entry["enabled"]
    ]


def profileWarnings(profile, facts, overrides=None):
    """Where the printer reports other parts than the printer profile declares."""
    facts = facts or {}
    profile = profile or {}
    warnings = []
    tools = facts.get("tools")
    extruder = profile.get("extruder") or {}
    if (
        isinstance(tools, int)
        and tools != profileTools(profile)
        and not (extruder.get("sharedNozzle") and tools == 1)
    ):
        warnings.append(
            {"kind": "tools", "detected": tools, "profile": profileTools(profile)}
        )
    if facts.get("heatedBed") is True and not profile.get("heatedBed"):
        warnings.append({"kind": "heatedBed", "detected": True, "profile": False})
    if facts.get("heatedBed") is False and profile.get("heatedBed"):
        warnings.append({"kind": "heatedBed", "detected": False, "profile": True})
    if facts.get("chamberHeater") and not profile.get("heatedChamber"):
        counted = chamberHeaterSource(facts, overrides, profile)["kind"] is not None
        warnings.append(
            {
                "kind": "heatedChamber",
                "detected": True,
                "profile": False,
                "counted": counted,
            }
        )
    return warnings


def propertiesPayload(facts):
    """Every property as detected: value, source, detail and whether it is assumed.

    Kinematics nobody reported is unknown (value None); a part nobody reported
    is taken as not present (value "none" without a source).
    """
    facts = facts or {}
    result = {}
    for name in PROPERTIES:
        entry = facts.get(name)
        if isinstance(entry, dict) and entry.get("value") in PROPERTY_VALUES[name]:
            result[name] = {
                "value": entry["value"],
                "source": entry.get("source"),
                "detail": entry.get("detail"),
                "plugin": bool(entry.get("plugin")),
                "assumed": bool(entry.get("assumed")),
            }
        else:
            result[name] = {
                "value": None if name == "kinematics" else "none",
                "source": None,
                "detail": None,
                "plugin": False,
                "assumed": False,
            }
    return result
