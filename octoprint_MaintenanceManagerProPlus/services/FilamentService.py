"""Counts filament changes a Bambu printer without a filament changer reports."""

import logging

from octoprint_MaintenanceManagerProPlus.utils.printersetup import CONNECTOR_BAMBU

# The printer's stage while it unloads filament; it cuts the filament then.
STAGE_UNLOADING = 22


class FilamentService:
    """Counts every filament unloading as a filament change.

    Without a filament changer the print file names no slots, so the changes made on the
    printer are the only ones. With one the print file tells them.
    """

    def __init__(self, plugin, trackingService, countsUnloading, logger=None):
        self._plugin = plugin
        self._trackingService = trackingService
        # Whether an unloading is a filament change (printer setup).
        self._countsUnloading = countsUnloading
        self._logger = logger or logging.getLogger(__name__)
        # Whether the printer unloads right now; None while that is unknown.
        self._unloading = None

    def tick(self):
        """Counts an unloading once, when it starts; runs on the counter timer."""
        stage = self._stage()
        unloading = None if stage is None else stage == STAGE_UNLOADING
        started = unloading and self._unloading is False
        self._unloading = unloading
        if not started or not self._countsUnloading():
            return
        if self._trackingService.addFilamentChange():
            self._logger.info("The printer unloads filament, counted as filament change")

    def _stage(self):
        """The stage number of a connected Bambu printer, else None."""
        printer = getattr(self._plugin, "_printer", None)
        connection = getattr(printer, "current_connection", None)
        if getattr(connection, "connector", None) != CONNECTOR_BAMBU:
            return None
        client = getattr(connection, "_client", None)
        stage = getattr(getattr(client, "active_job_info", None), "stage_id", None)
        return stage if isinstance(stage, int) else None
