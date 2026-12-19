"""Hands OctoPrint's temperature updates to the tracking service."""

import logging

# octoprint.printer and octoprint.filemanager import each other; importing the file
# manager first resolves the cycle when no OctoPrint server has loaded them yet.
import octoprint.filemanager  # noqa: F401
from octoprint.printer import PrinterCallback


class TemperatureListener(PrinterCallback):
    """Printer callback that counts heater time and passes temperatures on."""

    def __init__(self, trackingService, heaters=lambda: None, listeners=(), logger=None):
        """heaters returns the names to count, or None for every reported heater;
        listeners get every update as reported (hotend fans, air filters)."""
        self._trackingService = trackingService
        self._heaters = heaters
        self._listeners = tuple(listener for listener in listeners if listener)
        self._logger = logger or logging.getLogger(__name__)

    def on_printer_add_temperature(self, data):
        """Pass a temperature update to the listeners and count the heater time."""
        for listener in self._listeners:
            try:
                listener(data)
            except Exception:
                self._logger.exception("Handing a temperature update on failed")
        allowed = self._heaters()
        if allowed is not None:
            data = {name: values for name, values in data.items() if name in allowed}
        self._trackingService.processTemperatures(data)
