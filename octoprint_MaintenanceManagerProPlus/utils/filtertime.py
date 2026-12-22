"""Air filter run time: what each filter runs on and the seconds it ran.

A filter is added by the user and runs on one source: a fan, a heater, a running
print, a Panda Breath, a counter the printer keeps itself, or a switch. Its counter
is "filter:<id>" (utils/tasks.py).
"""

import math
import numbers

from octoprint_MaintenanceManagerProPlus.utils import fantime

SOURCE_FAN = "fan"
SOURCE_HEATER = "heater"
SOURCE_PRINT = "print"
SOURCE_PANDA_BREATH = "pandaBreath"
SOURCE_PRINTER_COUNTER = "printerCounter"
SOURCE_MANUAL = "manual"
SOURCES = (
    SOURCE_FAN,
    SOURCE_HEATER,
    SOURCE_PRINT,
    SOURCE_PANDA_BREATH,
    SOURCE_PRINTER_COUNTER,
    SOURCE_MANUAL,
)
# Sources that name what they follow (a fan id, a heater name).
REF_SOURCES = (SOURCE_FAN, SOURCE_HEATER)
# Sources read from the printer; they count nothing while it is disconnected.
CONNECTION_SOURCES = (SOURCE_FAN, SOURCE_HEATER, SOURCE_PRINT, SOURCE_PRINTER_COUNTER)

# Panda Breath work modes by the code Klipper and the device report.
PANDA_MODES = {0: "standby", 1: "auto", 2: "manual", 3: "dry"}
PANDA_RUNNING_MODES = ("manual", "dry")
PANDA_AUTO = "auto"

# Klipper objects a filter can read, with their fields.
KLIPPER_PANDA = "panda_breath"
KLIPPER_PURIFIER = "purifier"
KLIPPER_FIELDS = {
    KLIPPER_PANDA: ["connected", "work_on", "work_mode", "auto_filtertemp"],
    KLIPPER_PURIFIER: ["inner_fan_work_time"],
}
PURIFIER_SECONDS = "inner_fan_work_time"

NAME_MAX_LENGTH = 100
PLACE_MAX_LENGTH = 100
MAX_HOURS = 100000

# A printer counter may run ahead of the clock by this much between two reads. Printers
# count in steps (the U1 adds 30 s every 30 s), so a step may land just after a read.
COUNTER_SLACK = 60.0

# Results of FilterTime.addReading().
READING_BASE = "base"
READING_COUNTED = "counted"
READING_UNCHANGED = "unchanged"
READING_RESET = "reset"
READING_IMPLAUSIBLE = "implausible"


class FilterValidationError(ValueError):
    """The submitted filter is not valid; messages lists every problem."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


def isNumber(value):
    """Return whether the value is a finite real number (booleans excluded)."""
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


# ~~ Panda Breath


def pandaFromKlipper(values):
    """The Panda Breath state from Klipper's panda_breath object, or None.

    Klipper answers a query for an object it does not have with empty fields.
    """
    if not isinstance(values, dict) or values.get("work_on") is None:
        return None
    code = values.get("work_mode")
    mode = (
        PANDA_MODES.get(code)
        if isinstance(code, int) and not isinstance(code, bool)
        else None
    )
    threshold = values.get("auto_filtertemp")
    return {
        "connected": values.get("connected") is not False,
        "on": _flag(values.get("work_on")),
        "mode": mode,
        "threshold": float(threshold) if isNumber(threshold) else None,
    }


def pandaFromPlugin(snapshot):
    """The Panda Breath state from a status snapshot of its OctoPrint plugin, or None."""
    if not isinstance(snapshot, dict):
        return None
    mode = snapshot.get("mode")
    threshold = snapshot.get("filter_threshold")
    return {
        "connected": bool(snapshot.get("connected")),
        "on": _flag(snapshot.get("heater_on")),
        "mode": mode if mode in PANDA_MODES.values() else None,
        "threshold": float(threshold) if isNumber(threshold) else None,
    }


def _flag(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "on")
    return bool(value)


def pandaRunning(state, bedActual):
    """Whether the Panda Breath runs its filter fan.

    Switched on, it runs in manual and dry mode; in auto mode once the bed is as warm
    as the filter threshold. The device reports no fan of its own.
    """
    if not state or not state.get("connected") or not state.get("on"):
        return False
    mode = state.get("mode")
    if mode in PANDA_RUNNING_MODES:
        return True
    if mode == PANDA_AUTO:
        threshold = state.get("threshold")
        return isNumber(threshold) and isNumber(bedActual) and bedActual >= threshold
    return False


def purifierSeconds(values):
    """The seconds the printer's purifier counted itself, or None."""
    if not isinstance(values, dict):
        return None
    seconds = values.get(PURIFIER_SECONDS)
    return float(seconds) if isNumber(seconds) and seconds >= 0 else None


# ~~ running


def isRunning(airFilter, inputs):
    """Whether a filter runs now; a printer counter counts by its readings instead.

    inputs: connected, speeds (fan id -> 0..1), heatersOn (names), printing,
    panda (state of pandaFromKlipper/pandaFromPlugin) and bedActual.
    """
    source = airFilter.get("source")
    if source == SOURCE_MANUAL:
        return bool(airFilter.get("manualOn"))
    if source == SOURCE_PANDA_BREATH:
        return pandaRunning(inputs.get("panda"), inputs.get("bedActual"))
    if not inputs.get("connected"):
        return False
    if source == SOURCE_FAN:
        return fantime.isOn((inputs.get("speeds") or {}).get(airFilter.get("ref")))
    if source == SOURCE_HEATER:
        return airFilter.get("ref") in (inputs.get("heatersOn") or ())
    if source == SOURCE_PRINT:
        return bool(inputs.get("printing"))
    return False


def runningIds(filters, inputs, counted=None):
    """The ids of the running filters; counted limits them to the counted ids."""
    return frozenset(
        str(airFilter["id"])
        for airFilter in filters
        if (counted is None or str(airFilter["id"]) in counted)
        and isRunning(airFilter, inputs)
    )


# ~~ input checks


def validateFilter(data, choices, current=None, isNew=False):
    """Checks a submitted filter and returns its cleaned fields.

    choices is what this printer offers (utils/printersetup.filterChoices); the
    source of the filter being edited (current) stays allowed. Only a new filter
    takes a replacement task: replaceAfterHours, alreadyRanHours and taskName.
    """
    if not isinstance(data, dict):
        raise FilterValidationError(["The air filter must be a JSON object"])
    choices = choices or {}
    errors = []

    name = data.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        errors.append("A name is required")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append("The name is longer than {} characters".format(NAME_MAX_LENGTH))

    place = data.get("place")
    if place is None:
        place = ""
    if not isinstance(place, str):
        errors.append("The place must be text")
        place = ""
    place = place.strip()
    if len(place) > PLACE_MAX_LENGTH:
        errors.append("The place is longer than {} characters".format(PLACE_MAX_LENGTH))

    source = data.get("source")
    ref = data.get("ref")
    keep = (
        current is not None
        and source == current.get("source")
        and (source not in REF_SOURCES or ref == current.get("ref"))
    )
    if source not in SOURCES:
        errors.append("Unknown source: {}".format(source))
        ref = None
    elif source in REF_SOURCES:
        options = choices.get("fans" if source == SOURCE_FAN else "heaters") or []
        if not isinstance(ref, str) or not ref:
            errors.append(
                "Choose the fan" if source == SOURCE_FAN else "Choose the heater"
            )
            ref = None
        elif ref not in options and not keep:
            errors.append("Unknown {}: {}".format(source, ref))
    else:
        ref = None
        if not choices.get(source) and not keep:
            errors.append("This printer offers no source {}".format(source))

    fields = {"name": name, "place": place, "source": source, "ref": ref}

    if isNew:
        replaceAfter = _hours(data, "replaceAfterHours", errors, positive=True)
        alreadyRan = _hours(data, "alreadyRanHours", errors, positive=False)
        taskName = data.get("taskName")
        taskName = taskName.strip() if isinstance(taskName, str) else ""
        if replaceAfter is not None:
            if not taskName:
                errors.append("The replacement task needs a name")
            elif len(taskName) > NAME_MAX_LENGTH:
                errors.append(
                    "The task name is longer than {} characters".format(NAME_MAX_LENGTH)
                )
        fields.update(
            {
                "replaceAfterSeconds": replaceAfter * 3600.0
                if replaceAfter is not None
                else None,
                "alreadyRanSeconds": (alreadyRan or 0.0) * 3600.0,
                "taskName": taskName or None,
            }
        )

    if errors:
        raise FilterValidationError(errors)
    return fields


def _hours(data, key, errors, positive):
    value = data.get(key)
    if value is None or value == "":
        return None
    if not isNumber(value) or value < 0 or value > MAX_HOURS or (positive and value <= 0):
        errors.append(
            "{} must be a number of hours {} {}".format(
                key, "above 0 up to" if positive else "from 0 to", MAX_HOURS
            )
        )
        return None
    return float(value)


# ~~ counting


class FilterTime:
    """Seconds each filter ran, by filter id (a string).

    A filter on a running source gets the time between two updates when it ran at
    the earlier one. A printer counter adds what the printer counted between two
    readings; base holds its last reading as (raw seconds, wall-clock time).
    """

    # Longest interval that counts in full; the state in a longer gap is unknown.
    MAX_GAP = 300.0

    def __init__(self, totals=None, bases=None):
        self._totals = {
            str(name): float(seconds) for name, seconds in (totals or {}).items()
        }
        self._bases = {
            str(name): (float(base[0]), float(base[1]))
            for name, base in (bases or {}).items()
            if isinstance(base, (list, tuple))
            and len(base) == 2
            and isNumber(base[0])
            and isNumber(base[1])
        }
        # (timestamp, ids that ran) of the last update
        self._last = None

    def update(self, on, timestamp):
        """Adds the time since the last update; timestamp must come from a monotonic
        clock."""
        if self._last is not None:
            lastTime, lastOn = self._last
            elapsed = min(max(0.0, timestamp - lastTime), self.MAX_GAP)
            for name in lastOn:
                if name in self._totals:
                    self._totals[name] += elapsed
        self._last = (timestamp, frozenset(str(name) for name in (on or ())))

    def addReading(self, name, raw, wallTime):
        """Adds what a printer counter counted since its last reading; returns what
        happened.

        The first reading only sets the base. A counter that went back was reset on
        the printer, and one that ran ahead of the clock belongs elsewhere; both only
        move the base.
        """
        name = str(name)
        if name not in self._totals or not isNumber(raw) or not isNumber(wallTime):
            return None
        base = self._bases.get(name)
        if base is not None and raw == base[0]:
            # The base keeps its time, as the next step covers all of it.
            return READING_UNCHANGED
        self._bases[name] = (float(raw), float(wallTime))
        if base is None:
            return READING_BASE
        delta = raw - base[0]
        if delta < 0:
            return READING_RESET
        if delta > max(0.0, wallTime - base[1]) + COUNTER_SLACK:
            return READING_IMPLAUSIBLE
        self._totals[name] += delta
        return READING_COUNTED

    def add(self, name, seconds=0.0):
        """Starts counting a filter; one it knows keeps its time."""
        self._totals.setdefault(str(name), float(seconds))

    def remove(self, name):
        """Forget the run time of a filter."""
        name = str(name)
        self._totals.pop(name, None)
        self._bases.pop(name, None)

    def forgetBase(self, name):
        """The next reading of this filter's printer counter starts again."""
        self._bases.pop(str(name), None)

    def totals(self):
        """Return a copy of the run time totals by filter."""
        return dict(self._totals)

    def bases(self):
        """Return a copy of the stored base values by filter."""
        return dict(self._bases)
