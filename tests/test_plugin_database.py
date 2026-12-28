"""The plugin's side of the database: settings, copy at start, status and API."""

import json
import logging
import shutil
import socket
from datetime import datetime
from unittest import mock

import flask
import octoprint.util
import pytest
from peewee import OperationalError, SqliteDatabase

from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin
from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    STATUS_CONNECTING,
    STATUS_NAME_IN_USE,
    STATUS_NEWER,
    STATUS_OK,
    STATUS_UPGRADE_FAILED,
    UPGRADE_FAILED,
    DatabaseManager,
    DatabaseRefused,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.models.InstanceModel import InstanceModel
from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DatabaseSettings
from tests.test_database_external import (
    SETTINGS,
    FakeServer,
    count_rows,
    external_manager,
    make_local_data,
)
from tests.test_database_manager import FILTER, GUIDE, TASK, make_scheme_1_database
from tests.test_job_travel_service import moonraker
from tests.test_plugin import FakeSettings, call

EXTERNAL = {
    "databaseUseExternal": True,
    "databaseHost": SETTINGS.host,
    "databasePort": SETTINGS.port,
    "databaseName": SETTINGS.name,
    "databaseUser": SETTINGS.user,
    "databasePassword": SETTINGS.password,
}


def make_plugin(tmp_path, **settings):
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._settings = FakeSettings(**settings)
    plugin._logger = logging.getLogger("test.mmpp")
    plugin._plugin_manager = mock.Mock()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_version = "1.0"
    plugin._instanceName = "K9"
    folder = tmp_path / "data-id-k9"
    folder.mkdir(exist_ok=True)
    plugin.get_plugin_data_folder = lambda: str(folder)
    return plugin


@pytest.fixture
def server(tmp_path):
    return FakeServer(str(tmp_path / "external.db"))


def test_the_manager_follows_the_settings(tmp_path):
    plugin = make_plugin(tmp_path, instanceId="abc", **EXTERNAL)

    manager = plugin._createDatabaseManager()

    assert manager.settings.signature() == SETTINGS.signature()
    assert manager.instanceId == "abc"
    # Host name and OctoPrint's base folder, two levels above the plugin's data.
    assert manager.host == "%s:%s" % (socket.gethostname(), tmp_path.parent)


def test_an_instance_id_is_made_once(tmp_path):
    plugin = make_plugin(tmp_path)

    first = plugin._resolveInstanceId()

    assert first and plugin._settings.values["instanceId"] == first
    assert plugin._resolveInstanceId() == first


def test_changed_database_settings_need_a_restart(tmp_path):
    plugin = make_plugin(tmp_path, instanceName="K9")
    plugin.databaseManager = DatabaseManager(str(tmp_path), "K9")
    assert not plugin.databaseRestartRequired()

    plugin._settings.values.update(EXTERNAL)
    assert plugin.databaseRestartRequired()

    plugin._settings.values["databaseUseExternal"] = False
    plugin._settings.values["instanceName"] = "U1"
    assert plugin.databaseRestartRequired()


def test_saving_trims_the_name_and_sends_the_state(tmp_path):
    plugin = make_plugin(tmp_path)
    plugin.databaseManager = DatabaseManager(str(tmp_path), "K9")
    plugin.databaseManager.initialize()
    data = {"instanceName": "  U1 "}

    with mock.patch("octoprint.plugin.SettingsPlugin.on_settings_save") as save:
        plugin.trackingService = mock.Mock()
        plugin.on_settings_save(data)

    assert save.call_args[0][1]["instanceName"] == "U1"
    sent = plugin._plugin_manager.send_plugin_message.call_args[0][1]
    assert sent["database"]["status"] == STATUS_OK
    assert sent["database"]["restartRequired"] is False


def test_the_local_data_is_copied_at_start_with_settings_and_plate_state(
    tmp_path, server
):
    old = make_local_data(tmp_path)
    other = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    other.initialize()
    other.createFilter({"name": "x", "place": "lid", "source": "manual"})
    plugin = make_plugin(
        tmp_path,
        databaseCopyOnStart=True,
        disabledCounters=["filter:%s" % old["filter"], "fan:part"],
        **EXTERNAL,
    )
    folder = plugin.get_plugin_data_folder()
    with open(folder + "/buildplate.json", "w") as out:
        json.dump({"lastDetected": {"partId": old["part"]}, "mismatch": None}, out)
    plugin.databaseManager = external_manager(tmp_path, server)
    plugin.databaseManager.initialize()

    plugin._copyLocalDataIfAsked()

    result = plugin._databaseCopyResult
    assert result["success"]
    newPart = result["parts"][str(old["part"])]
    newFilter = int(old["filter"]) + 1
    assert plugin._settings.values["databaseCopyOnStart"] is False
    assert plugin._settings.values["disabledCounters"] == [
        "filter:%s" % newFilter,
        "fan:part",
    ]
    with open(folder + "/buildplate.json") as source:
        assert json.load(source)["lastDetected"]["partId"] == newPart


def test_a_renamed_instance_takes_its_local_data_along(tmp_path, server):
    make_local_data(tmp_path)
    # What the settings save for a copy after the name was changed.
    plugin = make_plugin(
        tmp_path, databaseCopyOnStart=True, databaseCopySourceName="K9", **EXTERNAL
    )
    plugin.databaseManager = external_manager(tmp_path, server, name="new")
    plugin.databaseManager.initialize()

    plugin._copyLocalDataIfAsked()

    assert plugin._databaseCopyResult["success"]
    rows = plugin.databaseManager.externalSummary()["rows"]
    assert rows["mmpp_maintenancetaskmodel"] == 2
    assert plugin._settings.values["databaseCopySourceName"] == ""


def test_the_status_tells_a_saved_copy_request(tmp_path):
    plugin = make_plugin(tmp_path)
    plugin.databaseManager = DatabaseManager(str(tmp_path), "K9")
    plugin.databaseManager.initialize()
    assert plugin.databaseStatusPayload()["copyRequested"] is False

    plugin._settings.values["databaseCopyOnStart"] = True
    assert plugin.databaseStatusPayload()["copyRequested"] is True


def test_a_refused_copy_is_reported_and_not_tried_again(tmp_path, server):
    make_local_data(tmp_path)
    plugin = make_plugin(tmp_path, databaseCopyOnStart=True, **EXTERNAL)
    plugin.databaseManager = external_manager(tmp_path, server)
    plugin.databaseManager.initialize()
    plugin.databaseManager.createTask(TASK)

    plugin._copyLocalDataIfAsked()

    assert plugin._databaseCopyResult["success"] is False
    assert "mmpp_maintenancetaskmodel" in plugin._databaseCopyResult["error"]
    assert plugin._settings.values["databaseCopyOnStart"] is False


def test_the_services_load_again_once_the_database_is_usable(tmp_path):
    plugin = make_plugin(tmp_path)
    for name in (
        "maintenanceModeService",
        "trackingService",
        "taskService",
        "partService",
        "guideService",
        "airFilterService",
        "setupService",
    ):
        setattr(plugin, name, mock.Mock())
    plugin.maintenanceModeService.state.return_value = {
        "active": False,
        "since": None,
        "user": None,
    }
    plugin.taskService.changedStates.return_value = []
    plugin.partService.info.return_value = []
    plugin.guideService.info.return_value = []
    plugin.databaseManager = DatabaseManager(str(tmp_path), "K9")

    plugin._databaseStatusChanged(STATUS_OK, True)
    assert not plugin.trackingService.reloadFromDatabase.called

    plugin._servicesReady = True
    plugin._databaseStatusChanged(STATUS_OK, True)
    plugin.trackingService.reloadFromDatabase.assert_called_once_with()
    plugin.taskService.initialize.assert_called_once_with()
    plugin.setupService.initialize.assert_called_once_with()


def permissions(monkeypatch, settings=True, admin=True):
    from octoprint.access.permissions import Permissions

    monkeypatch.setattr(
        type(Permissions.SETTINGS),
        "can",
        lambda self: admin if self is Permissions.ADMIN else settings,
    )


def test_the_database_state_needs_the_settings_permission(tmp_path, monkeypatch, server):
    plugin = make_plugin(tmp_path, **EXTERNAL)
    plugin.databaseManager = external_manager(tmp_path, server)
    plugin.databaseManager.initialize()

    permissions(monkeypatch, settings=False, admin=False)
    assert call(plugin, "getDatabase").status_code == 403

    permissions(monkeypatch, settings=True, admin=False)
    body = call(plugin, "getDatabase").get_json()
    assert body["database"]["status"] == STATUS_OK
    assert body["canAdmin"] is False
    assert "instances" not in body
    assert body["external"]["rows"]["mmpp_maintenancetaskmodel"] == 0
    assert body["local"]["exists"] is False


def test_the_local_data_is_counted_under_the_name_it_is_copied_from(
    tmp_path, monkeypatch, server
):
    make_local_data(tmp_path)
    plugin = make_plugin(tmp_path, databaseCopySourceName="K9", **EXTERNAL)
    plugin.databaseManager = external_manager(tmp_path, server, name="short")
    plugin.databaseManager.initialize()
    permissions(monkeypatch)

    body = call(plugin, "getDatabase").get_json()

    assert body["local"]["rows"]["mmpp_maintenancetaskmodel"] == 2
    # Shown in the settings while the external database is in use, too.
    assert body["database"]["fileLocation"] == plugin.databaseManager.fileLocation


# The routes that work with the connection in the dialog, and what they call with it.
DIALOG_ROUTES = [("testDatabase", "testConnection"), ("deleteDatabase", "deleteOwnRows")]


@pytest.mark.parametrize("route, action", DIALOG_ROUTES)
def test_the_stored_password_is_used_when_none_is_sent(
    tmp_path, monkeypatch, route, action
):
    plugin = make_plugin(
        tmp_path,
        databasePassword="stored",
        databaseHost="h",
        databaseUser="u",
        databaseName="maintenancemanager",
        databasePort=3306,
    )
    manager = plugin.databaseManager = mock.Mock()
    run = getattr(manager, action)
    run.return_value = {}
    permissions(monkeypatch)

    response = call(plugin, route, "POST", {"databaseHost": "h", "databaseUser": "u"})

    assert response.status_code == 200
    settings = run.call_args[0][0]
    assert isinstance(settings, DatabaseSettings)
    assert settings.useExternal and settings.password == "stored"


@pytest.mark.parametrize(
    "sent, tested",
    [
        ({}, None),
        ({"instanceName": " U1 "}, "U1"),
        # The next start would derive a name again.
        ({"instanceName": " "}, "OctoPrint of mine"),
    ],
)
def test_a_connection_test_takes_the_name_the_next_start_would_use(
    tmp_path, monkeypatch, sent, tested
):
    plugin = make_plugin(tmp_path, instanceName="K9", **EXTERNAL)
    plugin._settings.globals = {("appearance", "name"): "OctoPrint of mine"}
    plugin.databaseManager = mock.Mock()
    plugin.databaseManager.testConnection.return_value = {"success": True}
    permissions(monkeypatch)

    call(plugin, "testDatabase", "POST", {**EXTERNAL, **sent})

    assert plugin.databaseManager.testConnection.call_args[0][1] == tested


def test_upgrade_and_dump_need_the_admin_permission(tmp_path, monkeypatch, server):
    plugin = make_plugin(tmp_path, **EXTERNAL)
    plugin.databaseManager = external_manager(tmp_path, server)
    plugin.databaseManager.initialize()
    permissions(monkeypatch, settings=True, admin=False)

    assert call(plugin, "upgradeDatabase", "POST", {}).status_code == 403
    assert call(plugin, "dumpDatabase").status_code == 403

    permissions(monkeypatch)
    body = call(plugin, "upgradeDatabase", "POST", {}).get_json()
    assert body["from"] == body["to"]
    # A dump is for MySQL only; the stand-in is SQLite.
    assert call(plugin, "dumpDatabase").status_code == 400


@pytest.mark.parametrize(
    "route, method, action",
    [
        ("upgradeDatabase", "POST", "upgradeExternalScheme"),
        ("dumpDatabase", "GET", "dump"),
        ("deleteDatabase", "POST", "deleteOwnRows"),
    ],
)
def test_only_the_plugins_own_refusals_reach_the_browser(
    tmp_path, monkeypatch, route, method, action
):
    plugin = make_plugin(tmp_path, **EXTERNAL)
    plugin._logger = mock.Mock()
    plugin.databaseManager = mock.Mock()
    permissions(monkeypatch)
    run = getattr(plugin.databaseManager, action)

    run.side_effect = DatabaseRefused("Update the plugin instead")
    response = call(plugin, route, method, EXTERNAL)
    assert response.status_code == 400
    assert response.get_json()["errors"] == ["Update the plugin instead"]
    plugin._logger.exception.assert_not_called()

    # Any other error is logged and answered in general terms, a ValueError as well.
    run.side_effect = ValueError("internal detail")
    response = call(plugin, route, method, EXTERNAL)
    assert response.status_code == 500
    assert "internal detail" not in response.get_data(as_text=True)
    plugin._logger.exception.assert_called_once()

    # The state of the database has an answer of its own.
    run.side_effect = DatabaseUnavailable(STATUS_NEWER)
    with pytest.raises(DatabaseUnavailable):
        call(plugin, route, method, EXTERNAL)


def start_plugin(tmp_path, server, monkeypatch, **settings):
    """A plugin with all its services; its timers never run."""
    for module in (octoprint.util, tracking_module):
        monkeypatch.setattr(module, "RepeatedTimer", mock.Mock())
    plugin = make_plugin(tmp_path, instanceName="K9", **settings)
    plugin._printer_profile_manager = mock.Mock()
    plugin._printer_profile_manager.get_current_or_default.return_value = {}
    plugin._printer = mock.Mock(current_job=None)
    plugin._printer.is_printing.return_value = False
    plugin._printer.is_paused.return_value = False
    plugin._event_bus = mock.Mock()
    create = plugin._createDatabaseManager

    def createDatabaseManager():
        manager = create()
        manager._buildExternal = server.build
        return manager

    plugin._createDatabaseManager = createDatabaseManager
    plugin.initialize()
    return plugin


def add_data(plugin):
    """One of everything the user can make, and some travel."""
    plugin.airFilterService.create({**FILTER, "source": "manual", "ref": None})
    plugin.partService.create({"name": "Nozzle", "status": "stock"})
    plugin.guideService.create(GUIDE)
    plugin.taskService.create({"name": "Clean", "intervalDays": 7})
    plugin.trackingService.addTravel(10, 0, 0)


def data_in_memory(plugin):
    """How much of everything the user can make the plugin holds, and the travel."""
    return (
        [
            len(plugin.filterInfo()),
            len(plugin.partInfo()),
            len(plugin.guideInfo()),
            len(plugin.taskService.states()),
        ],
        plugin.trackingService.getCounters()["axisX"],
    )


def test_deleting_the_data_in_use_starts_over_at_once(tmp_path, server, monkeypatch):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    plugin.maintenanceModeService.set(True)
    plugin._settings.values["disabledCounters"] = ["filter:1", "fan:part"]
    plugin._databaseCopyResult = {"success": True}
    assert data_in_memory(plugin) == ([1, 1, 1, 1], 10)
    send = plugin._plugin_manager.send_plugin_message
    send.reset_mock()

    assert plugin.deleteDatabaseRows(SETTINGS) > 4

    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)
    assert plugin.databaseManager.loadCounters()["axisX"] == 0
    # The number of a deleted air filter may be one of the local database.
    assert plugin._settings.values["disabledCounters"] == ["fan:part"]
    assert plugin.maintenanceModeActive() is True
    # Every open browser follows.
    sent = {}
    for message in send.call_args_list:
        sent.update(message[0][1])
    assert (sent["tasks"], sent["parts"], sent["guides"]) == ([], [], [])
    assert sent["database"]["copyResult"] is None
    # The history is not pushed, so they load it again.
    assert sent["dataDeleted"] is True


def test_deleting_elsewhere_leaves_the_data_in_use(tmp_path, server, monkeypatch):
    before = external_manager(tmp_path, server)
    before.initialize()
    before.createTask(TASK)
    before.close()
    plugin = start_plugin(tmp_path, server, monkeypatch)
    add_data(plugin)
    plugin._settings.values["disabledCounters"] = ["filter:1"]
    # Only the counters in use would go on from zero during a print.
    plugin.trackingService.startTracking("a.gcode")

    assert plugin.deleteDatabaseRows(SETTINGS) == 1

    assert data_in_memory(plugin) == ([1, 1, 1, 1], 10)
    assert plugin._settings.values["disabledCounters"] == ["filter:1"]


def test_deleting_in_a_copy_of_the_database_leaves_the_data_in_use(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    plugin.trackingService._saveValues(force=True)
    plugin._settings.values["disabledCounters"] = ["filter:1"]
    # A dump imported elsewhere holds this start of the instance as well.
    copy = FakeServer(shutil.copy(server.path, tmp_path / "copy.db"))
    plugin.databaseManager._buildExternal = copy.build

    assert plugin.deleteDatabaseRows(SETTINGS) > 4

    assert "mmpp_maintenancetaskmodel" not in count_rows(copy, "K9")
    assert data_in_memory(plugin) == ([1, 1, 1, 1], 10)
    assert plugin.databaseManager.loadCounters()["axisX"] == 10
    assert plugin._settings.values["disabledCounters"] == ["filter:1"]


def test_deleted_data_do_not_return_with_the_name(tmp_path, server, monkeypatch):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    manager = plugin.databaseManager
    # Another instance takes the name after a long silence and stops again.
    with SqliteDatabase(server.path) as database:
        InstanceModel.update(lastSeen=datetime(2026, 1, 1)).bind(database).execute()
    other = external_manager(tmp_path, server, instanceId="id-other")
    other.initialize()
    manager._lastHeartbeat = None
    manager.tick()
    assert manager.status == STATUS_NAME_IN_USE
    other.close()

    assert plugin.deleteDatabaseRows(SETTINGS) > 4
    manager._lastAttempt = None
    manager.tick()

    assert manager.status == STATUS_OK
    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)
    plugin.trackingService._saveValues(force=True)
    assert manager.loadCounters()["axisX"] == 0


def test_deleted_data_do_not_return_with_the_connection(tmp_path, server, monkeypatch):
    before = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(before)
    before.trackingService._saveValues(force=True)
    before.databaseManager.close()
    server.up = False
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    manager = plugin.databaseManager
    assert manager.status == STATUS_CONNECTING
    server.up = True
    readVersion = manager._readSchemeVersion

    def tickMeanwhile(database=None):
        # The timer finds the database again in the middle of the deletion.
        if database is not None:
            manager._lastAttempt = None
            manager.tick()
        return readVersion(database)

    monkeypatch.setattr(manager, "_readSchemeVersion", tickMeanwhile)

    assert plugin.deleteDatabaseRows(SETTINGS) > 4
    manager.tick()

    assert manager.status == STATUS_OK
    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)
    assert manager.loadCounters()["axisX"] == 0


def test_the_data_in_use_stay_when_their_database_stopped_answering(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    plugin.trackingService._saveValues(force=True)
    database = plugin.databaseManager._database
    failure = OperationalError(1040, "Too many connections")
    permissions(monkeypatch)
    with monkeypatch.context() as patch:
        patch.setattr(database, "connect", mock.Mock(side_effect=failure))
        response = call(plugin, "deleteDatabase", "POST", EXTERNAL)

    assert response.status_code == 400
    assert response.get_json()["errors"] == [
        "The database in use is not reachable: try again later or restart OctoPrint first"
    ]
    assert data_in_memory(plugin) == ([1, 1, 1, 1], 10)
    assert plugin.databaseManager.loadCounters()["axisX"] == 10
    assert len(plugin.databaseManager.loadTasks()) == 1


def test_a_print_whose_file_is_still_fetched_does_not_count_after_deleting(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    plugin._printer.current_connection, _ = moonraker(monkeypatch)
    travel = plugin.jobTravelService
    fetches = []
    travel._spawn = lambda target, *args: fetches.append((target, args))
    plugin.trackingService.startTracking("print.gcode")
    travel.jobStarted("print.gcode")
    travel.jobDone()
    plugin.trackingService.stopTracking()

    plugin.deleteDatabaseRows(SETTINGS)
    for target, args in fetches:
        target(*args)

    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)


def test_everything_starts_over_although_the_settings_cannot_be_saved(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    plugin._settings.save = mock.Mock(side_effect=OSError("No space left on device"))

    assert plugin.deleteDatabaseRows(SETTINGS) > 4

    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)


def test_the_data_in_use_stay_during_a_print(tmp_path, server, monkeypatch):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    plugin.trackingService.startTracking("a.gcode")

    with pytest.raises(tracking_module.PrintRunning):
        plugin.deleteDatabaseRows(SETTINGS)

    assert data_in_memory(plugin) == ([1, 1, 1, 1], 10)
    assert len(plugin.databaseManager.loadTasks()) == 1


def test_deleting_is_for_administrators_and_tells_the_number_of_rows(
    tmp_path, server, monkeypatch
):
    before = external_manager(tmp_path, server)
    before.initialize()
    before.createTask(TASK)
    before.createTask(TASK)
    before.close()
    plugin = start_plugin(tmp_path, server, monkeypatch)

    permissions(monkeypatch, settings=True, admin=False)
    assert call(plugin, "deleteDatabase", "POST", EXTERNAL).status_code == 403

    permissions(monkeypatch)
    response = call(plugin, "deleteDatabase", "POST", EXTERNAL)
    assert response.get_json() == {"deletedRowCount": 2}


def test_deleting_the_data_in_use_waits_for_the_end_of_a_print(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    plugin.trackingService.startTracking("a.gcode")
    permissions(monkeypatch)

    response = call(plugin, "deleteDatabase", "POST", EXTERNAL)

    assert response.status_code == 409
    assert response.get_json()["errors"] == [
        "A print is running or paused: finish or cancel it first"
    ]


def test_a_service_that_cannot_load_after_deleting_tries_again(
    tmp_path, server, monkeypatch
):
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    with monkeypatch.context() as patch:
        patch.setattr(DatabaseManager, "loadParts", mock.Mock(side_effect=OSError))
        plugin.deleteDatabaseRows(SETTINGS)
    assert data_in_memory(plugin) == ([0, 1, 0, 0], 0)

    plugin._retryAt = 0
    plugin._retryServiceLoads()

    assert data_in_memory(plugin) == ([0, 0, 0, 0], 0)


def test_a_failed_local_upgrade_is_told_and_blocks_no_print(
    tmp_path, server, monkeypatch
):
    folder = tmp_path / "data-id-k9"
    folder.mkdir()
    make_scheme_1_database(folder)

    def broken(self):
        raise RuntimeError("disk full")

    monkeypatch.setattr(DatabaseManager, "_upgradeFrom1To2", broken)
    plugin = start_plugin(tmp_path, server, monkeypatch)

    status = plugin.databaseStatusPayload()
    assert status["external"] is False
    assert status["status"] == STATUS_UPGRADE_FAILED
    assert status["error"] == UPGRADE_FAILED
    with pytest.raises(DatabaseUnavailable):
        plugin.taskService.create({"name": "Clean", "intervalDays": 7})
    # An unknown maintenance mode would block every print start.
    assert plugin.maintenanceModeActive() is False
    assert plugin._jobBlocked() is False


def test_an_unusable_database_answers_503(tmp_path):
    plugin = make_plugin(tmp_path)

    with flask.Flask(__name__).app_context():
        response = plugin.handleDatabaseUnavailable(DatabaseUnavailable("newer"))

    assert response.status_code == 503
    assert response.get_json()["database"] == "newer"


@pytest.mark.parametrize("route, action", DIALOG_ROUTES)
@pytest.mark.parametrize(
    "key", ["databaseHost", "databaseName", "databasePort", "databaseUser"]
)
def test_a_changed_destination_requires_an_explicit_password(
    tmp_path, monkeypatch, key, route, action
):
    plugin = make_plugin(tmp_path, **EXTERNAL)
    permissions(monkeypatch)
    plugin.databaseManager = mock.Mock()
    run = getattr(plugin.databaseManager, action)
    run.return_value = {}
    data = dict(EXTERNAL)
    del data["databasePassword"]
    data[key] = 3307 if key == "databasePort" else "other"
    assert call(plugin, route, "POST", data).status_code == 400
    run.assert_not_called()
    data["databasePassword"] = "explicit"
    assert call(plugin, route, "POST", data).status_code == 200
    assert run.call_args[0][0].password == "explicit"


@pytest.mark.parametrize("saved", [True, False])
def test_overlong_external_names_are_rejected_before_registration(tmp_path, saved):
    name = "a" * 192
    plugin = make_plugin(tmp_path, instanceName=name if saved else "", **EXTERNAL)
    plugin._settings.globals = {("appearance", "name"): name}
    with pytest.raises(ValueError, match="191"):
        plugin._resolveInstanceName()
    assert plugin._settings.values["instanceName"] == (name if saved else "")


def test_copy_resumes_after_settings_save_without_recopying(tmp_path, server):
    old = make_local_data(tmp_path)
    plugin = make_plugin(tmp_path, databaseCopyOnStart=True, **EXTERNAL)
    manager = plugin.databaseManager = external_manager(tmp_path, server)
    manager.initialize()
    plate = tmp_path / "data-id-k9" / "buildplate.json"
    plate.write_text(json.dumps({"lastDetected": {"partId": old["part"]}}))

    def interrupt(path, data):
        if path == str(plate):
            raise OSError("interrupted")
        MaintenanceManagerProPlusPlugin._writeCopyFile(path, data)

    with mock.patch.object(plugin, "_writeCopyFile", side_effect=interrupt):
        plugin._copyLocalDataIfAsked()
    assert not plugin._databaseCopyResult["success"]
    assert not plugin._settings.values["databaseCopyOnStart"]
    restarted = make_plugin(tmp_path, **plugin._settings.values)
    restarted.databaseManager = manager
    with mock.patch.object(manager, "copyFromLocal") as copy:
        restarted._copyLocalDataIfAsked()
        copy.assert_not_called()
    assert restarted._databaseCopyResult["success"]
    assert (
        json.loads(plate.read_text())["lastDetected"]["partId"]
        == manager.loadParts()[0]["id"]
    )
    assert not (plate.parent / "database-copy.json").exists()


def test_only_failed_service_loads_retry_after_backoff(tmp_path):
    plugin = make_plugin(tmp_path)
    for name in (*plugin._pendingLoads, "setupService"):
        setattr(plugin, name, mock.Mock())
    plugin.maintenanceModeService.state.return_value = {
        "active": False,
        "since": None,
        "user": None,
    }
    plugin.push_parts = plugin.push_tasks = plugin.push_guides = mock.Mock()
    plugin.trackingService.reloadFromDatabase.side_effect = [False, True]
    plugin.taskService.initialize.side_effect = [None, True]
    plugin.guideService.initialize.side_effect = [RuntimeError(), True]
    plugin._reloadFromDatabase()
    plugin._retryServiceLoads()
    assert plugin.taskService.initialize.call_count == 1
    plugin._retryAt = 0
    plugin._retryServiceLoads()
    plugin._reloadFromDatabase()
    assert plugin.trackingService.reloadFromDatabase.call_count == 2
    assert plugin.guideService.initialize.call_count == 2
    assert plugin.taskService.initialize.call_count == 2
    assert plugin.partService.initialize.call_count == 1
