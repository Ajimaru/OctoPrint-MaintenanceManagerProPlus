"""Maintenance report of one print: what it wore and which tasks it moved."""

from octoprint_MaintenanceManagerProPlus.utils.parts import (
    jobParts,
    jobPartsCost,
    withPartMetrics,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import taskState
from octoprint_MaintenanceManagerProPlus.utils.trips import difference

# Version of the report other plugins receive; raised when a field changes meaning.
API_VERSION = 1

STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_CANCELED = "canceled"


def _timestamp(value):
    return value.timestamp() if value else None


def _brief(state):
    counter = state.get("counter")
    return {
        "progress": state["progress"],
        "status": state["status"],
        "counterProgress": counter["progress"] if counter else None,
    }


def taskChanges(tasks, baseline, final, startedAt, endedAt):
    """The tasks whose due state the print moved, with their state before and after.

    tasks are open tasks as taskState takes them; startedAt and endedAt are Unix
    timestamps. A task counts as moved when its counter progressed or its status
    changed; a task that only follows days is listed only on a status change.
    """
    changes = []
    for task in tasks:
        before = _brief(taskState(task, baseline, startedAt))
        after = _brief(taskState(task, final, endedAt))
        if (
            before["counterProgress"] == after["counterProgress"]
            and before["status"] == after["status"]
        ):
            continue
        changes.append(
            {
                "id": task.get("id"),
                "name": task.get("name"),
                "counter": task.get("counter"),
                "before": before,
                "after": after,
            }
        )
    return changes


def jobReport(
    job,
    tasks,
    path=None,
    origin=None,
    status=None,
    parts=None,
    buildPlate=None,
    currency=None,
):
    """The report of an ended job (startedAt, endedAt, baseline, final), else None.

    parts are the tracked parts (PartService.records); the report lists what the
    print added to each part installed at its end and, for parts with a price and an
    expected life, what that cost (partsCost sums it, in currency). buildPlate is the
    plate the print file asked for (BuildPlateService.reportFor), None when unknown.
    """
    if job is None or job.get("final") is None:
        return None
    startedAt = _timestamp(job.get("startedAt"))
    endedAt = _timestamp(job.get("endedAt"))
    baseline = job["baseline"]
    final = job["final"]
    if parts:
        # Tasks on part counters move with the parts.
        baseline = withPartMetrics(baseline, parts)
        final = withPartMetrics(final, parts)
    jobPartEntries = jobParts(parts, job["baseline"], job["final"])
    report = {
        "apiVersion": API_VERSION,
        "job": {"path": path, "origin": origin, "status": status},
        "startedAt": startedAt,
        "endedAt": endedAt,
        "counters": difference(job["final"], job["baseline"]),
        "tasks": taskChanges(tasks, baseline, final, startedAt or 0, endedAt or 0),
        "parts": jobPartEntries,
        "buildPlate": buildPlate,
    }
    partsCost = jobPartsCost(jobPartEntries)
    if partsCost is not None:
        report["partsCost"] = partsCost
        report["currency"] = currency or ""
    return report
