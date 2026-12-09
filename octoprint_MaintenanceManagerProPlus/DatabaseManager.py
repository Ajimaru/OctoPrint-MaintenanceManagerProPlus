"""SQLite storage of the counters and maintenance tasks, kept apart per OctoPrint instance."""

import json
import logging
import os
from datetime import datetime

from peewee import DatabaseError, OperationalError, SqliteDatabase
from playhouse.migrate import SchemaMigrator, migrate

from octoprint_MaintenanceManagerProPlus.models.AirFilterModel import AirFilterModel
from octoprint_MaintenanceManagerProPlus.models.CountersModel import CountersModel
from octoprint_MaintenanceManagerProPlus.models.FanTimeModel import FanTimeModel
from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
from octoprint_MaintenanceManagerProPlus.models.HeaterTimeModel import HeaterTimeModel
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
from octoprint_MaintenanceManagerProPlus.utils.guides import loadGuideIds
from octoprint_MaintenanceManagerProPlus.utils.parts import retargetKey
from octoprint_MaintenanceManagerProPlus.utils.tasks import PART_PREFIX, triggerValues

DATABASE_FILE_NAME = "maintenanceManagerProPlus.db"
# The counter file of earlier versions; it is no longer read.
LEGACY_FILE_NAME = "trackingValues.json"
CURRENT_DATABASE_SCHEME_VERSION = 19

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
# Counter column of scheme 8 and before; scheme 9 keeps it as tool head 0.
LEGACY_EXTRUSION_COLUMN = "extrusionT0"
# Air filter fields a caller may set; seconds and the printer counter come with the counters.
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


class _NoSuchTask(Exception):
    """Rolls a done task with a part swap back when the task is gone."""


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
        return {
            "trackingStarted": row.trackingStarted,
            "printTime": row.printTime,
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
        }

    def saveCounters(self, values):
        """Stores the counters of this instance in one transaction."""
        fields = {
            "trackingStarted": values["trackingStarted"],
            "printTime": values["printTime"],
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "filamentChanges": values.get("filamentChanges") or 0,
            "prints": values.get("prints") or 0,
            "updated": datetime.now(),
        }
        extrusion = list(values.get("extrusion") or [])
        toolChanges = list(values.get("toolChanges") or [])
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
                        fields["updated"],
                    )
                self._saveUsageDay(values, fields["updated"])

    def loadCountersUpdated(self):
        """When the counters of this instance were last saved, or None."""
        with self._database.connection_context():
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

    def _saveToolCounters(self, tool, extrusion, toolChanges, updated):
        changed = (
            ToolCountersModel.update(
                extrusion=extrusion, toolChanges=toolChanges, updated=updated
            )
            .where(
                (ToolCountersModel.instanceName == self.instanceName)
                & (ToolCountersModel.tool == tool)
            )
            .execute()
        )
        if changed == 0:
            ToolCountersModel.create(
                instanceName=self.instanceName,
                tool=tool,
                extrusion=extrusion,
                toolChanges=toolChanges,
                updated=updated,
            )

    def _saveUsageDay(self, values, updated):
        # One row per day, overwritten by each save: it ends up with the day's last values.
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
        use. Returns {"updated": datetime, "counters": dict} or None.
        """
        own = UsageDayModel.instanceName == self.instanceName
        with self._database.connection_context():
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
            return {"updated": row.updated, "counters": json.loads(row.counters or "{}")}

    def loadUsageBefore(self, moment):
        """The stored counters of the newest day row saved before moment (a datetime).

        None when there is none: nothing was counted before it.
        """
        own = UsageDayModel.instanceName == self.instanceName
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
            with self._database.atomic():
                changed = TripModel.update(**fields).where(own).execute()
                if changed == 0:
                    TripModel.create(instanceName=self.instanceName, trip=key, **fields)

    # ~~ printer setup

    def loadPrinterSetup(self):
        """The facts last detected for this instance and when, or None."""
        with self._database.connection_context():
            row = PrinterSetupModel.get_or_none(
                PrinterSetupModel.instanceName == self.instanceName
            )
            if row is None:
                return None
            return {"facts": json.loads(row.facts or "{}"), "detectedAt": row.detectedAt}

    def savePrinterSetup(self, facts, detectedAt):
        fields = {"facts": json.dumps(facts, sort_keys=True), "detectedAt": detectedAt}
        own = PrinterSetupModel.instanceName == self.instanceName
        with self._database.connection_context():
            with self._database.atomic():
                changed = PrinterSetupModel.update(**fields).where(own).execute()
                if changed == 0:
                    PrinterSetupModel.create(instanceName=self.instanceName, **fields)

    # ~~ maintenance mode

    def loadMaintenanceMode(self):
        """Whether this instance is in maintenance mode, since when and by whom."""
        with self._database.connection_context():
            row = MaintenanceModeModel.get_or_none(
                MaintenanceModeModel.instanceName == self.instanceName
            )
            if row is None:
                return {"active": False, "since": None, "user": None}
            return {"active": bool(row.active), "since": row.since, "user": row.user}

    def saveMaintenanceMode(self, active, since, user):
        fields = {"active": bool(active), "since": since, "user": user}
        own = MaintenanceModeModel.instanceName == self.instanceName
        with self._database.connection_context():
            with self._database.atomic():
                changed = MaintenanceModeModel.update(**fields).where(own).execute()
                if changed == 0:
                    MaintenanceModeModel.create(instanceName=self.instanceName, **fields)

    # ~~ air filters

    def loadFilters(self):
        """The air filters of this instance, oldest first."""
        with self._database.connection_context():
            return [self._filterDict(row) for row in self._ownFilters()]

    def createFilter(self, fields):
        """Stores a new air filter; its run time starts at zero. Returns it with its id."""
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
            return self._createPart(fields)

    def updatePart(self, partId, fields):
        """Changes a part; returns it, or None if this instance has no such part."""
        with self._database.connection_context():
            with self._database.atomic():
                return self._updatePart(partId, fields)

    def deletePart(self, partId, fields=None):
        """Deletes a part, after writing fields (its closed period); False if none."""
        now = datetime.now()
        values = {"deleted": now, "updated": now, **self._partFields(fields or {})}
        with self._database.connection_context():
            return PartModel.update(**values).where(self._ownPart(partId)).execute() > 0

    def changeParts(self, plan):
        """Writes the parts of an install or swap in one transaction (_applyPartPlan)."""
        with self._database.connection_context():
            with self._database.atomic():
                return self._applyPartPlan(plan)

    def _applyPartPlan(self, plan):
        """plan: update [(id, fields)], create (fields or None), retarget (out id, in id
        or None for the created part). Tasks on the out part's counters move to the in
        part and count again from zero. Returns the changed parts and tasks."""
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
        retarget = plan.get("retarget")
        if retarget is not None:
            outId, inId = retarget
            if inId is None:
                inId = result["createdId"]
            prefix = "%s%d:" % (PART_PREFIX, int(outId))
            rows = MaintenanceTaskModel.select().where(
                (MaintenanceTaskModel.instanceName == self.instanceName)
                & MaintenanceTaskModel.counter.startswith(prefix)
            )
            for row in rows:
                row.counter = retargetKey(row.counter, outId, inId)
                row.reference = 0.0
                row.alertedStatus = "ok"
                row.updated = datetime.now()
                row.save()
                result["tasks"].append(self._taskDict(row))
        return result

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
        with self._database.connection_context():
            rows = (
                GuideModel.select()
                .where(GuideModel.instanceName == self.instanceName)
                .order_by(GuideModel.databaseId)
            )
            return [self._guideDict(row) for row in rows]

    def createGuide(self, fields):
        """Stores a new guide and returns it with its id."""
        with self._database.connection_context():
            row = GuideModel.create(
                instanceName=self.instanceName,
                updated=datetime.now(),
                **self._guideFields(fields),
            )
            return self._guideDict(row)

    def updateGuide(self, guideId, fields):
        """Changes a guide; returns it, or None if this instance has no such guide."""
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
            rows = (
                MaintenanceTaskModel.select()
                .where(MaintenanceTaskModel.instanceName == self.instanceName)
                .order_by(MaintenanceTaskModel.databaseId)
            )
            return [self._taskDict(row) for row in rows]

    def createTask(self, fields):
        """Stores a new task and returns it with its id."""
        with self._database.connection_context():
            row = MaintenanceTaskModel.create(
                instanceName=self.instanceName,
                updated=datetime.now(),
                **self._taskFields(fields),
            )
            return self._taskDict(row)

    def updateTask(self, taskId, fields):
        """Changes a task; returns it, or None if this instance has no such task."""
        with self._database.connection_context():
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
        with self._database.connection_context():
            return (
                MaintenanceTaskModel.delete().where(self._ownTask(taskId)).execute() > 0
            )

    def markTaskDone(self, taskId, fields, entry, counters):
        """Changes the task (new reference, or completed) and logs it in one transaction.

        entry holds the LOG_FIELDS; counters are all counters at that moment.
        Returns the changed task, or None if this instance has no such task.
        """
        with self._database.connection_context():
            with self._database.atomic():
                return self._markTaskDone(taskId, fields, entry, counters)

    def markTaskDoneWithParts(self, taskId, fields, entry, counters, plan):
        """markTaskDone and a part swap (_applyPartPlan) in one transaction.

        A part created by the swap fills in the id of the entry's partSwap "in".
        Returns (task, part result), or (None, None) and writes nothing if this
        instance has no such task.
        """
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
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
        with self._database.connection_context():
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

    # ~~ scheme

    def _checkSchemeVersion(self):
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
        if version < CURRENT_DATABASE_SCHEME_VERSION:
            self._upgradeScheme(version, row)

    def _upgradeScheme(self, fromVersion, row):
        """Runs the upgrade steps in one transaction; a failure keeps the old version."""
        steps = {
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
        }
        version = fromVersion
        try:
            with self._database.atomic():
                while version < CURRENT_DATABASE_SCHEME_VERSION:
                    steps[version]()
                    version += 1
                row.value = str(version)
                row.save()
        except Exception:
            # Tried again on the next start. Counters that need a missing column cannot be
            # loaded then, and TrackingService does not write what it could not load.
            self._logger.exception(
                "Upgrading the counter database from scheme version %s failed",
                fromVersion,
            )
            return
        self._logger.info("Upgraded the counter database to scheme version %s", version)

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
        rows = self._database.execute_sql(
            'SELECT "instanceName", "{}", "updated" FROM "{}"'.format(
                LEGACY_EXTRUSION_COLUMN, table
            )
        ).fetchall()
        for instanceName, extrusion, updated in rows:
            own = (ToolCountersModel.instanceName == instanceName) & (
                ToolCountersModel.tool == 0
            )
            if not ToolCountersModel.select().where(own).exists():
                ToolCountersModel.create(
                    instanceName=instanceName,
                    tool=0,
                    extrusion=extrusion or 0.0,
                    updated=updated or datetime.now(),
                )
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
