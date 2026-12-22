import math

import pytest

from octoprint_MaintenanceManagerProPlus.utils import filtertime
from octoprint_MaintenanceManagerProPlus.utils.filtertime import (
    READING_BASE,
    READING_COUNTED,
    READING_IMPLAUSIBLE,
    READING_RESET,
    READING_UNCHANGED,
    FilterTime,
    FilterValidationError,
    isRunning,
    pandaFromKlipper,
    pandaFromPlugin,
    pandaRunning,
    purifierSeconds,
    runningIds,
    validateFilter,
)

# ~~ counting


def test_a_running_filter_gets_the_time_until_the_next_update():
    time = FilterTime({"1": 10, "2": 0})
    time.update({"1"}, 100.0)
    time.update({"2"}, 130.0)
    time.update(set(), 160.0)

    assert time.totals() == {"1": 40.0, "2": 30.0}


def test_a_long_gap_counts_up_to_the_limit():
    time = FilterTime({"1": 0})
    time.update({"1"}, 0.0)
    time.update({"1"}, 10000.0)

    assert time.totals() == {"1": FilterTime.MAX_GAP}


def test_unknown_and_removed_filters_get_no_time():
    time = FilterTime({"1": 0})
    time.add("2")
    time.update({"1", "2", "9"}, 0.0)
    time.remove("2")
    time.update(set(), 5.0)

    assert time.totals() == {"1": 5.0}


def test_a_filter_added_again_keeps_its_time():
    time = FilterTime({"1": 7})
    time.add("1")

    assert time.totals() == {"1": 7.0}


def test_the_first_reading_of_a_printer_counter_only_sets_the_base():
    time = FilterTime({"1": 0})

    assert time.addReading("1", 50355.7, 1000.0) == READING_BASE
    assert time.addReading("1", 50365.7, 1010.0) == READING_COUNTED
    assert time.totals() == {"1": pytest.approx(10.0)}
    assert time.bases() == {"1": (50365.7, 1010.0)}


def test_the_printer_counted_while_octoprint_was_off_counts():
    time = FilterTime({"1": 0}, {"1": (100.0, 1000.0)})

    assert time.addReading("1", 3700.0, 4700.0) == READING_COUNTED
    assert time.totals() == {"1": 3600.0}


def test_a_reset_printer_counter_moves_the_base_only():
    time = FilterTime({"1": 60}, {"1": (5000.0, 1000.0)})

    assert time.addReading("1", 20.0, 1030.0) == READING_RESET
    assert time.totals() == {"1": 60.0}
    assert time.addReading("1", 25.0, 1035.0) == READING_COUNTED
    assert time.totals() == {"1": 65.0}


def test_a_counter_ahead_of_the_clock_is_not_counted():
    time = FilterTime({"1": 0}, {"1": (0.0, 1000.0)})

    assert time.addReading("1", 500.0, 1010.0) == READING_IMPLAUSIBLE
    assert time.totals() == {"1": 0.0}
    assert time.bases()["1"] == (500.0, 1010.0)


def test_a_counter_counting_in_steps_read_more_often_counts_every_step():
    # The U1 adds 30 s every 30 s, read every 5 s.
    time = FilterTime({"1": 0})
    assert time.addReading("1", 65356.4, 1000.0) == READING_BASE
    raw, wall = 65356.4, 1000.0
    for step in range(1, 13):
        wall += 5.0
        if step % 6 == 2:
            raw += 30.0
            assert time.addReading("1", raw, wall) == READING_COUNTED
        else:
            assert time.addReading("1", raw, wall) == READING_UNCHANGED

    assert time.totals() == {"1": pytest.approx(60.0)}


def test_an_unchanged_reading_keeps_the_time_of_the_base():
    time = FilterTime({"1": 0}, {"1": (100.0, 1000.0)})

    assert time.addReading("1", 100.0, 1005.0) == READING_UNCHANGED
    assert time.bases() == {"1": (100.0, 1000.0)}


def test_readings_of_unknown_filters_or_bad_values_are_ignored():
    time = FilterTime({"1": 0})

    assert time.addReading("9", 10.0, 1.0) is None
    assert time.addReading("1", math.nan, 1.0) is None
    assert time.bases() == {}


def test_a_forgotten_base_starts_again():
    time = FilterTime({"1": 0}, {"1": (100.0, 1.0)})
    time.forgetBase("1")

    assert time.addReading("1", 5000.0, 10.0) == READING_BASE
    assert time.totals() == {"1": 0.0}


def test_stored_bases_must_be_two_numbers():
    time = FilterTime({"1": 0}, {"1": (1.0, None), "2": [3.0, 4.0], "3": "x"})

    assert time.bases() == {"2": (3.0, 4.0)}


# ~~ Panda Breath


def test_the_panda_breath_state_from_klipper():
    state = pandaFromKlipper(
        {"connected": True, "work_on": True, "work_mode": 1, "auto_filtertemp": 30}
    )

    assert state == {"connected": True, "on": True, "mode": "auto", "threshold": 30.0}
    assert pandaFromKlipper({"work_on": True, "work_mode": True})["mode"] is None
    assert pandaFromKlipper(None) is None


def test_a_klipper_without_the_panda_breath_reports_no_state():
    fields = ["connected", "work_on", "work_mode", "auto_filtertemp"]

    assert pandaFromKlipper(dict.fromkeys(fields)) is None
    assert pandaFromKlipper({}) is None


def test_the_panda_breath_state_from_its_plugin():
    state = pandaFromPlugin(
        {"connected": True, "heater_on": "1", "mode": "dry", "filter_threshold": 45}
    )

    assert state == {"connected": True, "on": True, "mode": "dry", "threshold": 45.0}
    assert pandaFromPlugin({"mode": "boost"})["mode"] is None
    assert pandaFromPlugin([]) is None


@pytest.mark.parametrize(
    "state, bed, running",
    [
        ({"connected": True, "on": True, "mode": "manual"}, None, True),
        ({"connected": True, "on": True, "mode": "dry"}, None, True),
        ({"connected": True, "on": True, "mode": "auto", "threshold": 30.0}, 30.0, True),
        ({"connected": True, "on": True, "mode": "auto", "threshold": 30.0}, 29.9, False),
        ({"connected": True, "on": True, "mode": "auto", "threshold": None}, 80.0, False),
        ({"connected": True, "on": True, "mode": "auto", "threshold": 30.0}, None, False),
        ({"connected": True, "on": True, "mode": "standby"}, 80.0, False),
        ({"connected": True, "on": False, "mode": "manual"}, 80.0, False),
        ({"connected": False, "on": True, "mode": "manual"}, 80.0, False),
        (None, 80.0, False),
    ],
)
def test_when_the_panda_breath_runs_its_filter_fan(state, bed, running):
    assert pandaRunning(state, bed) is running


def test_the_purifier_counter():
    assert purifierSeconds({"inner_fan_work_time": 50355.7}) == 50355.7
    assert purifierSeconds({"inner_fan_work_time": -1}) is None
    assert purifierSeconds({"inner_fan_work_time": True}) is None
    assert purifierSeconds(None) is None


# ~~ running

INPUTS = {
    "connected": True,
    "speeds": {"exhaust": 0.4, "cavity": 0.0},
    "heatersOn": {"chamber"},
    "printing": True,
    "panda": {"connected": True, "on": True, "mode": "manual"},
    "bedActual": 60.0,
}


def airFilter(source, ref=None, filterId="1", manualOn=False):
    return {"id": filterId, "source": source, "ref": ref, "manualOn": manualOn}


@pytest.mark.parametrize(
    "entry, running",
    [
        (airFilter("fan", "exhaust"), True),
        (airFilter("fan", "cavity"), False),
        (airFilter("fan", "gone"), False),
        (airFilter("heater", "chamber"), True),
        (airFilter("heater", "bed"), False),
        (airFilter("print"), True),
        (airFilter("pandaBreath"), True),
        (airFilter("printerCounter"), False),
        (airFilter("manual", manualOn=True), True),
        (airFilter("manual"), False),
        (airFilter("bogus"), False),
    ],
)
def test_each_source_decides_when_its_filter_runs(entry, running):
    assert isRunning(entry, INPUTS) is running


def test_without_a_printer_only_switches_and_the_panda_breath_run():
    inputs = {**INPUTS, "connected": False}

    assert isRunning(airFilter("fan", "exhaust"), inputs) is False
    assert isRunning(airFilter("heater", "chamber"), inputs) is False
    assert isRunning(airFilter("print"), inputs) is False
    assert isRunning(airFilter("manual", manualOn=True), inputs) is True
    assert isRunning(airFilter("pandaBreath"), inputs) is True


def test_running_ids_only_of_counted_filters():
    filters = [
        airFilter("print", filterId="1"),
        airFilter("manual", filterId="2", manualOn=True),
        airFilter("fan", "cavity", filterId="3"),
    ]

    assert runningIds(filters, INPUTS) == {"1", "2"}
    assert runningIds(filters, INPUTS, counted={"2"}) == {"2"}


# ~~ input checks

CHOICES = {
    "fans": ["exhaust", "cavity"],
    "heaters": ["tool0", "bed", "chamber"],
    "print": True,
    "manual": True,
    "pandaBreath": False,
    "printerCounter": True,
}


def test_a_valid_new_filter_with_its_replacement_task():
    fields = validateFilter(
        {
            "name": "  HEPA ",
            "place": " lid ",
            "source": "fan",
            "ref": "exhaust",
            "replaceAfterHours": 300,
            "alreadyRanHours": 12.5,
            "taskName": "Replace HEPA",
        },
        CHOICES,
        isNew=True,
    )

    assert fields == {
        "name": "HEPA",
        "place": "lid",
        "source": "fan",
        "ref": "exhaust",
        "replaceAfterSeconds": 300 * 3600.0,
        "alreadyRanSeconds": 12.5 * 3600.0,
        "taskName": "Replace HEPA",
    }


def test_a_new_filter_without_a_task():
    fields = validateFilter(
        {"name": "A", "source": "print", "ref": "x"}, CHOICES, isNew=True
    )

    assert fields["ref"] is None
    assert fields["replaceAfterSeconds"] is None
    assert fields["alreadyRanSeconds"] == 0.0
    assert fields["taskName"] is None


def test_an_edit_takes_no_task_fields():
    fields = validateFilter(
        {"name": "A", "source": "manual", "replaceAfterHours": 5}, CHOICES
    )

    assert fields == {"name": "A", "place": "", "source": "manual", "ref": None}


@pytest.mark.parametrize(
    "data, message",
    [
        ({"source": "print"}, "A name is required"),
        (
            {"name": "x" * 101, "source": "print"},
            "The name is longer than 100 characters",
        ),
        ({"name": "A", "place": 3, "source": "print"}, "The place must be text"),
        ({"name": "A", "source": "smartPlug"}, "Unknown source: smartPlug"),
        ({"name": "A", "source": "fan"}, "Choose the fan"),
        ({"name": "A", "source": "heater", "ref": ""}, "Choose the heater"),
        ({"name": "A", "source": "fan", "ref": "nope"}, "Unknown fan: nope"),
        (
            {"name": "A", "source": "pandaBreath"},
            "This printer offers no source pandaBreath",
        ),
    ],
)
def test_invalid_filters_are_refused(data, message):
    with pytest.raises(FilterValidationError) as error:
        validateFilter(data, CHOICES)

    assert message in error.value.messages


@pytest.mark.parametrize(
    "data",
    [
        {"replaceAfterHours": 0},
        {"replaceAfterHours": -1},
        {"replaceAfterHours": "10"},
        {"replaceAfterHours": filtertime.MAX_HOURS + 1},
        {"replaceAfterHours": 10, "alreadyRanHours": -1},
        {"replaceAfterHours": 10, "taskName": ""},
        {"replaceAfterHours": 10, "taskName": "x" * 101},
    ],
)
def test_bad_task_fields_of_a_new_filter_are_refused(data):
    with pytest.raises(FilterValidationError):
        validateFilter(
            {"name": "A", "source": "print", "taskName": "T", **data}, CHOICES, isNew=True
        )


def test_an_edited_filter_keeps_a_source_the_printer_no_longer_offers():
    current = {"source": "fan", "ref": "nevermore"}

    fields = validateFilter(
        {"name": "A", "source": "fan", "ref": "nevermore"}, CHOICES, current=current
    )
    assert fields["ref"] == "nevermore"
    with pytest.raises(FilterValidationError):
        validateFilter(
            {"name": "A", "source": "fan", "ref": "other"}, CHOICES, current=current
        )
    current = {"source": "pandaBreath", "ref": None}
    assert validateFilter(
        {"name": "A", "source": "pandaBreath"}, CHOICES, current=current
    )


def test_a_filter_must_be_an_object():
    with pytest.raises(FilterValidationError):
        validateFilter(None, CHOICES)
