"""OctoPrint-MaintenanceManagerProPlus: track printer wear and plan maintenance.

Counts print time, travel, heater and fan time, filament and more, keeps
maintenance tasks, parts, guides and a log in a database and reports via MQTT.
"""

import json
import logging
import os
import socket
import time
import uuid

import flask
import octoprint.plugin
from flask_babel import gettext
from octoprint.access import ADMIN_GROUP
from octoprint.events import Events
from octoprint.filemanager import valid_file_type
from octoprint.util.version import get_octoprint_version_string, is_octoprint_compatible

from octoprint_MaintenanceManagerProPlus.api.MaintenanceManagerProPlusAPI import (
    MaintenanceManagerProPlusAPI,
)
from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    DatabaseManager,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.services.AirFilterService import (
    AirFilterService,
)
from octoprint_MaintenanceManagerProPlus.services.BuildPlateService import (
    BuildPlateService,
)
from octoprint_MaintenanceManagerProPlus.services.ChamberHeaterService import (
    ChamberHeaterService,
)
from octoprint_MaintenanceManagerProPlus.services.FanService import FanService
from octoprint_MaintenanceManagerProPlus.services.FilamentService import FilamentService
from octoprint_MaintenanceManagerProPlus.services.GuideService import GuideService
from octoprint_MaintenanceManagerProPlus.services.JobTravelService import (
    JobTravelService,
)
from octoprint_MaintenanceManagerProPlus.services.MaintenanceModeService import (
    SOURCE_MQTT,
    JobLoaded,
    MaintenanceModeService,
)
from octoprint_MaintenanceManagerProPlus.services.MqttService import (
    DEFAULT_TOPIC,
    MqttService,
)
from octoprint_MaintenanceManagerProPlus.services.PartService import PartService
from octoprint_MaintenanceManagerProPlus.services.PrinterPauseService import (
    PrinterPauseService,
)
from octoprint_MaintenanceManagerProPlus.services.PrinterSetupService import (
    PrinterSetupService,
)
from octoprint_MaintenanceManagerProPlus.services.SdUploadService import (
    SdUploadService,
)
from octoprint_MaintenanceManagerProPlus.services.TaskService import TaskService
from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
    TemperatureListener,
)
from octoprint_MaintenanceManagerProPlus.services.ToolChangeService import (
    ToolChangeService,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
    PrintRunning,
    TrackingService,
)
from octoprint_MaintenanceManagerProPlus.services.TransferService import TransferService
from octoprint_MaintenanceManagerProPlus.utils import csvdata, dbcopy, printstart
from octoprint_MaintenanceManagerProPlus.utils.buildplate import (
    DEFAULT_MODE as DEFAULT_PLATE_MODE,
)
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import (
    DEFAULT_HOST as DEFAULT_DATABASE_HOST,
)
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import (
    DEFAULT_NAME as DEFAULT_DATABASE_NAME,
)
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import (
    DEFAULT_PORT as DEFAULT_DATABASE_PORT,
)
from octoprint_MaintenanceManagerProPlus.utils.dbbackend import (
    DatabaseSettings,
    validateInstanceName,
)
from octoprint_MaintenanceManagerProPlus.utils.heatertime import profileHeaters
from octoprint_MaintenanceManagerProPlus.utils.jobreport import (
    STATUS_CANCELED,
    STATUS_FAILED,
    STATUS_SUCCESS,
    jobReport,
)
from octoprint_MaintenanceManagerProPlus.utils.mqttcore import DEFAULT_PREFIX, coerceInt
from octoprint_MaintenanceManagerProPlus.utils.printersetup import DEFAULT_OVERRIDES
from octoprint_MaintenanceManagerProPlus.utils.tasks import filterId, filterKey

# Fired on every switch of the maintenance mode, as
# plugin_MaintenanceManagerProPlus_maintenance_mode_changed.
MAINTENANCE_MODE_EVENT = "maintenance_mode_changed"
# Fired once per ended print with its maintenance report, as
# plugin_MaintenanceManagerProPlus_job_maintenance_report.
JOB_REPORT_EVENT = "job_maintenance_report"
JOB_END_STATUS = {
    Events.PRINT_DONE: STATUS_SUCCESS,
    Events.PRINT_FAILED: STATUS_FAILED,
    Events.PRINT_CANCELLED: STATUS_CANCELED,
}

# The settings that say which database is used; a change needs a restart.
DATABASE_KEYS = (
    "databaseUseExternal",
    "databaseHost",
    "databasePort",
    "databaseName",
    "databaseUser",
    "databasePassword",
)
BUILD_PLATE_STATE_FILE = "buildplate.json"
# The services that hold what the user made in memory.
DATA_SERVICES = ("taskService", "partService", "guideService", "airFilterService")

# Bounds of the MQTT publish interval in seconds.
PUBLISH_INTERVAL_MIN = 1
PUBLISH_INTERVAL_MAX = 3600


class MaintenanceManagerProPlusPlugin(
    MaintenanceManagerProPlusAPI,
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.ShutdownPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.EventHandlerPlugin,
):
    """OctoPrint plugin that tracks printer usage and manages maintenance."""

    def is_template_autoescaped(self):
        """Enable autoescaping for the plugin's templates."""
        return True

    def __init__(self):
        self.mqttService = None
        self.partService = None
        self.guideService = None
        self.buildPlateService = None
        self.setupService = None
        self.airFilterService = None
        self.chamberHeaterService = None
        self.fanService = None
        self.filamentService = None
        self.toolChangeService = None
        self.jobTravelService = None
        self.sdUploadService = None
        self.maintenanceModeService = None
        self._instanceName = None
        # Set once every service has loaded; database state changes reload them after.
        self._servicesReady = False
        self._pendingLoads = dict.fromkeys(
            (
                "maintenanceModeService",
                "trackingService",
                "taskService",
                "partService",
                "guideService",
                "airFilterService",
            )
        )

        self._retryAt = 0
        self._retryDelay = 5
        # Outcome of the copy of the local data at this start, for the settings dialog.
        self._databaseCopyResult = None

    def initialize(self):
        """Open the database and create the services once OctoPrint has injected
        everything.
        """
        self._instanceName = self._resolveInstanceName()
        self._migrateTimeFormat()
        self.databaseManager = self._createDatabaseManager()
        self.databaseManager.initialize()
        # Before anything is loaded, so every service starts on the copied data.
        self._copyLocalDataIfAsked()
        self.maintenanceModeService = MaintenanceModeService(
            self.databaseManager,
            self._logger,
            onChange=self._maintenanceModeChanged,
            beforeOn=self._clearJobForMaintenance,
        )
        self._loadService("maintenanceModeService")
        # Subscribed here: OctoPrint-MQTT connects later and subscribes then.
        legacyTopics = self._prepareMqttSettings()
        self.mqttService = MqttService(self, self._logger)
        self.mqttService.start(self._plugin_manager, legacyTopics)
        self.trackingService = TrackingService(self)
        self._applyG90Setting()
        if self.trackingService.initialize(self.databaseManager, self._logger):
            self._pendingLoads.pop("trackingService")
        self.taskService = TaskService(
            self.databaseManager,
            self.trackingService,
            self._logger,
            activeCounters=self.activeCounters,
            parts=lambda: getattr(self, "partService", None),
            guides=lambda: getattr(self, "guideService", None),
        )
        self._loadService("taskService")
        self.partService = PartService(
            self,
            self.databaseManager,
            self.trackingService,
            self.taskService,
            self._logger,
        )
        self._loadService("partService")
        self.guideService = GuideService(
            self,
            self.databaseManager,
            self.taskService,
            self.partService,
            self._logger,
        )
        self._loadService("guideService")
        self.transferService = TransferService(
            self.databaseManager,
            self.taskService,
            self.partService,
            self.guideService,
            self._logger,
        )
        self.buildPlateService = BuildPlateService(
            self,
            self.partService,
            self.trackingService,
            self.get_plugin_data_folder(),
            self._logger,
        )
        self.buildPlateService.initialize()
        # Before the printer setup, whose first apply counts the filters already.
        self.airFilterService = AirFilterService(
            self, self.databaseManager, self.trackingService, self._logger
        )
        self._loadService("airFilterService")
        self.toolChangeService = ToolChangeService(
            self, self.trackingService, self._logger
        )
        self.setupService = PrinterSetupService(
            self,
            self.databaseManager,
            self._logger,
            filters=self.airFilterService.definitions,
            countsToolChanges=self.toolChangeService.isCounting,
        )
        self.setupService.initialize()
        self.chamberHeaterService = ChamberHeaterService(
            self, self.trackingService, self.setupService.chamberHeater, self._logger
        )
        self.filamentService = FilamentService(
            self, self.trackingService, self.setupService.countsUnloading, self._logger
        )
        self.fanService = FanService(
            self,
            self.trackingService,
            self.setupService,
            self._logger,
            airFilters=self.airFilterService,
            klipperReaders=(
                self.chamberHeaterService,
                self.toolChangeService,
                PrinterPauseService(self.trackingService),
            ),
        )
        self.sdUploadService = SdUploadService(
            self.trackingService,
            os.path.join(self.get_plugin_data_folder(), "sduploads"),
            self._logger,
        )
        self.jobTravelService = JobTravelService(
            self,
            self.trackingService,
            os.path.join(self.get_plugin_data_folder(), "jobtravel"),
            self._logger,
            sdUploads=self.sdUploadService,
            buildPlates=self.buildPlateService,
            fans=self.fanService,
            toolChanges=self.toolChangeService,
        )
        self.temperatureListener = TemperatureListener(
            self.trackingService,
            self._countedHeaters,
            (
                self.fanService.noteTemperatures,
                self.airFilterService.noteTemperatures,
                self.chamberHeaterService.noteTemperatures,
            ),
            self._logger,
        )
        self._servicesReady = True
        self._retryAt = time.monotonic() + self._retryDelay
        # Retries an external database that is not usable yet and keeps the heartbeat.
        self.databaseManager.start()

    # ~~ database

    def _createDatabaseManager(self):
        settings = DatabaseSettings.fromDict(self._databaseSettings())
        return DatabaseManager(
            self.get_plugin_data_folder(),
            self._instanceName,
            self._logger,
            settings=settings,
            instanceId=self._resolveInstanceId(),
            pluginVersion=self._plugin_version,
            host=self._hostLabel(),
            onStatusChange=self._databaseStatusChanged,
            onReadableTick=self._retryServiceLoads,
        )

    def _databaseSettings(self):
        return {key: self._settings.get([key]) for key in DATABASE_KEYS}

    def _resolveInstanceId(self):
        """Tells this instance apart from another one with the same name; made once."""
        instanceId = self._settings.get(["instanceId"])
        if instanceId:
            return instanceId
        instanceId = uuid.uuid4().hex
        self._settings.set(["instanceId"], instanceId)
        self._settings.save()
        return instanceId

    def _hostLabel(self):
        # Host name and base folder: several instances may run on one host.
        baseFolder = os.path.dirname(os.path.dirname(self.get_plugin_data_folder()))
        return "%s:%s" % (socket.gethostname(), baseFolder)

    def _copyLocalDataIfAsked(self):
        """Copies the local data into the external database once, when asked to."""
        manager = self.databaseManager
        if not manager.external:
            return
        path = os.path.join(self.get_plugin_data_folder(), "database-copy.json")
        requested = self._settings.get_boolean(["databaseCopyOnStart"])
        if not requested and not os.path.exists(path):
            return
        destination = [
            manager.settings.host,
            manager.settings.port,
            manager.settings.name,
            manager.instanceName,
        ]
        try:
            pending = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as source:
                    pending = json.load(source)
                if pending["destination"] != destination:
                    raise ValueError(
                        "Reconnect to the original copy destination to finish remapping"
                    )
                if not manager.copyCommitted(pending["token"]):
                    # The target transaction rolled back after preparing the file.
                    os.remove(path)
                    pending = None
            if pending is None:
                if not requested:
                    return

                def checkpoint(maps, counts):
                    nonlocal pending
                    pending = self._copyCheckpoint(maps, counts, destination)
                    self._writeCopyFile(path, pending)
                    return pending["token"]

                manager.copyFromLocal(
                    self._settings.get(["databaseCopySourceName"]), checkpoint
                )
            self._remapLocalReferences(pending)
            os.remove(path)
            result = {
                "success": True,
                "counts": pending["counts"],
                "parts": pending["parts"],
            }
        except (dbcopy.CopyRefused, DatabaseUnavailable, ValueError) as error:
            self._logger.error("The local copy did not finish: %s", error)
            result = {"success": False, "error": str(error)}
        except Exception:
            self._logger.exception("Copying the local data failed")
            result = {
                "success": False,
                "error": "Copying the local data failed, see the OctoPrint log",
            }
        if not result["success"] and not os.path.exists(path):
            self._settings.set(["databaseCopyOnStart"], False)
            self._settings.save()
        self._databaseCopyResult = {**result, "at": time.time()}

    @staticmethod
    def _writeCopyFile(path, data):
        with open(path + ".tmp", "w", encoding="utf-8") as out:
            json.dump(data, out, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(path + ".tmp", path)

    def _copyCheckpoint(self, maps, counts, destination):
        # Save the final values, so replay after either local write is idempotent.
        path = os.path.join(self.get_plugin_data_folder(), BUILD_PLATE_STATE_FILE)
        try:
            with open(path, encoding="utf-8") as source:
                plate = dbcopy.remapBuildPlate(json.load(source), maps)
        except FileNotFoundError:
            plate = None
        return {
            "token": uuid.uuid4().hex,
            "destination": destination,
            "counts": counts,
            "parts": {str(old): new for old, new in maps[dbcopy.PART].items()},
            "settings": {
                key: dbcopy.remapKeyList(self._settings.get([key]) or [], maps)
                for key in ("disabledCounters", "enabledCounters")
            },
            "plate": plate,
        }

    def _remapLocalReferences(self, pending):
        for key, value in pending["settings"].items():
            self._settings.set([key], value)
        self._settings.set(["databaseCopyOnStart"], False)
        self._settings.set(["databaseCopySourceName"], "")
        self._settings.save()
        if pending["plate"] is not None:
            path = os.path.join(self.get_plugin_data_folder(), BUILD_PLATE_STATE_FILE)
            self._writeCopyFile(path, pending["plate"])

    def databaseRestartRequired(self):
        """True when the saved database settings differ from the ones in use."""
        manager = getattr(self, "databaseManager", None)
        if manager is None:
            return False
        saved = DatabaseSettings.fromDict(self._databaseSettings())
        name = (self._settings.get(["instanceName"]) or "").strip()
        return (
            saved.signature() != manager.settings.signature()
            or (bool(name) and name != self._instanceName)
            or (
                saved.useExternal
                and bool(self._settings.get_boolean(["databaseCopyOnStart"]))
            )
        )

    def databaseStatusPayload(self):
        """The database in use and its state, for the banner and the settings."""
        manager = getattr(self, "databaseManager", None)
        if manager is None:
            return None
        return {
            **manager.info(),
            "restartRequired": self.databaseRestartRequired(),
            "copyRequested": bool(self._settings.get_boolean(["databaseCopyOnStart"])),
            "copyResult": self._databaseCopyResult,
        }

    def push_database_status(self):
        """Send the database status to the browser clients, if there is one."""
        payload = self.databaseStatusPayload()
        if payload is None:
            return
        self._plugin_manager.send_plugin_message(self._identifier, {"database": payload})

    def _databaseStatusChanged(self, status, becameReadable):
        if becameReadable and self._servicesReady:
            self._reloadFromDatabase()
        self.push_database_status()

    def _loadService(self, name):
        service = getattr(self, name)
        try:
            loaded = (
                service.reloadFromDatabase()
                if name == "trackingService"
                else service.initialize()
            )
            if loaded:
                self._pendingLoads.pop(name, None)
        except Exception:
            self._logger.exception("Could not load %s", name)

    def _retryServiceLoads(self):
        if self._pendingLoads and time.monotonic() >= self._retryAt:
            self._reloadFromDatabase()

    def _reloadFromDatabase(self):
        # A runtime reconnect must not replace totals accumulated since startup.
        if self._pendingLoads:
            self._showLoaded(self._loadPending())

    def _loadPending(self):
        """Loads the services that are not loaded yet; returns their names."""
        pending = list(self._pendingLoads)
        for name in pending:
            self._loadService(name)
        self._retryAt = time.monotonic() + self._retryDelay
        self._retryDelay = min(300, self._retryDelay * 2) if self._pendingLoads else 5
        return pending

    def _showLoaded(self, pending):
        """Applies and sends on what the named services have loaded."""
        if (
            "maintenanceModeService" in pending
            and "maintenanceModeService" not in self._pendingLoads
        ):
            self._plugin_manager.send_plugin_message(
                self._identifier, {"maintenanceMode": self.maintenanceModeInfo()}
            )
        if "airFilterService" in pending:
            self.setupService.initialize()
        self.push_parts()
        self.push_guides()
        self.push_tasks(self.taskService.changedStates(force=True))

    def deleteDatabaseRows(self, settings):
        """Deletes this instance's data from an external database; returns the number of
        rows. In the database in use everything starts over at once.
        """
        return self.databaseManager.deleteOwnRows(settings, self._startOver)

    def _startOver(self, delete):
        """Runs delete(), which empties the database in use, and goes on without the data
        in memory; returns its result."""
        deleted, pending = self._replaceData(delete)
        # Copied data may bring air filters with the numbers of the deleted ones.
        self._goOnWithNewData(pending, {})
        return deleted

    def importDatabaseFile(self, path):
        """Puts the data of a database file in the place of this instance's in the local
        database and goes on with them at once; returns the number of tasks, parts and
        history entries.
        """
        return self.databaseManager.importFile(path, self._takeOver)["counts"]

    def importDatabaseDump(self, path):
        """importDatabaseFile() for an SQL dump and the external database."""
        return self.databaseManager.importDump(path, self._takeOver)["counts"]

    def _takeOver(self, replace):
        """Runs replace(), which puts imported data in the place of those in the database
        in use, and goes on with them; returns its result."""
        isSaved = self.trackingService.save()
        try:
            result, pending = self._replaceData(replace, load=True)
        except PrintRunning:
            raise
        except Exception:
            # A connection lost at the end leaves open which data are stored.
            self._pendingLoads.update(dict.fromkeys(DATA_SERVICES))
            if isSaved:
                self._pendingLoads["trackingService"] = None
            self._reloadFromDatabase()
            raise
        self.buildPlateService.remap(result["maps"])
        self._goOnWithNewData(pending, result["maps"][dbcopy.FILTER])
        self.trackingService.republish()
        return result

    def _replaceData(self, change, load=False):
        """Runs change(), which replaces the rows of this instance, and loads them. The
        counters start from zero, with load from the stored ones.

        Returns its result and the names of the services that were to load.
        """
        # The numbers of the rows are new, so nobody may change one by its old number.
        with self.partService.writeLock, self.taskService.writeLock:
            result = self.jobTravelService.startOver(change, load)
            self._pendingLoads.update(dict.fromkeys(DATA_SERVICES))
            if self.trackingService.readOnly:
                self._pendingLoads["trackingService"] = None
            return result, self._loadPending()

    def _goOnWithNewData(self, pending, filterIds):
        """Has the settings and the browsers follow replaced rows. filterIds are the new
        numbers of the air filters by the old ones."""
        self._databaseCopyResult = None
        disabled = self._settings.get(["disabledCounters"]) or []
        kept = []
        for key in disabled:
            old = filterId(key)
            if old is None:
                kept.append(key)
            elif int(old) in filterIds:
                kept.append(filterKey(filterIds[int(old)]))
        self._settings.set(["disabledCounters"], kept)
        try:
            self._settings.save()
        except Exception:
            self._logger.exception("Could not save the counter switches")
        self._showLoaded(pending)
        self.push_database_status()
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {
                "dataDeleted": True,
                "disabledFilters": [key for key in kept if filterId(key) is not None],
            },
        )

    def _countedHeaters(self):
        if self.setupService is not None:
            return self.setupService.countedHeaters()
        return profileHeaters(self._printer_profile_manager.get_current_or_default())

    def activeCounters(self):
        """The counted keys of the printer setup; None counts and shows everything."""
        setupService = getattr(self, "setupService", None)
        if setupService is None:
            return None
        return setupService.activeCounters()

    def hasFilamentChanger(self):
        """Whether the printer has a filament changer; taken as yes before its setup is
        known."""
        setupService = getattr(self, "setupService", None)
        return setupService is None or setupService.hasFilamentChanger()

    def fanInfo(self):
        """Every fan of the printer setup (id, role, tool, assumed), for the labels."""
        setupService = getattr(self, "setupService", None)
        if setupService is None:
            return []
        return [
            {
                "id": fan["id"],
                "role": fan.get("role"),
                "tool": fan.get("tool"),
                "assumed": bool(fan.get("assumed")),
            }
            for fan in setupService.fans()
        ]

    def filterInfo(self):
        """Every air filter (id, name, place, source, ref, manual, running), for the
        UI."""
        airFilterService = getattr(self, "airFilterService", None)
        if airFilterService is None:
            return []
        return airFilterService.info()

    def partInfo(self, counters=None):
        """Every tracked part with its totals, for the UI."""
        partService = getattr(self, "partService", None)
        if partService is None:
            return []
        return partService.info(counters)

    def partMetrics(self, counters):
        """The totals of every tracked part by id, for the live push."""
        partService = getattr(self, "partService", None)
        if partService is None:
            return {}
        return partService.metrics(counters)

    def partMqttInfo(self, counters):
        """(id, name, place, totals) of every installed part, for MQTT."""
        partService = getattr(self, "partService", None)
        if partService is None:
            return []
        return partService.mqttInfo(counters)

    def partsLoaded(self):
        """Return whether the tracked parts are loaded (True while there is no part
        service).
        """
        partService = getattr(self, "partService", None)
        return partService is None or partService.loaded

    def push_parts(self):
        """Sends the tracked parts to the browser clients."""
        self._plugin_manager.send_plugin_message(
            self._identifier, {"parts": self.partInfo()}
        )
        buildPlateService = getattr(self, "buildPlateService", None)
        if buildPlateService is not None:
            buildPlateService.partsChanged()

    def guideInfo(self):
        """Every guide, for the UI."""
        guideService = getattr(self, "guideService", None)
        if guideService is None:
            return []
        return guideService.info()

    def push_guides(self):
        """Sends the guides to the browser clients."""
        self._plugin_manager.send_plugin_message(
            self._identifier, {"guides": self.guideInfo()}
        )

    def buildPlateInfo(self):
        """The build plate check for the UI, None before the plugin is set up."""
        buildPlateService = getattr(self, "buildPlateService", None)
        if buildPlateService is None:
            return None
        return buildPlateService.payload()

    def printer_connected(self):
        """Whether the printer is connected and answers; this is taken as switched on."""
        printer = getattr(self, "_printer", None)
        return printer is not None and bool(printer.is_operational())

    def filter_tick(self):
        """Runs on the counter timer: works out which air filters run, counts the filament
        changes the printer reports and hands steady temperatures and the chamber heater
        read by the plugin itself on."""
        # First, so the chamber heater and the air filters work with fresh temperatures.
        temperatureListener = getattr(self, "temperatureListener", None)
        if temperatureListener is not None:
            try:
                if self.printer_connected():
                    temperatureListener.repeat(self._printer.get_current_temperatures)
            except Exception:
                self._logger.exception("Repeating the temperatures failed")
        chamberHeaterService = getattr(self, "chamberHeaterService", None)
        if chamberHeaterService is not None:
            try:
                chamberHeaterService.tick()
            except Exception:
                self._logger.exception("Counting the chamber heater failed")
        filamentService = getattr(self, "filamentService", None)
        if filamentService is not None:
            try:
                filamentService.tick()
            except Exception:
                self._logger.exception("Counting the filament changes failed")
        airFilterService = getattr(self, "airFilterService", None)
        if airFilterService is not None:
            airFilterService.tick()

    def set_filter_manual(self, filterId, on):
        """Switches an air filter run by hand, as asked via MQTT; False if it cannot
        be."""
        airFilterService = getattr(self, "airFilterService", None)
        if airFilterService is None:
            return False
        try:
            airFilterService.setManual(filterId, on)
        except (KeyError, ValueError, RuntimeError) as error:
            self._logger.info(
                "Could not switch air filter %s via MQTT: %s",
                filterId,
                type(error).__name__,
            )
            return False
        return True

    # ~~ maintenance mode

    def maintenanceModeInfo(self):
        """The maintenance mode for the UI: active, since and user."""
        service = getattr(self, "maintenanceModeService", None)
        if service is None:
            return self.maintenanceModePayload(None)
        return self.maintenanceModePayload(service.state())

    def maintenanceModeActive(self):
        """Return whether the maintenance mode is on."""
        service = getattr(self, "maintenanceModeService", None)
        return service is not None and service.active

    def set_maintenance_mode(self, on, user=None, source=SOURCE_MQTT):
        """Switches the maintenance mode, as asked via MQTT; False if it cannot be.

        Nobody can be asked here, so a loaded file that is not printing is unloaded.
        """
        service = getattr(self, "maintenanceModeService", None)
        if service is None:
            return False
        try:
            service.set(on, user=user, source=source, unload=True)
        except JobLoaded as error:
            self._logger.info("The maintenance mode stays off: %s", error)
            self._plugin_manager.send_plugin_message(
                self._identifier, {"maintenanceModeRefused": self.jobPayload(error)}
            )
            # Puts the switch in Home Assistant back.
            trackingService = getattr(self, "trackingService", None)
            if trackingService is not None:
                trackingService.republish()
            return False
        except Exception:
            self._logger.exception("Could not switch the maintenance mode")
            return False
        return True

    def _clearJobForMaintenance(self, unload):
        """Raises JobLoaded while a job keeps the maintenance mode from going on.

        unload takes out a loaded file. A running print is checked first: some
        connectors would let its job be unloaded.
        """
        printer = self._printer
        job = printer.current_job
        name = (job.display or job.path) if job is not None else None
        if printer.is_printing() or printer.is_paused():
            raise JobLoaded(True, name)
        if job is None:
            return
        if unload:
            printer.set_job(None)
            if printer.current_job is None:
                self._logger.info("Unloaded %s for the maintenance mode", name)
                return
        raise JobLoaded(False, name)

    def _maintenanceModeChanged(self, state, source):
        payload = self.maintenanceModePayload(state)
        self._plugin_manager.send_plugin_message(
            self._identifier, {"maintenanceMode": payload}
        )
        event = "plugin_%s_%s" % (self._identifier, MAINTENANCE_MODE_EVENT)
        self._event_bus.fire(event, payload={**payload, "source": source})
        # MQTT and Home Assistant get the switch with the next tick.
        trackingService = getattr(self, "trackingService", None)
        if trackingService is not None:
            trackingService.requestPush()
            trackingService.republish()

    def _jobBlocked(self, user=None, loading=False):
        """True while the maintenance mode blocks jobs; tells the browsers.

        loading: a file was to be loaded only, not printed.
        """
        active = self.maintenanceModeActive()
        if active is False:
            return False
        what = "file load" if loading else "print start"
        message = {"user": user}
        if active is None:
            self._logger.warning(
                "Blocked a %s: maintenance mode status is unavailable", what
            )
            message["unavailable"] = True
        else:
            self._logger.info(
                "Blocked a %s%s: maintenance mode is on",
                what,
                " by %s" % user if user else "",
            )
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {"jobLoadBlocked" if loading else "printStartBlocked": message},
        )
        return True

    def _guardJobs(self):
        """Wraps printer.set_job and start_print, which OctoPrint and plugins call.

        OctoPrint has no hook to refuse a file or a print start. Print after select
        calls start_print on the printer object too; the previous bindings are kept,
        so wrappers of other plugins stay in the chain. What the printer itself loads
        stays inside its connector and is allowed.
        """
        # OctoPrint hands every plugin a proxy that tags its calls as made by that plugin.
        # Wrap the printer behind it, so a start keeps the tags of whoever asked for it.
        printer = getattr(self._printer, "__wrapped__", self._printer)
        originalStart = printer.start_print
        originalSetJob = printer.set_job
        plugin = self

        def start_print(*args, **kwargs):
            if plugin._jobBlocked(kwargs.get("user")):
                return None
            return originalStart(*args, **kwargs)

        def set_job(job, print_after_select=False, *args, **kwargs):
            if job is not None:
                user = kwargs.get("user") or getattr(job, "owner", None)
                if plugin._jobBlocked(user, loading=not print_after_select):
                    return None
            return originalSetJob(job, print_after_select, *args, **kwargs)

        start_print.__wrapped__ = originalStart
        set_job.__wrapped__ = originalSetJob
        printer.start_print = start_print
        printer.set_job = set_job

    def get_before_request_handlers(self, *args, **kwargs):
        """Refuses file loads and print starts via the API in maintenance mode."""
        return [self._refuseJobRequest]

    def _refuseJobRequest(self):
        # Runs before every API request: only a cheap check while the mode is off.
        if self.maintenanceModeActive() is False:
            return None
        request = flask.request
        endpoint = request.endpoint
        if endpoint not in printstart.ENDPOINTS or request.method != "POST":
            return None
        data = None
        values = None
        if endpoint == printstart.UPLOAD_ENDPOINT:
            values = request.values
        else:
            data = request.get_json(silent=True)
        starts = printstart.startsPrint(endpoint, request.method, data, values)
        if not starts and not printstart.loadsJob(endpoint, request.method, data, values):
            return None
        self._jobBlocked(self._currentUserName(), loading=not starts)
        if self.maintenanceModeActive() is None:
            return flask.make_response(
                flask.jsonify({"error": "Maintenance mode status is unavailable"}), 503
            )
        message = printstart.MESSAGE if starts else printstart.LOAD_MESSAGE
        return flask.make_response(flask.jsonify({"error": message}), 409)

    def get_custom_events(self, *args, **kwargs):
        """Register the plugin's custom events (maintenance mode, job report)."""
        return [MAINTENANCE_MODE_EVENT, JOB_REPORT_EVENT]

    def on_counters_changed(self, active):
        """The printer setup counts other counters now."""
        airFilterService = getattr(self, "airFilterService", None)
        if airFilterService is not None:
            airFilterService.setActive(active)
        trackingService = getattr(self, "trackingService", None)
        if trackingService is None:
            return
        setupService = getattr(self, "setupService", None)
        if setupService is not None:
            trackingService.setTools(*setupService.toolConfig())
            trackingService.setCountedHeads(setupService.countedHeads())
            trackingService.setMotorModel(setupService.motorModel())
        trackingService.setActiveCounters(active)

    def _deriveInstanceName(self):
        """The instance name without one in the settings."""
        return self._settings.global_get(["appearance", "name"]) or socket.gethostname()

    def _resolveInstanceName(self):
        """Names this OctoPrint instance in the database; derived once, then kept.

        A name derived anew on every start would change with the hostname and orphan
        the stored counters.
        """
        instanceName = self._settings.get(["instanceName"])
        saved = instanceName
        instanceName = instanceName or self._deriveInstanceName()
        if self._settings.get_boolean(["databaseUseExternal"]):
            validateInstanceName(instanceName)
        if saved:
            return instanceName
        self._settings.set(["instanceName"], instanceName)
        self._settings.save()
        self._logger.info("Instance name for the counter database: %s", instanceName)
        return instanceName

    def _migrateTimeFormat(self):
        """Moves the time format of versions before 0.1.0a2 to the time unit."""
        try:
            oldFormat = self._settings.get(["timeFormat"])
        except Exception:
            oldFormat = None
        if oldFormat is None:
            return
        if oldFormat in ("dhms", "hms"):
            self._settings.set(["timeUnit"], oldFormat)
        self._settings.remove(["timeFormat"])
        self._settings.save()

    def instanceName(self):
        """The name of this OctoPrint instance, as kept in the database."""
        return self._instanceName or self._resolveInstanceName()

    def _prepareMqttSettings(self):
        """Fills the MQTT instance name once; returns old topics to clear.

        The topic setting of versions before 1.0.0.dev18 is dropped; its
        retained values are cleared on the broker.
        """
        changed = False
        if not (self._settings.get(["mqttInstanceName"]) or "").strip():
            self._settings.set(["mqttInstanceName"], self.instanceName())
            changed = True
        legacyTopics = []
        try:
            oldTopic = self._settings.get(["mqttTopic"])
        except Exception:
            oldTopic = None
        if oldTopic:
            legacyTopics = [oldTopic, oldTopic + "/alert"]
            self._settings.remove(["mqttTopic"])
            changed = True
        if changed:
            self._settings.save()
        return legacyTopics

    def on_after_startup(self):
        """Register the temperature listener and start the services after startup."""
        self._logger.info(
            "************************************ MaintenanceManagerProPlus starting "
            "************************************"
        )
        if self.mqttService is not None:
            self._logger.info(
                "MaintenanceManagerProPlus MQTT topic: %s",
                self.mqttService.identity().topic,
            )
        self._applyPublishInterval()
        # Temperature updates come from every connector, unlike the G-code hooks.
        self._printer.register_callback(self.temperatureListener)
        self._guardJobs()
        if self.airFilterService is not None:
            self.airFilterService.start()
        if self.chamberHeaterService is not None:
            self.chamberHeaterService.start()
        if self.fanService is not None:
            self.fanService.start()
        if self.sdUploadService is not None:
            self.sdUploadService.start()
        if self.jobTravelService is not None:
            self.jobTravelService.start()
        # A printer connected before the plugin started.
        if self.setupService is not None and self._printer.current_connection is not None:
            self.setupService.detectSoon()

    def on_shutdown(self):
        """Stop the listeners and services and save the counters before shutdown."""
        self._printer.unregister_callback(self.temperatureListener)
        if self.fanService is not None:
            self.fanService.shutdown()
        # Books the travel the printer reached before the counters are saved.
        if self.jobTravelService is not None:
            self.jobTravelService.shutdown()
        if self.airFilterService is not None:
            self.airFilterService.shutdown()
        if self.chamberHeaterService is not None:
            self.chamberHeaterService.shutdown()
        # Keeps the time of a running print and stops the storage timer.
        self.trackingService.shutdown()
        if self.mqttService is not None:
            self.mqttService.shutdown()
        self.databaseManager.close()

    def get_sorting_key(self, context=None):
        """Shut down before OctoPrint-MQTT, so the offline status still goes out."""
        # Before OctoPrint-MQTT disconnects, so the offline status still goes out.
        if context == "ShutdownPlugin.on_shutdown":
            return 1
        return None

    def mqtt_tick(self):
        """Runs on the counter timer; True when the counters must be republished."""
        mqttService = getattr(self, "mqttService", None)
        if mqttService is None:
            return False
        return mqttService.tick()

    def update_maintenance_stats(self, values, trips=None):
        """Publishes the counters; False when the broker should get them later."""
        mqttService = getattr(self, "mqttService", None)
        if mqttService is None:
            return True
        return mqttService.publishCounters(values, trips)

    def push_counters(self, values, trips=None):
        """Sends the counters, the job and the trips to the browser clients."""
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {
                "counters": self.countersPayload(values),
                "trips": self.tripsPayload(trips),
                "active": self.activeCounters(),
                "fans": self.fanInfo(),
                "filters": self.filterInfo(),
                "partMetrics": self.partMetrics(values),
                "maintenanceMode": self.maintenanceModeInfo(),
            },
        )

    def push_tasks(self, states, immediate=False):
        """Sends the task states to the browser clients and, via MQTT, on.

        immediate marks a change by the user, published without waiting.
        """
        self._plugin_manager.send_plugin_message(
            self._identifier, {"tasks": self.tasksPayload(states)}
        )
        mqttService = getattr(self, "mqttService", None)
        # Tasks not loaded yet are no empty list: MQTT keeps the last one until then.
        if mqttService is not None and self.taskService.loaded:
            mqttService.noteTasks(states, immediate)

    def push_changed_tasks(self, values):
        """Sends new alerts and pushes the task states if they changed.

        Runs on every timer tick: the day intervals move on with the time, not
        only with the counters. Alerts come first, so the push has their time.
        """
        taskService = getattr(self, "taskService", None)
        if taskService is None:
            return
        alerts = taskService.checkAlerts(values)
        if alerts and self._settings.get_boolean(["alerts"]):
            self.send_alerts(alerts)
        states = taskService.changedStates(values)
        if states is not None:
            self.push_tasks(states)

    def send_alerts(self, alerts):
        """Tells the browsers and MQTT that tasks became due soon or due."""
        self._plugin_manager.send_plugin_message(
            self._identifier, {"alerts": [self.alertPayload(alert) for alert in alerts]}
        )
        mqttService = getattr(self, "mqttService", None)
        if mqttService is not None:
            for alert in alerts:
                mqttService.publishAlert(alert)

    def warn_at_print_start(self):
        """Tells the browsers that a print started while tasks are due.

        Covers starts from the printer's display, another UI or the API; a start
        from OctoPrint's UI has asked already (onBeforePrintStart).
        """
        if not self._settings.get_boolean(["printStartWarning"]):
            return
        taskService = getattr(self, "taskService", None)
        if taskService is None:
            return
        due = taskService.dueTasks()
        if not due:
            return
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {
                "printStartWarning": {
                    "tasks": [{"id": task["id"], "name": task["name"]} for task in due]
                }
            },
        )

    def _noteMaintenancePrint(self):
        """A print started on the printer itself while in maintenance mode: allowed,
        but the browsers say so. Starts from OctoPrint never get this far."""
        if not self.maintenanceModeActive():
            return
        self._logger.info("A print started on the printer while in maintenance mode")
        self._plugin_manager.send_plugin_message(
            self._identifier, {"maintenancePrintStarted": True}
        )

    def on_event(self, event, payload):
        """Forward OctoPrint events to the services that track or react to them."""
        if event == Events.CONNECTED:
            if self.airFilterService is not None:
                self.airFilterService.connected()
            if self.chamberHeaterService is not None:
                self.chamberHeaterService.connected()
            if self.fanService is not None:
                self.fanService.connected()
            if self.jobTravelService is not None:
                self.jobTravelService.connected()
            if self.setupService is not None:
                self.setupService.detectSoon()
            return
        if event == Events.DISCONNECTED:
            if self.airFilterService is not None:
                self.airFilterService.disconnected()
            if self.chamberHeaterService is not None:
                self.chamberHeaterService.disconnected()
            if self.fanService is not None:
                self.fanService.disconnected()
            if self.jobTravelService is not None:
                self.jobTravelService.jobStopped()
            return
        if event == Events.SETTINGS_UPDATED:
            self._applyG90Setting()
            return
        if event == Events.PRINTER_PROFILE_MODIFIED:
            if self.setupService is not None:
                self.setupService.apply()
                # What the profile itself says (filament changer, kinematics) is
                # read with the printer.
                if getattr(self._printer, "current_connection", None) is not None:
                    self.setupService.detectSoon()
            return
        if event in (Events.FILE_ADDED, Events.FILE_REMOVED, Events.TRANSFER_FAILED):
            self._noteSdUpload(event, payload or {})
            return
        if event == Events.PRINTER_STATE_CHANGED:
            if self.trackingService.notePrinterState((payload or {}).get("state_id")):
                self._logger.info("The print was cancelled during a pause")
                job = getattr(self._printer, "current_job", None)
                self._printEnded(
                    Events.PRINT_CANCELLED,
                    {
                        "path": getattr(job, "path", None),
                        "origin": getattr(job, "storage", None),
                    },
                )
            return
        if event == Events.PRINT_STARTED:
            if not self.trackingService.startTracking((payload or {}).get("path")):
                # A resumed print: its travel is followed already, unless the connection
                # was lost in between.
                travel = self.jobTravelService
                if travel is not None and not travel.isFollowing():
                    travel.jobStarted(self.trackingService.file)
                return
            # Before the travel, which hands the print file on to the build plate check.
            if self.buildPlateService is not None:
                self.buildPlateService.jobStarted(
                    getattr(self._printer, "current_connection", None)
                )
            if self.jobTravelService is not None:
                self.jobTravelService.jobStarted(self.trackingService.file)
            self.warn_at_print_start()
            self._noteMaintenancePrint()
            return
        if event == Events.PRINT_PAUSED:
            self.trackingService.pauseTracking()
            return
        if event == Events.PRINT_RESUMED:
            self.trackingService.resumeTracking()
            return
        if (
            event == Events.PRINT_DONE
            or event == Events.PRINT_FAILED
            or event == Events.PRINT_CANCELLED
        ):
            self._printEnded(event, payload or {})
            return

    def _printEnded(self, event, payload):
        if self.jobTravelService is not None:
            # An end reported before the print began is the one of the print before.
            if event == Events.PRINT_DONE and self.trackingService.printed:
                self.jobTravelService.jobDone()
            else:
                self.jobTravelService.jobStopped()
        job = self.trackingService.stopTracking()
        self._reportJob(job, event, payload)

    def _reportJob(self, job, event, payload):
        """Fires the maintenance report of a print that just ended."""
        if job is None:
            return
        try:
            report = jobReport(
                job,
                self.taskService.openStateInputs(),
                path=payload.get("path"),
                origin=payload.get("origin"),
                status=JOB_END_STATUS.get(event),
                parts=self.partService.records() if self.partService else None,
                buildPlate=self.buildPlateService.reportFor(job)
                if self.buildPlateService
                else None,
                currency=self._settings.get(["currencySymbol"]),
            )
        except Exception:
            self._logger.exception("Could not build the maintenance report of the print")
            return
        if report is None:
            return
        self._event_bus.fire(
            "plugin_%s_%s" % (self._identifier, JOB_REPORT_EVENT), payload=report
        )

    def _noteSdUpload(self, event, payload):
        uploads = self.sdUploadService
        if uploads is None:
            return
        if event == Events.FILE_ADDED:
            uploads.onFileAdded(payload.get("storage"), payload.get("path"))
        elif event == Events.FILE_REMOVED:
            uploads.onFileRemoved(payload.get("storage"), payload.get("path"))
        else:
            uploads.onTransferFailed(payload.get("remote"))

    def filePreprocessorHook(self, path, file_object, *args, **kwargs):
        """Copies G-code uploads while the printer's storage cannot hand files back."""
        # Every upload passes here, whatever its storage; FILE_ADDED tells later.
        try:
            uploads = self.sdUploadService
            if uploads is None or not self._storageCannotBeReadBack():
                return file_object
            if not valid_file_type(path, type="gcode"):
                return file_object
            return uploads.wrapUpload(path, file_object)
        except Exception:
            self._logger.exception("Could not copy the upload %s", path)
            return file_object

    def _storageCannotBeReadBack(self):
        """True for a serial printer's SD card: it takes files but cannot return them."""
        connection = getattr(self._printer, "current_connection", None)
        if connection is None:
            return False
        # A property on the connectors; it says whether uploads to the card are on.
        capabilities = getattr(connection, "current_storage_capabilities", None)
        if callable(capabilities):
            capabilities = capabilities()
        if capabilities is None:
            capabilities = getattr(connection, "storage_capabilities", None)
        return bool(getattr(capabilities, "write_file", False)) and not getattr(
            capabilities, "read_file", False
        )

    def capabilityReportHook(self, comm_instance, capabilities, *args, **kwargs):
        """Firmware capability hook: pass the M115 capabilities to the printer setup."""
        # Serial only: what the firmware's M115 answer says it supports.
        setupService = getattr(self, "setupService", None)
        if setupService is not None:
            setupService.noteCapabilities(capabilities)

    # OctoPrint's tag on the commands that start a print, ahead of the file's own lines.
    PRINT_START_TAG = "trigger:comm.start_print"

    # eval g-code (comm.sending_thread)
    def sentGCodeHook(self, comm_instance, phase, cmd, cmd_type, gcode, *args, **kwargs):
        """G-code sent hook: count travel from the command and track fan commands."""
        tags = kwargs.get("tags", ())
        if tags is None:
            # The printer asked for this line again, and it was counted when it was sent
            # first. Only such a line has no tags, any other one has at least an empty
            # set.
            return
        if self.PRINT_START_TAG in tags:
            self.trackingService.notePrintBegins()
        self.trackingService.processGCodeLine(cmd)  # cmd = M110 N0, gcode = M110
        if self.fanService is not None:
            self.fanService.noteGCode(cmd)

    ##~~ Permissions hook
    def get_additional_permissions(self, *args, **kwargs):
        """Register the plugin's manage permission."""
        return [
            {
                "key": "MANAGE",
                "name": "Manage maintenance",
                "description": gettext(
                    "Allows to add, change, delete and complete maintenance tasks, "
                    "to add, install and remove tracked parts, to reset the trip "
                    "counters, to switch air filters run by hand and to switch the "
                    "maintenance mode"
                ),
                "default_groups": [ADMIN_GROUP],
                "roles": ["manage"],
            }
        ]

    ##~~ SettingsPlugin mixin
    def get_settings_defaults(self):
        """Return the default plugin settings."""
        return dict(
            installed_version=self._plugin_version,
            # MQTT via the OctoPrint-MQTT plugin, which holds the broker connection.
            mqttEnabled=False,
            mqttTopicBase=DEFAULT_TOPIC,
            mqttAppendInstance=True,
            # Filled on first start with the instance name, see _prepareMqttSettings().
            mqttInstanceName="",
            mqttQos=0,
            mqttRetain=True,
            mqttInterval=60,
            mqttDiscoveryEnabled=False,
            mqttDiscoveryPrefix=DEFAULT_PREFIX,
            # The navbar menu and the tab replace the popup; it stays as an option.
            showPopup=False,
            # Display units of the counters and tasks; "auto" picks one per value.
            # Distances (axes, motors) and extrusion: "auto", "mm", "cm", "m", "km".
            distanceUnit="auto",
            extrusionUnit="auto",
            # Times: "dhms" = 1d 04h 05m 09s, "hms" = 28:05:09 (both automatic),
            # or "min", "h", "d".
            timeUnit="dhms",
            # First day of the week in the schedule: "locale" follows OctoPrint's
            # language, else "monday" or "sunday".
            weekStart="locale",
            # Shown with part prices and costs; the job report sends it along.
            currencySymbol="€",
            # Browser notice and MQTT message when a task becomes due soon or due.
            alerts=False,
            # Asks before a print starts while tasks are due.
            printStartWarning=False,
            # Printer setup: counters switched off by the user, by counter key.
            disabledCounters=[],
            # Printer setup: counters that are off by default (most fans) switched on.
            enabledCounters=[],
            # Printer setup: "auto" takes what was detected, else the value set here.
            setupOverrides=dict(DEFAULT_OVERRIDES),
            # Build plate check at print start: "off", "warn" or "swap" (installs the
            # plate the print file asks for).
            buildPlateMode=DEFAULT_PLATE_MODE,
            # Takes the slicer's plate type; off, only the user's mmpp_plate mark counts.
            buildPlateSlicerType=True,
            # Filled on first start, see _resolveInstanceName().
            instanceName="",
            # Filled on first start: tells instances with the same name apart.
            instanceId="",
            # Local SQLite file, or an external MySQL/MariaDB that instances share.
            databaseUseExternal=False,
            databaseHost=DEFAULT_DATABASE_HOST,
            databasePort=DEFAULT_DATABASE_PORT,
            databaseName=DEFAULT_DATABASE_NAME,
            databaseUser="",
            databasePassword="",
            # Copies the local data into the external database at the next start.
            databaseCopyOnStart=False,
            databaseCopySourceName="",
        )

    def get_settings_restricted_paths(self):
        """Restrict the database password to admins."""
        return {"admin": [["databasePassword"]]}

    def on_settings_save(self, data):
        """Save the settings and apply them; database changes take effect after a
        restart.
        """
        if isinstance(data, dict) and isinstance(data.get("instanceName"), str):
            data["instanceName"] = data["instanceName"].strip()
        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        if self.databaseRestartRequired():
            self._logger.info(
                "The database settings changed; they apply after a restart of OctoPrint"
            )
        self.push_database_status()
        self._applyPublishInterval()
        if self.setupService is not None:
            self.setupService.apply()
        if self.mqttService is not None:
            self.mqttService.reconfigure()

    def _applyPublishInterval(self):
        self.trackingService.publishInterval = coerceInt(
            self._settings.get(["mqttInterval"]),
            int(TrackingService.PUBLISH_INTERVAL),
            PUBLISH_INTERVAL_MIN,
            PUBLISH_INTERVAL_MAX,
        )

    def _applyG90Setting(self):
        # One of OctoPrint's own settings, not of the plugin's.
        self.trackingService.setG90Extruder(
            self._settings.global_get_boolean(["feature", "g90InfluencesExtruder"])
        )

    ## ~~ TemplatePlugin mixin
    def get_template_configs(self):
        """Register the navbar, tab and settings templates."""
        return [
            dict(type="navbar", custom_bindings=True, classes=["dropdown"]),
            dict(type="tab", name=gettext("Maintenance"), custom_bindings=True),
            dict(
                type="settings",
                name="Maintenance Manager Pro Plus",
                custom_bindings=True,
            ),
        ]

    def get_template_vars(self):
        """Expose MQTT defaults and limits and the CSV columns to the templates."""
        return {
            "version": self._plugin_version,
            "mqttDefaultTopic": DEFAULT_TOPIC,
            "mqttDefaultPrefix": DEFAULT_PREFIX,
            "mqttIntervalMin": PUBLISH_INTERVAL_MIN,
            "mqttIntervalMax": PUBLISH_INTERVAL_MAX,
            "csvColumns": csvdata.columnLists(),
        }

    ##~~ AssetPlugin mixin
    def get_assets(self):
        """Return the plugin's JavaScript and CSS assets."""
        return {
            "js": [
                "js/quill.min.js",
                "js/MaintenanceManagerProPlus-format.js",
                "js/MaintenanceManagerProPlus-notes.js",
                "js/MaintenanceManagerProPlus-mqtt.js",
                "js/MaintenanceManagerProPlus-setup.js",
                "js/MaintenanceManagerProPlus-rows.js",
                "js/MaintenanceManagerProPlus-parts.js",
                "js/MaintenanceManagerProPlus-guides.js",
                "js/MaintenanceManagerProPlus-database.js",
                "js/MaintenanceManagerProPlus-transfer.js",
                "js/MaintenanceManagerProPlus-APIClient.js",
                "js/MaintenanceManagerProPlus.js",
                "js/settings_help.js",
            ],
            "css": [
                "css/quill.snow.css",
                "css/MaintenanceManagerProPlus.css",
                "css/settings_help.css",
            ],
        }

    ##~~ Softwareupdate hook
    def get_update_information(self):
        """Provide the softwareupdate check configuration for this plugin."""
        # Define the configuration for your plugin to use with the Software Update Plugin
        # here. See
        # https://docs.octoprint.org/en/master/bundledplugins/softwareupdate.html for
        # details.
        return dict(
            MaintenanceManagerProPlus=dict(
                displayName="MaintenanceManagerProPlus",
                displayVersion=self._plugin_version,
                # version check: github repository
                type="github_release",
                user="Ajimaru",
                repo="OctoPrint-MaintenanceManagerProPlus",
                current=self._plugin_version,
                # Pre-releases are offered only on the pre-release channel; its key must
                # differ from the stable branch, or OctoPrint treats the channel as
                # stable.
                stable_branch=dict(name="Stable", branch="master", commitish=["master"]),
                prerelease_branches=[
                    dict(
                        name="Pre-release",
                        branch="prerelease",
                        commitish=["master", "dev"],
                    )
                ],
                # update method: pip
                pip="https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/archive/{target_version}.zip",  # noqa: E501
            )
        )


# If you want your plugin to be registered within OctoPrint under a different name than
# what you defined in pyproject.toml, you may define that here. Same goes for the other
# metadata derived from pyproject.toml that can be overwritten via
# __plugin_xyz__ control properties. See the documentation for that.
__plugin_name__ = "MaintenanceManagerProPlus"

# OctoPrint only reads the package metadata's "Author", which pyproject.toml does not set.
__plugin_author__ = "Ajimaru, based on work of OllisGit and viktak"
__plugin_pythoncompat__ = ">=3.9,<3.16"

# OctoPrint only gates the Python version on its own. __plugin_check__ runs before the
# plugin is loaded and refuses the load on OctoPrint 1.x; ">=2.0.0" also accepts the
# 2.0.0 release candidates.
OCTOPRINT_COMPAT = ">=2.0.0"


def __plugin_check__():
    if is_octoprint_compatible(OCTOPRINT_COMPAT):
        return True

    logging.getLogger("octoprint.plugins.MaintenanceManagerProPlus").error(
        "MaintenanceManagerProPlus requires OctoPrint %s, but this is OctoPrint %s. "
        "The plugin will not be loaded. Please update OctoPrint.",
        OCTOPRINT_COMPAT,
        get_octoprint_version_string(),
    )
    return False


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = MaintenanceManagerProPlusPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.plugin.softwareupdate.check_config": (
            __plugin_implementation__.get_update_information
        ),
        "octoprint.comm.protocol.gcode.sent": __plugin_implementation__.sentGCodeHook,
        "octoprint.comm.protocol.firmware.capability_report": (
            __plugin_implementation__.capabilityReportHook
        ),
        "octoprint.filemanager.preprocessor": (
            __plugin_implementation__.filePreprocessorHook
        ),
        "octoprint.access.permissions": (
            __plugin_implementation__.get_additional_permissions
        ),
        "octoprint.server.api.before_request": (
            __plugin_implementation__.get_before_request_handlers
        ),
        "octoprint.events.register_custom_events": (
            __plugin_implementation__.get_custom_events
        ),
        "octoprint.server.http.bodysize": __plugin_implementation__.bodysizeHook,
    }
