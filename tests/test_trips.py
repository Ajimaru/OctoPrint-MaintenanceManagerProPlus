"""Tests for the job and trip arithmetic."""

from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils.trips import (
    JOB,
    KEYS,
    core,
    difference,
    tripState,
    tripStates,
)

STARTED = datetime(2026, 11, 28, 16, 21, 55)

BASE = {
    "printTime": 1000,
    "axisX": 500.0,
    "axisY": 400.0,
    "axisZ": 10.0,
    "extrusion": [100.0],
    "heaterTime": {"bed": 2000, "tool0": 1500},
    "fanTime": {"fan": 300},
    "motorTravel": {"a": 100.0},
}
NOW = {
    "trackingStarted": STARTED,
    "printTime": 1600,
    "axisX": 650.5,
    "axisY": 400.0,
    "axisZ": 12.5,
    "extrusion": [130.0],
    "heaterTime": {"bed": 2700, "tool0": 2100},
    "fanTime": {"fan": 500, "e1_fan": 40},
    "motorTravel": {"a": 160.0, "b": 20.0},
}


def test_core_leaves_out_the_tracking_start_and_copies():
    kept = core(NOW)

    assert "trackingStarted" not in kept
    assert kept["printTime"] == 1600
    kept["extrusion"].append(1.0)
    kept["heaterTime"]["chamber"] = 1
    assert NOW["extrusion"] == [130.0]
    assert "chamber" not in NOW["heaterTime"]


def test_difference_is_what_was_counted_since():
    assert difference(NOW, BASE) == {
        "printTime": 600,
        "axisX": 150.5,
        "axisY": 0.0,
        "axisZ": 2.5,
        "extrusion": [30.0],
        "heaterTime": {"bed": 700, "tool0": 600},
        "fanTime": {"fan": 200, "e1_fan": 40},
        # A motor the baseline lacks counts from zero.
        "motorTravel": {"a": 60.0, "b": 20.0},
        "filterTime": {},
    }


def test_without_a_baseline_the_difference_is_the_counters():
    assert difference(NOW, None) == core(NOW)


def test_a_heater_or_extruder_reported_later_counts_from_zero():
    current = {
        **NOW,
        "extrusion": [130.0, 20.0],
        "heaterTime": {**NOW["heaterTime"], "chamber": 300},
    }

    result = difference(current, BASE)

    assert result["extrusion"] == [30.0, 20.0]
    assert result["heaterTime"]["chamber"] == 300


def test_tool_and_filament_changes_count_per_head_since_the_baseline():
    base = {**BASE, "toolChanges": [1, 2], "filamentChanges": 3}
    current = {**NOW, "toolChanges": [4, 2, 1], "filamentChanges": 5}

    result = difference(current, base)

    assert result["toolChanges"] == [3, 0, 1]
    assert result["filamentChanges"] == 2
    assert core(current)["toolChanges"] == [4, 2, 1]
    assert core(current)["filamentChanges"] == 5


def test_counters_stored_before_tool_changes_were_counted():
    current = {**NOW, "toolChanges": [4, 2], "filamentChanges": 5}

    result = difference(current, BASE)
    assert result["toolChanges"] == [4, 2]
    assert result["filamentChanges"] == 5
    # A final stored by an earlier version leaves them out.
    assert "toolChanges" not in difference(NOW, BASE)


def test_counters_stored_before_fans_were_counted():
    # A job or trip saved by an earlier version has no fan times.
    old = {key: value for key, value in BASE.items() if key != "fanTime"}

    assert difference(NOW, old)["fanTime"] == {"fan": 500, "e1_fan": 40}
    assert difference(old, None)["fanTime"] == {}
    assert core(old)["fanTime"] == {}


def test_nothing_goes_below_zero():
    # Counters lower than the baseline, e.g. from a database restored by hand.
    result = difference(BASE, NOW)

    assert result["printTime"] == 0
    assert result["axisX"] == 0
    assert result["extrusion"] == [0]
    assert result["heaterTime"] == {"bed": 0, "tool0": 0}


def test_a_trip_never_reset_counts_from_the_tracking_start():
    state = tripState("a", None, NOW, STARTED)

    assert state == {"startedAt": STARTED, "counters": core(NOW)}


def test_a_reset_trip_counts_from_its_baseline():
    reset = datetime(2026, 11, 29, 9, 0)
    entry = {"startedAt": reset, "endedAt": None, "baseline": BASE, "final": None}

    state = tripState("b", entry, NOW, STARTED)

    assert state["startedAt"] == reset
    assert state["counters"]["printTime"] == 600
    assert "running" not in state


def test_no_job_before_the_first_print():
    assert tripState(JOB, None, NOW, STARTED) is None


def test_a_running_job_follows_the_counters():
    started = datetime(2026, 11, 29, 14, 2)
    entry = {"startedAt": started, "endedAt": None, "baseline": BASE, "final": None}

    state = tripState(JOB, entry, NOW, STARTED)

    assert state["running"] is True
    assert state["endedAt"] is None
    assert state["counters"]["printTime"] == 600


def test_an_ended_job_keeps_its_final_counters():
    final = {**core(NOW), "printTime": 1300}
    entry = {
        "startedAt": datetime(2026, 11, 29, 14, 2),
        "endedAt": datetime(2026, 11, 29, 14, 7),
        "baseline": BASE,
        "final": final,
    }

    # The counters went on after the print; the job does not.
    state = tripState(JOB, entry, NOW, STARTED)

    assert state["running"] is False
    assert state["counters"]["printTime"] == 300
    assert state["endedAt"] == datetime(2026, 11, 29, 14, 7)


def test_trip_states_have_every_key():
    states = tripStates({}, NOW, STARTED)

    assert tuple(states) == KEYS
    assert states[JOB] is None


def test_an_air_filter_added_later_counts_from_zero():
    current = {**NOW, "filterTime": {"1": 3600, "2": 50}}
    baseline = {**BASE, "filterTime": {"1": 600}}

    assert difference(current, baseline)["filterTime"] == {"1": 3000, "2": 50}
    assert core(current)["filterTime"] == {"1": 3600, "2": 50}
    # Counters stored before air filters were counted have none.
    assert difference(NOW, {**BASE, "filterTime": {"1": 5}})["filterTime"] == {}


def test_the_power_on_time_counts_from_zero_for_older_trips():
    current = {
        "printTime": 10,
        "axisX": 0.0,
        "axisY": 0.0,
        "axisZ": 0.0,
        "extrusion": [0.0],
        "heaterTime": {},
        "powerOnTime": 500,
    }
    assert core(current)["powerOnTime"] == 500
    assert difference(current, {})["powerOnTime"] == 500
    assert difference(current, {"powerOnTime": 200})["powerOnTime"] == 300
    older = {key: value for key, value in current.items() if key != "powerOnTime"}
    assert "powerOnTime" not in difference(older, {})
