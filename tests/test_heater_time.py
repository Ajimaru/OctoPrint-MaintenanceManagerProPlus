"""Tests for the heater on-time accounting."""

from octoprint_MaintenanceManagerProPlus.utils.heatertime import (
    HeaterTime,
    profileHeaters,
)


def temps(time=0, **heaters):
    """A data set as OctoPrint passes it to on_printer_add_temperature."""
    data = {"time": time}
    for name, target in heaters.items():
        data[name] = {"actual": 20.0, "target": target}
    return data


def test_time_counts_while_the_target_is_above_zero():
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0, tool0=0.0), 100.0)
    heaters.update(temps(bed=60.0, tool0=0.0), 102.0)
    heaters.update(temps(bed=60.0, tool0=0.0), 104.5)

    assert heaters.totals() == {"bed": 4.5, "tool0": 0.0}


def test_an_interval_counts_for_the_state_at_its_start():
    heaters = HeaterTime()
    heaters.update(temps(tool0=0.0), 100.0)
    heaters.update(temps(tool0=200.0), 102.0)  # switched on
    heaters.update(temps(tool0=200.0), 104.0)
    heaters.update(temps(tool0=0.0), 106.0)  # switched off
    heaters.update(temps(tool0=0.0), 108.0)

    assert heaters.totals() == {"tool0": 4.0}


def test_the_first_update_only_starts_counting():
    heaters = HeaterTime({"bed": 10})
    heaters.update(temps(bed=60.0), 5000.0)

    assert heaters.totals() == {"bed": 10.0}


def test_a_long_gap_counts_at_most_max_gap():
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0), 0.0)
    heaters.update(temps(bed=60.0), 3600.0)

    assert heaters.totals() == {"bed": HeaterTime.MAX_GAP}


def test_an_update_without_heaters_closes_the_intervals():
    # OctoPrint sends one on disconnect; the time until the next connect is not counted.
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0, tool0=200.0), 0.0)
    heaters.update({"time": 2}, 2.0)
    heaters.update(temps(bed=60.0, tool0=200.0), 100.0)
    heaters.update(temps(bed=60.0, tool0=200.0), 101.0)

    assert heaters.totals() == {"bed": 3.0, "tool0": 3.0}


def test_every_tool_and_the_chamber_count_on_their_own():
    heaters = HeaterTime()
    heaters.update(temps(tool0=200.0, tool1=0.0, tool10=180.0, chamber=40.0), 0.0)
    heaters.update(temps(tool0=200.0, tool1=210.0, tool10=180.0, chamber=0.0), 5.0)
    heaters.update(temps(tool0=0.0, tool1=210.0, tool10=0.0, chamber=0.0), 7.0)

    assert heaters.totals() == {"tool0": 7.0, "tool1": 2.0, "tool10": 7.0, "chamber": 5.0}


def test_a_missing_or_odd_target_counts_as_off():
    heaters = HeaterTime()
    data = {
        "bed": {"actual": 60.0, "target": None},
        "tool0": {"actual": 200.0},
        "tool1": {"actual": 200.0, "target": "200"},
        "tool2": {"actual": 200.0, "target": True},
        "chamber": None,
    }
    heaters.update(data, 0.0)
    heaters.update(data, 10.0)

    assert heaters.totals() == {
        "bed": 0.0,
        "tool0": 0.0,
        "tool1": 0.0,
        "tool2": 0.0,
        "chamber": 0.0,
    }


def test_keys_that_are_no_heaters_are_ignored():
    heaters = HeaterTime()
    data = {"time": 1, "W": {"actual": 30.0, "target": 50.0}, "toolX": {"target": 1.0}}
    heaters.update(data, 0.0)
    heaters.update(data, 10.0)

    assert heaters.totals() == {}


def test_a_reported_heater_appears_with_zero_seconds():
    heaters = HeaterTime({"tool0": 12})
    heaters.update(temps(tool0=0.0, bed=0.0), 0.0)

    assert heaters.totals() == {"tool0": 12.0, "bed": 0.0}


def test_a_clock_going_backwards_adds_nothing():
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0), 100.0)
    heaters.update(temps(bed=60.0), 90.0)

    assert heaters.totals() == {"bed": 0.0}


# ~~ heaters of the printer profile


def profile(count=1, shared=False, bed=True, chamber=False):
    return {
        "extruder": {"count": count, "sharedNozzle": shared},
        "heatedBed": bed,
        "heatedChamber": chamber,
    }


def test_the_profile_names_its_hotends_bed_and_chamber():
    assert profileHeaters(profile()) == {"tool0", "bed"}
    assert profileHeaters(profile(count=4, chamber=True)) == {
        "tool0",
        "tool1",
        "tool2",
        "tool3",
        "bed",
        "chamber",
    }
    assert profileHeaters(profile(bed=False)) == {"tool0"}


def test_a_shared_nozzle_is_one_hotend():
    # A filament changer feeds several extruders into one nozzle and heater.
    assert profileHeaters(profile(count=4, shared=True)) == {"tool0", "bed"}


def test_an_odd_extruder_count_falls_back_to_one():
    assert profileHeaters(profile(count="many")) == {"tool0", "bed"}
    assert profileHeaters({"heatedBed": True}) == {"tool0", "bed"}


def test_without_a_profile_every_heater_counts():
    assert profileHeaters(None) is None


def test_sources_keep_their_own_intervals():
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0), 100.0)
    heaters.update({"chamber": {"target": 1.0}}, 100.0, source="chamber")
    # A temperature update without the chamber leaves the chamber's interval open.
    heaters.update(temps(bed=60.0), 110.0)
    heaters.update({"chamber": {"target": 0.0}}, 120.0, source="chamber")
    heaters.update(temps(bed=0.0), 120.0)

    assert heaters.totals() == {"bed": 20.0, "chamber": 20.0}


def test_an_empty_update_closes_only_its_own_source():
    heaters = HeaterTime()
    heaters.update(temps(bed=60.0), 100.0)
    heaters.update({"chamber": {"target": 1.0}}, 100.0, source="chamber")
    heaters.update({}, 110.0, source="chamber")
    heaters.update({}, 130.0, source="chamber")
    heaters.update(temps(bed=60.0), 130.0)

    assert heaters.totals() == {"bed": 30.0, "chamber": 10.0}
