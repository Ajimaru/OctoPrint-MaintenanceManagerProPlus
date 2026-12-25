"""Maintenance tasks: which counters can trigger them, input checks and due state."""

import math
import numbers

from octoprint_MaintenanceManagerProPlus.utils.guides import validateGuideIds
from octoprint_MaintenanceManagerProPlus.utils.notes import validateNote

# Share of an interval from which a task is shown as due soon.
SOON = 0.9

STATUS_OK = "ok"
STATUS_SOON = "soon"
STATUS_DUE = "due"
# Order of the states; an alert is due when a task climbs in it.
STATUS_RANK = {STATUS_OK: 0, STATUS_SOON: 1, STATUS_DUE: 2}

# Counters with a fixed place in the counter snapshot; heaters follow as "heater:<name>",
# fans as "fan:<id>", motors that drive several axes as "motor:<id>", air filters as
# "filter:<id>". "extrusion" is the first tool head, the others follow as
# "extrusion:tool<n>"; tool changes as "toolChanges:tool<n>" for every head.
# Tracked parts count as "part:<id>:<metric>" (utils/parts.py); their values come
# with the counters as "partMetrics" by part id.
FIXED_COUNTERS = (
    "printTime",
    "powerOnTime",
    "prints",
    "axisX",
    "axisY",
    "axisZ",
    "extrusion",
)
HEATER_PREFIX = "heater:"
FAN_PREFIX = "fan:"
MOTOR_PREFIX = "motor:"
FILTER_PREFIX = "filter:"
PART_PREFIX = "part:"
EXTRUSION = "extrusion"
EXTRUSION_PREFIX = "extrusion:"
TOOL_CHANGES_PREFIX = "toolChanges:"
FILAMENT_CHANGES = "filamentChanges"
# Prints started, whatever their end.
PRINTS = "prints"
# How long the printer was connected, printing or not.
POWER_ON = "powerOnTime"
TOOL_PREFIX = "tool"
# Counters of the whole printer that several tool heads also count apart, as
# "<counter>:tool<n>", and their list in the counter snapshot. Where that is missing, the
# whole printer's stands for every head: with one head, and before heads were counted.
HEAD_COUNTERS = {"printTime": "toolPrintTime", PRINTS: "toolPrints"}

NAME_MAX_LENGTH = 100
# Parts a task uses: a name, how many, and a part number or shop link.
PARTS_MAX_COUNT = 30
PART_REF_MAX_LENGTH = 300
PART_QUANTITY_MAX = 10000

# Days are measured in whole minutes, so the state changes about once a minute.
DAYS_RESOLUTION = 60


class TaskValidationError(ValueError):
    """The submitted task is not valid; messages lists every problem."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


def extrusionKey(index):
    """The extrusion counter of a tool head; the first one is plain "extrusion"."""
    return EXTRUSION if index == 0 else "%s%s%d" % (EXTRUSION_PREFIX, TOOL_PREFIX, index)


def toolChangesKey(index):
    """The counter of how often a tool head was picked up."""
    return "%s%s%d" % (TOOL_CHANGES_PREFIX, TOOL_PREFIX, index)


def filterKey(filterId):
    """The run time counter of an air filter."""
    return "%s%s" % (FILTER_PREFIX, filterId)


def filterId(key):
    """The air filter id (a string) of a filter counter, or None."""
    if not isinstance(key, str) or not key.startswith(FILTER_PREFIX):
        return None
    digits = key[len(FILTER_PREFIX) :]
    if not digits.isdigit() or (len(digits) > 1 and digits[0] == "0"):
        return None
    return digits


def toolIndex(key, prefix):
    """The head number of a key like "<prefix>tool<n>", or None."""
    if not isinstance(key, str) or not key.startswith(prefix + TOOL_PREFIX):
        return None
    digits = key[len(prefix) + len(TOOL_PREFIX) :]
    if not digits.isdigit() or (len(digits) > 1 and digits[0] == "0"):
        return None
    return int(digits)


def extrusionIndex(key):
    """The head number of an extrusion counter, or None."""
    if key == EXTRUSION:
        return 0
    index = toolIndex(key, EXTRUSION_PREFIX)
    return index if index else None


def toolChangesIndex(key):
    """Return the tool index of a tool changes counter key, or None."""
    return toolIndex(key, TOOL_CHANGES_PREFIX)


def headKey(counter, index):
    """The counter of one tool head, see HEAD_COUNTERS."""
    return "%s:%s%d" % (counter, TOOL_PREFIX, index)


def wholePrinterKey(key):
    """The counter of the whole printer a tool head's one belongs to; other keys stay."""
    for counter in HEAD_COUNTERS:
        if toolIndex(key, counter + ":") is not None:
            return counter
    return key


def flatValue(values, key):
    """A value of a flat counter set (triggerValues), None if it is missing.

    A set without the counter of a tool head has the whole printer's for it.
    """
    values = values or {}
    value = values.get(key)
    if value is None:
        value = values.get(wholePrinterKey(key))
    return value if isNumber(value) else None


def flatDifference(values, baseline):
    """What every counter of a flat set counted since baseline; nothing below zero."""
    return {
        key: max(value - (flatValue(baseline, key) or 0.0), 0.0)
        for key, value in values.items()
    }


def _listValue(values, index):
    values = values or []
    return values[index] if index is not None and index < len(values) else None


def counterValue(counters, key):
    """The current value of a trigger counter, or None if the snapshot lacks it."""
    if not counters or not key:
        return None
    wholeKey = wholePrinterKey(key)
    if wholeKey != key:
        value = _listValue(
            counters.get(HEAD_COUNTERS[wholeKey]), toolIndex(key, wholeKey + ":")
        )
        if value is None:
            value = counters.get(wholeKey)
    elif key.startswith(HEATER_PREFIX):
        value = (counters.get("heaterTime") or {}).get(key[len(HEATER_PREFIX) :])
    elif key.startswith(FAN_PREFIX):
        value = (counters.get("fanTime") or {}).get(key[len(FAN_PREFIX) :])
    elif key.startswith(MOTOR_PREFIX):
        value = (counters.get("motorTravel") or {}).get(key[len(MOTOR_PREFIX) :])
    elif key.startswith(FILTER_PREFIX):
        value = (counters.get("filterTime") or {}).get(key[len(FILTER_PREFIX) :])
    elif key.startswith(PART_PREFIX):
        partId, _, metric = key[len(PART_PREFIX) :].partition(":")
        value = ((counters.get("partMetrics") or {}).get(partId) or {}).get(metric)
    elif key == EXTRUSION or key.startswith(EXTRUSION_PREFIX):
        value = _listValue(counters.get("extrusion"), extrusionIndex(key))
    elif key.startswith(TOOL_CHANGES_PREFIX):
        value = _listValue(counters.get("toolChanges"), toolChangesIndex(key))
    elif key == FILAMENT_CHANGES or key in FIXED_COUNTERS:
        value = counters.get(key)
    else:
        value = None
    return float(value) if isNumber(value) else None


def availableCounters(counters, active=None):
    """The counters a task can use: the counted ones (active, printer setup), or
    without a setup the fixed ones and every heater, fan, motor, air filter and tool
    head counted so far."""
    if active is not None:
        return list(active)
    counters = counters or {}
    heaters = sorted(counters.get("heaterTime") or {})
    fans = sorted(counters.get("fanTime") or {})
    motors = sorted(counters.get("motorTravel") or {})
    filters = sorted(counters.get("filterTime") or {}, key=_numericFirst)
    heads = len(counters.get("extrusion") or [])
    changes = len(counters.get("toolChanges") or [])
    keys = (
        list(FIXED_COUNTERS)
        + [extrusionKey(index) for index in range(1, heads)]
        + [HEATER_PREFIX + name for name in heaters]
        + [FAN_PREFIX + name for name in fans]
        + [MOTOR_PREFIX + name for name in motors]
        + [filterKey(name) for name in filters]
    )
    # Changes count only between several heads.
    if changes > 1:
        keys += [toolChangesKey(index) for index in range(changes)]
    if counters.get(FILAMENT_CHANGES):
        keys.append(FILAMENT_CHANGES)
    return keys


def _numericFirst(name):
    return (0, int(name), "") if str(name).isdigit() else (1, 0, str(name))


def triggerValues(counters):
    """Every trigger counter with a value, by trigger key, and those of each tool head
    (HEAD_COUNTERS), which only the parts there count on."""
    values = {}
    keys = availableCounters(counters)
    for counter, field in HEAD_COUNTERS.items():
        heads = len((counters or {}).get(field) or [])
        keys += [headKey(counter, index) for index in range(heads)]
    for key in keys:
        value = counterValue(counters, key)
        if value is not None:
            values[key] = value
    return values


def isNumber(value):
    """Return whether the value is a finite real number (booleans excluded)."""
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def validateTask(data, available, now=None, current=None, guides=None):
    """Checks a submitted task and returns its cleaned fields.

    available lists the counters a task may use; the counter of the task being
    edited (current) stays allowed, even if it is not reported right now.
    lastDone (a Unix timestamp, only for new tasks) must not lie after now.
    guides is the set of existing guide ids, None skips that check; a change
    that does not send guides keeps them.
    """
    if not isinstance(data, dict):
        raise TaskValidationError(["The task must be a JSON object"])
    errors = []

    name = data.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        errors.append("A name is required")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append("The name is longer than {} characters".format(NAME_MAX_LENGTH))

    counter = data.get("counter") or None
    # A counter without an interval is no trigger; the days may be enough.
    if data.get("interval") in (None, ""):
        counter = None
    interval = None
    allowed = set(available)
    if current and current.get("counter"):
        allowed.add(current["counter"])
    if counter is not None:
        if not isinstance(counter, str) or counter not in allowed:
            errors.append("Unknown counter: {}".format(counter))
        interval = data.get("interval")
        if not isNumber(interval) or interval <= 0:
            errors.append("The counter interval must be a number above zero")
            interval = None
        else:
            interval = float(interval)

    intervalDays = data.get("intervalDays")
    if intervalDays is not None:
        if (
            not isNumber(intervalDays)
            or intervalDays < 1
            or intervalDays != int(intervalDays)
        ):
            errors.append("The interval in days must be a whole number of at least 1")
            intervalDays = None
        else:
            intervalDays = int(intervalDays)

    if counter is None and data.get("intervalDays") is None:
        errors.append("A task needs a counter interval, an interval in days or both")

    durationMinutes = data.get("durationMinutes")
    if durationMinutes is not None:
        if (
            not isNumber(durationMinutes)
            or durationMinutes < 1
            or durationMinutes != int(durationMinutes)
        ):
            errors.append("The duration must be a whole number of minutes, at least 1")
            durationMinutes = None
        else:
            durationMinutes = int(durationMinutes)

    notes, notesDelta, notesHtml = validateNote(
        data, "notes", "notesDelta", "notesHtml", "notes", errors
    )

    parts = validateParts(data.get("parts"), errors)
    sendsGuides = current is None or "guides" in data
    guideIds = (
        validateGuideIds(data.get("guides"), errors, guides) if sendsGuides else None
    )
    recurring = _flag(data, "recurring", "Recurring", errors)
    alerts = _flag(data, "alerts", "Alerts", errors)

    lastDone = data.get("lastDone")
    if lastDone is not None:
        errors.extend(_checkTimestamp(lastDone, now, "last done"))

    if errors:
        raise TaskValidationError(errors)
    fields = {
        "name": name,
        "counter": counter,
        "interval": interval,
        "intervalDays": intervalDays,
        "durationMinutes": durationMinutes,
        "notes": notes,
        "notesDelta": notesDelta,
        "notesHtml": notesHtml,
        "parts": parts,
        "recurring": recurring,
        "alerts": alerts,
        "lastDone": float(lastDone) if lastDone is not None else None,
    }
    if sendsGuides:
        fields["guides"] = guideIds
    return fields


def validateParts(value, errors):
    """Checks a list of parts; returns it cleaned, an empty list if there is none."""
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append("The parts must be a list")
        return []
    if len(value) > PARTS_MAX_COUNT:
        errors.append("A list holds at most {} parts".format(PARTS_MAX_COUNT))
        return []
    parts = []
    for number, part in enumerate(value, 1):
        if not isinstance(part, dict):
            errors.append("Part {} must be a JSON object".format(number))
            continue
        name = part.get("name")
        name = name.strip() if isinstance(name, str) else ""
        if not name:
            errors.append("Part {} needs a name".format(number))
        elif len(name) > NAME_MAX_LENGTH:
            errors.append(
                "The name of part {} is longer than {} characters".format(
                    number, NAME_MAX_LENGTH
                )
            )
        quantity = part.get("quantity", 1)
        if not isNumber(quantity) or not 0 < quantity <= PART_QUANTITY_MAX:
            errors.append(
                "The quantity of part {} must be a number above zero, at most {}".format(
                    number, PART_QUANTITY_MAX
                )
            )
            quantity = 1
        ref = part.get("ref")
        if ref is None:
            ref = ""
        if not isinstance(ref, str):
            errors.append(
                "The part number or link of part {} must be text".format(number)
            )
            ref = ""
        ref = ref.strip()
        if len(ref) > PART_REF_MAX_LENGTH:
            errors.append(
                "The part number or link of part {} is longer than {} characters".format(
                    number, PART_REF_MAX_LENGTH
                )
            )
        parts.append({"name": name, "quantity": float(quantity), "ref": ref})
    return parts


def _flag(data, key, label, errors):
    # A missing flag is on.
    value = data.get(key, True)
    if value is None:
        return True
    if not isinstance(value, bool):
        errors.append("{} must be true or false".format(label))
        return True
    return value


def validateDone(data, now=None):
    """Checks a "done" request; returns (note fields, doneAt, parts).

    doneAt is a Unix timestamp or None; parts are the parts used, or None when the
    request names none, so the task's own list applies.
    """
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise TaskValidationError(["The request must be a JSON object"])
    errors = []
    note, noteDelta, noteHtml = validateNote(
        data, "note", "noteDelta", "noteHtml", "note", errors
    )
    doneAt = data.get("doneAt")
    if doneAt is not None:
        errors.extend(_checkTimestamp(doneAt, now, "done"))
    parts = data.get("parts")
    if parts is not None:
        parts = validateParts(parts, errors)
    if errors:
        raise TaskValidationError(errors)
    note = {"note": note, "noteDelta": noteDelta, "noteHtml": noteHtml}
    return note, float(doneAt) if doneAt is not None else None, parts


def _checkTimestamp(value, now, label):
    if not isNumber(value) or value <= 0:
        return ["The {} date must be a Unix timestamp".format(label)]
    # A minute of slack for clocks that differ between browser and server.
    if now is not None and value > now + 60:
        return ["The {} date lies in the future".format(label)]
    return []


def taskState(task, counters, now):
    """Due state of a task: one part per trigger, the further one decides.

    task holds counter, interval, reference, intervalDays and since (Unix
    timestamp); now is a Unix timestamp. A part whose counter is missing
    has no progress and never makes the task due; neither does one whose
    counter is switched off (counterDisabled), which is marked disabled.
    """
    parts = {"counter": None, "days": None}

    if task.get("counter") and task.get("interval"):
        disabled = bool(task.get("counterDisabled"))
        value = counterValue(counters, task["counter"])
        used = None
        progress = None
        if value is not None:
            # Whole seconds and millimetres; finer steps would only cause pushes.
            used = float(math.floor(max(0.0, value - (task.get("reference") or 0.0))))
            if not disabled:
                progress = used / task["interval"]
        progress = _roundProgress(progress)
        parts["counter"] = {
            "used": used,
            "interval": task["interval"],
            "progress": progress,
            "status": _status(progress),
        }
        if disabled:
            parts["counter"]["disabled"] = True

    if task.get("intervalDays"):
        elapsed = max(0.0, now - task["since"])
        used = math.floor(elapsed / DAYS_RESOLUTION) * DAYS_RESOLUTION
        progress = _roundProgress(used / (task["intervalDays"] * 86400.0))
        parts["days"] = {
            "used": used,
            "interval": task["intervalDays"],
            "progress": progress,
            "status": _status(progress),
        }

    known = [
        part["progress"]
        for part in parts.values()
        if part and part["progress"] is not None
    ]
    progress = max(known) if known else None
    return {**parts, "progress": progress, "status": _status(progress)}


def alertTransition(alertedStatus, status):
    """The state to alert for when a task climbs above its alerted state, else None.

    A drop is no transition: the alerted state only goes down when the task is
    changed or done, so a counter missing for a moment gives no second alert.
    """
    if STATUS_RANK.get(status, 0) > STATUS_RANK.get(alertedStatus, 0):
        return status
    return None


def _status(progress):
    if progress is not None and progress >= 1:
        return STATUS_DUE
    if progress is not None and progress >= SOON:
        return STATUS_SOON
    return STATUS_OK


def _roundProgress(value):
    return None if value is None else round(value, 3)
