"""Tests for the SQLite storage of the counters."""

import importlib
import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from peewee import OperationalError

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    DATABASE_FILE_NAME,
    STATUS_OK,
    STATUS_UPGRADE_FAILED,
    UPGRADE_BACKUP_FAILED,
    UPGRADE_FAILED,
    DatabaseManager,
    DatabaseUnavailable,
)

# The package exports the class under the module's name, so the module comes from here.
database_module = importlib.import_module(
    "octoprint_MaintenanceManagerProPlus.DatabaseManager"
)

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55, 789217),
    "printTime": 3600,
    "powerOnTime": 9000,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "toolChanges": [0],
    "filamentChanges": 0,
    "prints": 0,
    "heaterTime": {"bed": 5400, "tool0": 4000},
    "fanTime": {"fan": 1200, "e0_nozzle_fan": 3000},
    "motorTravel": {"a": 1780.0, "b": 440.0},
    "filterTime": {},
    "filterBases": {},
}


def open_manager(folder, instance="K9"):
    manager = DatabaseManager(str(folder), instance)
    manager.initialize()
    return manager


def query(folder, sql):
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    try:
        return connection.execute(sql).fetchall()
    finally:
        connection.close()


def damaged_files(folder):
    return sorted(name for name in os.listdir(str(folder)) if ".damaged-" in name)


def test_a_fresh_database_has_the_schema_and_its_version(tmp_path):
    open_manager(tmp_path)

    tables = {
        row[0]
        for row in query(tmp_path, "SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"mmpp_countersmodel", "mmpp_pluginmetadatamodel"} <= tables
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [(str(CURRENT_DATABASE_SCHEME_VERSION),)]


def test_nothing_is_stored_yet(tmp_path):
    assert open_manager(tmp_path).loadCounters() is None


def test_counters_round_trip(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)

    assert manager.loadCounters() == VALUES


def test_saving_again_updates_the_row(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.saveCounters({**VALUES, "printTime": 3700})

    assert manager.loadCounters()["printTime"] == 3700
    assert query(tmp_path, "SELECT COUNT(*) FROM mmpp_countersmodel") == [(1,)]


def test_each_instance_keeps_its_own_row(tmp_path):
    k9 = open_manager(tmp_path, "K9")
    k9.saveCounters(VALUES)
    u1 = open_manager(tmp_path, "U1")
    u1.saveCounters({**VALUES, "printTime": 42})

    assert k9.loadCounters()["printTime"] == 3600
    assert u1.loadCounters()["printTime"] == 42
    assert query(
        tmp_path,
        "SELECT instanceName, printTime FROM mmpp_countersmodel ORDER BY instanceName",
    ) == [("K9", 3600), ("U1", 42)]


def test_reopening_keeps_the_counters_and_one_version_row(tmp_path):
    open_manager(tmp_path).saveCounters(VALUES)

    assert open_manager(tmp_path).loadCounters() == VALUES
    assert query(tmp_path, "SELECT COUNT(*) FROM mmpp_pluginmetadatamodel") == [(1,)]


def test_an_unreadable_database_is_kept_and_replaced(tmp_path):
    path = os.path.join(str(tmp_path), DATABASE_FILE_NAME)
    with open(path, "w") as f:
        f.write("garbage" * 100)

    manager = open_manager(tmp_path)

    assert manager.loadCounters() is None
    manager.saveCounters(VALUES)
    assert manager.loadCounters() == VALUES
    kept = damaged_files(tmp_path)
    assert len(kept) == 1
    with open(os.path.join(str(tmp_path), kept[0])) as f:
        assert f.read() == "garbage" * 100


def test_a_kept_database_takes_its_journal_files_along(tmp_path):
    path = os.path.join(str(tmp_path), DATABASE_FILE_NAME)
    for suffix in ("", "-journal", "-wal", "-shm"):
        with open(path + suffix, "w") as f:
            f.write(suffix or "database")

    DatabaseManager(str(tmp_path), "K9")._moveAside()

    kept = damaged_files(tmp_path)
    assert [name[len(kept[0]) :] for name in kept] == ["", "-journal", "-shm", "-wal"]
    assert not any(os.path.exists(path + s) for s in ("", "-journal", "-wal", "-shm"))


def test_a_locked_database_is_not_given_up(tmp_path, monkeypatch):
    open_manager(tmp_path).saveCounters(VALUES)
    monkeypatch.setattr(DatabaseManager, "CHECK_TIMEOUT", 0.1)
    locker = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    locker.execute("BEGIN EXCLUSIVE")
    try:
        assert DatabaseManager(str(tmp_path), "K9")._isReadable() is True
    finally:
        locker.rollback()
        locker.close()

    assert damaged_files(tmp_path) == []


def test_the_old_json_file_is_mentioned_and_left_alone(tmp_path, caplog):
    legacy = os.path.join(str(tmp_path), "trackingValues.json")
    with open(legacy, "w") as f:
        f.write("{}")

    with caplog.at_level(logging.INFO):
        open_manager(tmp_path)

    assert "trackingValues.json is no longer read" in caplog.text
    with open(legacy) as f:
        assert f.read() == "{}"


def test_a_newer_scheme_version_is_reported(tmp_path, caplog):
    open_manager(tmp_path)
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='99' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.WARNING):
        manager = open_manager(tmp_path)

    assert "scheme version 99" in caplog.text
    assert manager.status == STATUS_OK
    assert manager.info()["databaseScheme"] == 99


# ~~ heater on-time and scheme 2


def make_scheme_1_database(folder):
    """A database as scheme version 1 left it: counters, but no heater time table."""
    open_manager(folder).saveCounters({**VALUES, "heaterTime": {}})
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_heatertimemodel")
        connection.execute("DROP TABLE mmpp_usagedaymodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='1' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()


def test_heater_time_is_one_row_per_heater(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters({**VALUES, "heaterTime": {"bed": 10, "tool0": 20, "tool1": 30}})
    manager.saveCounters({**VALUES, "heaterTime": {"bed": 11, "tool0": 20, "tool1": 31}})

    assert manager.loadCounters()["heaterTime"] == {"bed": 11, "tool0": 20, "tool1": 31}
    assert query(
        tmp_path,
        "SELECT heater, seconds FROM mmpp_heatertimemodel ORDER BY heater",
    ) == [("bed", 11), ("tool0", 20), ("tool1", 31)]


def test_heater_time_of_each_instance_is_kept_apart(tmp_path):
    open_manager(tmp_path, "K9").saveCounters(VALUES)
    u1 = open_manager(tmp_path, "U1")
    u1.saveCounters({**VALUES, "heaterTime": {"tool0": 7}})

    assert (
        open_manager(tmp_path, "K9").loadCounters()["heaterTime"] == VALUES["heaterTime"]
    )
    assert u1.loadCounters()["heaterTime"] == {"tool0": 7}


def test_a_scheme_1_database_is_upgraded_and_keeps_its_counters(tmp_path, caplog):
    make_scheme_1_database(tmp_path)

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == {**VALUES, "heaterTime": {}}
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [(str(CURRENT_DATABASE_SCHEME_VERSION),)]
    manager.saveCounters(VALUES)
    assert manager.loadCounters() == VALUES


def assert_kept_and_read_only(manager, reason):
    """The database tells that it is still on scheme 1 and takes nothing new."""
    assert manager.status == STATUS_UPGRADE_FAILED
    assert manager.readable and not manager.writable
    info = manager.info()
    assert info["status"] == STATUS_UPGRADE_FAILED
    assert info["error"] == reason
    assert info["databaseScheme"] == 1
    assert info["pluginScheme"] == CURRENT_DATABASE_SCHEME_VERSION
    # What can be read is, but a task done now would start from counters not loaded.
    assert manager.loadCounters()["printTime"] == VALUES["printTime"]
    with pytest.raises(DatabaseUnavailable, match="could not be upgraded"):
        manager.createTask(TASK)
    with pytest.raises(DatabaseUnavailable):
        manager.saveCounters(VALUES)


def assert_upgraded(manager):
    """The next start did what the last one could not."""
    assert manager.status == STATUS_OK
    assert manager.lastError is None
    assert manager.info()["databaseScheme"] == CURRENT_DATABASE_SCHEME_VERSION
    assert manager.loadCounters() == {**VALUES, "heaterTime": {}}
    manager.createTask(TASK)


def test_a_failed_upgrade_keeps_the_old_version(tmp_path, monkeypatch, caplog):
    make_scheme_1_database(tmp_path)

    def broken(self):
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch, caplog.at_level(logging.ERROR):
        patch.setattr(DatabaseManager, "_upgradeFrom1To2", broken)
        manager = open_manager(tmp_path)

    assert "from scheme version 1 failed" in caplog.text
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [("1",)]
    assert_kept_and_read_only(manager, UPGRADE_FAILED)
    assert_upgraded(open_manager(tmp_path))


# ~~ the copy of the file made before an upgrade


def backup_files(folder):
    return sorted(path for path in folder.iterdir() if "-backup-" in path.name)


def read_version(path):
    with closing(sqlite3.connect(str(path))) as connection:
        ((version,),) = connection.execute(
            "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'"
        )
    return version


def test_the_file_is_copied_as_it_was_before_an_upgrade(tmp_path, monkeypatch, caplog):
    make_scheme_1_database(tmp_path)
    FixedDatetime.current = datetime(2026, 12, 27, 9, 5)
    monkeypatch.setattr(database_module, "datetime", FixedDatetime)

    with caplog.at_level(logging.INFO):
        open_manager(tmp_path)

    (backup,) = backup_files(tmp_path)
    assert backup.name == "maintenanceManagerProPlus-backup-V1-20261227-0905.db"
    assert str(backup) in caplog.text
    assert read_version(backup) == "1"
    with closing(sqlite3.connect(str(backup))) as connection:
        assert connection.execute("SELECT printTime FROM mmpp_countersmodel").fetchall()
        tables = {
            name for (name,) in connection.execute("SELECT name FROM sqlite_master")
        }
    # Not even the empty tables of the new scheme.
    assert "mmpp_heatertimemodel" not in tables
    assert read_version(tmp_path / DATABASE_FILE_NAME) == str(
        CURRENT_DATABASE_SCHEME_VERSION
    )


def test_a_new_or_current_file_is_not_copied(tmp_path):
    open_manager(tmp_path).saveCounters(VALUES)
    open_manager(tmp_path)

    assert backup_files(tmp_path) == []


def test_without_a_copy_the_file_is_not_upgraded(tmp_path, monkeypatch, caplog):
    make_scheme_1_database(tmp_path)

    def full(source, target):
        target.write_bytes(b"half a copy")
        raise OSError("disk full")

    with monkeypatch.context() as patch, caplog.at_level(logging.ERROR):
        patch.setattr(database_module, "_copySQLiteFile", full)
        manager = open_manager(tmp_path)

    assert "disk full" in caplog.text
    assert read_version(tmp_path / DATABASE_FILE_NAME) == "1"
    # Nothing that looks like a usable copy, and nothing that piles up.
    assert [path.name for path in tmp_path.iterdir()] == [DATABASE_FILE_NAME]
    assert_kept_and_read_only(manager, UPGRADE_BACKUP_FAILED)
    assert_upgraded(open_manager(tmp_path))


def test_a_copy_that_exists_is_kept(tmp_path, monkeypatch):
    make_scheme_1_database(tmp_path)
    FixedDatetime.current = datetime(2026, 12, 27, 9, 5)
    monkeypatch.setattr(database_module, "datetime", FixedDatetime)
    first = tmp_path / "maintenanceManagerProPlus-backup-V1-20261227-0905.db"
    first.write_bytes(b"the first one")

    open_manager(tmp_path)

    assert backup_files(tmp_path) == [first]
    assert first.read_bytes() == b"the first one"
    assert read_version(tmp_path / DATABASE_FILE_NAME) == str(
        CURRENT_DATABASE_SCHEME_VERSION
    )


# ~~ maintenance tasks and scheme 3

TASK = {
    "name": "Nozzle",
    "counter": "heater:tool0",
    "interval": 1800000.0,
    "reference": 4000.0,
    "intervalDays": 180,
    "since": datetime(2026, 11, 29, 10, 0, 0),
    "durationMinutes": 15,
    "notes": "0.4 mm brass",
    "notesDelta": "",
    "notesHtml": "",
    "parts": [{"name": "Nozzle 0.4", "quantity": 1.0, "ref": "E3D-V6-04"}],
    "guides": [],
    "recurring": True,
    "completed": None,
    "alerts": True,
    "alertedStatus": "ok",
    "alertedAt": None,
}


def entry(note="", doneAt=None, **used):
    return {"note": note, "doneAt": doneAt or datetime.now(), **used}


def make_scheme_2_database(folder):
    """A database as scheme version 2 left it: counters and heaters, no task tables."""
    open_manager(folder).saveCounters(VALUES)
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_maintenancetaskmodel")
        connection.execute("DROP TABLE mmpp_maintenancelogmodel")
        connection.execute("DROP TABLE mmpp_usagedaymodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='2' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()


def test_a_scheme_2_database_is_upgraded_and_keeps_its_counters(tmp_path, caplog):
    make_scheme_2_database(tmp_path)

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert manager.loadTasks() == []
    assert manager.createTask(TASK)["id"] == 1


def test_a_task_round_trips(tmp_path):
    manager = open_manager(tmp_path)
    created = manager.createTask(TASK)

    assert created == {**TASK, "id": created["id"]}
    assert open_manager(tmp_path).loadTasks() == [created]


def test_a_task_on_days_only_has_no_counter(tmp_path):
    manager = open_manager(tmp_path)
    task = manager.createTask(
        {"name": "Belts", "intervalDays": 30, "since": TASK["since"]}
    )

    assert task["counter"] is None
    assert task["interval"] is None
    assert task["reference"] == 0.0
    assert task["notes"] == ""


def test_updating_a_task_keeps_the_other_fields(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]

    updated = manager.updateTask(taskId, {"name": "Nozzle 0.6", "interval": 900000.0})

    assert updated == {**TASK, "id": taskId, "name": "Nozzle 0.6", "interval": 900000.0}
    assert manager.loadTasks() == [updated]


def test_unknown_task_fields_are_refused(tmp_path):
    manager = open_manager(tmp_path)

    try:
        manager.createTask({**TASK, "instanceName": "U1"})
    except ValueError as error:
        assert "instanceName" in str(error)
    else:
        raise AssertionError("instanceName must not be settable")


def test_tasks_of_each_instance_are_kept_apart(tmp_path):
    k9 = open_manager(tmp_path, "K9")
    u1 = open_manager(tmp_path, "U1")
    taskId = k9.createTask(TASK)["id"]

    assert u1.loadTasks() == []
    assert u1.updateTask(taskId, {"name": "stolen"}) is None
    assert u1.deleteTask(taskId) is False
    assert u1.markTaskDone(taskId, {}, entry(), {}) is None
    assert k9.loadTasks()[0]["name"] == "Nozzle"


def test_deleting_a_task_keeps_its_log(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("swapped", datetime(2026, 11, 29, 12, 0)), {})

    assert manager.deleteTask(taskId) is True
    assert manager.deleteTask(taskId) is False
    assert manager.loadTasks() == []
    assert [entry["taskName"] for entry in manager.loadLog()] == ["Nozzle"]


def test_done_sets_the_reference_and_logs_in_one_go(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    doneAt = datetime(2026, 11, 29, 12, 0)

    task = manager.markTaskDone(
        taskId,
        {"reference": 5000.0, "since": doneAt},
        entry(
            "swapped",
            doneAt,
            counter="heater:tool0",
            counterUsed=1000.0,
            secondsUsed=7200.0,
        ),
        {"heaterTime": {"tool0": 5000}},
    )

    assert task == {**TASK, "id": taskId, "reference": 5000.0, "since": doneAt}
    assert manager.loadLog() == [
        {
            "id": 1,
            "taskId": taskId,
            "taskName": "Nozzle",
            "doneAt": doneAt,
            "note": "swapped",
            "noteDelta": "",
            "noteHtml": "",
            "parts": [],
            "counter": "heater:tool0",
            "counterUsed": 1000.0,
            "secondsUsed": 7200.0,
            "recurring": True,
            "counters": {"heaterTime": {"tool0": 5000}},
            "partSwap": None,
            "user": None,
        }
    ]


def test_a_one_time_task_is_logged_as_such(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask({**TASK, "recurring": False})["id"]
    doneAt = datetime(2026, 11, 29, 12, 0)

    task = manager.markTaskDone(taskId, {"completed": doneAt}, entry(doneAt=doneAt), {})

    assert task["completed"] == doneAt
    assert manager.loadTasks()[0]["completed"] == doneAt
    assert manager.loadLog()[0]["recurring"] is False


def test_unknown_log_fields_are_refused(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]

    try:
        manager.markTaskDone(taskId, {}, {**entry(), "taskName": "other"}, {})
    except ValueError as error:
        assert "taskName" in str(error)
    else:
        raise AssertionError("taskName must not be settable")


def test_a_failing_log_entry_keeps_the_old_reference(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    from octoprint_MaintenanceManagerProPlus.models import MaintenanceLogModel

    monkeypatch.setattr(MaintenanceLogModel.MaintenanceLogModel, "create", broken)
    try:
        manager.markTaskDone(taskId, {"reference": 9.0}, entry(), {})
    except RuntimeError:
        pass

    assert manager.loadTasks()[0]["reference"] == TASK["reference"]


def test_the_log_is_newest_first_and_limited(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    for day in (27, 29, 28):
        manager.markTaskDone(taskId, {}, entry(str(day), datetime(2026, 11, day)), {})

    assert [entry["note"] for entry in manager.loadLog()] == ["29", "28", "27"]
    assert [entry["note"] for entry in manager.loadLog(limit=2)] == ["29", "28"]


def test_sql_in_text_fields_is_stored_as_text(tmp_path):
    # Queries are built by peewee with bound parameters, never from strings.
    payload = (
        "x'); DROP TABLE mmpp_maintenancetaskmodel; DELETE FROM mmpp_countersmodel; --"
    )
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    taskId = manager.createTask({**TASK, "name": payload, "notes": payload})["id"]
    manager.updateTask(taskId, {"name": payload + "2"})
    manager.markTaskDone(taskId, {}, entry(payload), {"note": payload})

    task = manager.loadTasks()[0]
    assert (task["name"], task["notes"]) == (payload + "2", payload)
    assert manager.loadLog()[0]["note"] == payload
    assert manager.loadCounters() == VALUES
    assert query(tmp_path, "PRAGMA integrity_check") == [("ok",)]


def test_another_instance_name_cannot_reach_other_rows(tmp_path):
    open_manager(tmp_path, "K9").createTask(TASK)
    sneaky = open_manager(tmp_path, "' OR '1'='1")

    assert sneaky.loadTasks() == []
    assert sneaky.deleteTask(1) is False
    assert len(open_manager(tmp_path, "K9").loadTasks()) == 1


def test_the_log_can_be_limited_to_a_span(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    for day in (1, 15, 30):
        manager.markTaskDone(taskId, {}, entry(str(day), datetime(2026, 11, day)), {})

    notes = [
        entry["note"]
        for entry in manager.loadLog(
            start=datetime(2026, 11, 1), end=datetime(2026, 11, 30)
        )
    ]
    assert notes == ["15", "1"]


# ~~ usage per day


class FixedDatetime(datetime):
    """datetime with a settable now(), for the day rows."""

    current = datetime(2026, 11, 1, 9, 0)

    @classmethod
    def now(cls, tz=None):
        return cls.current


def save_at(manager, monkeypatch, when, **values):
    FixedDatetime.current = when
    monkeypatch.setattr(database_module, "datetime", FixedDatetime)
    manager.saveCounters({**VALUES, **values})


def usage_rows(folder):
    return query(
        folder,
        "SELECT instanceName, day, counters FROM mmpp_usagedaymodel ORDER BY "
        "instanceName, day",
    )


def test_a_scheme_3_database_is_upgraded_and_keeps_its_tasks(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.createTask(TASK)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_usagedaymodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='3' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert [task["name"] for task in manager.loadTasks()] == ["Nozzle"]
    assert manager.loadUsageBaseline(datetime(2030, 1, 1)) is None


def make_scheme_4_database(folder):
    """A database as scheme version 4 left it: tasks without the alert columns."""
    manager = open_manager(folder)
    manager.saveCounters(VALUES)
    taskId = manager.createTask(TASK)["id"]
    manager.close()
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    with connection:
        for column in (
            "alerts",
            "alertedStatus",
            "alertedAt",
            "notesDelta",
            "notesHtml",
            "parts",
        ):
            connection.execute(
                "ALTER TABLE mmpp_maintenancetaskmodel DROP COLUMN %s" % column
            )
        for column in ("noteDelta", "noteHtml", "parts"):
            connection.execute(
                "ALTER TABLE mmpp_maintenancelogmodel DROP COLUMN %s" % column
            )
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='4' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()
    return taskId


def task_columns(folder):
    return [
        row[1] for row in query(folder, "PRAGMA table_info(mmpp_maintenancetaskmodel)")
    ]


def test_a_scheme_4_database_gets_the_alert_columns(tmp_path, caplog):
    taskId = make_scheme_4_database(tmp_path)
    assert "alertedStatus" not in task_columns(tmp_path)

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert {"alerts", "alertedStatus", "alertedAt"} <= set(task_columns(tmp_path))
    assert manager.loadTasks() == [{**TASK, "parts": [], "id": taskId}]
    assert manager.loadCounters() == VALUES
    # The new columns take values like any other.
    updated = manager.updateTask(
        taskId,
        {"alerts": False, "alertedStatus": "due", "alertedAt": datetime(2026, 12, 1)},
    )
    assert updated["alerts"] is False
    assert open_manager(tmp_path).loadTasks()[0]["alertedStatus"] == "due"


def test_the_alert_upgrade_skips_columns_that_exist(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.createTask(TASK)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='4' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert task_columns(tmp_path).count("alertedStatus") == 1
    assert manager.loadTasks()[0]["alerts"] is True


def test_each_day_keeps_the_values_of_its_last_save(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    save_at(manager, monkeypatch, datetime(2026, 11, 1, 9, 0), printTime=100)
    save_at(manager, monkeypatch, datetime(2026, 11, 1, 22, 0), printTime=200)
    save_at(manager, monkeypatch, datetime(2026, 11, 2, 8, 0), printTime=300)

    rows = usage_rows(tmp_path)
    assert [(row[1], json_value(row[2], "printTime")) for row in rows] == [
        ("2026-11-01", 200.0),
        ("2026-11-02", 300.0),
    ]
    stored = json_counters(rows[0][2])
    assert stored == {
        "printTime": 200.0,
        "powerOnTime": 9000.0,
        "prints": 0.0,
        "axisX": 1110.0,
        "axisY": 670.0,
        "axisZ": 12.4,
        "extrusion": 152.3,
        "heater:bed": 5400.0,
        "heater:tool0": 4000.0,
        "fan:fan": 1200.0,
        "fan:e0_nozzle_fan": 3000.0,
        "motor:a": 1780.0,
        "motor:b": 440.0,
    }


def json_counters(text):
    return json.loads(text)


def json_value(text, key):
    return json_counters(text)[key]


def test_the_baseline_is_the_last_save_before_the_window_start(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    save_at(manager, monkeypatch, datetime(2026, 10, 20, 18, 0), printTime=100)
    save_at(manager, monkeypatch, datetime(2026, 10, 28, 18, 0), printTime=200)
    save_at(manager, monkeypatch, datetime(2026, 11, 2, 18, 0), printTime=300)

    baseline = manager.loadUsageBaseline(datetime(2026, 10, 30))

    assert baseline["updated"] == datetime(2026, 10, 28, 18, 0)
    assert baseline["counters"]["printTime"] == 200.0


def test_without_an_older_save_the_baseline_is_the_oldest(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    save_at(manager, monkeypatch, datetime(2026, 11, 2, 18, 0), printTime=300)
    save_at(manager, monkeypatch, datetime(2026, 11, 5, 18, 0), printTime=400)

    baseline = manager.loadUsageBaseline(datetime(2026, 10, 30))

    assert baseline["updated"] == datetime(2026, 11, 2, 18, 0)
    assert baseline["counters"]["printTime"] == 300.0


def test_the_baseline_names_the_counters_added_after_it(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    save_at(manager, monkeypatch, datetime(2026, 10, 28, 18, 0), heaterTime={})
    save_at(manager, monkeypatch, datetime(2026, 11, 2, 18, 0), heaterTime={"bed": 60})
    save_at(manager, monkeypatch, datetime(2026, 11, 5, 18, 0), heaterTime={"bed": 90})

    baseline = manager.loadUsageBaseline(datetime(2026, 10, 30))

    assert baseline["added"] == {
        "heater:bed": {"updated": datetime(2026, 11, 2, 18, 0), "value": 60.0}
    }
    later = manager.loadUsageBaseline(datetime(2026, 11, 3))
    assert later["added"] == {}


def test_usage_days_of_each_instance_are_kept_apart(tmp_path, monkeypatch):
    k9 = open_manager(tmp_path, "K9")
    save_at(k9, monkeypatch, datetime(2026, 11, 2, 18, 0), printTime=300)
    u1 = open_manager(tmp_path, "U1")

    assert u1.loadUsageBaseline(datetime(2026, 11, 30)) is None
    save_at(u1, monkeypatch, datetime(2026, 11, 2, 19, 0), printTime=50)
    assert [row[0] for row in usage_rows(tmp_path)] == ["K9", "U1"]
    assert k9.loadUsageBaseline(datetime(2026, 11, 30))["counters"]["printTime"] == 300.0


# ~~ job and trip counters and scheme 6

TRIP_BASELINE = {
    "printTime": 1000,
    "axisX": 500.0,
    "axisY": 400.0,
    "axisZ": 10.0,
    "extrusion": [100.0],
    "heaterTime": {"bed": 2000},
}


def trip_entry(final=None):
    return {
        "startedAt": datetime(2026, 11, 29, 14, 2),
        "endedAt": datetime(2026, 11, 29, 14, 30) if final else None,
        "baseline": TRIP_BASELINE,
        "final": final,
    }


def test_no_trips_are_stored_yet(tmp_path):
    assert open_manager(tmp_path).loadTrips() == {}


def test_a_trip_and_a_job_round_trip(tmp_path):
    manager = open_manager(tmp_path)
    final = {**TRIP_BASELINE, "printTime": 2800}
    manager.saveTrip("a", trip_entry())
    manager.saveTrip("job", trip_entry(final))

    assert open_manager(tmp_path).loadTrips() == {
        "a": trip_entry(),
        "job": trip_entry(final),
    }


def test_saving_a_trip_again_updates_its_row(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveTrip("job", trip_entry())
    manager.saveTrip("job", trip_entry({**TRIP_BASELINE, "printTime": 1200}))

    assert manager.loadTrips()["job"]["final"]["printTime"] == 1200
    assert query(tmp_path, "SELECT COUNT(*) FROM mmpp_tripmodel") == [(1,)]


def test_trips_of_each_instance_are_kept_apart(tmp_path):
    open_manager(tmp_path, "K9").saveTrip("a", trip_entry())

    assert open_manager(tmp_path, "U1").loadTrips() == {}
    assert set(open_manager(tmp_path, "K9").loadTrips()) == {"a"}


def test_the_time_of_the_last_counter_save_is_known(tmp_path):
    manager = open_manager(tmp_path)
    assert manager.loadCountersUpdated() is None

    manager.saveCounters(VALUES)

    assert isinstance(manager.loadCountersUpdated(), datetime)


def test_a_scheme_5_database_gets_the_trip_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    taskId = manager.createTask(TASK)["id"]
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_tripmodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='5' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert [task["id"] for task in manager.loadTasks()] == [taskId]
    assert manager.loadTrips() == {}
    manager.saveTrip("b", trip_entry())
    assert set(manager.loadTrips()) == {"b"}


# ~~ printer setup


def test_the_printer_setup_is_kept_per_instance(tmp_path):
    manager = open_manager(tmp_path)
    assert manager.loadPrinterSetup() is None

    facts = {"connector": "moonraker", "tools": 4, "kinematics": {"value": "corexy"}}
    detectedAt = datetime(2026, 11, 30, 14, 2, 0)
    manager.savePrinterSetup(facts, detectedAt)
    manager.savePrinterSetup({**facts, "tools": 2}, detectedAt)
    assert manager.loadPrinterSetup() == {
        "facts": {**facts, "tools": 2},
        "detectedAt": detectedAt,
    }
    manager.close()

    other = DatabaseManager(str(tmp_path), "other")
    other.initialize()
    assert other.loadPrinterSetup() is None
    other.close()


def test_a_scheme_6_database_gets_the_printer_setup_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_printersetupmodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='6' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert manager.loadPrinterSetup() is None
    manager.savePrinterSetup({"connector": "serial"}, datetime(2026, 11, 30))
    assert manager.loadPrinterSetup()["facts"] == {"connector": "serial"}


# ~~ fan run time and scheme 8


def test_fan_time_is_one_row_per_fan(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters({**VALUES, "fanTime": {"fan": 10, "e1_fan": 20}})
    manager.saveCounters({**VALUES, "fanTime": {"fan": 11, "e1_fan": 20, "fan1": 5}})

    assert manager.loadCounters()["fanTime"] == {"fan": 11, "e1_fan": 20, "fan1": 5}
    assert query(
        tmp_path,
        "SELECT fan, seconds FROM mmpp_fantimemodel ORDER BY fan",
    ) == [("e1_fan", 20), ("fan", 11), ("fan1", 5)]


def test_fan_time_of_each_instance_is_kept_apart(tmp_path):
    open_manager(tmp_path, "K9").saveCounters(VALUES)
    u1 = open_manager(tmp_path, "U1")
    u1.saveCounters({**VALUES, "fanTime": {"e1_fan": 7}})

    assert open_manager(tmp_path, "K9").loadCounters()["fanTime"] == VALUES["fanTime"]
    assert u1.loadCounters()["fanTime"] == {"e1_fan": 7}


def test_a_scheme_7_database_gets_the_fan_time_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters({**VALUES, "fanTime": {}})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_fantimemodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='7' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == {**VALUES, "fanTime": {}}
    manager.saveCounters(VALUES)
    assert manager.loadCounters() == VALUES


# ~~ tool heads and scheme 9


def counter_columns(folder):
    return [row[1] for row in query(folder, "PRAGMA table_info(mmpp_countersmodel)")]


def make_scheme_8_database(
    folder, extrusion=152.3, instances=("K9",), keepNewParts=False
):
    """A database as scheme version 8 left it: extrusion of T0 in a counter column."""
    for instance in instances:
        manager = open_manager(folder, instance)
        manager.saveCounters(VALUES)
        manager.close()
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    with connection:
        if not keepNewParts:
            connection.execute("DROP TABLE mmpp_toolcountersmodel")
            connection.execute(
                "ALTER TABLE mmpp_countersmodel DROP COLUMN filamentChanges"
            )
        connection.execute(
            "ALTER TABLE mmpp_countersmodel ADD COLUMN extrusionT0 REAL NOT NULL DEFAULT "
            "0"
        )
        connection.execute("UPDATE mmpp_countersmodel SET extrusionT0 = ?", (extrusion,))
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='8' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()


def test_a_fresh_database_keeps_extrusion_per_tool_head(tmp_path):
    manager = open_manager(tmp_path)
    assert "extrusionT0" not in counter_columns(tmp_path)
    assert "filamentChanges" in counter_columns(tmp_path)

    values = {
        **VALUES,
        "extrusion": [152.3, 20.5, 0.0, 4.0],
        "toolChanges": [3, 4, 0, 1],
        "filamentChanges": 7,
    }
    manager.saveCounters(values)
    assert manager.loadCounters() == values
    assert query(
        tmp_path,
        "SELECT tool, extrusion, toolChanges FROM mmpp_toolcountersmodel ORDER BY tool",
    ) == [(0, 152.3, 3), (1, 20.5, 4), (2, 0.0, 0), (3, 4.0, 1)]


def test_tool_heads_of_each_instance_are_kept_apart(tmp_path):
    open_manager(tmp_path, "K9").saveCounters(VALUES)
    u1 = open_manager(tmp_path, "U1")
    u1.saveCounters({**VALUES, "extrusion": [1.0, 2.0], "toolChanges": [0, 1]})

    assert open_manager(tmp_path, "K9").loadCounters()["extrusion"] == [152.3]
    assert u1.loadCounters()["toolChanges"] == [0, 1]


def test_a_scheme_8_database_moves_the_extrusion_to_the_tool_heads(tmp_path, caplog):
    make_scheme_8_database(tmp_path, instances=("K9", "U1"))

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "extrusionT0" not in counter_columns(tmp_path)
    assert manager.loadCounters() == VALUES
    assert open_manager(tmp_path, "U1").loadCounters()["extrusion"] == [152.3]
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [(str(CURRENT_DATABASE_SCHEME_VERSION),)]


def test_the_scheme_9_upgrade_keeps_tool_heads_already_there(tmp_path):
    # Tool head rows and the filament change column left by an earlier attempt.
    make_scheme_8_database(tmp_path, extrusion=1.0, keepNewParts=True)

    manager = open_manager(tmp_path)

    assert "extrusionT0" not in counter_columns(tmp_path)
    assert manager.loadCounters() == VALUES


def test_a_failed_scheme_9_upgrade_leaves_the_counters_unreadable(tmp_path, monkeypatch):
    make_scheme_8_database(tmp_path)

    def broken(self):
        raise RuntimeError("disk full")

    monkeypatch.setattr(DatabaseManager, "_upgradeFrom8To9", broken)
    manager = open_manager(tmp_path)

    # TrackingService then writes nothing, so the old extrusion stays.
    with pytest.raises(OperationalError):
        manager.loadCounters()
    assert query(tmp_path, "SELECT extrusionT0 FROM mmpp_countersmodel") == [(152.3,)]


# ~~ motor travel and scheme 10


def test_a_scheme_9_database_gets_the_motor_travel_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters({**VALUES, "motorTravel": {}})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_motortravelmodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='9' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == {**VALUES, "motorTravel": {}}
    manager.saveCounters(VALUES)
    assert manager.loadCounters() == VALUES


def test_motor_travel_is_kept_per_motor_and_instance(tmp_path):
    k9 = open_manager(tmp_path, "K9")
    k9.saveCounters({**VALUES, "motorTravel": {"a": 1.0}})
    k9.saveCounters({**VALUES, "motorTravel": {"a": 2.0, "b": 3.0}})
    u1 = open_manager(tmp_path, "U1")
    u1.saveCounters({**VALUES, "motorTravel": {"a": 7.0}})

    assert open_manager(tmp_path, "K9").loadCounters()["motorTravel"] == {
        "a": 2.0,
        "b": 3.0,
    }
    assert u1.loadCounters()["motorTravel"] == {"a": 7.0}


# ~~ air filters and scheme 11


def test_a_scheme_10_database_gets_the_air_filter_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_airfiltermodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='10' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert manager.loadFilters() == []


def test_a_scheme_11_database_gets_the_maintenance_mode_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_maintenancemodemodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='11' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadCounters() == VALUES
    assert manager.loadMaintenanceMode() == {"active": False, "since": None, "user": None}


def test_the_maintenance_mode_is_kept_per_instance(tmp_path):
    manager = open_manager(tmp_path)
    since = datetime(2026, 12, 7, 14, 2, 0)
    manager.saveMaintenanceMode(True, since, "robby")
    manager.saveMaintenanceMode(True, since, "robby")
    manager.close()

    other = open_manager(tmp_path, "other")
    assert other.loadMaintenanceMode()["active"] is False
    other.close()

    manager = open_manager(tmp_path)
    assert manager.loadMaintenanceMode() == {
        "active": True,
        "since": since,
        "user": "robby",
    }
    manager.saveMaintenanceMode(False, since, None)
    assert manager.loadMaintenanceMode()["active"] is False


FILTER = {
    "name": "HEPA",
    "place": "lid",
    "source": "fan",
    "ref": "exhaust_fan",
    "manualOn": False,
}


def test_air_filters_are_stored_with_their_run_time(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    created = manager.createFilter(FILTER)

    assert created == {**FILTER, "id": "1", "seconds": 0}
    manager.saveCounters(
        {
            **VALUES,
            "filterTime": {"1": 3600},
            "filterBases": {"1": (50355.7, 1764347000.0)},
        }
    )
    manager.close()

    manager = open_manager(tmp_path)
    counters = manager.loadCounters()
    assert counters["filterTime"] == {"1": 3600}
    assert counters["filterBases"] == {"1": (50355.7, 1764347000.0)}
    assert manager.loadFilters() == [{**FILTER, "id": "1", "seconds": 3600}]


def test_changing_an_air_filter_keeps_its_run_time(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.createFilter(FILTER)
    manager.saveCounters(
        {**VALUES, "filterTime": {"1": 60}, "filterBases": {"1": (10.0, 20.0)}}
    )

    changed = manager.updateFilter(
        "1", {"name": "Carbon", "source": "manual", "ref": None}, forgetBase=True
    )

    assert changed["name"] == "Carbon"
    assert changed["seconds"] == 60
    assert manager.loadCounters()["filterBases"] == {}
    assert manager.updateFilter("7", {"name": "x"}) is None
    with pytest.raises(ValueError):
        manager.updateFilter("1", {"seconds": 0})


def test_a_deleted_air_filter_stays_gone_and_its_id_is_not_given_again(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.createFilter(FILTER)
    manager.createFilter({**FILTER, "name": "Carbon"})

    assert manager.deleteFilter("2") is True
    assert manager.deleteFilter("2") is False
    # A save that still holds the deleted filter does not bring it back.
    manager.saveCounters({**VALUES, "filterTime": {"1": 5, "2": 9}})
    assert manager.loadCounters()["filterTime"] == {"1": 5}
    assert [entry["id"] for entry in manager.loadFilters()] == ["1"]

    assert manager.createFilter(FILTER)["id"] == "3"


def test_air_filters_are_kept_apart_per_instance(tmp_path):
    first = open_manager(tmp_path, "K9")
    first.saveCounters(VALUES)
    first.createFilter(FILTER)
    first.close()

    second = open_manager(tmp_path, "U1")
    second.saveCounters(VALUES)
    assert second.loadFilters() == []
    assert second.loadCounters()["filterTime"] == {}
    assert second.updateFilter("1", {"name": "x"}) is None
    assert second.deleteFilter("1") is False


def log_columns(folder):
    return [
        row[1] for row in query(folder, "PRAGMA table_info(mmpp_maintenancelogmodel)")
    ]


def test_a_scheme_12_database_gets_the_formatted_note_columns(tmp_path, caplog):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("swapped"), {})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        for column in ("notesDelta", "notesHtml", "parts"):
            connection.execute(
                "ALTER TABLE mmpp_maintenancetaskmodel DROP COLUMN %s" % column
            )
        for column in ("noteDelta", "noteHtml", "parts"):
            connection.execute(
                "ALTER TABLE mmpp_maintenancelogmodel DROP COLUMN %s" % column
            )
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='12' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert {"notesDelta", "notesHtml"} <= set(task_columns(tmp_path))
    assert {"noteDelta", "noteHtml"} <= set(log_columns(tmp_path))
    # Older notes stay plain text.
    assert manager.loadTasks() == [{**TASK, "parts": [], "id": taskId}]
    assert manager.loadLog()[0]["note"] == "swapped"
    assert manager.loadLog()[0]["noteHtml"] == ""


def test_formatted_notes_round_trip(tmp_path):
    manager = open_manager(tmp_path)
    formatted = {
        "notes": "brass",
        "notesDelta": '{"ops":[{"insert":"brass\\n"}]}',
        "notesHtml": "<p><strong>brass</strong></p>",
    }
    taskId = manager.createTask({**TASK, **formatted})["id"]
    manager.markTaskDone(
        taskId,
        {},
        {
            **entry("new"),
            "noteDelta": '{"ops":[{"insert":"new\\n"}]}',
            "noteHtml": "<p><em>new</em></p>",
        },
        {},
    )

    task = open_manager(tmp_path).loadTasks()[0]
    assert {key: task[key] for key in formatted} == formatted
    log = manager.loadLog()[0]
    assert (log["noteDelta"], log["noteHtml"]) == (
        '{"ops":[{"insert":"new\\n"}]}',
        "<p><em>new</em></p>",
    )


def test_a_scheme_13_database_gets_the_part_columns(tmp_path, caplog):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("swapped"), {})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_maintenancetaskmodel DROP COLUMN parts")
        connection.execute("ALTER TABLE mmpp_maintenancelogmodel DROP COLUMN parts")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='13' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "parts" in task_columns(tmp_path)
    assert "parts" in log_columns(tmp_path)
    # Older tasks and log entries have no parts.
    assert manager.loadTasks() == [{**TASK, "parts": [], "id": taskId}]
    assert manager.loadLog()[0]["parts"] == []
    # The new columns take parts like any other field.
    parts = [{"name": "PTFE tube", "quantity": 0.5, "ref": ""}]
    assert manager.updateTask(taskId, {"parts": parts})["parts"] == parts


def test_parts_round_trip_in_tasks_and_the_log(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    used = [
        {"name": "Nozzle 0.4", "quantity": 2.0, "ref": "https://example.com/nozzle"},
        {"name": "Thermal paste", "quantity": 1.0, "ref": ""},
    ]

    manager.markTaskDone(taskId, {}, entry("swapped", parts=used), {})
    manager.close()

    manager = open_manager(tmp_path)
    assert manager.loadTasks()[0]["parts"] == TASK["parts"]
    assert manager.loadLog()[0]["parts"] == used


def test_a_damaged_part_list_reads_as_no_parts(tmp_path):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("swapped"), {})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("UPDATE mmpp_maintenancetaskmodel SET parts='[{broken'")
        connection.execute("UPDATE mmpp_maintenancelogmodel SET parts='{\"name\": 1}'")
    connection.close()

    manager = open_manager(tmp_path)
    assert manager.loadTasks()[0]["parts"] == []
    assert manager.loadLog()[0]["parts"] == []


# ~~ tracked parts

PART = {
    "name": "Nozzle 0.4",
    "ref": "E3D-V6-04",
    "notes": "",
    "notesDelta": "",
    "notesHtml": "",
    "status": "installed",
    "place": "tool0",
    "quantity": 1,
    "periods": [
        {"place": "tool0", "from": 1.0, "to": None, "baseline": {"printTime": 5}}
    ],
    "bedTypes": [],
    "guides": [],
    "vendor": "Shop",
    "purchasedAt": 1700000000.0,
    "price": 24.9,
    "lifetime": 1800000.0,
    "lifetimeMetric": "printTime",
}


def stored(part):
    return {key: value for key, value in part.items() if key not in ("id", "created")}


def test_parts_round_trip_and_stay_per_instance(tmp_path):
    manager = open_manager(tmp_path)
    part = manager.createPart(PART)
    manager.close()

    assert part["id"] == 1
    assert stored(open_manager(tmp_path).loadParts()[0]) == PART
    assert open_manager(tmp_path, "U1").loadParts() == []


def test_a_deleted_part_keeps_its_number(tmp_path):
    manager = open_manager(tmp_path)
    first = manager.createPart(PART)["id"]
    closed = [{**PART["periods"][0], "to": 2.0, "metrics": {"printTime": 3.0}}]

    assert manager.deletePart(
        first, {"status": "stock", "place": None, "periods": closed}
    )
    assert not manager.deletePart(first)
    assert manager.loadParts() == []
    assert manager.createPart(PART)["id"] == first + 1
    assert query(tmp_path, "SELECT status FROM mmpp_partmodel WHERE databaseId=1") == [
        ("stock",)
    ]


def test_unknown_part_fields_are_refused(tmp_path):
    manager = open_manager(tmp_path)
    with pytest.raises(ValueError):
        manager.createPart({**PART, "colour": "red"})


def test_a_damaged_period_list_reads_as_none(tmp_path):
    manager = open_manager(tmp_path)
    manager.createPart(PART)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("UPDATE mmpp_partmodel SET periods='{broken'")
    connection.close()

    assert open_manager(tmp_path).loadParts()[0]["periods"] == []


def test_change_parts_moves_the_tasks_of_the_replaced_part(tmp_path):
    manager = open_manager(tmp_path)
    old = manager.createPart(PART)["id"]
    spare = manager.createPart({**PART, "status": "stock", "place": None, "periods": []})
    onOld = manager.createTask(
        {**TASK, "counter": "part:%d:extrusion" % old, "alertedStatus": "due"}
    )
    other = manager.createTask({**TASK, "counter": "part:%d1:extrusion" % old})

    result = manager.changeParts(
        {
            "update": [
                (old, {"status": "retired", "place": None}),
                (spare["id"], {"status": "installed", "place": "tool0"}),
            ],
            "retarget": (old, spare["id"]),
        }
    )

    assert [part["status"] for part in result["parts"]] == ["retired", "installed"]
    assert [task["id"] for task in result["tasks"]] == [onOld["id"]]
    moved = result["tasks"][0]
    assert moved["counter"] == "part:%d:extrusion" % spare["id"]
    assert (moved["reference"], moved["alertedStatus"]) == (0.0, "ok")
    assert manager.loadTasks()[1]["counter"] == other["counter"]


def test_a_failed_part_change_writes_nothing(tmp_path):
    manager = open_manager(tmp_path)
    old = manager.createPart(PART)["id"]

    with pytest.raises(KeyError):
        manager.changeParts(
            {"update": [(old, {"status": "retired"}), (99, {"status": "installed"})]}
        )

    assert manager.loadParts()[0]["status"] == "installed"


def test_a_part_change_deletes_parts_or_nothing(tmp_path):
    manager = open_manager(tmp_path)
    first = manager.createPart(PART)["id"]
    second = manager.createPart(PART)["id"]

    with pytest.raises(KeyError):
        manager.changeParts({"delete": [second, 99]})
    assert len(manager.loadParts()) == 2

    result = manager.changeParts(
        {"update": [(first, {"name": "Belt"})], "delete": [second]}
    )
    assert [part["name"] for part in result["parts"]] == ["Belt"]
    assert [part["id"] for part in manager.loadParts()] == [first]


def test_a_part_change_adds_further_parts_after_the_created_one(tmp_path):
    manager = open_manager(tmp_path)
    result = manager.changeParts(
        {"create": PART, "add": [{**PART, "name": "Two"}, {**PART, "name": "Three"}]}
    )
    assert result["createdId"] == 1
    assert [(part["id"], part["name"]) for part in result["parts"]] == [
        (1, PART["name"]),
        (2, "Two"),
        (3, "Three"),
    ]


def test_done_with_a_part_swap_logs_the_new_part(tmp_path):
    manager = open_manager(tmp_path)
    old = manager.createPart(PART)["id"]
    taskId = manager.createTask({**TASK, "counter": "part:%d:extrusion" % old})["id"]
    swap = {
        "place": "tool0",
        "outTo": "retired",
        "out": {"id": old, "name": "Nozzle 0.4"},
        "in": {"id": None, "name": "Nozzle 0.4"},
    }
    plan = {
        "update": [(old, {"status": "retired", "place": None})],
        "create": {**PART, "periods": []},
        "retarget": (old, None),
    }

    task, result = manager.markTaskDoneWithParts(
        taskId,
        {"since": datetime(2026, 12, 1)},
        entry("new nozzle", partSwap=swap),
        {},
        plan,
    )

    newId = result["createdId"]
    assert newId == old + 1
    assert task["counter"] == "part:%d:extrusion" % newId
    assert task["reference"] == 0.0
    logged = manager.loadLog()[0]["partSwap"]
    assert logged["in"] == {"id": newId, "name": "Nozzle 0.4"}
    assert logged["out"] == {"id": old, "name": "Nozzle 0.4"}


def test_done_with_a_part_swap_of_a_missing_task_writes_nothing(tmp_path):
    manager = open_manager(tmp_path)
    old = manager.createPart(PART)["id"]
    plan = {"update": [(old, {"status": "retired", "place": None})]}

    assert manager.markTaskDoneWithParts(99, {}, entry(), {}, plan) == (None, None)
    assert manager.loadParts()[0]["status"] == "installed"
    assert manager.loadLog() == []


def test_a_scheme_14_database_gets_the_part_table(tmp_path, caplog):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("swapped"), {})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_partmodel")
        connection.execute("ALTER TABLE mmpp_maintenancelogmodel DROP COLUMN partSwap")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='14' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "partSwap" in log_columns(tmp_path)
    assert manager.loadLog()[0]["partSwap"] is None
    assert manager.createPart(PART)["id"] == 1


def test_a_scheme_15_database_gets_the_print_counter_and_plate_types(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.createPart({**PART, "status": "stock", "place": None, "periods": []})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_countersmodel DROP COLUMN prints")
        connection.execute("ALTER TABLE mmpp_partmodel DROP COLUMN bedTypes")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='15' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "prints" in counter_columns(tmp_path)
    assert manager.loadCounters()["prints"] == 0
    assert manager.loadParts()[0]["bedTypes"] == []


def test_a_scheme_21_database_gets_the_power_on_time(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.saveCounters(VALUES)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_countersmodel DROP COLUMN powerOnTime")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='21' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "powerOnTime" in counter_columns(tmp_path)
    assert manager.loadCounters() == {**VALUES, "powerOnTime": 0}


def test_a_scheme_22_database_gets_print_time_and_prints_per_head(tmp_path, caplog):
    several = {**VALUES, "extrusion": [152.3, 20.0], "toolChanges": [1, 1], "prints": 3}
    manager = open_manager(tmp_path)
    manager.saveCounters(several)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        for column in ("printTime", "prints"):
            connection.execute(
                "ALTER TABLE mmpp_toolcountersmodel DROP COLUMN %s" % column
            )
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='22' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %d"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    # Nothing is counted apart until the tracking service does.
    assert manager.loadCounters() == several


def test_print_time_and_prints_per_head_round_trip(tmp_path):
    values = {
        **VALUES,
        "extrusion": [152.3, 20.0],
        "toolChanges": [1, 1],
        "toolPrintTime": [3000, 600],
        "toolPrints": [2, 1],
    }
    manager = open_manager(tmp_path)
    manager.saveCounters(values)
    assert manager.loadCounters() == values

    # A head added later goes on from the counters of the whole printer.
    manager.saveCounters({**values, "extrusion": [152.3, 20.0, 0.0], "prints": 3})
    loaded = manager.loadCounters()
    assert loaded["toolPrintTime"] == [3000, 600, VALUES["printTime"]]
    assert loaded["toolPrints"] == [2, 1, 3]


def test_prints_and_plate_types_round_trip(tmp_path):
    manager = open_manager(tmp_path)
    manager.saveCounters({**VALUES, "prints": 42})
    part = manager.createPart({**PART, "bedTypes": ["Textured PEI Plate", "Satin"]})
    manager.close()

    manager = open_manager(tmp_path)
    assert manager.loadCounters()["prints"] == 42
    assert manager.loadParts()[0]["bedTypes"] == ["Textured PEI Plate", "Satin"]
    assert manager.updatePart(part["id"], {"bedTypes": []})["bedTypes"] == []


def test_a_damaged_plate_type_list_reads_as_none(tmp_path):
    manager = open_manager(tmp_path)
    manager.createPart(PART)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("UPDATE mmpp_partmodel SET bedTypes='[\"ok\", 3, {broken'")
    connection.close()

    assert open_manager(tmp_path).loadParts()[0]["bedTypes"] == []


def test_usage_before_a_moment(tmp_path, monkeypatch):
    manager = open_manager(tmp_path)
    assert manager.loadUsageBefore(datetime(2026, 12, 1)) is None
    save_at(manager, monkeypatch, datetime(2026, 11, 29, 20), printTime=100)
    save_at(manager, monkeypatch, datetime(2026, 12, 2, 20), printTime=300)

    # Unlike the baseline of the forecast, nothing before means nothing counted.
    assert manager.loadUsageBefore(datetime(2026, 11, 29)) is None
    assert manager.loadUsageBefore(datetime(2026, 12, 1))["printTime"] == 100
    assert manager.loadUsageBefore(datetime(2026, 12, 3))["printTime"] == 300


# ~~ guides and scheme 17

GUIDE = {
    "title": "Hotend manual",
    "url": "https://example.com/hotend.pdf",
    "kind": "manual",
    "notes": "",
    "notesDelta": "",
    "notesHtml": "",
}


def test_guides_round_trip_and_stay_per_instance(tmp_path):
    manager = open_manager(tmp_path)
    guide = manager.createGuide(GUIDE)
    other = open_manager(tmp_path, "U1")

    assert {k: v for k, v in guide.items() if k not in ("id", "created")} == GUIDE
    assert [item["id"] for item in manager.loadGuides()] == [guide["id"]]
    assert other.loadGuides() == []
    assert other.updateGuide(guide["id"], {"title": "x"}) is None
    assert other.deleteGuide(guide["id"]) is None
    assert manager.updateGuide(guide["id"], {"title": "Manual"})["title"] == "Manual"


def test_deleting_a_guide_takes_it_off_tasks_and_parts(tmp_path):
    manager = open_manager(tmp_path)
    first = manager.createGuide(GUIDE)["id"]
    second = manager.createGuide({**GUIDE, "title": "Video"})["id"]
    task = manager.createTask({**TASK, "guides": [second, first]})
    untouched = manager.createTask({**TASK, "guides": [second]})
    part = manager.createPart({**PART, "guides": [first]})

    result = manager.deleteGuide(first)

    assert [item["id"] for item in result["tasks"]] == [task["id"]]
    assert result["tasks"][0]["guides"] == [second]
    assert [item["id"] for item in result["parts"]] == [part["id"]]
    assert result["parts"][0]["guides"] == []
    tasks = {item["id"]: item for item in manager.loadTasks()}
    assert tasks[task["id"]]["guides"] == [second]
    assert tasks[untouched["id"]]["guides"] == [second]
    assert manager.loadParts()[0]["guides"] == []
    assert [item["id"] for item in manager.loadGuides()] == [second]


def test_a_scheme_16_database_gets_the_guide_columns(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.createTask({key: value for key, value in TASK.items() if key != "guides"})
    manager.createPart(
        {
            **{key: value for key, value in PART.items() if key not in PURCHASE_ALL},
            "status": "stock",
            "place": None,
            "periods": [],
        }
    )
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_maintenancetaskmodel DROP COLUMN guides")
        connection.execute("ALTER TABLE mmpp_partmodel DROP COLUMN guides")
        connection.execute("DROP TABLE mmpp_guidemodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='16' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert "guides" in task_columns(tmp_path)
    assert manager.loadTasks()[0]["guides"] == []
    assert manager.loadParts()[0]["guides"] == []
    assert manager.createGuide(GUIDE)["id"] == 1


PURCHASE_COLUMNS = ("vendor", "purchasedAt", "price", "lifetime", "lifetimeMetric")
PURCHASE_ALL = ("guides",) + PURCHASE_COLUMNS


def part_columns(tmp_path):
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    try:
        return {row[1] for row in connection.execute("PRAGMA table_info(mmpp_partmodel)")}
    finally:
        connection.close()


def test_a_scheme_17_database_gets_the_purchase_columns(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.createPart(
        {
            **{key: value for key, value in PART.items() if key not in PURCHASE_COLUMNS},
            "status": "stock",
            "place": None,
            "periods": [],
        }
    )
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        for column in PURCHASE_COLUMNS:
            connection.execute("ALTER TABLE mmpp_partmodel DROP COLUMN " + column)
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='17' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert set(PURCHASE_COLUMNS) <= part_columns(tmp_path)
    part = manager.loadParts()[0]
    assert part["vendor"] == ""
    assert part["price"] is None and part["lifetime"] is None
    assert part["purchasedAt"] is None and part["lifetimeMetric"] is None
    manager.close()


def test_a_scheme_18_database_gets_the_log_user_column(tmp_path, caplog):
    manager = open_manager(tmp_path)
    taskId = manager.createTask(TASK)["id"]
    manager.markTaskDone(taskId, {}, entry("old"), {})
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_maintenancelogmodel DROP COLUMN user")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='18' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert manager.loadLog()[0]["user"] is None
    manager.markTaskDone(taskId, {}, entry("new", user="alice"), {})
    assert [e["user"] for e in manager.loadLog()] == ["alice", None]
    manager.close()


def test_a_scheme_20_database_gets_the_part_quantity(tmp_path, caplog):
    manager = open_manager(tmp_path)
    manager.createPart(PART)
    manager.close()
    connection = sqlite3.connect(os.path.join(str(tmp_path), DATABASE_FILE_NAME))
    with connection:
        connection.execute("ALTER TABLE mmpp_partmodel DROP COLUMN quantity")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='20' WHERE "
            "key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert (
        "Upgraded the counter database to scheme version %s"
        % CURRENT_DATABASE_SCHEME_VERSION
        in caplog.text
    )
    assert stored(manager.loadParts()[0]) == PART
    spare = {**PART, "status": "stock", "place": None, "periods": [], "quantity": 5}
    assert manager.createPart(spare)["quantity"] == 5
    manager.close()


# ~~ history search


def logged_tasks(manager):
    """Three tasks done on different days; returns their ids."""
    nozzle = manager.createTask(TASK)["id"]
    belts = manager.createTask({**TASK, "name": "Belts", "parts": []})["id"]
    wiper = manager.createTask({**TASK, "name": "Düsenwischer", "parts": []})["id"]
    manager.markTaskDone(
        nozzle,
        {},
        entry(
            "brass worn",
            datetime(2026, 11, 1),
            parts=[{"name": "Düse 0.4", "quantity": 1.0, "ref": "E3D-V6"}],
            user="alice",
        ),
        {},
    )
    manager.markTaskDone(belts, {}, entry("tensioned", datetime(2026, 11, 5)), {})
    manager.markTaskDone(
        wiper,
        {},
        entry(
            "",
            datetime(2026, 11, 9),
            partSwap={
                "place": "tool0",
                "outTo": "retired",
                "out": {"id": 3, "name": "Silikon"},
                "in": {"id": 4, "name": "Silikon"},
            },
            user="bob",
        ),
        {},
    )
    manager.markTaskDone(nozzle, {}, entry("again", datetime(2026, 11, 12)), {})
    return nozzle, belts, wiper


def notes(entries):
    return [entry["note"] for entry in entries]


def test_the_log_search_pages_newest_first_with_a_total(tmp_path):
    manager = open_manager(tmp_path)
    logged_tasks(manager)

    entries, total = manager.searchLog(limit=2)
    assert (notes(entries), total) == (["again", ""], 4)
    entries, total = manager.searchLog(limit=2, offset=2)
    assert (notes(entries), total) == (["tensioned", "brass worn"], 4)
    entries, total = manager.searchLog(limit=None, offset=3)
    assert (notes(entries), total) == (["brass worn"], 4)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("BRASS", ["brass worn"]),
        ("düse", ["", "brass worn"]),  # wiper task name and a part name
        ("DÜSE 0.4", ["brass worn"]),
        ("e3d-v6", ["brass worn"]),
        ("alice", ["brass worn"]),
        ("#4", [""]),
        ("silikon", [""]),
        ("belts", ["tensioned"]),
        ("nothing like it", []),
        ("  ", ["again", "", "tensioned", "brass worn"]),
    ],
)
def test_the_log_search_finds_task_note_user_and_parts(tmp_path, text, expected):
    manager = open_manager(tmp_path)
    logged_tasks(manager)

    entries, total = manager.searchLog(limit=None, query=text)

    assert notes(entries) == expected
    assert total == len(expected)


def test_the_log_search_pages_matches(tmp_path):
    manager = open_manager(tmp_path)
    logged_tasks(manager)

    entries, total = manager.searchLog(limit=1, offset=1, query="e")

    assert total == 4
    assert notes(entries) == [""]


def test_the_log_search_filters_by_task_and_span(tmp_path):
    manager = open_manager(tmp_path)
    nozzle, belts, _ = logged_tasks(manager)

    entries, total = manager.searchLog(taskKey="id:%d" % nozzle)
    assert (notes(entries), total) == (["again", "brass worn"], 2)
    entries, total = manager.searchLog(
        start=datetime(2026, 11, 2), end=datetime(2026, 11, 12)
    )
    assert (notes(entries), total) == (["", "tensioned"], 2)
    entries, _ = manager.searchLog(taskKey="id:%d" % belts, query="brass")
    assert entries == []


def test_the_log_search_finds_entries_without_a_task_id_by_name(tmp_path):
    manager = open_manager(tmp_path)
    logged_tasks(manager)
    with manager._database.connection_context():
        manager._database.execute_sql(
            "UPDATE mmpp_maintenancelogmodel SET taskId = NULL WHERE note = 'tensioned'"
        )

    entries, _ = manager.searchLog(taskKey="name:Belts")
    assert notes(entries) == ["tensioned"]
    assert {"key": "name:Belts", "name": "Belts"} in manager.logTaskOptions()


@pytest.mark.parametrize("key", ["task:1", "id:x", "1"])
def test_an_unknown_task_key_is_refused(tmp_path, key):
    manager = open_manager(tmp_path)

    with pytest.raises(ValueError):
        manager.searchLog(taskKey=key)


def test_the_log_task_options_carry_the_newest_name(tmp_path):
    manager = open_manager(tmp_path)
    nozzle, belts, wiper = logged_tasks(manager)
    manager.updateTask(nozzle, {"name": "Nozzle 0.6"})
    manager.markTaskDone(nozzle, {}, entry("renamed", datetime(2026, 11, 20)), {})

    assert manager.logTaskOptions() == [
        {"key": "id:%d" % belts, "name": "Belts"},
        {"key": "id:%d" % wiper, "name": "Düsenwischer"},
        {"key": "id:%d" % nozzle, "name": "Nozzle 0.6"},
    ]
    assert open_manager(tmp_path, "U1").logTaskOptions() == []


def test_the_newest_log_entry_of_each_task_counts_by_done_date(tmp_path):
    manager = open_manager(tmp_path)
    nozzle, belts, _ = logged_tasks(manager)
    # Logged last, but backdated before the other two.
    manager.markTaskDone(belts, {}, entry("backdated", datetime(2026, 10, 1)), {})

    newest = manager.newestLogIds([nozzle, belts, 99])
    log = {entry["id"]: entry["note"] for entry in manager.loadLog()}

    assert {taskId: log[logId] for taskId, logId in newest.items()} == {
        nozzle: "again",
        belts: "tensioned",
    }
    assert manager.newestLogIds([]) == {}


def test_the_log_counter_keys_are_listed_once(tmp_path):
    manager = open_manager(tmp_path)
    logged_tasks(manager)
    taskId = manager.createTask({**TASK, "counter": None, "interval": None})["id"]
    manager.markTaskDone(taskId, {}, entry("days only", counter=None), {})
    manager.markTaskDone(
        taskId, {}, entry("print", counter="printTime", counterUsed=5.0), {}
    )

    assert manager.logCounterKeys() == ["printTime"]
