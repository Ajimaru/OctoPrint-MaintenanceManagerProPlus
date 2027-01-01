"""Tests for PrinterPauseService: a pause at a Klipper printer itself."""

from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from test_tracking_service import FakeClock

from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.services.PrinterPauseService import (
    PrinterPauseService,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService
from tests.test_database_external import FakeServer
from tests.test_plugin_database import start_plugin
from tests.test_tool_change_service import klipper

STATE = {"print_stats": ["state"]}


class FakeTracking:
    TRACKING_STATE_STOPPED = TrackingService.TRACKING_STATE_STOPPED
    TRACKING_STATE_TRACKING = TrackingService.TRACKING_STATE_TRACKING
    TRACKING_STATE_PAUSE = TrackingService.TRACKING_STATE_PAUSE

    def __init__(self, state=TrackingService.TRACKING_STATE_TRACKING):
        self.currentTrackingState = state
        self.calls = []

    def pauseTracking(self):
        self.calls.append("pause")
        self.currentTrackingState = self.TRACKING_STATE_PAUSE

    def resumeTracking(self):
        self.calls.append("resume")
        self.currentTrackingState = self.TRACKING_STATE_TRACKING


def note(service, *states):
    for state in states:
        service.noteKlipperStatus({"print_stats": {"state": state}})


def test_the_state_is_read_during_a_print_only():
    tracking = FakeTracking()
    service = PrinterPauseService(tracking)
    assert service.klipperObjects() == STATE

    tracking.currentTrackingState = tracking.TRACKING_STATE_PAUSE
    assert service.klipperObjects() == STATE

    tracking.currentTrackingState = tracking.TRACKING_STATE_STOPPED
    assert service.klipperObjects() == {}


def test_a_pause_at_the_printer_pauses_until_it_prints_again():
    tracking = FakeTracking()
    service = PrinterPauseService(tracking)

    note(service, "printing", "paused", "paused")
    assert tracking.calls == ["pause"]

    note(service, "printing", "printing")
    assert tracking.calls == ["pause", "resume"]


def test_a_pause_octoprint_reports_is_left_to_it():
    tracking = FakeTracking(FakeTracking.TRACKING_STATE_PAUSE)
    service = PrinterPauseService(tracking)

    # An answer from before the pause or after the resume must not end or start one.
    note(service, "printing", "paused", "printing")
    assert tracking.calls == []


def test_a_print_that_ended_in_its_pause_leaves_nothing_behind():
    tracking = FakeTracking()
    service = PrinterPauseService(tracking)
    note(service, "paused")

    tracking.currentTrackingState = tracking.TRACKING_STATE_STOPPED
    note(service, "cancelled")
    tracking.currentTrackingState = tracking.TRACKING_STATE_PAUSE
    note(service, "printing")
    assert tracking.calls == ["pause"]


@pytest.mark.parametrize("status", [None, {}, {"print_stats": {}}, {"print_stats": None}])
def test_without_an_answer_nothing_changes(status):
    tracking = FakeTracking()
    service = PrinterPauseService(tracking)

    service.noteKlipperStatus(status)
    note(service, "paused")
    service.noteKlipperStatus(status)
    assert tracking.calls == ["pause"]


def test_without_a_print_nothing_is_paused():
    tracking = FakeTracking(FakeTracking.TRACKING_STATE_STOPPED)
    note(PrinterPauseService(tracking), "paused", "printing")
    assert tracking.calls == []


# ~~ with the whole plugin


def test_the_print_time_leaves_a_pause_at_the_display_out(tmp_path, monkeypatch):
    # Snapmaker U1, 2027-01-01: paused at its display, the print time went on
    clock = FakeClock()
    monkeypatch.setattr(tracking_module, "now", clock)
    state = {"state": "printing"}

    def callMethod(method, params=None):
        future = Future()
        if method == "printer.objects.list":
            future.set_result({"objects": ["print_stats", "extruder"]})
        else:
            known = {"print_stats": state}
            reported = {name: known.get(name, {}) for name in params["objects"]}
            future.set_result({"status": reported})
        return future

    plugin = start_plugin(tmp_path, FakeServer(str(tmp_path / "db")), monkeypatch)
    plugin._printer.current_connection = klipper(
        _client=SimpleNamespace(call_method=callMethod)
    )
    tracking = plugin.trackingService
    tracking.notePrinterState("PRINTING")
    tracking.startTracking("part.gcode")

    def poll(seconds, klipperState):
        state["state"] = klipperState
        clock.advance(seconds)
        plugin.fanService.poll()

    poll(100, "printing")
    poll(5, "paused")
    poll(600, "paused")
    poll(5, "printing")
    clock.advance(200)
    tracking.stopTracking()

    assert tracking.getCounters()["printTime"] == pytest.approx(305)
