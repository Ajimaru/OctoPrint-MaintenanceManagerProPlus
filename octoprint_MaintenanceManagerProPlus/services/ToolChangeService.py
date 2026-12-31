"""Counts the tool changes of a Klipper printer that counts them itself.

Some firmware reports a number per tool head that goes up with every pickup, in a print
or not. It is read with the fan query (FanService), and what it went up by since the last
reading counts. The changes in the print file are left out then (JobTravelService), as
they are among them. A printer that reports no such number is left to its print files.
"""

import logging
import threading

from octoprint_MaintenanceManagerProPlus.utils import moonraker

# Klipper's object of the first tool head; the others follow as extruder1, extruder2, ...
KLIPPER_HEAD = "extruder"
# Its field with the pickups of the head.
KLIPPER_PICKUPS = "switch_count"


class ToolChangeService:
    """Count tool changes from the printer's own number of pickups per tool head."""

    def __init__(self, plugin, trackingService, logger=None):
        self._plugin = plugin
        self._trackingService = trackingService
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.Lock()
        # The last number by tool head and the address of the printer they come from.
        # Both outlast a lost connection, so the changes made meanwhile count as well.
        self._numbers = {}
        self._printer = None
        # Whether its last answer had such numbers.
        self._reportsNumbers = False

    def klipperObjects(self):
        """The tool heads to read with the fans, each with its field."""
        heads = self._trackingService.toolConfig()[0]
        if heads < 2:
            return {}
        return {_objectName(index): [KLIPPER_PICKUPS] for index in range(heads)}

    def noteKlipperStatus(self, status, names=None):
        """Takes what Klipper reported for klipperObjects(); None when nothing came."""
        connection = self._connection()
        # A reading left out is made up for by the next one.
        if status is None or connection is None:
            return
        printer = moonraker.address(connection)
        heads = self._trackingService.toolConfig()[0]
        numbers = _pickups(status, names or {}, heads)
        changes = [0] * heads
        with self._lock:
            if printer != self._printer:
                # The numbers of another printer say nothing about what it counted since.
                self._printer = printer
                self._numbers = {}
            self._reportsNumbers = bool(numbers)
            isStart = not self._numbers
            for index, number in numbers.items():
                last = self._numbers.get(index, number)
                self._numbers[index] = number
                if number < last:
                    self._logger.info(
                        "The printer's number of tool changes of head %d went back "
                        "from %d to %d; counting goes on from there",
                        index + 1,
                        last,
                        number,
                    )
                else:
                    changes[index] = number - last
            if isStart and self._numbers:
                self._logger.info(
                    "The printer counts its tool changes itself, from here on: %s",
                    ", ".join(str(number) for number in self._numbers.values()),
                )
        if any(changes):
            self._trackingService.addTravel(0, 0, 0, toolChanges=changes)

    def isCounting(self, connection=None):
        """Whether the printer of this connection counts its tool changes itself, so
        that those in its print file must not count as well; without a connection the
        printer read last is meant."""
        with self._lock:
            return self._reportsNumbers and (
                connection is None or self._printer == moonraker.address(connection)
            )

    def _connection(self):
        printer = getattr(self._plugin, "_printer", None)
        return getattr(printer, "current_connection", None)


def _objectName(index):
    """Klipper's object of a tool head."""
    return f"{KLIPPER_HEAD}{index}" if index else KLIPPER_HEAD


def _pickups(status, names, heads):
    """The number of pickups by tool head, as far as the status has them."""
    numbers = {}
    for index in range(heads):
        name = _objectName(index)
        entry = status.get(names.get(name, name))
        number = entry.get(KLIPPER_PICKUPS) if isinstance(entry, dict) else None
        if isinstance(number, int) and not isinstance(number, bool) and number >= 0:
            numbers[index] = number
    return numbers
