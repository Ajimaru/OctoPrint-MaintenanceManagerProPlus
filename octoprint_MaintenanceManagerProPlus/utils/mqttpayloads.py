"""MQTT payloads: counters, job and trips, task states and alerts."""

import time
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS


def isoDate(value):
    """ISO 8601 with the local offset; naive datetimes count as local time."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        value = datetime.fromtimestamp(value)
    return value.astimezone().isoformat(timespec="seconds")


def mqttCounters(values):
    """The counter fields of an MQTT message: seconds and millimetres."""
    return {
        "total_print_time": values["printTime"],
        "axis_movement": {
            "x": values["axisX"],
            "y": values["axisY"],
            "z": values["axisZ"],
            "e": sum(values["extrusion"]),
        },
        # Seconds with a target temperature set, by OctoPrint heater name.
        "heater_on_time": dict(values["heaterTime"]),
    }


def mqttTrips(trips):
    """The job (None before the first print) and the trips for an MQTT message."""
    job = trips.get(JOB)
    payload = {
        "job": None
        if job is None
        else {
            "started": isoDate(job["startedAt"]),
            "ended": isoDate(job["endedAt"]),
            "running": job["running"],
            **mqttCounters(job["counters"]),
        }
    }
    for key in TRIPS:
        trip = trips[key]
        payload["trip_" + key] = {
            "since": isoDate(trip["startedAt"]),
            **mqttCounters(trip["counters"]),
        }
    return payload


def countersMessage(values, trips=None):
    """The message on the state topic."""
    return {
        "tracking_started_datetime": isoDate(values["trackingStarted"]),
        **mqttCounters(values),
        **(mqttTrips(trips) if trips is not None else {}),
        "_timestamp": time.time(),
    }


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
    """What sends the tasks message at once: names, states and completions."""
    return tuple((task["id"], task["name"], taskStatus(task)) for task in states)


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
