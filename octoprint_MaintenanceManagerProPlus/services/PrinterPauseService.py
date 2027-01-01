"""Pauses the print time while a Klipper printer is paused at the printer itself.

OctoPrint's Moonraker connector does not report a pause made at the printer's display
or in another interface: for OctoPrint the print goes on. Klipper's own state tells it
and is read with the fan query (FanService), so a pause is exact to about its interval.
"""

KLIPPER_PRINT = "print_stats"
STATE_PRINTING = "printing"
STATE_PAUSED = "paused"


class PrinterPauseService:
    """Follow the pauses of a Klipper print that OctoPrint does not know."""

    def __init__(self, trackingService):
        self._trackingService = trackingService
        # Whether the print time is paused by this service; a pause OctoPrint reports
        # also ends with its report.
        self._isPausing = False

    def klipperObjects(self):
        """The state of the print to read with the fans, while there is one."""
        return {KLIPPER_PRINT: ["state"]} if self._hasPrint() else {}

    def noteKlipperStatus(self, status, names=None):
        """Takes what Klipper reported for klipperObjects(); None when nothing came."""
        tracking = self._trackingService
        if not self._hasPrint():
            self._isPausing = False
            return
        state = ((status or {}).get(KLIPPER_PRINT) or {}).get("state")
        if state == STATE_PAUSED:
            if tracking.currentTrackingState == tracking.TRACKING_STATE_TRACKING:
                self._isPausing = True
                tracking.pauseTracking()
        elif state == STATE_PRINTING and self._isPausing:
            self._isPausing = False
            tracking.resumeTracking()

    def _hasPrint(self):
        tracking = self._trackingService
        return tracking.currentTrackingState != tracking.TRACKING_STATE_STOPPED
