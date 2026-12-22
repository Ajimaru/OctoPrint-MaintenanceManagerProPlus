"""Tests for the fan run time: counting, M106/M107 and the fans per connector."""

from types import SimpleNamespace

import pytest
from test_printer_setup import U1_SETTINGS

from octoprint_MaintenanceManagerProPlus.utils import fantime
from octoprint_MaintenanceManagerProPlus.utils.fantime import FanTime

# ~~ counting


def test_a_running_fan_counts_until_the_next_update():
    fans = FanTime()
    fans.update({"fan": 0.5, "e1_fan": 0.0}, 100.0)
    fans.update({"fan": 0.5, "e1_fan": 1.0}, 105.0)
    fans.update({"fan": 0.0, "e1_fan": 1.0}, 112.0)

    assert fans.totals() == {"fan": 12.0, "e1_fan": 7.0}


def test_a_fan_left_out_stops_and_keeps_its_time():
    fans = FanTime({"fan": 50})
    fans.update({"fan": 1.0}, 0.0)
    fans.update({}, 10.0)
    fans.update({}, 20.0)

    assert fans.totals() == {"fan": 60.0}


def test_a_long_gap_counts_only_up_to_the_limit():
    fans = FanTime()
    fans.update({"fan": 1.0}, 0.0)
    fans.update({"fan": 1.0}, 10_000.0)

    assert fans.totals()["fan"] == FanTime.MAX_GAP


def test_a_clock_going_back_adds_nothing():
    fans = FanTime()
    fans.update({"fan": 1.0}, 50.0)
    fans.update({"fan": 1.0}, 40.0)

    assert fans.totals()["fan"] == 0.0


@pytest.mark.parametrize("speed", [None, "1", True, float("nan"), -0.5, 0])
def test_only_a_positive_speed_runs(speed):
    fans = FanTime()
    fans.update({"fan": speed}, 0.0)
    fans.update({"fan": speed}, 5.0)

    assert fans.totals()["fan"] == 0.0


# ~~ serial


@pytest.mark.parametrize(
    "line, expected",
    [
        ("M106", ("fan0", 1.0)),
        ("M106 S255", ("fan0", 1.0)),
        ("M106 S0", ("fan0", 0.0)),
        ("M106 P1 S127.5", ("fan1", 0.5)),
        ("m106 p2 s300", ("fan2", 1.0)),
        ("M107", ("fan0", 0.0)),
        ("M107 P3", ("fan3", 0.0)),
        ("  M106 S51 ; part fan 20 %", ("fan0", 0.2)),
        ("M106 ; P1", ("fan0", 1.0)),
    ],
)
def test_fan_commands(line, expected):
    fanId, speed = fantime.parseFanCommand(line)

    assert fanId == expected[0]
    assert speed == pytest.approx(expected[1])


@pytest.mark.parametrize("line", ["M1060", "G1 X10", "M104 S200", "; M106", "", None])
def test_other_lines_are_no_fan_commands(line):
    assert fantime.parseFanCommand(line) is None


def test_serial_fans_follow_the_tools_and_the_fans_seen():
    fans = fantime.serialFans(2, [3, 1, 0, "x"])

    rows = [
        (fan["id"], fan["role"], fan["tool"], fan["defaultOn"], fan["assumed"])
        for fan in fans
    ]
    assert rows == [
        ("fan0", "part", 0, True, False),
        ("hotend0", "hotend", 0, True, True),
        ("hotend1", "hotend", 1, True, True),
        ("fan1", "other", None, False, False),
        ("fan3", "other", None, False, False),
    ]
    assert fans[1]["source"] == "tool0"


def test_an_assumed_hotend_fan_runs_from_50_degrees():
    fans = fantime.serialFans(2)
    temperatures = {
        "tool0": {"actual": 50.0, "target": 0.0},
        "tool1": {"actual": 49.9, "target": 210.0},
        "bed": {"actual": 60.0, "target": 60.0},
    }

    assert fantime.hotendFanSpeeds(temperatures, fans) == {"hotend0": 1.0, "hotend1": 0.0}
    assert fantime.hotendFanSpeeds({}, fans) == {"hotend0": 0.0, "hotend1": 0.0}


# ~~ Bambu


def test_bambu_fans_per_model():
    assert [fan["id"] for fan in fantime.bambuFans("a1_mini")] == ["part", "heatbreak"]
    assert [fan["id"] for fan in fantime.bambuFans("x1c")] == [
        "part",
        "aux",
        "chamber",
        "heatbreak",
    ]
    assert [fan["defaultOn"] for fan in fantime.bambuFans("p1s")] == [
        True,
        False,
        False,
        True,
    ]
    assert fantime.bambuFans(None) == []


def test_only_the_bambu_hotend_fan_is_assumed():
    fans = fantime.bambuFans("p1s")

    assert [fan["id"] for fan in fans if fan["assumed"]] == ["heatbreak"]
    assert fantime.hotendFanSpeeds({"tool0": {"actual": 205.0}}, fans) == {
        "heatbreak": 1.0
    }


def test_bambu_speeds_come_from_the_climate_state():
    climate = SimpleNamespace(
        part_cooling_fan_speed_percent=40,
        heatbreak_fan_speed_percent=0,
        aux_fan_speed_percent=0,
    )
    fans = fantime.bambuFans("p1s")

    assert fantime.bambuFanSpeeds(climate, fans) == {"part": 0.4, "aux": 0.0}


# ~~ Klipper


def test_klipper_fans_of_a_multi_tool_printer():
    fans = {fan["id"]: fan for fan in fantime.klipperFans(U1_SETTINGS)}

    assert fans["fan"]["role"] == "part" and fans["fan"]["tool"] == 0
    assert (
        fans["e0_nozzle_fan"]["role"] == "hotend" and fans["e0_nozzle_fan"]["tool"] == 0
    )
    # A fan_generic on the board of the second tool head is its part cooling fan.
    assert fans["e1_fan"]["role"] == "part" and fans["e1_fan"]["tool"] == 1
    assert fans["e1_nozzle_fan"]["tool"] == 1
    # A heater_fan for every extruder and fans on the main board are other fans.
    assert fans["power_fan"]["role"] == "other"
    assert fans["cavity_fan"]["role"] == "other"
    assert [
        fan["id"] for fan in fantime.klipperFans(U1_SETTINGS) if fan["defaultOn"]
    ] == [
        "fan",
        "e0_nozzle_fan",
        "e1_fan",
        "e1_nozzle_fan",
    ]


def test_klipper_fans_of_a_single_board_printer():
    settings = {
        "fan": {"pin": "PA8"},
        "heater_fan hotend_fan": {"pin": "PE5"},
        "fan_generic exhaust": {"pin": "PD12"},
        "controller_fan board": {"pin": "PD13"},
        "temperature_fan chamber": {"pin": "PD14"},
    }
    fans = fantime.klipperFans(settings)

    assert [(fan["id"], fan["role"], fan["tool"]) for fan in fans] == [
        ("fan", "part", 0),
        # heater_fan heats with "extruder" unless configured otherwise.
        ("hotend_fan", "hotend", 0),
        ("exhaust", "other", None),
        ("board", "other", None),
        ("chamber", "other", None),
    ]


def test_klipper_names_used_twice_get_their_section_type():
    settings = {"fan_generic chamber": {}, "temperature_fan chamber": {}}

    assert [fan["id"] for fan in fantime.klipperFans(settings)] == [
        "chamber",
        "temperature_fan_chamber",
    ]
    assert fantime.klipperFans(None) == []


def test_klipper_speeds_by_object_name():
    fans = fantime.klipperFans(
        {"fan": {}, "heater_fan e0_nozzle_fan": {"heater": "extruder"}}
    )
    status = {
        "fan": {"speed": 0.3, "rpm": 0.0},
        "heater_fan E0_Nozzle_Fan": {"speed": 1.0},
    }
    names = {"heater_fan e0_nozzle_fan": "heater_fan E0_Nozzle_Fan"}

    assert fantime.klipperFanSpeeds(status, fans, names) == {
        "fan": 0.3,
        "e0_nozzle_fan": 1.0,
    }
    assert fantime.klipperFanSpeeds({"fan": {}}, fans) == {}
