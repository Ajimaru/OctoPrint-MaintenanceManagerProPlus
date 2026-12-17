"""Tests for the maintenance task logic: trigger counters, input checks, due state."""

import pytest

from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    PARTS_MAX_COUNT,
    STATUS_DUE,
    STATUS_OK,
    STATUS_SOON,
    TaskValidationError,
    alertTransition,
    availableCounters,
    counterValue,
    filterId,
    filterKey,
    taskState,
    validateDone,
    validateTask,
)

DAY = 86400.0
NOW = 1_800_000_000.0

COUNTERS = {
    "printTime": 3600,
    "axisX": 1110.5,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "heaterTime": {"tool0": 4000, "bed": 5400},
}

AVAILABLE = availableCounters(COUNTERS)
FAN_COUNTERS = {**COUNTERS, "fanTime": {"fan": 3000, "e1_fan": 20}}


# ~~ counters


def test_the_counters_are_the_fixed_ones_and_every_reported_heater():
    assert AVAILABLE == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "extrusion",
        "heater:bed",
        "heater:tool0",
    ]
    assert availableCounters({}) == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "extrusion",
    ]


@pytest.mark.parametrize(
    "key, value",
    [
        ("printTime", 3600.0),
        ("axisX", 1110.5),
        ("extrusion", 152.3),
        ("heater:tool0", 4000.0),
        ("heater:chamber", None),
        ("fan:fan", None),
        ("unknown", None),
        (None, None),
    ],
)
def test_counter_values(key, value):
    assert counterValue(COUNTERS, key) == value


def test_fans_are_trigger_counters():
    assert counterValue(FAN_COUNTERS, "fan:fan") == 3000.0
    assert counterValue(FAN_COUNTERS, "fan:e2_fan") is None
    assert availableCounters(FAN_COUNTERS)[-2:] == ["fan:e1_fan", "fan:fan"]


def test_air_filters_are_trigger_counters():
    counters = {**COUNTERS, "filterTime": {"10": 50, "2": 3600}}
    assert counterValue(counters, "filter:2") == 3600.0
    assert counterValue(counters, "filter:3") is None
    assert counterValue(COUNTERS, "filter:2") is None
    # By id as a number, so filter 10 follows filter 2.
    assert availableCounters(counters)[-2:] == ["filter:2", "filter:10"]


def test_air_filter_keys():
    assert filterKey(7) == "filter:7"
    assert filterId("filter:7") == "7"
    assert filterId("filter:07") is None
    assert filterId("filter:") is None
    assert filterId("fan:7") is None
    assert filterId(None) is None


def test_motors_are_trigger_counters():
    counters = {**COUNTERS, "motorTravel": {"b": 20.0, "a": 30.0}}
    assert counterValue(counters, "motor:a") == 30.0
    assert counterValue(counters, "motor:c") is None
    assert counterValue(COUNTERS, "motor:a") is None
    assert availableCounters(counters)[-2:] == ["motor:a", "motor:b"]


def test_no_extrusion_value_without_an_extruder():
    assert counterValue({**COUNTERS, "extrusion": []}, "extrusion") is None


U1_COUNTERS = {
    **COUNTERS,
    "extrusion": [152.3, 20.0, 0.0, 4.5],
    "toolChanges": [3, 4, 0, 1],
    "filamentChanges": 0,
}


@pytest.mark.parametrize(
    "key, value",
    [
        ("extrusion", 152.3),
        ("extrusion:tool1", 20.0),
        ("extrusion:tool3", 4.5),
        ("extrusion:tool4", None),
        ("extrusion:tool0", None),
        ("extrusion:tool01", None),
        ("toolChanges:tool0", 3.0),
        ("toolChanges:tool3", 1.0),
        ("toolChanges:tool4", None),
        ("toolChanges:x", None),
        ("filamentChanges", 0.0),
    ],
)
def test_tool_head_counter_values(key, value):
    assert counterValue(U1_COUNTERS, key) == value


def test_every_tool_head_is_a_trigger_counter():
    assert availableCounters(U1_COUNTERS) == [
        "printTime",
        "powerOnTime",
        "prints",
        "axisX",
        "axisY",
        "axisZ",
        "extrusion",
        "extrusion:tool1",
        "extrusion:tool2",
        "extrusion:tool3",
        "heater:bed",
        "heater:tool0",
        "toolChanges:tool0",
        "toolChanges:tool1",
        "toolChanges:tool2",
        "toolChanges:tool3",
    ]


def test_one_head_has_no_tool_changes_and_filament_changes_once_counted():
    single = {**COUNTERS, "toolChanges": [0], "filamentChanges": 0}
    assert availableCounters(single) == AVAILABLE
    changed = {**single, "filamentChanges": 2}
    assert availableCounters(changed) == AVAILABLE + ["filamentChanges"]
    assert counterValue(changed, "filamentChanges") == 2.0


# ~~ validation


def valid(**changes):
    return {"name": "Nozzle", "counter": "heater:tool0", "interval": 1800000, **changes}


def errors(data, **kwargs):
    with pytest.raises(TaskValidationError) as raised:
        validateTask(data, AVAILABLE, **kwargs)
    return raised.value.messages


def test_a_valid_task_is_cleaned_up():
    assert validateTask(valid(name="  Nozzle  ", intervalDays=180), AVAILABLE) == {
        "name": "Nozzle",
        "counter": "heater:tool0",
        "interval": 1800000.0,
        "intervalDays": 180,
        "durationMinutes": None,
        "notes": "",
        "notesDelta": "",
        "notesHtml": "",
        "parts": [],
        "recurring": True,
        "alerts": True,
        "lastDone": None,
        "guides": [],
    }


def test_a_task_is_recurring_unless_told_otherwise():
    assert validateTask(valid(), AVAILABLE)["recurring"] is True
    assert validateTask(valid(recurring=None), AVAILABLE)["recurring"] is True
    assert validateTask(valid(recurring=False), AVAILABLE)["recurring"] is False


def test_alerts_are_on_unless_turned_off():
    assert validateTask(valid(), AVAILABLE)["alerts"] is True
    assert validateTask(valid(alerts=None), AVAILABLE)["alerts"] is True
    assert validateTask(valid(alerts=False), AVAILABLE)["alerts"] is False


def test_a_task_on_days_only_is_valid():
    fields = validateTask({"name": "Belts", "intervalDays": 30}, AVAILABLE)
    assert fields["counter"] is None
    assert fields["interval"] is None


def test_an_empty_counter_means_none():
    fields = validateTask(valid(counter="", intervalDays=30), AVAILABLE)
    assert fields["counter"] is None


def test_a_counter_without_interval_leaves_the_days():
    fields = validateTask(valid(interval=None, intervalDays=30), AVAILABLE)
    assert fields["counter"] is None
    assert fields["interval"] is None
    assert fields["intervalDays"] == 30
    assert validateTask(valid(interval="", intervalDays=30), AVAILABLE)["counter"] is None


def test_a_counter_without_interval_and_days_is_no_trigger():
    assert errors(valid(interval=None, intervalDays=None)) == [
        "A task needs a counter interval, an interval in days or both"
    ]


def test_a_task_needs_a_trigger():
    assert errors({"name": "Nothing"}) == [
        "A task needs a counter interval, an interval in days or both"
    ]


@pytest.mark.parametrize(
    "data, message",
    [
        (valid(name=""), "A name is required"),
        (valid(name=" "), "A name is required"),
        (valid(name=42), "A name is required"),
        (valid(name="x" * 101), "The name is longer than 100 characters"),
        (valid(counter="heater:chamber"), "Unknown counter: heater:chamber"),
        (valid(counter=["printTime"]), "Unknown counter: ['printTime']"),
        (valid(interval=0), "The counter interval must be a number above zero"),
        (valid(interval="10"), "The counter interval must be a number above zero"),
        (valid(interval=True), "The counter interval must be a number above zero"),
        (
            valid(interval=float("inf")),
            "The counter interval must be a number above zero",
        ),
        (
            valid(intervalDays=0),
            "The interval in days must be a whole number of at least 1",
        ),
        (
            valid(intervalDays=1.5),
            "The interval in days must be a whole number of at least 1",
        ),
        (
            valid(durationMinutes=0),
            "The duration must be a whole number of minutes, at least 1",
        ),
        (valid(notes=3), "The notes must be text"),
        (valid(notes="x" * 2001), "The notes are longer than 2000 characters"),
        (valid(lastDone="yesterday"), "The last done date must be a Unix timestamp"),
        (valid(recurring="no"), "Recurring must be true or false"),
        (valid(recurring=0), "Recurring must be true or false"),
        (valid(alerts="off"), "Alerts must be true or false"),
    ],
)
def test_invalid_fields_are_reported(data, message):
    assert message in errors(data)


def test_every_problem_is_reported_at_once():
    assert len(errors({"name": "", "counter": "nope", "interval": -1})) == 3


def test_a_task_must_be_an_object():
    assert errors(["Nozzle"]) == ["The task must be a JSON object"]
    assert errors(None) == ["The task must be a JSON object"]


def test_last_done_must_not_lie_in_the_future():
    assert (
        validateTask(valid(lastDone=NOW - DAY), AVAILABLE, now=NOW)["lastDone"]
        == NOW - DAY
    )
    # Clocks of browser and server may differ by a few seconds.
    assert (
        validateTask(valid(lastDone=NOW + 30), AVAILABLE, now=NOW)["lastDone"] == NOW + 30
    )
    assert errors(valid(lastDone=NOW + DAY), now=NOW) == [
        "The last done date lies in the future"
    ]


def test_the_counter_of_an_edited_task_stays_allowed():
    current = {"counter": "heater:chamber"}
    fields = validateTask(valid(counter="heater:chamber"), AVAILABLE, current=current)
    assert fields["counter"] == "heater:chamber"


def test_done_takes_an_optional_note_and_date():
    empty = {"note": "", "noteDelta": "", "noteHtml": ""}
    assert validateDone(None) == (empty, None, None)
    assert validateDone({"note": " swapped ", "doneAt": NOW - DAY}, now=NOW) == (
        {**empty, "note": "swapped"},
        NOW - DAY,
        None,
    )
    with pytest.raises(TaskValidationError):
        validateDone({"doneAt": NOW + DAY}, now=NOW)
    with pytest.raises(TaskValidationError):
        validateDone({"note": 5})
    with pytest.raises(TaskValidationError):
        validateDone("done")


# ~~ due state


def task(**fields):
    return {
        "counter": None,
        "interval": None,
        "reference": 0.0,
        "intervalDays": None,
        "since": NOW,
        **fields,
    }


def test_a_counter_task_measures_from_its_reference():
    state = taskState(
        task(counter="printTime", interval=7200, reference=1800), COUNTERS, NOW
    )

    assert state == {
        "counter": {
            "used": 1800.0,
            "interval": 7200,
            "progress": 0.25,
            "status": STATUS_OK,
        },
        "days": None,
        "progress": 0.25,
        "status": STATUS_OK,
    }


def test_a_day_task_measures_from_since_in_whole_minutes():
    state = taskState(task(intervalDays=10, since=NOW - 2.5 * DAY - 59), COUNTERS, NOW)

    assert state["days"] == {
        "used": 2.5 * DAY,
        "interval": 10,
        "progress": 0.25,
        "status": STATUS_OK,
    }
    assert state["counter"] is None


@pytest.mark.parametrize(
    "used, status",
    [
        (0, STATUS_OK),
        (899, STATUS_OK),
        (900, STATUS_SOON),
        (999, STATUS_SOON),
        (1000, STATUS_DUE),
    ],
)
def test_soon_from_90_percent_and_due_from_100(used, status):
    counters = {**COUNTERS, "printTime": used}
    assert (
        taskState(task(counter="printTime", interval=1000), counters, NOW)["status"]
        == status
    )


def test_the_further_trigger_decides():
    state = taskState(
        task(counter="printTime", interval=36000, intervalDays=10, since=NOW - 9.5 * DAY),
        COUNTERS,
        NOW,
    )

    assert state["counter"]["progress"] == 0.1
    assert state["counter"]["status"] == STATUS_OK
    assert state["days"]["progress"] == 0.95
    assert state["days"]["status"] == STATUS_SOON
    assert state["progress"] == 0.95
    assert state["status"] == STATUS_SOON


def test_an_overdue_task_goes_past_one():
    state = taskState(task(counter="axisX", interval=500), COUNTERS, NOW)
    assert state["counter"]["used"] == 1110.0
    assert state["progress"] == 2.22
    assert state["status"] == STATUS_DUE


def test_a_missing_counter_never_makes_a_task_due():
    state = taskState(task(counter="heater:chamber", interval=10), COUNTERS, NOW)

    assert state["counter"] == {
        "used": None,
        "interval": 10,
        "progress": None,
        "status": STATUS_OK,
    }
    assert state["progress"] is None
    assert state["status"] == STATUS_OK


def test_a_counter_below_its_reference_counts_as_unused():
    state = taskState(
        task(counter="printTime", interval=100, reference=5000), COUNTERS, NOW
    )
    assert state["counter"]["used"] == 0.0
    assert state["status"] == STATUS_OK


def test_a_since_in_the_future_counts_as_unused():
    state = taskState(task(intervalDays=1, since=NOW + DAY), COUNTERS, NOW)
    assert state["days"]["used"] == 0


# ~~ alerts


@pytest.mark.parametrize(
    "alerted, status, expected",
    [
        (STATUS_OK, STATUS_SOON, STATUS_SOON),
        (STATUS_SOON, STATUS_DUE, STATUS_DUE),
        # A task can skip "soon" between two ticks or after a long print.
        (STATUS_OK, STATUS_DUE, STATUS_DUE),
        (STATUS_OK, STATUS_OK, None),
        (STATUS_SOON, STATUS_SOON, None),
        (STATUS_DUE, STATUS_DUE, None),
        # A drop is no transition; the alerted state only goes down on a change.
        (STATUS_DUE, STATUS_OK, None),
        (STATUS_DUE, STATUS_SOON, None),
        # A missing alerted state counts as ok.
        (None, STATUS_SOON, STATUS_SOON),
    ],
)
def test_an_alert_follows_a_climb_only(alerted, status, expected):
    assert alertTransition(alerted, status) == expected


def test_a_switched_off_counter_has_no_progress_and_the_days_decide():
    task = {
        "counter": "printTime",
        "interval": 3600.0,
        "reference": 0.0,
        "intervalDays": 10,
        "since": 0.0,
        "counterDisabled": True,
    }
    state = taskState(task, {"printTime": 7200}, 5 * 86400.0)

    assert state["counter"] == {
        "used": 7200.0,
        "interval": 3600.0,
        "progress": None,
        "status": "ok",
        "disabled": True,
    }
    assert state["progress"] == 0.5
    assert state["status"] == "ok"

    state = taskState({**task, "intervalDays": None}, {"printTime": 7200}, 0.0)
    assert state["progress"] is None
    assert state["status"] == "ok"


def test_the_printer_setup_decides_the_offered_counters():
    assert availableCounters(
        {"heaterTime": {"bed": 1}}, ["printTime", "heater:tool0"]
    ) == [
        "printTime",
        "heater:tool0",
    ]


def test_parts_are_cleaned_up():
    fields = validateTask(
        valid(
            parts=[
                {
                    "name": "  Nozzle 0.4 ",
                    "quantity": 2,
                    "ref": " https://example.com/n ",
                },
                {"name": "PTFE tube", "quantity": 0.5},
                {"name": "Grease", "ref": None},
            ]
        ),
        AVAILABLE,
    )
    assert fields["parts"] == [
        {"name": "Nozzle 0.4", "quantity": 2.0, "ref": "https://example.com/n"},
        {"name": "PTFE tube", "quantity": 0.5, "ref": ""},
        {"name": "Grease", "quantity": 1.0, "ref": ""},
    ]
    assert validateTask(valid(parts=None), AVAILABLE)["parts"] == []
    assert validateTask(valid(parts=[]), AVAILABLE)["parts"] == []


@pytest.mark.parametrize(
    "parts, message",
    [
        ("Nozzle", "The parts must be a list"),
        ([{"name": "x"}] * (PARTS_MAX_COUNT + 1), "A list holds at most 30 parts"),
        (["Nozzle"], "Part 1 must be a JSON object"),
        ([{"name": " "}], "Part 1 needs a name"),
        ([{"name": "x" * 101}], "The name of part 1 is longer than 100 characters"),
        (
            [{"name": "a"}, {"name": "b", "quantity": 0}],
            "The quantity of part 2 must be a number above zero, at most 10000",
        ),
        (
            [{"name": "a", "quantity": "2"}],
            "The quantity of part 1 must be a number above zero, at most 10000",
        ),
        (
            [{"name": "a", "quantity": float("nan")}],
            "The quantity of part 1 must be a number above zero, at most 10000",
        ),
        (
            [{"name": "a", "quantity": True}],
            "The quantity of part 1 must be a number above zero, at most 10000",
        ),
        (
            [{"name": "a", "quantity": 10001}],
            "The quantity of part 1 must be a number above zero, at most 10000",
        ),
        ([{"name": "a", "ref": 5}], "The part number or link of part 1 must be text"),
        (
            [{"name": "a", "ref": "x" * 301}],
            "The part number or link of part 1 is longer than 300 characters",
        ),
    ],
)
def test_wrong_parts_are_reported(parts, message):
    assert errors(valid(parts=parts)) == [message]


def test_done_takes_the_parts_used():
    note, doneAt, parts = validateDone({"parts": [{"name": " Nozzle ", "quantity": 1}]})
    assert parts == [{"name": "Nozzle", "quantity": 1.0, "ref": ""}]
    # An empty list says no part was used, none leaves it to the task.
    assert validateDone({"parts": []})[2] == []
    assert validateDone({"parts": None})[2] is None
    with pytest.raises(TaskValidationError):
        validateDone({"parts": [{"quantity": 1}]})


def test_a_task_on_the_power_on_time_stands_still_while_the_printer_is_off():
    item = {
        "counter": "powerOnTime",
        "interval": 36000.0,
        "reference": 3600.0,
        "intervalDays": None,
        "since": 0.0,
    }
    counters = {"powerOnTime": 21600}

    evening = taskState(item, counters, 1000.0)
    morning = taskState(item, counters, 1000.0 + 10 * 3600)

    assert evening["counter"]["progress"] == 0.5
    assert morning == evening
