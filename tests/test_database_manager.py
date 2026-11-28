"""Tests for the SQLite storage of the counters."""

import logging
import os
import sqlite3
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    DATABASE_FILE_NAME,
    DatabaseManager,
)

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55, 789217),
    "printTime": 3600,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "heaterTime": {"bed": 5400, "tool0": 4000},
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
            "UPDATE mmpp_pluginmetadatamodel SET value='99' WHERE key='databaseSchemeVersion'"
        )
    connection.close()

    with caplog.at_level(logging.WARNING):
        open_manager(tmp_path)

    assert "scheme version 99" in caplog.text


# ~~ heater on-time and scheme 2


def make_scheme_1_database(folder):
    """A database as scheme version 1 left it: counters, but no heater time table."""
    open_manager(folder).saveCounters({**VALUES, "heaterTime": {}})
    connection = sqlite3.connect(os.path.join(str(folder), DATABASE_FILE_NAME))
    with connection:
        connection.execute("DROP TABLE mmpp_heatertimemodel")
        connection.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='1' WHERE key='databaseSchemeVersion'"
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

    assert open_manager(tmp_path, "K9").loadCounters()["heaterTime"] == VALUES["heaterTime"]
    assert u1.loadCounters()["heaterTime"] == {"tool0": 7}


def test_a_scheme_1_database_is_upgraded_and_keeps_its_counters(tmp_path, caplog):
    make_scheme_1_database(tmp_path)

    with caplog.at_level(logging.INFO):
        manager = open_manager(tmp_path)

    assert "Upgraded the counter database to scheme version 2" in caplog.text
    assert manager.loadCounters() == {**VALUES, "heaterTime": {}}
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [("2",)]
    manager.saveCounters(VALUES)
    assert manager.loadCounters() == VALUES


def test_a_failed_upgrade_keeps_the_old_version(tmp_path, monkeypatch, caplog):
    make_scheme_1_database(tmp_path)

    def broken(self):
        raise RuntimeError("disk full")

    monkeypatch.setattr(DatabaseManager, "_upgradeFrom1To2", broken)
    with caplog.at_level(logging.ERROR):
        open_manager(tmp_path)

    assert "from scheme version 1 failed" in caplog.text
    assert query(
        tmp_path,
        "SELECT value FROM mmpp_pluginmetadatamodel WHERE key='databaseSchemeVersion'",
    ) == [("1",)]
