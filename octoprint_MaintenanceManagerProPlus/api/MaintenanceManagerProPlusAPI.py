"""Blueprint API mixin: counters, tasks, schedule, log, parts, guides and settings.

Each route returns JSON; changes require the plugin's manage permission, settings
routes the settings or admin permission.
"""

import math
import os
import re
import tempfile
from datetime import datetime

import flask
import octoprint.plugin
from flask_login import current_user
from octoprint.access.permissions import Permissions

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    DatabaseRefused,
    DatabaseUnavailable,
    SchemeLocked,
)
from octoprint_MaintenanceManagerProPlus.services.AirFilterService import (
    FilterNotFound,
    FilterNotManual,
    FiltersReadOnly,
)
from octoprint_MaintenanceManagerProPlus.services.GuideService import (
    GuideNotFound,
    GuideValidationError,
)
from octoprint_MaintenanceManagerProPlus.services.MaintenanceModeService import (
    JobLoaded,
)
from octoprint_MaintenanceManagerProPlus.services.PartService import (
    PartNotFound,
    PartsInUse,
    PartsReadOnly,
    PartStateError,
    PartValidationError,
)
from octoprint_MaintenanceManagerProPlus.services.TaskService import (
    TaskCompleted,
    TaskNotFound,
    TaskValidationError,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
    CountersReadOnly,
    PrintRunning,
)
from octoprint_MaintenanceManagerProPlus.utils import csvdata
from octoprint_MaintenanceManagerProPlus.utils.buildplate import KNOWN_BED_TYPES
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DatabaseSettings
from octoprint_MaintenanceManagerProPlus.utils.filtertime import (
    FilterValidationError,
    validateFilter,
)
from octoprint_MaintenanceManagerProPlus.utils.guides import KINDS
from octoprint_MaintenanceManagerProPlus.utils.logexport import (
    ExportValidationError,
)
from octoprint_MaintenanceManagerProPlus.utils.logexport import build as buildExport
from octoprint_MaintenanceManagerProPlus.utils.logexport import validateExport
from octoprint_MaintenanceManagerProPlus.utils.parts import countedMetrics
from octoprint_MaintenanceManagerProPlus.utils.tasks import filterKey
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS

LOG_LIMIT_DEFAULT = 100
LOG_LIMIT_MAX = 500
# Entries one history export holds at most.
LOG_EXPORT_MAX = 10000
LOG_QUERY_MAX = 200
LOG_TASK_KEY_MAX = 300
# The schedule asks for one month view at a time: six weeks at most.
SCHEDULE_MAX_SPAN = 62 * 86400
FILE_NAME_DATE = "%Y%m%d-%H%M"
# OctoPrint takes 100 KB unless told otherwise, see bodysizeHook().
IMPORT_SIZE_MAX = 100 * 1024 * 1024
IMPORT_ROUTES = ("/import/backup", "/import/csv", "/import/database", "/import/dump")
IMPORT_MODES = ("append", "replace")
# States of OctoPrint's printer, as in printer.is_printing().
PRINT_STATES = ("printing", "paused", "pausing", "resuming", "cancelling", "finishing")


def timestamp(value):
    """Return a datetime as Unix timestamp, or None for no value."""
    return value.timestamp() if value else None


class MaintenanceManagerProPlusAPI(octoprint.plugin.BlueprintPlugin):
    """Blueprint routes of the plugin, mixed into the plugin class."""

    @staticmethod
    def countersPayload(values):
        """Raw counters for the UI: seconds, millimetres and a Unix timestamp.

        The browser formats them, so units and date follow the viewer's settings.
        """
        return {
            "trackingStarted": timestamp(values["trackingStarted"]),
            **MaintenanceManagerProPlusAPI.counterFields(values),
        }

    @staticmethod
    def counterFields(values):
        """The raw counters of a snapshot, a job or a trip."""
        return {
            "printTime": values["printTime"],
            "powerOnTime": values.get("powerOnTime") or 0,
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "extrusion": list(values["extrusion"]),
            "toolChanges": list(values.get("toolChanges") or []),
            "filamentChanges": values.get("filamentChanges") or 0,
            "prints": values.get("prints") or 0,
            "heaterTime": dict(values["heaterTime"]),
            "fanTime": dict(values.get("fanTime") or {}),
            "motorTravel": dict(values.get("motorTravel") or {}),
            "filterTime": dict(values.get("filterTime") or {}),
        }

    @classmethod
    def tripsPayload(cls, trips):
        """The job (None before the first print) and the trips, by key."""
        if trips is None:
            return None
        payload = {}
        for key, state in trips.items():
            if state is None:
                payload[key] = None
                continue
            entry = {
                "startedAt": timestamp(state["startedAt"]),
                "counters": cls.counterFields(state["counters"]),
            }
            if key == JOB:
                entry["endedAt"] = timestamp(state["endedAt"])
                entry["running"] = state["running"]
            payload[key] = entry
        return payload

    @staticmethod
    def taskPayload(task):
        """A task for the UI, with its due state when it has one; dates as Unix
        timestamps."""
        payload = {
            "id": task["id"],
            "name": task["name"],
            "counter": task["counter"],
            "interval": task["interval"],
            "intervalDays": task["intervalDays"],
            "since": timestamp(task["since"]),
            "durationMinutes": task["durationMinutes"],
            "notes": task["notes"],
            "notesDelta": task["notesDelta"],
            "notesHtml": task["notesHtml"],
            "parts": task["parts"],
            "guides": list(task.get("guides") or []),
            "recurring": task["recurring"],
            "completed": timestamp(task["completed"]),
            "alerts": task["alerts"],
            # When the task last became due soon or due; browsers that missed it catch up.
            "alertedAt": timestamp(task["alertedAt"]),
        }
        if "state" in task:
            payload["state"] = task["state"]
        return payload

    @staticmethod
    def alertPayload(alert):
        """A task that became due soon or due, for the browsers."""
        return {
            "id": alert["id"],
            "name": alert["name"],
            "status": alert["status"],
            "previous": alert["previous"],
            "alertedAt": timestamp(alert["alertedAt"]),
        }

    @staticmethod
    def logPayload(entry):
        """Return a maintenance log entry as JSON-ready dict for the UI."""
        return {
            "id": entry["id"],
            "taskId": entry["taskId"],
            "taskName": entry["taskName"],
            "doneAt": timestamp(entry["doneAt"]),
            "note": entry["note"],
            "noteDelta": entry["noteDelta"],
            "noteHtml": entry["noteHtml"],
            "parts": entry["parts"],
            "counter": entry["counter"],
            "counterUsed": entry["counterUsed"],
            "secondsUsed": entry["secondsUsed"],
            "recurring": entry["recurring"],
            "partSwap": entry.get("partSwap"),
            "user": entry.get("user"),
        }

    @staticmethod
    def maintenanceModePayload(state):
        """The maintenance mode for the UI; since is the last switch, user who made it."""
        if not state:
            return {"active": False, "since": None, "user": None}
        return {
            "active": state["active"],
            "since": timestamp(state["since"]),
            "user": state["user"],
        }

    @staticmethod
    def jobPayload(error):
        """The job that keeps the maintenance mode off (a JobLoaded)."""
        return {"printing": error.printing, "file": error.file}

    def tasksPayload(self, states):
        """Return the given task states as JSON-ready list for the UI."""
        return [self.taskPayload(task) for task in states]

    @classmethod
    def scheduleTaskPayload(cls, task):
        """An open task with when it falls due and the average use of its counter."""
        return {
            **cls.taskPayload(task),
            "forecast": task["forecast"],
            "rate": task["rate"],
        }

    def _canManage(self):
        return Permissions.PLUGIN_MAINTENANCEMANAGERPROPLUS_MANAGE.can()

    @staticmethod
    def _canUnload():
        return Permissions.FILES_SELECT.can()

    @staticmethod
    def _currentUserName():
        try:
            return current_user.get_name()
        except Exception:
            return None

    def _requireManage(self):
        if not self._canManage():
            flask.abort(403)

    @staticmethod
    def _errors(messages, status=400):
        return flask.make_response(flask.jsonify({"errors": messages}), status)

    def _tasksResponse(self, status=200, **extra):
        # Every change goes to the other browsers as well.
        states = self.taskService.changedStates(force=True)
        self.push_tasks(states, immediate=True)
        body = {"tasks": self.tasksPayload(states), **extra}
        return flask.make_response(flask.jsonify(body), status)

    # ~~ MQTT

    @octoprint.plugin.BlueprintPlugin.route("/mqtt/status", methods=["GET"])
    def getMqttStatus(self):
        """Return the MQTT connection status; requires the settings permission."""
        # Shown in the settings dialog, which needs the settings permission.
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        mqttService = getattr(self, "mqttService", None)
        status = mqttService.statusInfo() if mqttService is not None else None
        return flask.jsonify(
            {
                "status": status,
                "instancePlaceholder": self.instanceName(),
            }
        )

    # ~~ counters

    @octoprint.plugin.BlueprintPlugin.route("/counters", methods=["GET"])
    def getCounters(self):
        """Return counters, trips, active counters, fans, filters and part metrics."""
        trackingService = getattr(self, "trackingService", None)
        counters = None
        trips = None
        partMetrics = {}
        if trackingService is not None:
            values, states = trackingService.getCountersAndTrips()
            counters = self.countersPayload(values)
            trips = self.tripsPayload(states)
            partMetrics = self.partMetrics(values)
        return flask.jsonify(
            {
                "counters": counters,
                "trips": trips,
                "active": self.activeCounters(),
                "fans": self.fanInfo(),
                "filters": self.filterInfo(),
                "partMetrics": partMetrics,
                "maintenanceMode": self.maintenanceModeInfo(),
                "database": self.databaseStatusPayload(),
            }
        )

    # ~~ database

    @octoprint.plugin.BlueprintPlugin.errorhandler(DatabaseUnavailable)
    def handleDatabaseUnavailable(self, error):
        """Answer 503 with the error and database status when the database is
        unavailable.
        """
        return flask.make_response(
            flask.jsonify({"errors": [str(error)], "database": error.status}), 503
        )

    def _databaseManager(self):
        manager = getattr(self, "databaseManager", None)
        if manager is None:
            flask.abort(503)
        return manager

    @octoprint.plugin.BlueprintPlugin.route("/database", methods=["GET"])
    def getDatabase(self):
        """Return the database settings and status; requires the settings permission."""
        # Shown in the settings dialog, which needs the settings permission.
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        manager = self._databaseManager()
        body = {
            "database": self.databaseStatusPayload(),
            # Counted under the name it would be copied from.
            "local": manager.localSummary(self._settings.get(["databaseCopySourceName"])),
            "external": None,
            # What an import would replace, None while the database cannot be read.
            "own": None,
            "canAdmin": Permissions.ADMIN.can(),
        }
        try:
            body["own"] = manager.ownCounts()
        except DatabaseUnavailable:
            pass
        except Exception:
            self._logger.exception("Could not count the tasks, parts and history")
        try:
            body["external"] = manager.externalSummary()
        except Exception:
            self._logger.exception("Could not count the rows in the external database")
        return flask.jsonify(body)

    def _sentConnection(self):
        """The external database of the request, and the request's data.

        The stored password stands in for a missing one, but goes to its own database
        only; DatabaseRefused tells what is wrong.
        """
        data = flask.request.get_json(silent=True)
        if not isinstance(data, dict):
            raise DatabaseRefused("The connection settings must be a JSON object")
        settings = DatabaseSettings.fromDict(dict(data, databaseUseExternal=True))
        if not isinstance(data.get("databasePassword"), str):
            saved = DatabaseSettings.fromDict(self._databaseSettings())
            if any(
                getattr(settings, key) != getattr(saved, key)
                for key in ("host", "port", "name", "user")
            ):
                raise DatabaseRefused("Enter the password for this database connection")
            settings.password = saved.password
        return settings, data

    @octoprint.plugin.BlueprintPlugin.route("/database/test", methods=["POST"])
    def testDatabase(self):
        """Test the given database connection settings; requires the settings
        permission.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        try:
            settings, data = self._sentConnection()
        except DatabaseRefused as error:
            return self._errors([str(error)])
        instanceName = None
        if isinstance(data.get("instanceName"), str):
            # The name in the dialog, as it would be after saving and a restart.
            instanceName = data["instanceName"].strip() or self._deriveInstanceName()
        return flask.jsonify(
            self._databaseManager().testConnection(settings, instanceName)
        )

    @octoprint.plugin.BlueprintPlugin.route("/database/delete", methods=["POST"])
    def deleteDatabase(self):
        """Delete this instance's data from the given external database; requires the
        admin permission.
        """
        if not Permissions.ADMIN.can():
            flask.abort(403)
        self._databaseManager()
        try:
            settings, _ = self._sentConnection()
            deleted = self.deleteDatabaseRows(settings)
        except PrintRunning as error:
            return self._errors([str(error)], 409)
        except DatabaseUnavailable:
            raise
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("Deleting the data in the external database failed")
            return self._errors(["Deleting failed. See octoprint.log for details."], 500)
        return flask.jsonify({"deletedRowCount": deleted})

    @octoprint.plugin.BlueprintPlugin.route("/database/upgrade", methods=["POST"])
    def upgradeDatabase(self):
        """Upgrade the shared external database schema; requires the admin permission."""
        # Changes the database of every instance that shares it.
        if not Permissions.ADMIN.can():
            flask.abort(403)
        manager = self._databaseManager()
        try:
            fromVersion, toVersion = manager.upgradeExternalScheme()
        except SchemeLocked:
            return self._errors(
                ["Another instance is upgrading the database right now; try again later"],
                409,
            )
        except DatabaseUnavailable:
            raise
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("Upgrading the external database failed")
            return self._errors(
                ["Upgrading the database failed, see the OctoPrint log"], 500
            )
        return flask.jsonify(
            {
                "from": fromVersion,
                "to": toVersion,
                "backup": manager.lastUpgradeBackup,
                "database": self.databaseStatusPayload(),
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/database/dump", methods=["GET"])
    def dumpDatabase(self):
        """Download a dump of the shared database; requires the admin permission."""
        # Holds the rows of every instance that shares the database.
        if not Permissions.ADMIN.can():
            flask.abort(403)
        manager = self._databaseManager()
        try:
            text = manager.dump()
        except DatabaseUnavailable:
            raise
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("Dumping the external database failed")
            return self._errors(["The database dump failed, see the OctoPrint log"], 500)
        return self._download(
            text,
            "application/sql; charset=utf-8",
            self._fileName("sql-dump", "sql", ofInstance=False),
        )

    # ~~ export and import

    PRINTING_MESSAGE = "Import is not possible while the printer is printing or paused."
    IMPORT_FAILED_MESSAGE = (
        "The import failed, nothing was changed. See octoprint.log for details."
    )

    @staticmethod
    def bodysizeHook(currentMaxBodySizes, *args, **kwargs):
        """Has OctoPrint take uploads of up to 100 MB on the import routes."""
        return [("POST", route, IMPORT_SIZE_MAX) for route in IMPORT_ROUTES]

    def _fileName(self, content, extension, ofInstance=True):
        """The name of a downloaded file; with the instance unless it holds the data of
        all of them."""
        name = getattr(self, "_instanceName", None) if ofInstance else None
        words = (
            "MaintenanceManagerProPlus",
            content,
            re.sub(r"[^A-Za-z0-9_]+", "-", name or "").strip("-"),
            datetime.now().strftime(FILE_NAME_DATE),
        )
        return "%s.%s" % ("-".join(word for word in words if word), extension)

    @staticmethod
    def _download(payload, mediaType, fileName):
        return flask.Response(
            payload,
            mimetype=mediaType,
            headers={
                "Content-Disposition": 'attachment; filename="%s"' % fileName,
                "Cache-Control": "no-store",
            },
        )

    @octoprint.plugin.BlueprintPlugin.route("/export/<kind>", methods=["GET"])
    def exportCsv(self, kind):
        """Download the tasks, parts or history as a CSV file; requires the settings
        permission.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if kind not in csvdata.KINDS:
            return self._errors(["There is no such export"], 404)
        try:
            text = self.transferService.exportCsv(kind)
        except CountersReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        except DatabaseUnavailable:
            raise
        except Exception:
            self._logger.exception("Exporting the %s failed", kind)
            return self._errors(
                ["The export failed. See octoprint.log for details."], 500
            )
        return self._download(text, "text/csv", self._fileName(kind, "csv"))

    @octoprint.plugin.BlueprintPlugin.route("/export/<kind>/example", methods=["GET"])
    def exportCsvExample(self, kind):
        """Download an example CSV file; requires the settings permission."""
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if kind not in csvdata.KINDS:
            return self._errors(["There is no such export"], 404)
        fileName = "MaintenanceManagerProPlus-%s-example.csv" % kind
        return self._download(csvdata.exampleCsv(kind), "text/csv", fileName)

    @octoprint.plugin.BlueprintPlugin.route("/export/database", methods=["GET"])
    def exportDatabase(self):
        """Download a copy of the local database; requires the admin permission."""
        # Holds the rows of every instance in the file.
        if not Permissions.ADMIN.can():
            flask.abort(403)
        manager = self._databaseManager()
        try:
            self.trackingService.save()
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "copy.db")
                manager.exportFile(path)
                with open(path, "rb") as source:
                    content = source.read()
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("Exporting the local database failed")
            return self._errors(
                ["The export failed. See octoprint.log for details."], 500
            )
        return self._download(
            content,
            "application/octet-stream",
            self._fileName("database", "db", ofInstance=False),
        )

    def _refusedWhilePrinting(self):
        """The answer to an import during a print, None without one."""
        if any(getattr(self._printer, "is_" + state)() for state in PRINT_STATES):
            return self._errors([self.PRINTING_MESSAGE], 409)
        return None

    def _uploadedFile(self):
        # OctoPrint has stored the file in the temp folder and names it in a field of its
        # own; a path anywhere else came from the request.
        suffix = self._settings.global_get(["server", "uploads", "pathSuffix"])
        path = os.path.realpath(flask.request.values.get("file." + suffix) or "")
        folder = os.path.realpath(tempfile.gettempdir())
        return path if path.startswith(folder + os.sep) else None

    @octoprint.plugin.BlueprintPlugin.route("/import/backup", methods=["POST"])
    def backupForImport(self):
        """Save a copy of the database in use on the server before an import; requires
        the settings permission.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        refused = self._refusedWhilePrinting()
        if refused is not None:
            return refused
        manager = self._databaseManager()
        try:
            self.trackingService.save()
            fileName = manager.backupBeforeImport()
        except DatabaseUnavailable:
            raise
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("The backup before an import failed")
            return self._errors(
                [
                    "The backup failed, nothing was imported. See octoprint.log for "
                    "details."
                ],
                500,
            )
        return flask.jsonify(
            {"fileName": fileName, "downloadable": self._mayDownload(fileName)}
        )

    @staticmethod
    def _mayDownload(fileName):
        # A dump holds the rows of every instance that shares the external database.
        return not fileName.endswith(".sql") or Permissions.ADMIN.can()

    @octoprint.plugin.BlueprintPlugin.route("/import/backup/<name>", methods=["GET"])
    def getImportBackup(self, name):
        """Download a copy made before an import; requires the settings permission, a dump
        the admin permission.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        path = self._databaseManager().importBackupPath(name)
        if path is None:
            return self._errors(["There is no such backup"], 404)
        if not self._mayDownload(name):
            flask.abort(403)
        with open(path, "rb") as source:
            content = source.read()
        return self._download(content, "application/octet-stream", name)

    @octoprint.plugin.BlueprintPlugin.route("/import/csv", methods=["POST"])
    def importCsv(self):
        """Import tasks, parts or history from a CSV file; requires the settings
        permission, and the admin permission to replace the ones there.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        kind = flask.request.values.get("kind")
        mode = flask.request.values.get("mode")
        if kind not in csvdata.KINDS or mode not in IMPORT_MODES:
            return self._errors(["The kind or the mode of the import is missing"])
        if mode == "replace" and not Permissions.ADMIN.can():
            flask.abort(403)
        refused = self._refusedWhilePrinting()
        if refused is not None:
            return refused
        path = self._uploadedFile()
        if path is None:
            return self._errors(["No file was sent"])
        try:
            result = self.transferService.importCsv(kind, path, mode == "replace")
        except csvdata.CsvImportError as error:
            return self._errors(
                [
                    "The file was not imported. Correct it and try again.",
                    *error.messages,
                ]
            )
        except PartsInUse as error:
            return self._errors(error.messages, 409)
        except (CountersReadOnly, PartsReadOnly):
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        except DatabaseUnavailable:
            raise
        except Exception:
            self._logger.exception("Importing the %s failed", kind)
            return self._errors([self.IMPORT_FAILED_MESSAGE], 500)
        if kind != csvdata.HISTORY:
            # Task states and their counters move with the parts.
            self.push_tasks(self.taskService.changedStates(force=True), immediate=True)
        return flask.jsonify(result)

    @octoprint.plugin.BlueprintPlugin.route("/import/database", methods=["POST"])
    def importDatabase(self):
        """Replace this instance's data in the local database with those of a database
        file; requires the admin permission.
        """
        return self._replaceDatabase(self.importDatabaseFile)

    @octoprint.plugin.BlueprintPlugin.route("/import/dump", methods=["POST"])
    def importDump(self):
        """Replace this instance's data in the external database with those of an SQL
        dump; requires the admin permission.
        """
        return self._replaceDatabase(self.importDatabaseDump)

    def _replaceDatabase(self, run):
        if not Permissions.ADMIN.can():
            flask.abort(403)
        self._databaseManager()
        refused = self._refusedWhilePrinting()
        if refused is not None:
            return refused
        path = self._uploadedFile()
        if path is None:
            return self._errors(["No file was sent"])
        try:
            return flask.jsonify(run(path))
        except PrintRunning:
            return self._errors([self.PRINTING_MESSAGE], 409)
        except DatabaseUnavailable:
            raise
        except DatabaseRefused as error:
            return self._errors([str(error)])
        except Exception:
            self._logger.exception("Importing the database failed")
            return self._errors([self.IMPORT_FAILED_MESSAGE], 500)

    # ~~ maintenance mode

    @octoprint.plugin.BlueprintPlugin.route("/maintenancemode", methods=["GET"])
    def getMaintenanceMode(self):
        """Return the maintenance mode state and whether the user may change it."""
        return flask.jsonify(
            {
                "maintenanceMode": self.maintenanceModeInfo(),
                "canManage": self._canManage(),
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/maintenancemode", methods=["POST"])
    def switchMaintenanceMode(self):
        """Switch the maintenance mode on or off."""
        self._requireManage()
        service = getattr(self, "maintenanceModeService", None)
        if service is None:
            return self._errors(["The maintenance mode is not ready yet"], 503)
        data = flask.request.get_json(silent=True)
        on = data.get("on") if isinstance(data, dict) else None
        if not isinstance(on, bool):
            return self._errors(["on must be true or false"])
        unload = data.get("unload", False)
        if not isinstance(unload, bool):
            return self._errors(["unload must be true or false"])
        if on and unload and not self._canUnload():
            return self._errors(["You are not allowed to unload files"], 403)
        try:
            service.set(on, user=self._currentUserName(), unload=unload)
        except JobLoaded as error:
            return flask.make_response(
                flask.jsonify({"errors": [str(error)], "job": self.jobPayload(error)}),
                409,
            )
        except Exception:
            self._logger.exception("Switching the maintenance mode failed")
            return self._errors(["The maintenance mode could not be saved"], 500)
        return flask.jsonify({"maintenanceMode": self.maintenanceModeInfo()})

    # ~~ printer setup

    def _printerSetupPayload(self):
        taskService = getattr(self, "taskService", None)
        usage = taskService.counterUsage() if taskService is not None else {}
        return {**self.setupService.payload(usage), "buildPlate": self.buildPlateInfo()}

    def _printerSetupResponse(self, status=200, **extra):
        body = {**self._printerSetupPayload(), **extra}
        return flask.make_response(flask.jsonify(body), status)

    @octoprint.plugin.BlueprintPlugin.route("/printersetup", methods=["GET"])
    def getPrinterSetup(self):
        """Return the stored printer setup; requires the settings permission."""
        # Shown in the settings dialog, which needs the settings permission.
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if getattr(self, "setupService", None) is None:
            return self._errors(["The printer setup is not ready yet"], 503)
        return self._printerSetupResponse()

    @octoprint.plugin.BlueprintPlugin.route("/printersetup/detect", methods=["POST"])
    def detectPrinterSetup(self):
        """Detect the printer setup from the connected printer; requires settings
        permission.
        """
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if getattr(self, "setupService", None) is None:
            return self._errors(["The printer setup is not ready yet"], 503)
        try:
            self.setupService.detect()
        except Exception:
            self._logger.exception("Detecting the printer setup failed")
            return self._errors(["Detecting the printer setup failed"], 500)
        return self._printerSetupResponse()

    # ~~ air filters

    READ_ONLY_MESSAGE = (
        "The stored counters could not be read, so nothing is stored until "
        "OctoPrint restarts"
    )

    def _filterServices(self):
        """None when the air filters are ready, else the error response."""
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if (
            getattr(self, "setupService", None) is None
            or getattr(self, "airFilterService", None) is None
        ):
            return self._errors(["The air filters are not ready yet"], 503)
        return None

    @octoprint.plugin.BlueprintPlugin.route("/filters", methods=["POST"])
    def createFilter(self):
        """Create an air filter from the request body."""
        # Added in the settings dialog, which needs the settings permission.
        error = self._filterServices()
        if error is not None:
            return error
        try:
            fields = validateFilter(
                flask.request.get_json(silent=True),
                self.setupService.filterChoices(),
                isNew=True,
            )
        except FilterValidationError as invalid:
            return self._errors(invalid.messages)
        replaceAfter = fields["replaceAfterSeconds"]
        if replaceAfter is not None and not self._canManage():
            return self._errors(
                ["Adding a replacement task needs the permission to manage maintenance"],
                403,
            )
        try:
            airFilter = self.airFilterService.create(fields)
        except FiltersReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        except Exception:
            self._logger.exception("Adding the air filter failed")
            return self._errors(["The air filter could not be saved"], 500)
        taskId = None
        taskErrors = []
        if replaceAfter is not None:
            try:
                task = self.taskService.create(
                    {
                        "name": fields["taskName"],
                        "counter": filterKey(airFilter["id"]),
                        "interval": replaceAfter,
                        "recurring": True,
                        "parts": [{"name": airFilter["name"], "quantity": 1}],
                    },
                    used=fields["alreadyRanSeconds"],
                )
            except TaskValidationError as invalid:
                taskErrors = invalid.messages
            except Exception:
                self._logger.exception("Adding the replacement task failed")
                taskErrors = ["The replacement task could not be saved"]
            else:
                taskId = task["id"]
                self.push_tasks(
                    self.taskService.changedStates(force=True), immediate=True
                )
        return self._printerSetupResponse(
            201, id=airFilter["id"], taskId=taskId, taskErrors=taskErrors
        )

    @octoprint.plugin.BlueprintPlugin.route("/filters/<int:filterId>", methods=["PUT"])
    def updateFilter(self, filterId):
        """Update an air filter from the request body."""
        error = self._filterServices()
        if error is not None:
            return error
        current = self.airFilterService.get(filterId)
        if current is None:
            return self._errors(["No such air filter"], 404)
        try:
            fields = validateFilter(
                flask.request.get_json(silent=True),
                self.setupService.filterChoices(),
                current=current,
            )
            self.airFilterService.update(filterId, fields)
        except FilterValidationError as invalid:
            return self._errors(invalid.messages)
        except FilterNotFound:
            return self._errors(["No such air filter"], 404)
        except FiltersReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        return self._printerSetupResponse()

    @octoprint.plugin.BlueprintPlugin.route("/filters/<int:filterId>", methods=["DELETE"])
    def deleteFilter(self, filterId):
        """Delete an air filter."""
        error = self._filterServices()
        if error is not None:
            return error
        try:
            self.airFilterService.delete(filterId)
        except FilterNotFound:
            return self._errors(["No such air filter"], 404)
        except FiltersReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        # Tasks on its counter now show it as switched off.
        self.push_tasks(self.taskService.changedStates(force=True), immediate=True)
        return self._printerSetupResponse()

    @octoprint.plugin.BlueprintPlugin.route(
        "/filters/<int:filterId>/manual", methods=["POST"]
    )
    def switchFilter(self, filterId):
        """Switch an air filter's fan on or off."""
        self._requireManage()
        if getattr(self, "airFilterService", None) is None:
            return self._errors(["The air filters are not ready yet"], 503)
        data = flask.request.get_json(silent=True)
        on = data.get("on") if isinstance(data, dict) else None
        if not isinstance(on, bool):
            return self._errors(["on must be true or false"])
        try:
            self.airFilterService.setManual(filterId, on)
        except FilterNotFound:
            return self._errors(["No such air filter"], 404)
        except FilterNotManual:
            return self._errors(["This air filter is not switched by hand"])
        except FiltersReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        return flask.jsonify({"filters": self.filterInfo()})

    @octoprint.plugin.BlueprintPlugin.route("/trips/<key>/reset", methods=["POST"])
    def resetTrip(self, key):
        """Reset a trip counter."""
        # The other browsers get the new trip with the next push.
        self._requireManage()
        if key not in TRIPS:
            return self._errors(["No such trip counter"], 404)
        try:
            trips = self.trackingService.resetTrip(key)
        except CountersReadOnly:
            return self._errors(
                [
                    "The stored counters could not be read, so nothing is reset until "
                    "OctoPrint restarts"
                ],
                409,
            )
        except Exception:
            self._logger.exception("Resetting trip %s failed", key)
            return self._errors(["The trip counter could not be saved"], 500)
        return flask.jsonify({"trips": self.tripsPayload(trips)})

    # ~~ maintenance tasks

    @octoprint.plugin.BlueprintPlugin.route("/tasks", methods=["GET"])
    def getTasks(self):
        """Return all tasks with their state and the counters available for tasks."""
        return flask.jsonify(
            {
                "tasks": self.tasksPayload(self.taskService.states()),
                "availableCounters": self.taskService.availableCounters(),
                "canManage": self._canManage(),
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/tasks", methods=["POST"])
    def createTask(self):
        """Create a maintenance task from the request body."""
        self._requireManage()
        try:
            task = self.taskService.create(flask.request.get_json(silent=True))
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse(201, id=task["id"])

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>", methods=["PUT"])
    def updateTask(self, taskId):
        """Update a maintenance task from the request body."""
        self._requireManage()
        try:
            self.taskService.update(taskId, flask.request.get_json(silent=True))
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>", methods=["DELETE"])
    def deleteTask(self, taskId):
        """Delete a maintenance task."""
        self._requireManage()
        try:
            self.taskService.delete(taskId)
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>/done", methods=["POST"])
    def markTaskDone(self, taskId):
        """Mark a task as done, optionally swapping a tracked part at the same time."""
        self._requireManage()
        data = flask.request.get_json(silent=True)
        swap = data.get("swap") if isinstance(data, dict) else None
        if swap is not None:
            return self._markDoneWithSwap(taskId, data, swap)
        try:
            self.taskService.markDone(
                taskId, data, self.countersPayload, user=self._currentUserName()
            )
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        except TaskCompleted:
            return self._errors(["This one-time task is already completed"])
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse()

    def _markDoneWithSwap(self, taskId, data, swap):
        partService = getattr(self, "partService", None)
        if partService is None:
            return self._errors(["The tracked parts are not ready yet"], 503)
        try:
            with partService.writing():
                _, result = self.taskService.markDoneWithSwap(
                    taskId,
                    data,
                    self.countersPayload,
                    partService,
                    swap,
                    user=self._currentUserName(),
                )
                partService.applyResult(result)
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        except TaskCompleted:
            return self._errors(["This one-time task is already completed"])
        except TaskValidationError as error:
            return self._errors(error.messages)
        except PartNotFound:
            return self._errors(["No such part"], 404)
        except (PartValidationError, PartStateError) as error:
            return self._errors(error.messages)
        except PartsReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route(
        "/tasks/<int:taskId>/repeat", methods=["POST"]
    )
    def repeatTask(self, taskId):
        """Bring a completed one-time task back; it counts from now."""
        self._requireManage()
        try:
            self.taskService.repeat(taskId)
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/schedule", methods=["GET"])
    def getSchedule(self):
        """Return the tasks falling due between the ``start`` and ``end`` timestamps."""
        start = flask.request.args.get("start", type=float)
        end = flask.request.args.get("end", type=float)
        if (
            start is None
            or end is None
            or not math.isfinite(start)
            or not math.isfinite(end)
            or start <= 0
            or not 0 < end - start <= SCHEDULE_MAX_SPAN
        ):
            return self._errors(
                [
                    "start and end must be Unix timestamps, end after start and at most "
                    "62 days later"
                ]
            )
        schedule = self.taskService.schedule(start, end)
        return flask.jsonify(
            {
                "now": schedule["now"],
                "done": [self.logPayload(entry) for entry in schedule["done"]],
                "tasks": [self.scheduleTaskPayload(task) for task in schedule["tasks"]],
            }
        )

    @staticmethod
    def _historyFilter(values):
        """The history filter of request values (q, task, from, to).

        Returns the keyword arguments of TaskService.history; raises ValueError.
        """
        query = values.get("q") or ""
        task = values.get("task") or ""
        if not isinstance(query, str) or len(query) > LOG_QUERY_MAX:
            raise ValueError("q must be text of at most %d characters" % LOG_QUERY_MAX)
        if not isinstance(task, str) or len(task) > LOG_TASK_KEY_MAX:
            raise ValueError("task must be a task key")
        if task and not re.match(r"^(id:\d+|name:.+)$", task, re.S):
            raise ValueError("task must be a task key")
        span = {}
        for name in ("from", "to"):
            value = values.get(name)
            if value in (None, ""):
                continue
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError("from and to must be Unix timestamps") from None
            if not math.isfinite(value) or value <= 0:
                raise ValueError("from and to must be Unix timestamps")
            span[name] = value
        if "from" in span and "to" in span and span["to"] <= span["from"]:
            raise ValueError("to must be after from")
        return {
            "query": query.strip() or None,
            "task": task or None,
            "start": span.get("from"),
            "end": span.get("to"),
        }

    @octoprint.plugin.BlueprintPlugin.route("/log", methods=["GET"])
    def getLog(self):
        """Return a page of the maintenance log, filtered by the query parameters."""
        args = flask.request.args
        limit = args.get("limit", LOG_LIMIT_DEFAULT, type=int)
        limit = max(1, min(LOG_LIMIT_MAX, limit))
        offset = max(0, args.get("offset", 0, type=int))
        try:
            historyFilter = self._historyFilter(args)
        except ValueError as error:
            return self._errors([str(error)])
        history = self.taskService.history(limit=limit, offset=offset, **historyFilter)
        return flask.jsonify(
            {
                "log": [self.logPayload(entry) for entry in history["entries"]],
                "total": history["total"],
                "offset": offset,
                "tasks": history["tasks"],
                "repeatable": {
                    str(taskId): logId for taskId, logId in history["repeatable"].items()
                },
                "counterKeys": history["counterKeys"],
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/log/export", methods=["POST"])
    def exportLog(self):
        """The filtered history as a file; the browser names columns and counters."""
        data = flask.request.get_json(silent=True)
        try:
            fmt, texts, counters = validateExport(data)
            historyFilter = self._historyFilter(data)
        except ExportValidationError as error:
            return self._errors(error.messages)
        except ValueError as error:
            return self._errors([str(error)])
        history = self.taskService.history(limit=LOG_EXPORT_MAX, **historyFilter)
        now = datetime.now()
        instance = getattr(self, "_instanceName", None) or ""
        subtitle = " · ".join(
            text
            for text in (
                instance,
                texts["filter"],
                "%s %s" % (texts["generated"], now.strftime("%Y-%m-%d %H:%M")),
            )
            if text
        )
        payload, mediaType, extension = buildExport(
            fmt, history["entries"], counters, texts, subtitle
        )
        return self._download(
            payload, mediaType, self._fileName("history-report", extension)
        )

    # ~~ build plates

    @octoprint.plugin.BlueprintPlugin.route("/buildplate", methods=["GET"])
    def getBuildPlate(self):
        """Return the build plate state, including a pending mismatch warning."""
        return flask.jsonify({"buildPlate": self.buildPlateInfo()})

    @octoprint.plugin.BlueprintPlugin.route("/buildplate/dismiss", methods=["POST"])
    def dismissBuildPlate(self):
        """Dismiss the build plate mismatch warning."""
        self._requireManage()
        service = getattr(self, "buildPlateService", None)
        if service is None:
            flask.abort(503)
        service.dismiss()
        return flask.jsonify({"buildPlate": self.buildPlateInfo()})

    # ~~ guides

    def _guideService(self):
        guideService = getattr(self, "guideService", None)
        if guideService is None or not guideService.loaded:
            flask.abort(503)
        return guideService

    def _guidesPayload(self):
        return {
            "guides": self._guideService().info(),
            "kinds": list(KINDS),
            "canManage": self._canManage(),
        }

    def _guideChange(self, change, status=200, withId=False):
        """Runs a guide change and answers with the guides, or with the errors."""
        try:
            result = change()
        except GuideNotFound:
            return self._errors(["No such guide"], 404)
        except GuideValidationError as error:
            return self._errors(error.messages)
        except Exception:
            self._logger.exception("Changing the guides failed")
            return self._errors(["The guide could not be saved"], 500)
        # Tasks lose a deleted guide; the other browsers get them as well.
        self.push_tasks(self.taskService.changedStates(force=True), immediate=True)
        body = self._guidesPayload()
        if withId:
            body["id"] = result["id"]
        return flask.make_response(flask.jsonify(body), status)

    @octoprint.plugin.BlueprintPlugin.route("/guides", methods=["GET"])
    def getGuides(self):
        """Return all maintenance guides."""
        return flask.jsonify(self._guidesPayload())

    @octoprint.plugin.BlueprintPlugin.route("/guides", methods=["POST"])
    def createGuide(self):
        """Create a maintenance guide from the request body."""
        self._requireManage()
        guideService = self._guideService()
        data = flask.request.get_json(silent=True)
        return self._guideChange(lambda: guideService.create(data), 201, withId=True)

    @octoprint.plugin.BlueprintPlugin.route("/guides/<int:guideId>", methods=["PUT"])
    def updateGuide(self, guideId):
        """Update a maintenance guide from the request body."""
        self._requireManage()
        guideService = self._guideService()
        data = flask.request.get_json(silent=True)
        return self._guideChange(lambda: guideService.update(guideId, data))

    @octoprint.plugin.BlueprintPlugin.route("/guides/<int:guideId>", methods=["DELETE"])
    def deleteGuide(self, guideId):
        """Delete a maintenance guide."""
        self._requireManage()
        guideService = self._guideService()
        return self._guideChange(lambda: guideService.delete(guideId))

    # ~~ tracked parts

    def _partService(self):
        partService = getattr(self, "partService", None)
        if partService is None:
            flask.abort(503)
        return partService

    def _partsPayload(self):
        partService = self._partService()
        places = partService.places()
        active = self.activeCounters()
        return {
            "parts": partService.info(),
            "places": [
                {"key": place, "metrics": countedMetrics(place, active)}
                for place in places
            ],
            "canManage": self._canManage(),
            "knownBedTypes": list(KNOWN_BED_TYPES),
        }

    def _partsResponse(self, status=200, **extra):
        # Task states and their counters move with the parts.
        self.push_tasks(self.taskService.changedStates(force=True), immediate=True)
        body = {**self._partsPayload(), **extra}
        return flask.make_response(flask.jsonify(body), status)

    def _partChange(self, change, status=200, withId=False):
        """Runs a part change and answers with the parts, or with the errors.

        withId adds the id of the part change returns (a new part).
        """
        try:
            result = change()
        except PartNotFound:
            return self._errors(["No such part"], 404)
        except (PartValidationError, PartStateError) as error:
            return self._errors(error.messages)
        except PartsReadOnly:
            return self._errors([self.READ_ONLY_MESSAGE], 409)
        except Exception:
            self._logger.exception("Changing the tracked parts failed")
            return self._errors(["The part could not be saved"], 500)
        if withId:
            return self._partsResponse(status, id=result["id"])
        return self._partsResponse(status)

    @octoprint.plugin.BlueprintPlugin.route("/parts", methods=["GET"])
    def getParts(self):
        """Return all tracked parts."""
        return flask.jsonify(self._partsPayload())

    @octoprint.plugin.BlueprintPlugin.route("/parts", methods=["POST"])
    def createPart(self):
        """Create a tracked part from the request body."""
        self._requireManage()
        partService = self._partService()
        data = flask.request.get_json(silent=True)
        return self._partChange(lambda: partService.create(data), 201, withId=True)

    @octoprint.plugin.BlueprintPlugin.route("/parts/<int:partId>", methods=["PUT"])
    def updatePart(self, partId):
        """Update a tracked part from the request body."""
        self._requireManage()
        partService = self._partService()
        data = flask.request.get_json(silent=True)
        return self._partChange(lambda: partService.update(partId, data))

    @octoprint.plugin.BlueprintPlugin.route("/parts/<int:partId>", methods=["DELETE"])
    def deletePart(self, partId):
        """Delete a tracked part."""
        self._requireManage()
        partService = self._partService()
        return self._partChange(lambda: partService.delete(partId))

    @octoprint.plugin.BlueprintPlugin.route(
        "/parts/<int:partId>/install", methods=["POST"]
    )
    def installPart(self, partId):
        """Install a tracked part in the printer."""
        self._requireManage()
        partService = self._partService()
        data = flask.request.get_json(silent=True)
        return self._partChange(lambda: partService.install(partId, data))

    @octoprint.plugin.BlueprintPlugin.route(
        "/parts/<int:partId>/remove", methods=["POST"]
    )
    def removePart(self, partId):
        """Remove a tracked part from the printer."""
        self._requireManage()
        partService = self._partService()
        data = flask.request.get_json(silent=True)
        return self._partChange(lambda: partService.remove(partId, data))
