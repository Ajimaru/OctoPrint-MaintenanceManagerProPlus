"""Maintenance mode: while it is on, OctoPrint loads no file and starts no print."""

import logging
import threading
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable

# Where a switch came from, for the log and the event.
SOURCE_API = "api"
SOURCE_MQTT = "mqtt"


class JobLoaded(Exception):
    """The mode stays off: a print runs (printing) or a file is still loaded."""

    def __init__(self, printing, file=None):
        self.printing = printing
        self.file = file
        super().__init__(
            "A print is running or paused: finish or cancel it first"
            if printing
            else "A file is loaded for printing: unload it first"
        )


class MaintenanceModeService:
    """Switch the maintenance mode, store it and log every switch."""

    def __init__(
        self, database, logger=None, onChange=None, clock=datetime.now, beforeOn=None
    ):
        self._database = database
        self._logger = logger or logging.getLogger(__name__)
        # Called with the new state and the source after every switch.
        self._onChange = onChange
        self._clock = clock
        # Called with unload before the mode goes on; raises JobLoaded to refuse it.
        self._beforeOn = beforeOn
        self._lock = threading.Lock()
        self._state = {"active": None, "since": None, "user": None}

    def initialize(self):
        """Loads the stored state; None means the state has not been verified."""
        with self._lock:
            try:
                state = self._database.loadMaintenanceMode()
            except DatabaseUnavailable as error:
                self._logger.warning("The maintenance mode is not loaded yet: %s", error)
                return
            except Exception:
                self._logger.exception("Could not load the maintenance mode")
                return
            self._state = dict(state)
            if state["active"]:
                self._logger.info(
                    "Maintenance mode is on: loading files and print starts are blocked"
                )
            return True

    @property
    def active(self):
        """Read on every API request, so it takes no lock."""
        return self._state["active"]

    def state(self):
        """active, since (the last switch) and user (who switched last)."""
        with self._lock:
            return dict(self._state)

    def set(self, on, user=None, source=SOURCE_API, unload=False):
        """Switches the mode; returns whether it changed.

        unload takes a loaded file out first. Raises JobLoaded while a job is in the
        way, and if the state cannot be stored.
        """
        on = bool(on)
        # Outside the lock: unloading calls into the printer.
        if on and not self._state["active"] and self._beforeOn is not None:
            self._beforeOn(unload)
        with self._lock:
            if self._state["active"] == on:
                return False
            state = {"active": on, "since": self._clock(), "user": user or None}
            self._database.saveMaintenanceMode(**state)
            self._state = state
        self._logger.info(
            "Maintenance mode switched %s by %s via %s: loading files and print starts "
            "%s",
            "on" if on else "off",
            user or "unknown",
            source,
            "are blocked" if on else "are allowed again",
        )
        if self._onChange is not None:
            try:
                self._onChange(dict(state), source)
            except Exception:
                self._logger.exception("Announcing the maintenance mode failed")
        return True


__all__ = ["JobLoaded", "MaintenanceModeService", "SOURCE_API", "SOURCE_MQTT"]
