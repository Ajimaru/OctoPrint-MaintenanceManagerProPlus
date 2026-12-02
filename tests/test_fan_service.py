"""Tests for FanService: reading the fan speeds per connector."""

from concurrent.futures import Future
from types import SimpleNamespace
from unittest import mock

import pytest

from octoprint_MaintenanceManagerProPlus.services.FanService import FanService
from octoprint_MaintenanceManagerProPlus.utils import fantime
from octoprint_MaintenanceManagerProPlus.utils import moonraker as moonraker_module


class FakeTracking:
    def __init__(self):
        self.speeds = []

    def processFanSpeeds(self, speeds):
        self.speeds.append(dict(speeds))


class FakeSetup:
    def __init__(self, fans):
        self.fans = fans
        self.serialFans = []

    def countedFans(self):
        return list(self.fans)

    def noteSerialFan(self, index):
        self.serialFans.append(index)


def make(connection, fans):
    plugin = SimpleNamespace(_printer=SimpleNamespace(current_connection=connection))
    tracking = FakeTracking()
    setup = FakeSetup(fans)
    service = FanService(plugin, tracking, setup)
    return service, tracking, setup


def done(result):
    future = Future()
    future.set_result(result)
    return future


# ~~ serial

SERIAL = SimpleNamespace(connector="serial")


def test_m106_and_m107_change_a_serial_fan_at_once():
    service, tracking, _ = make(SERIAL, fantime.serialFans(1))

    service.noteGCode("M106 S127.5")
    service.noteGCode("M106 S127.5")
    service.noteGCode("G1 X10")
    service.noteGCode("M107")

    assert tracking.speeds == [
        {"fan0": 0.5, "hotend0": 0.0},
        {"fan0": 0.0, "hotend0": 0.0},
    ]


def test_a_further_m106_fan_is_reported_to_the_setup():
    service, tracking, setup = make(SERIAL, fantime.serialFans(1))

    service.noteGCode("M106 P2 S255")

    assert setup.serialFans == [2]
    # Not counted until it is switched on in the printer setup.
    assert tracking.speeds == [{"fan0": 0.0, "hotend0": 0.0}]


def test_the_assumed_hotend_fan_follows_the_temperature():
    service, tracking, _ = make(SERIAL, fantime.serialFans(1))

    service.noteTemperatures({"tool0": {"actual": 120.0, "target": 210.0}})
    service.noteTemperatures({"tool0": {"actual": 180.0, "target": 210.0}})
    service.noteTemperatures({"tool0": {"actual": 45.0, "target": 0.0}})

    assert tracking.speeds == [
        {"fan0": 0.0, "hotend0": 1.0},
        {"fan0": 0.0, "hotend0": 0.0},
    ]


def test_temperatures_of_other_connectors_change_no_fan():
    service, tracking, _ = make(SimpleNamespace(connector="bambu"), fantime.serialFans(1))

    service.noteTemperatures({"tool0": {"actual": 120.0}})

    assert tracking.speeds == []


def test_a_serial_poll_repeats_the_current_state():
    service, tracking, _ = make(SERIAL, fantime.serialFans(1))
    service.noteGCode("M106")

    service.poll()

    assert tracking.speeds[-1] == {"fan0": 1.0, "hotend0": 0.0}


def test_a_new_connection_starts_with_the_fans_stopped():
    service, tracking, _ = make(SERIAL, fantime.serialFans(1))
    service.noteGCode("M106")

    service.disconnected()
    service.poll()

    assert tracking.speeds[-2] == {}
    assert tracking.speeds[-1] == {"fan0": 0.0, "hotend0": 0.0}


# ~~ Bambu


def test_bambu_fans_come_from_the_climate_state():
    climate = SimpleNamespace(
        part_cooling_fan_speed_percent=60, heatbreak_fan_speed_percent=100
    )
    connection = SimpleNamespace(
        connector="bambu",
        _client=SimpleNamespace(printer_state=SimpleNamespace(climate=climate)),
    )
    service, tracking, _ = make(connection, fantime.bambuFans("a1_mini"))

    service.poll()

    assert tracking.speeds == [{"part": 0.6, "heatbreak": 1.0}]


def test_bambu_without_a_state_counts_nothing():
    service, tracking, _ = make(
        SimpleNamespace(connector="bambu", _client=None), fantime.bambuFans("a1_mini")
    )

    service.poll()

    assert tracking.speeds == [{}]


# ~~ Moonraker

FANS = fantime.klipperFans(
    {"fan": {}, "heater_fan e0_nozzle_fan": {}, "fan_generic cavity_fan": {}}
)


def moonraker(call_method):
    return SimpleNamespace(
        connector="moonraker",
        connection_parameters={"host": "192.0.2.10", "port": 7125},
        _client=SimpleNamespace(call_method=call_method),
    )


def test_moonraker_fans_are_queried_through_the_connector():
    calls = []

    def call_method(method, params=None):
        calls.append((method, params))
        if method == "printer.objects.list":
            return done({"objects": ["fan", "heater_fan E0_nozzle_fan", "toolhead"]})
        return done(
            {
                "status": {
                    "fan": {"speed": 0.25, "rpm": 0.0},
                    "heater_fan E0_nozzle_fan": {"speed": 1.0},
                }
            }
        )

    counted = [fan for fan in FANS if fan["defaultOn"]]
    service, tracking, _ = make(moonraker(call_method), counted)

    service.poll()
    service.poll()

    assert tracking.speeds == [{"fan": 0.25, "e0_nozzle_fan": 1.0}] * 2
    # The object list is read once per connection; only queries, never a subscription.
    assert [method for method, _ in calls] == [
        "printer.objects.list",
        "printer.objects.query",
        "printer.objects.query",
    ]
    assert calls[1][1] == {
        "objects": {"fan": ["speed"], "heater_fan E0_nozzle_fan": ["speed"]}
    }


def test_moonraker_falls_back_to_http(monkeypatch):
    def call_method(method, params=None):
        raise RuntimeError("not connected")

    response = mock.Mock()
    response.json.return_value = {"result": {"status": {"fan": {"speed": 0.5}}}}
    request = mock.Mock(return_value=response)
    monkeypatch.setattr(moonraker_module.requests, "request", request)
    service, tracking, _ = make(moonraker(call_method), [FANS[0]])

    service.poll()

    assert tracking.speeds == [{"fan": 0.5}]
    assert request.call_args.args == (
        "post",
        "http://192.0.2.10:7125/printer/objects/query",
    )


def test_an_unreachable_moonraker_closes_the_intervals(monkeypatch):
    def call_method(method, params=None):
        raise RuntimeError("not connected")

    monkeypatch.setattr(
        moonraker_module.requests, "request", mock.Mock(side_effect=OSError("down"))
    )
    service, tracking, _ = make(moonraker(call_method), [FANS[0]])

    service.poll()

    assert tracking.speeds == [{}]


# ~~ errors and nothing to read


@pytest.mark.parametrize(
    "connection, fans",
    [(None, FANS), (SimpleNamespace(connector="moonraker"), [])],
)
def test_nothing_to_read_counts_nothing(connection, fans):
    service, tracking, _ = make(connection, fans)

    service.poll()

    assert tracking.speeds == [{}]


def test_a_failing_read_is_logged_and_counts_nothing():
    service, tracking, setup = make(SimpleNamespace(connector="bambu"), [])
    service._logger = mock.Mock()
    service.readSpeeds = mock.Mock(side_effect=ValueError("boom"))

    service.poll()

    assert tracking.speeds == [{}]
    service._logger.exception.assert_called_once()


def test_shutdown_closes_the_intervals():
    service, tracking, _ = make(SERIAL, fantime.serialFans(1))

    service.shutdown()

    assert tracking.speeds == [{}]
