"""The external database, run against a second SQLite file in place of MySQL."""

import importlib
import json
import logging
import os
import shutil
from datetime import datetime, timedelta
from unittest import mock

import pytest
from peewee import DatabaseError, OperationalError, SqliteDatabase

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    INSTANCE_TIMEOUT,
    STATUS_CONNECTING,
    STATUS_NAME_IN_USE,
    STATUS_NEWER,
    STATUS_OK,
    STATUS_UPGRADE_NEEDED,
    DatabaseManager,
    DatabaseRefused,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.models.InstanceModel import InstanceModel
from octoprint_MaintenanceManagerProPlus.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_MaintenanceManagerProPlus.utils import dbcopy
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DatabaseSettings
from tests.test_database_manager import FILTER, GUIDE, PART, TASK, VALUES, entry

# The package exports the class under the module's name, so the module comes from here.
database_module = importlib.import_module(
    "octoprint_MaintenanceManagerProPlus.DatabaseManager"
)

SETTINGS = DatabaseSettings(True, "db.local", 3306, "mmpp", "user", "secret")


class FakeServer:
    """Hands out SQLite connections to one file; down until started."""

    def __init__(self, path):
        self.path = path
        self.up = True
        self.builds = 0

    def build(self, settings, pooled=True):
        self.builds += 1
        if not self.up:
            raise OperationalError(2003, "Can't connect to MySQL server on 'db.local'")
        return SqliteDatabase(self.path)


def external_manager(tmp_path, server, name="K9", instanceId="id-k9", **kwargs):
    folder = tmp_path / ("data-" + instanceId)
    folder.mkdir(exist_ok=True)
    manager = DatabaseManager(
        str(folder),
        name,
        settings=SETTINGS,
        instanceId=instanceId,
        host="host-" + instanceId,
        **kwargs,
    )
    manager._buildExternal = server.build
    return manager


@pytest.fixture
def server(tmp_path):
    return FakeServer(str(tmp_path / "external.db"))


def scheme_version(server):
    database = SqliteDatabase(server.path)
    with database.connection_context():
        return int(
            PluginMetaDataModel.select()
            .where(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            .bind(database)
            .get()
            .value
        )


def set_scheme_version(server, version):
    database = SqliteDatabase(server.path)
    with database.connection_context():
        PluginMetaDataModel.update(value=str(version)).bind(database).execute()


def test_an_empty_external_database_gets_the_tables_and_the_current_scheme(
    tmp_path, server
):
    manager = external_manager(tmp_path, server)
    manager.initialize()

    assert manager.status == STATUS_OK
    assert manager.writable
    assert scheme_version(server) == CURRENT_DATABASE_SCHEME_VERSION
    # The local file is not made.
    assert not os.path.exists(manager.fileLocation)


def test_instances_share_the_external_database_with_their_own_rows(tmp_path, server):
    k9 = external_manager(tmp_path, server)
    k9.initialize()
    k9.saveCounters(VALUES)
    k9.createTask(TASK)
    u1 = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    u1.initialize()

    assert u1.status == STATUS_OK
    assert u1.loadCounters() is None
    assert u1.loadTasks() == []
    assert [task["name"] for task in k9.loadTasks()] == ["Nozzle"]
    # The settings show a count of this instance's rows only, nothing of the others.
    assert k9.externalSummary()["rows"]["mmpp_maintenancetaskmodel"] == 1
    assert u1.externalSummary()["rows"]["mmpp_maintenancetaskmodel"] == 0


def test_the_external_summary_needs_a_connected_external_database(tmp_path, server):
    server.up = False
    manager = external_manager(tmp_path, server)
    manager.initialize()
    assert manager.status == STATUS_CONNECTING
    assert manager.externalSummary() == {"rows": {}}

    local = DatabaseManager(str(tmp_path / "local"), "K9")
    assert local.externalSummary() is None


def test_a_running_instance_keeps_its_name_from_another_one(tmp_path, server, caplog):
    first = external_manager(tmp_path, server)
    first.initialize()
    second = external_manager(tmp_path, server, instanceId="id-other")
    second.initialize()

    assert second.status == STATUS_NAME_IN_USE
    # Only the log names the other instance; the state goes to every user.
    assert "in use by host-id-k9" in caplog.text
    assert "host-id-k9" not in str(second.info())
    assert second.lastError is None
    with pytest.raises(DatabaseUnavailable):
        second.loadCounters()
    with pytest.raises(DatabaseUnavailable):
        second.saveCounters(VALUES)


def test_the_same_instance_gets_its_name_back_after_a_restart(tmp_path, server):
    first = external_manager(tmp_path, server)
    first.initialize()
    again = external_manager(tmp_path, server)
    again.initialize()

    assert again.status == STATUS_OK


def test_a_stopped_or_silent_instance_frees_its_name(tmp_path, server):
    first = external_manager(tmp_path, server)
    first.initialize()
    first.close()
    other = external_manager(tmp_path, server, instanceId="id-other")
    other.initialize()
    assert other.status == STATUS_OK

    # One whose heartbeat stopped long ago, e.g. after a power cut.
    database = SqliteDatabase(server.path)
    with database.connection_context():
        InstanceModel.update(
            lastSeen=datetime.now() - timedelta(seconds=INSTANCE_TIMEOUT + 5)
        ).bind(database).execute()
    third = external_manager(tmp_path, server, instanceId="id-third")
    third.initialize()
    assert third.status == STATUS_OK


def test_an_older_external_scheme_waits_for_the_upgrade_by_hand(tmp_path, server):
    external_manager(tmp_path, server).initialize()
    set_scheme_version(server, CURRENT_DATABASE_SCHEME_VERSION - 1)
    changes = []
    manager = external_manager(
        tmp_path,
        server,
        onStatusChange=lambda status, ready: changes.append((status, ready)),
    )
    manager.initialize()

    assert manager.status == STATUS_UPGRADE_NEEDED
    assert not manager.readable
    with pytest.raises(DatabaseUnavailable):
        manager.loadTasks()

    assert manager.upgradeExternalScheme() == (
        CURRENT_DATABASE_SCHEME_VERSION - 1,
        CURRENT_DATABASE_SCHEME_VERSION,
    )
    assert manager.status == STATUS_OK
    assert scheme_version(server) == CURRENT_DATABASE_SCHEME_VERSION
    assert changes[-1] == (STATUS_OK, True)


def test_a_newer_external_scheme_is_read_but_not_written(tmp_path, server):
    first = external_manager(tmp_path, server)
    first.initialize()
    first.createTask(TASK)
    first.close()
    set_scheme_version(server, CURRENT_DATABASE_SCHEME_VERSION + 1)
    manager = external_manager(tmp_path, server)
    manager.initialize()

    assert manager.status == STATUS_NEWER
    assert [task["name"] for task in manager.loadTasks()] == ["Nozzle"]
    with pytest.raises(DatabaseUnavailable):
        manager.createTask(TASK)
    with pytest.raises(DatabaseRefused):
        manager.upgradeExternalScheme()


def test_the_heartbeat_notices_a_scheme_upgraded_elsewhere(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    set_scheme_version(server, CURRENT_DATABASE_SCHEME_VERSION + 1)

    manager._lastHeartbeat = None
    manager.tick()

    assert manager.status == STATUS_NEWER


def test_an_unreachable_database_is_tried_again_and_reports_when_ready(
    tmp_path, server, monkeypatch
):
    server.up = False
    changes = []
    manager = external_manager(
        tmp_path,
        server,
        onStatusChange=lambda status, ready: changes.append((status, ready)),
    )
    manager.initialize()

    assert manager.status == STATUS_CONNECTING
    assert (
        manager.lastError == "Could not reach the database server. Check host and port."
    )
    with pytest.raises(DatabaseUnavailable):
        manager.loadCounters()

    # Not again before the retry interval.
    manager.tick()
    assert server.builds == 1

    server.up = True
    manager._lastAttempt -= database_module.RETRY_INTERVAL + 1
    manager.tick()

    assert manager.status == STATUS_OK
    assert changes == [(STATUS_OK, True)]


def test_closing_frees_the_name(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.close()

    database = SqliteDatabase(server.path)
    with database.connection_context():
        row = InstanceModel.select().bind(database).get()
    assert row.lastSeen is None


def make_local_data(tmp_path, instanceId="id-k9"):
    """Local SQLite data of K9 with every kind of reference between rows."""
    folder = tmp_path / ("data-" + instanceId)
    folder.mkdir(exist_ok=True)
    local = DatabaseManager(str(folder), "K9")
    local.initialize()
    # Rows that take the low ids, so the copied ones differ in both databases.
    local.createGuide({**GUIDE, "title": "Spare"})
    guide = local.createGuide(GUIDE)
    airFilter = local.createFilter(FILTER)
    part = local.createPart({**PART, "guides": [guide["id"]]})
    local.createPart({"name": "Wiper", "status": "stock", "periods": [], "quantity": 5})
    task = local.createTask(
        {
            **TASK,
            "counter": "part:%s:printTime" % part["id"],
            "guides": [guide["id"]],
        }
    )
    filterTask = local.createTask({**TASK, "counter": "filter:%s" % airFilter["id"]})
    local.saveCounters({**VALUES, "filterTime": {airFilter["id"]: 50}})
    local.markTaskDone(
        task["id"],
        {},
        entry(
            note="swapped",
            partSwap={"in": {"id": part["id"], "name": "Nozzle 0.4"}, "out": None},
        ),
        {"filterTime": {airFilter["id"]: 50}},
    )
    local.saveTrip(
        "a",
        {
            "startedAt": datetime.now(),
            "endedAt": None,
            "baseline": {"filterTime": {airFilter["id"]: 10}},
            "final": None,
        },
    )
    local.close()
    return {
        "guide": guide["id"],
        "filter": airFilter["id"],
        "part": part["id"],
        "task": task["id"],
        "filterTask": filterTask["id"],
    }


def test_the_local_data_is_copied_with_every_reference_rewritten(tmp_path, server):
    old = make_local_data(tmp_path)
    # Another instance's rows take the low ids in the shared database.
    other = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    other.initialize()
    for _ in range(3):
        other.createGuide(GUIDE)
        other.createFilter(FILTER)
        other.createPart(PART)
        other.createTask(TASK)
    manager = external_manager(tmp_path, server)
    manager.initialize()
    # The fresh start has already written counters of its own.
    manager.saveCounters(VALUES)

    maps, counts = manager.copyFromLocal()

    assert counts["mmpp_maintenancetaskmodel"] == 2
    assert counts["mmpp_countersmodel"] == 1
    guide = maps[dbcopy.GUIDE][old["guide"]]
    airFilter = maps[dbcopy.FILTER][int(old["filter"])]
    part = maps[dbcopy.PART][old["part"]]
    task = maps[dbcopy.TASK][old["task"]]
    assert (guide, airFilter, part, task) != (
        old["guide"],
        int(old["filter"]),
        old["part"],
        old["task"],
    )

    tasks = {row["id"]: row for row in manager.loadTasks()}
    assert [row["quantity"] for row in manager.loadParts()] == [1, 5]
    assert tasks[task]["counter"] == "part:%s:printTime" % part
    assert tasks[task]["guides"] == [guide]
    assert (
        tasks[maps[dbcopy.TASK][old["filterTask"]]]["counter"] == "filter:%s" % airFilter
    )
    parts = {row["id"]: row for row in manager.loadParts()}
    assert parts[part]["guides"] == [guide]
    assert [row["id"] for row in manager.loadFilters()] == [str(airFilter)]
    counters = manager.loadCounters()
    assert counters["filterTime"] == {str(airFilter): 50}
    assert counters["printTime"] == VALUES["printTime"]
    log = manager.loadLog()
    assert log[0]["taskId"] == task
    assert log[0]["partSwap"]["in"]["id"] == part
    assert log[0]["counters"] == {"filterTime": {str(airFilter): 50}}
    assert manager.loadTrips()["a"]["baseline"] == {"filterTime": {str(airFilter): 10}}
    # The other instance keeps its rows.
    assert len(other.loadTasks()) == 3


def test_a_second_copy_is_refused(tmp_path, server):
    make_local_data(tmp_path)
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.copyFromLocal()

    with pytest.raises(dbcopy.CopyRefused) as error:
        manager.copyFromLocal()

    assert "mmpp_maintenancetaskmodel" in error.value.tables


def test_without_a_local_database_there_is_nothing_to_copy(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()

    with pytest.raises(ValueError):
        manager.copyFromLocal()


def test_the_local_summary_counts_this_instances_rows(tmp_path, server):
    make_local_data(tmp_path)
    manager = external_manager(tmp_path, server)
    manager.initialize()

    summary = manager.localSummary()

    assert summary["exists"]
    assert summary["scheme"] == CURRENT_DATABASE_SCHEME_VERSION
    assert summary["rows"]["mmpp_maintenancetaskmodel"] == 2
    assert summary["rows"]["mmpp_guidemodel"] == 2


def test_the_local_summary_counts_everything_a_copy_takes(tmp_path, server):
    manager = external_manager(tmp_path, server)
    local = DatabaseManager(manager.dataFolder, "K9")
    local.initialize()
    assert not any(manager.localSummary()["rows"].values())

    # The counters as well, with or without tasks and parts.
    local.saveCounters(VALUES)
    assert manager.localSummary()["rows"]["mmpp_countersmodel"] == 1
    assert manager.localSummary()["instanceName"] == "K9"
    assert not any(manager.localSummary("U1")["rows"].values())
    assert manager.localSummary("U1")["instanceName"] == "U1"


def test_a_connection_test_reports_scheme_and_own_rows_only(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)
    other = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    other.initialize()

    result = manager.testConnection(SETTINGS)

    rows = result.pop("rows")
    assert result == {
        "success": True,
        "instanceName": "K9",
        "nameInUse": False,
        "scheme": CURRENT_DATABASE_SCHEME_VERSION,
    }
    assert rows.pop("mmpp_maintenancetaskmodel") == 1
    assert not any(rows.values())


def test_a_connection_test_looks_for_the_given_instance_name(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)

    result = manager.testConnection(SETTINGS, "new")

    assert result["instanceName"] == "new"
    assert not any(result["rows"].values())
    assert result["nameInUse"] is False


def test_a_connection_test_tells_a_name_another_running_instance_has(tmp_path, server):
    manager = external_manager(tmp_path, server)
    assert manager.testConnection(SETTINGS)["nameInUse"] is False
    other = external_manager(tmp_path, server, instanceId="id-other")
    other.initialize()
    assert manager.testConnection(SETTINGS)["nameInUse"] is True
    assert other.testConnection(SETTINGS)["nameInUse"] is False

    # Silent for too long, or signed off: the start could take the name.
    with other._database.connection_context():
        InstanceModel.update(
            lastSeen=datetime.now() - timedelta(seconds=INSTANCE_TIMEOUT + 5)
        ).execute()
    assert manager.testConnection(SETTINGS)["nameInUse"] is False
    other._heartbeat()
    assert manager.testConnection(SETTINGS)["nameInUse"] is True
    other.close()
    assert manager.testConnection(SETTINGS)["nameInUse"] is False


def test_a_connection_test_names_missing_settings_and_failures(tmp_path, server):
    manager = external_manager(tmp_path, server)
    incomplete = DatabaseSettings(True, "", 3306, "mmpp", "", "")

    assert manager.testConnection(incomplete) == {
        "success": False,
        "error": "The database host is missing; The database user is missing",
    }
    server.up = False
    assert manager.testConnection(SETTINGS)["error"] == (
        "Could not reach the database server. Check host and port."
    )


def test_the_info_names_the_database_in_use(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()

    info = manager.info()

    assert info["external"] is True
    assert info["status"] == STATUS_OK
    assert info["databaseScheme"] == CURRENT_DATABASE_SCHEME_VERSION
    assert info["host"] == "db.local"
    assert info["name"] == "mmpp"


def test_the_upgrade_by_hand_is_for_the_external_database_only(tmp_path):
    manager = DatabaseManager(str(tmp_path), "K9")
    manager.initialize()

    with pytest.raises(DatabaseRefused):
        manager.upgradeExternalScheme()
    assert json.loads(json.dumps(manager.info()))["external"] is False


def make_external_data(manager):
    """One row or more in every table that holds rows of an instance."""
    airFilter = manager.createFilter(FILTER)
    manager.createGuide(GUIDE)
    # A deleted part keeps its row.
    manager.deletePart(manager.createPart(PART)["id"])
    manager.createPart(PART)
    task = manager.createTask(TASK)
    manager.saveCounters({**VALUES, "filterTime": {airFilter["id"]: 50}})
    manager.markTaskDone(task["id"], {}, entry(), {})
    manager.saveTrip(
        "a",
        {"startedAt": datetime.now(), "endedAt": None, "baseline": {}, "final": None},
    )
    manager.savePrinterSetup({"tools": 1}, datetime.now())
    manager.saveMaintenanceMode(True, datetime.now(), "me")


def count_rows(server, name):
    """The rows of an instance in the external database, by table; none are left out."""
    database = SqliteDatabase(server.path)
    with database.connection_context():
        counts = {
            model._meta.table_name: model.select()
            .where(model.instanceName == name)
            .bind(database)
            .count()
            for model in (*dbcopy.COPY_ORDER, InstanceModel)
        }
    return {table: count for table, count in counts.items() if count}


def delete_rows(manager, settings=SETTINGS):
    """Deletes the data of the instance; returns the number of rows and whether it was
    the data in use."""
    inUse = []

    def startOver(delete):
        inUse.append(True)
        return delete()

    return manager.deleteOwnRows(settings, startOver), bool(inUse)


def test_deleting_takes_the_data_of_this_instance_only(tmp_path, server):
    k9 = external_manager(tmp_path, server)
    k9.initialize()
    make_external_data(k9)
    u1 = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    u1.initialize()
    make_external_data(u1)
    before = count_rows(server, "U1")
    assert len(before) == len(dbcopy.COPY_ORDER) + 1
    # What was detected about the printer and the maintenance mode are no such data.
    kept = {
        "mmpp_instancemodel": 1,
        "mmpp_maintenancemodemodel": 1,
        "mmpp_printersetupmodel": 1,
    }

    deleted, _ = delete_rows(k9)

    assert deleted == sum(count_rows(server, "U1").values()) - len(kept)
    assert count_rows(server, "K9") == kept
    assert count_rows(server, "U1") == before


def test_deleting_works_on_a_database_that_is_not_in_use(tmp_path, server):
    before = external_manager(tmp_path, server)
    before.initialize()
    before.createTask(TASK)
    before.close()
    local = DatabaseManager(str(tmp_path / "data-id-k9"), "K9")
    local._buildExternal = server.build
    local.initialize()
    local.createTask(TASK)

    assert delete_rows(local) == (1, False)

    assert "mmpp_maintenancetaskmodel" not in count_rows(server, "K9")
    assert len(local.loadTasks()) == 1


def test_deleting_makes_no_tables(tmp_path, server):
    manager = external_manager(tmp_path, server)

    assert delete_rows(manager) == (0, False)

    database = SqliteDatabase(server.path)
    with database.connection_context():
        assert database.get_tables() == []


def test_data_of_another_running_instance_with_the_name_stay(tmp_path, server):
    other = external_manager(tmp_path, server, instanceId="id-other")
    other.initialize()
    other.createTask(TASK)
    manager = external_manager(tmp_path, server)

    with pytest.raises(DatabaseUnavailable) as raised:
        delete_rows(manager)
    assert raised.value.status == STATUS_NAME_IN_USE
    assert len(other.loadTasks()) == 1

    # Signed off: only its data is left there.
    other.close()
    assert delete_rows(manager) == (1, False)


@pytest.mark.parametrize(
    "difference, status", [(-1, STATUS_UPGRADE_NEEDED), (1, STATUS_NEWER)]
)
def test_nothing_is_deleted_in_another_scheme(tmp_path, server, difference, status):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)
    set_scheme_version(server, CURRENT_DATABASE_SCHEME_VERSION + difference)

    with pytest.raises(DatabaseUnavailable) as raised:
        delete_rows(manager)

    assert raised.value.status == status
    assert count_rows(server, "K9")["mmpp_maintenancetaskmodel"] == 1


def test_deleting_names_missing_settings_and_a_failed_connection(tmp_path, server):
    manager = external_manager(tmp_path, server)

    with pytest.raises(DatabaseRefused, match="^The database host is missing$"):
        delete_rows(manager, DatabaseSettings(True, "", 3306, "mmpp", "user", ""))
    server.up = False
    with pytest.raises(DatabaseRefused, match="^Could not reach the database server"):
        delete_rows(manager)


def test_deleting_takes_everything_or_nothing(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    make_external_data(manager)
    before = count_rows(server, "K9")
    with SqliteDatabase(server.path) as database:
        database.execute_sql(
            "CREATE TRIGGER locked BEFORE DELETE ON mmpp_tripmodel"
            " BEGIN SELECT RAISE(ABORT, 'denied'); END"
        )

    with pytest.raises(DatabaseError, match="denied"):
        delete_rows(manager)

    assert count_rows(server, "K9") == before


def test_the_database_in_use_is_known_whatever_its_host_is_called(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)
    alias = DatabaseSettings(True, "127.0.0.1", 3306, "mmpp", "admin", "other")

    assert delete_rows(manager, alias) == (1, True)


def test_a_copy_of_the_database_is_not_the_one_in_use(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)
    copy = FakeServer(shutil.copy(server.path, tmp_path / "copy.db"))
    manager._buildExternal = copy.build

    assert delete_rows(manager) == (1, False)
    assert len(manager.loadTasks()) == 1


def test_data_can_be_deleted_while_the_database_in_use_is_down(tmp_path, server, caplog):
    before = external_manager(tmp_path, server)
    before.initialize()
    before.createTask(TASK)
    before.close()
    manager = external_manager(tmp_path, FakeServer(str(tmp_path / "gone" / "a.db")))
    manager.initialize()
    assert manager.status == STATUS_CONNECTING
    manager._buildExternal = server.build

    assert delete_rows(manager) == (1, False)
    assert "The database in use does not answer" in caplog.text


@pytest.mark.parametrize("noticed", [True, False])
def test_nothing_is_deleted_when_the_database_in_use_stopped_answering(
    tmp_path, server, noticed
):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask(TASK)
    failure = OperationalError(2003, "Can't connect to MySQL server on 'db.local'")
    if noticed:
        manager._connectionLost(failure)
        manager._lastAttempt = None
        server.up = False
        manager.tick()
        assert manager.status == STATUS_CONNECTING
        server.up = True
    else:
        manager._database.connect = mock.Mock(side_effect=failure)
    before = count_rows(server, "K9")

    # The connection in the dialog works and may lead to the very same database, whose
    # data are in memory and would be stored again.
    with pytest.raises(DatabaseRefused, match="^The database in use is not reachable: "):
        delete_rows(manager)

    assert count_rows(server, "K9") == before


def test_the_timer_waits_while_data_is_deleted(tmp_path, server):
    ticks = []
    manager = external_manager(
        tmp_path, server, onReadableTick=lambda: ticks.append("services loaded")
    )
    manager.initialize()

    def startOver(delete):
        manager.tick()
        return delete()

    manager.deleteOwnRows(SETTINGS, startOver)

    assert ticks == []
    manager.tick()
    assert ticks == ["services loaded"]


def test_telling_the_databases_apart_leaves_nothing_behind(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    copy = FakeServer(shutil.copy(server.path, tmp_path / "copy.db"))

    for each, inUse in ((server, True), (copy, False)):
        manager._buildExternal = each.build
        assert delete_rows(manager) == (0, inUse)
        database = SqliteDatabase(each.path)
        with database.connection_context():
            keys = [row.key for row in PluginMetaDataModel.select().bind(database)]
        assert keys == [PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION]


def test_takeover_fences_old_counter_writes(tmp_path, server, caplog):
    first = external_manager(tmp_path, server)
    first.initialize()
    with first._database.connection_context():
        InstanceModel.update(lastSeen=datetime.now() - timedelta(hours=1)).execute()
    second = external_manager(tmp_path, server, instanceId="other")
    second.initialize()
    second.saveCounters(VALUES)
    with pytest.raises(DatabaseUnavailable):
        first.saveCounters({**VALUES, "printTime": 0})
    assert first.status == STATUS_NAME_IN_USE
    assert "was taken by host-other" in caplog.text
    assert first.lastError is None
    assert second.loadCounters()["printTime"] == VALUES["printTime"]


def test_newer_heartbeat_renews_and_detects_takeover(tmp_path, server, caplog):
    first = external_manager(tmp_path, server)
    first.initialize()
    set_scheme_version(server, CURRENT_DATABASE_SCHEME_VERSION + 1)
    with first._database.connection_context():
        InstanceModel.update(lastSeen=datetime.now() - timedelta(hours=1)).execute()
    first._heartbeat()
    assert first.status == STATUS_NEWER
    second = external_manager(tmp_path, server, instanceId="other")
    second.initialize()
    assert second.status == STATUS_NAME_IN_USE
    with second._database.connection_context():
        InstanceModel.update(instanceId="other").execute()
    first._heartbeat()
    assert first.status == STATUS_NAME_IN_USE
    assert "was taken by host-" in caplog.text
    assert first.lastError is None


@pytest.mark.parametrize("heartbeat", [True, False])
def test_runtime_loss_rebuilds_and_reclaims(tmp_path, server, heartbeat):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    old = manager._database
    failure = OperationalError(2013, "Lost connection")
    if heartbeat:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                manager, "_readSchemeVersion", lambda: (_ for _ in ()).throw(failure)
            )
            manager._heartbeat()
    else:
        with pytest.raises(OperationalError), manager._session():
            raise failure
    assert manager.status == STATUS_CONNECTING
    manager._lastAttempt = None
    manager.tick()
    assert manager.status == STATUS_OK
    assert manager._database is not old


def test_copy_rejects_damaged_source_without_replacing_counters(tmp_path, server):
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.saveCounters(VALUES)
    path = tmp_path / "data-id-k9" / database_module.DATABASE_FILE_NAME
    path.write_bytes(b"broken")
    with pytest.raises(database_module.sqlite3.DatabaseError):
        manager.copyFromLocal()
    assert path.read_bytes() == b"broken"
    assert manager.loadCounters()["printTime"] == VALUES["printTime"]


def test_long_sqlite_identity_can_be_mapped_explicitly(tmp_path, server):
    target = external_manager(tmp_path, server)
    name = "a" * 192
    local = DatabaseManager(target.dataFolder, name)
    local.initialize()
    local.saveCounters(VALUES)
    local.createTask(TASK)
    target.initialize()
    target.copyFromLocal(name)
    assert target.loadCounters()["printTime"] == VALUES["printTime"]
    assert len(target.loadTasks()) == 1


def test_copying_an_older_local_file_saves_no_copy_of_it(tmp_path, server, caplog):
    # Only a disposable snapshot is upgraded, the file itself stays as it is.
    make_local_data(tmp_path)
    manager = external_manager(tmp_path, server)
    manager.initialize()
    with SqliteDatabase(manager.fileLocation) as local:
        PluginMetaDataModel.update(value="22").bind(local).execute()

    with caplog.at_level(logging.INFO):
        manager.copyFromLocal()

    assert len(manager.loadTasks()) == 2
    assert "-backup-V" not in caplog.text
    assert not [name for name in os.listdir(manager.dataFolder) if "-backup-V" in name]


def test_failed_source_upgrade_does_not_touch_target(tmp_path, server, monkeypatch):
    make_local_data(tmp_path)
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.saveCounters({**VALUES, "printTime": 777})
    with SqliteDatabase(manager.fileLocation) as local:
        PluginMetaDataModel.update(value="19").bind(local).execute()

    def fail(self):
        raise RuntimeError("migration failed")

    monkeypatch.setattr(DatabaseManager, "_upgradeFrom19To20", fail)
    with pytest.raises(ValueError, match="upgraded"):
        manager.copyFromLocal()
    assert manager.loadCounters()["printTime"] == 777
    assert manager.loadTasks() == []
