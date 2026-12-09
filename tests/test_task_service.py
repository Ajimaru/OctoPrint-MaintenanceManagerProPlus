"""Tests for TaskService: references, day intervals, the log and state pushes."""

from datetime import datetime

import pytest

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services.TaskService import (
    TaskCompleted,
    TaskNotFound,
    TaskService,
    TaskValidationError,
)

DAY = 86400.0
NOW = 1_800_000_000.0


class FakeTracking:
    """Stands in for TrackingService; tests set the counters directly."""

    def __init__(self):
        self.counters = {
            "trackingStarted": datetime(2026, 11, 28, 19, 7),
            "printTime": 3600,
            "axisX": 0.0,
            "axisY": 0.0,
            "axisZ": 0.0,
            "extrusion": [100.0],
            "heaterTime": {"tool0": 4000},
        }

    def getCounters(self):
        return dict(self.counters)


class FakeClock:
    def __init__(self):
        self.value = NOW

    def __call__(self):
        return self.value


def payload(counters):
    return {"printTime": counters["printTime"]}


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def tracking():
    return FakeTracking()


@pytest.fixture
def make_service(tmp_path, tracking, clock):
    """A service on a real SQLite database; a second call acts as a restart."""

    def make():
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
        service = TaskService(database, tracking, clock=clock)
        service.initialize()
        return service

    return make


def nozzle(**changes):
    return {"name": "Nozzle", "counter": "heater:tool0", "interval": 3600, **changes}


def only(service):
    states = service.states()
    assert len(states) == 1
    return states[0]


def test_a_new_task_counts_from_now(make_service, tracking):
    service = make_service()
    task = service.create(nozzle(intervalDays=30))

    assert task["reference"] == 4000.0
    assert task["since"] == datetime.fromtimestamp(NOW)
    tracking.counters["heaterTime"] = {"tool0": 4900}
    assert only(service)["state"]["counter"]["progress"] == 0.25


def test_last_done_moves_only_the_day_interval_back(make_service, clock):
    service = make_service()
    task = service.create(nozzle(intervalDays=10, lastDone=NOW - 9 * DAY))

    assert task["reference"] == 4000.0
    state = only(service)["state"]
    assert state["counter"]["progress"] == 0.0
    assert state["days"]["progress"] == 0.9
    assert state["status"] == "soon"


def test_tasks_survive_a_restart(make_service):
    make_service().create(nozzle())
    assert [task["name"] for task in make_service().states()] == ["Nozzle"]


def test_an_invalid_task_is_not_stored(make_service):
    service = make_service()
    with pytest.raises(TaskValidationError):
        service.create({"name": "Nozzle", "counter": "heater:bed", "interval": 1})
    assert service.states() == []
    assert make_service().states() == []


def test_editing_the_interval_keeps_the_reference(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    tracking.counters["heaterTime"] = {"tool0": 5000}

    task = service.update(taskId, nozzle(interval=7200))

    assert task["reference"] == 4000.0
    assert task["interval"] == 7200.0


def test_a_new_counter_starts_counting_from_now(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    tracking.counters["printTime"] = 7200

    task = service.update(taskId, nozzle(counter="printTime"))

    assert task["reference"] == 7200.0


def test_dropping_the_counter_leaves_a_day_task(make_service):
    service = make_service()
    taskId = service.create(nozzle())["id"]

    task = service.update(taskId, {"name": "Nozzle", "counter": None, "intervalDays": 90})

    assert task["counter"] is None
    assert task["reference"] == 0.0
    assert only(service)["state"]["counter"] is None


def test_an_edit_ignores_a_last_done_date(make_service):
    service = make_service()
    taskId = service.create(nozzle())["id"]

    task = service.update(taskId, nozzle(lastDone=NOW - DAY))

    assert task["since"] == datetime.fromtimestamp(NOW)


def test_unknown_tasks_are_reported(make_service):
    service = make_service()
    with pytest.raises(TaskNotFound):
        service.update(99, nozzle())
    with pytest.raises(TaskNotFound):
        service.delete(99)
    with pytest.raises(TaskNotFound):
        service.markDone(99, {}, payload)
    with pytest.raises(TaskNotFound):
        service.repeat(99)


def test_done_restarts_both_intervals_and_logs(make_service, tracking, clock):
    service = make_service()
    taskId = service.create(nozzle(intervalDays=10))["id"]
    tracking.counters["heaterTime"] = {"tool0": 8000}
    tracking.counters["printTime"] = 9000
    clock.value = NOW + 10 * DAY
    assert only(service)["state"]["status"] == "due"

    task = service.markDone(taskId, {"note": "swapped"}, payload)

    assert task["reference"] == 8000.0
    assert task["since"] == datetime.fromtimestamp(NOW + 10 * DAY)
    assert only(service)["state"]["progress"] == 0.0
    assert service.log() == [
        {
            "id": 1,
            "taskId": taskId,
            "taskName": "Nozzle",
            "doneAt": datetime.fromtimestamp(NOW + 10 * DAY),
            "note": "swapped",
            "noteDelta": "",
            "noteHtml": "",
            "parts": [],
            "counter": "heater:tool0",
            "counterUsed": 4000.0,
            "secondsUsed": 10 * DAY,
            "recurring": True,
            "counters": {"printTime": 9000},
            "partSwap": None,
            "user": None,
        }
    ]


def test_the_next_done_logs_the_use_since_the_last_one(make_service, tracking, clock):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    tracking.counters["heaterTime"] = {"tool0": 5000}
    clock.value = NOW + DAY
    service.markDone(taskId, {}, payload)
    tracking.counters["heaterTime"] = {"tool0": 5600}
    clock.value = NOW + 3 * DAY
    service.markDone(taskId, {}, payload)

    used = [(entry["counterUsed"], entry["secondsUsed"]) for entry in service.log()]
    assert used == [(600.0, 2 * DAY), (1000.0, DAY)]


def test_a_day_task_logs_no_counter_use(make_service, clock):
    service = make_service()
    taskId = service.create({"name": "Belts", "intervalDays": 30})["id"]
    clock.value = NOW + 31 * DAY
    service.markDone(taskId, {}, payload)

    entry = service.log()[0]
    assert entry["counter"] is None
    assert entry["counterUsed"] is None
    assert entry["secondsUsed"] == 31 * DAY


def test_a_one_time_task_is_completed_instead_of_restarted(make_service, tracking, clock):
    service = make_service()
    taskId = service.create(nozzle(recurring=False))["id"]
    tracking.counters["heaterTime"] = {"tool0": 8000}
    clock.value = NOW + DAY

    task = service.markDone(taskId, {"note": "PTFE swapped"}, payload)

    assert task["completed"] == datetime.fromtimestamp(NOW + DAY)
    # The reference stays, so the task shows what it had used when completed.
    assert task["reference"] == 4000.0
    assert only(service)["state"] is None
    assert service.log()[0]["recurring"] is False
    with pytest.raises(TaskCompleted):
        service.markDone(taskId, {}, payload)
    assert make_service().states()[0]["completed"] == datetime.fromtimestamp(NOW + DAY)


def test_a_repeated_task_counts_from_now(make_service, tracking, clock):
    service = make_service()
    taskId = service.create(nozzle(recurring=False))["id"]
    service.markDone(taskId, {}, payload)
    tracking.counters["heaterTime"] = {"tool0": 9000}
    clock.value = NOW + 5 * DAY

    task = service.repeat(taskId)

    assert task["completed"] is None
    assert task["reference"] == 9000.0
    assert task["since"] == datetime.fromtimestamp(NOW + 5 * DAY)
    assert task["recurring"] is False
    assert only(service)["state"]["progress"] == 0.0


def test_done_in_the_past_dates_back_the_day_interval(make_service, clock):
    service = make_service()
    taskId = service.create({"name": "Belts", "intervalDays": 10})["id"]
    clock.value = NOW + 5 * DAY

    service.markDone(taskId, {"doneAt": NOW + 2 * DAY}, payload)

    assert only(service)["state"]["days"]["progress"] == 0.3
    assert service.log()[0]["doneAt"] == datetime.fromtimestamp(NOW + 2 * DAY)


def test_a_deleted_task_keeps_its_log(make_service):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    service.markDone(taskId, {}, payload)

    service.delete(taskId)

    assert service.states() == []
    assert make_service().states() == []
    assert [entry["taskName"] for entry in service.log()] == ["Nozzle"]


def test_states_are_offered_only_when_they_change(make_service, tracking, clock):
    service = make_service()
    assert service.changedStates(tracking.getCounters()) == []
    assert service.changedStates(tracking.getCounters()) is None

    service.create({"name": "Belts", "intervalDays": 1})
    assert len(service.changedStates(tracking.getCounters())) == 1
    clock.value = NOW + 59
    assert service.changedStates(tracking.getCounters()) is None
    clock.value = NOW + 60
    assert service.changedStates(tracking.getCounters()) is not None
    assert service.changedStates(tracking.getCounters(), force=True) is not None


def test_the_offered_counters_follow_the_reported_heaters(make_service, tracking):
    service = make_service()
    assert "heater:tool0" in service.availableCounters()
    assert "heater:bed" not in service.availableCounters()
    tracking.counters["heaterTime"] = {"tool0": 1, "bed": 0}
    assert "heater:bed" in service.availableCounters()


def test_the_schedule_has_open_tasks_with_a_forecast_and_the_done_ones(
    make_service, clock
):
    service = make_service()
    service.create({"name": "Belts", "intervalDays": 30})
    service.create(nozzle(interval=7200))
    once = service.create({"name": "Once", "intervalDays": 5, "recurring": False})
    clock.value += DAY
    service.markDone(once["id"], {"note": "done"}, payload)

    schedule = service.schedule(NOW, NOW + 7 * DAY)

    assert schedule["now"] == NOW + DAY
    assert [task["name"] for task in schedule["tasks"]] == ["Belts", "Nozzle"]
    belts, hotend = schedule["tasks"]
    assert belts["forecast"]["dueAt"] == pytest.approx(NOW + 30 * DAY)
    assert belts["forecast"]["trigger"] == "days"
    assert belts["rate"] is None
    # No day rows yet: the hotend time since the tracking start gives the rate.
    assert hotend["rate"]["basis"] == "lifetime"
    assert hotend["forecast"]["trigger"] == "counter"
    assert hotend["forecast"]["projected"] is True
    assert [entry["note"] for entry in schedule["done"]] == ["done"]
    assert service.schedule(NOW + 2 * DAY, NOW + 3 * DAY)["done"] == []


# ~~ alerts


def use(tracking, seconds):
    """Sets the hotend time the nozzle task (reference 4000) has used."""
    tracking.counters["heaterTime"] = {"tool0": 4000 + seconds}


def alerted(service):
    return [(alert["name"], alert["status"]) for alert in service.checkAlerts()]


def test_a_task_alerts_once_when_due_soon_and_once_when_due(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    assert service.checkAlerts() == []

    use(tracking, 3240)
    alerts = service.checkAlerts()
    assert alerts == [
        {
            "id": taskId,
            "name": "Nozzle",
            "status": "soon",
            "previous": "ok",
            "progress": 0.9,
            "counter": "heater:tool0",
            "alertedAt": datetime.fromtimestamp(NOW),
        }
    ]
    assert service.checkAlerts() == []

    use(tracking, 3600)
    assert [(alert["status"], alert["previous"]) for alert in service.checkAlerts()] == [
        ("due", "soon")
    ]
    assert service.checkAlerts() == []
    assert only(service)["alertedStatus"] == "due"


def test_a_task_can_go_from_ok_to_due_in_one_step(make_service, tracking):
    service = make_service()
    service.create(nozzle())
    use(tracking, 7200)
    assert alerted(service) == [("Nozzle", "due")]


def test_an_alert_is_not_repeated_after_a_restart(make_service, tracking):
    service = make_service()
    service.create(nozzle())
    use(tracking, 3240)
    assert alerted(service) == [("Nozzle", "soon")]

    restarted = make_service()
    assert restarted.checkAlerts() == []
    assert only(restarted)["alertedAt"] == datetime.fromtimestamp(NOW)


def test_the_day_interval_alerts_as_time_goes_by(make_service, clock):
    service = make_service()
    service.create({"name": "Belts", "intervalDays": 10})
    clock.value = NOW + 9 * DAY
    assert alerted(service) == [("Belts", "soon")]
    clock.value = NOW + 10 * DAY
    assert alerted(service) == [("Belts", "due")]


def test_done_starts_the_alerts_again(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    use(tracking, 3600)
    assert alerted(service) == [("Nozzle", "due")]

    service.markDone(taskId, {}, payload)
    assert only(service)["alertedStatus"] == "ok"
    assert service.checkAlerts() == []

    use(tracking, 3600 + 3240)
    assert alerted(service) == [("Nozzle", "soon")]


def test_done_in_the_past_keeps_the_days_already_used(make_service, clock):
    service = make_service()
    taskId = service.create({"name": "Belts", "intervalDays": 10})["id"]
    clock.value = NOW + 10 * DAY
    assert alerted(service) == [("Belts", "due")]

    # Done nine days ago: due soon right away, which the user has just seen.
    service.markDone(taskId, {"doneAt": clock.value - 9 * DAY}, payload)
    assert only(service)["alertedStatus"] == "soon"
    assert service.checkAlerts() == []
    clock.value += DAY
    assert alerted(service) == [("Belts", "due")]


def test_own_changes_raise_no_alert(make_service, tracking):
    service = make_service()
    # Added with a last done date long ago: due at once, but the user knows.
    service.create({"name": "Belts", "intervalDays": 10, "lastDone": NOW - 20 * DAY})
    taskId = service.create(nozzle())["id"]
    use(tracking, 1800)
    # A smaller interval makes the nozzle due.
    service.update(taskId, nozzle(interval=1800))

    assert service.checkAlerts() == []
    assert [task["alertedStatus"] for task in service.states()] == ["due", "due"]


def test_a_larger_interval_lowers_the_alerted_state(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle())["id"]
    use(tracking, 3600)
    assert alerted(service) == [("Nozzle", "due")]

    service.update(taskId, nozzle(interval=36000))
    assert only(service)["alertedStatus"] == "ok"
    use(tracking, 32400)
    assert alerted(service) == [("Nozzle", "soon")]


def test_a_missing_counter_gives_no_second_alert(make_service, tracking):
    service = make_service()
    service.create(nozzle())
    use(tracking, 3240)
    assert alerted(service) == [("Nozzle", "soon")]

    # The heater is not reported for a moment: no progress, state ok.
    tracking.counters["heaterTime"] = {}
    assert only(service)["state"]["status"] == "ok"
    assert service.checkAlerts() == []
    use(tracking, 3240)
    assert service.checkAlerts() == []


def test_a_task_with_alerts_off_is_tracked_but_not_alerted(make_service, tracking):
    service = make_service()
    taskId = service.create(nozzle(alerts=False))["id"]
    use(tracking, 3600)

    assert service.checkAlerts() == []
    assert only(service)["alertedStatus"] == "due"
    # Turned on again: what has passed raises no flood of alerts.
    service.update(taskId, nozzle(alerts=True))
    assert service.checkAlerts() == []


def test_a_completed_task_raises_no_alert(make_service, clock):
    service = make_service()
    taskId = service.create({"name": "Once", "intervalDays": 10, "recurring": False})[
        "id"
    ]
    service.markDone(taskId, {}, payload)
    clock.value = NOW + 20 * DAY
    assert service.checkAlerts() == []


def test_a_failing_write_alerts_once_and_is_logged_once(make_service, tracking, caplog):
    service = make_service()
    service.create(nozzle())

    def fail(*args, **kwargs):
        raise RuntimeError("disk full")

    service.database.updateTask = fail
    use(tracking, 3240)
    assert alerted(service) == [("Nozzle", "soon")]
    assert service.checkAlerts() == []
    use(tracking, 3600)
    assert alerted(service) == [("Nozzle", "due")]
    assert caplog.text.count("Storing the alert state failed") == 1


def test_only_due_tasks_with_alerts_on_warn_at_print_start(make_service, tracking):
    service = make_service()
    service.create(nozzle(name="Nozzle"))
    service.create(nozzle(name="Quiet", alerts=False))
    service.create(nozzle(name="Later", interval=36000))
    once = service.create({"name": "Once", "intervalDays": 1, "recurring": False})
    service.markDone(once["id"], {}, payload)
    use(tracking, 3600)

    assert [task["name"] for task in service.dueTasks()] == ["Nozzle"]


# ~~ printer setup


def make_setup_service(tmp_path, tracking, clock, active):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    service = TaskService(database, tracking, clock=clock, activeCounters=lambda: active)
    service.initialize()
    return service


def test_only_counted_counters_are_offered(tmp_path, tracking, clock):
    active = ["printTime", "heater:tool0"]
    service = make_setup_service(tmp_path, tracking, clock, active)

    assert service.availableCounters() == active
    with pytest.raises(TaskValidationError):
        service.create(nozzle(counter="axisZ"))
    taskId = service.create(nozzle())["id"]

    # A task keeps its counter after it was switched off.
    active.remove("heater:tool0")
    service.update(taskId, nozzle(name="Nozzle 0.4"))
    assert only(service)["counter"] == "heater:tool0"


def test_a_switched_off_counter_waits_on_the_days(tmp_path, tracking, clock):
    active = ["printTime", "heater:tool0"]
    service = make_setup_service(tmp_path, tracking, clock, active)
    service.create(nozzle(interval=1000, intervalDays=10))
    tracking.counters["heaterTime"] = {"tool0": 4000 + 2000}
    assert only(service)["state"]["status"] == "due"

    active.remove("heater:tool0")
    state = only(service)["state"]
    assert state["counter"]["disabled"] is True
    assert state["status"] == "ok"
    assert service.checkAlerts() == []
    forecast = service.forecasts(service.states())[only(service)["id"]]
    assert forecast["trigger"] == "days"


def test_counter_usage_counts_the_open_tasks(make_service):
    service = make_service()
    service.create(nozzle())
    service.create(nozzle(name="Wipe"))
    service.create({"name": "Belts", "intervalDays": 30})
    oneTime = service.create(nozzle(name="Once", counter="printTime", recurring=False))
    service.markDone(oneTime["id"], {}, payload)

    assert service.counterUsage() == {"heater:tool0": 2}


# ~~ a task on an air filter that ran before


def test_a_task_can_start_with_what_its_counter_part_used_already(make_service, tracking):
    tracking.counters["filterTime"] = {"1": 0}
    service = make_service()

    task = service.create(
        {"name": "Replace HEPA", "counter": "filter:1", "interval": 100 * 3600.0},
        used=95 * 3600.0,
    )

    state = service.states()[0]["state"]
    assert task["reference"] == -95 * 3600.0
    assert state["counter"]["used"] == 95 * 3600.0
    assert state["status"] == "soon"
    # Already soon when added: no alert for the user's own change.
    assert task["alertedStatus"] == "soon"
    assert service.checkAlerts() == []


def test_a_used_amount_does_nothing_without_a_counter(make_service):
    service = make_service()

    task = service.create({"name": "Clean", "intervalDays": 7}, used=50.0)

    assert task["reference"] == 0.0


NOZZLE_PARTS = [
    {"name": "Nozzle 0.4", "quantity": 1, "ref": "E3D-V6-04"},
    {"name": "Thermal paste", "quantity": 0.5},
]


def test_a_task_keeps_its_parts(make_service):
    service = make_service()
    taskId = service.create(nozzle(parts=NOZZLE_PARTS))["id"]
    cleaned = [
        {"name": "Nozzle 0.4", "quantity": 1.0, "ref": "E3D-V6-04"},
        {"name": "Thermal paste", "quantity": 0.5, "ref": ""},
    ]
    assert only(service)["parts"] == cleaned
    assert only(make_service())["parts"] == cleaned

    service.update(taskId, nozzle(parts=NOZZLE_PARTS[:1]))
    assert only(service)["parts"] == cleaned[:1]
    service.update(taskId, nozzle())
    assert only(service)["parts"] == []


def test_done_logs_the_task_parts_unless_told_otherwise(make_service):
    service = make_service()
    taskId = service.create(nozzle(parts=NOZZLE_PARTS))["id"]
    taskParts = only(service)["parts"]

    service.markDone(taskId, {}, payload)
    service.markDone(taskId, {"parts": []}, payload)
    used = [{"name": "Nozzle 0.6", "quantity": 2, "ref": "https://example.com/n"}]
    service.markDone(taskId, {"parts": used}, payload)

    log = service.log()
    assert [entry["parts"] for entry in reversed(log)] == [
        taskParts,
        [],
        [{"name": "Nozzle 0.6", "quantity": 2.0, "ref": "https://example.com/n"}],
    ]
    # What was used that time leaves the task's own list as it is.
    assert only(service)["parts"] == taskParts


def test_done_with_wrong_parts_changes_nothing(make_service):
    service = make_service()
    taskId = service.create(nozzle(parts=NOZZLE_PARTS))["id"]
    since = only(service)["since"]

    with pytest.raises(TaskValidationError):
        service.markDone(taskId, {"parts": [{"name": ""}]}, payload)

    assert service.log() == []
    assert only(service)["since"] == since
