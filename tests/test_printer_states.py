"""Tests for prints as the connectors report them: pauses, resumes and missing ends."""

from types import SimpleNamespace
from unittest import mock

import pytest
from test_job_travel_service import bambu
from test_tracking_service import FakeClock, FakePlugin, FakeTimer

import octoprint_MaintenanceManagerProPlus as plugin_module
from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.services.JobTravelService import (
    JobTravelService,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService

Events = plugin_module.Events
FILE = {"path": "print.gcode.3mf", "origin": "printer"}
ARCHIVED = {"path": "archive/print.gcode.3mf", "origin": "printer"}


class Printer:
    """The plugin with its tracking and travel, fed with the events of a connector."""

    def __init__(self, tmp_path, clock):
        self.clock = clock
        connection, self.info, self.downloads = bambu()
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
        self.tracking = TrackingService(FakePlugin())
        self.tracking.initialize(database)
        plugin = plugin_module.MaintenanceManagerProPlusPlugin()
        plugin._logger = mock.Mock()
        plugin._printer = SimpleNamespace(
            current_connection=connection, current_job=connection.current_job
        )
        plugin._settings = mock.Mock()
        plugin._settings.get_boolean.return_value = False
        plugin._reportJob = mock.Mock()
        plugin.maintenanceModeActive = lambda: False
        plugin.trackingService = self.tracking
        self.travel = JobTravelService(
            plugin, self.tracking, str(tmp_path / "jobtravel"), clock=clock
        )
        self.travel._spawn = lambda target, *args: target(*args)
        self.travel._sleep = lambda seconds: None
        plugin.jobTravelService = self.travel
        self.plugin = plugin

    def fire(self, event, after=0, **payload):
        self.clock.advance(after)
        self.plugin.on_event(event, payload or dict(FILE))

    def state(self, stateId, after=0):
        self.fire(Events.PRINTER_STATE_CHANGED, after, state_id=stateId)

    def layer(self, number):
        self.info.current_layer = number
        self.travel.poll()

    def start(self, **file):
        self.fire(Events.PRINT_STARTED, **file)
        self.state("STARTING")

    def counted(self):
        counters = self.tracking.getCounters()
        return counters["prints"], counters["printTime"], counters["axisX"]

    def reports(self):
        return [
            (call.args[1], call.args[2].get("path"))
            for call in self.plugin._reportJob.call_args_list
            if call.args[0] is not None
        ]


@pytest.fixture
def printer(tmp_path, monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(tracking_module, "now", clock)
    monkeypatch.setattr(tracking_module, "RepeatedTimer", FakeTimer)
    return Printer(tmp_path, clock)


def test_a_bambu_print_with_a_pause_counts_like_one_without(printer):
    printer.start()
    printer.state("PRINTING", after=60)
    printer.layer(1)
    printer.state("PAUSED", after=100)
    # No PrintResumed: the resumed print is reported as started again.
    printer.fire(Events.PRINT_STARTED, after=180)
    printer.state("STARTING")
    printer.state("PRINTING", after=10)
    printer.layer(2)
    printer.fire(Events.PRINT_DONE, after=30)
    printer.state("OPERATIONAL", after=1)

    assert printer.counted() == (1, 200, 20)
    assert printer.downloads == ["print.gcode.3mf"]
    assert printer.reports() == [(Events.PRINT_DONE, "print.gcode.3mf")]


def test_the_print_options_of_a_bambu_print_are_no_print_of_their_own(printer):
    # As recorded on an A1 mini: idle while OctoPrint asks, then started again, then
    # paused by the printer itself for the filament.
    printer.start()
    printer.state("OPERATIONAL", after=4)
    printer.clock.advance(22)
    printer.start()
    printer.state("PAUSED", after=67)
    printer.clock.advance(49)
    printer.start()
    printer.state("PRINTING", after=180)
    printer.layer(1)
    printer.fire(Events.PRINT_CANCELLED, after=130)
    printer.fire(Events.PRINT_FAILED)
    printer.state("OPERATIONAL")

    assert printer.counted() == (1, 4 + 67 + 180 + 130, 5)
    job = printer.tracking.getTrips()["job"]["counters"]
    assert (job["prints"], job["printTime"]) == (1, 67 + 180 + 130)
    assert len(printer.reports()) == 1


@pytest.mark.parametrize("end", [Events.PRINT_DONE, Events.PRINT_CANCELLED])
def test_the_end_of_the_print_before_is_not_the_one_of_this(printer, end):
    # As recorded on an A1 mini: the dialog for the print options reports how the last
    # print ended, after the file was fetched.
    printer.start()
    printer.fire(end, after=19)
    printer.state("OPERATIONAL")
    assert printer.counted() == (1, 19, 0)

    printer.clock.advance(24)
    printer.start()
    printer.state("PRINTING", after=100)
    printer.fire(Events.PRINT_DONE, after=10)
    assert printer.counted() == (1, 19 + 110, 20)
    assert printer.tracking.getTrips()["job"]["counters"]["prints"] == 1


@pytest.mark.parametrize("end", [Events.PRINT_DONE, Events.PRINT_CANCELLED])
@pytest.mark.parametrize(
    ("wait", "gap"),
    [
        # The dialog for the print options waits for the user.
        (20, TrackingService.OPTIONS_WAIT - 1),
        # The connector's library reads the whole print file first.
        (45, 1),
        (70, 1),
        (TrackingService.OPTIONS_WAIT - 1, 1),
    ],
)
def test_the_end_of_the_print_before_may_come_late(printer, end, wait, gap):
    printer.start()
    printer.fire(end, after=wait)
    printer.state("OPERATIONAL")
    printer.clock.advance(gap)
    printer.start()
    printer.state("PRINTING", after=100)
    printer.fire(Events.PRINT_DONE, after=10)

    assert printer.counted() == (1, wait + 110, 20)
    assert printer.tracking.getTrips()["job"]["counters"]["prints"] == 1


def test_a_print_cancelled_while_it_prepares_counts(printer):
    printer.start()
    printer.fire(Events.PRINT_CANCELLED, after=90)
    printer.state("OPERATIONAL")
    printer.clock.advance(TrackingService.RESTART_WAIT)
    printer.start()
    printer.fire(Events.PRINT_CANCELLED, after=90)

    assert printer.counted()[:2] == (2, 180)


@pytest.mark.parametrize("end", [Events.PRINT_DONE, Events.PRINT_CANCELLED])
def test_an_end_long_after_the_start_is_the_one_of_the_print(printer, end):
    # A connector that never says that the printer prints.
    for _ in range(2):
        printer.start()
        printer.fire(end, after=TrackingService.OPTIONS_WAIT)
        printer.state("OPERATIONAL")

    assert printer.counted()[0] == 2


def test_two_prints_of_one_file_in_a_row_are_two(printer):
    for _ in range(2):
        printer.start()
        printer.state("PRINTING", after=60)
        printer.fire(Events.PRINT_DONE, after=10)
        printer.state("OPERATIONAL")

    assert printer.counted() == (2, 140, 40)


@pytest.mark.parametrize("end", [None, Events.PRINT_DONE, Events.PRINT_CANCELLED])
def test_a_print_from_a_folder_keeps_its_file(printer, end):
    # As recorded on an A1 mini: started again within seconds, by then without the
    # folder, and in between maybe the end of the print before.
    printer.start(**ARCHIVED)
    if end is not None:
        printer.fire(end, after=15, **ARCHIVED)
    printer.state("OPERATIONAL", after=0 if end else 15)
    printer.start()
    printer.state("PRINTING", after=300)
    printer.fire(Events.PRINT_DONE, after=10)

    assert printer.counted() == (1, 325, 20)
    assert printer.downloads == ["archive/print.gcode.3mf"] * 2
    # Named as the connector does, so that others find their print.
    assert printer.reports()[-1] == (Events.PRINT_DONE, "print.gcode.3mf")


def test_a_pause_keeps_the_file_of_the_print(printer):
    printer.start(**ARCHIVED)
    printer.state("PRINTING", after=60)
    printer.layer(1)
    printer.state("PAUSED", after=100)
    printer.travel.jobStopped()
    printer.start()
    printer.state("PRINTING")

    assert printer.downloads == ["archive/print.gcode.3mf"] * 2


@pytest.mark.parametrize(
    "first",
    [
        # Printed, if only for a moment.
        ["PRINTING", "OPERATIONAL"],
        # Never printed, but the start is long ago.
        ["OPERATIONAL", TrackingService.OPTIONS_WAIT],
    ],
)
def test_a_later_print_of_that_name_is_of_another_file(printer, first):
    printer.start(**ARCHIVED)
    for step in first:
        if isinstance(step, str):
            printer.state(step)
        else:
            printer.clock.advance(step)
    printer.start()

    assert printer.downloads == ["archive/print.gcode.3mf", "print.gcode.3mf"]


def test_another_file_started_instead_is_the_one_printed(printer):
    printer.start(**ARCHIVED)
    printer.state("OPERATIONAL", after=10)
    printer.start(path="other.gcode.3mf", origin="printer")

    assert printer.tracking.file == "other.gcode.3mf"


def test_another_file_after_the_print_options_is_another_print(printer):
    printer.start()
    printer.fire(Events.PRINT_CANCELLED, after=5)
    printer.state("OPERATIONAL")
    printer.fire(Events.PRINT_STARTED, path="other.gcode.3mf", origin="printer")

    assert printer.counted()[0] == 2


def test_every_event_twice_counts_once(printer):
    # Seen on an A1 mini while a lost connection lingered beside the new one. The print
    # was started at the printer, so its file was not known at first.
    printer.fire(Events.PRINT_STARTED, path="???", origin="printer")
    printer.state("STARTING")
    printer.state("PRINTING", after=60)
    printer.layer(1)
    printer.state("PAUSED", after=20)
    printer.state("PAUSED")
    printer.clock.advance(100)
    for _ in range(2):
        printer.start()
    printer.state("PRINTING")
    printer.state("PRINTING")
    printer.layer(2)
    printer.state("PAUSED", after=30)
    printer.state("PAUSED")
    printer.state("OPERATIONAL", after=100)
    printer.state("OPERATIONAL")

    assert printer.counted() == (1, 110, 10)
    assert printer.downloads == ["print.gcode.3mf"]
    assert printer.reports() == [(Events.PRINT_CANCELLED, "print.gcode.3mf")]


def test_print_options_closed_without_a_print_stop_the_clock(printer):
    printer.start()
    printer.state("OPERATIONAL", after=4)
    assert printer.tracking.suspended is True
    printer.clock.advance(5000)
    assert printer.counted()[:2] == (1, 4)

    printer.start()
    printer.state("PRINTING", after=10)
    printer.fire(Events.PRINT_DONE, after=10)
    assert printer.tracking.suspended is False
    assert printer.counted()[:2] == (1, 24)


def test_a_bambu_print_cancelled_during_a_pause_ends(printer):
    printer.start()
    printer.state("PRINTING", after=10)
    printer.layer(1)
    printer.state("PAUSED", after=50)
    # The connector reports no end.
    printer.state("OPERATIONAL", after=300)
    printer.clock.advance(5000)

    assert printer.counted() == (1, 60, 5)
    assert printer.reports() == [(Events.PRINT_CANCELLED, "print.gcode.3mf")]
    assert printer.travel.isFollowing() is False

    printer.info.current_layer = 0
    printer.start()
    printer.state("PRINTING")
    printer.fire(Events.PRINT_DONE, after=20)
    assert printer.counted() == (2, 80, 25)


def test_a_print_started_at_the_printer_is_reported_by_its_own_name(printer):
    # The connector knows it only after the start, which names the print before.
    printer.start(path="before.gcode.3mf", origin="printer")
    printer.state("PRINTING", after=10)
    printer.state("PAUSED", after=50)
    printer.state("OPERATIONAL", after=300)

    assert printer.reports() == [(Events.PRINT_CANCELLED, "print.gcode.3mf")]


def test_a_print_that_vanishes_gives_way_to_the_next(printer):
    printer.start()
    printer.state("PRINTING", after=10)
    printer.state("OPERATIONAL", after=10)
    printer.start()
    printer.fire(Events.PRINT_DONE, after=5)

    assert printer.counted()[:2] == (2, 25)
    assert printer.tracking.getTrips()["job"]["counters"]["printTime"] == 5


def test_serial_pauses_count_once_and_warn_about_nothing(printer, caplog):
    # The events and the states of a serial printer tell the same.
    printer.state("STARTING")
    printer.fire(Events.PRINT_STARTED)
    printer.state("PRINTING")
    printer.state("PAUSING", after=100)
    printer.fire(Events.PRINT_PAUSED)
    printer.state("PAUSED")
    printer.state("RESUMING", after=50)
    printer.fire(Events.PRINT_RESUMED)
    printer.state("PRINTING")
    printer.state("PAUSING", after=100)
    printer.fire(Events.PRINT_PAUSED)
    printer.state("PAUSED")
    printer.state("CANCELLING", after=50)
    printer.fire(Events.PRINT_CANCELLED)
    printer.fire(Events.PRINT_FAILED)
    printer.state("OPERATIONAL")

    assert printer.counted()[:2] == (1, 200)
    assert len(printer.reports()) == 1
    assert [record for record in caplog.records if record.levelname == "WARNING"] == []


def test_the_clock_stops_when_the_print_is_being_cancelled(printer):
    # As on a Snapmaker U1: the end comes once the printer rests, here after it loaded
    # filament.
    printer.start()
    printer.state("PRINTING", after=10)
    printer.state("CANCELLING", after=200)
    printer.state("CANCELLING", after=20)
    printer.clock.advance(69)
    assert printer.counted()[:2] == (1, 210)
    printer.fire(Events.PRINT_CANCELLED)
    printer.state("OPERATIONAL")

    assert printer.counted()[:2] == (1, 210)
    assert len(printer.reports()) == 1


def test_a_cancel_that_fails_goes_on_counting(printer):
    printer.start()
    printer.state("PRINTING", after=10)
    printer.state("CANCELLING", after=100)
    printer.state("PRINTING", after=5)
    printer.fire(Events.PRINT_DONE, after=50)

    assert printer.counted()[:2] == (1, 160)


def test_a_resumed_print_counts_once_the_printer_prints(printer):
    printer.start()
    printer.state("PRINTING")
    printer.state("PAUSED", after=100)
    printer.state("RESUMING", after=92)
    printer.fire(Events.PRINT_RESUMED, after=27)
    printer.state("PRINTING")
    printer.fire(Events.PRINT_DONE, after=40)

    assert printer.counted()[:2] == (1, 140)


def test_a_print_goes_on_after_a_lost_connection(printer):
    printer.travel.connected()
    printer.start()
    printer.state("PRINTING", after=10)
    printer.layer(1)
    printer.fire(Events.DISCONNECTED)
    assert printer.travel.isFollowing() is False

    printer.fire(Events.CONNECTED)
    printer.info.current_layer = 2
    printer.start()
    printer.state("PRINTING")
    assert printer.travel.isFollowing() is True
    printer.fire(Events.PRINT_DONE)
    # What it printed unseen, from layer 1 to 2, is missing.
    assert printer.counted()[0] == 1
    assert printer.counted()[2] == 15
