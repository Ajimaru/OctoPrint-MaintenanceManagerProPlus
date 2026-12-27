"""Tests for utils/dbdump.py: the plugin's own dumps are read, never executed."""

import io

import pytest
from peewee import SqliteDatabase

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    CURRENT_DATABASE_SCHEME_VERSION,
    MODELS,
)
from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
from octoprint_MaintenanceManagerProPlus.models.MaintenanceTaskModel import (
    MaintenanceTaskModel,
)
from octoprint_MaintenanceManagerProPlus.utils import dbbackend, dbdump
from octoprint_MaintenanceManagerProPlus.utils.dbdump import DumpRefused

VERSION = CURRENT_DATABASE_SCHEME_VERSION
INCOMPLETE = "The dump file is incomplete. Export it again."
MALFORMED = "The dump file holds something this plugin does not write"


class DumpedSqlite:
    """Answers the questions dumpLines() asks a MySQL server from a SQLite file."""

    def __init__(self, path):
        self._database = SqliteDatabase(str(path))

    def __enter__(self):
        self._database.connect()
        return self

    def __exit__(self, *args):
        self._database.close()

    def get_tables(self):
        return self._database.get_tables()

    def execute_sql(self, sql):
        table = sql.split("`")[-2]
        if sql.startswith("SHOW CREATE TABLE"):
            text = "CREATE TABLE `%s` (\n  `databaseId` int(11) NOT NULL\n) ENGINE=InnoDB"
            return Answer([(table, text % table)])
        if sql.startswith("SHOW COLUMNS"):
            return Answer([(each.name,) for each in self._database.get_columns(table)])
        return self._database.execute_sql(sql)


class Answer(list):
    def fetchone(self):
        return self[0]

    def fetchall(self):
        return self


def dump_file(path, version=VERSION):
    """The dump text of all the plugin's rows in a SQLite file."""
    with DumpedSqlite(path) as database:
        return "\n".join(dbbackend.dumpLines(database, MODELS, version, "1.0"))


def dump_of(*statements, version=VERSION):
    return "\n".join(
        [
            "-- MaintenanceManagerProPlus database dump",
            "-- pluginVersion: 1.0",
            "-- schemeVersion: %s" % version,
            "-- exportDate: 2026-12-27 10:00:00",
            "",
            "SET NAMES utf8mb4;",
            "SET @mmpp_saved_mode = @@SESSION.sql_mode;",
            "SET SESSION sql_mode = '';",
            "",
            *statements,
            "",
            "SET SESSION sql_mode = @mmpp_saved_mode;",
        ]
    )


def guide(values, columns="`databaseId`, `title`"):
    return "INSERT INTO `mmpp_guidemodel` (%s) VALUES (%s);" % (columns, values)


def read(text):
    return list(
        dbdump.dumpRows(
            io.StringIO(text, newline="\n"), MODELS, CURRENT_DATABASE_SCHEME_VERSION
        )
    )


def test_the_rows_of_a_dump():
    text = dump_of(
        "DROP TABLE IF EXISTS `mmpp_guidemodel`;",
        "CREATE TABLE `mmpp_guidemodel` (\n  `databaseId` int(11) NOT NULL,\n"
        "  `title` varchar(255)\n) ENGINE=InnoDB;",
        guide("1, 'It\\'s \\\"quoted\\\"\\n'"),
        guide("-2, NULL"),
        "INSERT INTO `mmpp_maintenancetaskmodel` (`interval`, `reference`) "
        "VALUES (1.5e0, 1e-07);",
    )

    assert read(text) == [
        (GuideModel, {"databaseId": 1, "title": 'It\'s "quoted"\n'}),
        (GuideModel, {"databaseId": -2, "title": None}),
        (MaintenanceTaskModel, {"interval": 1.5, "reference": 1e-07}),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "a, b); DROP TABLE x; --",
        "back\\slash \\n \\0 \\Z",
        "zero\0 sub\x1a tab\t return\r\n",
        "quotes ' '' \" `",
        "Düse ✓ 🛠",
        "%s %% _",
        "ends with ;",
        ";\n;",
    ],
)
def test_every_text_survives(text):
    from pymysql.converters import escape_item

    assert read(dump_of(guide("1, " + escape_item(text, "utf8mb4")))) == [
        (GuideModel, {"databaseId": 1, "title": text})
    ]


def test_a_line_separator_within_a_text_survives():
    # pymysql escapes line breaks only; these end a line for str.splitlines() too.
    text = "a;\u2028b\x85c;\x0bd;\x0ce;\x1cf"

    assert read(dump_of(guide("1, '%s'" % text)))[0][1]["title"] == text


def test_windows_line_ends_do_not_matter():
    assert len(read(dump_of(guide("1, 'a'"), guide("2, 'b'")).replace("\n", "\r\n"))) == 2


# ~~ cut off


def test_a_dump_that_was_cut_off_is_refused():
    whole = dump_of(guide("7, 'a'"), guide("9, 'b;c'"))
    assert len(read(whole)) == 2
    start = whole.index("SET NAMES")

    # Wherever it ends: within a statement, a text or after a complete line.
    for end in range(start, len(whole) - 1):
        with pytest.raises(DumpRefused) as error:
            read(whole[:end])
        assert str(error.value) == INCOMPLETE, whole[:end][-40:]


def test_nothing_may_follow_the_end():
    with pytest.raises(DumpRefused, match=MALFORMED):
        read(dump_of() + "\n" + guide("1, 'a'"))
    assert read(dump_of() + "\n\n") == []


# ~~ refused


@pytest.mark.parametrize(
    "text",
    ["", "\n", "SELECT 1;", "-- SpoolManager database dump\n-- schemeVersion: 23\n"],
)
def test_a_file_that_is_no_dump_of_this_plugin(text):
    with pytest.raises(DumpRefused, match="This is no database dump of this plugin"):
        read(text)


@pytest.mark.parametrize("version", [CURRENT_DATABASE_SCHEME_VERSION - 1, 99])
def test_a_dump_of_another_scheme(version):
    with pytest.raises(DumpRefused) as error:
        read(dump_of(guide("1, 'a'"), version=version))

    assert str(error.value) == (
        "The dump has database scheme version %d, this plugin needs %d. Export and "
        "import it with the same plugin version."
        % (version, CURRENT_DATABASE_SCHEME_VERSION)
    )


def test_a_dump_without_a_scheme_version():
    text = dump_of().replace("-- schemeVersion", "-- scheme")

    with pytest.raises(DumpRefused, match="This is no database dump of this plugin"):
        read(text)


@pytest.mark.parametrize(
    "statement",
    [
        "DROP TABLE `octoprint_users`;",
        "DROP TABLE IF EXISTS `other`;",
        "CREATE TABLE `other` (\n  `a` int\n);",
        "DELETE FROM `mmpp_guidemodel`;",
        "SET GLOBAL general_log = 1;",
        "INSERT INTO `other` (`a`) VALUES (1);",
        guide("1, 'a'", "`databaseId`, `unknown`"),
        guide("1, 'a'", "`databaseId`, `databaseId`"),
        guide("1"),
        guide("1, 'a', 2"),
        guide("1, SLEEP(5)"),
        guide("1, 'a'), (2, 'b'"),
        guide("1, (SELECT 1)"),
        guide("1, 'a' 'b'"),
        guide("1, 'a',"),
        guide(""),
        guide("1, 0x41"),
        guide("1, _binary'a'"),
        guide("1, 'a'") + " DELETE FROM x;",
        "INSERT INTO `mmpp_guidemodel` (`title`) SELECT `a` FROM `b`;",
    ],
)
def test_a_statement_the_plugin_does_not_write(statement):
    with pytest.raises(DumpRefused, match=MALFORMED):
        read(dump_of(statement))


def test_the_own_writer_is_understood(tmp_path):
    path = tmp_path / "a.db"
    database = SqliteDatabase(str(path))
    with database.connection_context():
        for model in MODELS:
            model._schema.__class__(model, database).create_all(safe=True)
        GuideModel.insert(
            instanceName="K9", title="T;", url="https://x.example", kind="manual"
        ).bind(database).execute()
        MaintenanceTaskModel.insert(instanceName="K9", name="A", interval=2.5).bind(
            database
        ).execute()

    rows = read(dump_file(path))

    assert [(model, row["instanceName"]) for model, row in rows] == [
        (MaintenanceTaskModel, "K9"),
        (GuideModel, "K9"),
    ]
    assert rows[0][1]["interval"] == 2.5
    assert rows[0][1]["counter"] is None
    assert rows[1][1]["title"] == "T;"
