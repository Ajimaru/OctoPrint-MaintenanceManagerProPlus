"""MQTT payloads: counters, job and trips, task states and alerts."""

import time
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils.parts import placeMetrics
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    FAN_PREFIX,
    FILAMENT_CHANGES,
    FILTER_PREFIX,
    HEATER_PREFIX,
    MOTOR_PREFIX,
    POWER_ON,
    PRINTS,
    TOOL_PREFIX,
    availableCounters,
    extrusionKey,
    toolChangesKey,
)
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS


def isoDate(value):
    """ISO 8601 with the local offset; naive datetimes count as local time."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value)
    return value.astimezone().isoformat(timespec="seconds")


def mqttCounters(values, active=None):
    """The counter fields of an MQTT message: seconds, millimetres and counts.

    active holds the counted keys (printer setup); the others are left out.
    """
    keys = set(availableCounters(values) if active is None else active)

    def counted(key):
        return key in keys

    payload = {}
    if counted("printTime"):
        payload["total_print_time"] = values["printTime"]
    if counted(POWER_ON) and POWER_ON in values:
        payload["power_on_time"] = values[POWER_ON]
    if counted(PRINTS):
        payload["prints"] = values.get(PRINTS) or 0
    axes = {}
    for axis, key in (("x", "axisX"), ("y", "axisY"), ("z", "axisZ")):
        if counted(key):
            axes[axis] = values[key]
    extrusion = values["extrusion"]
    # The first tool head; the others follow under "extrusion".
    if counted("extrusion"):
        axes["e"] = extrusion[0] if extrusion else 0.0
    if axes:
        payload["axis_movement"] = axes
    # Motors that drive several axes (CoreXY and the like), by motor id.
    motors = {
        name: mm
        for name, mm in (values.get("motorTravel") or {}).items()
        if counted(MOTOR_PREFIX + name)
    }
    if motors:
        payload["motor_travel"] = motors
    heads = {
        TOOL_PREFIX + str(index): mm
        for index, mm in enumerate(extrusion)
        if index > 0 and counted(extrusionKey(index))
    }
    if heads:
        payload["extrusion"] = heads
    # How often each tool head was picked up.
    changes = {
        TOOL_PREFIX + str(index): count
        for index, count in enumerate(values.get("toolChanges") or [])
        if counted(toolChangesKey(index))
    }
    if changes:
        payload["tool_changes"] = changes
    if counted(FILAMENT_CHANGES):
        payload["filament_changes"] = values.get(FILAMENT_CHANGES) or 0
    # Seconds with a target temperature set, by OctoPrint heater name.
    payload["heater_on_time"] = {
        name: seconds
        for name, seconds in values["heaterTime"].items()
        if counted(HEATER_PREFIX + name)
    }
    # Seconds the fan ran, by fan id (printer setup).
    payload["fan_on_time"] = {
        name: seconds
        for name, seconds in (values.get("fanTime") or {}).items()
        if counted(FAN_PREFIX + name)
    }
    # Seconds the air filter ran, by filter id.
    filters = {
        name: seconds
        for name, seconds in (values.get("filterTime") or {}).items()
        if counted(FILTER_PREFIX + name)
    }
    if filters:
        payload["filter_on_time"] = filters
    return payload


def filterSwitches(filters, active=None):
    """ON or OFF of every counted air filter run by hand, by filter id."""
    return {
        str(entry["id"]): "ON" if entry.get("manual") else "OFF"
        for entry in filters or ()
        if entry.get("manual") is not None
        and (active is None or FILTER_PREFIX + str(entry["id"]) in active)
    }


def mqttTrips(trips, active=None):
    """The job (None before the first print) and the trips for an MQTT message."""
    job = trips.get(JOB)
    payload = {
        "job": None
        if job is None
        else {
            "started": isoDate(job["startedAt"]),
            "ended": isoDate(job["endedAt"]),
            "running": job["running"],
            **mqttCounters(job["counters"], active),
        }
    }
    for key in TRIPS:
        trip = trips[key]
        payload["trip_" + key] = {
            "since": isoDate(trip["startedAt"]),
            **mqttCounters(trip["counters"], active),
        }
    return payload


# MQTT field of each part metric (utils/parts.py METRICS).
PART_METRIC_FIELDS = {
    "printTime": "print_time",
    "heaterTime": "heater_time",
    "extrusion": "extrusion",
    "travel": "travel",
    "fanTime": "fan_time",
    "toolChanges": "tool_changes",
    "filamentChanges": "filament_changes",
    "prints": "prints",
}


def mqttParts(parts):
    """The installed parts by id: name, place and what each counted at its place
    over every time it was installed."""
    result = {}
    for partId, name, place, totals in parts or ():
        entry = {"name": name, "place": place}
        totals = totals or {}
        for metric, _ in placeMetrics(place):
            if metric in totals:
                entry[PART_METRIC_FIELDS[metric]] = totals[metric]
        result[str(partId)] = entry
    return result


def countersMessage(
    values, trips=None, active=None, filters=None, maintenance=None, parts=None
):
    """The message on the state topic; filters (plugin filterInfo) give the switches,
    maintenance (True or False) the maintenance mode, parts (id, name, place, totals)
    the installed parts."""
    message = {
        "tracking_started_datetime": isoDate(values["trackingStarted"]),
        **mqttCounters(values, active),
        **(mqttTrips(trips, active) if trips is not None else {}),
    }
    switches = filterSwitches(filters, active)
    if switches:
        message["filter_switch"] = switches
    if maintenance is not None:
        message["maintenance_mode"] = "ON" if maintenance else "OFF"
    if parts:
        message["parts"] = mqttParts(parts)
    message["_timestamp"] = time.time()
    return message


def taskStatus(task):
    """ok, soon or due for an open task; completed for a finished one-time task."""
    if task.get("completed") or not task.get("state"):
        return "completed"
    return task["state"]["status"]


def tasksMessage(states, forecasts=None):
    """The message on the tasks topic: counts and every task by id."""
    forecasts = forecasts or {}
    tasks = {}
    counts = {"ok": [], "soon": [], "due": []}
    for task in states:
        status = taskStatus(task)
        if status in counts:
            counts[status].append(task["name"])
        forecast = forecasts.get(task["id"]) or {}
        tasks[str(task["id"])] = {
            "name": task["name"],
            "status": status,
            "progress": (task.get("state") or {}).get("progress")
            if status != "completed"
            else None,
            "due_at": isoDate(forecast.get("dueAt")),
            "projected": bool(forecast.get("projected")),
            "counter": task.get("counter"),
            "recurring": bool(task.get("recurring")),
            "alerts": bool(task.get("alerts")),
            "since": isoDate(task.get("since")),
            "parts": [
                {
                    "name": part.get("name"),
                    "quantity": part.get("quantity"),
                    "ref": part.get("ref") or "",
                }
                for part in task.get("parts") or []
            ],
        }
    return {
        "due": len(counts["due"]),
        "soon": len(counts["soon"]),
        "open": len(counts["ok"]) + len(counts["soon"]) + len(counts["due"]),
        "due_tasks": counts["due"],
        "soon_tasks": counts["soon"],
        "tasks": tasks,
        "_timestamp": time.time(),
    }


def tasksSignature(states):
    """What sends the tasks message at once: names, states, completions and parts."""
    return tuple(
        (
            task["id"],
            task["name"],
            taskStatus(task),
            tuple(
                (part.get("name"), part.get("quantity"), part.get("ref"))
                for part in task.get("parts") or []
            ),
        )
        for task in states
    )


def alertMessage(alert):
    """One alert; event_type makes it a Home Assistant event."""
    return {
        "event_type": alert["status"],
        "task_id": alert["id"],
        "task": alert["name"],
        "previous": alert["previous"],
        "progress": alert["progress"],
        "counter": alert["counter"],
        "alerted_at": isoDate(alert.get("alertedAt")),
        "_timestamp": time.time(),
    }
