"""Hands OctoPrint's temperature updates to the tracking service."""

# octoprint.printer and octoprint.filemanager import each other; importing the file
# manager first resolves the cycle when no OctoPrint server has loaded them yet.
import octoprint.filemanager  # noqa: F401
from octoprint.printer import PrinterCallback


class TemperatureListener(PrinterCallback):
    def __init__(self, trackingService, heaters=lambda: None):
        """heaters returns the names to count, or None for every reported heater."""
        self._trackingService = trackingService
        self._heaters = heaters

    def on_printer_add_temperature(self, data):
        allowed = self._heaters()
        if allowed is not None:
            data = {name: values for name, values in data.items() if name in allowed}
        self._trackingService.processTemperatures(data)
