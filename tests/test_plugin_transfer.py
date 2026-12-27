"""The plugin's side of export and import: whole databases, CSV files and the routes."""

import json
import os
import re
import sqlite3
from contextlib import closing
from unittest import mock

import flask
import pytest
from peewee import OperationalError
from werkzeug.exceptions import HTTPException

import octoprint_MaintenanceManagerProPlus as plugin_module
from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin
from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    DATABASE_FILE_NAME,
    DatabaseManager,
    DatabaseRefused,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.services import (
    TrackingService as tracking_module,
)
from octoprint_MaintenanceManagerProPlus.utils import csvdata, dbcopy
from tests.test_database_external import FakeServer
from tests.test_database_import import checkReferences, fill
from tests.test_database_manager import VALUES, open_manager
from tests.test_dbdump import dump_file
from tests.test_plugin import call, export
from tests.test_plugin_database import (
    EXTERNAL,
    add_data,
    data_in_memory,
    permissions,
    start_plugin,
)

IMPORTED = {"tasks": 2, "parts": 1, "history": 1}


@pytest.fixture
def uploaded(tmp_path):
    """The database file of a printer K9 that shares it with a P1."""
    folder = tmp_path / "source"
    folder.mkdir()
    fill(open_manager(folder, "P1"))
    fill(open_manager(folder, "K9"), offset=2)
    return folder / DATABASE_FILE_NAME


@pytest.fixture
def server(tmp_path):
    return FakeServer(str(tmp_path / "external.db"))


# After the uploaded file: the models are bound to the database opened last.
@pytest.fixture
def local(tmp_path, uploaded, server, monkeypatch):
    """A plugin on the local database, with data of its own."""
    plugin = start_plugin(tmp_path, server, monkeypatch, enabledCounters=["door"])
    add_data(plugin)
    return plugin


@pytest.fixture
def external(tmp_path, uploaded, server, monkeypatch):
    """The same on an external database."""
    plugin = start_plugin(tmp_path, server, monkeypatch, **EXTERNAL)
    add_data(plugin)
    return plugin


def dumped(tmp_path, source):
    path = tmp_path / "upload.sql"
    path.write_bytes(dump_file(source).encode("utf-8"))
    return str(path)


def sent(plugin):
    """What the browsers got last, by key."""
    messages = {}
    for message in plugin._plugin_manager.send_plugin_message.call_args_list:
        messages.update(message[0][1])
    return messages


# ~~ whole databases


def test_a_database_file_is_in_use_at_once(local, uploaded):
    local.maintenanceModeService.set(True)
    local._settings.values["disabledCounters"] = ["filter:1", "fan:part"]
    local._databaseCopyResult = {"success": True}
    local._plugin_manager.send_plugin_message.reset_mock()

    assert local.importDatabaseFile(str(uploaded)) == IMPORTED

    counts, axisX = data_in_memory(local)
    # Two guides of the file are fillers.
    assert counts == [1, 1, 3, 2]
    assert axisX == VALUES["axisX"]
    # Neither the counters in memory nor a restart change what was imported.
    local.trackingService.addTravel(1, 0, 0)
    local.trackingService.save()
    checkReferences(local.databaseManager)
    assert local.databaseManager.loadCounters()["axisX"] == VALUES["axisX"] + 1
    # The switch belonged to another air filter.
    assert local._settings.values["disabledCounters"] == ["fan:part"]
    assert local._settings.values["enabledCounters"] == ["door"]
    assert local.maintenanceModeActive() is True
    messages = sent(local)
    assert [task["name"] for task in messages["tasks"]] == ["Nozzle", "Filter"]
    assert [part["name"] for part in messages["parts"]] == ["Nozzle 0.4"]
    assert len(messages["guides"]) == 3
    assert messages["database"]["copyResult"] is None
    assert messages["dataDeleted"] is True


def test_the_own_file_brings_the_switches_and_the_plate_back(local, tmp_path):
    (part,), (airFilter,) = (
        [row["id"] for row in found] for found in (local.partInfo(), local.filterInfo())
    )
    # Rows of another instance in the same file take the next numbers.
    local.databaseManager.instanceName = "U1"
    fill(local.databaseManager)
    local.databaseManager.instanceName = "K9"
    copy = tmp_path / "copy.db"
    local.databaseManager.exportFile(str(copy))
    local._settings.values["disabledCounters"] = ["filter:%s" % airFilter]
    plate = {"partId": part, "expected": {"id": part, "name": "Plate"}, "installed": []}
    local.buildPlateService._state = {"lastDetected": {"partId": part}, "mismatch": plate}

    local.importDatabaseFile(str(copy))

    (newPart,), (newFilter,) = (
        [row["id"] for row in found] for found in (local.partInfo(), local.filterInfo())
    )
    assert newPart != part and newFilter != airFilter
    assert local._settings.values["disabledCounters"] == ["filter:%s" % newFilter]
    # An open settings dialog would save its old switches otherwise.
    assert sent(local)["disabledFilters"] == ["filter:%s" % newFilter]
    state = local.buildPlateService.payload()
    assert state["lastDetected"]["partId"] == newPart
    assert state["mismatch"]["expected"]["id"] == newPart
    folder = local.get_plugin_data_folder()
    with open(os.path.join(folder, "buildplate.json"), encoding="utf-8") as source:
        assert json.load(source)["lastDetected"]["partId"] == newPart


def test_a_dump_is_in_use_at_once(external, tmp_path, uploaded):
    assert external.importDatabaseDump(dumped(tmp_path, uploaded)) == IMPORTED

    external.trackingService.save()
    checkReferences(external.databaseManager)
    assert data_in_memory(external) == ([1, 1, 3, 2], VALUES["axisX"])
    assert sent(external)["dataDeleted"] is True


def test_no_import_during_a_print(local, uploaded):
    local.trackingService.startTracking("a.gcode")

    with pytest.raises(tracking_module.PrintRunning):
        local.importDatabaseFile(str(uploaded))

    assert local.trackingService.currentTrackingState == "tracking"
    assert data_in_memory(local) == ([1, 1, 1, 1], 10)
    assert len(local.databaseManager.loadTasks()) == 1


def test_an_import_that_breaks_off_goes_on_with_the_stored_data(
    local, uploaded, monkeypatch
):
    local._settings.values["disabledCounters"] = ["filter:1"]
    copyInstance = dbcopy.copyInstance

    def breakOff(*args, **kwargs):
        copyInstance(*args, **kwargs)
        raise OperationalError("disk I/O error")

    # What was counted since the last save is not lost either.
    local.trackingService.addTravel(5, 0, 0)
    with monkeypatch.context() as patch:
        patch.setattr(dbcopy, "copyInstance", breakOff)
        with pytest.raises(OperationalError):
            local.importDatabaseFile(str(uploaded))

    assert data_in_memory(local) == ([1, 1, 1, 1], 15)
    assert local.databaseManager.loadCounters()["axisX"] == 15
    assert [task["name"] for task in local.databaseManager.loadTasks()] == ["Clean"]
    assert local._settings.values["disabledCounters"] == ["filter:1"]
    assert not local._pendingLoads


def test_the_stored_data_count_when_the_end_of_an_import_is_unknown(
    local, uploaded, monkeypatch
):
    replace = DatabaseManager._replaceOwnRows

    def loseAnswer(self, *args):
        replace(self, *args)
        raise OperationalError("Lost connection during query")

    monkeypatch.setattr(DatabaseManager, "_replaceOwnRows", loseAnswer)

    with pytest.raises(OperationalError):
        local.importDatabaseFile(str(uploaded))

    assert data_in_memory(local) == ([1, 1, 3, 2], VALUES["axisX"])
    local.trackingService.save()
    checkReferences(local.databaseManager)


def test_counters_that_could_not_be_saved_stay_when_an_import_breaks_off(
    local, uploaded, monkeypatch
):
    local.trackingService.addTravel(5, 0, 0)
    with monkeypatch.context() as patch:
        patch.setattr(DatabaseManager, "saveCounters", mock.Mock(side_effect=OSError))
        patch.setattr(dbcopy, "copyInstance", mock.Mock(side_effect=OSError))
        with pytest.raises(OSError):
            local.importDatabaseFile(str(uploaded))

    assert data_in_memory(local) == ([1, 1, 1, 1], 15)


def test_a_refused_file_leaves_everything_alone(local, tmp_path):
    path = tmp_path / "upload.db"
    path.write_text("no database", encoding="utf-8")
    local._plugin_manager.send_plugin_message.reset_mock()

    with pytest.raises(DatabaseRefused):
        local.importDatabaseFile(str(path))

    assert data_in_memory(local) == ([1, 1, 1, 1], 10)
    assert sent(local) == {}


def test_what_cannot_be_loaded_after_an_import_is_tried_again(
    local, uploaded, monkeypatch
):
    with monkeypatch.context() as patch:
        for name in ("loadParts", "loadCounters"):
            patch.setattr(DatabaseManager, name, mock.Mock(side_effect=OSError))
        assert local.importDatabaseFile(str(uploaded)) == IMPORTED
    assert local.trackingService.readOnly

    local._retryAt = 0
    local._retryServiceLoads()

    assert data_in_memory(local) == ([1, 1, 3, 2], VALUES["axisX"])
    local.trackingService.save()
    checkReferences(local.databaseManager)


def test_an_import_goes_on_although_the_settings_cannot_be_saved(local, uploaded):
    local._settings.save = mock.Mock(side_effect=OSError("No space left on device"))

    assert local.importDatabaseFile(str(uploaded)) == IMPORTED

    assert data_in_memory(local)[0] == [1, 1, 3, 2]


def test_nobody_changes_a_task_or_part_during_an_import(local, uploaded, monkeypatch):
    held = []
    replace = DatabaseManager._replaceOwnRows

    def check(self, *args):
        for service in (local.taskService, local.partService):
            held.append(service.writeLock._is_owned())
        return replace(self, *args)

    monkeypatch.setattr(DatabaseManager, "_replaceOwnRows", check)
    local.importDatabaseFile(str(uploaded))

    assert held == [True, True]
    assert not local.taskService.writeLock._is_owned()


# ~~ routes

DATE = r"\d{8}-\d{4}"
PRINT_STATES = ("printing", "paused", "pausing", "resuming", "cancelling", "finishing")
IMPORT_ROUTES = {
    "/import/backup": "backupForImport",
    "/import/csv": "importCsv",
    "/import/database": "importDatabase",
    "/import/dump": "importDump",
}
TASKS_CSV = "Task Name,Interval [days]\nOil the rods,30\nClean the bed,\n"


def idle(plugin):
    """The printer of a started plugin rests; uploads arrive as OctoPrint sends them."""
    for state in PRINT_STATES:
        getattr(plugin._printer, "is_" + state).return_value = False
    plugin._settings.globals[("server", "uploads", "pathSuffix")] = "path"
    return plugin


def post(plugin, route, path=None, **fields):
    """Posts a file to an import route, as it is there after OctoPrint has stored it."""
    if path is not None:
        fields["file.path"] = str(path)
    app = flask.Flask(__name__)
    with app.test_request_context("/", method="POST", data=fields):
        try:
            return app.make_response(getattr(plugin, IMPORT_ROUTES[route])())
        except HTTPException as error:
            return flask.Response(status=error.code)


def csv_file(tmp_path, text):
    path = tmp_path / "upload.csv"
    path.write_text(text, encoding="utf-8")
    return path


def file_name(response):
    disposition = response.headers["Content-Disposition"]
    return re.fullmatch(r'attachment; filename="([^"]+)"', disposition)[1]


def axis_x(response, tmp_path):
    """The travel of K9 in a downloaded database file."""
    path = tmp_path / "downloaded.db"
    path.write_bytes(response.get_data())
    with closing(sqlite3.connect(path)) as database:
        query = "SELECT axisX FROM mmpp_countersmodel WHERE instanceName = 'K9'"
        return database.execute(query).fetchone()[0]


@pytest.mark.parametrize("kind", ["tasks", "parts", "history"])
def test_each_kind_is_exported_under_its_name(local, monkeypatch, kind):
    permissions(monkeypatch, admin=False)

    response = call(local, "exportCsv", kind=kind)

    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert response.headers["Cache-Control"] == "no-store"
    name = "MaintenanceManagerProPlus-%s-K9-%s.csv" % (kind, DATE)
    assert re.fullmatch(name, file_name(response))
    text = response.get_data().decode("utf-8")
    assert text == local.transferService.exportCsv(kind)
    assert not text.startswith("\ufeff")


@pytest.mark.parametrize(
    "instance, part",
    [("  Drucker – Büro / 1 ", "-Drucker-B-ro-1"), ("U1_x-y", "-U1_x-y"), ("ä", "")],
)
def test_the_instance_name_in_a_file_name(local, monkeypatch, instance, part):
    permissions(monkeypatch)
    local._instanceName = instance

    for response, content in (
        (call(local, "exportCsv", kind="parts"), "parts"),
        (export(local, "pdf"), "history-report"),
    ):
        pattern = r"MaintenanceManagerProPlus-%s%s-%s\.\w+" % (content, part, DATE)
        assert re.fullmatch(pattern, file_name(response))


@pytest.mark.parametrize("kind", ["tasks", "parts", "history"])
def test_each_kind_has_an_example(local, monkeypatch, kind):
    permissions(monkeypatch, admin=False)

    response = call(local, "exportCsvExample", kind=kind)

    assert file_name(response) == "MaintenanceManagerProPlus-%s-example.csv" % kind
    assert response.mimetype == "text/csv"
    assert response.get_data(as_text=True) == csvdata.exampleCsv(kind)


def test_there_is_no_other_kind_to_export(local, monkeypatch):
    permissions(monkeypatch)

    assert call(local, "exportCsv", kind="guides").status_code == 404
    assert call(local, "exportCsvExample", kind="guides").status_code == 404


def test_exports_need_the_settings_permission(local, monkeypatch):
    permissions(monkeypatch, settings=False, admin=False)
    for handler, values in (
        ("exportCsv", {"kind": "tasks"}),
        ("exportCsvExample", {"kind": "tasks"}),
        ("exportDatabase", {}),
        ("getImportBackup", {"name": "x"}),
    ):
        assert call(local, handler, **values).status_code == 403

    # The file holds the data of every instance in it.
    permissions(monkeypatch, admin=False)
    assert call(local, "exportDatabase").status_code == 403


def test_nothing_is_exported_before_it_is_loaded(local, monkeypatch):
    permissions(monkeypatch)
    local.taskService.loaded = False
    with pytest.raises(DatabaseUnavailable):
        call(local, "exportCsv", kind="tasks")

    local.taskService.loaded = True
    local.trackingService._readOnly = True
    assert call(local, "exportCsv", kind="tasks").status_code == 409


def test_the_local_database_is_exported_as_a_file(local, tmp_path, monkeypatch):
    permissions(monkeypatch)

    response = call(local, "exportDatabase")

    assert re.fullmatch(
        r"MaintenanceManagerProPlus-database-%s\.db" % DATE, file_name(response)
    )
    # With what was counted since the last save.
    assert axis_x(response, tmp_path) == 10


def test_the_dump_is_named_like_the_other_files(external, monkeypatch):
    permissions(monkeypatch)
    monkeypatch.setattr(DatabaseManager, "dump", lambda self: "-- dump\n")

    response = call(external, "dumpDatabase")

    assert re.fullmatch(
        r"MaintenanceManagerProPlus-sql-dump-%s\.sql" % DATE, file_name(response)
    )
    assert response.headers["Content-Type"] == "application/sql; charset=utf-8"
    assert response.get_data() == b"-- dump\n"


def test_the_external_database_is_no_file(external, monkeypatch):
    permissions(monkeypatch)

    response = call(external, "exportDatabase")

    assert response.status_code == 400
    assert response.get_json()["errors"] == [
        "Only the local database is exported as a file"
    ]


def test_the_backup_of_the_local_database_is_downloaded(local, tmp_path, monkeypatch):
    idle(local)
    permissions(monkeypatch, admin=False)

    answer = post(local, "/import/backup").get_json()

    assert answer["downloadable"] is True
    name = answer["fileName"]
    assert re.fullmatch(
        r"MaintenanceManagerProPlus-backup-before-import-%s\.db" % DATE, name
    )
    response = call(local, "getImportBackup", name=name)
    assert file_name(response) == name
    with open(os.path.join(local.get_plugin_data_folder(), name), "rb") as source:
        assert response.get_data() == source.read()
    # With what was counted since the last save.
    assert axis_x(response, tmp_path) == 10


def test_the_backup_of_the_external_database_is_for_administrators(external, monkeypatch):
    idle(external)
    # A dump is for MySQL only; the stand-in is SQLite.
    monkeypatch.setattr(DatabaseManager, "dump", lambda self: "-- dump\n")
    permissions(monkeypatch, admin=False)

    answer = post(external, "/import/backup").get_json()

    assert answer["downloadable"] is False
    name = answer["fileName"]
    assert name.endswith(".sql")
    assert call(external, "getImportBackup", name=name).status_code == 403

    permissions(monkeypatch)
    assert call(external, "getImportBackup", name=name).get_data() == b"-- dump\n"
    assert post(external, "/import/backup").get_json()["downloadable"] is True


@pytest.mark.parametrize(
    "name", ["../config.yaml", DATABASE_FILE_NAME, "buildplate.json", ""]
)
def test_no_other_file_is_served(local, monkeypatch, name):
    permissions(monkeypatch)

    assert call(local, "getImportBackup", name=name).status_code == 404


def test_a_backup_that_fails_is_told_without_details(local, monkeypatch):
    idle(local)
    local._logger = mock.Mock()
    permissions(monkeypatch)
    failure = mock.Mock(side_effect=OSError("/secret/path"))
    monkeypatch.setattr(DatabaseManager, "backupBeforeImport", failure)

    response = post(local, "/import/backup")

    assert response.status_code == 500
    assert response.get_json()["errors"] == [
        "The backup failed, nothing was imported. See octoprint.log for details."
    ]
    local._logger.exception.assert_called_once()


def test_a_csv_file_is_added(local, tmp_path, monkeypatch):
    idle(local)
    permissions(monkeypatch, admin=False)
    path = csv_file(tmp_path, "Task Name,Interval [days],Guides\nOil,30,Unknown\n")
    local._plugin_manager.send_plugin_message.reset_mock()

    response = post(local, "/import/csv", path, kind="tasks", mode="append")

    assert response.status_code == 200
    answer = response.get_json()
    assert (answer["imported"], answer["skipped"]) == (1, 0)
    assert len(answer["warnings"]) == 1
    # The other browsers follow, as after a task added by hand.
    assert [task["name"] for task in sent(local)["tasks"]] == ["Clean", "Oil"]


def test_replacing_is_for_administrators(local, tmp_path, monkeypatch):
    idle(local)
    path = csv_file(tmp_path, "Part Name\nBelt\n")
    permissions(monkeypatch, admin=False)
    response = post(local, "/import/csv", path, kind="parts", mode="replace")
    assert response.status_code == 403
    assert [part["name"] for part in local.partInfo()] == ["Nozzle"]

    permissions(monkeypatch)
    response = post(local, "/import/csv", path, kind="parts", mode="replace")
    assert response.get_json() == {"imported": 1, "skipped": 0, "warnings": []}
    assert [part["name"] for part in sent(local)["parts"]] == ["Belt"]


def test_entries_there_already_are_counted(local, tmp_path, monkeypatch):
    idle(local)
    permissions(monkeypatch)
    path = csv_file(tmp_path, "Date,Task\n2026-01-02 10:00:00,Clean\n")

    first, second = (
        post(local, "/import/csv", path, kind="history", mode="append").get_json()
        for _ in range(2)
    )

    assert (first["imported"], first["skipped"]) == (1, 0)
    assert (second["imported"], second["skipped"]) == (0, 1)


def test_every_wrong_row_is_told(local, tmp_path, monkeypatch):
    idle(local)
    permissions(monkeypatch)

    response = post(
        local,
        "/import/csv",
        csv_file(tmp_path, TASKS_CSV + ",7\n"),
        kind="tasks",
        mode="append",
    )

    assert response.status_code == 400
    summary, *errors = response.get_json()["errors"]
    assert summary == "The file was not imported. Correct it and try again."
    assert [error.split("]")[0] for error in errors] == ["[3", "[4"]
    assert len(local.taskService.states()) == 1


def test_parts_that_tasks_count_on_are_not_replaced(local, tmp_path, monkeypatch):
    idle(local)
    permissions(monkeypatch)
    part = local.partInfo()[0]["id"]
    local.partService.install(part, {"place": "tool0"})
    local.taskService.create(
        {"name": "Swap", "counter": "part:%s:printTime" % part, "interval": 3600}
    )

    response = post(
        local,
        "/import/csv",
        csv_file(tmp_path, "Part Name\nBelt\n"),
        kind="parts",
        mode="replace",
    )

    assert response.status_code == 409
    assert "Swap" in response.get_json()["errors"][0]


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "guides", "mode": "append"},
        {"kind": "tasks", "mode": "merge"},
        {"kind": "tasks"},
        {"mode": "append"},
    ],
)
def test_a_csv_import_needs_a_kind_and_a_mode(local, tmp_path, monkeypatch, fields):
    idle(local)
    permissions(monkeypatch)

    response = post(local, "/import/csv", csv_file(tmp_path, TASKS_CSV), **fields)

    assert response.status_code == 400
    assert len(response.get_json()["errors"]) == 1


@pytest.mark.parametrize("route", ["/import/csv", "/import/database", "/import/dump"])
def test_an_import_needs_a_file(local, monkeypatch, route):
    idle(local)
    permissions(monkeypatch)

    response = post(local, route, kind="tasks", mode="append")

    assert response.status_code == 400
    assert response.get_json()["errors"] == ["No file was sent"]


@pytest.mark.parametrize("route", ["/import/csv", "/import/database", "/import/dump"])
def test_only_an_upload_is_read(local, monkeypatch, route):
    # OctoPrint stores uploads in the temp folder; any other path came from the request.
    idle(local)
    permissions(monkeypatch)

    response = post(local, route, __file__, kind="tasks", mode="append")

    assert response.status_code == 400
    assert response.get_json()["errors"] == ["No file was sent"]


def test_a_database_file_is_imported(local, uploaded, monkeypatch):
    idle(local)
    permissions(monkeypatch)

    response = post(local, "/import/database", uploaded)

    assert response.get_json() == IMPORTED
    assert data_in_memory(local) == ([1, 1, 3, 2], VALUES["axisX"])


def test_a_dump_is_imported(external, tmp_path, uploaded, monkeypatch):
    idle(external)
    permissions(monkeypatch)

    response = post(external, "/import/dump", dumped(tmp_path, uploaded))

    assert response.get_json() == IMPORTED
    checkReferences(external.databaseManager)


def test_a_file_that_does_not_fit_is_refused(local, tmp_path, uploaded, monkeypatch):
    idle(local)
    permissions(monkeypatch)
    for route, path, message in (
        ("/import/database", csv_file(tmp_path, TASKS_CSV), "is no database"),
        ("/import/dump", dumped(tmp_path, uploaded), "external database only"),
    ):
        response = post(local, route, path)
        assert response.status_code == 400
        (error,) = response.get_json()["errors"]
        assert message in error
        assert str(tmp_path) not in error


@pytest.mark.parametrize("route", IMPORT_ROUTES)
@pytest.mark.parametrize("state", PRINT_STATES)
def test_no_route_imports_during_a_print(local, uploaded, monkeypatch, route, state):
    idle(local)
    permissions(monkeypatch)
    getattr(local._printer, "is_" + state).return_value = True

    response = post(local, route, uploaded, kind="tasks", mode="append")

    assert response.status_code == 409
    assert response.get_json()["errors"] == [
        "Import is not possible while the printer is printing or paused."
    ]
    assert data_in_memory(local) == ([1, 1, 1, 1], 10)


def test_a_print_that_waits_for_its_options_counts_as_one(local, uploaded, monkeypatch):
    idle(local)
    permissions(monkeypatch)
    local.trackingService.startTracking("a.gcode")

    response = post(local, "/import/database", uploaded)

    assert response.status_code == 409
    assert data_in_memory(local) == ([1, 1, 1, 1], 10)


@pytest.mark.parametrize("route", IMPORT_ROUTES)
def test_only_administrators_replace_the_database(local, uploaded, monkeypatch, route):
    idle(local)
    permissions(monkeypatch, settings=False, admin=False)
    fields = {"kind": "tasks", "mode": "append"}
    assert post(local, route, uploaded, **fields).status_code == 403

    if route in ("/import/database", "/import/dump"):
        permissions(monkeypatch, admin=False)
        assert post(local, route, uploaded, **fields).status_code == 403


@pytest.mark.parametrize("route", IMPORT_ROUTES)
def test_an_error_nobody_expected_stays_in_the_log(local, uploaded, monkeypatch, route):
    idle(local)
    permissions(monkeypatch)
    local._logger = mock.Mock()
    failure = mock.Mock(side_effect=OperationalError("no such table: secret"))
    for name in ("importFile", "importDump", "backupBeforeImport"):
        monkeypatch.setattr(DatabaseManager, name, failure)
    local.transferService.importCsv = failure

    response = post(local, route, uploaded, kind="tasks", mode="append")

    assert response.status_code == 500
    assert "secret" not in response.get_data(as_text=True)
    local._logger.exception.assert_called_once()


def test_an_unusable_database_keeps_its_answer(local, uploaded, monkeypatch):
    idle(local)
    permissions(monkeypatch)
    failure = mock.Mock(side_effect=DatabaseUnavailable("newer"))
    monkeypatch.setattr(DatabaseManager, "importFile", failure)

    with pytest.raises(DatabaseUnavailable):
        post(local, "/import/database", uploaded)


def test_the_own_rows_are_counted_before_a_replace(local, monkeypatch):
    permissions(monkeypatch)

    assert call(local, "getDatabase").get_json()["own"] == {
        "tasks": 1,
        "parts": 1,
        "history": 0,
    }

    failure = mock.Mock(side_effect=DatabaseUnavailable("newer"))
    monkeypatch.setattr(DatabaseManager, "ownCounts", failure)
    assert call(local, "getDatabase").get_json()["own"] is None


def test_each_import_route_takes_large_files():
    plugin_module.__plugin_load__()
    hook = plugin_module.__plugin_hooks__["octoprint.server.http.bodysize"]

    assert hook([]) == [("POST", route, 100 * 1024 * 1024) for route in IMPORT_ROUTES]
    app = flask.Flask(__name__)
    plugin = plugin_module.__plugin_implementation__
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._basefolder = os.path.dirname(plugin_module.__file__)
    app.register_blueprint(plugin.get_blueprint())
    routes = app.url_map.bind("localhost")
    for route, handler in IMPORT_ROUTES.items():
        endpoint, _ = routes.match(route, method="POST")
        assert endpoint == "MaintenanceManagerProPlus." + handler
    # No kind of CSV file.
    endpoint, _ = routes.match("/export/database", method="GET")
    assert endpoint == "MaintenanceManagerProPlus.exportDatabase"


def test_the_templates_get_the_columns_of_the_files():
    columns = MaintenanceManagerProPlusPlugin.get_template_vars(
        mock.Mock(_plugin_version="1.0")
    )["csvColumns"]

    assert columns == csvdata.columnLists()
    for kind in csvdata.KINDS:
        header = csvdata.exampleCsv(kind).splitlines()[0]
        assert header == ",".join('"%s"' % column["label"] for column in columns[kind])
