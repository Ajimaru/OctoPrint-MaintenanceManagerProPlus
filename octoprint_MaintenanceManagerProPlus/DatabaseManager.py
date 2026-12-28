"""Storage of the counters and maintenance tasks, kept apart per OctoPrint instance.

The local SQLite file by default; optionally an external MySQL/MariaDB database that
several OctoPrint instances share, each with its own rows.
"""

import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path

from peewee import (
    DatabaseError,
    IntegrityError,
    OperationalError,
    SchemaManager,
    SqliteDatabase,
)
from playhouse.migrate import SchemaMigrator, migrate

from octoprint_MaintenanceManagerProPlus.models.AirFilterModel import AirFilterModel
from octoprint_MaintenanceManagerProPlus.models.CountersModel import CountersModel
from octoprint_MaintenanceManagerProPlus.models.FanTimeModel import FanTimeModel
from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
from octoprint_MaintenanceManagerProPlus.models.HeaterTimeModel import HeaterTimeModel
from octoprint_MaintenanceManagerProPlus.models.InstanceModel import InstanceModel
from octoprint_MaintenanceManagerProPlus.models.MaintenanceLogModel import (
    MaintenanceLogModel,
)
from octoprint_MaintenanceManagerProPlus.models.MaintenanceModeModel import (
    MaintenanceModeModel,
)
from octoprint_MaintenanceManagerProPlus.models.MaintenanceTaskModel import (
    MaintenanceTaskModel,
)
from octoprint_MaintenanceManagerProPlus.models.MotorTravelModel import MotorTravelModel
from octoprint_MaintenanceManagerProPlus.models.PartModel import PartModel
from octoprint_MaintenanceManagerProPlus.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)
from octoprint_MaintenanceManagerProPlus.models.PrinterSetupModel import (
    PrinterSetupModel,
)
from octoprint_MaintenanceManagerProPlus.models.ToolCountersModel import (
    ToolCountersModel,
)
from octoprint_MaintenanceManagerProPlus.models.TripModel import TripModel
from octoprint_MaintenanceManagerProPlus.models.UsageDayModel import UsageDayModel
from octoprint_MaintenanceManagerProPlus.utils import dbbackend, dbcopy, dbdump
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DatabaseSettings
from octoprint_MaintenanceManagerProPlus.utils.guides import loadGuideIds
from octoprint_MaintenanceManagerProPlus.utils.parts import (
    parsePartKey,
    retargetKey,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    HEAD_COUNTERS,
    PART_PREFIX,
    triggerValues,
)

DATABASE_FILE_NAME = "maintenanceManagerProPlus.db"
# The counter file of earlier versions; it is no longer read.
LEGACY_FILE_NAME = "trackingValues.json"
CURRENT_DATABASE_SCHEME_VERSION = 23

MODELS = [
    PluginMetaDataModel,
    CountersModel,
    HeaterTimeModel,
    MaintenanceTaskModel,
    MaintenanceLogModel,
    UsageDayModel,
    TripModel,
    PrinterSetupModel,
    FanTimeModel,
    ToolCountersModel,
    MotorTravelModel,
    AirFilterModel,
    MaintenanceModeModel,
    PartModel,
    GuideModel,
    InstanceModel,
]
# Task fields a caller may set; the rest is managed here.
TASK_FIELDS = (
    "name",
    "counter",
    "interval",
    "reference",
    "intervalDays",
    "since",
    "durationMinutes",
    "notes",
    "notesDelta",
    "notesHtml",
    "parts",
    "guides",
    "recurring",
    "completed",
    "alerts",
    "alertedStatus",
    "alertedAt",
)
# Task columns added by scheme 5.
SCHEME_5_TASK_COLUMNS = ("alerts", "alertedStatus", "alertedAt")
# Formatted note columns added by scheme 13.
SCHEME_13_TASK_COLUMNS = ("notesDelta", "notesHtml")
SCHEME_13_LOG_COLUMNS = ("noteDelta", "noteHtml")
# Part list columns added by scheme 14.
SCHEME_14_TASK_COLUMNS = ("parts",)
SCHEME_14_LOG_COLUMNS = ("parts",)
# The part swap of a done task, added by scheme 15 with the part table.
SCHEME_15_LOG_COLUMNS = ("partSwap",)
# The print counter and the slicer plate types of a part, added by scheme 16.
SCHEME_16_COUNTER_COLUMNS = ("prints",)
SCHEME_16_PART_COLUMNS = ("bedTypes",)
# The guides of tasks and parts, added by scheme 17 with the guide table.
SCHEME_17_TASK_COLUMNS = ("guides",)
SCHEME_17_PART_COLUMNS = ("guides",)
# The purchase data and expected life of a part, added by scheme 18.
SCHEME_18_PART_COLUMNS = ("vendor", "purchasedAt", "price", "lifetime", "lifetimeMetric")
# The user who marked a task done, added by scheme 19.
SCHEME_19_LOG_COLUMNS = ("user",)
# The pieces of a part in stock, added by scheme 21.
SCHEME_21_PART_COLUMNS = ("quantity",)
# The time the printer was connected, added by scheme 22.
SCHEME_22_COUNTER_COLUMNS = ("powerOnTime",)
# Print time and prints of each tool head, added by scheme 23.
SCHEME_23_TOOL_COLUMNS = ("printTime", "prints")
# Counter column of scheme 8 and before; scheme 9 keeps it as tool head 0.
LEGACY_EXTRUSION_COLUMN = "extrusionT0"
# Air filter fields a caller may set; seconds and the printer counter come with the
# counters.
FILTER_FIELDS = ("name", "place", "source", "ref", "manualOn")
# Tracked part fields a caller may set; periods and bedTypes are lists, stored as JSON.
PART_FIELDS = (
    "name",
    "ref",
    "notes",
    "notesDelta",
    "notesHtml",
    "status",
    "place",
    "quantity",
    "periods",
    "bedTypes",
    "guides",
    "vendor",
    "purchasedAt",
    "price",
    "lifetime",
    "lifetimeMetric",
)
# Guide fields a caller may set.
GUIDE_FIELDS = ("title", "url", "kind", "notes", "notesDelta", "notesHtml")
# Log fields a caller passes to markTaskDone.
LOG_FIELDS = (
    "doneAt",
    "note",
    "noteDelta",
    "noteHtml",
    "parts",
    "counter",
    "counterUsed",
    "secondsUsed",
    "partSwap",
    "user",
)
# Journal files belong to their database and move with it.
SIDE_FILE_SUFFIXES = ("-journal", "-wal", "-shm")

# The state of the database in use.
STATUS_OK = "ok"
# External database not reachable yet; tried again every RETRY_INTERVAL.
STATUS_CONNECTING = "connecting"
# External database on an older scheme: upgraded by hand, read and written after that.
STATUS_UPGRADE_NEEDED = "upgradeNeeded"
# External database on a newer scheme (another instance has a newer plugin): read only.
STATUS_NEWER = "newer"
# Another running instance uses the same instance name in the external database.
STATUS_NAME_IN_USE = "nameInUse"
# Local file still on an older scheme, as its upgrade or the backup before it failed: read
# only until a start upgrades it. Readable, since an unknown maintenance mode would block
# every print start.
STATUS_UPGRADE_FAILED = "upgradeFailed"
READABLE_STATES = (STATUS_OK, STATUS_NEWER, STATUS_UPGRADE_FAILED)

# Why the local file was not upgraded; the browser translates it.
UPGRADE_BACKUP_FAILED = "The backup before the scheme upgrade failed."
UPGRADE_FAILED = "The scheme upgrade failed."

# Seconds between tries while the external database is not usable.
RETRY_INTERVAL = 30
# Seconds between two heartbeats of this instance in the external database.
HEARTBEAT_INTERVAL = 60
# An instance without a heartbeat for this long has stopped; its name is free again.
INSTANCE_TIMEOUT = 180
# Seconds of the timer that drives the retries and the heartbeat.
TIMER_INTERVAL = 5
# Server-wide lock name prefix for creating and upgrading the shared scheme.
SCHEME_LOCK = "mmpp_scheme"
# Seconds the first start waits for another instance creating the scheme.
SCHEME_LOCK_WAIT = 30
# Row numbers in one query; older SQLite versions take 999 values.
IDS_PER_QUERY = 500
# Folder in the plugin data folder for the dumps made before a scheme upgrade.
BACKUP_FOLDER = "backups"
# The copy of the database in use a user saves before an import, in the data folder.
IMPORT_BACKUP_NAME = "MaintenanceManagerProPlus-backup-before-import-"
_IMPORT_BACKUP = re.compile(
    re.escape(IMPORT_BACKUP_NAME) + r"\d{8}-\d{4}(-\d{1,4})?\.(db|sql)", re.ASCII
)
NO_DATABASE_FILE = "This is no database of this plugin, or it is damaged."
DAMAGED_DUMP = "The dump file is damaged."


def _copySQLiteFile(source, target):
    """Copies a SQLite file into a new one; the source is only read."""
    uri = Path(source).resolve().as_uri() + "?mode=ro"
    with (
        closing(sqlite3.connect(uri, uri=True)) as original,
        closing(sqlite3.connect(target)) as copy,
    ):
        original.backup(copy)
        if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("The local database is damaged")


class _NoSuchTask(Exception):
    """Rolls a done task with a part swap back when the task is gone."""


class DatabaseUnavailable(Exception):
    """The database cannot be read, or not be written, in its current state."""

    MESSAGES = {
        STATUS_CONNECTING: "The external database is not reachable",
        STATUS_UPGRADE_NEEDED: "The external database scheme is outdated; upgrade it in "
        "the settings",
        STATUS_NEWER: "The external database scheme is newer than this plugin; update "
        "the plugin",
        STATUS_NAME_IN_USE: "Another running OctoPrint uses this instance name in the "
        "external database",
        STATUS_UPGRADE_FAILED: "The local database scheme could not be upgraded; see "
        "the OctoPrint log",
    }

    def __init__(self, status):
        super().__init__(self.MESSAGES.get(status, "The database is not available"))
        self.status = status


class SchemeLocked(Exception):
    """Another instance is creating or upgrading the shared scheme right now."""


class DatabaseRefused(ValueError):
    """The database cannot do what was asked; the message is meant for the user."""


class DatabaseManager:
    """Own the database connection (SQLite or external MySQL/MariaDB) and all queries.

    Rows of every model carry the instance name, so several OctoPrint instances can
    share one external database.
    """

    # Seconds the readability check waits for a lock held by another connection.
    CHECK_TIMEOUT = 5.0

    def __init__(
        self,
        dataFolder,
        instanceName,
        logger=None,
        settings=None,
        instanceId=None,
        pluginVersion="",
        host="",
        onStatusChange=None,
        onReadableTick=None,
    ):
        self.dataFolder = dataFolder
        self.fileLocation = os.path.join(dataFolder, DATABASE_FILE_NAME)
        self.instanceName = instanceName
        self.settings = settings or DatabaseSettings()
        self.instanceId = instanceId or uuid.uuid4().hex
        self.pluginVersion = pluginVersion or ""
        self.host = host or ""
        self._logger = logger or logging.getLogger(__name__)
        self._database = None
        # Builds the external database; tests put a second SQLite file in its place.
        self._buildExternal = dbbackend.buildMySQL
        self._onStatusChange = onStatusChange
        self._onReadableTick = onReadableTick
        self._reconnect = False
        self._status = STATUS_CONNECTING
        # Whether the external database was readable once, so its data may be in memory.
        self._wasReadable = False
        # User-facing reason why the database in use is not usable.
        self._lastError = None
        # Scheme version of the database in use, as last read.
        self._schemeVersion = None
        self._startedAt = None
        self._lastAttempt = None
        self._lastHeartbeat = None
        self._tickLock = threading.Lock()
        # Path of the dump saved before the last scheme upgrade by hand.
        self.lastUpgradeBackup = None
        self._timer = None

    # ~~ state

    @property
    def external(self):
        """Whether an external database is configured instead of the local SQLite file."""
        return self.settings.useExternal

    @property
    def status(self):
        """Current database status."""
        return self._status

    @property
    def readable(self):
        """Whether the database can be read in the current status."""
        return self._status in READABLE_STATES

    @property
    def writable(self):
        """Whether the database can be written (status OK)."""
        return self._status == STATUS_OK

    @property
    def lastError(self):
        """The last database error, or None."""
        return self._lastError

    @property
    def schemeVersion(self):
        """Schema version of the open database."""
        return self._schemeVersion

    def _setStatus(self, status, error=None):
        before = self._status
        self._status = status
        self._wasReadable = self._wasReadable or status in READABLE_STATES
        self._lastError = error
        if status != before:
            self._logger.info("Database state: %s (was %s)", status, before)
            if self._onStatusChange is not None:
                try:
                    self._onStatusChange(
                        status,
                        before not in READABLE_STATES and status in READABLE_STATES,
                    )
                except Exception:
                    self._logger.exception("Handling the database state change failed")

    @contextmanager
    def _session(self, write=False):
        """A connection for one call; refused while the state does not allow it."""
        if (write and self._status != STATUS_OK) or (
            not write and self._status not in READABLE_STATES
        ):
            raise DatabaseUnavailable(self._status)
        try:
            with self._database.connection_context():
                if not (write and self.external):
                    yield
                    return
                with self._database.atomic():
                    # A conditional UPDATE locks the registry row until commit, so
                    # takeover cannot race the following writes (CLIENT.FOUND_ROWS).
                    owned = (
                        InstanceModel.update(lastSeen=self._serverNow())
                        .where(
                            (InstanceModel.instanceName == self.instanceName)
                            & (InstanceModel.instanceId == self.instanceId)
                            & InstanceModel.lastSeen.is_null(False)
                        )
                        .execute()
                    )
                    if not owned:
                        # None after this instance has signed off itself.
                        holder = InstanceModel.get_or_none(
                            (InstanceModel.instanceName == self.instanceName)
                            & (InstanceModel.instanceId != self.instanceId)
                        )
                        if holder is not None:
                            self._logNameTaken(holder.host)
                        self._setStatus(STATUS_NAME_IN_USE)
                        raise DatabaseUnavailable(self._status)
                    yield
        except Exception as error:
            if self.external and dbbackend.isConnectionError(error):
                self._connectionLost(error)
            raise

    def _logNameTaken(self, host):
        # Only the log names the other instance: the state goes to every user.
        self._logger.error(
            "The instance name %s was taken by %s",
            self.instanceName,
            host or "another OctoPrint",
        )

    def _connectionLost(self, error):
        self._lastAttempt = time.monotonic()
        self._reconnect = True
        self._setStatus(STATUS_CONNECTING, dbbackend.classifyConnectionError(error))

    # ~~ open and close

    def initialize(self):
        """Opens the database in use; an external one that fails is tried again later."""
        if not self.external:
            self._initializeLocal()
            isUpgraded = self._schemeVersion >= CURRENT_DATABASE_SCHEME_VERSION
            self._status = STATUS_OK if isUpgraded else STATUS_UPGRADE_FAILED
            return
        dbbackend.validateInstanceName(self.instanceName)
        self._startedAt = datetime.now()
        self._logger.info("Using the external database %r", self.settings)
        if self._buildDatabase():
            self._openExternal()

    def _initializeLocal(self, backup=True):
        """Opens the SQLite file and creates or upgrades the scheme.

        An unreadable file is kept aside. Before an upgrade the file is copied, unless
        backup is False; without that copy it is not upgraded. If it stays on an older
        scheme, schemeVersion and lastError tell so.
        """
        if os.path.exists(self.fileLocation) and not self._isReadable():
            self._moveAside()

        self._database = SqliteDatabase(self.fileLocation)
        # One database per process, so the models stay bound to it.
        self._database.bind(MODELS)
        with self._database.connection_context():
            # Before create_tables, so the copy is the file as the older plugin left it.
            upgradable = not backup or self._backupBeforeUpgrade()
            self._database.create_tables(MODELS)
            self._checkSchemeVersion(upgradable)
            self._schemeVersion = self._readSchemeVersion()
        if self._schemeVersion < CURRENT_DATABASE_SCHEME_VERSION:
            self._lastError = UPGRADE_FAILED if upgradable else UPGRADE_BACKUP_FAILED

        legacy = os.path.join(self.dataFolder, LEGACY_FILE_NAME)
        if os.path.exists(legacy):
            self._logger.info(
                "%s is no longer read, the counters are kept in %s",
                legacy,
                self.fileLocation,
            )

    def _buildDatabase(self):
        try:
            self._database = self._buildExternal(self.settings)
        except Exception as error:
            self._logger.error("Could not set up the external database: %s", error)
            self._lastAttempt = time.monotonic()
            self._setStatus(STATUS_CONNECTING, dbbackend.classifyConnectionError(error))
            return False
        self._database.bind(MODELS)
        return True

    def _isMySQL(self):
        return self._database is not None and dbbackend.isMySQL(self._database)

    def _openExternal(self):
        """Connects, creates or checks the scheme and claims the instance name."""
        self._lastAttempt = time.monotonic()
        error = None
        try:
            with self._database.connection_context():
                version = self._prepareExternalScheme()
                self._schemeVersion = version
                if version < CURRENT_DATABASE_SCHEME_VERSION:
                    status = STATUS_UPGRADE_NEEDED
                    self._logger.warning(
                        "The external database has scheme version %s, this plugin needs "
                        "%s:"
                        " upgrade it in the plugin settings",
                        version,
                        CURRENT_DATABASE_SCHEME_VERSION,
                    )
                elif version > CURRENT_DATABASE_SCHEME_VERSION:
                    status = STATUS_NEWER
                    self._logger.warning(
                        "The external database has scheme version %s, newer than %s of"
                        " this plugin: read only until the plugin is updated",
                        version,
                        CURRENT_DATABASE_SCHEME_VERSION,
                    )
                else:
                    status = STATUS_OK
                if status in READABLE_STATES:
                    holder = self._claimInstance()
                    if holder is not None:
                        status = STATUS_NAME_IN_USE
                        # Only the log names the holder: the state goes to every user.
                        self._logger.error(
                            "The instance name %s is in use by %s; this instance does not"
                            " use the external database until that one stops or the name"
                            " is changed",
                            self.instanceName,
                            holder or "another OctoPrint",
                        )
                    else:
                        self._lastHeartbeat = time.monotonic()
        except Exception as exception:
            self._logger.warning("The external database is not usable: %s", exception)
            status = STATUS_CONNECTING
            error = dbbackend.classifyConnectionError(exception)
        self._setStatus(status, error)
        return status

    def _prepareExternalScheme(self):
        """The scheme version; an empty database gets the plugin's tables first."""
        version = self._readSchemeVersion()
        if version is not None:
            return version
        with self._schemeLock(SCHEME_LOCK_WAIT):
            # Another instance may have created it while this one waited.
            version = self._readSchemeVersion()
            if version is not None:
                return version
            self._logger.info("Creating the tables in the external database")
            self._database.create_tables(MODELS)
            self._convertToUtf8mb4()
            try:
                PluginMetaDataModel.create(
                    key=PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION,
                    value=str(CURRENT_DATABASE_SCHEME_VERSION),
                )
            except IntegrityError:
                pass
            return self._readSchemeVersion()

    def _readSchemeVersion(self, database=None):
        database = database or self._database
        if PluginMetaDataModel._meta.table_name not in database.get_tables():
            return None
        row = (
            PluginMetaDataModel.select()
            .where(
                PluginMetaDataModel.key == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
            )
            .bind(database)
            .first()
        )
        return int(row.value) if row is not None else None

    def _convertToUtf8mb4(self):
        # Tables take the database's character set; notes need utf8mb4 for every
        # character.
        if not self._isMySQL():
            return
        charset = self._database.execute_sql(
            "SELECT @@character_set_database"
        ).fetchone()[0]
        if charset == "utf8mb4":
            return
        for model in MODELS:
            table = dbbackend.assertSafeIdentifier(model._meta.table_name)
            self._database.execute_sql(
                "ALTER TABLE `%s` CONVERT TO CHARACTER SET utf8mb4" % table
            )

    @contextmanager
    def _schemeLock(self, wait):
        """Keeps other instances from creating or upgrading the scheme meanwhile."""
        if not self._isMySQL():
            yield
            return
        name = "%s.%s" % (SCHEME_LOCK, self.settings.name)
        got = self._database.execute_sql(
            "SELECT GET_LOCK(%s, %s)", (name[:64], int(wait))
        ).fetchone()[0]
        if got != 1:
            raise SchemeLocked(name)
        try:
            yield
        finally:
            self._database.execute_sql("SELECT RELEASE_LOCK(%s)", (name[:64],))

    def _serverNow(self, database=None):
        # The server clock, so instances on different machines compare the same time.
        database = database or self._database
        if dbbackend.isMySQL(database):
            return database.execute_sql("SELECT NOW(6)").fetchone()[0]
        return datetime.now()

    def _nameIsFree(self, now):
        # Condition on a row of InstanceModel: this instance may take its name.
        return (
            (InstanceModel.instanceId == self.instanceId)
            | InstanceModel.lastSeen.is_null()
            | (InstanceModel.lastSeen < now - timedelta(seconds=INSTANCE_TIMEOUT))
        )

    def _isNameTaken(self, database, name):
        """Whether another running instance has the name in this database."""
        return (
            InstanceModel.select()
            .where(
                (InstanceModel.instanceName == name)
                & ~self._nameIsFree(self._serverNow(database))
            )
            .bind(database)
            .exists()
        )

    def _claimInstance(self):
        """Marks the instance name as used by this instance.

        Returns None when claimed, else the host of the instance that holds the name.
        """
        now = self._serverNow()
        own = InstanceModel.instanceName == self.instanceName
        fields = {
            "instanceId": self.instanceId,
            "host": self.host,
            "pluginVersion": self.pluginVersion,
            "schemeVersion": CURRENT_DATABASE_SCHEME_VERSION,
            "startedAt": self._startedAt,
            "lastSeen": now,
        }
        # Takes this instance's spelling of the name, which MySQL compares case-blind.
        if (
            InstanceModel.update(instanceName=self.instanceName, **fields)
            .where(own & self._nameIsFree(now))
            .execute()
            > 0
        ):
            return None
        holder = InstanceModel.get_or_none(own)
        if holder is not None:
            return holder.host
        try:
            InstanceModel.create(instanceName=self.instanceName, **fields)
        except IntegrityError:
            holder = InstanceModel.get_or_none(own)
            return holder.host if holder is not None else ""
        return None

    def start(self):
        """Starts the timer that retries an external database and keeps the heartbeat."""
        if not self.external or self._timer is not None:
            return
        from octoprint.util import RepeatedTimer

        self._timer = RepeatedTimer(TIMER_INTERVAL, self._timerTick, daemon=True)
        self._timer.start()

    def _timerTick(self):
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            self.tick()
        except Exception:
            self._logger.exception("The database timer failed")

    def tick(self):
        """Tries an unusable external database again, else keeps the heartbeat."""
        if not self.external:
            return
        if not self._tickLock.acquire(blocking=False):
            return
        try:
            now = time.monotonic()
            if self._status in READABLE_STATES:
                if self._onReadableTick is not None:
                    self._onReadableTick()
                if self._status not in READABLE_STATES:
                    return
                if (
                    self._lastHeartbeat is not None
                    and now - self._lastHeartbeat < HEARTBEAT_INTERVAL
                ):
                    return
                self._heartbeat()
                return
            if self._lastAttempt is not None and now - self._lastAttempt < RETRY_INTERVAL:
                return
            if self._reconnect:
                if hasattr(self._database, "close_idle"):
                    self._database.close_idle()
                self._database = None
                self._reconnect = False
            if self._database is None and not self._buildDatabase():
                return
            self._openExternal()
        finally:
            self._tickLock.release()

    def _heartbeat(self):
        """Marks this instance as running and picks up a scheme upgraded meanwhile."""
        self._lastHeartbeat = time.monotonic()
        try:
            with self._database.connection_context():
                version = self._readSchemeVersion()
                if version is not None and version > CURRENT_DATABASE_SCHEME_VERSION:
                    self._schemeVersion = version
                    if self._status != STATUS_NEWER:
                        self._logger.warning(
                            "Another instance upgraded the external database to scheme"
                            " version %s: read only until this plugin is updated",
                            version,
                        )
                        self._setStatus(STATUS_NEWER)
                holder = self._claimInstance()
                if holder is not None:
                    self._logNameTaken(holder)
                    self._setStatus(STATUS_NAME_IN_USE)
        except Exception as error:
            self._connectionLost(error)
            self._logger.warning("The database heartbeat failed: %s", error)

    def close(self):
        """Stop the timer, free the instance name in a shared database and close it."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._database is None:
            return
        if self.external and self._status in READABLE_STATES:
            # Frees the name right away for a restart elsewhere.
            try:
                with self._database.connection_context():
                    InstanceModel.update(lastSeen=None).where(
                        (InstanceModel.instanceName == self.instanceName)
                        & (InstanceModel.instanceId == self.instanceId)
                    ).execute()
            except Exception as error:
                self._logger.warning("Could not sign off in the database: %s", error)
        try:
            if hasattr(self._database, "close_all"):
                self._database.close_all()
            elif not self._database.is_closed():
                self._database.close()
        except Exception:
            self._logger.exception("Closing the database failed")

    def loadCounters(self):
        """Returns the counters stored for this instance, or None if there are none
        yet."""
        with self._session():
            row = CountersModel.get_or_none(
                CountersModel.instanceName == self.instanceName
            )
            if row is None:
                return None
            heaters = HeaterTimeModel.select().where(
                HeaterTimeModel.instanceName == self.instanceName
            )
            heaterTime = {heater.heater: heater.seconds for heater in heaters}
            fans = FanTimeModel.select().where(
                FanTimeModel.instanceName == self.instanceName
            )
            fanTime = {fan.fan: fan.seconds for fan in fans}
            tools = ToolCountersModel.select().where(
                ToolCountersModel.instanceName == self.instanceName
            )
            heads = {tool.tool: tool for tool in tools}
            motors = MotorTravelModel.select().where(
                MotorTravelModel.instanceName == self.instanceName
            )
            motorTravel = {motor.motor: motor.travel for motor in motors}
            filters = list(self._ownFilters())
        filterTime = {str(row.databaseId): row.seconds for row in filters}
        filterBases = {
            str(row.databaseId): (row.printerRaw, row.printerRawAt)
            for row in filters
            if row.printerRaw is not None and row.printerRawAt is not None
        }
        count = max(heads) + 1 if heads else 1
        perHead = {}
        for counter, field in HEAD_COUNTERS.items():
            stored = {index: getattr(head, counter) for index, head in heads.items()}
            if any(value is not None for value in stored.values()):
                # A head not counted yet goes on from the whole printer's counter.
                perHead[field] = [
                    getattr(row, counter) if stored.get(index) is None else stored[index]
                    for index in range(count)
                ]
        return {
            "trackingStarted": row.trackingStarted,
            "printTime": row.printTime,
            "powerOnTime": row.powerOnTime,
            "axisX": row.axisX,
            "axisY": row.axisY,
            "axisZ": row.axisZ,
            "extrusion": [
                heads[index].extrusion if index in heads else 0.0
                for index in range(count)
            ],
            "toolChanges": [
                heads[index].toolChanges if index in heads else 0
                for index in range(count)
            ],
            "filamentChanges": row.filamentChanges,
            "prints": row.prints,
            "heaterTime": heaterTime,
            "fanTime": fanTime,
            "motorTravel": motorTravel,
            "filterTime": filterTime,
            "filterBases": filterBases,
            **perHead,
        }

    def saveCounters(self, values):
        """Stores the counters of this instance in one transaction."""
        fields = {
            "trackingStarted": values["trackingStarted"],
            "printTime": values["printTime"],
            "powerOnTime": values.get("powerOnTime") or 0,
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "filamentChanges": values.get("filamentChanges") or 0,
            "prints": values.get("prints") or 0,
            "updated": datetime.now(),
        }
        extrusion = list(values.get("extrusion") or [])
        toolChanges = list(values.get("toolChanges") or [])
        with self._session(write=True):
            with self._database.atomic():
                # Update, else insert: works the same on every database backend.
                changed = (
                    CountersModel.update(**fields)
                    .where(CountersModel.instanceName == self.instanceName)
                    .execute()
                )
                if changed == 0:
                    CountersModel.create(instanceName=self.instanceName, **fields)
                for heater, seconds in values.get("heaterTime", {}).items():
                    self._saveHeaterTime(heater, seconds, fields["updated"])
                for fan, seconds in values.get("fanTime", {}).items():
                    self._saveFanTime(fan, seconds, fields["updated"])
                for motor, travel in (values.get("motorTravel") or {}).items():
                    self._saveMotorTravel(motor, travel, fields["updated"])
                bases = values.get("filterBases") or {}
                for filterId, seconds in (values.get("filterTime") or {}).items():
                    self._saveFilterTime(
                        filterId, seconds, bases.get(filterId), fields["updated"]
                    )
                for tool in range(max(len(extrusion), len(toolChanges))):
                    self._saveToolCounters(
                        tool,
                        extrusion[tool] if tool < len(extrusion) else 0.0,
                        toolChanges[tool] if tool < len(toolChanges) else 0,
                        {
                            counter: values[field][tool]
                            for counter, field in HEAD_COUNTERS.items()
                            if tool < len(values.get(field) or [])
                        },
                        fields["updated"],
                    )
                self._saveUsageDay(values, fields["updated"])

    def loadCountersUpdated(self):
        """When the counters of this instance were last saved, or None."""
        with self._session():
            row = CountersModel.get_or_none(
                CountersModel.instanceName == self.instanceName
            )
            return row.updated if row is not None else None

    def _saveHeaterTime(self, heater, seconds, updated):
        changed = (
            HeaterTimeModel.update(seconds=seconds, updated=updated)
            .where(
                (HeaterTimeModel.instanceName == self.instanceName)
                & (HeaterTimeModel.heater == heater)
            )
            .execute()
        )
        if changed == 0:
            HeaterTimeModel.create(
                instanceName=self.instanceName,
                heater=heater,
                seconds=seconds,
                updated=updated,
            )

    def _saveFanTime(self, fan, seconds, updated):
        changed = (
            FanTimeModel.update(seconds=seconds, updated=updated)
            .where(
                (FanTimeModel.instanceName == self.instanceName)
                & (FanTimeModel.fan == fan)
            )
            .execute()
        )
        if changed == 0:
            FanTimeModel.create(
                instanceName=self.instanceName,
                fan=fan,
                seconds=seconds,
                updated=updated,
            )

    def _saveMotorTravel(self, motor, travel, updated):
        changed = (
            MotorTravelModel.update(travel=travel, updated=updated)
            .where(
                (MotorTravelModel.instanceName == self.instanceName)
                & (MotorTravelModel.motor == motor)
            )
            .execute()
        )
        if changed == 0:
            MotorTravelModel.create(
                instanceName=self.instanceName,
                motor=motor,
                travel=travel,
                updated=updated,
            )

    def _saveFilterTime(self, filterId, seconds, base, updated):
        # Update only: the filter's row is made with it, and a deleted one stays gone.
        fields = {"seconds": int(seconds), "updated": updated}
        if base is not None:
            fields["printerRaw"], fields["printerRawAt"] = base
        AirFilterModel.update(**fields).where(self._ownFilter(filterId)).execute()

    def _saveToolCounters(self, tool, extrusion, toolChanges, perHead, updated):
        # perHead: print time and prints, only where the heads are counted apart.
        fields = {
            "extrusion": extrusion,
            "toolChanges": toolChanges,
            "updated": updated,
            **perHead,
        }
        changed = (
            ToolCountersModel.update(**fields)
            .where(
                (ToolCountersModel.instanceName == self.instanceName)
                & (ToolCountersModel.tool == tool)
            )
            .execute()
        )
        if changed == 0:
            ToolCountersModel.create(instanceName=self.instanceName, tool=tool, **fields)

    def _saveUsageDay(self, values, updated):
        # One row per day, overwritten by each save: it ends up with the day's last
        # values.
        counters = json.dumps(triggerValues(values), sort_keys=True)
        changed = (
            UsageDayModel.update(counters=counters, updated=updated)
            .where(
                (UsageDayModel.instanceName == self.instanceName)
                & (UsageDayModel.day == updated.date())
            )
            .execute()
        )
        if changed == 0:
            UsageDayModel.create(
                instanceName=self.instanceName,
                day=updated.date(),
                counters=counters,
                updated=updated,
            )

    def loadUsageBaseline(self, windowStart):
        """The stored counters as they were at windowStart (a datetime).

        That is the newest day row saved before it; without one, the oldest row.
        Counters are only saved when they change, so no row in between means no
        use. added holds the counters that row lacks, as first stored after it.
        Returns {"updated": datetime, "counters": dict, "added": {key: {"updated":
        datetime, "value": number}}} or None.
        """
        own = UsageDayModel.instanceName == self.instanceName
        with self._session():
            row = (
                UsageDayModel.select()
                .where(own & (UsageDayModel.updated <= windowStart))
                .order_by(UsageDayModel.updated.desc())
                .first()
            )
            if row is None:
                row = (
                    UsageDayModel.select()
                    .where(own)
                    .order_by(UsageDayModel.updated)
                    .first()
                )
            if row is None:
                return None
            counters = json.loads(row.counters or "{}")
            return {
                "updated": row.updated,
                "counters": counters,
                "added": self._countersAddedAfter(row.updated, counters),
            }

    def _countersAddedAfter(self, moment, known):
        # Called within a session.
        later = UsageDayModel.select().where(
            (UsageDayModel.instanceName == self.instanceName)
            & (UsageDayModel.updated > moment)
        )
        newest = later.order_by(UsageDayModel.updated.desc()).first()
        if newest is None:
            return {}
        missing = set(json.loads(newest.counters or "{}")) - set(known)
        added = {}
        if not missing:
            return added
        for row in later.order_by(UsageDayModel.updated):
            counters = json.loads(row.counters or "{}")
            for key in missing & set(counters):
                added[key] = {"updated": row.updated, "value": counters[key]}
            missing -= set(added)
            if not missing:
                break
        return added

    def loadUsageBefore(self, moment):
        """The stored counters of the newest day row saved before moment (a datetime).

        None when there is none: nothing was counted before it.
        """
        own = UsageDayModel.instanceName == self.instanceName
        with self._session():
            row = (
                UsageDayModel.select()
                .where(own & (UsageDayModel.updated <= moment))
                .order_by(UsageDayModel.updated.desc())
                .first()
            )
            if row is None:
                return None
            return json.loads(row.counters or "{}")

    # ~~ job and trip counters

    def loadTrips(self):
        """The stored job and trips of this instance, by key (utils/trips.py KEYS)."""
        with self._session():
            rows = TripModel.select().where(TripModel.instanceName == self.instanceName)
            return {
                row.trip: {
                    "startedAt": row.startedAt,
                    "endedAt": row.endedAt,
                    "baseline": json.loads(row.baseline or "{}"),
                    "final": json.loads(row.final) if row.final is not None else None,
                }
                for row in rows
            }

    def saveTrip(self, key, entry):
        """Stores the job or a trip: startedAt, endedAt, baseline and final counters."""
        fields = {
            "startedAt": entry["startedAt"],
            "endedAt": entry["endedAt"],
            "baseline": json.dumps(entry["baseline"], sort_keys=True),
            "final": json.dumps(entry["final"], sort_keys=True)
            if entry["final"] is not None
            else None,
            "updated": datetime.now(),
        }
        own = (TripModel.instanceName == self.instanceName) & (TripModel.trip == key)
        with self._session(write=True):
            with self._database.atomic():
                changed = TripModel.update(**fields).where(own).execute()
                if changed == 0:
                    TripModel.create(instanceName=self.instanceName, trip=key, **fields)

    # ~~ printer setup

    def loadPrinterSetup(self):
        """The facts last detected for this instance and when, or None."""
        with self._session():
            row = PrinterSetupModel.get_or_none(
                PrinterSetupModel.instanceName == self.instanceName
            )
            if row is None:
                return None
            return {"facts": json.loads(row.facts or "{}"), "detectedAt": row.detectedAt}

    def savePrinterSetup(self, facts, detectedAt):
        """Store the detected printer setup of this instance."""
        fields = {"facts": json.dumps(facts, sort_keys=True), "detectedAt": detectedAt}
        own = PrinterSetupModel.instanceName == self.instanceName
        with self._session(write=True):
            with self._database.atomic():
                changed = PrinterSetupModel.update(**fields).where(own).execute()
                if changed == 0:
                    PrinterSetupModel.create(instanceName=self.instanceName, **fields)

    # ~~ maintenance mode

    def loadMaintenanceMode(self):
        """Whether this instance is in maintenance mode, since when and by whom."""
        with self._session():
            row = MaintenanceModeModel.get_or_none(
                MaintenanceModeModel.instanceName == self.instanceName
            )
            if row is None:
                return {"active": False, "since": None, "user": None}
            return {"active": bool(row.active), "since": row.since, "user": row.user}

    def saveMaintenanceMode(self, active, since, user):
        """Store the maintenance mode state of this instance."""
        fields = {"active": bool(active), "since": since, "user": user}
        own = MaintenanceModeModel.instanceName == self.instanceName
        with self._session(write=True):
            with self._database.atomic():
                changed = MaintenanceModeModel.update(**fields).where(own).execute()
                if changed == 0:
                    MaintenanceModeModel.create(instanceName=self.instanceName, **fields)

    # ~~ air filters

    def loadFilters(self):
        """The air filters of this instance, oldest first."""
        with self._session():
            return [self._filterDict(row) for row in self._ownFilters()]

    def createFilter(self, fields):
        """Stores a new air filter; its run time starts at zero. Returns it with its
        id."""
        with self._session(write=True):
            row = AirFilterModel.create(
                instanceName=self.instanceName,
                updated=datetime.now(),
                **self._filterFields(fields),
            )
            return self._filterDict(row)

    def updateFilter(self, filterId, fields, forgetBase=False):
        """Changes an air filter; returns it, or None if this instance has no such filter.

        forgetBase drops the last reading of a printer counter.
        """
        values = {"updated": datetime.now(), **self._filterFields(fields)}
        if forgetBase:
            values["printerRaw"] = None
            values["printerRawAt"] = None
        with self._session(write=True):
            with self._database.atomic():
                changed = (
                    AirFilterModel.update(**values)
                    .where(self._ownFilter(filterId))
                    .execute()
                )
                if changed == 0:
                    return None
                return self._filterDict(AirFilterModel.get(self._ownFilter(filterId)))

    def deleteFilter(self, filterId):
        """Deletes an air filter; returns False if there was none."""
        with self._session(write=True):
            now = datetime.now()
            return (
                AirFilterModel.update(deleted=now, updated=now)
                .where(self._ownFilter(filterId))
                .execute()
                > 0
            )

    def _ownFilters(self):
        return (
            AirFilterModel.select()
            .where(
                (AirFilterModel.instanceName == self.instanceName)
                & AirFilterModel.deleted.is_null()
            )
            .order_by(AirFilterModel.databaseId)
        )

    def _ownFilter(self, filterId):
        try:
            databaseId = int(filterId)
        except (TypeError, ValueError):
            databaseId = -1
        return (
            (AirFilterModel.databaseId == databaseId)
            & (AirFilterModel.instanceName == self.instanceName)
            & AirFilterModel.deleted.is_null()
        )

    @staticmethod
    def _filterFields(fields):
        unknown = set(fields) - set(FILTER_FIELDS)
        if unknown:
            raise ValueError("Unknown air filter fields: {}".format(sorted(unknown)))
        return dict(fields)

    @staticmethod
    def _filterDict(row):
        airFilter = {name: getattr(row, name) for name in FILTER_FIELDS}
        airFilter["id"] = str(row.databaseId)
        airFilter["seconds"] = row.seconds
        return airFilter

    # ~~ tracked parts

    def loadParts(self):
        """The tracked parts of this instance, oldest first."""
        with self._session():
            rows = (
                PartModel.select()
                .where(
                    (PartModel.instanceName == self.instanceName)
                    & PartModel.deleted.is_null()
                )
                .order_by(PartModel.databaseId)
            )
            return [self._partDict(row) for row in rows]

    def createPart(self, fields):
        """Stores a new part and returns it with its id."""
        with self._session(write=True):
            return self._createPart(fields)

    def updatePart(self, partId, fields):
        """Changes a part; returns it, or None if this instance has no such part."""
        with self._session(write=True):
            with self._database.atomic():
                return self._updatePart(partId, fields)

    def deletePart(self, partId, fields=None):
        """Deletes a part, after writing fields (its closed period); False if none."""
        with self._session(write=True):
            return self._deletePart(partId, fields)

    def changeParts(self, plan):
        """Writes several parts in one transaction (_applyPartPlan)."""
        with self._session(write=True):
            with self._database.atomic():
                return self._applyPartPlan(plan)

    def _applyPartPlan(self, plan):
        """plan: update [(id, fields)], create (fields or None), retarget (out id, in id
        or None for the created part), add [fields] (further parts), delete [id]. Tasks on
        the out part's counters move to the in part and count again from zero. shift [(id,
        {metric: change})]: parts whose totals were corrected; what a task on them counted
        since it was last done stays. Returns the changed parts and tasks."""
        result = {"parts": [], "tasks": [], "createdId": None}
        for partId, fields in plan.get("update") or []:
            part = self._updatePart(partId, fields)
            if part is None:
                raise KeyError(partId)
            result["parts"].append(part)
        if plan.get("create") is not None:
            part = self._createPart(plan["create"])
            result["createdId"] = part["id"]
            result["parts"].append(part)
        for fields in plan.get("add") or []:
            result["parts"].append(self._createPart(fields))
        for partId in plan.get("delete") or []:
            if not self._deletePart(partId):
                raise KeyError(partId)
        for partId, changes in plan.get("shift") or []:
            for row in self._partTasks(partId):
                metric = (parsePartKey(row.counter) or (None, None))[1]
                change = changes.get(metric, 0.0)
                # A task never done counts everything the part did.
                if change and row.reference:
                    row.reference = max(row.reference + change, 0.0)
                    row.updated = datetime.now()
                    row.save()
                    result["tasks"].append(self._taskDict(row))
        retarget = plan.get("retarget")
        if retarget is not None:
            outId, inId = retarget
            if inId is None:
                inId = result["createdId"]
            for row in self._partTasks(outId):
                row.counter = retargetKey(row.counter, outId, inId)
                row.reference = 0.0
                row.alertedStatus = "ok"
                row.updated = datetime.now()
                row.save()
                result["tasks"].append(self._taskDict(row))
        return result

    def _partTasks(self, partId):
        """The task rows of this instance that count on a part."""
        prefix = "%s%d:" % (PART_PREFIX, int(partId))
        return list(
            MaintenanceTaskModel.select().where(
                (MaintenanceTaskModel.instanceName == self.instanceName)
                & MaintenanceTaskModel.counter.startswith(prefix)
            )
        )

    def _createPart(self, fields):
        row = PartModel.create(
            instanceName=self.instanceName,
            updated=datetime.now(),
            **self._partFields(fields),
        )
        return self._partDict(row)

    def _updatePart(self, partId, fields):
        changed = (
            PartModel.update(updated=datetime.now(), **self._partFields(fields))
            .where(self._ownPart(partId))
            .execute()
        )
        if changed == 0:
            return None
        return self._partDict(PartModel.get(self._ownPart(partId)))

    def _deletePart(self, partId, fields=None):
        now = datetime.now()
        values = {"deleted": now, "updated": now, **self._partFields(fields or {})}
        return PartModel.update(**values).where(self._ownPart(partId)).execute() > 0

    def _ownPart(self, partId):
        try:
            databaseId = int(partId)
        except (TypeError, ValueError):
            databaseId = -1
        return (
            (PartModel.databaseId == databaseId)
            & (PartModel.instanceName == self.instanceName)
            & PartModel.deleted.is_null()
        )

    @staticmethod
    def _partFields(fields):
        unknown = set(fields) - set(PART_FIELDS)
        if unknown:
            raise ValueError("Unknown part fields: {}".format(sorted(unknown)))
        fields = dict(fields)
        if "periods" in fields:
            fields["periods"] = json.dumps(
                list(fields["periods"] or []), separators=(",", ":"), sort_keys=True
            )
        if "bedTypes" in fields:
            fields["bedTypes"] = json.dumps(
                list(fields["bedTypes"] or []), separators=(",", ":")
            )
        if "guides" in fields:
            fields["guides"] = DatabaseManager._dumpGuides(fields["guides"])
        return fields

    @staticmethod
    def _partDict(row):
        part = {name: getattr(row, name) for name in PART_FIELDS}
        try:
            periods = json.loads(part["periods"] or "[]")
        except ValueError:
            periods = []
        part["periods"] = (
            [period for period in periods if isinstance(period, dict)]
            if isinstance(periods, list)
            else []
        )
        try:
            bedTypes = json.loads(part["bedTypes"] or "[]")
        except ValueError:
            bedTypes = []
        part["bedTypes"] = (
            [value for value in bedTypes if isinstance(value, str)]
            if isinstance(bedTypes, list)
            else []
        )
        part["guides"] = loadGuideIds(part["guides"])
        part["id"] = row.databaseId
        part["created"] = row.created
        return part

    # ~~ guides

    def loadGuides(self):
        """The guides of this instance, oldest first."""
        with self._session():
            rows = (
                GuideModel.select()
                .where(GuideModel.instanceName == self.instanceName)
                .order_by(GuideModel.databaseId)
            )
            return [self._guideDict(row) for row in rows]

    def createGuide(self, fields):
        """Stores a new guide and returns it with its id."""
        with self._session(write=True):
            row = GuideModel.create(
                instanceName=self.instanceName,
                updated=datetime.now(),
                **self._guideFields(fields),
            )
            return self._guideDict(row)

    def updateGuide(self, guideId, fields):
        """Changes a guide; returns it, or None if this instance has no such guide."""
        with self._session(write=True):
            with self._database.atomic():
                changed = (
                    GuideModel.update(updated=datetime.now(), **self._guideFields(fields))
                    .where(self._ownGuide(guideId))
                    .execute()
                )
                if changed == 0:
                    return None
                return self._guideDict(GuideModel.get(self._ownGuide(guideId)))

    def deleteGuide(self, guideId):
        """Deletes a guide and takes it off every task and part in one transaction.

        Returns the changed tasks and parts, or None if this instance has no such guide.
        """
        guideId = int(guideId)
        result = {"tasks": [], "parts": []}
        with self._session(write=True):
            with self._database.atomic():
                if GuideModel.delete().where(self._ownGuide(guideId)).execute() == 0:
                    return None
                now = datetime.now()
                pattern = "%{}%".format(guideId)
                for model, toDict, key in (
                    (MaintenanceTaskModel, self._taskDict, "tasks"),
                    (PartModel, self._partDict, "parts"),
                ):
                    condition = (model.instanceName == self.instanceName) & (
                        model.guides**pattern
                    )
                    if model is PartModel:
                        condition &= PartModel.deleted.is_null()
                    for row in model.select().where(condition):
                        guides = loadGuideIds(row.guides)
                        if guideId not in guides:
                            continue
                        row.guides = self._dumpGuides(
                            [item for item in guides if item != guideId]
                        )
                        row.updated = now
                        row.save()
                        result[key].append(toDict(row))
        return result

    def _ownGuide(self, guideId):
        try:
            databaseId = int(guideId)
        except (TypeError, ValueError):
            databaseId = -1
        return (GuideModel.databaseId == databaseId) & (
            GuideModel.instanceName == self.instanceName
        )

    @staticmethod
    def _guideFields(fields):
        unknown = set(fields) - set(GUIDE_FIELDS)
        if unknown:
            raise ValueError("Unknown guide fields: {}".format(sorted(unknown)))
        return dict(fields)

    @staticmethod
    def _guideDict(row):
        guide = {name: getattr(row, name) for name in GUIDE_FIELDS}
        guide["id"] = row.databaseId
        guide["created"] = row.created
        return guide

    @staticmethod
    def _dumpGuides(guides):
        return json.dumps([int(item) for item in guides or []], separators=(",", ":"))

    # ~~ maintenance tasks

    def loadTasks(self):
        """All tasks of this instance, oldest first."""
        with self._session():
            rows = (
                MaintenanceTaskModel.select()
                .where(MaintenanceTaskModel.instanceName == self.instanceName)
                .order_by(MaintenanceTaskModel.databaseId)
            )
            return [self._taskDict(row) for row in rows]

    def createTask(self, fields):
        """Stores a new task and returns it with its id."""
        with self._session(write=True):
            return self._createTask(fields)

    def _createTask(self, fields):
        row = MaintenanceTaskModel.create(
            instanceName=self.instanceName,
            updated=datetime.now(),
            **self._taskFields(fields),
        )
        return self._taskDict(row)

    def updateTask(self, taskId, fields):
        """Changes a task; returns it, or None if this instance has no such task."""
        with self._session(write=True):
            with self._database.atomic():
                changed = (
                    MaintenanceTaskModel.update(
                        updated=datetime.now(), **self._taskFields(fields)
                    )
                    .where(self._ownTask(taskId))
                    .execute()
                )
                if changed == 0:
                    return None
                return self._taskDict(MaintenanceTaskModel.get(self._ownTask(taskId)))

    def deleteTask(self, taskId):
        """Deletes a task, its log entries stay; returns False if there was none."""
        with self._session(write=True):
            return (
                MaintenanceTaskModel.delete().where(self._ownTask(taskId)).execute() > 0
            )

    def markTaskDone(self, taskId, fields, entry, counters):
        """Changes the task (new reference, or completed) and logs it in one transaction.

        entry holds the LOG_FIELDS; counters are all counters at that moment.
        Returns the changed task, or None if this instance has no such task.
        """
        with self._session(write=True):
            with self._database.atomic():
                return self._markTaskDone(taskId, fields, entry, counters)

    def markTaskDoneWithParts(self, taskId, fields, entry, counters, plan):
        """markTaskDone and a part swap (_applyPartPlan) in one transaction.

        A part created by the swap fills in the id of the entry's partSwap "in".
        Returns (task, part result), or (None, None) and writes nothing if this
        instance has no such task.
        """
        with self._session(write=True):
            try:
                with self._database.atomic():
                    result = self._applyPartPlan(plan)
                    swap = entry.get("partSwap")
                    if swap and result["createdId"] is not None:
                        swap = {**swap, "in": {**swap["in"], "id": result["createdId"]}}
                        entry = {**entry, "partSwap": swap}
                    task = self._markTaskDone(taskId, fields, entry, counters)
                    if task is None:
                        raise _NoSuchTask()
                    return task, result
            except _NoSuchTask:
                return None, None

    def _markTaskDone(self, taskId, fields, entry, counters):
        unknown = set(entry) - set(LOG_FIELDS)
        if unknown:
            raise ValueError("Unknown log fields: {}".format(sorted(unknown)))
        row = MaintenanceTaskModel.get_or_none(self._ownTask(taskId))
        if row is None:
            return None
        for name, value in self._taskFields(fields).items():
            setattr(row, name, value)
        row.updated = datetime.now()
        row.save()
        MaintenanceLogModel.create(
            instanceName=self.instanceName,
            taskId=row.databaseId,
            taskName=row.name,
            recurring=row.recurring,
            counters=json.dumps(counters, sort_keys=True),
            **self._logFields(entry),
        )
        return self._taskDict(row)

    def loadLog(self, limit=100, start=None, end=None):
        """The latest log entries of this instance, newest first.

        start and end (datetimes) limit them to entries done in [start, end).
        """
        return self.searchLog(limit=limit, start=start, end=end)[0]

    def searchLog(
        self, limit=100, offset=0, start=None, end=None, query=None, taskKey=None
    ):
        """One page of this instance's log entries, newest first, and how many match.

        start and end (datetimes) limit them to entries done in [start, end);
        taskKey ("id:<n>" or "name:<name>") to one task; query to entries whose
        task, note, user or parts contain it, case ignored. limit None means all.
        Returns (entries, total).
        """
        condition = MaintenanceLogModel.instanceName == self.instanceName
        if start is not None:
            condition &= MaintenanceLogModel.doneAt >= start
        if end is not None:
            condition &= MaintenanceLogModel.doneAt < end
        taskCondition = self._logTaskCondition(taskKey)
        if taskCondition is not None:
            condition &= taskCondition
        needle = (query or "").strip().casefold()
        with self._session():
            rows = (
                MaintenanceLogModel.select()
                .where(condition)
                .order_by(
                    MaintenanceLogModel.doneAt.desc(),
                    MaintenanceLogModel.databaseId.desc(),
                )
            )
            if not needle:
                total = rows.count()
                page = rows.offset(offset or None)
                if limit is not None:
                    page = page.limit(limit)
                return [self._logDict(row) for row in page], total
            # Parts are JSON with escaped characters: match them once loaded.
            entries = [
                entry
                for entry in (self._logDict(row) for row in rows)
                if needle in self._logText(entry)
            ]
        end = None if limit is None else offset + limit
        return entries[offset:end], len(entries)

    def logTaskOptions(self):
        """One option per task in this instance's log, the newest name of each.

        Returns [{"key", "name"}] like the task filter of searchLog takes, by name.
        """
        options = {}
        with self._session():
            rows = (
                MaintenanceLogModel.select(
                    MaintenanceLogModel.taskId, MaintenanceLogModel.taskName
                )
                .where(MaintenanceLogModel.instanceName == self.instanceName)
                .order_by(
                    MaintenanceLogModel.doneAt.desc(),
                    MaintenanceLogModel.databaseId.desc(),
                )
                .tuples()
            )
            for taskId, taskName in rows:
                key = self.logTaskKey(taskId, taskName)
                options.setdefault(key, taskName)
        return sorted(
            ({"key": key, "name": name} for key, name in options.items()),
            key=lambda option: (option["name"].casefold(), option["key"]),
        )

    def logCounterKeys(self):
        """The trigger counters of this instance's log entries, sorted."""
        with self._session():
            rows = (
                MaintenanceLogModel.select(MaintenanceLogModel.counter)
                .where(
                    (MaintenanceLogModel.instanceName == self.instanceName)
                    & MaintenanceLogModel.counter.is_null(False)
                )
                .distinct()
                .tuples()
            )
            return sorted(counter for (counter,) in rows if counter)

    def newestLogIds(self, taskIds):
        """The id of the newest log entry of each task in taskIds, by task id."""
        newest = {}
        if not taskIds:
            return newest
        with self._session():
            rows = (
                MaintenanceLogModel.select(
                    MaintenanceLogModel.databaseId, MaintenanceLogModel.taskId
                )
                .where(
                    (MaintenanceLogModel.instanceName == self.instanceName)
                    & MaintenanceLogModel.taskId.in_(list(taskIds))
                )
                .order_by(
                    MaintenanceLogModel.doneAt.desc(),
                    MaintenanceLogModel.databaseId.desc(),
                )
                .tuples()
            )
            for databaseId, taskId in rows:
                newest.setdefault(taskId, databaseId)
        return newest

    @staticmethod
    def logTaskKey(taskId, taskName):
        """Key of a task in the log; entries without a task id go by name."""
        if taskId is not None:
            return "id:{}".format(taskId)
        return "name:{}".format(taskName)

    @staticmethod
    def _logTaskCondition(taskKey):
        if not taskKey:
            return None
        kind, _, value = str(taskKey).partition(":")
        if kind == "id":
            try:
                return MaintenanceLogModel.taskId == int(value)
            except ValueError:
                raise ValueError("Unknown task key: {!r}".format(taskKey)) from None
        if kind == "name":
            return MaintenanceLogModel.taskId.is_null() & (
                MaintenanceLogModel.taskName == value
            )
        raise ValueError("Unknown task key: {!r}".format(taskKey))

    @staticmethod
    def _logText(entry):
        # Everything the history shows of an entry, folded for searching.
        texts = [entry["taskName"], entry["note"], entry["user"]]
        for part in entry["parts"]:
            texts += [part.get("name"), part.get("ref")]
        swap = entry["partSwap"] or {}
        for side in ("out", "in"):
            part = swap.get(side)
            if isinstance(part, dict):
                texts += ["#{}".format(part.get("id")), part.get("name")]
        return "\n".join(str(text) for text in texts if text).casefold()

    def _logDict(self, row):
        return {
            "id": row.databaseId,
            "taskId": row.taskId,
            "taskName": row.taskName,
            "doneAt": row.doneAt,
            "note": row.note,
            "noteDelta": row.noteDelta,
            "noteHtml": row.noteHtml,
            "parts": self._loadParts(row.parts),
            "counter": row.counter,
            "counterUsed": row.counterUsed,
            "secondsUsed": row.secondsUsed,
            "recurring": row.recurring,
            "counters": json.loads(row.counters or "{}"),
            "partSwap": self._loadSwap(row.partSwap),
            "user": row.user,
        }

    def _ownTask(self, taskId):
        return (MaintenanceTaskModel.databaseId == taskId) & (
            MaintenanceTaskModel.instanceName == self.instanceName
        )

    @staticmethod
    def _taskFields(fields):
        unknown = set(fields) - set(TASK_FIELDS)
        if unknown:
            raise ValueError("Unknown task fields: {}".format(sorted(unknown)))
        fields = dict(fields)
        if "parts" in fields:
            fields["parts"] = DatabaseManager._dumpParts(fields["parts"])
        if "guides" in fields:
            fields["guides"] = DatabaseManager._dumpGuides(fields["guides"])
        return fields

    @staticmethod
    def _logFields(entry):
        entry = dict(entry)
        if "parts" in entry:
            entry["parts"] = DatabaseManager._dumpParts(entry["parts"])
        if entry.get("partSwap") is not None:
            entry["partSwap"] = json.dumps(
                entry["partSwap"], separators=(",", ":"), sort_keys=True
            )
        return entry

    @staticmethod
    def _loadSwap(text):
        # A damaged entry reads as no swap.
        if not text:
            return None
        try:
            swap = json.loads(text)
        except ValueError:
            return None
        return swap if isinstance(swap, dict) else None

    @staticmethod
    def _dumpParts(parts):
        return json.dumps(list(parts or []), separators=(",", ":"))

    @staticmethod
    def _loadParts(text):
        # A damaged list reads as no parts instead of breaking the task list.
        try:
            parts = json.loads(text or "[]")
        except ValueError:
            return []
        if not isinstance(parts, list):
            return []
        return [part for part in parts if isinstance(part, dict)]

    @staticmethod
    def _taskDict(row):
        task = {name: getattr(row, name) for name in TASK_FIELDS}
        task["parts"] = DatabaseManager._loadParts(task["parts"])
        task["guides"] = loadGuideIds(task["guides"])
        task["id"] = row.databaseId
        return task

    # ~~ import

    def loadNames(self):
        """Every part and air filter of this instance, also the deleted ones, which the
        history still names: {"parts" and "filters": [(id, name, whether deleted)]}."""
        with self._session():
            return {
                key: [
                    (databaseId, name, deleted is not None)
                    for databaseId, name, deleted in model.select(
                        model.databaseId, model.name, model.deleted
                    )
                    .where(model.instanceName == self.instanceName)
                    .order_by(model.databaseId)
                    .tuples()
                ]
                for key, model in (("parts", PartModel), ("filters", AirFilterModel))
            }

    def ownCounts(self):
        """How many tasks, parts and history entries this instance has."""
        with self._session():
            return self._ownCounts(self._database)

    def _ownCounts(self, database):
        return {
            key: model.select()
            .where(model.instanceName == self.instanceName, *conditions)
            .bind(database)
            .count()
            for key, model, conditions in (
                ("tasks", MaintenanceTaskModel, ()),
                ("parts", PartModel, (PartModel.deleted.is_null(),)),
                ("history", MaintenanceLogModel, ()),
            )
        }

    def importTasks(self, tasks, replace=False):
        """Stores several tasks, all or none, and returns them with their ids.

        replace deletes the tasks of this instance first; their history goes on with the
        new task of the same name, else it goes by name.
        """
        own = MaintenanceTaskModel.instanceName == self.instanceName
        with self._session(write=True), self._database.atomic():
            names = {}
            if replace:
                names = dict(
                    MaintenanceTaskModel.select(
                        MaintenanceTaskModel.databaseId, MaintenanceTaskModel.name
                    )
                    .where(own)
                    .tuples()
                )
                MaintenanceTaskModel.delete().where(own).execute()
            stored = [self._createTask(fields) for fields in tasks]
            if replace:
                self._relinkLog(names)
            return stored

    def _taskIdsByName(self):
        """The id of each task of this instance whose name no other one has."""
        ids = {}
        for databaseId, name in (
            MaintenanceTaskModel.select(
                MaintenanceTaskModel.databaseId, MaintenanceTaskModel.name
            )
            .where(MaintenanceTaskModel.instanceName == self.instanceName)
            .tuples()
        ):
            ids[name] = None if name in ids else databaseId
        return ids

    def _relinkLog(self, names):
        # names: the replaced tasks by id. SQLite gives their numbers again.
        current = self._taskIdsByName()
        entries = {}
        for databaseId, taskId in (
            MaintenanceLogModel.select(
                MaintenanceLogModel.databaseId, MaintenanceLogModel.taskId
            )
            .where(
                (MaintenanceLogModel.instanceName == self.instanceName)
                & MaintenanceLogModel.taskId.is_null(False)
            )
            .tuples()
        ):
            entries.setdefault(current.get(names.get(taskId)), []).append(databaseId)
        for taskId, databaseIds in entries.items():
            for start in range(0, len(databaseIds), IDS_PER_QUERY):
                MaintenanceLogModel.update(taskId=taskId).where(
                    MaintenanceLogModel.databaseId.in_(
                        databaseIds[start : start + IDS_PER_QUERY]
                    )
                ).execute()

    def importParts(self, parts, replaced=None):
        """Stores several parts, all or none, and returns them with their ids.

        replaced ({id: fields}) are deleted first, after writing their fields.
        """
        with self._session(write=True), self._database.atomic():
            for partId, fields in (replaced or {}).items():
                self._deletePart(partId, fields)
            return [self._createPart(fields) for fields in parts]

    def importLog(self, entries, replace=False):
        """Stores several log entries (LOG_FIELDS, taskName and recurring), all or none;
        returns how many.

        replace deletes the log of this instance first, else an entry of a task at a
        second that is there already is left out. An entry belongs to the task of its
        name, if there is just one.
        """
        own = MaintenanceLogModel.instanceName == self.instanceName
        stored = 0
        with self._session(write=True), self._database.atomic():
            known = set()
            if replace:
                MaintenanceLogModel.delete().where(own).execute()
            else:
                known = {
                    (doneAt.replace(microsecond=0), taskName)
                    for doneAt, taskName in MaintenanceLogModel.select(
                        MaintenanceLogModel.doneAt, MaintenanceLogModel.taskName
                    )
                    .where(own)
                    .tuples()
                }
            tasks = self._taskIdsByName()
            for entry in entries:
                fields = dict(entry)
                taskName = fields.pop("taskName")
                recurring = fields.pop("recurring")
                if (fields["doneAt"].replace(microsecond=0), taskName) in known:
                    continue
                MaintenanceLogModel.create(
                    instanceName=self.instanceName,
                    taskId=tasks.get(taskName),
                    taskName=taskName,
                    recurring=recurring,
                    **self._logFields(fields),
                )
                stored += 1
        return stored

    # ~~ database administration

    def info(self):
        """The database in use, its state and scheme, for the settings dialog."""
        return {
            "external": self.external,
            "status": self._status,
            "error": self._lastError,
            "pluginScheme": CURRENT_DATABASE_SCHEME_VERSION,
            "databaseScheme": self._schemeVersion,
            "instanceName": self.instanceName,
            "host": self.settings.host if self.external else None,
            "name": self.settings.name if self.external else None,
            "fileLocation": self.fileLocation,
        }

    def localSummary(self, sourceName=None):
        """Scheme and row counts of what copyFromLocal() would copy from the local
        SQLite file: the rows of this instance, or of sourceName.
        """
        summary = {
            "instanceName": sourceName or self.instanceName,
            "exists": os.path.exists(self.fileLocation),
            "rows": {},
            "scheme": None,
        }
        if not summary["exists"]:
            return summary
        local = SqliteDatabase(
            "file:%s?mode=ro" % self.fileLocation,
            uri=True,
            timeout=self.CHECK_TIMEOUT,
        )
        try:
            with local.connection_context():
                tables = set(local.get_tables())
                summary["scheme"] = self._readSchemeVersion(local)
                summary["rows"] = self._countOwnRows(
                    local, tables, dbcopy.COPY_ORDER, sourceName
                )
        except Exception as error:
            self._logger.warning("Could not read %s: %s", self.fileLocation, error)
            summary["error"] = "The local database could not be read"
        finally:
            if not local.is_closed():
                local.close()
        return summary

    def externalSummary(self):
        """Row counts of this instance in the external database, None if not in use."""
        if not self.external:
            return None
        if self._database is None or self._status == STATUS_CONNECTING:
            return {"rows": {}}
        with self._database.connection_context():
            tables = set(self._database.get_tables())
            return {"rows": self._countOwnRows(self._database, tables)}

    def _countOwnRows(self, database, tables, models=dbcopy.USER_MODELS, name=None):
        # Rows of this instance, or of name, by table; an older scheme may lack some of
        # the tables.
        return {
            model._meta.table_name: (
                model.select()
                .where(model.instanceName == (name or self.instanceName))
                .bind(database)
                .count()
            )
            for model in models
            if model._meta.table_name in tables
        }

    def testConnection(self, settings, instanceName=None):
        """Tries the settings with a connection of its own; the database in use stays.

        Returns server version and character set, the scheme version, the rows of
        instanceName (default: the name in use) there by table and whether another running
        instance has that name, or the reason it failed. Other instances sharing the
        database are not named.
        """
        errors = settings.errors()
        if not settings.useExternal:
            return {"success": False, "error": "No external database is set"}
        if errors:
            return {"success": False, "error": "; ".join(errors)}
        try:
            database = self._buildExternal(settings, pooled=False)
        except Exception as error:
            return {"success": False, "error": dbbackend.classifyConnectionError(error)}
        name = instanceName or self.instanceName
        result = {"success": True, "instanceName": name, "nameInUse": False}
        try:
            database.connect()
            if dbbackend.isMySQL(database):
                version, charset = database.execute_sql(
                    "SELECT VERSION(), @@character_set_database"
                ).fetchone()
                result["serverVersion"] = version
                result["charset"] = charset
            tables = set(database.get_tables())
            result["scheme"] = self._readSchemeVersion(database)
            if InstanceModel._meta.table_name in tables:
                result["nameInUse"] = self._isNameTaken(database, name)
            result["rows"] = self._countOwnRows(database, tables, name=name)
        except Exception as error:
            self._logger.warning("Database connection test failed: %s", error)
            return {"success": False, "error": dbbackend.classifyConnectionError(error)}
        finally:
            try:
                database.close()
            except Exception:
                pass
        return result

    @contextmanager
    def _connectionTo(self, settings):
        """A connection of its own to an external database; the one in use stays."""
        errors = settings.errors()
        if errors:
            raise DatabaseRefused("; ".join(errors))
        try:
            database = self._buildExternal(settings, pooled=False)
            database.connect()
        except Exception as error:
            self._logger.warning("Could not connect to the database: %s", error)
            raise DatabaseRefused(dbbackend.classifyConnectionError(error)) from error
        try:
            yield database
        finally:
            database.close()

    def _isInUse(self, database):
        """Whether the open connection leads to the database in use, however its host is
        written: what is stored over the one shows over the other. The registry cannot
        tell them apart, as a copy of the database has the same rows.

        Raises DatabaseRefused if the data in use are in memory and their database does
        not answer: they would be stored again should it be this one.
        """
        if not self.external:
            return False
        key = "connection:" + uuid.uuid4().hex
        isKey = PluginMetaDataModel.key == key
        PluginMetaDataModel.insert(key=key, value=self.instanceName).bind(
            database
        ).execute()
        try:
            if self._database is None:
                raise DatabaseUnavailable(STATUS_CONNECTING)
            with self._database.connection_context():
                return (
                    PluginMetaDataModel.select()
                    .where(isKey)
                    .bind(self._database)
                    .exists()
                )
        except Exception as error:
            self._logger.warning("The database in use does not answer: %s", error)
            if self._wasReadable:
                raise DatabaseRefused(
                    "The database in use is not reachable: try again later or restart "
                    "OctoPrint first"
                ) from error
            return False
        finally:
            PluginMetaDataModel.delete().where(isKey).bind(database).execute()

    def deleteOwnRows(self, settings, startOver):
        """Deletes the data of the instance name in use from an external database, all of
        it or nothing; returns the number of rows.

        What was detected about the printer and the maintenance mode are kept. The
        services hold the data of the database in use in memory: there startOver(delete)
        is called, which has to run delete() and to return its result.
        """
        # Meanwhile the timer neither claims the name nor loads the services.
        with self._connectionTo(settings) as database, self._tickLock:
            version = self._readSchemeVersion(database)
            if version is None:
                return 0
            if version != CURRENT_DATABASE_SCHEME_VERSION:
                raise DatabaseUnavailable(
                    STATUS_UPGRADE_NEEDED
                    if version < CURRENT_DATABASE_SCHEME_VERSION
                    else STATUS_NEWER
                )
            if self._isInUse(database):
                deleted = startOver(lambda: self._deleteOwnRows(database))
            else:
                deleted = self._deleteOwnRows(database)
        self._logger.info(
            "Deleted the data of %s in the external database %r: %s rows",
            self.instanceName,
            settings,
            deleted,
        )
        return deleted

    def _deleteOwnRows(self, database):
        with database.atomic():
            # An UPDATE locks the registry row until commit, as in _session().
            InstanceModel.update(instanceName=InstanceModel.instanceName).where(
                InstanceModel.instanceName == self.instanceName
            ).bind(database).execute()
            if self._isNameTaken(database, self.instanceName):
                raise DatabaseUnavailable(STATUS_NAME_IN_USE)
            return sum(
                model.delete()
                .where(model.instanceName == self.instanceName)
                .bind(database)
                .execute()
                for model in dbcopy.DELETED_MODELS
            )

    def dump(self):
        """SQL text of all the plugin's tables in the external database (MySQL only)."""
        if not self.external or not self._isMySQL():
            raise DatabaseRefused("A dump is made of an external MySQL database only")
        if self._database is None or self._status == STATUS_CONNECTING:
            raise DatabaseUnavailable(STATUS_CONNECTING)
        with self._database.connection_context(), self._schemeLock(SCHEME_LOCK_WAIT):
            return self._dumpText()

    def _dumpText(self):
        # Needs an open connection and the scheme lock. The first InnoDB read establishes
        # the snapshot for all following tables.
        with self._database.atomic("REPEATABLE READ"):
            return "\n".join(
                dbbackend.dumpLines(
                    self._database,
                    MODELS,
                    self._readSchemeVersion(),
                    self.pluginVersion,
                )
            )

    # ~~ export and import of the whole database

    def exportFile(self, target):
        """Copies the local database, all instances in it, into a new file."""
        if self.external:
            raise DatabaseRefused("Only the local database is exported as a file")
        _copySQLiteFile(self.fileLocation, target)

    def backupBeforeImport(self, now=None):
        """Saves a copy of the database in use in the data folder, a file of the local
        one or a dump of the external one; returns its name."""
        text = self.dump() if self.external else None
        stem = IMPORT_BACKUP_NAME + (now or datetime.now()).strftime("%Y%m%d-%H%M")
        suffix = ".sql" if self.external else ".db"
        number = 1
        while True:
            name = stem + ("-%d" % number if number > 1 else "") + suffix
            path = os.path.join(self.dataFolder, name)
            try:
                # Takes the name at once, so no other request writes to the same file.
                with open(path, "x", encoding="utf-8"):
                    break
            except FileExistsError:
                number += 1
        unfinished = path + ".tmp"
        try:
            if text is None:
                _copySQLiteFile(self.fileLocation, unfinished)
            else:
                with open(unfinished, "w", encoding="utf-8", newline="\n") as out:
                    out.write(text)
                    out.flush()
                    os.fsync(out.fileno())
            os.replace(unfinished, path)
        except BaseException:
            for each in (unfinished, path):
                with suppress(OSError):
                    os.remove(each)
            raise
        self._logger.info("Saved a backup before an import to %s", path)
        return name

    def importBackupPath(self, name):
        """The path of a copy backupBeforeImport() made, None for any other name."""
        if not _IMPORT_BACKUP.fullmatch(name or ""):
            return None
        path = os.path.join(self.dataFolder, name)
        return path if os.path.isfile(path) else None

    def importFile(self, path, startOver):
        """Puts the data of a database file in the place of this instance's in the local
        database, all of it or nothing; the file is only read.

        startOver(replace) has to run replace() and to return its result, as for
        deleteOwnRows(). That is {"counts": ownCounts(), "maps": the new numbers of the
        rows there before}. Raises DatabaseRefused for a file that does not fit.
        """
        if self.external:
            raise DatabaseRefused(
                "A database file is imported into the local database only; the external "
                "one takes an SQL dump"
            )
        with tempfile.TemporaryDirectory() as folder:
            copy = DatabaseManager(folder, self.instanceName, self._logger)
            try:
                _copySQLiteFile(path, copy.fileLocation)
            except (sqlite3.Error, ValueError) as error:
                self._logger.warning("The file to import is not readable: %s", error)
                raise DatabaseRefused(NO_DATABASE_FILE) from error
            with copy._openCopy() as source:
                sourceName = self._nameInFile(source, takeOther=True)
                self._prepareImport(source, sourceName, NO_DATABASE_FILE)
                return self._importRows(source, sourceName, startOver)

    def importDump(self, path, startOver):
        """importFile() for a dump of the external database. It is read, never run, and
        without the rows of the other instances."""
        if not self.external:
            raise DatabaseRefused(
                "An SQL dump is imported into an external database only; the local one "
                "takes a database file"
            )
        with tempfile.TemporaryDirectory() as folder:
            source = SqliteDatabase(os.path.join(folder, DATABASE_FILE_NAME))
            with source.connection_context():
                try:
                    self._loadDump(path, source)
                except dbdump.DumpRefused as error:
                    raise DatabaseRefused(str(error)) from error
                except UnicodeDecodeError as error:
                    raise DatabaseRefused(
                        "The dump file is not UTF-8 encoded."
                    ) from error
                except (DatabaseError, TypeError, ValueError) as error:
                    self._logger.warning("The dump is not readable: %s", error)
                    raise DatabaseRefused(DAMAGED_DUMP) from error
                sourceName = self._nameInFile(source)
                self._prepareImport(source, sourceName, DAMAGED_DUMP)
                return self._importRows(source, sourceName, startOver)

    def _loadDump(self, path, target):
        # MySQL compares names case-blind, so rows spelt differently are this instance's.
        own = self.instanceName.lower()
        self._createTables(target)
        with open(path, encoding="utf-8-sig", newline="\n") as lines, target.atomic():
            for model, row in dbdump.dumpRows(
                lines, MODELS, CURRENT_DATABASE_SCHEME_VERSION
            ):
                if (
                    model not in dbcopy.DELETED_MODELS
                    or str(row.get("instanceName")).lower() != own
                ):
                    continue
                row["instanceName"] = self.instanceName
                fields = {
                    model._meta.columns[column].name: value
                    for column, value in row.items()
                }
                model.insert(**fields).bind(target).execute()

    @staticmethod
    def _createTables(database):
        # Unlike create_tables() this leaves the models bound to the database in use.
        for model in MODELS:
            SchemaManager(model, database).create_all(safe=True)

    @contextmanager
    def _openCopy(self):
        """Opens this manager's file, a disposable copy of an imported one, upgraded to
        the current scheme. The models stay bound to the database in use."""
        self._database = SqliteDatabase(self.fileLocation, pragmas={"trusted_schema": 0})
        with self._database.connection_context():
            try:
                version = self._readSchemeVersion()
            except (DatabaseError, TypeError, ValueError):
                version = None
            if version is None:
                raise DatabaseRefused(NO_DATABASE_FILE)
            if version > CURRENT_DATABASE_SCHEME_VERSION:
                raise DatabaseRefused(
                    "The file has database scheme version %s, newer than the %s of this "
                    "plugin. Update the plugin first."
                    % (version, CURRENT_DATABASE_SCHEME_VERSION)
                )
            try:
                self._createTables(self._database)
                if version < CURRENT_DATABASE_SCHEME_VERSION:
                    self._upgradeScheme(version)
                    if self._readSchemeVersion() != CURRENT_DATABASE_SCHEME_VERSION:
                        raise DatabaseRefused(
                            "The file has database scheme version %s and could not be "
                            "upgraded. See the OctoPrint log for details." % version
                        )
                isWhole = all(
                    {field.column_name for field in model._meta.sorted_fields}
                    <= {
                        column.name
                        for column in self._database.get_columns(model._meta.table_name)
                    }
                    for model in MODELS
                )
            except DatabaseError as error:
                self._logger.warning("The file to import is damaged: %s", error)
                isWhole = False
            if not isWhole:
                raise DatabaseRefused(NO_DATABASE_FILE)
            yield self._database

    def _nameInFile(self, source, takeOther=False):
        """The instance name whose rows an import takes: the one in use, or with takeOther
        the only other one."""
        names = {
            name
            for model in dbcopy.DELETED_MODELS
            for (name,) in model.select(model.instanceName)
            .distinct()
            .bind(source)
            .tuples()
        }
        if self.instanceName in names:
            return self.instanceName
        if takeOther and len(names) == 1:
            return names.pop()
        raise DatabaseRefused(
            "The file holds no data of this OctoPrint, whose instance name is %s."
            % self.instanceName
        )

    def _prepareImport(self, source, sourceName, message):
        # Before anything stops for the import, so a damaged file changes nothing.
        try:
            dbcopy.prepareImport(source, sourceName)
        except (DatabaseError, TypeError, ValueError) as error:
            self._logger.warning("The file to import is damaged: %s", error)
            raise DatabaseRefused(message) from error

    def _importRows(self, source, sourceName, startOver):
        # Meanwhile the timer neither claims the name nor loads the services.
        with self._tickLock:
            result = startOver(lambda: self._replaceOwnRows(source, sourceName))
        self._logger.info(
            "Imported the data of %s in place of that of %s: %s",
            sourceName,
            self.instanceName,
            result["counts"],
        )
        return result

    def _replaceOwnRows(self, source, sourceName):
        with self._session(write=True), self._database.atomic():
            before = dbcopy.createdTimes(self._database, self.instanceName)
            maps, _ = dbcopy.copyInstance(
                source, self._database, self.instanceName, sourceName, replace=True
            )
            return {
                "counts": self._ownCounts(self._database),
                "maps": dbcopy.followRows(
                    before, dbcopy.createdTimes(source, sourceName), maps
                ),
            }

    def _writeUpgradeBackup(self, version):
        """Saves a dump of the database about to be upgraded; returns its path."""
        folder = os.path.join(self.dataFolder, BACKUP_FOLDER)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(
            folder,
            "MaintenanceManagerProPlus-%s-scheme%s-%s.sql"
            % (
                dbbackend.assertSafeIdentifier(self.settings.name),
                version,
                datetime.now().strftime("%Y%m%d-%H%M%S"),
            ),
        )
        text = self._dumpText()
        with open(path + ".tmp", "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path + ".tmp", path)
        self._logger.info("Saved a backup of the external database to %s", path)
        return path

    def copyCommitted(self, token):
        """Return whether the database copy with this token was committed."""
        with self._session():
            return (
                PluginMetaDataModel.select()
                .where(PluginMetaDataModel.key == "copy:" + token)
                .exists()
            )

    def copyFromLocal(self, sourceName=None, checkpoint=None):
        """Copies this instance's rows from the local SQLite file into the external
        database.

        Runs at start, before anything is loaded. Returns (maps, counts), see
        utils/dbcopy.py; raises when there is nothing to copy or the target already
        holds this instance's data.
        """
        if not self.external or self._status != STATUS_OK:
            raise DatabaseUnavailable(self._status)
        if not os.path.exists(self.fileLocation):
            raise ValueError("There is no local database to copy")
        external = self._database
        # Upgrade a disposable snapshot. Never replace or modify the source file.
        with tempfile.TemporaryDirectory() as folder:
            local = DatabaseManager(folder, sourceName or self.instanceName, self._logger)
            _copySQLiteFile(self.fileLocation, local.fileLocation)
            try:
                local._initializeLocal(backup=False)
                with local._database.connection_context():
                    if local._readSchemeVersion() != CURRENT_DATABASE_SCHEME_VERSION:
                        raise ValueError("The local database could not be upgraded")
            finally:
                external.bind(MODELS)
            with local._database.connection_context(), self._session(write=True):
                maps, counts = dbcopy.copyInstance(
                    local._database, external, self.instanceName, sourceName
                )
                if checkpoint:
                    token = checkpoint(maps, counts)
                    PluginMetaDataModel.create(
                        key="copy:" + token, value=self.instanceName
                    )
        self._logger.info(
            "Copied the local data of %s into the external database: %s",
            self.instanceName,
            counts,
        )
        return maps, counts

    # ~~ scheme

    def _backupBeforeUpgrade(self):
        """Copies a local file with an older scheme; False if that failed."""
        version = self._readSchemeVersion()
        if version is None or version >= CURRENT_DATABASE_SCHEME_VERSION:
            return True
        try:
            self._backupLocalFile(version)
        except Exception:
            # Tried again on the next start, like a failed upgrade.
            self._logger.exception(
                "Could not save a backup of %s, so it is not upgraded from scheme "
                "version %s",
                self.fileLocation,
                version,
            )
            return False
        return True

    def _backupLocalFile(self, version):
        """Saves a copy of the local file next to it, named by scheme version and
        time."""
        path = Path(self.fileLocation)
        now = datetime.now().strftime("%Y%m%d-%H%M")
        target = path.with_name(
            "%s-backup-V%s-%s%s" % (path.stem, version, now, path.suffix)
        )
        if target.exists():
            self._logger.warning("The backup %s exists already and is kept", target)
            return
        # Under its name only once it is complete.
        unfinished = target.with_name(target.name + ".tmp")
        try:
            _copySQLiteFile(path, unfinished)
            os.replace(unfinished, target)
        finally:
            with suppress(OSError):
                os.remove(unfinished)
        self._logger.info("Saved a backup of the local database to %s", target)

    def _checkSchemeVersion(self, upgradable=True):
        key = PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        row = PluginMetaDataModel.get_or_none(PluginMetaDataModel.key == key)
        if row is None:
            # A new database: create_tables has just made the current scheme.
            PluginMetaDataModel.create(
                key=key, value=str(CURRENT_DATABASE_SCHEME_VERSION)
            )
            return
        version = int(row.value)
        if version > CURRENT_DATABASE_SCHEME_VERSION:
            self._logger.warning(
                "The counter database has scheme version %s, this plugin knows %s",
                row.value,
                CURRENT_DATABASE_SCHEME_VERSION,
            )
            return
        if version < CURRENT_DATABASE_SCHEME_VERSION and upgradable:
            self._upgradeScheme(version)

    def _upgradeSteps(self):
        return {
            1: self._upgradeFrom1To2,
            2: self._upgradeFrom2To3,
            3: self._upgradeFrom3To4,
            4: self._upgradeFrom4To5,
            5: self._upgradeFrom5To6,
            6: self._upgradeFrom6To7,
            7: self._upgradeFrom7To8,
            8: self._upgradeFrom8To9,
            9: self._upgradeFrom9To10,
            10: self._upgradeFrom10To11,
            11: self._upgradeFrom11To12,
            12: self._upgradeFrom12To13,
            13: self._upgradeFrom13To14,
            14: self._upgradeFrom14To15,
            15: self._upgradeFrom15To16,
            16: self._upgradeFrom16To17,
            17: self._upgradeFrom17To18,
            18: self._upgradeFrom18To19,
            19: self._upgradeFrom19To20,
            20: self._upgradeFrom20To21,
            21: self._upgradeFrom21To22,
            22: self._upgradeFrom22To23,
        }

    def _upgradeScheme(self, fromVersion):
        """Runs the upgrade steps in one transaction; a failure keeps the old version."""
        steps = self._upgradeSteps()
        version = fromVersion
        try:
            with self._database.atomic():
                while version < CURRENT_DATABASE_SCHEME_VERSION:
                    steps[version]()
                    version += 1
                PluginMetaDataModel.update(value=str(version)).where(
                    PluginMetaDataModel.key
                    == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                ).bind(self._database).execute()
        except Exception:
            # Tried again on the next start. Counters that need a missing column cannot be
            # loaded then, and TrackingService does not write what it could not load.
            self._logger.exception(
                "Upgrading the counter database from scheme version %s failed",
                fromVersion,
            )
            return
        self._logger.info("Upgraded the counter database to scheme version %s", version)

    def upgradeExternalScheme(self):
        """Upgrades the shared database to this plugin's scheme; returns (from, to).

        MySQL commits each table change at once, so every step can run again and the
        version is written after each one. Another instance upgrading meanwhile raises
        SchemeLocked.
        """
        if not self.external:
            raise DatabaseRefused("Only the external database is upgraded by hand")
        if self._database is None or self._status == STATUS_CONNECTING:
            raise DatabaseUnavailable(STATUS_CONNECTING)
        with self._database.connection_context():
            with self._schemeLock(0):
                row = PluginMetaDataModel.get(
                    PluginMetaDataModel.key
                    == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                )
                fromVersion = int(row.value)
                if fromVersion > CURRENT_DATABASE_SCHEME_VERSION:
                    raise DatabaseRefused(
                        "The database scheme version %s is newer than this plugin's %s;"
                        " update the plugin instead"
                        % (fromVersion, CURRENT_DATABASE_SCHEME_VERSION)
                    )
                version = fromVersion
                self.lastUpgradeBackup = None
                if version < CURRENT_DATABASE_SCHEME_VERSION:
                    # The database being changed is saved first; no backup, no upgrade.
                    if self._isMySQL():
                        self.lastUpgradeBackup = self._writeUpgradeBackup(version)
                    self._logger.info(
                        "Upgrading the external database from scheme version %s", version
                    )
                    # New tables first; the steps add the columns of existing ones.
                    self._database.create_tables(MODELS)
                    self._convertToUtf8mb4()
                    steps = self._upgradeSteps()
                    while version < CURRENT_DATABASE_SCHEME_VERSION:
                        steps[version]()
                        version += 1
                        PluginMetaDataModel.update(value=str(version)).where(
                            PluginMetaDataModel.key
                            == PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
                        ).execute()
                    self._logger.info(
                        "Upgraded the external database to scheme version %s", version
                    )
        self._openExternal()
        return fromVersion, version

    def _upgradeFrom1To2(self):
        # The heater time table is new; create_tables has already made it.
        pass

    def _upgradeFrom2To3(self):
        # The task and log tables are new; create_tables has already made them.
        pass

    def _upgradeFrom3To4(self):
        # The usage day table is new; create_tables has already made it.
        pass

    def _upgradeFrom4To5(self):
        # The alert columns of the task table.
        self._addMissingColumns(MaintenanceTaskModel, SCHEME_5_TASK_COLUMNS)

    def _addMissingColumns(self, model, names):
        # A table made by create_tables during this start has them already.
        table = model._meta.table_name
        existing = {column.name for column in self._database.get_columns(table)}
        fields = model._meta.fields
        migrator = SchemaMigrator.from_database(self._database)
        operations = [
            migrator.add_column(table, fields[name].column_name, fields[name])
            for name in names
            if fields[name].column_name not in existing
        ]
        if operations:
            migrate(*operations)

    def _upgradeFrom5To6(self):
        # The job and trip table is new; create_tables has already made it.
        pass

    def _upgradeFrom6To7(self):
        # The printer setup table is new; create_tables has already made it.
        pass

    def _upgradeFrom7To8(self):
        # The fan time table is new; create_tables has already made it.
        pass

    def _upgradeFrom8To9(self):
        # Extrusion moves to the new tool head table (made by create_tables), the
        # filament change counter is a new column. Each part runs only if needed.
        table = CountersModel._meta.table_name
        existing = {column.name for column in self._database.get_columns(table)}
        migrator = SchemaMigrator.from_database(self._database)
        field = CountersModel._meta.fields["filamentChanges"]
        if field.column_name not in existing:
            migrate(migrator.add_column(table, field.column_name, field))
        if LEGACY_EXTRUSION_COLUMN not in existing:
            return
        quote = "`" if self._isMySQL() else '"'
        rows = self._database.execute_sql(
            "SELECT {q}instanceName{q}, {q}{}{q}, {q}updated{q} FROM {q}{}{q}".format(
                LEGACY_EXTRUSION_COLUMN, table, q=quote
            )
        ).fetchall()
        for instanceName, extrusion, updated in rows:
            own = (ToolCountersModel.instanceName == instanceName) & (
                ToolCountersModel.tool == 0
            )
            # Bound by hand: an imported file is upgraded beside the database in use.
            if not ToolCountersModel.select().where(own).bind(self._database).exists():
                ToolCountersModel.insert(
                    instanceName=instanceName,
                    tool=0,
                    extrusion=extrusion or 0.0,
                    updated=updated or datetime.now(),
                ).bind(self._database).execute()
        migrate(migrator.drop_column(table, LEGACY_EXTRUSION_COLUMN))

    def _upgradeFrom9To10(self):
        # The motor travel table is new; create_tables has already made it.
        pass

    def _upgradeFrom10To11(self):
        # The air filter table is new; create_tables has already made it.
        pass

    def _upgradeFrom11To12(self):
        # The maintenance mode table is new; create_tables has already made it.
        pass

    def _upgradeFrom12To13(self):
        # Formatted notes: the editor document and its HTML, next to the plain text.
        self._addMissingColumns(MaintenanceTaskModel, SCHEME_13_TASK_COLUMNS)
        self._addMissingColumns(MaintenanceLogModel, SCHEME_13_LOG_COLUMNS)

    def _upgradeFrom13To14(self):
        # Parts a task uses and the parts used when it was done.
        self._addMissingColumns(MaintenanceTaskModel, SCHEME_14_TASK_COLUMNS)
        self._addMissingColumns(MaintenanceLogModel, SCHEME_14_LOG_COLUMNS)

    def _upgradeFrom14To15(self):
        # The part table is new (create_tables has made it); the log keeps part swaps.
        self._addMissingColumns(MaintenanceLogModel, SCHEME_15_LOG_COLUMNS)

    def _upgradeFrom15To16(self):
        # The print counter and the slicer plate types a part stands for.
        self._addMissingColumns(CountersModel, SCHEME_16_COUNTER_COLUMNS)
        self._addMissingColumns(PartModel, SCHEME_16_PART_COLUMNS)

    def _upgradeFrom16To17(self):
        # The guide table is new (create_tables has made it); tasks and parts link to it.
        self._addMissingColumns(MaintenanceTaskModel, SCHEME_17_TASK_COLUMNS)
        self._addMissingColumns(PartModel, SCHEME_17_PART_COLUMNS)

    def _upgradeFrom17To18(self):
        # The purchase data and expected life of a part.
        self._addMissingColumns(PartModel, SCHEME_18_PART_COLUMNS)

    def _upgradeFrom18To19(self):
        # The user who marked a task done; older entries have none.
        self._addMissingColumns(MaintenanceLogModel, SCHEME_19_LOG_COLUMNS)

    def _upgradeFrom19To20(self):
        # The instance table of a shared database is new; create_tables has made it.
        pass

    def _upgradeFrom20To21(self):
        # The pieces of a part in stock; parts stored before are one piece each.
        self._addMissingColumns(PartModel, SCHEME_21_PART_COLUMNS)

    def _upgradeFrom21To22(self):
        # The time the printer was connected; it starts from zero.
        self._addMissingColumns(CountersModel, SCHEME_22_COUNTER_COLUMNS)

    def _upgradeFrom22To23(self):
        # Print time and prints per tool head; TrackingService fills them in once it knows
        # the printer has several heads.
        self._addMissingColumns(ToolCountersModel, SCHEME_23_TOOL_COLUMNS)

    def _isReadable(self):
        database = SqliteDatabase(self.fileLocation, timeout=self.CHECK_TIMEOUT)
        try:
            with database.connection_context():
                result = database.execute_sql("PRAGMA quick_check").fetchone()
        except OperationalError as error:
            # Locked or not accessible right now: no reason to give the file up.
            self._logger.warning("Could not check %s: %s", self.fileLocation, error)
            return True
        except DatabaseError as error:
            self._logger.error(
                "The counter database %s is unreadable: %s", self.fileLocation, error
            )
            return False
        if result is None or result[0] != "ok":
            self._logger.error(
                "The counter database %s is damaged: %s", self.fileLocation, result
            )
            return False
        return True

    def _moveAside(self):
        # Kept for manual recovery instead of being overwritten.
        target = self.fileLocation + datetime.now().strftime(".damaged-%Y%m%d-%H%M%S")
        for suffix in ("",) + SIDE_FILE_SUFFIXES:
            if os.path.exists(self.fileLocation + suffix):
                os.replace(self.fileLocation + suffix, target + suffix)
        self._logger.error("Kept it as %s and started a new database", target)
