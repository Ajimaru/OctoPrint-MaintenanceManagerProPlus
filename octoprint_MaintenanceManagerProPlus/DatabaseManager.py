"""SQLite storage of the counters, one row per OctoPrint instance."""

import logging
import os
from datetime import datetime

from peewee import DatabaseError, OperationalError, SqliteDatabase

from octoprint_MaintenanceManagerProPlus.models.CountersModel import CountersModel
from octoprint_MaintenanceManagerProPlus.models.PluginMetaDataModel import (
    PluginMetaDataModel,
)

DATABASE_FILE_NAME = "maintenanceManagerProPlus.db"
# The counter file of earlier versions; it is no longer read.
LEGACY_FILE_NAME = "trackingValues.json"
CURRENT_DATABASE_SCHEME_VERSION = 1

MODELS = [PluginMetaDataModel, CountersModel]
# Journal files belong to their database and move with it.
SIDE_FILE_SUFFIXES = ("-journal", "-wal", "-shm")


class DatabaseManager:
    # Seconds the readability check waits for a lock held by another connection.
    CHECK_TIMEOUT = 5.0

    def __init__(self, dataFolder, instanceName, logger=None):
        self.dataFolder = dataFolder
        self.fileLocation = os.path.join(dataFolder, DATABASE_FILE_NAME)
        self.instanceName = instanceName
        self._logger = logger or logging.getLogger(__name__)
        self._database = None

    def initialize(self):
        """Opens the database and creates the schema; an unreadable file is kept aside."""
        if os.path.exists(self.fileLocation) and not self._isReadable():
            self._moveAside()

        self._database = SqliteDatabase(self.fileLocation)
        # One database per process, so the models stay bound to it.
        self._database.bind(MODELS)
        with self._database.connection_context():
            self._database.create_tables(MODELS)
            self._checkSchemeVersion()

        legacy = os.path.join(self.dataFolder, LEGACY_FILE_NAME)
        if os.path.exists(legacy):
            self._logger.info(
                "%s is no longer read, the counters are kept in %s",
                legacy,
                self.fileLocation,
            )

    def close(self):
        if self._database is not None and not self._database.is_closed():
            self._database.close()

    def loadCounters(self):
        """Returns the counters stored for this instance, or None if there are none yet."""
        with self._database.connection_context():
            row = CountersModel.get_or_none(
                CountersModel.instanceName == self.instanceName
            )
        if row is None:
            return None
        return {
            "trackingStarted": row.trackingStarted,
            "printTime": row.printTime,
            "axisX": row.axisX,
            "axisY": row.axisY,
            "axisZ": row.axisZ,
            "extrusion": [row.extrusionT0],
        }

    def saveCounters(self, values):
        """Stores the counters of this instance in one transaction."""
        fields = {
            "trackingStarted": values["trackingStarted"],
            "printTime": values["printTime"],
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "extrusionT0": values["extrusion"][0],
            "updated": datetime.now(),
        }
        with self._database.connection_context():
            with self._database.atomic():
                # Update, else insert: works the same on every database backend.
                changed = (
                    CountersModel.update(**fields)
                    .where(CountersModel.instanceName == self.instanceName)
                    .execute()
                )
                if changed == 0:
                    CountersModel.create(instanceName=self.instanceName, **fields)

    def _checkSchemeVersion(self):
        key = PluginMetaDataModel.KEY_DATABASE_SCHEME_VERSION
        row = PluginMetaDataModel.get_or_none(PluginMetaDataModel.key == key)
        if row is None:
            PluginMetaDataModel.create(
                key=key, value=str(CURRENT_DATABASE_SCHEME_VERSION)
            )
        elif int(row.value) > CURRENT_DATABASE_SCHEME_VERSION:
            self._logger.warning(
                "The counter database has scheme version %s, this plugin knows %s",
                row.value,
                CURRENT_DATABASE_SCHEME_VERSION,
            )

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
