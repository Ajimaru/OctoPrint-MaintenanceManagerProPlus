"""Job and trip counters: what the lifetime counters added since a print or a reset."""

# The job starts again with every print; the trips only when they are reset.
JOB = "job"
TRIPS = ("a", "b")
KEYS = (JOB,) + TRIPS


def core(snapshot):
    """The counters of a snapshot without its tracking start, as kept for a job or trip."""
    return {
        "printTime": snapshot["printTime"],
        "axisX": snapshot["axisX"],
        "axisY": snapshot["axisY"],
        "axisZ": snapshot["axisZ"],
        "extrusion": list(snapshot["extrusion"]),
        "heaterTime": dict(snapshot["heaterTime"]),
        "fanTime": dict(snapshot.get("fanTime") or {}),
    }


def difference(current, baseline):
    """What current counted since baseline, in the same form; nothing goes below zero.

    A counter that baseline lacks (a heater, fan or extruder reported later) counts
    from zero; one that current lacks (stored before it was counted) is left out.
    """
    baseline = baseline or {}
    baseExtrusion = baseline.get("extrusion") or []
    baseHeaters = baseline.get("heaterTime") or {}
    baseFans = baseline.get("fanTime") or {}
    return {
        "printTime": _minus(current["printTime"], baseline.get("printTime")),
        "axisX": _minus(current["axisX"], baseline.get("axisX")),
        "axisY": _minus(current["axisY"], baseline.get("axisY")),
        "axisZ": _minus(current["axisZ"], baseline.get("axisZ")),
        "extrusion": [
            _minus(mm, baseExtrusion[index] if index < len(baseExtrusion) else None)
            for index, mm in enumerate(current["extrusion"])
        ],
        "heaterTime": {
            name: _minus(seconds, baseHeaters.get(name))
            for name, seconds in current["heaterTime"].items()
        },
        "fanTime": {
            name: _minus(seconds, baseFans.get(name))
            for name, seconds in (current.get("fanTime") or {}).items()
        },
    }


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
    return {
        key: tripState(key, trips.get(key), current, trackingStarted) for key in KEYS
    }


def _minus(value, base):
    return max(value - (base or 0), 0)
