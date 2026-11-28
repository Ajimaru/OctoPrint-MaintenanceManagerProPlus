"""Tests for TrackingService: print-time accounting and how the counters are stored."""

import json
import os
from datetime import datetime

import pytest

from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService

STORAGE = TrackingService.STORAGE_FILENAME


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
    """Records what would go out via MQTT; connected=False acts like a missing broker."""

    def __init__(self):
        self.published = []
        self.connected = True

    def update_maintenance_stats(self, values):
        if not self.connected:
            return False
        self.published.append(values)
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
    def make():
        service = TrackingService(FakePlugin())
        service.initialize(str(tmp_path))
        return service

    return make


def read_storage(folder, name=STORAGE):
    with open(os.path.join(str(folder), name), encoding="utf-8") as f:
        return json.load(f)


def write_storage(folder, content, name=STORAGE):
    with open(os.path.join(str(folder), name), "w", encoding="utf-8") as f:
        f.write(content)


def storage_values(started="2026-01-02T03:04:05.123456", duration=3600, x=1.5, e=4.5):
    return json.dumps(
        {
            "trackingStartedDateTime": started,
            "totalDuration": duration,
            "axisTraveling.x": x,
            "axisTraveling.y": 2.5,
            "axisTraveling.z": 3.5,
            "extrusionTraveling": [e],
        }
    )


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


# ~~ persisting


def test_running_print_time_is_saved_and_survives_a_crash(
    make_service, clock, timers, tmp_path
):
    service = make_service()
    service.startTracking()
    clock.advance(1800)
    tick(timers)

    assert read_storage(tmp_path)["totalDuration"] == 1800
    # no shutdown: a new instance starts from what is on disk
    assert make_service().getTotalDuration() == 1800


def test_running_print_time_is_published(make_service, clock, timers):
    service = make_service()
    service.startTracking()
    clock.advance(1800)
    tick(timers)

    assert service.maintenance_manager.published[-1]["printTime"] == 1800


def test_idle_tick_does_not_write(make_service, timers, tmp_path):
    make_service()
    os.remove(os.path.join(str(tmp_path), STORAGE))
    tick(timers)

    assert not os.path.exists(os.path.join(str(tmp_path), STORAGE))


def test_changed_counters_are_written_at_most_every_save_interval(
    make_service, clock, timers, tmp_path
):
    service = make_service()
    path = os.path.join(str(tmp_path), STORAGE)
    os.remove(path)

    service.processGCodeLine("G1 X10")
    clock.advance(TrackingService.SAVE_INTERVAL - 1)
    tick(timers)
    assert not os.path.exists(path)

    clock.advance(1)
    tick(timers)
    assert read_storage(tmp_path)["axisTraveling.x"] == 10


def test_pause_and_stop_write_at_once(make_service, clock, tmp_path):
    service = make_service()
    service.startTracking()
    clock.advance(5)
    service.pauseTracking()
    assert read_storage(tmp_path)["totalDuration"] == 5

    service.resumeTracking()
    clock.advance(5)
    service.stopTracking()
    assert read_storage(tmp_path)["totalDuration"] == 10


def test_shutdown_saves_the_running_print_and_stops_the_timer(
    make_service, clock, timers, tmp_path
):
    service = make_service()
    service.startTracking()
    clock.advance(30)
    service.shutdown()

    assert read_storage(tmp_path)["totalDuration"] == 30
    assert timers[-1].cancelled


def test_failing_write_keeps_the_timer_alive(
    make_service, clock, timers, monkeypatch, tmp_path
):
    service = make_service()
    service.processGCodeLine("G1 X10")
    clock.advance(TrackingService.SAVE_INTERVAL)

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(tracking_module, "open", broken, raising=False)
    # RepeatedTimer ends its thread on an exception, so the tick must not raise.
    tick(timers)
    assert service.maintenance_manager.published

    monkeypatch.delattr(tracking_module, "open")
    clock.advance(TrackingService.SAVE_INTERVAL)
    tick(timers)
    assert read_storage(tmp_path)["axisTraveling.x"] == 10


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


# ~~ file format and recovery


def test_file_is_replaced_atomically_with_a_backup(make_service, clock, tmp_path):
    service = make_service()
    first = read_storage(tmp_path)
    service.startTracking()
    clock.advance(5)
    service.stopTracking()

    assert read_storage(tmp_path, STORAGE + ".bak") == first
    assert read_storage(tmp_path)["totalDuration"] == 5
    assert not os.path.exists(os.path.join(str(tmp_path), STORAGE + ".tmp"))


def test_failing_backup_does_not_block_the_write(make_service, clock, tmp_path):
    service = make_service()
    os.mkdir(os.path.join(str(tmp_path), STORAGE + ".bak"))  # copying onto it fails
    service.startTracking()
    clock.advance(5)
    service.stopTracking()

    assert read_storage(tmp_path)["totalDuration"] == 5


def test_start_date_is_stored_as_iso_8601(make_service, tmp_path):
    make_service()
    stored = read_storage(tmp_path)["trackingStartedDateTime"]

    assert "T" in stored
    assert datetime.fromisoformat(stored)


@pytest.mark.parametrize(
    "started",
    ["2026-01-02 03:04:05.123456", "2026-01-02 03:04:05", "2026-01-02T03:04:05"],
)
def test_start_date_with_and_without_microseconds_is_read(
    make_service, tmp_path, started
):
    write_storage(tmp_path, storage_values(started=started))
    service = make_service()

    assert service.getTrackingSince().replace(microsecond=0) == datetime(
        2026, 1, 2, 3, 4, 5
    )
    assert service.getTotalDuration() == 3600


@pytest.mark.parametrize("damage", ["", '{"totalDuration": 36', "null"])
def test_damaged_file_is_kept_and_the_backup_is_used(make_service, tmp_path, damage):
    write_storage(tmp_path, damage)
    write_storage(tmp_path, storage_values(duration=1234, x=7.0), STORAGE + ".bak")
    service = make_service()

    assert service.getTotalDuration() == 1234
    assert service.getAxisTraveling().x == 7.0
    damaged = [name for name in os.listdir(str(tmp_path)) if ".damaged-" in name]
    assert len(damaged) == 1
    with open(os.path.join(str(tmp_path), damaged[0]), encoding="utf-8") as f:
        assert f.read() == damage
    assert read_storage(tmp_path)["totalDuration"] == 1234


def test_damaged_file_without_backup_is_kept_and_counting_restarts(
    make_service, tmp_path
):
    write_storage(tmp_path, "garbage")
    service = make_service()

    assert service.getTotalDuration() == 0
    damaged = [name for name in os.listdir(str(tmp_path)) if ".damaged-" in name]
    assert len(damaged) == 1
    assert read_storage(tmp_path)["totalDuration"] == 0


def test_missing_file_falls_back_to_the_backup(make_service, tmp_path):
    write_storage(tmp_path, storage_values(duration=99), STORAGE + ".bak")

    assert make_service().getTotalDuration() == 99
