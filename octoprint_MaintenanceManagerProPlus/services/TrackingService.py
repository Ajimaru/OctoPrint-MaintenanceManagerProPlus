"""Track the printer's counters: print time, travel, heater, fan and filter time."""

import logging
import threading
import time
from datetime import datetime
from time import perf_counter as now

from octoprint.util import RepeatedTimer

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils import kinematics
from octoprint_MaintenanceManagerProPlus.utils.fantime import FanTime
from octoprint_MaintenanceManagerProPlus.utils.filtertime import (
    READING_IMPLAUSIBLE,
    READING_RESET,
    READING_UNCHANGED,
    FilterTime,
)
from octoprint_MaintenanceManagerProPlus.utils.headusage import HeadUsage
from octoprint_MaintenanceManagerProPlus.utils.heatertime import (
    SOURCE_CHAMBER,
    HeaterTime,
)
from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer, Vector3D
from octoprint_MaintenanceManagerProPlus.utils.printerfiles import isSameFile
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    FILAMENT_CHANGES,
    HEAD_COUNTERS,
    MOTOR_PREFIX,
    POWER_ON,
    PRINTS,
    extrusionKey,
    toolChangesKey,
)
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS, core, tripStates


class CountersReadOnly(RuntimeError):
    """The stored counters could not be read, so nothing is written until the next
    start."""


class PrintRunning(Exception):
    """The counters cannot start over during a print."""

    def __init__(self):
        super().__init__("A print is running or paused: finish or cancel it first")


class TrackingService:
    """Count printer usage and store the counters in the database."""

    # Timer tick; it also drives the MQTT publishing.
    STORAGE_TIMER_INTERVAL = 1.0
    # Changed counters are written at most this often (seconds), state changes at once.
    SAVE_INTERVAL = 60.0
    # Default for the same rule on MQTT; the plugin sets publishInterval from its
    # settings.
    PUBLISH_INTERVAL = 60.0
    # An idle printer moves the shown power-on time in steps of this many seconds, so
    # it causes no push every second and no write every minute.
    POWER_ON_STEP = 300
    # Longest time between two ticks that counts in full; more means a stalled timer.
    POWER_ON_MAX_GAP = 300.0

    TRACKING_STATE_STOPPED = "stopped"
    TRACKING_STATE_TRACKING = "tracking"
    TRACKING_STATE_PAUSE = "pause"

    # OctoPrint's names of the printer states followed by notePrinterState().
    PRINTER_PRINTING = "PRINTING"
    PRINTER_PAUSED = "PAUSED"
    PRINTER_CANCELLING = "CANCELLING"
    PRINTER_IDLE = "OPERATIONAL"
    # Until the printer prints, the Bambu connector may report the end of the print before
    # as the end of the new one. An end this soon is always taken for that; the next start
    # goes on with the print, up to the longest wait for the print options. In seconds.
    OPTIONS_PRINT = 60.0
    OPTIONS_WAIT = 600.0
    # A later end may be a real one: only a start this soon goes on with the print.
    RESTART_WAIT = 60.0

    def __init__(self, plugin_reference):
        self.currentTrackingState = self.TRACKING_STATE_STOPPED
        # The last printer state and whether the running print got as far as printing.
        self._printerState = None
        self._printed = False
        # The file of the print and when it started; (file, time) of the last one that
        # ended before it printed: until then a start of that file goes on with it.
        self._file = None
        self._startedAt = None
        self._unprinted = None
        # Set while the printer is idle although the print has not ended, as while the
        # Bambu connector asks for the print options.
        self.suspended = False
        self.trackingStartedDateTime = None
        self.startTime = None
        self.odometer = None

        self.database = None
        self.totalDuration = 0
        # Seconds the printer was connected: exact, and as shown (POWER_ON_STEP).
        self.powerOnTime = 0.0
        self._shownPowerOnTime = 0
        # When the last tick found the printer connected, else None.
        self._connectedAt = None
        self.axisTraveling = None
        self.extrusionTraveling = None
        self.toolChanges = None
        self.filamentChanges = 0
        self.prints = 0
        self.motorTravel = None
        # Tool heads and filament changer, see Odometer.setTools().
        self._tools = (1, False)
        # Motor model, see Odometer.setKinematics(); None counts the axes only.
        self._motorModel = None
        # Print time and prints per tool head, and how many heads are counted apart.
        self.headUsage = HeadUsage()
        self._countedHeads = 0
        # What each head extruded since the last tick, from the G-code sent (mm by head).
        self._extruded = {}
        # Whether G90/G91 switch the extruder too, see setG90Extruder().
        self._g90Extruder = False
        self.heaterTime = HeaterTime()
        self.fanTime = FanTime()
        self.filterTime = FilterTime()
        # Air filters whose printer counter ran ahead; logged once until it counts again.
        self._filtersAhead = set()
        # The stored job and trips by key, see DatabaseManager.loadTrips().
        self.trips = {}
        # Counted keys (printer setup); None counts everything.
        self._active = None
        # Keys the odometer feeds that are switched off; they get their value back.
        self._odometerOff = ()

        self._isInitiallized = False
        self._logger = logging.getLogger(__name__)
        # Guards the tracking state and the database writes against the timer thread.
        self._lock = threading.RLock()
        self._storageTimer = None
        self._lastSavedValues = None
        self._lastSavedPowerOnTime = None
        self._lastSaveTime = None
        # Set when the stored counters could not be read, so they are never overwritten.
        self._readOnly = False
        # Serialises the counter writes; taken before _lock, never while holding it.
        self._saveLock = threading.Lock()
        # Logs a database that refuses writes once instead of every SAVE_INTERVAL.
        self._unavailableLogged = False

        self.publishInterval = self.PUBLISH_INTERVAL
        # Serialises publishing; never taken while _lock is held.
        self._publishLock = threading.Lock()
        self._lastPublishedValues = None
        self._lastPublishTime = None
        self._forcedPublishPending = False
        # Only touched by the timer thread.
        self._lastPushedValues = None
        # Set when the counted keys change, so the browsers get them with the next push.
        self._pushPending = False

        self.maintenance_manager = plugin_reference

    def initialize(self, database, logger=None):
        """Load the counters from the database and start the storage timer."""
        if logger is not None:
            self._logger = logger
        self.database = database

        self._loadInitialValues()
        self.odometer = Odometer(
            totalAxisTraveling=self.axisTraveling,
            totalExtrusionTraveleing=self.extrusionTraveling,
            toolChanges=self.toolChanges,
            filamentChanges=self.filamentChanges,
            motorTravel=self.motorTravel,
        )
        self.odometer.set_g90_extruder(self._g90Extruder)
        if self.trackingStartedDateTime is None:
            self.trackingStartedDateTime = datetime.now()
        # Before the first save, which would change the time of the last one.
        self._loadTrips()

        # Also writes the counters of a fresh database right away.
        self._saveValues(force=True)
        self._initStorageTimer()
        self._isInitiallized = True
        return not self._readOnly

    def shutdown(self):
        """Stop the storage timer and save the counters."""
        if self._storageTimer is not None:
            self._storageTimer.cancel()
            self._storageTimer = None
        if self._isInitiallized:
            with self._lock:
                # A print cut off by the shutdown ends its job here.
                if self.currentTrackingState != self.TRACKING_STATE_STOPPED:
                    self._endJob()
            self._saveValues(force=True)
            self._publishValues(force=True)

    def reloadFromDatabase(self):
        """Loads the stored counters again once the database has become usable.

        Counted while it was not: dropped where stored counters exist, kept on an
        empty database. Returns False when the counters still cannot be read.
        """
        with self._lock:
            self._readOnly = False
            loaded = self._loadInitialValues()
            if self._readOnly:
                return False
            running = self.trips.get(JOB)
            if loaded:
                self._applyLoadedTotals()
                if self.startTime is not None:
                    self.startTime = now()
                self._seedHeads()
                if self.currentTrackingState != self.TRACKING_STATE_STOPPED:
                    self.headUsage.start(self.totalDuration)
            self._loadTrips()
            if self._readOnly:
                return False
            if running and running["final"] is None:
                if loaded:
                    running["baseline"] = core(self._snapshot())
                    if self.counts(PRINTS):
                        self.prints += 1
                self.trips[JOB] = running
                self._writeTrip(JOB)
            self._lastSavedValues = None
            self._lastSaveTime = None
        self._saveValues(force=True)
        self._pushPending = True
        self.republish()
        self._logger.info("Counters loaded again from the database")
        return True

    def save(self):
        """Stores the counters now; returns whether the database has them."""
        return self._saveValues(force=True)

    def startOver(self, delete, load=False):
        """Counts from zero once delete() has removed what is stored; returns its result.

        With load it goes on from the counters delete() has stored in their place.
        Raises PrintRunning during a print and whatever delete() raises; the counters
        stay as they are then.
        """
        # Both locks, so a save under way does not write the old counters back.
        with self._saveLock, self._lock:
            if self.currentTrackingState != self.TRACKING_STATE_STOPPED:
                raise PrintRunning()
            result = delete()
            self._readOnly = False
            isLoaded = load and self._loadInitialValues()
            if not isLoaded and not self._readOnly:
                self._takeValues(
                    {
                        "trackingStarted": datetime.now(),
                        "printTime": 0,
                        "axisX": 0.0,
                        "axisY": 0.0,
                        "axisZ": 0.0,
                        "extrusion": [0.0],
                        "heaterTime": {},
                    }
                )
            # Counters that cannot be read are loaded later, see reloadFromDatabase().
            if not self._readOnly:
                self._applyLoadedTotals()
                self._seedHeads()
            self.trips = {}
            if load:
                self._loadTrips()
            # The next print is a new one, although the last may not have printed.
            self._unprinted = None
            self._lastSavedValues = None
        self._saveValues(force=True)
        self._pushPending = True
        self.republish()
        self._logger.info(
            "The counters go on from the imported ones"
            if isLoaded
            else "The counters start over from zero"
        )
        return result

    def _applyLoadedTotals(self):
        # The odometer keeps its own totals; it takes the loaded ones over.
        odometer = self.odometer
        odometer.totalAxisTraveling = self.axisTraveling
        odometer.totalExtrusionTraveleing = list(self.extrusionTraveling)
        odometer.toolChanges = list(self.toolChanges)
        odometer.filamentChanges = self.filamentChanges
        odometer.totalMotorTravel = dict(self.motorTravel)
        odometer.setTools(*self._tools)
        if self._motorModel is not None:
            odometer.setKinematics(self._motorModel)
        self._odometerOff = self._switchedOffOdometerKeys()

    # ~~ tracking state

    @property
    def file(self):
        """The print's file as it was started; a connector may drop its folder later."""
        return self._file

    @property
    def printed(self):
        """Whether the print got as far as printing; before that it moved nothing."""
        return self._printed

    def startTracking(self, file=None):
        """Starts a print; returns False when the running one only goes on.

        Some connectors report a resumed print as started again, and everything twice
        while a lost connection lingers.
        """
        if not self._isInitiallized:
            raise AssertionError("Call 'initialize' before tracking")
        with self._lock:
            if self.currentTrackingState == self.TRACKING_STATE_TRACKING:
                self._logger.info("Print started while tracking is running, ignored")
                return False
            if (
                self.currentTrackingState == self.TRACKING_STATE_PAUSE
                and not self.suspended
            ):
                self.resumeTracking()
                return False
            # Started before, but the printer went idle before it printed: the same print.
            again = not self._printed if self.suspended else self._endedInOptions(file)
            if self.suspended and self._printed:
                self._endJob()
            self.suspended = False
            self._unprinted = None
            # Started twice, it still prints the file of the first start.
            isSecondStart = again and now() - self._startedAt < self.OPTIONS_WAIT
            if not isSecondStart or not isSameFile(file, self._file):
                self._file = file
            self._startedAt = now()
            self._printed = self._printerState in (
                self.PRINTER_PRINTING,
                self.PRINTER_PAUSED,
            )
            self.currentTrackingState = self.TRACKING_STATE_TRACKING
            self.startTime = now() if self.counts("printTime") else None
            if not again:
                self._extruded = {}
                self.headUsage.start(self.totalDuration)
            # The job's baseline goes without this print, so the job counts it.
            self._startJob(again=again)
            if self.counts(PRINTS) and not again:
                self.prints += 1
        self._logger.info("Tracking started")
        return True

    def _endedInOptions(self, file):
        if file is None or self._unprinted is None:
            return False
        lastFile, until = self._unprinted
        return isSameFile(file, lastFile) and now() < until

    def _noteUnprinted(self):
        lasted = now() - self._startedAt
        if self._printed or lasted >= self.OPTIONS_WAIT:
            return
        isEarly = lasted < self.OPTIONS_PRINT
        wait = self.OPTIONS_WAIT if isEarly else self.RESTART_WAIT
        self._unprinted = (self._file, now() + wait)

    def notePrinterState(self, stateId):
        """Follows the printer's state; returns True when the print ended unreported.

        A connector may leave out the events of a pause, and the end of a print cancelled
        during one. The state tells both on every connector. An end that is reported
        arrives before the printer turns idle.
        """
        with self._lock:
            previous, self._printerState = self._printerState, stateId
            state = self.currentTrackingState
            if state == self.TRACKING_STATE_STOPPED:
                return False
            if stateId == self.PRINTER_PRINTING:
                self._printed = True
                self.suspended = False
                if (
                    state == self.TRACKING_STATE_TRACKING
                    and self.startTime is None
                    and self.counts("printTime")
                ):
                    self.startTime = now()
            elif stateId == self.PRINTER_CANCELLING:
                # Some connectors report the end only once the printer rests.
                self.totalDuration = self._calcTotalDuration()
                self.startTime = None
        # Pausing saves and publishes, so it must not happen while holding _lock.
        if stateId == self.PRINTER_PRINTING:
            self.resumeTracking()
        elif stateId == self.PRINTER_PAUSED:
            self.pauseTracking()
        elif stateId == self.PRINTER_IDLE:
            if previous == self.PRINTER_PAUSED:
                return True
            if state == self.TRACKING_STATE_TRACKING:
                self.pauseTracking()
                self.suspended = True
        return False

    def pauseTracking(self):
        """Pause the print time tracking (print paused)."""
        with self._lock:
            if self.currentTrackingState == self.TRACKING_STATE_PAUSE:
                # The event and the state both tell about a pause.
                return
            if self.currentTrackingState != self.TRACKING_STATE_TRACKING:
                self._logger.warning(
                    "Print paused while tracking is %s, ignored",
                    self.currentTrackingState,
                )
                return
            self.totalDuration = self._calcTotalDuration()
            self.currentTrackingState = self.TRACKING_STATE_PAUSE
            self.startTime = None
        self._saveValues(force=True)
        self._logger.info("Tracking paused")
        self._publishValues(force=True)

    def resumeTracking(self):
        """Resume the print time tracking after a pause."""
        with self._lock:
            if self.currentTrackingState == self.TRACKING_STATE_TRACKING:
                return
            if self.currentTrackingState != self.TRACKING_STATE_PAUSE:
                self._logger.warning(
                    "Print resumed while tracking is %s, ignored",
                    self.currentTrackingState,
                )
                return
            self.currentTrackingState = self.TRACKING_STATE_TRACKING
            self.startTime = now() if self.counts("printTime") else None
        self._logger.info("Tracking resumed")

    def stopTracking(self):
        """Ends the print; returns the ended job, or None if it was already stopped."""
        with self._lock:
            if self.currentTrackingState == self.TRACKING_STATE_STOPPED:
                # Expected: OctoPrint follows a cancel with a PrintFailed event.
                self._logger.debug("Print ended while tracking is stopped, ignored")
                return None
            # A pause has already added the last active segment.
            if self.currentTrackingState == self.TRACKING_STATE_TRACKING:
                self.totalDuration = self._calcTotalDuration()
            self.currentTrackingState = self.TRACKING_STATE_STOPPED
            self.suspended = False
            self.startTime = None
            self._noteUnprinted()
            job = self._endJob()
        self._saveValues(force=True)
        self._logger.info("Tracking stopped")
        self._publishValues(force=True)
        return job

    # ~~ counted keys

    def counts(self, key):
        """Return whether the counter is active (all count while none are set)."""
        active = self._active
        return active is None or key in active

    def setActiveCounters(self, keys):
        """Counts only these keys from now on; None counts everything.

        A switched off counter keeps its value and goes on from it when it is
        switched on again.
        """
        with self._lock:
            countedTime = self.counts("printTime")
            self._active = None if keys is None else frozenset(keys)
            countsTime = self.counts("printTime")
            self._odometerOff = self._switchedOffOdometerKeys()
            if self.currentTrackingState == self.TRACKING_STATE_TRACKING:
                if countedTime and not countsTime and self.startTime is not None:
                    self.totalDuration = self._calcTotalDuration()
                    self.startTime = None
                elif countsTime and not countedTime:
                    self.startTime = now()
        self._pushPending = True
        self.republish()

    def setTools(self, tools, filamentChanger=False):
        """The printer's tool heads and whether its one nozzle has a filament changer."""
        with self._lock:
            config = (max(1, int(tools or 1)), bool(filamentChanger))
            if config == self._tools:
                return
            self._tools = config
            self.odometer.setTools(*config)
            self._odometerOff = self._switchedOffOdometerKeys()
        self._pushPending = True

    def toolConfig(self):
        """(tool heads, filament changer) as set by setTools()."""
        return self._tools

    def setCountedHeads(self, count):
        """How many tool heads count print time and prints apart; 0 when the printer has
        one or does not tell which one prints."""
        with self._lock:
            if count == self._countedHeads:
                return
            self._countedHeads = count
            self._seedHeads()
        self._pushPending = True

    def _seedHeads(self):
        if self._countedHeads > 1:
            self.headUsage.setHeads(
                self._countedHeads, self.getCurrentTotalDuration(), self.prints
            )

    def setMotorModel(self, model):
        """The printer's motor model (utils/kinematics.py); None counts the axes only."""
        with self._lock:
            if model == self._motorModel:
                return
            self._motorModel = model
            self.odometer.setKinematics(model)
            self._odometerOff = self._switchedOffOdometerKeys()
        self._pushPending = True

    def motorModel(self):
        """The motor model as set by setMotorModel()."""
        return self._motorModel

    def setG90Extruder(self, flag):
        """Whether the firmware of a serial printer switches the extruder between absolute
        and relative with G90/G91 as well.
        """
        with self._lock:
            self._g90Extruder = bool(flag)
            if self.odometer is not None:
                self.odometer.set_g90_extruder(self._g90Extruder)

    def g90Extruder(self):
        """The flag as set by setG90Extruder()."""
        return self._g90Extruder

    def _odometerKeys(self):
        """The counters the odometer can change with the current tool setup."""
        tools, changer = self._tools
        keys = ["axisX", "axisY", "axisZ"]
        keys += [MOTOR_PREFIX + motor for motor in kinematics.motorIds(self._motorModel)]
        keys += [extrusionKey(index) for index in range(tools)]
        if tools > 1:
            keys += [toolChangesKey(index) for index in range(tools)]
        if changer and tools == 1:
            keys.append(FILAMENT_CHANGES)
        return keys

    def _switchedOffOdometerKeys(self):
        active = self._active
        if active is None:
            return ()
        return tuple(key for key in self._odometerKeys() if key not in active)

    def notePrintBegins(self):
        """Notes that a serial printer gets the first line of a print.

        startTracking() is too late for this: when the event about the start arrives,
        more lines are sent already.
        """
        # A print selects its first tool itself; that is no change.
        self.odometer.forgetTool()

    def processGCodeLine(self, gcodeLine: str):
        """Count the travel and extrusion of a G-code line sent to the printer."""
        # Counted in every state, so jog moves from the Control tab add up as well.
        off = self._odometerOff
        if not off:
            self.odometer.processGCodeLine(gcodeLine)
            self._noteExtrusion()
            return
        # The odometer follows every move, so the position stays right; switched
        # off counters get their value back.
        before = [self._odometerValue(key) for key in off]
        self.odometer.processGCodeLine(gcodeLine)
        for key, value in zip(off, before):
            self._setOdometerValue(key, value)
        self._noteExtrusion()

    def _noteExtrusion(self):
        """Keeps what the last line extruded during a print for _shareExtruded()."""
        if (
            not self.headUsage.counting
            or self.currentTrackingState != self.TRACKING_STATE_TRACKING
        ):
            return
        head, mm = self.odometer.getLastExtrusion()
        if mm:
            extruded = self._extruded
            extruded[head] = extruded.get(head, 0.0) + mm

    def _shareExtruded(self):
        """Books the print time so far on the heads that extruded since the last call."""
        with self._lock:
            extruded, self._extruded = self._extruded, {}
            if extruded:
                self._noteHeads(extruded)

    def _noteHeads(self, extruded):
        # Called with _lock held.
        self.headUsage.extruded(
            self.getCurrentTotalDuration(), extruded, self.counts(PRINTS)
        )

    def _odometerValue(self, key):
        odometer = self.odometer
        if key == FILAMENT_CHANGES:
            return odometer.filamentChanges
        if key.startswith(MOTOR_PREFIX):
            return odometer.getMotorTravel().get(key[len(MOTOR_PREFIX) :])
        if key.startswith("axis"):
            return getattr(odometer.getTotalAxisTraveling(), key[-1].lower())
        values, index = self._odometerList(key)
        return values[index] if index < len(values) else None

    def _setOdometerValue(self, key, value):
        if value is None:
            return
        odometer = self.odometer
        if key == FILAMENT_CHANGES:
            odometer.filamentChanges = value
        elif key.startswith(MOTOR_PREFIX):
            odometer.getMotorTravel()[key[len(MOTOR_PREFIX) :]] = value
        elif key.startswith("axis"):
            setattr(odometer.getTotalAxisTraveling(), key[-1].lower(), value)
        else:
            values, index = self._odometerList(key)
            if index < len(values):
                values[index] = value

    def _odometerList(self, key):
        """The odometer list of a per-head key and the head's index in it."""
        tools = max(self._tools[0], len(self.odometer.totalExtrusionTraveleing))
        for index in range(tools):
            if key == extrusionKey(index):
                return self.odometer.totalExtrusionTraveleing, index
            if key == toolChangesKey(index):
                return self.odometer.toolChanges, index
        return [], 0

    def addTravel(
        self, x, y, z, extrusion=(), toolChanges=(), filamentChanges=0, motors=None
    ):
        """Adds what was worked out elsewhere, such as from the print file: axis
        travel and extrusion per tool head (mm), tool changes per head, filament
        changes and travel per motor id (mm); switched off counters keep their value."""
        with self._lock:
            axis = self.odometer.getTotalAxisTraveling()
            if self.counts("axisX"):
                axis.x += x
            if self.counts("axisY"):
                axis.y += y
            if self.counts("axisZ"):
                axis.z += z
            self._noteHeads(dict(enumerate(extrusion or ())))
            totals = self.odometer.totalExtrusionTraveleing
            for index, mm in enumerate(extrusion or ()):
                if mm and self.counts(extrusionKey(index)):
                    totals.extend([0.0] * (index + 1 - len(totals)))
                    totals[index] += mm
            changes = self.odometer.toolChanges
            for index, count in enumerate(toolChanges or ()):
                if count and self.counts(toolChangesKey(index)):
                    changes.extend([0] * (index + 1 - len(changes)))
                    changes[index] += count
            if filamentChanges and self.counts(FILAMENT_CHANGES):
                self.odometer.filamentChanges += filamentChanges
            motorTotals = self.odometer.getMotorTravel()
            for motor, mm in (motors or {}).items():
                if mm and self.counts(MOTOR_PREFIX + motor):
                    motorTotals[motor] = motorTotals.get(motor, 0.0) + mm

    def addFilamentChange(self):
        """Counts a filament change the printer reported itself; returns whether the
        counter is active."""
        with self._lock:
            if not self.counts(FILAMENT_CHANGES):
                return False
            self.odometer.filamentChanges += 1
            return True

    def processTemperatures(self, data):
        """Takes one temperature update from OctoPrint; heaters count printing or not."""
        # Taken before the lock, which a database write may hold for a moment.
        timestamp = now()
        with self._lock:
            self.heaterTime.update(data, timestamp)

    def processChamber(self, on):
        """Takes the chamber heater read by the plugin itself; None when unknown.

        Counted apart from OctoPrint's temperature updates, which then leave the
        chamber out (see PrinterSetupService.countedHeaters).
        """
        timestamp = now()
        data = {} if on is None else {"chamber": {"target": 1.0 if on else 0.0}}
        with self._lock:
            self.heaterTime.update(data, timestamp, source=SOURCE_CHAMBER)

    def processFanSpeeds(self, speeds):
        """Takes the speeds of the counted fans (id -> 0..1); fans count printing or
        not."""
        timestamp = now()
        with self._lock:
            self.fanTime.update(speeds, timestamp)

    def processFilterStates(self, on, readings=None):
        """Takes the ids of the running air filters and the printer counter readings.

        readings maps filter ids to the seconds the printer counted itself.
        """
        timestamp = now()
        wallTime = time.time()
        with self._lock:
            self.filterTime.update(on, timestamp)
            for filterId, raw in (readings or {}).items():
                result = self.filterTime.addReading(filterId, raw, wallTime)
                if result == READING_IMPLAUSIBLE:
                    # Once until the counter counts again, not on every read.
                    if filterId in self._filtersAhead:
                        continue
                    self._filtersAhead.add(filterId)
                    self._logger.info(
                        "The printer's counter of air filter %s ran ahead of the clock; "
                        "that part is not counted",
                        filterId,
                    )
                    continue
                if result == READING_UNCHANGED:
                    continue
                self._filtersAhead.discard(filterId)
                if result == READING_RESET:
                    self._logger.info(
                        "The printer's counter of air filter %s went back; counting "
                        "goes on from its new value",
                        filterId,
                    )

    def processConnection(self, connected):
        """Takes whether the printer is connected; the time between two ticks counts
        when it was at both."""
        timestamp = now()
        with self._lock:
            on = bool(connected) and self.counts(POWER_ON)
            if on and self._connectedAt is not None:
                elapsed = max(0.0, timestamp - self._connectedAt)
                self.powerOnTime += min(elapsed, self.POWER_ON_MAX_GAP)
            self._connectedAt = timestamp if on else None
            # A running print changes the counters every second anyway.
            if (
                self.currentTrackingState != self.TRACKING_STATE_STOPPED
                or self.powerOnTime - self._shownPowerOnTime >= self.POWER_ON_STEP
            ):
                self._showPowerOnTime()

    def _showPowerOnTime(self):
        self._shownPowerOnTime = int(self.powerOnTime)

    def addFilter(self, filterId):
        """Starts counting a new air filter from zero."""
        with self._lock:
            self.filterTime.add(filterId)
        self._pushPending = True

    def removeFilter(self, filterId):
        """Remove an air filter's counter."""
        with self._lock:
            self.filterTime.remove(filterId)
        self._pushPending = True

    def forgetFilterBase(self, filterId):
        """The printer counter of this filter starts again with its next reading."""
        with self._lock:
            self.filterTime.forgetBase(filterId)

    def requestPush(self):
        """Sends the counters to the browsers with the next tick, changed or not."""
        self._pushPending = True

    def getTrackingSince(self):
        """Return when the tracking started."""
        return self.trackingStartedDateTime

    # Closed segments only; use getCurrentTotalDuration() while a print is running.
    def getTotalDuration(self):
        """Return the total print time of the closed segments."""
        return self.totalDuration

    def getCurrentTotalDuration(self):
        """Return the total print time including the running segment."""
        with self._lock:
            if (
                self.currentTrackingState != self.TRACKING_STATE_TRACKING
                or self.startTime is None
            ):
                return self.totalDuration
            return self._calcTotalDuration()

    def getCounters(self):
        """The current counters, as stored, published and shown."""
        with self._lock:
            return self._snapshot()

    def jobStart(self):
        """(startedAt, baseline counters) of the last print, or None before the first."""
        with self._lock:
            job = self.trips.get(JOB)
            if job is None:
                return None
            return job["startedAt"], dict(job["baseline"])

    def getTrips(self):
        """The job and the trips: when each started and what it counted since."""
        return self.getCountersAndTrips()[1]

    def getCountersAndTrips(self):
        """The counters and the job and trips worked out from the same snapshot."""
        with self._lock:
            values = self._snapshot()
            return values, self._tripStates(values)

    def resetTrip(self, key):
        """Starts a trip again from the current counters; returns the new trip states.

        Raises KeyError for an unknown trip, CountersReadOnly while the stored counters
        are unreadable, and whatever the database raises when the write fails.
        """
        if key not in TRIPS:
            raise KeyError(key)
        with self._lock:
            if self._readOnly:
                raise CountersReadOnly(key)
            self._showPowerOnTime()
            entry = {
                "startedAt": datetime.now(),
                "endedAt": None,
                "baseline": core(self._snapshot()),
                "final": None,
            }
            # Kept only once it is stored, so a failed reset changes nothing.
            self.database.saveTrip(key, entry)
            self.trips[key] = entry
        self._logger.info("Trip %s reset", key.upper())
        self._publishValues(force=True)
        return self.getTrips()

    def getAxisTraveling(self):
        """Return the total axis travel."""
        return self.odometer.getTotalAxisTraveling()

    def getExtrusionTraveling(self):
        """Return the total extrusion length."""
        return self.odometer.getTotalExtrusionTraveling()

    def _calcTotalDuration(self):
        if self.startTime is None:
            return self.totalDuration
        return self.totalDuration + int(now()) - int(self.startTime)

    def _snapshot(self):
        """The current counters, as stored and published."""
        axis = self.getAxisTraveling()
        filamentChanges = self.odometer.getFilamentChanges()
        values = {
            "trackingStarted": self.trackingStartedDateTime,
            "printTime": self.getCurrentTotalDuration(),
            "powerOnTime": self._shownPowerOnTime,
            "axisX": axis.x,
            "axisY": axis.y,
            "axisZ": axis.z,
            "extrusion": list(self.getExtrusionTraveling()),
            "toolChanges": list(self.odometer.getToolChanges()),
            "filamentChanges": filamentChanges,
            # Without a printer setup they are taken as counted once there is one.
            "filamentChangesCounted": bool(filamentChanges)
            if self._active is None
            else self.counts(FILAMENT_CHANGES),
            "prints": self.prints,
            "motorTravel": dict(self.odometer.getMotorTravel()),
            # Whole seconds, so a push or save follows a visible change only.
            "heaterTime": {
                name: int(seconds) for name, seconds in self.heaterTime.totals().items()
            },
            "fanTime": {
                name: int(seconds) for name, seconds in self.fanTime.totals().items()
            },
            "filterTime": {
                name: int(seconds) for name, seconds in self.filterTime.totals().items()
            },
        }
        if self.headUsage.counting:
            values[HEAD_COUNTERS["printTime"]] = self.headUsage.printTimes()
            values[HEAD_COUNTERS[PRINTS]] = self.headUsage.prints()
        return values

    def _tripStates(self, values):
        return tripStates(self.trips, values, self.trackingStartedDateTime)

    # ~~ job

    def _startJob(self, again=False):
        """Starts the job; again keeps the print it has counted already."""
        self._showPowerOnTime()
        baseline = core(self._snapshot())
        before = (self.trips.get(JOB) or {}).get("baseline") or {}
        if again:
            for key in (PRINTS, HEAD_COUNTERS[PRINTS]):
                if key in before and key in baseline:
                    baseline[key] = before[key]
        self.trips[JOB] = {
            "startedAt": datetime.now(),
            "endedAt": None,
            "baseline": baseline,
            "final": None,
        }
        self._writeTrip(JOB)

    def _endJob(self, endedAt=None):
        self._shareExtruded()
        self.headUsage.finish(self.getCurrentTotalDuration())
        job = self.trips.get(JOB)
        if job is None or job["final"] is not None:
            return None
        self._showPowerOnTime()
        self.trips[JOB] = {
            **job,
            "endedAt": endedAt or datetime.now(),
            "final": core(self._snapshot()),
        }
        self._writeTrip(JOB)
        return self.trips[JOB]

    def _writeTrip(self, key):
        # The job stays in memory when the write fails; the next print replaces it.
        if self._readOnly:
            return
        try:
            self.database.saveTrip(key, self.trips[key])
        except Exception:
            self._logger.exception("Saving the %s counters failed", key)

    # ~~ timer

    def _initStorageTimer(self):
        self._storageTimer = RepeatedTimer(
            self.STORAGE_TIMER_INTERVAL, self._storageTimerFunction
        )
        self._storageTimer.start()

    def _storageTimerFunction(self):
        # RepeatedTimer ends its thread on an exception, so none may escape.
        try:
            # Air filters first, so their time is in this tick's save and push.
            self.maintenance_manager.filter_tick()
        except Exception:
            self._logger.exception("Counting the air filters failed")
        try:
            self.processConnection(self.maintenance_manager.printer_connected())
        except Exception:
            self._logger.exception("Counting the power-on time failed")
        try:
            self._shareExtruded()
            self._saveValues()
            if self.maintenance_manager.mqtt_tick():
                self.republish()
            self._publishValues()
            self._pushValues()
        except Exception:
            self._logger.exception("Saving or publishing the counters failed")

    @property
    def readOnly(self):
        """True while the stored counters could not be read."""
        return self._readOnly

    def republish(self):
        """Sends the counters again with the next publish, changed or not."""
        with self._publishLock:
            self._lastPublishedValues = None
            self._forcedPublishPending = True

    def _publishValues(self, force=False):
        """Publishes changed counters; without force at most once per publishInterval."""
        with self._publishLock:
            force = force or self._forcedPublishPending
            with self._lock:
                # Totals from zero would look like a reset; a reload publishes again.
                if self._readOnly:
                    return
                values, trips = self.getCountersAndTrips()
            if (values, trips) == self._lastPublishedValues:
                self._forcedPublishPending = False
                return
            if (
                not force
                and self._lastPublishTime is not None
                and now() - self._lastPublishTime < self.publishInterval
            ):
                return

            if not self.maintenance_manager.update_maintenance_stats(values, trips):
                # No MQTT plugin or broker offline: retried on the next tick.
                self._forcedPublishPending = force
                return
            self._forcedPublishPending = False
            self._lastPublishedValues = (values, trips)
            self._lastPublishTime = now()

    def _pushValues(self):
        """Sends changed counters to the browser clients, at most once per tick."""
        values, trips = self.getCountersAndTrips()
        # A trip reset changes the trips alone, so both are compared.
        if (values, trips) != self._lastPushedValues or self._pushPending:
            self._pushPending = False
            self._lastPushedValues = (values, trips)
            self.maintenance_manager.push_counters(values, trips)
        # Task states also follow the time, so they are checked on every tick.
        self.maintenance_manager.push_changed_tasks(values)

    # ~~ storage

    def _loadInitialValues(self):
        try:
            values = self.database.loadCounters()
        except DatabaseUnavailable as error:
            self._readOnly = True
            self._logger.warning(
                "The stored counters are not loaded yet: %s; nothing is saved until"
                " they are",
                error,
            )
            return
        except Exception:
            self._readOnly = True
            self._logger.exception(
                "Could not read the stored counters; nothing is saved until the next "
                "start, so they stay as they are"
            )
            return
        if values is None:
            return False
        self._takeValues(values)
        return True

    def _takeValues(self, values):
        self.trackingStartedDateTime = values["trackingStarted"]
        self.totalDuration = values["printTime"]
        self.powerOnTime = float(values.get("powerOnTime") or 0)
        self._showPowerOnTime()
        self.axisTraveling = Vector3D(values["axisX"], values["axisY"], values["axisZ"])
        self.extrusionTraveling = list(values["extrusion"])
        self.toolChanges = list(values.get("toolChanges") or [])
        self.filamentChanges = values.get("filamentChanges") or 0
        self.prints = values.get("prints") or 0
        self.motorTravel = dict(values.get("motorTravel") or {})
        self.headUsage = HeadUsage(
            values.get(HEAD_COUNTERS["printTime"]), values.get(HEAD_COUNTERS[PRINTS])
        )
        self.heaterTime = HeaterTime(values["heaterTime"])
        self.fanTime = FanTime(values.get("fanTime"))
        self.filterTime = FilterTime(values.get("filterTime"), values.get("filterBases"))

    def _loadTrips(self):
        if self._readOnly:
            return
        try:
            self.trips = self.database.loadTrips()
        except Exception:
            self._readOnly = True
            self._logger.exception("Could not read the job and trip counters")
            return
        job = self.trips.get(JOB)
        if job is None or job["final"] is not None:
            return
        # OctoPrint stopped during that print without a shutdown: the job ends with
        # the counters as last saved.
        try:
            endedAt = self.database.loadCountersUpdated()
        except Exception:
            endedAt = None
        self._endJob(endedAt)
        self._logger.info("Ended the job of a print that OctoPrint did not see finish")

    def _saveValues(self, force=False):
        """Writes changed counters; without force at most once per SAVE_INTERVAL.

        The counter lock is held for the snapshot only, so a slow database never
        holds up the counting. Returns whether the database has the counters.
        """
        with self._saveLock:
            with self._lock:
                if self._readOnly:
                    return False
                values = self._snapshot()
                # The printer counter readings go with the seconds they belong to.
                bases = self.filterTime.bases()
                # Stored exactly, so a restart loses none of it.
                powerOnTime = int(self.powerOnTime)
            if values == self._lastSavedValues and not (
                force and powerOnTime != self._lastSavedPowerOnTime
            ):
                return True
            if (
                not force
                and self._lastSaveTime is not None
                and now() - self._lastSaveTime < self.SAVE_INTERVAL
            ):
                return False

            # A failed write is retried after SAVE_INTERVAL, not on every tick.
            self._lastSaveTime = now()
            try:
                self.database.saveCounters(
                    {**values, "powerOnTime": powerOnTime, "filterBases": bases}
                )
            except DatabaseUnavailable as error:
                if not self._unavailableLogged:
                    self._logger.warning("The counters are not saved: %s", error)
                    self._unavailableLogged = True
                return False
            except Exception:
                self._logger.exception("Saving the counters failed")
                return False
            self._unavailableLogged = False
            self._lastSavedValues = values
            self._lastSavedPowerOnTime = powerOnTime
            return True
