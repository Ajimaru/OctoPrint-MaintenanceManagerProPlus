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


def nozzle(**fields):
    return {
        "id": 3,
        "name": "Nozzle 0.4",
        "ref": "",
        "status": "installed",
        "place": "tool0",
        "periods": [{"place": "tool0", "from": 1.0, "to": None, "baseline": {}}],
        **fields,
    }


def test_the_report_lists_what_the_print_added_to_installed_parts():
    stocked = nozzle(id=4, status="stock", place=None, periods=[])

    report = jobReport(JOB, [], parts=[nozzle(), stocked])

    assert report["parts"] == [
        {
            "id": 3,
            "name": "Nozzle 0.4",
            "ref": "",
            "place": "tool0",
            "metrics": {"printTime": 3600.0, "heaterTime": 3600.0, "extrusion": 30.0},
        }
    ]


def test_a_report_without_parts_lists_none():
    assert jobReport(JOB, [])["parts"] == []


def test_the_report_has_the_build_plate_the_print_asked_for():
    plate = {"bedType": "Satin", "status": "match", "partId": 2}

    assert jobReport(JOB, [], buildPlate=plate)["buildPlate"] == plate
    assert jobReport(JOB, [])["buildPlate"] is None


def test_part_tasks_move_with_the_print():
    report = jobReport(
        JOB,
        [task(1, counter="part:3:extrusion", interval=100.0)],
        parts=[nozzle()],
    )

    assert report["tasks"][0]["before"]["counterProgress"] == 1.0
    assert report["tasks"][0]["after"]["counterProgress"] == 1.3


def test_parts_with_a_price_and_a_life_report_their_cost():
    priced = nozzle(price=10.0, lifetime=36000.0, lifetimeMetric="printTime")
    unpriced = nozzle(id=5)

    report = jobReport(JOB, [], parts=[priced, unpriced], currency="€")

    assert report["parts"][0]["cost"] == 1.0
    assert "cost" not in report["parts"][1]
    assert report["partsCost"] == 1.0
    assert report["currency"] == "€"


def test_a_part_costs_nothing_beyond_its_expected_life():
    # Its life ends half way through the print: only that half costs.
    worn = nozzle(price=10.0, lifetime=5400.0, lifetimeMetric="printTime")

    assert jobReport(JOB, [], parts=[worn])["parts"][0]["cost"] == 3.3333


def test_a_report_without_part_costs_has_no_cost_fields():
    report = jobReport(JOB, [], parts=[nozzle()], currency="€")

    assert "partsCost" not in report
    assert "currency" not in report
