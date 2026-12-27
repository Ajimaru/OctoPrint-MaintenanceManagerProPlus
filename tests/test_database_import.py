"""Importing a whole database file or SQL dump in place of an instance's data, and the
copies made for that. A second SQLite file stands in for the external database."""

import hashlib
import importlib
import os
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest
from peewee import IntegrityError, SqliteDatabase

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    DATABASE_FILE_NAME,
    STATUS_NEWER,
    DatabaseManager,
    DatabaseRefused,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
from octoprint_MaintenanceManagerProPlus.utils import dbcopy
from tests.test_database_external import (
    FakeServer,
    external_manager,
    set_scheme_version,
)
from tests.test_database_manager import (
    FILTER,
    GUIDE,
    PART,
    TASK,
    VALUES,
    entry,
    make_scheme_8_database,
    open_manager,
)
from tests.test_dbdump import dump_file

database_module = importlib.import_module(
    "octoprint_MaintenanceManagerProPlus.DatabaseManager"
)
TABLES = [model._meta.table_name for model in dbcopy.COPY_ORDER]
IMPORTED = [model._meta.table_name for model in dbcopy.DELETED_MODELS]


def fill(manager, offset=0):
    """Data of every kind, each reference used once; offset moves the numbers."""
    for _ in range(offset):
        manager.createGuide({**GUIDE, "title": "filler"})
        manager.deletePart(manager.createPart(PART)["id"])
        manager.deleteFilter(manager.createFilter(FILTER)["id"])
    guide = manager.createGuide(GUIDE)["id"]
    airFilter = manager.createFilter(FILTER)["id"]
    part = manager.createPart({**PART, "guides": [guide]})["id"]
    gone = manager.createPart({**PART, "name": "Gone"})["id"]
    manager.deletePart(gone)
    task = manager.createTask(
        {**TASK, "counter": "part:%s:printTime" % part, "guides": [guide]}
    )["id"]
    manager.createTask({**TASK, "name": "Filter", "counter": "filter:%s" % airFilter})
    manager.saveCounters({**VALUES, "filterTime": {airFilter: 50}})
    swap = {
        "place": "tool0",
        "outTo": "retired",
        "out": {"id": gone, "name": "Gone"},
        "in": {"id": part, "name": "Nozzle 0.4"},
    }
    manager.markTaskDone(
        task, {}, entry(note="a;\u2028b\x85'c'", partSwap=swap), {"part:%s" % part: 1}
    )
    manager.saveTrip(
        "a",
        {
            "startedAt": datetime.now(),
            "endedAt": None,
            "baseline": {"filterTime": {airFilter: 10}},
            "final": None,
        },
    )
    manager.savePrinterSetup({"instance": manager.instanceName}, datetime.now())
    manager.saveMaintenanceMode(True, datetime.now(), manager.instanceName)
    return {"part": part, "filter": int(airFilter)}


def rows(path, name, tables=TABLES):
    """Every stored row of an instance, as it is on disk."""
    with closing(sqlite3.connect(str(path))) as database:
        return {
            table: database.execute(
                "SELECT * FROM %s WHERE instanceName = ? ORDER BY databaseId" % table,
                (name,),
            ).fetchall()
            for table in tables
        }


def checkReferences(manager):
    """Whether every reference leads to the row it named in fill()."""
    (guide,) = [row for row in manager.loadGuides() if row["title"] == GUIDE["title"]]
    (part,) = manager.loadParts()
    (airFilter,) = manager.loadFilters()
    tasks = {task["name"]: task for task in manager.loadTasks()}
    assert set(tasks) == {"Nozzle", "Filter"}
    assert tasks["Nozzle"]["counter"] == "part:%s:printTime" % part["id"]
    assert tasks["Nozzle"]["guides"] == part["guides"] == [guide["id"]]
    assert tasks["Filter"]["counter"] == "filter:%s" % airFilter["id"]
    counters = manager.loadCounters()
    assert counters["filterTime"] == {airFilter["id"]: 50}
    assert counters["printTime"] == VALUES["printTime"]
    (done,) = manager.loadLog()
    assert done["taskId"] == tasks["Nozzle"]["id"]
    assert done["note"] == "a;\u2028b\x85'c'"
    names = {row[0]: row[1] for row in manager.loadNames()["parts"]}
    for side in ("in", "out"):
        assert names[done["partSwap"][side]["id"]] == done["partSwap"][side]["name"]
    assert manager.loadTrips()["a"]["baseline"] == {"filterTime": {airFilter["id"]: 10}}


def digest(path):
    with open(path, "rb") as source:
        return hashlib.sha256(source.read()).hexdigest()


def change(replace):
    return replace()


@pytest.fixture
def uploaded(tmp_path):
    """The database file of a printer K9 that shares it with a P1."""
    folder = tmp_path / "source"
    folder.mkdir()
    fill(open_manager(folder, "P1"))
    fill(open_manager(folder, "K9"), offset=2)
    return folder / DATABASE_FILE_NAME


# After the uploaded file: the models are bound to the database opened last.
@pytest.fixture
def own(tmp_path, uploaded):
    """The database in use, of a K9 that shares it with a U1."""
    folder = tmp_path / "own"
    folder.mkdir()
    fill(open_manager(folder, "U1"))
    manager = open_manager(folder, "K9")
    manager.createTask({**TASK, "name": "Old", "counter": "printTime"})
    manager.savePrinterSetup({"instance": "mine"}, datetime.now())
    return manager


@pytest.fixture
def external(tmp_path, uploaded):
    """The same in an external database."""
    server = FakeServer(str(tmp_path / "external.db"))
    other = external_manager(tmp_path, server, name="U1", instanceId="id-u1")
    other.initialize()
    fill(other)
    manager = external_manager(tmp_path, server)
    manager.initialize()
    manager.createTask({**TASK, "name": "Old", "counter": "printTime"})
    manager.savePrinterSetup({"instance": "mine"}, datetime.now())
    manager.server = server
    return manager


def dumped(tmp_path, source, edit=lambda text: text):
    path = tmp_path / "upload.sql"
    path.write_bytes(edit(dump_file(source)).encode("utf-8"))
    return path


# ~~ database file


def test_a_database_file_takes_the_place_of_the_own_rows(own, uploaded):
    others = rows(own.fileLocation, "U1")
    before = digest(uploaded)

    result = own.importFile(str(uploaded), change)

    assert result["counts"] == {"tasks": 2, "parts": 1, "history": 1}
    checkReferences(own)
    assert rows(own.fileLocation, "U1") == others
    assert rows(own.fileLocation, "P1") == {table: [] for table in TABLES}
    # The printer and its maintenance mode stay as they are.
    assert own.loadPrinterSetup()["facts"] == {"instance": "mine"}
    assert own.loadMaintenanceMode()["active"] is False
    # The file itself is only read.
    assert digest(uploaded) == before
    # Again from disk.
    checkReferences(open_manager(own.dataFolder, "K9"))


def test_the_own_export_comes_back_with_the_numbers_of_now(own, tmp_path):
    own.deleteTask(own.loadTasks()[0]["id"])
    old = fill(own, offset=1)
    copy = tmp_path / "copy.db"
    own.exportFile(str(copy))
    # Deleted and made later: neither is in the file.
    later = own.createFilter({**FILTER, "name": "later"})["id"]

    maps = own.importFile(str(copy), change)["maps"]

    checkReferences(own)
    assert maps[dbcopy.PART][old["part"]] == own.loadParts()[0]["id"]
    assert str(maps[dbcopy.FILTER][old["filter"]]) == own.loadFilters()[0]["id"]
    assert int(later) not in maps[dbcopy.FILTER]


def test_nothing_of_another_file_is_taken_for_an_own_row(own, uploaded):
    old = fill(own)

    maps = own.importFile(str(uploaded), change)["maps"]

    assert old["part"] not in maps[dbcopy.PART]
    assert old["filter"] not in maps[dbcopy.FILTER]


def test_the_only_other_instance_of_a_file_moves_here(own, tmp_path):
    folder = tmp_path / "moved"
    folder.mkdir()
    fill(open_manager(folder, "Old printer"))
    own._database.bind(database_module.MODELS)

    own.importFile(str(folder / DATABASE_FILE_NAME), change)

    checkReferences(own)
    assert rows(own.fileLocation, "Old printer") == {table: [] for table in TABLES}


def test_a_file_of_several_other_instances_is_refused(own, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    fill(open_manager(folder, "First"))
    fill(open_manager(folder, "Second"))
    own._database.bind(database_module.MODELS)
    before = rows(own.fileLocation, "K9")

    with pytest.raises(DatabaseRefused) as error:
        own.importFile(str(folder / DATABASE_FILE_NAME), change)

    assert str(error.value) == (
        "The file holds no data of this OctoPrint, whose instance name is K9."
    )
    assert rows(own.fileLocation, "K9") == before


def test_a_file_without_data_is_refused(own, tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    open_manager(folder, "K9").savePrinterSetup({}, datetime.now())
    own._database.bind(database_module.MODELS)

    with pytest.raises(DatabaseRefused, match="^The file holds no data"):
        own.importFile(str(folder / DATABASE_FILE_NAME), change)
    assert len(own.loadTasks()) == 1


def test_a_file_of_an_older_scheme_is_upgraded_apart(own, tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    make_scheme_8_database(folder)
    own._database.bind(database_module.MODELS)
    path = folder / DATABASE_FILE_NAME
    before = digest(path)
    others = rows(own.fileLocation, "U1")

    own.importFile(str(path), change)

    # The step of scheme 9 writes rows: to the copy, not to the database in use.
    assert own.loadCounters() == VALUES
    assert rows(own.fileLocation, "U1") == others
    assert digest(path) == before
    assert GuideModel._meta.database is own._database


def test_the_models_stay_with_the_database_in_use(own, uploaded, monkeypatch):
    bound = []
    copyInstance = dbcopy.copyInstance

    def watched(*args, **kwargs):
        bound.append(GuideModel._meta.database is own._database)
        return copyInstance(*args, **kwargs)

    monkeypatch.setattr(dbcopy, "copyInstance", watched)
    monkeypatch.setattr(
        SqliteDatabase, "bind", lambda *args, **kwargs: pytest.fail("bound anew")
    )

    own.importFile(str(uploaded), change)

    assert bound == [True]


def test_a_failed_upgrade_is_told(own, uploaded, monkeypatch):
    with closing(sqlite3.connect(str(uploaded))) as database, database:
        database.execute(
            "UPDATE mmpp_pluginmetadatamodel SET value='19' "
            "WHERE key='databaseSchemeVersion'"
        )

    def fail(self):
        raise RuntimeError("migration failed")

    monkeypatch.setattr(DatabaseManager, "_upgradeFrom19To20", fail)
    with pytest.raises(DatabaseRefused, match="could not be upgraded"):
        own.importFile(str(uploaded), change)
    assert len(own.loadTasks()) == 1


def _newer(path):
    with closing(sqlite3.connect(str(path))) as database, database:
        database.execute("UPDATE mmpp_pluginmetadatamodel SET value='99'")


def _noVersion(path):
    with closing(sqlite3.connect(str(path))) as database, database:
        database.execute("DELETE FROM mmpp_pluginmetadatamodel")


def _oddVersion(path):
    with closing(sqlite3.connect(str(path))) as database, database:
        database.execute("UPDATE mmpp_pluginmetadatamodel SET value='x'")


def _otherPlugin(path):
    os.remove(path)
    with closing(sqlite3.connect(str(path))) as database, database:
        database.execute("CREATE TABLE spo_spoolmodel (a)")


def _missingColumn(path):
    with closing(sqlite3.connect(str(path))) as database, database:
        database.execute("ALTER TABLE mmpp_partmodel RENAME COLUMN price TO cost")


def _text(path):
    path.write_text("Task Name,Interval [days]\n")


def _empty(path):
    path.write_bytes(b"")


def _damaged(path):
    content = bytearray(path.read_bytes())
    content[5000:20000] = b"\xff" * 15000
    path.write_bytes(bytes(content))


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (_newer, "The file has database scheme version 99, newer than the %s of this "),
        (_noVersion, "This is no database of this plugin, or it is damaged."),
        (_oddVersion, "This is no database of this plugin, or it is damaged."),
        (_otherPlugin, "This is no database of this plugin, or it is damaged."),
        (_missingColumn, "This is no database of this plugin, or it is damaged."),
        (_text, "This is no database of this plugin, or it is damaged."),
        (_empty, "This is no database of this plugin, or it is damaged."),
        (_damaged, "This is no database of this plugin, or it is damaged."),
    ],
)
def test_a_file_that_does_not_fit_changes_nothing(own, uploaded, spoil, message):
    spoil(uploaded)
    before = rows(own.fileLocation, "K9")

    with pytest.raises(DatabaseRefused) as error:
        own.importFile(str(uploaded), lambda replace: pytest.fail("started"))

    if "%s" in message:
        message %= CURRENT_DATABASE_SCHEME_VERSION
    assert str(error.value).startswith(message)
    assert str(uploaded) not in str(error.value)
    assert rows(own.fileLocation, "K9") == before


# SQLite stores any value in any column.
DAMAGED_VALUES = [
    ("mmpp_maintenancetaskmodel", "created", "x"),
    ("mmpp_maintenancetaskmodel", "interval", "x"),
    ("mmpp_maintenancelogmodel", "doneAt", "31.12.2026"),
    ("mmpp_maintenancelogmodel", "taskId", "x"),
    ("mmpp_countersmodel", "trackingStarted", "0000-00-00 00:00:00"),
    ("mmpp_partmodel", "notesHtml", b"\xff"),
    ("mmpp_partmodel", "price", 9e999),
    ("mmpp_usagedaymodel", "day", "x"),
    ("mmpp_usagedaymodel", "counters", "{"),
    ("mmpp_tripmodel", "baseline", "[]"),
]


def spoilValue(path, table, column, value):
    with closing(sqlite3.connect(str(path))) as database, database:
        changed = database.execute(
            "UPDATE %s SET %s = ? WHERE instanceName = 'K9'" % (table, column), (value,)
        )
        assert changed.rowcount


@pytest.mark.parametrize(("table", "column", "value"), DAMAGED_VALUES)
def test_a_file_with_a_value_nobody_can_read_changes_nothing(
    own, uploaded, table, column, value
):
    spoilValue(uploaded, table, column, value)
    before = rows(own.fileLocation, "K9")

    with pytest.raises(DatabaseRefused) as error:
        own.importFile(str(uploaded), lambda replace: pytest.fail("started"))

    assert str(error.value) == "This is no database of this plugin, or it is damaged."
    assert rows(own.fileLocation, "K9") == before


def test_a_dump_with_a_value_nobody_can_read_changes_nothing(
    external, tmp_path, uploaded
):
    spoilValue(uploaded, "mmpp_maintenancetaskmodel", "created", "x")
    before = rows(external.server.path, "K9")

    with pytest.raises(DatabaseRefused, match="The dump file is damaged."):
        external.importDump(
            str(dumped(tmp_path, uploaded)), lambda replace: pytest.fail("started")
        )

    assert rows(external.server.path, "K9") == before


NOTE_COLUMNS = {
    "mmpp_guidemodel": "notesHtml",
    "mmpp_partmodel": "notesHtml",
    "mmpp_maintenancetaskmodel": "notesHtml",
    "mmpp_maintenancelogmodel": "noteHtml",
}


@pytest.mark.parametrize("kind", ["file", "dump"])
def test_notes_bring_no_script(request, tmp_path, uploaded, kind):
    # The page shows them as HTML, and a file may come from anywhere.
    for table, column in NOTE_COLUMNS.items():
        spoilValue(
            uploaded,
            table,
            column,
            "<p><strong>Oil</strong><img src=x onerror=alert(1)></p>"
            "<script>alert(1)</script>",
        )

    if kind == "file":
        manager = request.getfixturevalue("own")
        manager.importFile(str(uploaded), change)
        path = manager.fileLocation
    else:
        manager = request.getfixturevalue("external")
        manager.importDump(str(dumped(tmp_path, uploaded)), change)
        path = manager.server.path

    with closing(sqlite3.connect(str(path))) as database:
        for table, column in NOTE_COLUMNS.items():
            found = database.execute(
                "SELECT DISTINCT %s FROM %s WHERE instanceName = 'K9'" % (column, table)
            ).fetchall()
            assert found == [("<p><strong>Oil</strong></p>",)], table


@pytest.mark.parametrize("table", IMPORTED)
def test_an_import_that_breaks_off_changes_nothing(own, uploaded, table):
    with closing(sqlite3.connect(own.fileLocation)) as database, database:
        database.execute(
            "CREATE TRIGGER full BEFORE INSERT ON %s"
            " BEGIN SELECT RAISE(ABORT, 'full'); END" % table
        )
    names = ("K9", "U1")
    before = [rows(own.fileLocation, name) for name in names]

    with pytest.raises(IntegrityError, match="full"):
        own.importFile(str(uploaded), change)

    assert [rows(own.fileLocation, name) for name in names] == before


# ~~ dump


def test_a_dump_takes_the_place_of_the_own_rows(external, tmp_path, uploaded):
    others = rows(external.server.path, "U1")

    result = external.importDump(str(dumped(tmp_path, uploaded)), change)

    assert result["counts"] == {"tasks": 2, "parts": 1, "history": 1}
    checkReferences(external)
    assert rows(external.server.path, "U1") == others
    assert rows(external.server.path, "P1") == {table: [] for table in TABLES}
    assert external.loadPrinterSetup()["facts"] == {"instance": "mine"}


def test_the_own_dump_restores_what_was_there(external, tmp_path):
    external.deleteTask(external.loadTasks()[0]["id"])
    old = fill(external, offset=1)
    path = dumped(tmp_path, external.server.path)
    external.deletePart(old["part"])

    maps = external.importDump(str(path), change)["maps"]

    checkReferences(external)
    assert maps[dbcopy.PART][old["part"]] == external.loadParts()[0]["id"]


def test_the_name_in_a_dump_may_be_written_differently(external, tmp_path, uploaded):
    # MySQL finds the rows of k9 for K9 too, so they are this instance's.
    path = dumped(tmp_path, uploaded, lambda text: text.replace("'K9'", "'k9'"))

    external.importDump(str(path), change)

    checkReferences(external)
    assert rows(external.server.path, "k9") == {table: [] for table in TABLES}


def test_a_name_that_only_sounds_the_same_is_another_one(external, tmp_path, uploaded):
    external.instanceName = "Strasse"
    path = dumped(tmp_path, uploaded, lambda text: text.replace("'K9'", "'Straße'"))

    with pytest.raises(DatabaseRefused, match="holds no data of this OctoPrint"):
        external.importDump(str(path), change)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda text: text[: text.rindex("VALUES") + 9], "The dump file is incomplete. "),
        (
            lambda text: text[: text.rindex("INSERT INTO")],
            "The dump file is incomplete. ",
        ),
        (lambda text: text.replace("'K9'", "'Q1'"), "The file holds no data of this Oct"),
        (
            lambda text: text.replace("SET NAMES utf8mb4;", "DROP TABLE users;"),
            "The dump file holds something this plugin does not write.",
        ),
        (lambda text: "SELECT 1;\n" + text, "This is no database dump of this plugin."),
        (lambda text: "", "This is no database dump of this plugin."),
    ],
)
def test_a_dump_that_does_not_fit_changes_nothing(
    external, tmp_path, uploaded, edit, message
):
    names = ("K9", "U1")
    before = [rows(external.server.path, name) for name in names]
    path = dumped(tmp_path, uploaded, edit)

    with pytest.raises(DatabaseRefused) as error:
        external.importDump(str(path), lambda replace: pytest.fail("started"))

    assert str(error.value).startswith(message)
    assert "P1" not in str(error.value)
    assert [rows(external.server.path, name) for name in names] == before


def test_a_dump_that_is_not_utf8(external, tmp_path, uploaded):
    path = dumped(tmp_path, uploaded)
    path.write_bytes(path.read_bytes() + b"\xff\xfe")

    with pytest.raises(DatabaseRefused, match="The dump file is not UTF-8 encoded"):
        external.importDump(str(path), change)


def test_a_dump_with_a_number_twice(external, tmp_path, uploaded):
    def twice(text):
        line = next(each for each in text.split("\n") if "'K9'" in each)
        return text.replace(line, line + "\n" + line)

    with pytest.raises(DatabaseRefused, match="The dump file is damaged"):
        external.importDump(str(dumped(tmp_path, uploaded, twice)), change)
    assert len(external.loadTasks()) == 1


def test_a_database_that_is_read_only_takes_no_dump(external, tmp_path, uploaded):
    path = dumped(tmp_path, uploaded)
    set_scheme_version(external.server, CURRENT_DATABASE_SCHEME_VERSION + 1)
    external._heartbeat()

    with pytest.raises(DatabaseUnavailable) as error:
        external.importDump(str(path), change)

    assert error.value.status == STATUS_NEWER


def test_the_timer_waits_during_an_import(external, tmp_path, uploaded):
    ticks = []
    external._onReadableTick = lambda: ticks.append("loaded")

    def startOver(replace):
        external.tick()
        return replace()

    external.importDump(str(dumped(tmp_path, uploaded)), startOver)

    assert ticks == []


# ~~ the right kind of file


def test_each_database_takes_its_own_kind_of_file(own, uploaded, tmp_path):
    with pytest.raises(DatabaseRefused, match="^An SQL dump is imported into an ext"):
        own.importDump(str(uploaded), change)


def test_an_external_database_takes_no_file(external, uploaded):
    with pytest.raises(DatabaseRefused, match="^A database file is imported into the"):
        external.importFile(str(uploaded), change)
    with pytest.raises(DatabaseRefused, match="^Only the local database is exported as"):
        external.exportFile("x.db")


# ~~ copies


def test_the_export_is_a_whole_database(own, tmp_path):
    target = tmp_path / "export.db"

    own.exportFile(str(target))

    for name in ("K9", "U1"):
        assert rows(target, name) == rows(own.fileLocation, name)


def test_the_backup_before_an_import_never_replaces_one(own):
    now = datetime(2026, 12, 27, 10, 5)
    names = [own.backupBeforeImport(now) for _ in range(3)]

    stem = "MaintenanceManagerProPlus-backup-before-import-20261227-1005"
    assert names == [stem + ".db", stem + "-2.db", stem + "-3.db"]
    for name in names:
        path = own.importBackupPath(name)
        assert os.path.dirname(path) == own.dataFolder
        assert len(rows(path, "K9")["mmpp_maintenancetaskmodel"]) == 1
    assert not [name for name in os.listdir(own.dataFolder) if name.endswith(".tmp")]


def test_the_backup_of_an_external_database_is_a_dump(external, monkeypatch):
    monkeypatch.setattr(external, "dump", lambda: "-- dump\nä")

    name = external.backupBeforeImport()

    assert re.fullmatch(
        r"MaintenanceManagerProPlus-backup-before-import-\d{8}-\d{4}\.sql", name
    )
    with open(external.importBackupPath(name), encoding="utf-8") as source:
        assert source.read() == "-- dump\nä"


def test_a_backup_that_fails_leaves_nothing(own, monkeypatch):
    before = os.listdir(own.dataFolder)

    def fail(source, target):
        shutil.copy(source, target)
        raise OSError("disk full")

    monkeypatch.setattr(database_module, "_copySQLiteFile", fail)
    with pytest.raises(OSError):
        own.backupBeforeImport()

    assert os.listdir(own.dataFolder) == before


@pytest.mark.parametrize(
    "name",
    [
        DATABASE_FILE_NAME,
        "../own/" + DATABASE_FILE_NAME,
        "MaintenanceManagerProPlus-backup-before-import-20261227-1005.txt",
        "MaintenanceManagerProPlus-backup-before-import-20261227-1005.db\n",
        "../MaintenanceManagerProPlus-backup-before-import-20261227-1005.db",
        "MaintenanceManagerProPlus-backup-before-import-20200101-0000.db",
        "",
    ],
)
def test_no_other_file_is_a_backup(own, name):
    own.backupBeforeImport(datetime(2026, 12, 27, 10, 5))

    assert own.importBackupPath(name) is None
