"""Tests for the average use per day and the projected due dates."""

from datetime import datetime

import pytest

from octoprint_MaintenanceManagerProPlus.utils.forecast import (
    DAY,
    taskForecast,
    usageRates,
    windowStart,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import taskState

NOW = datetime(2026, 11, 29, 12, 0).timestamp()
START = windowStart(NOW)


def test_the_window_starts_at_midnight_thirty_days_ago():
    assert datetime.fromtimestamp(START) == datetime(2026, 10, 30, 0, 0)


def test_a_row_before_the_window_gives_the_use_since_the_window_start():
    baseline = {"updated": START - 5 * DAY, "counters": {"printTime": 1000.0}}
    rates = usageRates({"printTime": 1000.0 + 30.5 * 3600}, baseline, None, NOW, START)

    # 30.5 days from the window start to now.
    assert rates["printTime"]["perDay"] == pytest.approx(3600.0)
    assert rates["printTime"]["days"] == 30.5
    assert rates["printTime"]["basis"] == "recent"


def test_a_later_row_counts_from_its_own_time_once_it_is_seven_days_old():
    baseline = {"updated": NOW - 10 * DAY, "counters": {"axisX": 500.0}}
    rates = usageRates({"axisX": 10500.0}, baseline, NOW - 100 * DAY, NOW, START)

    assert rates["axisX"] == {
        "perDay": pytest.approx(1000.0),
        "days": 10.0,
        "basis": "recent",
    }


def test_younger_rows_fall_back_to_the_lifetime_average():
    baseline = {"updated": NOW - 3 * DAY, "counters": {"axisX": 500.0}}
    rates = usageRates({"axisX": 4000.0}, baseline, NOW - 4 * DAY, NOW, START)

    assert rates["axisX"] == {
        "perDay": pytest.approx(1000.0),
        "days": 4.0,
        "basis": "lifetime",
    }


def test_without_rows_and_a_day_of_tracking_there_is_no_rate():
    assert usageRates({"axisX": 4000.0}, None, NOW - 0.5 * DAY, NOW, START) == {}
    assert usageRates({"axisX": 4000.0}, None, None, NOW, START) == {}


def test_a_counter_missing_from_the_row_counts_from_zero():
    baseline = {"updated": START - DAY, "counters": {}}
    rates = usageRates({"heater:bed": 30 * 3600.0}, baseline, None, NOW, START)

    assert rates["heater:bed"]["perDay"] == pytest.approx(3600.0 * 30 / 30.5)


def added(daysAgo, value):
    return {
        "updated": START - DAY,
        "counters": {},
        "added": {"powerOnTime": {"updated": NOW - daysAgo * DAY, "value": value}},
    }


def test_a_counter_added_later_is_averaged_from_its_first_day():
    current = {"powerOnTime": 9 * 3600.0}
    rates = usageRates(current, added(2, 3600.0), NOW - 90 * DAY, NOW, START)

    assert rates["powerOnTime"] == {
        "perDay": pytest.approx(4 * 3600.0),
        "days": 2.0,
        "basis": "recent",
    }


def test_a_tool_head_counts_from_the_whole_printer_before_its_first_day():
    baseline = {
        "updated": NOW - 10 * DAY,
        "counters": {"printTime": 5000.0},
        "added": {},
    }
    current = {"printTime": 9000.0, "printTime:tool1": 6000.0}

    rates = usageRates(current, baseline, NOW - 90 * DAY, NOW, START)

    assert rates["printTime"]["perDay"] == 400.0
    assert rates["printTime:tool1"]["perDay"] == 100.0


def test_a_counter_added_less_than_a_day_ago_has_no_rate():
    current = {"powerOnTime": 9 * 3600.0}
    assert usageRates(current, added(0.5, 0.0), NOW - 90 * DAY, NOW, START) == {}


def test_a_counter_that_went_back_counts_as_unused():
    baseline = {"updated": START - DAY, "counters": {"printTime": 5000.0}}
    rates = usageRates({"printTime": 100.0}, baseline, None, NOW, START)

    assert rates["printTime"]["perDay"] == 0.0


# ~~ due dates


def task(**fields):
    return {
        "counter": None,
        "interval": None,
        "reference": 0.0,
        "intervalDays": None,
        "since": NOW - 10 * DAY,
        **fields,
    }


def forecast(item, counters, rates):
    return taskForecast(item, taskState(item, counters, NOW), rates, NOW)


def test_days_give_an_exact_date():
    item = task(intervalDays=30)

    result = forecast(item, {}, {})

    assert result["dueAt"] == pytest.approx(NOW + 20 * DAY)
    assert result["trigger"] == "days"
    assert result["projected"] is False
    assert result["dueSince"] is None


def test_a_counter_is_projected_from_its_rate():
    item = task(counter="printTime", interval=100 * 3600.0)
    rates = {"printTime": {"perDay": 2 * 3600.0, "days": 30, "basis": "recent"}}

    result = forecast(item, {"printTime": 92 * 3600.0}, rates)

    assert result["dueAt"] == pytest.approx(NOW + 4 * DAY)
    assert result["counterDueAt"] == result["dueAt"]
    assert result["trigger"] == "counter"
    assert result["projected"] is True


def test_the_earlier_trigger_counts():
    item = task(counter="printTime", interval=100 * 3600.0, intervalDays=12)
    rates = {"printTime": {"perDay": 2 * 3600.0, "days": 30, "basis": "recent"}}

    result = forecast(item, {"printTime": 50 * 3600.0}, rates)

    # Days: 2 days left; print time: 25 days left.
    assert result["trigger"] == "days"
    assert result["dueAt"] == pytest.approx(NOW + 2 * DAY)
    assert result["daysDueAt"] == pytest.approx(NOW + 2 * DAY)
    assert result["counterDueAt"] == pytest.approx(NOW + 25 * DAY)


def test_an_unused_counter_has_no_date():
    item = task(counter="printTime", interval=100 * 3600.0)
    rates = {"printTime": {"perDay": 0.0, "days": 30, "basis": "recent"}}

    result = forecast(item, {"printTime": 3600.0}, rates)

    assert result["dueAt"] is None
    assert result["trigger"] is None


def test_a_due_task_on_days_says_since_when():
    item = task(intervalDays=7)

    result = forecast(item, {}, {})

    assert result["dueSince"] == pytest.approx(NOW - 3 * DAY)
    assert result["projected"] is False


def test_a_reached_counter_is_due_now_without_a_known_start():
    item = task(counter="printTime", interval=100 * 3600.0, intervalDays=30)

    result = forecast(item, {"printTime": 120 * 3600.0}, {})

    assert result["dueAt"] == NOW
    assert result["trigger"] == "counter"
    assert result["projected"] is False
    assert result["dueSince"] is None
