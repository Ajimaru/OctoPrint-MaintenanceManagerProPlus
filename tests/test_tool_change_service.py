"""Tests for ToolChangeService: tool changes a Klipper printer counts itself."""

import logging
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from octoprint_MaintenanceManagerProPlus.services.FanService import FanService
from octoprint_MaintenanceManagerProPlus.services.ToolChangeService import (
    ToolChangeService,
)
from octoprint_MaintenanceManagerProPlus.utils import moonraker as moonraker_module
from tests.test_database_external import FakeServer
from tests.test_job_travel_service import TOOLHEAD_GCODE
from tests.test_plugin_database import start_plugin

HEADS = ("extruder", "extruder1", "extruder2", "extruder3")
PROFILE = {"id": "heads", "extruder": {"count": 4, "sharedNozzle": False}}


class FakeTracking:
    def __init__(self, tools=4):
        self.tools = tools
        self.toolChanges = [0] * tools
        self.calls = 0

    def toolConfig(self):
        return self.tools, False

    def addTravel(self, x, y, z, extrusion=(), toolChanges=()):
        assert (x, y, z, tuple(extrusion)) == (0, 0, 0, ())
        self.calls += 1
        for index, count in enumerate(toolChanges):
            self.toolChanges[index] += count

    def processFanSpeeds(self, speeds):
        pass


def klipper(host="192.0.2.10", **kwargs):
    parameters = {"connector": "moonraker", "host": host, "port": 7125}
    return SimpleNamespace(
        connector="moonraker", connection_parameters=parameters, **kwargs
    )


def make(tools=4, connection=None):
    printer = SimpleNamespace(current_connection=connection or klipper())
    tracking = FakeTracking(tools)
    service = ToolChangeService(SimpleNamespace(_printer=printer), tracking)
    return service, tracking, printer


def status(*counts):
    return {name: {"switch_count": count} for name, count in zip(HEADS, counts)}


# ~~ what is read


def test_the_number_of_every_tool_head_is_read():
    service, _, _ = make()
    assert service.klipperObjects() == {name: ["switch_count"] for name in HEADS}


def test_a_printer_with_one_head_changes_no_tools():
    assert make(tools=1)[0].klipperObjects() == {}


# ~~ counting


def test_the_first_reading_is_the_start_and_later_pickups_count_on_their_head():
    service, tracking, _ = make()

    service.noteKlipperStatus(status(210, 267, 135, 289))
    assert tracking.toolChanges == [0, 0, 0, 0]

    service.noteKlipperStatus(status(211, 267, 137, 289))
    service.noteKlipperStatus(status(211, 268, 137, 289))
    assert tracking.toolChanges == [1, 1, 2, 0]


def test_an_unchanged_reading_books_nothing():
    service, tracking, _ = make()
    service.noteKlipperStatus(status(1, 2, 3, 4))
    service.noteKlipperStatus(status(1, 2, 3, 4))
    assert tracking.calls == 0


def test_a_number_that_went_back_is_a_new_start(caplog):
    service, tracking, _ = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    with caplog.at_level(logging.INFO):
        service.noteKlipperStatus(status(0, 268, 135, 289))
    assert tracking.toolChanges == [0, 1, 0, 0]
    assert "went back" in caplog.text

    service.noteKlipperStatus(status(3, 268, 135, 289))
    assert tracking.toolChanges == [3, 1, 0, 0]


def test_a_failed_reading_is_made_up_for_by_the_next_one():
    service, tracking, _ = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    service.noteKlipperStatus(None)
    service.noteKlipperStatus({})
    service.noteKlipperStatus(status(212, 267, 135, 290))

    assert tracking.toolChanges == [2, 0, 0, 1]


@pytest.mark.parametrize("value", [None, True, "7", 7.5, -1, [7]])
def test_what_is_no_whole_number_is_no_reading(value):
    service, tracking, _ = make()
    service.noteKlipperStatus(status(5, 5, 5, 5))

    service.noteKlipperStatus({"extruder": {"switch_count": value}, "extruder1": None})
    service.noteKlipperStatus(status(6, 5, 5, 5))

    assert tracking.toolChanges == [1, 0, 0, 0]


def test_klippers_own_spelling_of_the_names_is_used():
    service, tracking, _ = make(tools=2)
    names = {"extruder": "extruder", "extruder1": "Extruder1"}

    service.noteKlipperStatus({"Extruder1": {"switch_count": 4}}, names)
    service.noteKlipperStatus({"Extruder1": {"switch_count": 5}}, names)

    assert tracking.toolChanges == [0, 1]


def test_changes_made_while_the_connection_was_lost_count_afterwards():
    service, tracking, printer = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    printer.current_connection = None
    service.noteKlipperStatus(None)
    printer.current_connection = klipper()
    service.noteKlipperStatus(status(210, 270, 135, 289))

    assert tracking.toolChanges == [0, 3, 0, 0]


def test_the_numbers_of_another_printer_are_a_new_start():
    service, tracking, printer = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    printer.current_connection = klipper("192.0.2.20")
    service.noteKlipperStatus(status(5000, 5000, 5000, 5000))
    service.noteKlipperStatus(status(5000, 5001, 5000, 5000))

    assert tracking.toolChanges == [0, 1, 0, 0]


def test_a_reading_that_comes_after_the_connection_went_is_left_to_the_next_one():
    service, tracking, printer = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    printer.current_connection = None
    service.noteKlipperStatus(status(211, 267, 135, 289))
    printer.current_connection = klipper()
    service.noteKlipperStatus(status(212, 267, 135, 289))

    assert tracking.toolChanges == [2, 0, 0, 0]


# ~~ whether the print file's changes are left out


def test_the_printer_counts_from_its_first_reading_on():
    service, _, printer = make()
    connection = printer.current_connection
    assert service.isCounting(connection) is False

    service.noteKlipperStatus({"extruder": {"switch_count": None}})
    assert service.isCounting(connection) is False

    service.noteKlipperStatus(status(210, 267, 135, 289))
    assert service.isCounting(connection) is True


def test_a_lost_connection_still_belongs_to_the_printer_that_counts():
    service, _, printer = make()
    connection = printer.current_connection
    service.noteKlipperStatus(status(210, 267, 135, 289))

    printer.current_connection = None

    # The print that ends with the connection is not counted from its file as well.
    assert service.isCounting(connection) is True


def test_another_printer_does_not_count_before_its_first_reading():
    service, _, _ = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))

    assert service.isCounting(klipper("192.0.2.20")) is False
    assert service.isCounting(SimpleNamespace(connector="serial")) is False


@pytest.mark.parametrize("reading", [{}, {"extruder": {}}, status(None, None)])
def test_a_printer_without_these_numbers_leaves_the_changes_to_the_file(reading):
    service, tracking, printer = make()
    connection = printer.current_connection

    service.noteKlipperStatus(reading)
    assert service.isCounting(connection) is False

    # Another firmware may stop to report them.
    service.noteKlipperStatus(status(210, 267, 135, 289))
    service.noteKlipperStatus(reading)
    assert service.isCounting(connection) is False

    # Klipper leaves them out while it starts; what it counted since is made up for.
    service.noteKlipperStatus(status(211, 267, 135, 289))
    assert service.isCounting(connection) is True
    assert tracking.toolChanges == [1, 0, 0, 0]


def test_a_failed_reading_does_not_tell_that_the_printer_stopped_counting():
    service, _, printer = make()
    service.noteKlipperStatus(status(210, 267, 135, 289))
    service.noteKlipperStatus(None)
    assert service.isCounting(printer.current_connection) is True


def test_without_a_connection_the_printer_read_last_is_meant():
    service, _, _ = make()
    assert service.isCounting() is False
    service.noteKlipperStatus(status(210, 267, 135, 289))
    assert service.isCounting() is True


# ~~ with the fan query


def test_the_numbers_come_with_the_fan_query():
    readings = [status(210, 267, 135, 289), status(210, 269, 135, 289)]
    queries = []

    def callMethod(method, params=None):
        future = Future()
        if method == "printer.objects.list":
            future.set_result({"objects": list(HEADS)})
        else:
            queries.append(params["objects"])
            future.set_result({"status": readings.pop(0)})
        return future

    connection = klipper(_client=SimpleNamespace(call_method=callMethod))
    service, tracking, printer = make(connection=connection)
    setup = SimpleNamespace(countedFans=list)
    fans = FanService(
        SimpleNamespace(_printer=printer), tracking, setup, klipperReaders=(service,)
    )

    fans.poll()
    fans.poll()

    assert queries == [{name: ["switch_count"] for name in HEADS}] * 2
    assert tracking.toolChanges == [0, 2, 0, 0]


# ~~ with the whole plugin


def test_every_pickup_counts_once(tmp_path, monkeypatch):
    pickups = [210, 267, 135, 289]

    def callMethod(method, params=None):
        future = Future()
        if method == "printer.objects.list":
            future.set_result({"objects": list(HEADS)})
            return future
        known = {**status(*pickups), "print_stats": {"filename": "part.gcode"}}
        reported = {name: known.get(name, {}) for name in params["objects"]}
        future.set_result({"status": reported})
        return future

    def download(connection, path, target, **kwargs):
        with open(target, "wb") as out:
            out.write(TOOLHEAD_GCODE)
        return True

    monkeypatch.setattr(moonraker_module, "downloadFile", download)
    plugin = start_plugin(tmp_path, FakeServer(str(tmp_path / "db")), monkeypatch)
    plugin._printer_profile_manager.get_current_or_default.return_value = PROFILE
    configfile = SimpleNamespace(settings={name: {} for name in HEADS})
    connection = klipper(
        name="Klipper (Moonraker)",
        job_progress=SimpleNamespace(pos=0, elapsed=0.0),
        _client=SimpleNamespace(call_method=callMethod, _current_configfile=configfile),
    )
    plugin._printer.current_connection = connection
    plugin.setupService.detect()

    def notes():
        counters = (
            counter
            for part in plugin.setupService.payload()["parts"]
            for counter in part["counters"]
        )
        return {
            counter["note"]
            for counter in counters
            if counter["key"].startswith("toolChanges:")
        }

    # The printer setup tells where they come from, once the printer has answered.
    assert notes() == {"printFile"}
    plugin.fanService.poll()
    assert notes() == {"printerCounter"}
    tracking = plugin.trackingService
    assert tracking.getCounters()["toolChanges"] == [0, 0, 0, 0]

    # Homing takes a head, printing or not.
    pickups[0] += 1
    plugin.fanService.poll()
    assert tracking.getCounters()["toolChanges"] == [1, 0, 0, 0]

    # The file changes to T0, T2, T0 and T2.
    travel = plugin.jobTravelService
    travel._spawn = lambda target, *args: target(*args)
    tracking.startTracking("part.gcode")
    travel.jobStarted("part.gcode")
    connection.job_progress.pos = len(TOOLHEAD_GCODE)
    pickups[0] += 2
    pickups[2] += 2
    travel.poll()
    plugin.fanService.poll()
    travel.jobDone()
    tracking.stopTracking()

    counters = tracking.getCounters()
    assert counters["toolChanges"] == [3, 0, 2, 0]
    assert counters["extrusion"] == pytest.approx([1.5, 0, 5, 0])
