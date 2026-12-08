"""Tests for the maintenance report of one print."""

from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils.jobreport import (
    API_VERSION,
    STATUS_CANCELED,
    jobReport,
    taskChanges,
)

STARTED = datetime(2026, 12, 8, 10, 0, 0)
ENDED = datetime(2026, 12, 8, 11, 0, 0)
DAY = 86400.0

BASELINE = {
    "printTime": 3600,
    "axisX": 1000.0,
    "axisY": 800.0,
    "axisZ": 10.0,
    "extrusion": [100.0],
    "heaterTime": {"tool0": 4000, "bed": 5000},
    "fanTime": {},
    "motorTravel": {},
    "filterTime": {},
}
FINAL = {
    **BASELINE,
    "printTime": 7200,
    "axisX": 1500.0,
    "extrusion": [130.0],
    "heaterTime": {"tool0": 7600, "bed": 8600},
}
JOB = {"startedAt": STARTED, "endedAt": ENDED, "baseline": BASELINE, "final": FINAL}


def task(taskId, **fields):
    return {
        "id": taskId,
        "name": "Task %d" % taskId,
        "counter": None,
        "interval": None,
        "reference": 0.0,
        "intervalDays": None,
        "since": STARTED.timestamp(),
        **fields,
    }


def test_the_report_has_the_job_and_what_the_print_counted():
    report = jobReport(JOB, [], path="a/b.gcode", origin="local", status="success")

    assert report["apiVersion"] == API_VERSION
    assert report["job"] == {"path": "a/b.gcode", "origin": "local", "status": "success"}
    assert report["startedAt"] == STARTED.timestamp()
    assert report["endedAt"] == ENDED.timestamp()
    assert report["counters"]["printTime"] == 3600
    assert report["counters"]["axisX"] == 500.0
    assert report["counters"]["axisY"] == 0.0
    assert report["counters"]["extrusion"] == [30.0]
    assert report["counters"]["heaterTime"] == {"tool0": 3600, "bed": 3600}
    assert report["tasks"] == []


def test_a_running_or_missing_job_has_no_report():
    assert jobReport(None, []) is None
    assert jobReport({**JOB, "final": None}, []) is None


def test_a_counter_task_the_print_moved_is_listed_before_and_after():
    tasks = [task(1, counter="printTime", interval=8000)]

    changes = taskChanges(tasks, BASELINE, FINAL, STARTED.timestamp(), ENDED.timestamp())

    assert changes == [
        {
            "id": 1,
            "name": "Task 1",
            "counter": "printTime",
            "before": {"progress": 0.45, "status": "ok", "counterProgress": 0.45},
            "after": {"progress": 0.9, "status": "soon", "counterProgress": 0.9},
        }
    ]


def test_a_task_on_a_counter_the_print_did_not_move_is_left_out():
    tasks = [task(1, counter="axisY", interval=10000)]

    assert (
        taskChanges(tasks, BASELINE, FINAL, STARTED.timestamp(), ENDED.timestamp()) == []
    )


def test_a_days_task_is_listed_only_when_its_status_changes():
    unchanged = task(1, intervalDays=30, since=STARTED.timestamp() - 2 * DAY)
    becameDue = task(2, intervalDays=1, since=ENDED.timestamp() - DAY - 1800)

    changes = taskChanges(
        [unchanged, becameDue], BASELINE, FINAL, STARTED.timestamp(), ENDED.timestamp()
    )

    assert [change["id"] for change in changes] == [2]
    assert changes[0]["before"]["status"] == "soon"
    assert changes[0]["after"]["status"] == "due"
    assert changes[0]["after"]["counterProgress"] is None


def test_a_task_on_a_counter_the_snapshot_lacks_is_left_out():
    tasks = [task(1, counter="heater:chamber", interval=100)]

    assert (
        taskChanges(tasks, BASELINE, FINAL, STARTED.timestamp(), ENDED.timestamp()) == []
    )


def test_the_report_lists_the_moved_tasks():
    tasks = [task(1, counter="extrusion", interval=1000)]

    report = jobReport(JOB, tasks, status=STATUS_CANCELED)

    assert report["job"]["status"] == STATUS_CANCELED
    assert [change["id"] for change in report["tasks"]] == [1]
