"""Tests for TrackingService: print-time accounting, storage and MQTT publishing."""

import logging
import threading
from datetime import datetime
from unittest import mock

import pytest

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService
from octoprint_MaintenanceManagerProPlus.utils import dbcopy
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB


class FakeClock:
    """Stands in for perf_counter so tests control the elapsed time."""

    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class FakeTimer:
    """Stands in for RepeatedTimer: never runs on its own, tests call tick()."""

    def __init__(self, interval, function, *args, **kwargs):
        self.function = function
        self.started = False
        self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def tick(self):
        self.function()


class FakePlugin:
    """Records what would go out via MQTT and to the browser; connected=False acts like
    a missing broker."""

    def __init__(self):
        self.published = []
        self.publishedTrips = []
        self.pushed = []
        self.pushedTrips = []
        self.taskTicks = []
        self.connected = True
        # What mqtt_tick() answers next: True asks for a republish of the counters.
        self.republish = False
        self.mqttTicks = 0
        self.filterTicks = 0
        self.printerConnected = False
        # Called on every filter tick, as the air filter service would.
        self.onFilterTick = None

    def filter_tick(self):
        self.filterTicks += 1
        if self.onFilterTick is not None:
            self.onFilterTick()

    def printer_connected(self):
        return self.printerConnected

    def mqtt_tick(self):
        self.mqttTicks += 1
        republish, self.republish = self.republish, False
        return republish

    def push_counters(self, values, trips=None):
        self.pushed.append(values)
        self.pushedTrips.append(trips)

    def push_changed_tasks(self, values):
        self.taskTicks.append(values)

    def update_maintenance_stats(self, values, trips=None):
        if not self.connected:
            return False
        self.published.append(values)
        self.publishedTrips.append(trips)
        return True


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(tracking_module, "now", fake)
    return fake


@pytest.fixture
def timers(monkeypatch):
    created = []

    def factory(*args, **kwargs):
        timer = FakeTimer(*args, **kwargs)
        created.append(timer)
        return timer

    monkeypatch.setattr(tracking_module, "RepeatedTimer", factory)
    return created


@pytest.fixture
def make_service(tmp_path, clock, timers):
    """A service on a real SQLite database in tmp_path; a second call acts as a
    restart."""

    def make():
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
        service = TrackingService(FakePlugin())
        service.initialize(database)
        return service

    return make


@pytest.fixture
def writes(monkeypatch):
    """Records every write to the database."""
    calls = []
    save = DatabaseManager.saveCounters

    def spy(self, values):
        calls.append(values)
        return save(self, values)

    monkeypatch.setattr(DatabaseManager, "saveCounters", spy)
    return calls


def stored(service):
    return service.database.loadCounters()


def tick(timers):
    timers[-1].tick()


# ~~ print time


def test_cancel_while_paused_counts_only_the_active_time(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(3600)
    service.pauseTracking()
    clock.advance(1800)
    service.stopTracking()

    assert service.getTotalDuration() == 3600


def test_print_with_pause_counts_both_active_segments(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(600)
    service.pauseTracking()
    clock.advance(300)
    service.resumeTracking()
    clock.advance(900)
    service.stopTracking()

    assert service.getTotalDuration() == 1500


def test_cancel_is_counted_once_although_two_end_events_arrive(make_service, clock):
    # A cancel fires PrintCancelled and then PrintFailed, both stop the tracking.
    service = make_service()
    service.startTracking()
    clock.advance(100)
    service.stopTracking()
    clock.advance(50)
    service.stopTracking()

    assert service.getTotalDuration() == 100


def test_stop_without_start_does_not_fail(make_service):
    service = make_service()
    service.stopTracking()

    assert service.getTotalDuration() == 0


def test_unexpected_pause_and_resume_are_ignored(make_service):
    service = make_service()
    service.pauseTracking()
    service.resumeTracking()

    assert service.currentTrackingState == TrackingService.TRACKING_STATE_STOPPED


# ~~ storage


def test_a_fresh_database_gets_the_counters_at_once(make_service):
    service = make_service()

    assert stored(service)["printTime"] == 0
    assert stored(service)["trackingStarted"] == service.getTrackingSince()


def test_running_print_time_is_saved_and_survives_a_crash(make_service, clock, timers):
    service = make_service()
    service.processGCodeLine("G1 X10 E2")
    service.startTracking()
    clock.advance(1800)
    tick(timers)

    assert stored(service)["printTime"] == 1800
    # no shutdown: a new instance starts from what is in the database
    restarted = make_service()
    assert restarted.getTotalDuration() == 1800
    assert restarted.getTrackingSince() == service.getTrackingSince()
    assert restarted.getAxisTraveling().x == 10
    assert restarted.getExtrusionTraveling() == [2.0]


def test_running_print_time_is_published(make_service, clock, timers):
    service = make_service()
    service.startTracking()
    clock.advance(1800)
    tick(timers)

    assert service.maintenance_manager.published[-1]["printTime"] == 1800


def test_idle_tick_does_not_write(make_service, timers, writes):
    make_service()
    writes.clear()  # the first save after startup
    tick(timers)

    assert writes == []


def test_changed_counters_are_written_at_most_every_save_interval(
    make_service, clock, timers, writes
):
    service = make_service()
    writes.clear()

    service.processGCodeLine("G1 X10")
    clock.advance(TrackingService.SAVE_INTERVAL - 1)
    tick(timers)
    assert writes == []

    clock.advance(1)
    tick(timers)
    assert stored(service)["axisX"] == 10


def test_pause_and_stop_write_at_once(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(5)
    service.pauseTracking()
    assert stored(service)["printTime"] == 5

    service.resumeTracking()
    clock.advance(5)
    service.stopTracking()
    assert stored(service)["printTime"] == 10


def test_shutdown_saves_the_running_print_and_stops_the_timer(
    make_service, clock, timers
):
    service = make_service()
    service.startTracking()
    clock.advance(30)
    service.shutdown()

    assert stored(service)["printTime"] == 30
    assert timers[-1].cancelled


def test_failing_write_keeps_the_timer_alive(make_service, clock, timers, monkeypatch):
    service = make_service()
    service.processGCodeLine("G1 X10")
    clock.advance(TrackingService.SAVE_INTERVAL)
    save = DatabaseManager.saveCounters

    def broken(self, values):
        raise OSError("disk full")

    monkeypatch.setattr(DatabaseManager, "saveCounters", broken)
    # RepeatedTimer ends its thread on an exception, so the tick must not raise.
    tick(timers)
    assert service.maintenance_manager.published

    monkeypatch.setattr(DatabaseManager, "saveCounters", save)
    clock.advance(TrackingService.SAVE_INTERVAL)
    tick(timers)
    assert stored(service)["axisX"] == 10


def test_unreadable_counters_are_never_overwritten(
    make_service, clock, timers, monkeypatch, writes
):
    first = make_service()
    first.startTracking()
    clock.advance(100)
    first.stopTracking()
    load = DatabaseManager.loadCounters

    def broken(self):
        raise RuntimeError("no such column")

    monkeypatch.setattr(DatabaseManager, "loadCounters", broken)
    writes.clear()
    service = make_service()
    service.startTracking()
    clock.advance(5)
    service.stopTracking()
    tick(timers)
    service.shutdown()

    assert writes == []
    monkeypatch.setattr(DatabaseManager, "loadCounters", load)
    assert stored(service)["printTime"] == 100


# ~~ MQTT publishing


def published(service, key="printTime"):
    return [values[key] for values in service.maintenance_manager.published]


def test_idle_publishes_only_changes(make_service, clock, timers):
    service = make_service()
    tick(timers)  # the first publish after startup
    tick(timers)
    assert published(service, "axisX") == [0.0]

    service.processGCodeLine("G1 X10")  # e.g. a jog move
    clock.advance(TrackingService.PUBLISH_INTERVAL)
    tick(timers)
    tick(timers)
    assert published(service, "axisX") == [0.0, 10.0]


def test_a_republish_sends_unchanged_counters_within_the_interval(
    make_service, clock, timers
):
    service = make_service()
    tick(timers)
    assert len(service.maintenance_manager.published) == 1

    service.maintenance_manager.republish = True
    clock.advance(1)
    tick(timers)

    assert len(service.maintenance_manager.published) == 2
    assert service.maintenance_manager.mqttTicks == 2


def test_a_republish_waits_for_the_broker(make_service, clock, timers):
    service = make_service()
    tick(timers)
    plugin = service.maintenance_manager
    plugin.connected = False
    plugin.republish = True
    tick(timers)
    assert len(plugin.published) == 1

    plugin.connected = True
    clock.advance(1)
    tick(timers)
    assert len(plugin.published) == 2


def test_shutdown_publishes_the_last_counters(make_service, clock, timers):
    service = make_service()
    tick(timers)
    service.startTracking()
    clock.advance(5)

    service.shutdown()

    assert published(service)[-1] == 5


def test_read_only_follows_an_unreadable_database(make_service, monkeypatch):
    service = make_service()
    assert service.readOnly is False

    def broken(self):
        raise RuntimeError("damaged")

    monkeypatch.setattr(DatabaseManager, "loadCounters", broken)
    assert make_service().readOnly is True


def test_printing_publishes_at_most_once_per_interval(make_service, clock, timers):
    service = make_service()
    service.publishInterval = 30
    service.startTracking()
    for _ in range(90):
        clock.advance(1)
        tick(timers)

    assert published(service) == [1, 31, 61]


def test_pause_and_print_end_publish_at_once(make_service, clock, timers):
    service = make_service()
    service.startTracking()
    clock.advance(1)
    tick(timers)
    clock.advance(4)
    service.pauseTracking()
    service.resumeTracking()
    clock.advance(5)
    service.stopTracking()

    assert published(service) == [1, 5, 10]


def test_failed_forced_publish_is_retried_on_the_next_tick(make_service, clock, timers):
    service = make_service()
    service.startTracking()
    clock.advance(1)
    tick(timers)
    service.maintenance_manager.connected = False  # broker offline
    clock.advance(4)
    service.pauseTracking()
    tick(timers)
    service.maintenance_manager.connected = True
    tick(timers)  # within the interval, but the pause has to go out

    assert published(service) == [1, 5]


def test_nothing_is_published_without_mqtt(make_service, clock, timers):
    service = make_service()
    service.maintenance_manager.connected = False
    service.startTracking()
    clock.advance(5)
    tick(timers)
    service.stopTracking()

    assert service.maintenance_manager.published == []


# ~~ pushing to the browser


def pushed(service, key="printTime"):
    return [values[key] for values in service.maintenance_manager.pushed]


def test_idle_pushes_only_changes(make_service, clock, timers):
    service = make_service()
    tick(timers)
    tick(timers)
    assert pushed(service, "axisX") == [0.0]

    service.processGCodeLine("G1 X10")
    tick(timers)
    tick(timers)
    assert pushed(service, "axisX") == [0.0, 10.0]


def test_printing_pushes_once_per_tick_without_the_publish_interval(
    make_service, clock, timers
):
    service = make_service()
    service.publishInterval = 30
    service.startTracking()
    for _ in range(3):
        clock.advance(1)
        tick(timers)
        tick(timers)  # nothing changed within the same second

    assert pushed(service) == [1, 2, 3]


def test_a_push_needs_no_mqtt(make_service, clock, timers):
    service = make_service()
    service.maintenance_manager.connected = False
    service.startTracking()
    clock.advance(2)
    tick(timers)

    assert service.maintenance_manager.published == []
    assert pushed(service) == [2]


def test_moves_are_counted_without_a_print(make_service):
    service = make_service()
    assert service.currentTrackingState == TrackingService.TRACKING_STATE_STOPPED

    service.processGCodeLine("G91")
    service.processGCodeLine("G1 X5 Y-3")  # a jog move from the Control tab

    axis = service.getCounters()
    assert (axis["axisX"], axis["axisY"]) == (5.0, 3.0)


# ~~ heater on-time


def temps(**heaters):
    data = {"time": 0}
    for name, target in heaters.items():
        data[name] = {"actual": 20.0, "target": target}
    return data


def heat(service, clock, seconds, **heaters):
    """Temperature updates every two seconds, as OctoPrint polls with a target set."""
    service.processTemperatures(temps(**heaters))
    for _ in range(int(seconds // 2)):
        clock.advance(2)
        service.processTemperatures(temps(**heaters))


def test_heater_time_counts_without_a_print(make_service, clock):
    service = make_service()
    heat(service, clock, 600, bed=60.0, tool0=200.0, tool1=0.0)

    assert service.currentTrackingState == TrackingService.TRACKING_STATE_STOPPED
    assert service.getCounters()["heaterTime"] == {"bed": 600, "tool0": 600, "tool1": 0}


def test_heater_time_is_whole_seconds(make_service, clock):
    service = make_service()
    service.processTemperatures(temps(bed=60.0))
    clock.advance(1.7)
    service.processTemperatures(temps(bed=60.0))

    assert service.getCounters()["heaterTime"] == {"bed": 1}


def test_heater_time_is_saved_and_survives_a_restart(make_service, clock, timers):
    service = make_service()
    heat(service, clock, TrackingService.SAVE_INTERVAL, bed=60.0, chamber=40.0)
    tick(timers)

    assert stored(service)["heaterTime"] == {"bed": 60, "chamber": 60}
    restarted = make_service()
    restarted.processTemperatures(temps(bed=60.0))
    clock.advance(2)
    restarted.processTemperatures(temps(bed=0.0))
    assert restarted.getCounters()["heaterTime"] == {"bed": 62, "chamber": 60}


def test_heater_time_is_pushed_once_per_tick(make_service, clock, timers):
    service = make_service()
    tick(timers)
    heat(service, clock, 4, tool0=200.0)
    tick(timers)
    tick(timers)

    assert pushed(service, "heaterTime") == [{}, {"tool0": 4}]


def test_shutdown_saves_the_heater_time(make_service, clock):
    service = make_service()
    heat(service, clock, 10, tool0=200.0)
    service.shutdown()

    assert stored(service)["heaterTime"] == {"tool0": 10}


def test_task_states_are_checked_on_every_tick(make_service, clock, timers):
    # The plugin decides whether they changed; days move on without a counter change.
    service = make_service()
    tick(timers)
    tick(timers)

    ticks = service.maintenance_manager.taskTicks
    assert len(ticks) == 2
    assert ticks[-1] == service.getCounters()


# ~~ job and trip counters


def job(service):
    return service.getTrips()["job"]


def test_there_is_no_job_before_the_first_print(make_service):
    assert job(make_service()) is None


def test_the_job_counts_the_running_print_with_its_pauses(make_service, clock):
    service = make_service()
    service.processGCodeLine("G1 X50 E5")  # before the print: lifetime only
    service.startTracking()
    service.processGCodeLine("G1 X80 E8")
    clock.advance(600)
    service.pauseTracking()
    clock.advance(300)
    service.resumeTracking()
    clock.advance(100)

    running = job(service)
    assert running["running"] is True
    assert running["counters"]["printTime"] == 700
    assert running["counters"]["axisX"] == 30
    assert running["counters"]["extrusion"] == [3.0]

    service.stopTracking()
    service.processGCodeLine("G1 X0")  # after the print: lifetime only
    ended = job(service)
    assert ended["running"] is False
    assert ended["endedAt"] is not None
    assert ended["counters"]["printTime"] == 700
    assert ended["counters"]["axisX"] == 30
    assert service.getCounters()["axisX"] == 160


def test_a_cancel_ends_the_job_once(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(100)
    service.stopTracking()
    endedAt = job(service)["endedAt"]
    clock.advance(50)
    service.stopTracking()  # PrintFailed after PrintCancelled

    assert job(service)["endedAt"] == endedAt
    assert job(service)["counters"]["printTime"] == 100


def test_the_next_print_starts_a_new_job(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(100)
    service.stopTracking()
    service.startTracking()
    clock.advance(20)

    assert job(service)["running"] is True
    assert job(service)["counters"]["printTime"] == 20


def test_every_started_print_counts_once_and_its_job_has_it(make_service, clock):
    service = make_service()
    service.startTracking()
    assert job(service)["counters"]["prints"] == 1
    service.stopTracking()
    service.startTracking()  # a cancelled print counts as well
    service.stopTracking()
    service.stopTracking()

    assert service.getCounters()["prints"] == 2
    assert stored(service)["prints"] == 2
    assert job(service)["counters"]["prints"] == 1
    # The baseline of the job is taken before the print is counted.
    assert service.trips["job"]["baseline"]["prints"] == 1
    assert make_service().getCounters()["prints"] == 2


def test_prints_off_in_the_printer_setup_are_not_counted(make_service):
    service = make_service()
    service.setActiveCounters(["printTime"])
    service.startTracking()
    service.stopTracking()

    assert service.getCounters()["prints"] == 0


def test_the_last_job_survives_a_restart(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(100)
    service.stopTracking()
    service.shutdown()

    restarted = make_service()

    assert job(restarted)["running"] is False
    assert job(restarted)["counters"]["printTime"] == 100
    assert job(restarted)["startedAt"] == job(service)["startedAt"]


def test_a_shutdown_during_a_print_ends_its_job(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(40)
    service.shutdown()

    restarted = make_service()

    assert job(restarted)["running"] is False
    assert job(restarted)["counters"]["printTime"] == 40


def test_a_job_left_open_by_a_crash_ends_with_the_last_saved_counters(
    make_service, clock, timers, caplog
):
    service = make_service()
    service.startTracking()
    clock.advance(1800)
    tick(timers)  # saved at the interval, then the power goes
    savedAt = service.database.loadCountersUpdated()
    clock.advance(30)

    with caplog.at_level("INFO"):
        restarted = make_service()

    ended = job(restarted)
    assert ended["running"] is False
    assert ended["counters"]["printTime"] == 1800
    assert ended["endedAt"] == savedAt
    assert "did not see finish" in caplog.text
    # It stays ended on the next start.
    assert job(make_service())["counters"]["printTime"] == 1800


def test_a_trip_never_reset_matches_the_lifetime_counters(make_service):
    service = make_service()
    service.processGCodeLine("G1 X10")

    trips = service.getTrips()

    assert trips["a"]["counters"] == trips["b"]["counters"]
    assert trips["a"]["counters"]["axisX"] == 10
    assert trips["a"]["startedAt"] == service.getTrackingSince()


def test_a_reset_starts_one_trip_from_zero(make_service, clock):
    service = make_service()
    service.processGCodeLine("G1 X10")

    trips = service.resetTrip("a")
    service.processGCodeLine("G1 X25")

    assert trips["a"]["counters"]["axisX"] == 0
    assert service.getTrips()["a"]["counters"]["axisX"] == 15
    assert service.getTrips()["b"]["counters"]["axisX"] == 25
    assert service.getCounters()["axisX"] == 25
    assert service.getTrips()["a"]["startedAt"] > service.getTrackingSince()


def test_a_reset_survives_a_restart(make_service):
    service = make_service()
    service.processGCodeLine("G1 X10")
    service.resetTrip("b")
    service.processGCodeLine("G1 X30")
    service.shutdown()

    trips = make_service().getTrips()

    assert trips["b"]["counters"]["axisX"] == 20
    assert trips["a"]["counters"]["axisX"] == 30


def test_only_known_trips_can_be_reset(make_service):
    service = make_service()

    for key in ("job", "c"):
        with pytest.raises(KeyError):
            service.resetTrip(key)


def test_a_failed_reset_changes_nothing(make_service, monkeypatch):
    service = make_service()
    service.processGCodeLine("G1 X10")

    def broken(self, key, entry):
        raise OSError("disk full")

    monkeypatch.setattr(DatabaseManager, "saveTrip", broken)
    with pytest.raises(OSError):
        service.resetTrip("a")

    assert service.getTrips()["a"]["counters"]["axisX"] == 10


def test_a_reset_is_published_and_pushed_at_once(make_service, clock, timers):
    service = make_service()
    service.processGCodeLine("G1 X10")
    tick(timers)
    plugin = service.maintenance_manager
    published = len(plugin.published)
    pushed = len(plugin.pushed)

    service.resetTrip("a")
    tick(timers)

    # Published without waiting for the interval, pushed on the next tick.
    assert len(plugin.published) == published + 1
    assert plugin.publishedTrips[-1]["a"]["counters"]["axisX"] == 0
    assert len(plugin.pushed) == pushed + 1
    assert plugin.pushedTrips[-1]["a"]["counters"]["axisX"] == 0


def test_a_running_job_is_pushed_with_the_counters(make_service, clock, timers):
    service = make_service()
    service.startTracking()
    clock.advance(5)
    tick(timers)

    trips = service.maintenance_manager.pushedTrips[-1]
    assert trips["job"]["running"] is True
    assert trips["job"]["counters"]["printTime"] == 5


def test_trips_are_neither_reset_nor_stored_while_the_counters_are_unreadable(
    make_service, clock, monkeypatch
):
    from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
        CountersReadOnly,
    )

    make_service().shutdown()

    def broken(self):
        raise RuntimeError("no such column")

    monkeypatch.setattr(DatabaseManager, "loadCounters", broken)
    trips = []
    monkeypatch.setattr(
        DatabaseManager, "saveTrip", lambda self, key, entry: trips.append(key)
    )
    service = make_service()

    with pytest.raises(CountersReadOnly):
        service.resetTrip("a")
    service.startTracking()
    clock.advance(5)
    service.stopTracking()

    assert trips == []


# ~~ printer setup: counted keys


def test_switched_off_axes_and_extrusion_keep_their_value(make_service):
    service = make_service()
    service.setActiveCounters(["printTime", "axisX", "axisY"])
    for line in ("G90", "M82", "G1 X10 Y20 Z5 E3", "G1 X20 Z10 E6"):
        service.processGCodeLine(line)

    values = service.getCounters()
    assert values["axisX"] == 20.0
    assert values["axisY"] == 20.0
    assert values["axisZ"] == 0.0
    assert values["extrusion"] == [0.0]

    # The position was followed meanwhile, so only the next step counts.
    service.setActiveCounters(None)
    service.processGCodeLine("G1 Z11 E7")
    values = service.getCounters()
    assert values["axisZ"] == 1.0
    assert values["extrusion"] == [1.0]


def test_print_time_switched_off_mid_print_stops_and_goes_on(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(100)
    service.setActiveCounters(["axisX"])
    clock.advance(50)
    assert service.getCurrentTotalDuration() == 100

    service.setActiveCounters(None)
    clock.advance(30)
    assert service.getCurrentTotalDuration() == 130
    service.stopTracking()
    assert stored(service)["printTime"] == 130


def test_a_print_with_print_time_off_counts_no_time(make_service, clock):
    service = make_service()
    service.setActiveCounters([])
    service.startTracking()
    clock.advance(60)
    service.pauseTracking()
    service.resumeTracking()
    clock.advance(60)
    service.stopTracking()

    assert stored(service)["printTime"] == 0
    assert service.getTrips()["job"]["counters"]["printTime"] == 0


def test_a_change_of_the_counted_keys_is_pushed(make_service, timers):
    service = make_service()
    tick(timers)
    pushed = len(service.maintenance_manager.pushed)
    tick(timers)
    assert len(service.maintenance_manager.pushed) == pushed

    service.setActiveCounters(["printTime"])
    tick(timers)
    assert len(service.maintenance_manager.pushed) == pushed + 1


# ~~ fan run time


def run_fans(service, clock, seconds, **speeds):
    """Fan reads every five seconds, as FanService polls."""
    service.processFanSpeeds(speeds)
    for _ in range(int(seconds // 5)):
        clock.advance(5)
        service.processFanSpeeds(speeds)


def test_fan_time_counts_without_a_print_in_whole_seconds(make_service, clock):
    service = make_service()
    run_fans(service, clock, 600, fan=0.4, e0_nozzle_fan=1.0, cavity_fan=0.0)
    clock.advance(1.7)
    service.processFanSpeeds({"fan": 0.4})

    assert service.currentTrackingState == TrackingService.TRACKING_STATE_STOPPED
    assert service.getCounters()["fanTime"] == {
        "fan": 601,
        "e0_nozzle_fan": 601,
        "cavity_fan": 0,
    }


def test_fan_time_is_saved_and_survives_a_restart(make_service, clock, timers):
    service = make_service()
    run_fans(service, clock, TrackingService.SAVE_INTERVAL, fan=1.0)
    tick(timers)

    assert stored(service)["fanTime"] == {"fan": 60}
    restarted = make_service()
    restarted.processFanSpeeds({"fan": 1.0})
    clock.advance(5)
    restarted.processFanSpeeds({})
    assert restarted.getCounters()["fanTime"] == {"fan": 65}


def test_a_job_counts_its_fan_time(make_service, clock):
    service = make_service()
    run_fans(service, clock, 100, fan=1.0)
    service.startTracking()
    run_fans(service, clock, 50, fan=1.0)
    service.stopTracking()

    assert service.getTrips()["job"]["counters"]["fanTime"] == {"fan": 50}


# ~~ travel from the print file


def test_added_travel_counts_like_sent_gcode(make_service, timers):
    service = make_service()
    service.startTracking()
    service.addTravel(10, 20, 0.4, [3])
    service.addTravel(5, 0, 0, [1])
    service.stopTracking()

    values = service.getCounters()
    assert (values["axisX"], values["axisY"], values["axisZ"]) == (15, 20, 0.4)
    assert values["extrusion"] == [4]
    assert job(service)["counters"]["axisX"] == 15
    assert job(service)["counters"]["extrusion"] == [4]
    assert stored(service)["axisX"] == 15


def test_added_travel_leaves_switched_off_counters_alone(make_service):
    service = make_service()
    service.setActiveCounters(["axisY"])
    service.addTravel(10, 20, 0.4, [3])

    values = service.getCounters()
    assert (values["axisX"], values["axisY"], values["axisZ"]) == (0, 20, 0)
    assert values["extrusion"] == [0]


# ~~ tool heads


def test_tool_heads_count_extrusion_and_changes_and_survive_a_restart(make_service):
    service = make_service()
    service.setTools(4)
    for line in ("M83", "T0", "G1 E1", "T3", "G1 E2", "T0", "G1 E0.5"):
        service.processGCodeLine(line)

    values = service.getCounters()
    assert values["extrusion"] == [1.5, 0.0, 0.0, 2.0]
    assert values["toolChanges"] == [1, 0, 0, 1]
    service.shutdown()

    restarted = make_service()
    assert restarted.getCounters()["extrusion"] == [1.5, 0.0, 0.0, 2.0]
    assert restarted.getCounters()["toolChanges"] == [1, 0, 0, 1]


def test_a_print_start_makes_its_first_tool_command_no_change(make_service):
    service = make_service()
    service.setTools(2)
    for line in ("T0", "T1"):
        service.processGCodeLine(line)
    service.notePrintBegins()
    service.processGCodeLine("T0")
    service.startTracking()
    service.processGCodeLine("T1")
    service.stopTracking()

    assert service.getCounters()["toolChanges"] == [0, 2]
    assert job(service)["counters"]["toolChanges"] == [0, 1]


def test_filament_changes_on_one_nozzle(make_service):
    service = make_service()
    service.setTools(1, True)
    for line in ("T0", "T2", "T255", "T1"):
        service.processGCodeLine(line)

    assert service.getCounters()["filamentChanges"] == 2
    assert stored(service)["filamentChanges"] == 0
    service.shutdown()
    assert stored(service)["filamentChanges"] == 2


def test_switched_off_tool_head_counters_keep_their_value(make_service):
    service = make_service()
    service.setTools(2)
    service.setActiveCounters(["extrusion", "toolChanges:tool0"])
    for line in ("M83", "T0", "G1 E1", "T1", "G1 E2", "T0", "G1 E3"):
        service.processGCodeLine(line)

    values = service.getCounters()
    assert values["extrusion"] == [4.0, 0.0]
    assert values["toolChanges"] == [1, 0]


def test_switched_off_filament_changes_keep_their_value(make_service):
    service = make_service()
    service.setTools(1, True)
    service.setActiveCounters(["extrusion"])
    for line in ("T0", "T1"):
        service.processGCodeLine(line)
    assert service.getCounters()["filamentChanges"] == 0


def test_added_travel_counts_per_tool_head(make_service):
    service = make_service()
    service.setTools(3)
    service.setActiveCounters(
        ["extrusion", "extrusion:tool2", "toolChanges:tool0", "toolChanges:tool2"]
    )
    service.addTravel(0, 0, 0, [1, 2, 3], [1, 1, 1], 4)

    values = service.getCounters()
    assert values["extrusion"] == [1, 0, 3]
    assert values["toolChanges"] == [1, 0, 1]
    assert values["filamentChanges"] == 0


def test_added_filament_changes_count_when_switched_on(make_service):
    service = make_service()
    service.setTools(1, True)
    service.setActiveCounters(["filamentChanges"])
    service.addTravel(0, 0, 0, [5], [], 2)

    values = service.getCounters()
    assert values["extrusion"] == [0.0]
    assert values["filamentChanges"] == 2
    assert service.toolConfig() == (1, True)


# ~~ G90/G91 and the extruder


def test_g90_switches_the_extruder_only_where_the_firmware_does(make_service):
    lines = ("M83", "G1 E5", "G90", "G92 E0", "G1 X1 E10", "G1 X2 E20")
    for flag, extrusion in ((False, 35.0), (True, 25.0), (False, 35.0)):
        service = make_service()
        before = service.getCounters()["extrusion"][0]
        service.setG90Extruder(flag)
        service.startTracking()
        for line in lines:
            service.processGCodeLine(line)
        service.stopTracking()
        assert service.getCounters()["extrusion"][0] - before == extrusion
        service.shutdown()


def test_the_g90_setting_may_come_before_the_counters_are_loaded(tmp_path, clock, timers):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    service = TrackingService(FakePlugin())
    service.setG90Extruder(True)
    service.initialize(database)
    service.startTracking()
    for line in ("M83", "G90", "G92 E0", "G1 X1 E10", "G1 X2 E20"):
        service.processGCodeLine(line)
    assert service.getCounters()["extrusion"] == [20.0]


# ~~ motors of CoreXY and the like


def test_corexy_motors_count_and_survive_a_restart(make_service):
    service = make_service()
    service.setMotorModel("corexy")
    service.startTracking()
    for line in ("G1 X10", "G1 Y10"):
        service.processGCodeLine(line)
    service.stopTracking()

    values = service.getCounters()
    assert values["motorTravel"] == {"a": 20, "b": 20}
    assert job(service)["counters"]["motorTravel"] == {"a": 20, "b": 20}
    assert stored(service)["motorTravel"] == {"a": 20, "b": 20}
    service.shutdown()

    restarted = make_service()
    assert restarted.getCounters()["motorTravel"] == {"a": 20, "b": 20}
    assert restarted.motorModel() is None


def test_a_cartesian_printer_counts_no_motors(make_service):
    service = make_service()
    service.processGCodeLine("G1 X10")
    assert service.getCounters()["motorTravel"] == {}


def test_switched_off_motor_counters_keep_their_value(make_service):
    service = make_service()
    service.setMotorModel("corexy")
    service.setActiveCounters(["axisX", "axisY", "motor:a"])
    service.processGCodeLine("G1 X10 Y10")

    values = service.getCounters()
    assert values["motorTravel"] == {"a": 20, "b": 0}
    assert (values["axisX"], values["axisY"]) == (10, 10)


def test_added_travel_counts_per_motor(make_service):
    service = make_service()
    service.setMotorModel("corexy")
    service.setActiveCounters(["motor:a"])
    service.addTravel(0, 0, 0, motors={"a": 5.0, "b": 7.0})
    service.addTravel(0, 0, 0, motors={"a": 1.0})

    assert service.getCounters()["motorTravel"] == {"a": 6.0, "b": 0.0}


# ~~ air filters


def run_filters(service, clock, seconds, on, step=1):
    """Air filter ticks every second, as the storage timer runs them."""
    service.processFilterStates(on)
    for _ in range(int(seconds // step)):
        clock.advance(step)
        service.processFilterStates(on)


def test_a_running_air_filter_counts_whole_seconds(make_service, clock):
    service = make_service()
    service.addFilter("1")
    service.addFilter("2")

    run_filters(service, clock, 90, {"1"})
    clock.advance(0.6)
    service.processFilterStates(set())

    assert service.getCounters()["filterTime"] == {"1": 90, "2": 0}


def test_air_filter_time_is_saved_and_survives_a_restart(make_service, clock, timers):
    service = make_service()
    service.database.createFilter(
        {"name": "HEPA", "place": "", "source": "manual", "ref": None, "manualOn": True}
    )
    service.addFilter("1")
    run_filters(service, clock, TrackingService.SAVE_INTERVAL, {"1"})
    tick(timers)

    assert stored(service)["filterTime"] == {"1": 60}
    restarted = make_service()
    # The time OctoPrint was off does not count.
    clock.advance(3600)
    run_filters(restarted, clock, 5, {"1"})
    assert restarted.getCounters()["filterTime"] == {"1": 65}


def test_a_removed_air_filter_is_neither_counted_nor_saved(make_service, clock):
    service = make_service()
    service.addFilter("1")
    run_filters(service, clock, 10, {"1"})
    service.removeFilter("1")
    run_filters(service, clock, 10, {"1"})

    assert service.getCounters()["filterTime"] == {}


def test_the_printer_counter_is_saved_with_its_reading(
    make_service, clock, timers, monkeypatch
):
    wall = {"now": 1000.0}
    monkeypatch.setattr(tracking_module.time, "time", lambda: wall["now"])
    service = make_service()
    service.database.createFilter(
        {
            "name": "Purifier",
            "place": "",
            "source": "printerCounter",
            "ref": None,
            "manualOn": False,
        }
    )
    service.addFilter("1")

    service.processFilterStates(set(), {"1": 50000.0})
    wall["now"] += 120
    service.processFilterStates(set(), {"1": 50100.0})
    service._saveValues(force=True)

    assert stored(service)["filterTime"] == {"1": 100}
    assert stored(service)["filterBases"] == {"1": (50100.0, 1120.0)}
    # After a restart the printer's count while OctoPrint was off is added.
    restarted = make_service()
    wall["now"] += 3600
    restarted.processFilterStates(set(), {"1": 53700.0})
    assert restarted.getCounters()["filterTime"] == {"1": 3700}


def test_a_reset_printer_counter_is_logged_and_not_counted(make_service, caplog):
    service = make_service()
    service.addFilter("1")
    service.processFilterStates(set(), {"1": 500.0})

    with caplog.at_level(logging.INFO):
        service.processFilterStates(set(), {"1": 10.0})

    assert "went back" in caplog.text
    assert service.getCounters()["filterTime"] == {"1": 0}


def test_a_counter_ahead_of_the_clock_is_logged_once(make_service, caplog):
    service = make_service()
    service.addFilter("1")
    service.processFilterStates(set(), {"1": 0.0})

    with caplog.at_level(logging.INFO):
        for raw in (5000.0, 5000.0, 10000.0, 15000.0):
            service.processFilterStates(set(), {"1": raw})

    assert caplog.text.count("ran ahead of the clock") == 1
    assert service.getCounters()["filterTime"] == {"1": 0}


def test_a_job_and_the_trips_count_air_filter_time(make_service, clock):
    service = make_service()
    service.addFilter("1")
    run_filters(service, clock, 100, {"1"})
    service.startTracking()
    run_filters(service, clock, 40, {"1"})
    service.stopTracking()

    trips = service.getTrips()
    assert trips["job"]["counters"]["filterTime"] == {"1": 40}
    assert trips["a"]["counters"]["filterTime"] == {"1": 140}


def test_the_air_filters_tick_before_the_counters_are_saved(make_service, timers):
    service = make_service()
    order = []
    service.maintenance_manager.onFilterTick = lambda: order.append("filters")
    service.maintenance_manager.mqtt_tick = lambda: order.append("mqtt") or False

    tick(timers)

    assert order == ["filters", "mqtt"]


def test_a_failing_air_filter_tick_does_not_stop_the_save(make_service, timers, writes):
    service = make_service()

    def fail():
        raise RuntimeError("boom")

    service.maintenance_manager.onFilterTick = fail
    service.addFilter("1")
    service.requestPush()
    tick(timers)

    assert service.maintenance_manager.pushed


def test_stop_returns_the_ended_job_only_once(make_service, clock):
    # PrintCancelled and the PrintFailed after it must not report the job twice.
    service = make_service()
    service.startTracking()
    clock.advance(100)

    job = service.stopTracking()

    assert job is not None
    assert job["final"]["printTime"] - job["baseline"]["printTime"] == 100
    assert job["endedAt"] is not None
    assert service.stopTracking() is None


def test_stop_without_start_returns_no_job(make_service):
    assert make_service().stopTracking() is None


def test_the_chamber_read_by_the_plugin_counts_beside_the_temperatures(
    make_service, clock
):
    service = make_service()
    service.processChamber(True)
    heat(service, clock, 10, bed=60.0)
    service.processChamber(False)
    clock.advance(10)
    service.processChamber(None)

    assert service.getCounters()["heaterTime"] == {"bed": 10, "chamber": 10}


# ~~ database not usable at the start


def test_counters_load_once_the_database_becomes_usable(tmp_path, clock, timers):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    database.saveCounters(
        {
            "trackingStarted": datetime(2026, 1, 1),
            "printTime": 500,
            "axisX": 10.0,
            "axisY": 20.0,
            "axisZ": 30.0,
            "extrusion": [40.0],
            "toolChanges": [0],
            "heaterTime": {"bed": 7},
            "fanTime": {},
            "motorTravel": {},
            "filterTime": {},
        }
    )
    # The external database is not reachable yet when the service starts.
    database._status = "connecting"
    service = TrackingService(FakePlugin())
    service.initialize(database)
    assert service.readOnly
    service.startTracking()
    clock.advance(30)
    service.stopTracking()

    database._status = "ok"
    assert service.reloadFromDatabase()

    values = service.getCounters()
    assert not service.readOnly
    # What was counted meanwhile is dropped for the stored counters.
    assert values["printTime"] == 500
    assert values["axisX"] == 10.0
    assert values["heaterTime"] == {"bed": 7}
    assert stored(service)["printTime"] == 500


def test_counters_not_loaded_yet_are_not_published(tmp_path, clock, timers):
    # Home Assistant would take totals starting at zero for a reset.
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    first = TrackingService(FakePlugin())
    first.initialize(database)
    first.startTracking()
    clock.advance(500)
    first.stopTracking()
    tick(timers)
    database._status = "upgradeNeeded"
    service = TrackingService(FakePlugin())
    service.initialize(database)
    service.startTracking()
    clock.advance(30)
    service.stopTracking()
    service.republish()
    tick(timers)
    assert service.maintenance_manager.published == []

    database._status = "ok"
    assert service.reloadFromDatabase()
    tick(timers)

    assert published(service) == [500]


def test_a_reload_while_still_unusable_changes_nothing(tmp_path, timers):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    database._status = "connecting"
    service = TrackingService(FakePlugin())
    service.initialize(database)

    assert not service.reloadFromDatabase()
    assert service.readOnly


def test_a_refused_write_is_logged_once(make_service, caplog):
    service = make_service()
    service.database._status = "newer"
    service.startTracking()

    with caplog.at_level(logging.WARNING):
        service.stopTracking()
        service.pauseTracking()
        service._saveValues(force=True)

    assert caplog.text.count("The counters are not saved") == 1


def test_a_reload_on_an_empty_database_keeps_what_was_counted(tmp_path, clock, timers):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    # The external database comes up empty after the start, e.g. on the first switch.
    database._status = "connecting"
    service = TrackingService(FakePlugin())
    service.initialize(database)
    service.startTracking()
    clock.advance(30)
    service.stopTracking()

    database._status = "ok"
    assert service.reloadFromDatabase()

    values = service.getCounters()
    assert values["printTime"] == 30
    assert values["axisX"] == 0.0
    assert stored(service)["printTime"] == 30
    service._storageTimerFunction()


@pytest.mark.parametrize("populated", [False, True])
def test_recovery_keeps_running_job_and_rebases_only_stored_totals(
    tmp_path, clock, timers, populated
):
    from tests.test_database_manager import VALUES

    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    if populated:
        database.saveCounters({**VALUES, "printTime": 500})
    database._status = "connecting"
    service = TrackingService(FakePlugin())
    service.initialize(database)
    service.startTracking()
    clock.advance(30)
    database._status = "ok"
    assert service.reloadFromDatabase()
    clock.advance(10)
    job = service.stopTracking()
    assert job["baseline"]["printTime"] == (500 if populated else 0)
    assert job["final"]["printTime"] == (510 if populated else 40)


# ~~ starting over


def delete_counters(service):
    """Takes what the service stores out of the database, as deleting the data does."""
    with service.database._database.connection_context():
        return sum(model.delete().execute() for model in dbcopy.DELETED_MODELS)


def count_everything(service, clock):
    """Every counter of a printer with two heads and CoreXY motors above zero."""
    service.addFilter("1")
    service.processConnection(True)
    service.startTracking("a.gcode")
    clock.advance(400)
    service.addTravel(
        1, 2, 3, extrusion=[4.0, 5.0], toolChanges=[6, 7], motors={"a": 8.0, "b": 9.0}
    )
    service.addFilamentChange()
    service.processConnection(True)
    service.stopTracking()
    heat(service, clock, 10, bed=60.0)
    run_fans(service, clock, 10, fan=1.0)
    run_filters(service, clock, 10, {"1"})
    service.resetTrip("a")


def test_starting_over_counts_everything_from_zero(make_service, clock, timers):
    service = make_service()
    service.setTools(2)
    service.setMotorModel("corexy")
    service.setCountedHeads(2)
    fresh, freshTrips = service.getCountersAndTrips()
    count_everything(service, clock)
    counted = service.getCounters()
    unchanged = [key for key, value in counted.items() if value == fresh[key]]
    assert unchanged == ["trackingStarted"]

    assert service.startOver(lambda: delete_counters(service)) > 0

    counters, trips = service.getCountersAndTrips()
    since = counters["trackingStarted"]
    assert since > counted["trackingStarted"]
    assert counters == {**fresh, "trackingStarted": since}
    assert trips["job"] == freshTrips["job"]
    assert trips["a"]["startedAt"] == since
    # Neither the next save nor a restart brings them back.
    clock.advance(TrackingService.SAVE_INTERVAL)
    tick(timers)
    restarted = make_service()
    restarted.setTools(2)
    restarted.setMotorModel("corexy")
    restarted.setCountedHeads(2)
    assert restarted.getCounters() == counters


def test_counting_goes_on_after_starting_over(make_service, clock):
    service = make_service()
    heat(service, clock, 100, bed=60.0)
    send(service, "M83", "G1 X10 E5")

    service.startOver(lambda: delete_counters(service))
    heat(service, clock, 10, bed=60.0)
    send(service, "G1 X30 E1")
    service.startTracking("a.gcode")
    clock.advance(60)
    service.stopTracking()

    counters = service.getCounters()
    assert counters["heaterTime"] == {"bed": 10}
    assert counters["axisX"] == 20
    assert counters["extrusion"] == [1.0]
    assert (counters["printTime"], counters["prints"]) == (60, 1)


def test_starting_over_reaches_the_browser_and_mqtt_with_the_next_tick(
    make_service, clock, timers
):
    service = make_service()
    send(service, "G1 X10")
    tick(timers)

    service.startOver(lambda: delete_counters(service))
    tick(timers)

    assert pushed(service, "axisX")[-1] == 0
    assert published(service, "axisX")[-1] == 0


@pytest.mark.parametrize("paused", [False, True])
def test_a_print_is_not_started_over(make_service, clock, paused):
    service = make_service()
    service.startTracking("a.gcode")
    clock.advance(60)
    if paused:
        service.pauseTracking()

    with pytest.raises(tracking_module.PrintRunning):
        service.startOver(lambda: pytest.fail("deleted during a print"))

    service.stopTracking()
    assert service.getCounters()["printTime"] == 60


def test_the_counters_stay_when_deleting_fails(make_service, clock, timers):
    service = make_service()
    send(service, "G1 X10")

    def fail():
        raise RuntimeError("denied")

    with pytest.raises(RuntimeError, match="denied"):
        service.startOver(fail)

    clock.advance(TrackingService.SAVE_INTERVAL)
    tick(timers)
    assert service.getCounters()["axisX"] == 10
    assert stored(service)["axisX"] == 10


def test_the_print_after_starting_over_is_a_new_one(make_service, clock):
    service = make_service()
    # Ended before it printed: usually the next start of the file goes on with it.
    service.startTracking("a.gcode")
    clock.advance(5)
    service.stopTracking()

    service.startOver(lambda: delete_counters(service))
    service.startTracking("a.gcode")

    assert service.getCounters()["prints"] == 1


def test_starting_over_replaces_counters_that_could_not_be_read(
    make_service, monkeypatch
):
    def fail(self):
        raise RuntimeError("damaged")

    with monkeypatch.context() as patch:
        patch.setattr(DatabaseManager, "loadCounters", fail)
        service = make_service()
    assert service.readOnly

    service.startOver(lambda: delete_counters(service))

    assert not service.readOnly
    assert stored(service)["trackingStarted"] == service.getTrackingSince()


def test_a_save_under_way_cannot_bring_the_counters_back(
    make_service, clock, monkeypatch
):
    service = make_service()
    heat(service, clock, 100, bed=60.0)
    isSaving, mayFinish = threading.Event(), threading.Event()
    save = DatabaseManager.saveCounters

    def slow(self, values):
        isSaving.set()
        mayFinish.wait(5)
        return save(self, values)

    monkeypatch.setattr(DatabaseManager, "saveCounters", slow)
    timer = threading.Thread(target=service.shutdown)
    timer.start()
    assert isSaving.wait(5)
    threading.Timer(0.1, mayFinish.set).start()

    service.startOver(lambda: delete_counters(service))
    timer.join(5)

    assert stored(service)["heaterTime"] == {}


def import_counters(service, **values):
    """Puts other counters in the place of the stored ones, as an import does."""
    delete_counters(service)
    service.database.saveCounters(
        {
            "trackingStarted": datetime(2026, 1, 2),
            "printTime": 7200,
            "axisX": 5.0,
            "axisY": 0.0,
            "axisZ": 0.0,
            "extrusion": [3.0, 4.0],
            "heaterTime": {"bed": 60},
            "prints": 7,
            **values,
        }
    )
    return "imported"


def test_counting_goes_on_from_imported_counters(make_service, clock, timers):
    service = make_service()
    service.setTools(2)
    service.setCountedHeads(2)
    count_everything(service, clock)

    result = service.startOver(lambda: import_counters(service), load=True)
    send(service, "G1 X10")
    tick(timers)

    assert result == "imported"
    counters = service.getCounters()
    assert counters["trackingStarted"] == datetime(2026, 1, 2)
    assert (counters["printTime"], counters["prints"]) == (7200, 7)
    assert counters["axisX"] == 15
    assert counters["extrusion"] == [3.0, 4.0]
    assert counters["heaterTime"] == {"bed": 60}
    assert pushed(service, "axisX")[-1] == 15
    service.shutdown()
    restarted = make_service()
    restarted.setTools(2)
    restarted.setCountedHeads(2)
    assert restarted.getCounters() == counters


def test_the_trips_come_with_imported_counters(make_service, clock):
    service = make_service()
    service.startTracking("a.gcode")
    clock.advance(400)
    service.stopTracking()
    trip = service.trips[JOB]
    startedAt = datetime(2026, 1, 1)

    def replace():
        import_counters(service)
        # The print that OctoPrint did not see finish when the file was made.
        service.database.saveTrip(JOB, {**trip, "startedAt": startedAt, "final": None})

    service.startOver(replace, load=True)

    _, trips = service.getCountersAndTrips()
    assert trips["job"]["startedAt"] == startedAt
    assert trips["job"]["running"] is False
    assert service.database.loadTrips()[JOB]["final"] is not None


def test_an_import_without_counters_starts_from_zero(make_service):
    service = make_service()
    send(service, "G1 X10")

    service.startOver(lambda: delete_counters(service), load=True)

    assert not service.readOnly
    assert service.getCounters()["axisX"] == 0
    assert stored(service)["trackingStarted"] == service.getTrackingSince()


def test_imported_counters_that_cannot_be_read_are_never_overwritten(
    make_service, monkeypatch
):
    service = make_service()
    send(service, "G1 X10")

    with monkeypatch.context() as patch:
        patch.setattr(DatabaseManager, "loadCounters", mock.Mock(side_effect=OSError))
        service.startOver(lambda: import_counters(service), load=True)
        assert service.readOnly
        service.save()
    assert stored(service)["axisX"] == 5

    assert service.reloadFromDatabase()
    assert service.getCounters()["axisX"] == 5


def test_save_stores_the_counters_at_once(make_service):
    service = make_service()
    send(service, "G1 X10")
    assert stored(service)["axisX"] == 0

    service.save()

    assert stored(service)["axisX"] == 10


# ~~ power-on time


def run(service, timers, clock, seconds, step=1):
    for _ in range(seconds // step):
        clock.advance(step)
        tick(timers)


def test_the_power_on_time_counts_while_the_printer_is_connected(
    make_service, clock, timers
):
    service = make_service()
    run(service, timers, clock, 600)
    assert service.getCounters()["powerOnTime"] == 0

    service.maintenance_manager.printerConnected = True
    tick(timers)
    run(service, timers, clock, 600)
    service.maintenance_manager.printerConnected = False
    run(service, timers, clock, 3600)

    assert service.powerOnTime == 600
    assert service.getCounters()["powerOnTime"] == 600


def test_pauses_count_as_power_on_time_and_the_job_is_exact(make_service, clock, timers):
    service = make_service()
    service.maintenance_manager.printerConnected = True
    tick(timers)
    run(service, timers, clock, 47)
    service.startTracking()
    run(service, timers, clock, 100)
    service.pauseTracking()
    run(service, timers, clock, 23)
    service.stopTracking()

    assert job(service)["counters"]["printTime"] == 100
    assert job(service)["counters"]["powerOnTime"] == 123
    # What is shown never goes back once the print is over.
    run(service, timers, clock, 10)
    assert service.getCounters()["powerOnTime"] == 170


def test_an_idle_printer_is_not_pushed_or_saved_every_second(
    make_service, clock, timers, writes
):
    service = make_service()
    service.maintenance_manager.printerConnected = True
    tick(timers)
    pushed = len(service.maintenance_manager.pushed)
    published = len(service.maintenance_manager.published)
    saved = len(writes)

    run(service, timers, clock, 900)

    assert len(service.maintenance_manager.pushed) == pushed + 3
    assert len(service.maintenance_manager.published) == published + 3
    assert len(writes) == saved + 3


def test_a_restart_loses_no_power_on_time(make_service, clock, timers):
    service = make_service()
    service.maintenance_manager.printerConnected = True
    tick(timers)
    run(service, timers, clock, 250)
    assert service.getCounters()["powerOnTime"] == 0
    service.shutdown()

    assert stored(service)["powerOnTime"] == 250
    assert make_service().getCounters()["powerOnTime"] == 250


def test_a_stalled_timer_counts_no_more_than_the_longest_gap(make_service, clock, timers):
    service = make_service()
    service.maintenance_manager.printerConnected = True
    tick(timers)
    clock.advance(86400)
    tick(timers)

    assert service.powerOnTime == service.POWER_ON_MAX_GAP


def test_the_power_on_time_off_in_the_printer_setup_is_not_counted(
    make_service, clock, timers
):
    service = make_service()
    service.maintenance_manager.printerConnected = True
    tick(timers)
    run(service, timers, clock, 300)
    service.setActiveCounters(["printTime"])
    run(service, timers, clock, 600)
    service.setActiveCounters(["powerOnTime"])
    run(service, timers, clock, 301)

    assert service.getCounters()["powerOnTime"] == 600


def test_a_failing_connection_check_does_not_stop_the_timer(
    make_service, clock, timers, monkeypatch
):
    service = make_service()

    def fail():
        raise RuntimeError("no printer")

    monkeypatch.setattr(service.maintenance_manager, "printer_connected", fail)
    ticks = len(service.maintenance_manager.taskTicks)
    tick(timers)

    assert len(service.maintenance_manager.taskTicks) == ticks + 1


# ~~ several tool heads


def heads(values):
    return values.get("toolPrintTime"), values.get("toolPrints")


def send(service, *lines):
    for line in lines:
        service.processGCodeLine(line)


def test_one_head_counts_nothing_apart(make_service, clock):
    service = make_service()
    service.setCountedHeads(0)
    service.startTracking()
    send(service, "M83", "G1 X10 E5")
    clock.advance(60)
    service.stopTracking()

    assert heads(service.getCounters()) == (None, None)
    assert heads(stored(service)) == (None, None)


def test_streamed_gcode_shares_the_print_time_among_the_heads(
    make_service, clock, timers
):
    service = make_service()
    service.setTools(3, False)
    service.setCountedHeads(3)
    send(service, "M83", "G1 E20")  # by hand, no print
    service.startTracking()
    clock.advance(60)
    send(service, "T0", "G1 X10 E5", "M104 S200", "G1 X20")
    tick(timers)
    clock.advance(30)
    send(service, "T2", "G1 X10 E5")
    tick(timers)
    clock.advance(10)
    service.stopTracking()

    assert heads(service.getCounters()) == ([60, 0, 40], [1, 0, 1])
    assert heads(stored(service)) == ([60, 0, 40], [1, 0, 1])
    # The report of the job has them too.
    assert heads(service.getTrips()["job"]["counters"]) == ([60, 0, 40], [1, 0, 1])


def test_travel_of_a_print_file_shares_the_print_time(make_service, clock):
    service = make_service()
    service.setTools(2, False)
    service.setCountedHeads(2)
    service.startTracking()
    clock.advance(100)
    service.addTravel(10, 10, 0, extrusion=[0.0, 8.0])
    clock.advance(20)
    service.addTravel(10, 10, 0, extrusion=[0.0, 0.0])
    service.pauseTracking()
    clock.advance(500)
    service.resumeTracking()
    clock.advance(5)
    service.stopTracking()

    assert heads(service.getCounters()) == ([0, 125], [0, 1])


def test_heads_start_with_the_counters_of_the_whole_printer(make_service, clock):
    service = make_service()
    service.startTracking()
    clock.advance(3600)
    service.stopTracking()

    service.setTools(2, False)
    service.setCountedHeads(2)
    assert heads(service.getCounters()) == ([3600, 3600], [1, 1])
    service.startTracking()
    clock.advance(100)
    service.addTravel(1, 1, 0, extrusion=[5.0])
    service.stopTracking()
    service.shutdown()

    # A restart goes on from the stored values, not from the whole printer again.
    service = make_service()
    service.setTools(2, False)
    service.setCountedHeads(2)
    assert heads(service.getCounters()) == ([3700, 3600], [2, 1])


def test_heads_that_become_known_during_a_print_count_it_once(make_service, clock):
    service = make_service()
    service.setTools(2, False)
    service.startTracking()
    clock.advance(100)
    service.setCountedHeads(2)
    clock.advance(50)
    service.addTravel(1, 1, 0, extrusion=[0.0, 5.0])
    job = service.stopTracking()

    assert heads(service.getCounters()) == ([100, 150], [1, 1])
    assert job["final"]["toolPrints"][1] - job["baseline"]["prints"] == 1


def test_a_print_started_twice_counts_once_for_its_head(make_service, clock):
    service = make_service()
    service.setTools(2, False)
    service.setCountedHeads(2)
    # The first start ends before the printer prints, so the second one is the same print.
    service.startTracking("a.gcode")
    clock.advance(10)
    service.addTravel(1, 1, 0, extrusion=[0.0, 5.0])
    service.stopTracking()
    clock.advance(20)
    service.startTracking("a.gcode")
    clock.advance(30)
    service.addTravel(1, 1, 0, extrusion=[0.0, 5.0])
    job = service.stopTracking()

    assert heads(service.getCounters()) == ([0, 40], [0, 1])
    assert job["final"]["toolPrints"][1] - job["baseline"]["toolPrints"][1] == 1
    assert job["final"]["prints"] - job["baseline"]["prints"] == 1


def test_filament_changes_reported_by_the_printer_count(make_service):
    service = make_service()
    assert service.addFilamentChange() is True
    assert service.getCounters()["filamentChanges"] == 1
    assert service.getCounters()["filamentChangesCounted"] is True

    service.setActiveCounters(["printTime"])
    assert service.addFilamentChange() is False
    assert service.getCounters()["filamentChanges"] == 1
    assert service.getCounters()["filamentChangesCounted"] is False


def test_heads_known_before_the_counters_start_with_the_loaded_ones(
    make_service, clock, monkeypatch
):
    service = make_service()
    service.startTracking()
    clock.advance(3600)
    service.stopTracking()
    service.shutdown()

    # As with an external database that waits for its scheme upgrade.
    load = DatabaseManager.loadCounters

    def unusable(self):
        raise tracking_module.DatabaseUnavailable("outdated")

    monkeypatch.setattr(DatabaseManager, "loadCounters", unusable)
    service = make_service()
    service.setTools(2, False)
    service.setCountedHeads(2)
    monkeypatch.setattr(DatabaseManager, "loadCounters", load)
    service.reloadFromDatabase()

    assert heads(service.getCounters()) == ([3600, 3600], [1, 1])
    service.startTracking()
    clock.advance(50)
    service.addTravel(1, 1, 0, extrusion=[0.0, 5.0])
    service.stopTracking()
    assert heads(stored(service)) == ([3600, 3650], [1, 2])
