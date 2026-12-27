"""The external database on a real MySQL or MariaDB server.

Skipped unless MMPP_TEST_MYSQL names an empty test database, for example
mysql://user:password@127.0.0.1:3307/mmpp_test. The plugin's tables in it are dropped.
"""

import os
from types import SimpleNamespace
from unittest import mock
from urllib.parse import unquote, urlparse

import pytest
from peewee import OperationalError

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    MODELS,
    STATUS_NAME_IN_USE,
    STATUS_OK,
    STATUS_UPGRADE_NEEDED,
    DatabaseManager,
    DatabaseUnavailable,
    SchemeLocked,
)
from octoprint_MaintenanceManagerProPlus.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_MaintenanceManagerProPlus.utils import dbbackend, dbcopy
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DatabaseSettings
from tests.test_database_external import (
    delete_rows,
    make_external_data,
    make_local_data,
)
from tests.test_database_import import TABLES, checkReferences, fill
from tests.test_database_manager import PART, TASK, VALUES
from tests.test_plugin import call
from tests.test_plugin_database import data_in_memory, permissions, start_plugin
from tests.test_plugin_transfer import IMPORTED, idle, post

URL = os.environ.get("MMPP_TEST_MYSQL")

pytestmark = pytest.mark.skipif(not URL, reason="MMPP_TEST_MYSQL is not set")


def server_settings():
    url = urlparse(URL)
    return DatabaseSettings(
        True,
        url.hostname,
        url.port or 3306,
        url.path.lstrip("/"),
        unquote(url.username or ""),
        unquote(url.password or ""),
    )


@pytest.fixture
def settings():
    settings = server_settings()
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        for model in MODELS:
            database.execute_sql("DROP TABLE IF EXISTS `%s`" % model._meta.table_name)
    database.close()
    return settings


def manager(tmp_path, settings, name="K9", instanceId="id-k9"):
    folder = tmp_path / ("data-" + instanceId)
    folder.mkdir(exist_ok=True)
    result = DatabaseManager(
        str(folder), name, settings=settings, instanceId=instanceId, host=instanceId
    )
    result.initialize()
    return result


def column_types(settings, table):
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        rows = database.execute_sql(
            "SELECT COLUMN_NAME, COLUMN_TYPE FROM information_schema.COLUMNS"
            " WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (settings.name, table),
        ).fetchall()
    database.close()
    return dict(rows)


def test_the_tables_get_precise_columns(tmp_path, settings):
    k9 = manager(tmp_path, settings)

    assert k9.status == STATUS_OK
    counters = column_types(settings, "mmpp_countersmodel")
    assert counters["axisX"] == "double"
    assert counters["updated"] == "datetime(6)"
    assert column_types(settings, "mmpp_maintenancetaskmodel")["notesHtml"] == "longtext"
    k9.close()


def test_counters_round_trip_exactly_and_an_unchanged_save_works(tmp_path, settings):
    k9 = manager(tmp_path, settings)
    values = {**VALUES, "axisX": 123456789.123456}
    k9.saveCounters(values)
    # Same values again: MySQL reports matched, not changed rows.
    k9.saveCounters(values)

    loaded = k9.loadCounters()
    assert loaded["axisX"] == 123456789.123456
    assert loaded["trackingStarted"] == VALUES["trackingStarted"]
    task = k9.createTask(TASK)
    assert k9.updateTask(task["id"], {"name": TASK["name"]}) is not None
    k9.close()


def test_long_notes_with_any_character_are_kept(tmp_path, settings):
    k9 = manager(tmp_path, settings)
    notes = "Düse ✓ 🛠 " * 8000

    task = k9.createTask({**TASK, "notes": notes, "notesHtml": notes})

    assert k9.loadTasks()[0]["notes"] == notes
    assert task["id"] == 1
    k9.close()


def test_names_differing_in_case_only_are_one_name(tmp_path, settings):
    first = manager(tmp_path, settings)
    second = manager(tmp_path, settings, name="k9", instanceId="id-other")

    assert second.status == STATUS_NAME_IN_USE
    assert second.testConnection(settings)["nameInUse"] is True
    assert first.testConnection(settings, "k9")["nameInUse"] is False
    first.close()
    assert second.testConnection(settings)["nameInUse"] is False
    second.close()


def test_an_older_scheme_is_upgraded_by_hand_under_a_lock(tmp_path, settings):
    first = manager(tmp_path, settings)
    first.close()
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        PluginMetaDataModel.update(value=str(CURRENT_DATABASE_SCHEME_VERSION - 1)).bind(
            database
        ).execute()
    k9 = manager(tmp_path, settings)
    assert k9.status == STATUS_UPGRADE_NEEDED

    # Another instance holding the lock makes the upgrade wait for it.
    with database.connection_context():
        name = "mmpp_scheme.%s" % settings.name
        database.execute_sql("SELECT GET_LOCK(%s, 0)", (name,))
        with pytest.raises(SchemeLocked):
            k9.upgradeExternalScheme()
        database.execute_sql("SELECT RELEASE_LOCK(%s)", (name,))
    database.close()

    assert k9.upgradeExternalScheme() == (
        CURRENT_DATABASE_SCHEME_VERSION - 1,
        CURRENT_DATABASE_SCHEME_VERSION,
    )
    assert k9.status == STATUS_OK
    # The database was saved before it was changed.
    with open(k9.lastUpgradeBackup, encoding="utf-8") as backup:
        assert (
            "-- schemeVersion: %s" % (CURRENT_DATABASE_SCHEME_VERSION - 1)
            in backup.read()
        )
    k9.close()


def test_the_local_data_is_copied_into_the_server(tmp_path, settings):
    make_local_data(tmp_path)
    k9 = manager(tmp_path, settings)

    maps, counts = k9.copyFromLocal()

    assert counts["mmpp_maintenancetaskmodel"] == 2
    assert len(k9.loadTasks()) == 2
    assert k9.loadLog()[0]["note"] == "swapped"
    k9.close()


def test_deleting_takes_the_data_of_the_own_name_only(tmp_path, settings):
    k9 = manager(tmp_path, settings)
    u1 = manager(tmp_path, settings, name="U1", instanceId="id-u1")
    make_external_data(k9)
    make_external_data(u1)
    before = u1.externalSummary()
    assert all(before["rows"].values())
    # The server takes this for the name K9, which is running.
    alike = manager(tmp_path, settings, name="k9", instanceId="id-other")
    with pytest.raises(DatabaseUnavailable):
        delete_rows(alike, settings)
    assert k9.externalSummary() == before

    deleted, inUse = delete_rows(k9, settings)

    assert inUse
    assert deleted >= sum(before["rows"].values())

    assert not any(k9.externalSummary()["rows"].values())
    assert u1.externalSummary() == before
    for each in (k9, u1, alike):
        each.close()


def test_a_dump_holds_every_table(tmp_path, settings):
    k9 = manager(tmp_path, settings)
    k9.createTask(TASK)

    dump = k9.dump()

    assert "CREATE TABLE `mmpp_maintenancetaskmodel`" in dump
    assert "INSERT INTO `mmpp_maintenancetaskmodel`" in dump
    k9.close()


def test_the_connection_test_reads_the_server(tmp_path, settings):
    k9 = manager(tmp_path, settings)

    result = k9.testConnection(settings)

    assert result["success"]
    assert result["serverVersion"]
    assert result["scheme"] == CURRENT_DATABASE_SCHEME_VERSION
    assert "instances" not in result
    assert k9.externalSummary()["rows"]["mmpp_maintenancetaskmodel"] == 0
    k9.close()


@pytest.mark.parametrize("mode", ["", "NO_BACKSLASH_ESCAPES"])
def test_restore_preserves_text_and_session_mode(tmp_path, settings, mode):
    k9 = manager(tmp_path, settings)
    notes = "printer's \\path\0尾"
    k9.createTask({**TASK, "notes": notes})
    dump = k9.dump()
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        database.execute_sql("SET SESSION sql_mode = %s", (mode,))
        for statement in dump.split(";\n"):
            if statement.strip():
                database.execute_sql(statement)
        assert database.execute_sql("SELECT @@SESSION.sql_mode").fetchone()[0] == mode
    assert k9.loadTasks()[0]["notes"] == notes
    k9.close()


def test_dump_reads_task_and_log_in_one_snapshot(tmp_path, settings, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from tests.test_database_manager import entry

    k9 = manager(tmp_path, settings)
    task = k9.createTask(TASK)
    lines = dbbackend.dumpLines

    def concurrent_dump(*args):
        for line in lines(*args):
            yield line
            if line.startswith("INSERT INTO `mmpp_maintenancetaskmodel`"):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(
                        k9.markTaskDone, task["id"], {}, entry("during dump"), {}
                    ).result()

    monkeypatch.setattr(dbbackend, "dumpLines", concurrent_dump)
    dump = k9.dump()
    assert k9.loadLog()[0]["note"] == "during dump"
    assert "during dump" not in dump
    k9.close()


def test_an_upgrade_adds_the_part_quantity(tmp_path, settings):
    first = manager(tmp_path, settings)
    first.createPart(PART)
    first.close()
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        database.execute_sql("ALTER TABLE `mmpp_partmodel` DROP COLUMN `quantity`")
        PluginMetaDataModel.update(value="20").bind(database).execute()
    database.close()
    k9 = manager(tmp_path, settings)
    assert k9.status == STATUS_UPGRADE_NEEDED

    k9.upgradeExternalScheme()

    assert k9.loadParts()[0]["quantity"] == 1
    assert k9.createPart({**PART, "quantity": 5})["quantity"] == 5
    k9.close()


def test_an_upgrade_adds_the_power_on_time(tmp_path, settings):
    first = manager(tmp_path, settings)
    first.saveCounters(VALUES)
    first.close()
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        database.execute_sql("ALTER TABLE `mmpp_countersmodel` DROP COLUMN `powerOnTime`")
        PluginMetaDataModel.update(value="21").bind(database).execute()
    database.close()
    k9 = manager(tmp_path, settings)
    assert k9.status == STATUS_UPGRADE_NEEDED

    k9.upgradeExternalScheme()

    assert k9.loadCounters() == {**VALUES, "powerOnTime": 0}
    k9.saveCounters({**VALUES, "powerOnTime": 7200})
    assert k9.loadCounters()["powerOnTime"] == 7200
    k9.close()


# ~~ export and import, with a second instance in the same database


def every_row(settings, name):
    """What the server has stored for an instance, table by table."""
    database = dbbackend.buildMySQL(settings, pooled=False)
    with database.connection_context():
        rows = {
            table: database.execute_sql(
                "SELECT * FROM `%s` WHERE instanceName = %%s ORDER BY databaseId" % table,
                (name,),
            ).fetchall()
            for table in TABLES
        }
    database.close()
    return rows


@pytest.fixture
def shared(tmp_path, settings, monkeypatch):
    """The plugin of a K9 that shares the database with a U1, both with data."""
    u1 = manager(tmp_path, settings, name="U1", instanceId="id-u1")
    fill(u1)
    server = SimpleNamespace(build=dbbackend.buildMySQL)
    plugin = start_plugin(
        tmp_path,
        server,
        monkeypatch,
        databaseUseExternal=True,
        databaseHost=settings.host,
        databasePort=settings.port,
        databaseName=settings.name,
        databaseUser=settings.user,
        databasePassword=settings.password,
    )
    idle(plugin)
    permissions(monkeypatch)
    assert plugin.databaseManager.status == STATUS_OK
    fill(plugin.databaseManager, offset=2)
    fill(u1)
    reload(plugin)
    yield plugin
    plugin.databaseManager.close()
    u1.close()


def reload(plugin):
    plugin._pendingLoads.update(
        dict.fromkeys(
            (
                "trackingService",
                "taskService",
                "partService",
                "guideService",
                "airFilterService",
            )
        )
    )
    plugin._reloadFromDatabase()
    assert not plugin._pendingLoads


def test_the_own_dump_comes_back(tmp_path, settings, shared):
    others = every_row(settings, "U1")
    own = every_row(settings, "K9")
    dump = tmp_path / "upload.sql"
    dump.write_bytes(call(shared, "dumpDatabase").get_data())
    # Everything of K9 goes meanwhile, and something else comes.
    for task in shared.databaseManager.loadTasks():
        shared.taskService.delete(task["id"])
    shared.partService.create({"name": "Later"})
    shared.trackingService.addTravel(500, 0, 0)

    response = post(shared, "/import/dump", dump)

    assert response.get_json() == IMPORTED
    checkReferences(shared.databaseManager)
    assert data_in_memory(shared) == ([1, 1, 3, 2], VALUES["axisX"])
    assert every_row(settings, "U1") == others
    restored = every_row(settings, "K9")
    assert {table: len(rows) for table, rows in restored.items()} == {
        table: len(rows) for table, rows in own.items()
    }
    # A restart finds the same.
    shared.trackingService.save()
    checkReferences(shared.databaseManager)


@pytest.mark.parametrize("cut", ["error", "connection"])
def test_a_dump_import_that_breaks_off_changes_nothing(
    tmp_path, settings, shared, monkeypatch, cut
):
    shared.trackingService.save()
    before = {name: every_row(settings, name) for name in ("K9", "U1")}
    dump = tmp_path / "upload.sql"
    dump.write_bytes(call(shared, "dumpDatabase").get_data())
    copyInstance = dbcopy.copyInstance

    def breakOff(source, target, *args, **kwargs):
        copyInstance(source, target, *args, **kwargs)
        assert every_row(settings, "K9") == before["K9"]
        if cut == "error":
            raise OperationalError("broken off")
        (connection,) = target.execute_sql("SELECT CONNECTION_ID()").fetchone()
        other = dbbackend.buildMySQL(settings, pooled=False)
        with other.connection_context():
            other.execute_sql("KILL %d" % connection)
        other.close()
        target.execute_sql("SELECT 1")

    with monkeypatch.context() as patch:
        patch.setattr(dbcopy, "copyInstance", breakOff)
        # Saved again afterwards, the same counters only get a new time.
        patch.setattr(DatabaseManager, "saveCounters", lambda *args: None)
        response = post(shared, "/import/dump", dump)

    assert response.status_code == 500
    assert {name: every_row(settings, name) for name in ("K9", "U1")} == before
    if shared._pendingLoads:
        shared.databaseManager.tick()
        reload(shared)
    assert data_in_memory(shared) == ([1, 1, 3, 2], VALUES["axisX"])
    checkReferences(shared.databaseManager)


@pytest.mark.parametrize("kind", ["tasks", "history", "parts"])
def test_a_csv_replace_leaves_the_other_instance_alone(tmp_path, settings, shared, kind):
    others = every_row(settings, "U1")
    if kind == "parts":
        # Refused while a task counts on one, see test_transfer_service.py.
        for task in shared.databaseManager.loadTasks():
            shared.taskService.delete(task["id"])
    text = call(shared, "exportCsv", kind=kind).get_data(as_text=True)
    path = tmp_path / "upload.csv"
    path.write_bytes(text.encode("utf-8"))

    response = post(shared, "/import/csv", path, kind=kind, mode="replace")

    assert response.get_json() == {
        "imported": IMPORTED[kind],
        "skipped": 0,
        "warnings": [],
    }
    assert every_row(settings, "U1") == others
    assert call(shared, "exportCsv", kind=kind).get_data(as_text=True) == text
    reload(shared)
    assert call(shared, "exportCsv", kind=kind).get_data(as_text=True) == text
    if kind != "parts":
        checkReferences(shared.databaseManager)


def test_a_csv_import_that_breaks_off_changes_nothing(
    tmp_path, settings, shared, monkeypatch
):
    shared.trackingService.save()
    before = {name: every_row(settings, name) for name in ("K9", "U1")}
    path = tmp_path / "upload.csv"
    path.write_text(
        call(shared, "exportCsv", kind="tasks").get_data(as_text=True), encoding="utf-8"
    )
    # The last step, after the tasks were replaced.
    failure = mock.Mock(side_effect=OSError("broken off"))
    monkeypatch.setattr(DatabaseManager, "_relinkLog", failure)

    response = post(shared, "/import/csv", path, kind="tasks", mode="replace")

    assert response.status_code == 500
    assert {name: every_row(settings, name) for name in ("K9", "U1")} == before
    assert len(shared.taskService.states()) == 2


def test_the_backup_before_an_import_restores_the_data(settings, shared):
    name = post(shared, "/import/backup").get_json()["fileName"]
    others = every_row(settings, "U1")
    shared.databaseManager.deleteTask(shared.databaseManager.loadTasks()[0]["id"])
    path = shared.databaseManager.importBackupPath(name)

    assert post(shared, "/import/dump", path).get_json() == IMPORTED

    checkReferences(shared.databaseManager)
    assert every_row(settings, "U1") == others
