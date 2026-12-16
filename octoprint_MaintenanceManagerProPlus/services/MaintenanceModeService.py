"""Maintenance mode: while it is on, OctoPrint starts no print on this printer."""

import logging
import threading
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable

# Where a switch came from, for the log and the event.
SOURCE_API = "api"
SOURCE_MQTT = "mqtt"


class MaintenanceModeService:
    def __init__(self, database, logger=None, onChange=None, clock=datetime.now):
        self._database = database
        self._logger = logger or logging.getLogger(__name__)
        # Called with the new state and the source after every switch.
        self._onChange = onChange
        self._clock = clock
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
                self._logger.info("Maintenance mode is on: print starts are blocked")
            return True

    @property
    def active(self):
        """Read on every API request, so it takes no lock."""
        return self._state["active"]

    def state(self):
        """active, since (the last switch) and user (who switched last)."""
        with self._lock:
            return dict(self._state)

    def set(self, on, user=None, source=SOURCE_API):
        """Switches the mode; returns whether it changed. Raises if it cannot be stored."""
        on = bool(on)
        with self._lock:
            if self._state["active"] == on:
                return False
            state = {"active": on, "since": self._clock(), "user": user or None}
            self._database.saveMaintenanceMode(**state)
            self._state = state
        self._logger.info(
            "Maintenance mode switched %s by %s via %s: print starts %s",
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


__all__ = ["MaintenanceModeService", "SOURCE_API", "SOURCE_MQTT"]
