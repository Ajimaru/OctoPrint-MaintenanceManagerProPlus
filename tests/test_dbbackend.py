"""Connection settings, MySQL column types and error texts (utils/dbbackend.py)."""

import datetime

from peewee import MySQLDatabase, OperationalError, SchemaManager
from pymysql.constants import CLIENT

from octoprint_MaintenanceManagerProPlus.DatabaseManager import MODELS
from octoprint_MaintenanceManagerProPlus.models.PartModel import PartModel
from octoprint_MaintenanceManagerProPlus.utils import dbbackend
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import (
    MYSQL_FIELD_TYPES,
    DatabaseSettings,
)


def test_settings_come_from_the_plugin_keys():
    settings = DatabaseSettings.fromDict(
        {
            "databaseUseExternal": True,
            "databaseHost": " db.local ",
            "databasePort": "3307",
            "databaseName": "mmpp",
            "databaseUser": "octo",
            "databasePassword": "secret",
        }
    )

    assert settings.signature() == ("mysql", "db.local", 3307, "mmpp", "octo", "secret")
    assert settings.errors() == []
    assert "secret" not in repr(settings)


def test_local_settings_have_one_signature_whatever_the_rest():
    assert DatabaseSettings.fromDict({"databaseHost": "x"}).signature() == ("sqlite",)
    assert DatabaseSettings().errors() == []


def test_incomplete_or_unsafe_settings_are_named():
    settings = DatabaseSettings(True, "", 0, "my-db", "", "")

    assert settings.errors() == [
        "The database host is missing",
        "The database port must be 1 to 65535",
        "The database name may only hold letters, digits and underscores",
        "The database user is missing",
    ]


def test_a_bad_port_falls_back_to_the_default():
    assert DatabaseSettings(True, port="abc").port == 3306


def test_the_connection_counts_matched_rows_and_uses_utf8mb4():
    params = dbbackend.mysqlConnectParams(
        DatabaseSettings(True, "h", 3306, "n", "u", "p")
    )

    assert params["client_flag"] & CLIENT.FOUND_ROWS
    assert params["charset"] == "utf8mb4"
    assert params["connect_timeout"] == dbbackend.CONNECT_TIMEOUT


def test_the_live_database_is_pooled_and_keeps_peeweees_types():
    database = dbbackend.buildMySQL(DatabaseSettings(True, "h", 3306, "n", "u", "p"))

    assert type(database).__name__ == "PooledMySQLDatabase"
    assert database._max_connections == dbbackend.POOL_SIZE
    assert database._field_types["AUTO"] == "INTEGER AUTO_INCREMENT"
    assert database._field_types["DATETIME"] == "DATETIME(6)"


def test_mysql_tables_get_double_precise_times_and_long_texts():
    database = MySQLDatabase("x", field_types=MYSQL_FIELD_TYPES)
    sql = " ".join(
        SchemaManager(model, database=database)._create_table().query()[0]
        for model in MODELS
    )

    assert " FLOAT" not in sql
    assert "DATETIME(6)" in sql
    assert "LONGTEXT" in sql
    assert " TEXT" not in sql.replace("LONGTEXT", "")
    part = SchemaManager(PartModel, database=database)._create_table().query()[0]
    assert "`ref` VARCHAR(300)" in part
    assert "`instanceName` VARCHAR(191)" in part


def test_connection_errors_are_told_apart():
    refused = OperationalError(2003, "Can't connect to MySQL server on 'db'")
    denied = OperationalError(1045, "Access denied for user 'octo'@'pi'")

    assert dbbackend.isConnectionError(refused)
    assert not dbbackend.isConnectionError(denied)
    assert dbbackend.classifyConnectionError(denied) == (
        "Access denied. Check the user name and password."
    )
    assert dbbackend.classifyConnectionError(refused) == (
        "Could not reach the database server. Check host and port."
    )
    assert dbbackend.classifyConnectionError(
        OperationalError(1049, "Unknown database 'mmpp'")
    ) == ("The database does not exist on the server. Create it first.")
    assert dbbackend.classifyConnectionError(
        OperationalError(
            2003,
            "Can't connect to MySQL server on 'db' ([SSL: CERTIFICATE_VERIFY_FAILED]"
            " certificate verify failed: self-signed certificate)",
        )
    ) == ("The secure connection to the database server failed.")
    assert dbbackend.classifyConnectionError(ImportError("pymysql")) == (
        "The MySQL driver (PyMySQL) is not installed."
    )
    assert dbbackend.classifyConnectionError(RuntimeError("boom")).startswith(
        "Could not connect to the database."
    )


def test_unsafe_identifiers_are_refused():
    assert dbbackend.assertSafeIdentifier("mmpp_partmodel") == "mmpp_partmodel"
    for bad in ("a`b", "a b", "a;DROP"):
        try:
            dbbackend.assertSafeIdentifier(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0]

    def fetchall(self):
        return self.rows


class FakeDatabase:
    """Answers the statements of a dump of one table."""

    def get_tables(self):
        return ["mmpp_guidemodel"]

    def execute_sql(self, sql):
        if sql.startswith("SHOW CREATE TABLE"):
            return FakeCursor([("mmpp_guidemodel", "CREATE TABLE `mmpp_guidemodel` (x)")])
        if sql.startswith("SHOW COLUMNS"):
            return FakeCursor([("databaseId",), ("title",)])
        return FakeCursor([(1, 'It\'s "quoted"\n')])


def test_a_dump_escapes_the_values_and_skips_missing_tables():
    from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
    from octoprint_MaintenanceManagerProPlus.models.PartModel import PartModel

    lines = list(
        dbbackend.dumpLines(
            FakeDatabase(),
            [GuideModel, PartModel],
            20,
            "1.0",
            now=datetime.datetime(2026, 12, 9, 20, 0),
        )
    )

    assert "-- schemeVersion: 20" in lines
    assert "DROP TABLE IF EXISTS `mmpp_guidemodel`;" in lines
    assert (
        "INSERT INTO `mmpp_guidemodel` (`databaseId`, `title`) VALUES "
        "(1, 'It\\'s \\\"quoted\\\"\\n');"
    ) in lines
    assert not any("mmpp_partmodel" in line for line in lines)


def test_connections_use_the_driver_defaults_without_tls():
    for host in ("db.example.com", "192.168.1.20", "localhost", "127.0.0.1"):
        assert "ssl" not in dbbackend.mysqlConnectParams(DatabaseSettings(True, host))
    assert DatabaseSettings(port=float("inf")).port == dbbackend.DEFAULT_PORT
