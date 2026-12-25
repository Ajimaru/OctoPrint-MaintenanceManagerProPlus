"""Job and trip counters: what the lifetime counters added since a print or a reset."""

from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    HEAD_COUNTERS,
    counterValue,
    headKey,
)

# The job starts again with every print; the trips only when they are reset.
JOB = "job"
TRIPS = ("a", "b")
KEYS = (JOB,) + TRIPS


def core(snapshot):
    """The counters of a snapshot without its tracking start, as kept for a job or
    trip."""
    result = {
        "printTime": snapshot["printTime"],
        "axisX": snapshot["axisX"],
        "axisY": snapshot["axisY"],
        "axisZ": snapshot["axisZ"],
        "extrusion": list(snapshot["extrusion"]),
        "heaterTime": dict(snapshot["heaterTime"]),
        "fanTime": dict(snapshot.get("fanTime") or {}),
        "motorTravel": dict(snapshot.get("motorTravel") or {}),
        "filterTime": dict(snapshot.get("filterTime") or {}),
    }
    if "toolChanges" in snapshot:
        result["toolChanges"] = list(snapshot["toolChanges"])
    if "filamentChanges" in snapshot:
        result["filamentChanges"] = snapshot["filamentChanges"]
    if "powerOnTime" in snapshot:
        result["powerOnTime"] = snapshot["powerOnTime"]
    if "prints" in snapshot:
        result["prints"] = snapshot["prints"]
    for field in HEAD_COUNTERS.values():
        if field in snapshot:
            result[field] = list(snapshot[field])
    return result


def difference(current, baseline):
    """What current counted since baseline, in the same form; nothing goes below zero.

    A counter that baseline lacks (a heater, fan, motor, air filter or tool head added
    later) counts from zero; one that current lacks (stored before it was counted) is
    left out.
    """
    baseline = baseline or {}
    baseExtrusion = baseline.get("extrusion")
    baseHeaters = baseline.get("heaterTime") or {}
    baseFans = baseline.get("fanTime") or {}
    baseMotors = baseline.get("motorTravel") or {}
    baseFilters = baseline.get("filterTime") or {}
    result = {
        "printTime": _minus(current["printTime"], baseline.get("printTime")),
        "axisX": _minus(current["axisX"], baseline.get("axisX")),
        "axisY": _minus(current["axisY"], baseline.get("axisY")),
        "axisZ": _minus(current["axisZ"], baseline.get("axisZ")),
        "extrusion": _listDifference(current["extrusion"], baseExtrusion),
        "heaterTime": {
            name: _minus(seconds, baseHeaters.get(name))
            for name, seconds in current["heaterTime"].items()
        },
        "fanTime": {
            name: _minus(seconds, baseFans.get(name))
            for name, seconds in (current.get("fanTime") or {}).items()
        },
        "motorTravel": {
            name: _minus(mm, baseMotors.get(name))
            for name, mm in (current.get("motorTravel") or {}).items()
        },
        "filterTime": {
            name: _minus(seconds, baseFilters.get(name))
            for name, seconds in (current.get("filterTime") or {}).items()
        },
    }
    if "toolChanges" in current:
        result["toolChanges"] = _listDifference(
            current["toolChanges"], baseline.get("toolChanges")
        )
    if "filamentChanges" in current:
        result["filamentChanges"] = _minus(
            current["filamentChanges"], baseline.get("filamentChanges")
        )
    if "powerOnTime" in current:
        result["powerOnTime"] = _minus(
            current["powerOnTime"], baseline.get("powerOnTime")
        )
    if "prints" in current:
        result["prints"] = _minus(current["prints"], baseline.get("prints"))
    for counter, field in HEAD_COUNTERS.items():
        if field in current:
            result[field] = [
                _minus(value, counterValue(baseline, headKey(counter, index)))
                for index, value in enumerate(current[field])
            ]
    return result


def tripState(key, entry, current, trackingStarted):
    """The job or a trip as shown: when it started and what it counted.

    entry is the stored row (startedAt, endedAt, baseline, final) or None. A trip
    never reset counts from the tracking start, like the lifetime counters; without
    a print so far the job is None. A job runs until it has its final counters.
    """
    if key == JOB:
        if entry is None:
            return None
        running = entry["final"] is None
        return {
            "startedAt": entry["startedAt"],
            "endedAt": entry["endedAt"],
            "running": running,
            "counters": difference(
                current if running else entry["final"], entry["baseline"]
            ),
        }
    if entry is None:
        return {"startedAt": trackingStarted, "counters": difference(current, None)}
    return {
        "startedAt": entry["startedAt"],
        "counters": difference(current, entry["baseline"]),
    }


def tripStates(trips, current, trackingStarted):
    """The job and every trip, by key; current is a counter snapshot."""
    return {key: tripState(key, trips.get(key), current, trackingStarted) for key in KEYS}


def _minus(value, base):
    return max(value - (base or 0), 0)


def _listDifference(values, base):
    """Per tool head; a head the base lacks counts from zero."""
    base = base or []
    return [
        _minus(value, base[index] if index < len(base) else None)
        for index, value in enumerate(values)
    ]
