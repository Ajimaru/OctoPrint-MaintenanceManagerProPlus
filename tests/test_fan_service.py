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


def test_fans_read_in_a_file_count_like_sent_ones():
    service, tracking, setup = make(SERIAL, fantime.serialFans(1))

    service.noteFans({"fan0": 0.5, "fan2": 1.0})
    service.noteFans({"fan0": 0.5})
    service.noteFans({})
    # The last command wins, wherever it came from.
    service.noteGCode("M107")

    assert setup.serialFans == [2]
    assert tracking.speeds == [
        {"fan0": 0.5, "hotend0": 0.0},
        {"fan0": 0.0, "hotend0": 0.0},
    ]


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
    service, tracking, _ = make(
        SimpleNamespace(connector="moonraker"), fantime.serialFans(1)
    )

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


def bambu(**climate):
    state = SimpleNamespace(climate=SimpleNamespace(**climate))
    return SimpleNamespace(
        connector="bambu", _client=SimpleNamespace(printer_state=state)
    )


def test_bambu_fans_come_from_the_climate_state():
    connection = bambu(part_cooling_fan_speed_percent=60)
    service, tracking, _ = make(connection, fantime.bambuFans("a1_mini"))

    service.poll()

    assert tracking.speeds == [{"part": 0.6}]


def test_the_bambu_hotend_fan_follows_the_nozzle():
    # bpm says 0 % although the fan runs.
    connection = bambu(part_cooling_fan_speed_percent=0, heatbreak_fan_speed_percent=0)
    service, tracking, _ = make(connection, fantime.bambuFans("a1_mini"))

    service.noteTemperatures({"tool0": {"actual": 205.0, "target": 205.0}})
    service.poll()
    service.poll()
    service.noteTemperatures({"tool0": {"actual": 49.0, "target": 0.0}})
    service.poll()

    assert tracking.speeds == [
        {"part": 0.0, "heatbreak": 1.0},
        {"part": 0.0, "heatbreak": 1.0},
        {"part": 0.0, "heatbreak": 0.0},
    ]


def test_a_new_bambu_connection_starts_with_the_hotend_fan_stopped():
    connection = bambu(part_cooling_fan_speed_percent=0)
    service, tracking, _ = make(connection, fantime.bambuFans("a1_mini"))
    service.noteTemperatures({"tool0": {"actual": 205.0}})

    service.disconnected()
    service.poll()

    assert tracking.speeds == [{}, {"part": 0.0}]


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


# ~~ air filters


class FakeAirFilters:
    def __init__(self, fanIds=(), objects=None):
        self.fanIds = set(fanIds)
        self.objects = objects or {}
        self.speeds = []
        self.statuses = []

    def sourceFanIds(self):
        return set(self.fanIds)

    def klipperObjects(self):
        return dict(self.objects)

    def noteFanSpeeds(self, speeds):
        self.speeds.append(dict(speeds))

    def noteKlipperStatus(self, status, names=None):
        self.statuses.append((status, names))


class SetupWithAllFans(FakeSetup):
    def __init__(self, counted, every):
        super().__init__(counted)
        self.every = every

    def countedFans(self):
        return list(self.fans)

    def allFans(self):
        return list(self.every)


def make_with_filters(connection, counted, every, airFilters):
    plugin = SimpleNamespace(_printer=SimpleNamespace(current_connection=connection))
    tracking = FakeTracking()
    setup = SetupWithAllFans(counted, every)
    # The service asks the setup for every fan only for the air filters.
    setup_fans = setup.allFans
    service = FanService(plugin, tracking, setup, airFilters=airFilters)
    setup.fans = counted
    service._setupService = SimpleNamespace(
        countedFans=setup.countedFans,
        fans=setup_fans,
        noteSerialFan=setup.noteSerialFan,
    )
    return service, tracking


def test_a_fan_an_air_filter_runs_on_is_read_but_not_counted():
    calls = []

    def call_method(method, params=None):
        calls.append((method, params))
        if method == "printer.objects.list":
            return done({"objects": ["fan", "fan_generic Nevermore", "purifier"]})
        return done(
            {
                "status": {
                    "fan": {"speed": 0.25},
                    "fan_generic Nevermore": {"speed": 0.8},
                    "purifier": {"inner_fan_work_time": 120.5},
                }
            }
        )

    nevermore = fantime.fanEntry(
        "nevermore", fantime.ROLE_OTHER, None, "fan_generic nevermore"
    )
    airFilters = FakeAirFilters(
        fanIds={"nevermore"}, objects={"purifier": ["inner_fan_work_time"]}
    )
    service, tracking = make_with_filters(
        moonraker(call_method), [FANS[0]], [FANS[0], nevermore], airFilters
    )

    service.poll()

    # One query for the fans and the air filters' objects.
    assert calls[1] == (
        "printer.objects.query",
        {
            "objects": {
                "fan": ["speed"],
                "fan_generic Nevermore": ["speed"],
                "purifier": ["inner_fan_work_time"],
            }
        },
    )
    assert tracking.speeds == [{"fan": 0.25}]
    assert airFilters.speeds == [{"fan": 0.25, "nevermore": 0.8}]
    status, names = airFilters.statuses[-1]
    assert status["purifier"] == {"inner_fan_work_time": 120.5}
    assert names["fan_generic nevermore"] == "fan_generic Nevermore"


def test_klipper_objects_are_queried_without_counted_fans():
    def call_method(method, params=None):
        if method == "printer.objects.list":
            return done({"objects": ["panda_breath"]})
        return done({"status": {"panda_breath": {"work_on": True}}})

    airFilters = FakeAirFilters(objects={"panda_breath": ["work_on"]})
    service, tracking = make_with_filters(moonraker(call_method), [], [], airFilters)

    service.poll()

    assert tracking.speeds == [{}]
    assert airFilters.statuses[-1][0] == {"panda_breath": {"work_on": True}}


def test_a_failed_query_clears_what_klipper_reported(monkeypatch):
    def call_method(method, params=None):
        raise RuntimeError("not connected")

    monkeypatch.setattr(
        moonraker_module.requests, "request", mock.Mock(side_effect=OSError("down"))
    )
    airFilters = FakeAirFilters(objects={"purifier": ["inner_fan_work_time"]})
    service, _ = make_with_filters(moonraker(call_method), [], [], airFilters)

    service.poll()

    assert airFilters.statuses[-1][0] is None


def test_a_serial_air_filter_fan_follows_m106_without_being_counted():
    fans = fantime.serialFans(1, [2])
    airFilters = FakeAirFilters(fanIds={"fan2"})
    service, tracking = make_with_filters(SERIAL, fans[:2], fans, airFilters)

    service.noteGCode("M106 P2 S255")

    assert tracking.speeds[-1] == {"fan0": 0.0, "hotend0": 0.0}
    assert airFilters.speeds[-1]["fan2"] == 1.0


def test_bambu_reads_the_chamber_fan_for_an_air_filter():
    climate = SimpleNamespace(
        part_cooling_fan_speed_percent=0,
        heatbreak_fan_speed_percent=100,
        exhaust_fan_speed_percent=60,
    )
    connection = SimpleNamespace(
        connector="bambu",
        _client=SimpleNamespace(printer_state=SimpleNamespace(climate=climate)),
    )
    fans = fantime.bambuFans("p1s")
    counted = [fan for fan in fans if fan["defaultOn"]]
    airFilters = FakeAirFilters(fanIds={"chamber"})
    service, tracking = make_with_filters(connection, counted, fans, airFilters)

    service.poll()

    assert "chamber" not in tracking.speeds[-1]
    assert airFilters.speeds[-1]["chamber"] == 0.6
    assert airFilters.statuses[-1] == (None, None)


def test_the_chamber_heater_joins_the_query_of_the_air_filters():
    calls = []

    def call_method(method, params=None):
        calls.append((method, params))
        if method == "printer.objects.list":
            return done({"objects": ["panda_breath", "heater_generic Panda_Breath"]})
        return done(
            {
                "status": {
                    "panda_breath": {"work_on": True},
                    "heater_generic Panda_Breath": {"target": 40.0},
                }
            }
        )

    airFilters = FakeAirFilters(objects={"panda_breath": ["work_on"]})
    chamber = FakeAirFilters(
        objects={
            "heater_generic panda_breath": ["target"],
            "panda_breath": ["work_on", "work_mode"],
        }
    )
    plugin = SimpleNamespace(
        _printer=SimpleNamespace(current_connection=moonraker(call_method))
    )
    service = FanService(
        plugin,
        FakeTracking(),
        FakeSetup([]),
        airFilters=airFilters,
        klipperReaders=(chamber,),
    )

    service.poll()

    assert calls[1] == (
        "printer.objects.query",
        {
            "objects": {
                "panda_breath": ["work_on", "work_mode"],
                "heater_generic Panda_Breath": ["target"],
            }
        },
    )
    assert chamber.statuses[-1][0]["heater_generic Panda_Breath"] == {"target": 40.0}
    assert airFilters.statuses[-1] == chamber.statuses[-1]


def test_a_failing_klipper_reader_leaves_the_others_alone():
    broken = mock.Mock()
    broken.klipperObjects.side_effect = RuntimeError("boom")
    broken.noteKlipperStatus.side_effect = RuntimeError("boom")
    airFilters = FakeAirFilters(objects={"purifier": ["inner_fan_work_time"]})
    service = FanService(
        SimpleNamespace(_printer=SimpleNamespace(current_connection=SERIAL)),
        FakeTracking(),
        FakeSetup([]),
        airFilters=airFilters,
        klipperReaders=(broken,),
    )

    assert service._klipperObjects() == {"purifier": ["inner_fan_work_time"]}
    service.poll()
    assert airFilters.statuses[-1] == (None, None)
