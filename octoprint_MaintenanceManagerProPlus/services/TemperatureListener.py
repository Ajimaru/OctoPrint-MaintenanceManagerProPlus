"""Hands OctoPrint's temperature updates to the tracking service."""

import logging
import time

# octoprint.printer and octoprint.filemanager import each other; importing the file
# manager first resolves the cycle when no OctoPrint server has loaded them yet.
import octoprint.filemanager  # noqa: F401
from octoprint.printer import PrinterCallback


class TemperatureListener(PrinterCallback):
    """Printer callback that counts heater time and passes temperatures on."""

    # Some connectors report temperatures only when they change, so a printer that holds
    # them steady is silent. After this many seconds the current ones are handed on again.
    REPEAT_AFTER = 10.0

    def __init__(
        self,
        trackingService,
        heaters=lambda: None,
        listeners=(),
        logger=None,
        clock=None,
    ):
        """heaters returns the names to count, or None for every reported heater;
        listeners get every update as reported (hotend fans, air filters)."""
        self._trackingService = trackingService
        self._heaters = heaters
        self._listeners = tuple(listener for listener in listeners if listener)
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock or time.monotonic
        # When temperatures were last handed on.
        self._handedOnAt = None

    def on_printer_add_temperature(self, data):
        """Pass a temperature update to the listeners and count the heater time."""
        self._handOn(data)

    def repeat(self, currentTemperatures):
        """Hands the current temperatures on again when no update came for a while.

        Runs on the timer while the printer is connected; currentTemperatures returns
        them as OctoPrint holds them.
        """
        handedOnAt = self._handedOnAt
        if handedOnAt is not None and self._clock() - handedOnAt < self.REPEAT_AFTER:
            return
        data = currentTemperatures()
        # An update that came in meanwhile is newer than what was read here.
        if data and self._handedOnAt == handedOnAt:
            self._handOn(data)

    def _handOn(self, data):
        self._handedOnAt = self._clock()
        for listener in self._listeners:
            try:
                listener(data)
            except Exception:
                self._logger.exception("Handing a temperature update on failed")
        allowed = self._heaters()
        if allowed is not None:
            data = {name: values for name, values in data.items() if name in allowed}
        self._trackingService.processTemperatures(data)
