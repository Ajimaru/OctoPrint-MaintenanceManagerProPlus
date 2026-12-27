"""Exports the tasks, parts and history of this instance as CSV files and imports them."""

import logging
import time

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
    CountersReadOnly,
)
from octoprint_MaintenanceManagerProPlus.utils import csvdata
from octoprint_MaintenanceManagerProPlus.utils.csvdata import PARTS, TASKS, References


class TransferService:
    """Move tasks, parts and history between the services and CSV files."""

    def __init__(
        self,
        database,
        taskService,
        partService,
        guideService,
        logger=None,
        clock=time.time,
    ):
        self._database = database
        self._tasks = taskService
        self._parts = partService
        self._guides = guideService
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock

    def exportCsv(self, kind):
        """The CSV text of a kind (utils/csvdata.py KINDS)."""
        self._requireLoaded()
        if kind == TASKS:
            records = self._tasks.exportRecords()
        elif kind == PARTS:
            records = self._parts.exportRecords()
        else:
            records = self._tasks.exportLog()
        return csvdata.writeCsv(kind, records, self._references())

    def importCsv(self, kind, path, replace=False):
        """Imports a CSV file of a kind, all of it or nothing.

        Returns {"imported": count, "skipped": count, "warnings": [text]}; raises
        CsvImportError with every row that does not fit.
        """
        self._requireLoaded()
        refs = self._references()
        check = csvdata.checker(
            kind,
            refs,
            self._tasks.importCounters(),
            self._parts.places(),
            self._clock(),
        )
        records, warnings = csvdata.readCsvFile(kind, path, refs, check)
        imported = len(records)
        if kind == TASKS:
            self._tasks.importTasks(records, replace)
        elif kind == PARTS:
            self._parts.importParts(records, replace)
        else:
            imported = self._tasks.importLog(records, replace)
        return {
            "imported": imported,
            "skipped": len(records) - imported,
            "warnings": warnings,
        }

    def _requireLoaded(self):
        # Without them a file would be empty, or a replaced list only half known.
        if not all(
            service.loaded for service in (self._tasks, self._parts, self._guides)
        ):
            raise DatabaseUnavailable(self._database.status)
        # What a task or part has used is counted from the counters.
        if self._tasks.trackingService.readOnly:
            raise CountersReadOnly()

    def _references(self):
        names = self._database.loadNames()

        def pick(kind, deleted):
            return [(entry[0], entry[1]) for entry in names[kind] if entry[2] == deleted]

        return References(
            parts=pick("parts", False),
            filters=pick("filters", False),
            guides=[(guide["id"], guide["title"]) for guide in self._guides.records()],
            deletedParts=pick("parts", True),
            deletedFilters=pick("filters", True),
        )
