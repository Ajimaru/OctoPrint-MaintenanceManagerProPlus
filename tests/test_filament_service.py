"""Tests for FilamentService: filament changes a printer without a changer reports."""

from types import SimpleNamespace

import pytest

from octoprint_MaintenanceManagerProPlus.services.FilamentService import (
    STAGE_UNLOADING,
    FilamentService,
)

STAGE_LOADING = 24
STAGE_PRINTING = 0


class FakeTracking:
    def __init__(self):
        self.changes = 0
        self.active = True

    def addFilamentChange(self):
        self.changes += self.active
        return self.active


def bambu(stage=STAGE_PRINTING, connector="bambu"):
    client = SimpleNamespace(active_job_info=SimpleNamespace(stage_id=stage))
    return SimpleNamespace(connector=connector, _client=client)


def make(connection, countsUnloading=True):
    plugin = SimpleNamespace(_printer=SimpleNamespace(current_connection=connection))
    tracking = FakeTracking()
    return FilamentService(plugin, tracking, lambda: countsUnloading), tracking, plugin


def run(service, connection, *stages):
    for stage in stages:
        connection._client.active_job_info.stage_id = stage
        service.tick()


def test_each_unloading_counts_once():
    connection = bambu()
    service, tracking, _ = make(connection)

    run(service, connection, STAGE_PRINTING, STAGE_UNLOADING, STAGE_UNLOADING)
    assert tracking.changes == 1
    run(service, connection, STAGE_LOADING, STAGE_PRINTING)
    assert tracking.changes == 1
    run(service, connection, STAGE_UNLOADING)
    assert tracking.changes == 2


def test_only_a_counted_unloading_is_logged(caplog):
    connection = bambu()
    service, tracking, _ = make(connection)
    caplog.set_level("INFO")

    run(service, connection, STAGE_PRINTING, STAGE_UNLOADING)
    assert "counted as filament change" in caplog.text
    caplog.clear()
    tracking.active = False
    run(service, connection, STAGE_PRINTING, STAGE_UNLOADING)
    assert caplog.text == ""


def test_an_unloading_already_running_at_the_connect_is_not_counted_again():
    connection = bambu(STAGE_UNLOADING)
    service, tracking, plugin = make(connection)
    service.tick()
    assert tracking.changes == 0

    run(service, connection, STAGE_PRINTING, STAGE_UNLOADING)
    plugin._printer.current_connection = None
    service.tick()
    plugin._printer.current_connection = connection
    service.tick()
    assert tracking.changes == 1


def test_with_a_filament_changer_the_print_file_counts():
    connection = bambu()
    service, tracking, _ = make(connection, countsUnloading=False)

    run(service, connection, STAGE_PRINTING, STAGE_UNLOADING)

    assert tracking.changes == 0


@pytest.mark.parametrize(
    "connection",
    [
        None,
        SimpleNamespace(connector="bambu"),
        SimpleNamespace(connector="bambu", _client=SimpleNamespace(active_job_info=None)),
        bambu(None),
        bambu("22"),
        bambu(connector="moonraker"),
    ],
)
def test_an_unknown_stage_counts_nothing(connection):
    service, tracking, plugin = make(connection)
    service.tick()
    if hasattr(connection, "_client") and connection._client.active_job_info:
        connection._client.active_job_info.stage_id = "22"
    service.tick()

    assert tracking.changes == 0
