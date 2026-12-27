"""Connection settings, the MySQL/MariaDB connection and its error texts.

The MySQL driver is imported only when an external database is used, so a missing
driver never stops the plugin on the local SQLite database.
"""

import datetime
import re

DEFAULT_PORT = 3306
DEFAULT_NAME = "maintenancemanager"
DEFAULT_HOST = "localhost"

# First and last line of a dump: whose it is, and that none of it is missing.
DUMP_MARKER = "-- MaintenanceManagerProPlus database dump"
DUMP_END = "SET SESSION sql_mode = @mmpp_saved_mode;"

# MySQL types that differ from peewee's defaults: FLOAT is single precision there,
# DATETIME drops the fraction and TEXT ends at 64 KB.
MYSQL_FIELD_TYPES = {
    "FLOAT": "DOUBLE",
    "DOUBLE": "DOUBLE",
    "DATETIME": "DATETIME(6)",
    "TEXT": "LONGTEXT",
}

# Seconds before a connect, read or write gives up.
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 15
WRITE_TIMEOUT = 15
# Pool: connections kept per process, seconds before an idle one is replaced.
POOL_SIZE = 8
POOL_STALE_TIMEOUT = 280
POOL_WAIT_TIMEOUT = 10

# Client error codes of a lost or refused connection: worth trying again later.
CONNECTION_ERROR_CODES = (2002, 2003, 2005, 2006, 2013, 2055)

_IDENTIFIER = re.compile(r"^[A-Za-z0-9_]+$")


INSTANCE_NAME_LIMIT = 191


def validateInstanceName(name):
    """Check that an instance name fits the external database.

    Raises:
        ValueError: The name is longer than the column allows.
    """
    if len(name) > INSTANCE_NAME_LIMIT:
        raise ValueError(
            "External database instance names must be at most 191 characters. "
            "Set a shorter instanceName and use databaseCopySourceName for the original "
            "SQLite name."
        )


class DatabaseSettings:
    """Where the data is kept: the local SQLite file or an external MySQL/MariaDB."""

    def __init__(
        self,
        useExternal=False,
        host=DEFAULT_HOST,
        port=DEFAULT_PORT,
        name=DEFAULT_NAME,
        user="",
        password="",
    ):
        self.useExternal = bool(useExternal)
        self.host = str(host or "").strip()
        try:
            self.port = int(port)
        except (TypeError, ValueError, OverflowError):
            self.port = DEFAULT_PORT
        self.name = str(name or "").strip()
        self.user = str(user or "").strip()
        self.password = str(password or "")

    @classmethod
    def fromDict(cls, data):
        """From the plugin settings or a request: the database* keys."""
        data = data if isinstance(data, dict) else {}
        return cls(
            useExternal=data.get("databaseUseExternal"),
            host=data.get("databaseHost", DEFAULT_HOST),
            port=data.get("databasePort", DEFAULT_PORT),
            name=data.get("databaseName", DEFAULT_NAME),
            user=data.get("databaseUser", ""),
            password=data.get("databasePassword", ""),
        )

    def signature(self):
        """What a switch of database is told apart by."""
        if not self.useExternal:
            return ("sqlite",)
        return ("mysql", self.host, self.port, self.name, self.user, self.password)

    def errors(self):
        """What is missing for an external database; empty when complete."""
        if not self.useExternal:
            return []
        messages = []
        if not self.host:
            messages.append("The database host is missing")
        if not 0 < self.port < 65536:
            messages.append("The database port must be 1 to 65535")
        if not self.name:
            messages.append("The database name is missing")
        elif not _IDENTIFIER.match(self.name):
            messages.append(
                "The database name may only hold letters, digits and underscores"
            )
        if not self.user:
            messages.append("The database user is missing")
        return messages

    def __repr__(self):
        if not self.useExternal:
            return "DatabaseSettings(sqlite)"
        return "DatabaseSettings(mysql %s@%s:%s/%s, password %s)" % (
            self.user,
            self.host,
            self.port,
            self.name,
            "set" if self.password else "empty",
        )


def mysqlConnectParams(settings):
    """The driver arguments; FOUND_ROWS makes an UPDATE count matched rows like SQLite."""
    from pymysql.constants import CLIENT

    return {
        "host": settings.host,
        "port": settings.port,
        "user": settings.user,
        "password": settings.password,
        "charset": "utf8mb4",
        "client_flag": CLIENT.FOUND_ROWS,
        "connect_timeout": CONNECT_TIMEOUT,
        "read_timeout": READ_TIMEOUT,
        "write_timeout": WRITE_TIMEOUT,
    }


def buildMySQL(settings, pooled=True):
    """A peewee database for the settings; pooled for the live one."""
    params = mysqlConnectParams(settings)
    if pooled:
        from playhouse.pool import PooledMySQLDatabase

        return PooledMySQLDatabase(
            settings.name,
            field_types=MYSQL_FIELD_TYPES,
            max_connections=POOL_SIZE,
            stale_timeout=POOL_STALE_TIMEOUT,
            timeout=POOL_WAIT_TIMEOUT,
            **params,
        )
    from peewee import MySQLDatabase

    return MySQLDatabase(settings.name, field_types=MYSQL_FIELD_TYPES, **params)


def isMySQL(database):
    """Return whether the database is a MySQL/MariaDB database."""
    from peewee import MySQLDatabase

    return isinstance(database, MySQLDatabase)


def errorCode(exception):
    """Return the numeric database error code of an exception or its cause, or None."""
    args = getattr(exception, "args", ())
    if args and isinstance(args[0], int):
        return args[0]
    cause = exception.__cause__ or exception.__context__
    if cause is not None and cause is not exception:
        return errorCode(cause)
    return None


def isConnectionError(exception):
    """True for a lost or refused connection, which a later try may get past."""
    if errorCode(exception) in CONNECTION_ERROR_CODES:
        return True
    text = str(exception).lower()
    return any(
        marker in text
        for marker in (
            "can't connect",
            "connection refused",
            "lost connection",
            "server has gone away",
            "connection reset",
            "broken pipe",
        )
    )


# (markers, message): the first entry whose markers all appear in the error text.
_CONNECTION_PATTERNS = (
    (("access denied",), "Access denied. Check the user name and password."),
    (
        ("unknown database",),
        "The database does not exist on the server. Create it first.",
    ),
    (
        ("can't connect", "name or service not known"),
        "The database host is unknown. Check the host name.",
    ),
    (
        ("can't connect", "nodename nor servname"),
        "The database host is unknown. Check the host name.",
    ),
    # Before the plain "can't connect": a failed TLS handshake is reported as one too.
    (("ssl",), "The secure connection to the database server failed."),
    (("can't connect",), "Could not reach the database server. Check host and port."),
    (("timed out",), "The database server did not answer in time."),
    (("connection refused",), "The database server refused the connection."),
    (("cryptography",), "The Python package cryptography is needed for this server."),
)
_GENERIC_CONNECTION_MESSAGE = (
    "Could not connect to the database. See the OctoPrint log for details."
)


def classifyConnectionError(exception):
    """A fixed sentence for a connection error; driver details stay in the log."""
    if isinstance(exception, ImportError):
        return "The MySQL driver (PyMySQL) is not installed."
    text = str(exception).lower()
    for markers, message in _CONNECTION_PATTERNS:
        if all(marker in text for marker in markers):
            return message
    return _GENERIC_CONNECTION_MESSAGE


def assertSafeIdentifier(identifier):
    """Guards a table or column name before it goes into raw SQL."""
    if not _IDENTIFIER.match(str(identifier)):
        raise ValueError("Unsafe SQL identifier: %r" % (identifier,))
    return identifier


def dumpLines(database, models, schemeVersion, pluginVersion, now=None):
    """SQL text that recreates the plugin's tables with every instance's rows.

    The database must be connected; values are escaped by the MySQL driver.
    """
    from pymysql.converters import escape_item

    now = now or datetime.datetime.now()
    yield DUMP_MARKER
    yield "-- pluginVersion: %s" % pluginVersion
    yield "-- schemeVersion: %s" % schemeVersion
    yield "-- exportDate: %s" % now.strftime("%Y-%m-%d %H:%M:%S")
    yield ""
    yield "SET NAMES utf8mb4;"
    yield "SET @mmpp_saved_mode = @@SESSION.sql_mode;"
    yield "SET SESSION sql_mode = '';"
    yield ""
    existing = set(database.get_tables())
    for model in models:
        table = assertSafeIdentifier(model._meta.table_name)
        if table not in existing:
            continue
        yield "DROP TABLE IF EXISTS `%s`;" % table
        create = database.execute_sql("SHOW CREATE TABLE `%s`" % table).fetchone()[1]
        yield create + ";"
        columns = [
            assertSafeIdentifier(column[0])
            for column in database.execute_sql(
                "SHOW COLUMNS FROM `%s`" % table
            ).fetchall()
        ]
        columnList = ", ".join("`%s`" % column for column in columns)
        cursor = database.execute_sql("SELECT %s FROM `%s`" % (columnList, table))
        for row in cursor.fetchall():
            values = ", ".join(escape_item(value, "utf8mb4") for value in row)
            yield "INSERT INTO `%s` (%s) VALUES (%s);" % (table, columnList, values)
        yield ""
    yield DUMP_END
