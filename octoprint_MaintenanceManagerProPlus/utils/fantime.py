"""Fan run time: the fans a printer has and the seconds each one ran.

Each fan has an id that stays the same for the printer: the Klipper name, a fixed
name on Bambu printers, and "fan<P>" for M106/M107 on serial printers.
"""

import math
import numbers
import re

ROLE_PART = "part"
ROLE_HOTEND = "hotend"
ROLE_AUX = "aux"
ROLE_CHAMBER = "chamber"
ROLE_OTHER = "other"
# Counted unless switched off; every other fan only once switched on.
DEFAULT_ON_ROLES = (ROLE_PART, ROLE_HOTEND)

# Marlin's EXTRUDER_AUTO_FAN_TEMPERATURE, the same on Bambu printers: a hotend fan
# the firmware runs by itself is taken as running from this hotend temperature.
HOTEND_FAN_TEMPERATURE = 50.0

KLIPPER_HEATER_FAN = "heater_fan "
KLIPPER_FAN_GENERIC = "fan_generic "
KLIPPER_OTHER_FANS = ("controller_fan ", "temperature_fan ")
KLIPPER_EXTRUDER = re.compile(r"^extruder(\d*)$")
# The MCU a Klipper pin is on; pins without a prefix are on the main MCU.
KLIPPER_MAIN_MCU = "mcu"

# Bambu fans by id: role and the bpm climate attribute with the speed in percent. The
# hotend fan follows its hotend: bpm reports it as stopped in every message without it.
BAMBU_FANS = {
    "part": (ROLE_PART, "part_cooling_fan_speed_percent"),
    "aux": (ROLE_AUX, "aux_fan_speed_percent"),
    "chamber": (ROLE_CHAMBER, "exhaust_fan_speed_percent"),
    "heatbreak": (ROLE_HOTEND, "tool0"),
}
# Models with an open frame or without a chamber fan; all others have all four.
BAMBU_SMALL_MODELS = ("a1_mini", "a1", "p1p")
BAMBU_SMALL_FANS = ("part", "heatbreak")

FAN_COMMAND = re.compile(r"^\s*M(?P<code>106|107)(?!\d)(?P<params>[^;]*)", re.IGNORECASE)
FAN_INDEX = re.compile(r"\bP(?P<value>\d+)", re.IGNORECASE)
FAN_SPEED = re.compile(r"\bS(?P<value>[-+]?\d*\.?\d+)", re.IGNORECASE)
SERIAL_FAN = re.compile(r"^fan(\d+)$")
HOTEND_FAN = "hotend%d"


def fanEntry(fanId, role, tool=None, source=None, assumed=False):
    """One fan of the printer setup; source is what the connection reads it from."""
    return {
        "id": fanId,
        "role": role,
        "tool": tool,
        "source": source,
        "defaultOn": role in DEFAULT_ON_ROLES,
        "assumed": bool(assumed),
    }


def fanLabel(fan, toolCount=1):
    """Fan names as in the Maintenance tab; tool fans numbered when there are several."""
    role = fan.get("role")
    tool = fan.get("tool")
    number = ""
    if isinstance(tool, int) and (toolCount > 1 or tool > 0):
        number = " %d" % (tool + 1)
    if role == ROLE_PART:
        return "Part cooling fan" + number
    if role == ROLE_HOTEND:
        return "Hotend fan" + number
    if role == ROLE_AUX:
        return "Auxiliary fan"
    if role == ROLE_CHAMBER:
        return "Chamber fan"
    index = serialFanIndex(fan.get("id"))
    if index is not None:
        return "Fan %d" % index
    return str(fan.get("id"))


def fanToolCount(fans):
    """The number of tools the fans belong to."""
    return len({fan.get("tool") for fan in fans if isinstance(fan.get("tool"), int)})


def isFanList(value):
    """Return whether the value is a list of fan dicts with string ids."""
    return isinstance(value, list) and all(
        isinstance(entry, dict) and isinstance(entry.get("id"), str) for entry in value
    )


def isOn(speed):
    """Return whether a fan speed is a finite number above zero."""
    return (
        isinstance(speed, numbers.Real)
        and not isinstance(speed, bool)
        and math.isfinite(speed)
        and speed > 0
    )


class FanTime:
    """Seconds each fan ran, by fan id.

    The time between two updates counts for every fan that ran at the earlier one.
    An update without fans, as sent when the printer is gone, closes all intervals.
    """

    # Longest interval that counts in full; the fan state in a longer gap is unknown.
    MAX_GAP = 300.0

    def __init__(self, totals=None):
        self._totals = {name: float(seconds) for name, seconds in (totals or {}).items()}
        # (timestamp, ids of the fans that ran) of the last update
        self._last = None

    def update(self, speeds, timestamp):
        """Adds the time since the last update; timestamp must come from a monotonic
        clock.

        speeds maps fan ids to their speed (0 to 1); a fan left out counts as stopped.
        """
        speeds = {
            name: speed for name, speed in (speeds or {}).items() if isinstance(name, str)
        }
        for name in speeds:
            self._totals.setdefault(name, 0.0)

        if self._last is not None:
            lastTime, lastOn = self._last
            elapsed = min(max(0.0, timestamp - lastTime), self.MAX_GAP)
            for name in lastOn:
                self._totals[name] = self._totals.get(name, 0.0) + elapsed

        on = {name for name, speed in speeds.items() if isOn(speed)}
        self._last = (timestamp, on)

    def totals(self):
        """Seconds per fan, including fans that were reported but never ran."""
        return dict(self._totals)


# ~~ serial


def parseFanCommand(line):
    """(fan id, speed 0..1) of an M106/M107 line, else None.

    M106 without S runs the fan at full speed; S is 0 to 255 as in Marlin.
    """
    if not isinstance(line, str):
        return None
    match = FAN_COMMAND.match(line)
    if match is None:
        return None
    params = match.group("params")
    index = FAN_INDEX.search(params)
    fanId = "fan%d" % (int(index.group("value")) if index else 0)
    if match.group("code") == "107":
        return fanId, 0.0
    speed = FAN_SPEED.search(params)
    value = float(speed.group("value")) if speed else 255.0
    return fanId, min(max(value / 255.0, 0.0), 1.0)


def serialFanIndex(fanId):
    """Return the fan index of a serial fan id, or None for other ids."""
    match = SERIAL_FAN.match(fanId or "")
    return int(match.group(1)) if match else None


def serialFans(tools, seen=()):
    """The fans of a serial printer.

    The part cooling fan (M106 P0) and, per hotend, a fan the firmware runs by itself
    from the hotend temperature (assumed); further M106 fans once they were seen.
    """
    try:
        tools = max(1, int(tools))
    except (TypeError, ValueError):
        tools = 1
    fans = [fanEntry("fan0", ROLE_PART, 0, "M106 P0")]
    fans.extend(
        fanEntry(HOTEND_FAN % index, ROLE_HOTEND, index, "tool%d" % index, assumed=True)
        for index in range(tools)
    )
    indices = sorted(
        {int(index) for index in (seen or ()) if isinstance(index, int) and index > 0}
    )
    fans.extend(
        fanEntry("fan%d" % index, ROLE_OTHER, None, "M106 P%d" % index)
        for index in indices
    )
    return fans


def hotendFanSpeeds(temperatures, fans):
    """Speeds of the assumed hotend fans from one temperature update (1 or 0)."""
    speeds = {}
    for fan in fans:
        if not fan.get("assumed") or fan.get("role") != ROLE_HOTEND:
            continue
        values = (temperatures or {}).get(fan.get("source")) or {}
        actual = values.get("actual") if isinstance(values, dict) else None
        on = isOn(actual) and actual >= HOTEND_FAN_TEMPERATURE
        speeds[fan["id"]] = 1.0 if on else 0.0
    return speeds


# ~~ Bambu


def bambuFans(modelKey):
    """The fans of a Bambu model (bpm PrinterModel value); none for an unknown model."""
    if not modelKey:
        return []
    ids = BAMBU_SMALL_FANS if modelKey in BAMBU_SMALL_MODELS else tuple(BAMBU_FANS)
    fans = []
    for fanId in ids:
        role, source = BAMBU_FANS[fanId]
        tool = 0 if role in DEFAULT_ON_ROLES else None
        fans.append(fanEntry(fanId, role, tool, source, assumed=role == ROLE_HOTEND))
    return fans


def bambuFanSpeeds(climate, fans):
    """Speeds of the Bambu fans from the connector's bpm climate state; the assumed
    hotend fan is not among them."""
    speeds = {}
    for fan in fans:
        try:
            percent = getattr(climate, fan.get("source") or "", None)
        except Exception:
            percent = None
        if isinstance(percent, numbers.Real) and not isinstance(percent, bool):
            speeds[fan["id"]] = min(max(float(percent) / 100.0, 0.0), 1.0)
    return speeds


# ~~ Klipper


def _klipperMcu(pin):
    pin = str(pin or "").strip().lstrip("!^~ ")
    return pin.split(":", 1)[0].strip().lower() if ":" in pin else KLIPPER_MAIN_MCU


def _klipperTool(heater):
    match = KLIPPER_EXTRUDER.match(str(heater).strip().lower())
    if match is None:
        return None
    return int(match.group(1)) if match.group(1) else 0


def _klipperHeaters(value):
    if isinstance(value, (list, tuple)):
        return [str(entry).strip() for entry in value if str(entry).strip()]
    return [entry.strip() for entry in str(value or "").split(",") if entry.strip()]


def klipperFans(settings):
    """The fans in Klipper's configuration (configfile.settings).

    [fan] is the part cooling fan of the first tool. A [heater_fan] for exactly one
    extruder is that tool's hotend fan (heater_fan defaults to "extruder"). A
    [fan_generic] on the same tool board as exactly one hotend fan is that tool's
    part cooling fan, as on multi-tool printers. Every other fan is "other".
    """
    if not isinstance(settings, dict):
        return []

    sections = [
        name
        for name in settings
        if name == "fan"
        or name.startswith((KLIPPER_HEATER_FAN, KLIPPER_FAN_GENERIC) + KLIPPER_OTHER_FANS)
    ]

    def config(name):
        value = settings.get(name)
        return value if isinstance(value, dict) else {}

    hotendTools = {}
    for name in sections:
        if name.startswith(KLIPPER_HEATER_FAN):
            heaters = _klipperHeaters(config(name).get("heater") or "extruder")
            tools = {_klipperTool(heater) for heater in heaters}
            if len(heaters) == 1 and None not in tools:
                hotendTools[name] = tools.pop()

    # Tool boards with exactly one hotend fan; the main MCU is no tool board.
    boardTools = {}
    for name, tool in hotendTools.items():
        mcu = _klipperMcu(config(name).get("pin"))
        boardTools.setdefault(mcu, []).append(tool)
    boardTools = {
        mcu: tools[0]
        for mcu, tools in boardTools.items()
        if len(tools) == 1 and mcu != KLIPPER_MAIN_MCU
    }

    fans = []
    used = set()
    partTools = {0} if "fan" in sections else set()
    for name in sections:
        fanId = "fan" if name == "fan" else name.split(" ", 1)[1].strip()
        if fanId in used:
            fanId = name.replace(" ", "_")
        used.add(fanId)
        if name == "fan":
            fans.append(fanEntry(fanId, ROLE_PART, 0, name))
        elif name in hotendTools:
            fans.append(fanEntry(fanId, ROLE_HOTEND, hotendTools[name], name))
        elif name.startswith(KLIPPER_FAN_GENERIC):
            tool = boardTools.get(_klipperMcu(config(name).get("pin")))
            if tool is not None and tool not in partTools:
                partTools.add(tool)
                fans.append(fanEntry(fanId, ROLE_PART, tool, name))
            else:
                fans.append(fanEntry(fanId, ROLE_OTHER, None, name))
        else:
            fans.append(fanEntry(fanId, ROLE_OTHER, None, name))
    return fans


def klipperFanSpeeds(status, fans, objectNames=None):
    """Speeds of the Klipper fans from a printer.objects.query status.

    objectNames maps the lower-case section names of the configuration to the
    object names Klipper reports, which keep the case of the config file.
    """
    speeds = {}
    for fan in fans:
        source = fan.get("source") or ""
        name = (objectNames or {}).get(source, source)
        values = (status or {}).get(name)
        speed = values.get("speed") if isinstance(values, dict) else None
        if isinstance(speed, numbers.Real) and not isinstance(speed, bool):
            speeds[fan["id"]] = min(max(float(speed), 0.0), 1.0)
    return speeds
