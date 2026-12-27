"""Maintenance tasks: storage, references and due state."""

import logging
import threading
import time
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils.forecast import (
    taskForecast,
    usageRates,
    windowStart,
)
from octoprint_MaintenanceManagerProPlus.utils.parts import isPartKey, parsePartKey
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    STATUS_DUE,
    STATUS_OK,
    TaskValidationError,
    alertTransition,
    availableCounters,
    counterValue,
    taskState,
    triggerValues,
    validateDone,
    validateTask,
    wholePrinterKey,
)

# Log entries the schedule shows for one span of days at most.
SCHEDULE_LOG_LIMIT = 500


class TaskNotFound(KeyError):
    """This instance has no task with that id."""


class TaskCompleted(ValueError):
    """The one-time task is already completed."""


class TaskService:
    """Keep the maintenance tasks, their due state and the maintenance log."""

    def __init__(
        self,
        database,
        trackingService,
        logger=None,
        clock=time.time,
        activeCounters=None,
        parts=None,
        guides=None,
    ):
        self.database = database
        self.trackingService = trackingService
        # The counted keys of the printer setup; None offers every counter.
        self._activeCounters = activeCounters or (lambda: None)
        # The tracked parts (PartService) or None; their counters join the others.
        self._parts = parts or (lambda: None)
        # The guides (GuideService) or None; task guides must exist there.
        self._guides = guides or (lambda: None)
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock
        # Guards the task list and the last pushed states.
        self._lock = threading.RLock()
        # Kept in memory, so the state needs no database read per tick.
        self._tasks = {}
        self._lastStates = None
        self.loaded = False
        # Logs a failing write of the alert state once instead of on every tick.
        self._alertStoreFailing = False

    def initialize(self):
        """Loads the tasks; on failure the list stays empty until loaded again."""
        with self._lock:
            try:
                tasks = self.database.loadTasks()
            except DatabaseUnavailable as error:
                self._logger.warning("The tasks are not loaded yet: %s", error)
                return
            except Exception:
                self._logger.exception("Could not read the maintenance tasks")
                return
            self._tasks = {task["id"]: task for task in tasks}
            self._lastStates = None
            self.loaded = True
            return True

    @property
    def writeLock(self):
        """Held while the rows of the tasks are replaced, so nobody changes one."""
        return self._lock

    # ~~ reading

    def _counters(self, counters=None):
        """The counters with the totals of the tracked parts ("partMetrics")."""
        if counters is None:
            counters = self.trackingService.getCounters()
        parts = self._parts()
        if parts is None or "partMetrics" in counters:
            return counters
        return parts.withMetrics(counters)

    def availableCounters(self, counters=None):
        """Return the counters a task can use, including those of tracked parts."""
        if counters is None:
            counters = self.trackingService.getCounters()
        keys = availableCounters(counters, self._activeCounters())
        parts = self._parts()
        if parts is not None:
            keys = list(keys) + parts.taskKeys(counters)
        return keys

    def counterUsage(self):
        """How many open tasks each counter triggers, by counter key."""
        usage = {}
        with self._lock:
            for task in self._tasks.values():
                if task["counter"] and not task["completed"]:
                    usage[task["counter"]] = usage.get(task["counter"], 0) + 1
        return usage

    def states(self, counters=None):
        """Every task with its due state, oldest first; completed tasks have none."""
        counters = self._counters(counters)
        now = self._clock()
        with self._lock:
            tasks = [self._tasks[taskId] for taskId in sorted(self._tasks)]
        return [
            {
                **task,
                "state": None
                if task["completed"]
                else taskState(self._stateInput(task), counters, now),
            }
            for task in tasks
        ]

    def openStateInputs(self):
        """The open tasks as taskState takes them, oldest first."""
        with self._lock:
            tasks = [self._tasks[taskId] for taskId in sorted(self._tasks)]
        return [self._stateInput(task) for task in tasks if not task["completed"]]

    def changedStates(self, counters=None, force=False):
        """The states if they differ from the last call (or force is set), else None."""
        states = self.states(counters)
        with self._lock:
            if states == self._lastStates and not force:
                return None
            self._lastStates = states
        return states

    def dueTasks(self, counters=None):
        """Open tasks with alerts on that are due now, for the print start warning."""
        return [
            task
            for task in self.states(counters)
            if task["alerts"] and task["state"] and task["state"]["status"] == STATUS_DUE
        ]

    def checkAlerts(self, counters=None):
        """Stores every task that climbed to soon or due and returns the alerts.

        Runs on every timer tick. The states are worked out under the lock, so a
        task done at the same moment is never alerted with its old state. Tasks
        with alerts off are stored as well, but not returned.
        """
        counters = self._counters(counters)
        now = self._clock()
        alerts = []
        with self._lock:
            for taskId in sorted(self._tasks):
                task = self._tasks[taskId]
                if task["completed"]:
                    continue
                state = taskState(self._stateInput(task), counters, now)
                status = alertTransition(task["alertedStatus"], state["status"])
                if status is None:
                    continue
                alertedAt = datetime.fromtimestamp(now)
                fields = {"alertedStatus": status, "alertedAt": alertedAt}
                try:
                    stored = self.database.updateTask(taskId, fields)
                except Exception:
                    # Kept in memory, so the alert is not repeated on every tick;
                    # only a restart before the next successful write repeats it.
                    if not self._alertStoreFailing:
                        self._logger.exception("Storing the alert state failed")
                    self._alertStoreFailing = True
                    stored = {**task, **fields}
                else:
                    self._alertStoreFailing = False
                if stored is None:
                    self._tasks.pop(taskId, None)
                    continue
                self._tasks[taskId] = stored
                self._logger.info("Maintenance task %r is %s", task["name"], status)
                if stored["alerts"]:
                    alerts.append(
                        {
                            "id": taskId,
                            "name": stored["name"],
                            "status": status,
                            "previous": task["alertedStatus"],
                            "progress": state["progress"],
                            "counter": stored["counter"],
                            "alertedAt": alertedAt,
                        }
                    )
        return alerts

    def log(self, limit=100):
        """Return the latest maintenance log entries."""
        return self.database.loadLog(limit)

    def history(self, limit=100, offset=0, start=None, end=None, query=None, task=None):
        """One page of the task history and what its filter offers.

        start and end are Unix timestamps; task is a log task key; limit None
        means all. Returns entries (newest first), total (how many match), tasks
        (one filter option per logged task), repeatable (by task id: the newest
        entry of each completed one-time task, which can add it again) and
        counterKeys (the trigger counters of the whole log).
        """
        entries, total = self.database.searchLog(
            limit=limit,
            offset=offset,
            start=None if start is None else datetime.fromtimestamp(start),
            end=None if end is None else datetime.fromtimestamp(end),
            query=query,
            taskKey=task,
        )
        with self._lock:
            completed = [
                taskId
                for taskId, stored in self._tasks.items()
                if stored["completed"] and not stored["recurring"]
            ]
        return {
            "entries": entries,
            "total": total,
            "tasks": self.database.logTaskOptions(),
            "repeatable": self.database.newestLogIds(completed),
            "counterKeys": self.database.logCounterKeys(),
        }

    def schedule(self, start, end):
        """What the schedule shows between start and end (Unix timestamps).

        done: the log entries of that span; tasks: every open task with its due
        state, when it falls due (forecast) and the average use of its counter (rate).
        """
        counters = self._counters()
        now = self._clock()
        rates = self.usageRates(counters, now)
        states = self.states(counters)
        forecasts = self.forecasts(states, counters, rates, now)
        tasks = [
            {
                **task,
                "forecast": forecasts[task["id"]],
                "rate": rates.get(task["counter"]) if task["counter"] else None,
            }
            for task in states
            if not task["completed"]
        ]
        done = self.database.loadLog(
            SCHEDULE_LOG_LIMIT, datetime.fromtimestamp(start), datetime.fromtimestamp(end)
        )
        return {"now": now, "tasks": tasks, "done": done}

    def forecasts(self, states, counters=None, rates=None, now=None):
        """When each open task of states falls due, by task id."""
        if now is None:
            now = self._clock()
        counters = self._counters(counters)
        if rates is None:
            rates = self.usageRates(counters, now)
        return {
            task["id"]: taskForecast(self._stateInput(task), task["state"], rates, now)
            for task in states
            if not task["completed"]
        }

    def usageRates(self, counters, now):
        """Return the average daily use of each counter over the rate window."""
        start = windowStart(now)
        baseline = self.database.loadUsageBaseline(datetime.fromtimestamp(start))
        if baseline is not None:
            baseline = {
                **baseline,
                "updated": baseline["updated"].timestamp(),
                "added": {
                    key: {**first, "updated": first["updated"].timestamp()}
                    for key, first in baseline["added"].items()
                },
            }
        trackingStarted = counters.get("trackingStarted")
        rates = usageRates(
            triggerValues(counters),
            baseline,
            trackingStarted.timestamp() if trackingStarted else None,
            now,
            start,
        )
        # An installed part wears as fast as its place counts.
        parts = self._parts()
        if parts is not None:
            for partKey, placeKey in parts.rateKeys().items():
                rate = rates.get(placeKey) or rates.get(wholePrinterKey(placeKey))
                if rate is not None:
                    rates[partKey] = rate
        return rates

    # ~~ changes

    def create(self, data, used=0.0):
        """Adds a task; it counts from now, a given lastDone moves the day interval back.

        used is what the counter part has used already (an air filter that ran before).
        A part counter counts from the part's installation.
        """
        counters = self._counters()
        now = self._clock()
        fields = validateTask(
            data, self.availableCounters(counters), now=now, guides=self._guideIds()
        )
        lastDone = fields.pop("lastDone")
        fields["reference"] = self._reference(fields["counter"], counters, fromStart=True)
        if fields["counter"] and used:
            fields["reference"] -= float(used)
        fields["since"] = datetime.fromtimestamp(lastDone if lastDone else now)
        fields["alertedStatus"] = self._currentStatus(fields, counters, now)
        with self._lock:
            task = self.database.createTask(fields)
            self._tasks[task["id"]] = task
        self._logger.info("Maintenance task %r added", task["name"])
        return task

    def update(self, taskId, data):
        """Changes a task; a new counter starts counting from now, the rest keeps its
        reference."""
        counters = self._counters()
        now = self._clock()
        with self._lock:
            current = self._get(taskId)
            fields = validateTask(
                data,
                self.availableCounters(counters),
                now=now,
                current=current,
                guides=self._guideIds(),
            )
            # Only new tasks take a last done date; a done task has its own.
            fields.pop("lastDone")
            if fields["counter"] != current["counter"]:
                fields["reference"] = self._reference(
                    fields["counter"], counters, fromStart=True
                )
            if not current["completed"]:
                fields["alertedStatus"] = self._currentStatus(
                    {**current, **fields}, counters, now
                )
            task = self.database.updateTask(taskId, fields)
            if task is None:
                self._tasks.pop(taskId, None)
                raise TaskNotFound(taskId)
            self._tasks[taskId] = task
        return task

    def delete(self, taskId):
        """Delete a task.

        Raises:
            TaskNotFound: No task has this id.
        """
        with self._lock:
            name = self._get(taskId)["name"]
            if not self.database.deleteTask(taskId):
                self._tasks.pop(taskId, None)
                raise TaskNotFound(taskId)
            del self._tasks[taskId]
        self._logger.info("Maintenance task %r deleted", name)

    def markDone(self, taskId, data, countersPayload, user=None):
        """Logs the task as done with what it used since it was last done.

        The log entry keeps the parts used: those of the request, else the task's.
        A recurring task starts again: its counter from the current value, its
        days from the done date. A one-time task is completed instead.
        countersPayload is the JSON form of the counters kept in the log entry;
        user is who marked it done.
        """
        task, _ = self._markDone(taskId, data, countersPayload, user=user)
        return task

    def markDoneWithSwap(
        self, taskId, data, countersPayload, partService, swap, user=None
    ):
        """markDone that also swaps a tracked part (PartService.planSwap), in one
        transaction. Returns (task, part result); the tasks on the old part follow
        the new one and count again from zero. Call it holding partService.writing().
        """
        return self._markDone(
            taskId, data, countersPayload, (partService, swap), user=user
        )

    def _markDone(self, taskId, data, countersPayload, swap=None, user=None):
        counters = self._counters()
        now = self._clock()
        note, doneAt, parts = validateDone(data, now=now)
        doneAt = datetime.fromtimestamp(doneAt if doneAt else now)
        with self._lock:
            current = self._get(taskId)
            if current["completed"]:
                raise TaskCompleted(taskId)
            entry = {
                "doneAt": doneAt,
                **note,
                # Without a list of its own, the done task used the parts it lists.
                "parts": parts if parts is not None else current["parts"],
                "counter": current["counter"],
                "counterUsed": self._counterUsed(current, counters),
                "secondsUsed": max(0.0, (doneAt - current["since"]).total_seconds()),
                "user": user or None,
            }
            plan = None
            if swap is not None:
                partService, request = swap
                plan, entry["partSwap"] = partService.planSwap(request, counters, now)
            # The done task follows the swapped part: the swap sets its counter anew.
            followsSwap = (
                plan is not None
                and parsePartKey(current["counter"]) is not None
                and parsePartKey(current["counter"])[0] == plan["retarget"][0]
            )
            if current["recurring"] and followsSwap:
                fields = {"since": doneAt, "alertedStatus": STATUS_OK}
            elif current["recurring"]:
                fields = {
                    "reference": self._reference(current["counter"], counters),
                    "since": doneAt,
                }
                # A done date in the past may leave the days part well under way.
                fields["alertedStatus"] = self._currentStatus(
                    {**current, **fields}, counters, now
                )
            else:
                fields = {"completed": doneAt, "alertedStatus": STATUS_OK}
            stored = countersPayload(counters)
            result = None
            if plan is None:
                task = self.database.markTaskDone(taskId, fields, entry, stored)
            else:
                task, result = self.database.markTaskDoneWithParts(
                    taskId, fields, entry, stored, plan
                )
            if task is None:
                self._tasks.pop(taskId, None)
                raise TaskNotFound(taskId)
            for moved in (result or {}).get("tasks") or []:
                self._tasks[moved["id"]] = moved
            self._tasks[taskId] = task
        self._logger.info(
            "Maintenance task %r %s",
            task["name"],
            "done" if task["recurring"] else "completed",
        )
        return task, result

    def _guideIds(self):
        guides = self._guides()
        return guides.ids() if guides is not None else None

    def storeTasks(self, tasks):
        """Takes tasks changed elsewhere (moved to another part's counters)."""
        with self._lock:
            for task in tasks:
                self._tasks[task["id"]] = task

    def repeat(self, taskId):
        """Brings a completed one-time task back; it counts from now."""
        counters = self._counters()
        with self._lock:
            current = self._get(taskId)
            fields = {
                "completed": None,
                "reference": self._reference(current["counter"], counters),
                "since": datetime.fromtimestamp(self._clock()),
                "alertedStatus": STATUS_OK,
            }
            task = self.database.updateTask(taskId, fields)
            if task is None:
                self._tasks.pop(taskId, None)
                raise TaskNotFound(taskId)
            self._tasks[taskId] = task
        self._logger.info("Maintenance task %r repeated", task["name"])
        return task

    # ~~ export and import

    def exportRecords(self):
        """Every task as a record of utils/csvdata.py."""
        counters = self._counters()
        with self._lock:
            tasks = [self._tasks[taskId] for taskId in sorted(self._tasks)]
        records = []
        for task in tasks:
            completed = task["completed"]
            records.append(
                {
                    "name": task["name"],
                    "counter": task["counter"],
                    "interval": task["interval"],
                    "used": None if completed else self._counterUsed(task, counters),
                    "intervalDays": task["intervalDays"],
                    "lastDone": task["since"].timestamp(),
                    "durationMinutes": task["durationMinutes"],
                    "recurring": task["recurring"] and not completed,
                    "alerts": task["alerts"],
                    "completed": completed.timestamp() if completed else None,
                    "parts": task["parts"],
                    "guides": task["guides"],
                    "notes": task["notes"],
                }
            )
        return records

    def importCounters(self):
        """The counters an imported task may use: also those tasks have already, though
        they are switched off now."""
        with self._lock:
            used = [task["counter"] for task in self._tasks.values() if task["counter"]]
        return {*self.availableCounters(), *used}

    def importTasks(self, records, replace=False):
        """Adds tasks (checked records of utils/csvdata.py), all or none; replace puts
        them in the place of the tasks there.

        A task goes on with what it used since it was last done; without that it counts
        from now on, like one added by hand.
        """
        counters = self._counters()
        now = self._clock()
        tasks = [self._imported(record, counters, now) for record in records]
        # Held while storing: the alert check of the timer writes to tasks by number.
        with self._lock:
            stored = self.database.importTasks(tasks, replace)
            if replace:
                self._tasks = {}
            self.storeTasks(stored)
        self._logger.info(
            "%d maintenance task(s) imported%s",
            len(stored),
            " in place of the others" if replace else "",
        )

    def _imported(self, record, counters, now):
        fields = dict(record)
        lastDone = fields.pop("lastDone")
        used = fields.pop("used")
        completed = fields["completed"]
        if completed is not None:
            fields["completed"] = datetime.fromtimestamp(completed)
        fields["since"] = datetime.fromtimestamp(lastDone if lastDone else now)
        fields["reference"] = self._reference(
            fields["counter"], counters, fromStart=used is None
        ) - (used or 0.0)
        fields["alertedStatus"] = (
            STATUS_OK if completed else self._currentStatus(fields, counters, now)
        )
        return fields

    def exportLog(self):
        """The whole history, newest first, as records of utils/csvdata.py."""
        fields = (
            "taskName",
            "recurring",
            "counter",
            "counterUsed",
            "secondsUsed",
            "parts",
            "partSwap",
            "user",
            "note",
        )
        return [
            {
                "doneAt": entry["doneAt"].timestamp(),
                **{name: entry[name] for name in fields},
            }
            for entry in self.database.loadLog(limit=None)
        ]

    def importLog(self, records, replace=False):
        """Adds history entries (checked records of utils/csvdata.py), all or none, and
        returns how many; those there already are left out. replace puts them in the place
        of the history there."""
        # The file has the newest first; of the same second the later one has the higher
        # number.
        entries = [
            {**record, "doneAt": datetime.fromtimestamp(record["doneAt"])}
            for record in reversed(records)
        ]
        # A task done or replaced meanwhile would lose its entry or its number.
        with self._lock:
            stored = self.database.importLog(entries, replace)
        self._logger.info(
            "%d history entries imported%s, %d were there already",
            stored,
            " in place of the others" if replace else "",
            len(entries) - stored,
        )
        return stored

    # ~~ helpers

    def _get(self, taskId):
        task = self._tasks.get(taskId)
        if task is None:
            raise TaskNotFound(taskId)
        return task

    @staticmethod
    def _reference(counter, counters, fromStart=False):
        # Counting starts at the current value; a counter not reported yet starts at 0.
        # A part counter on a new task counts from the part's installation.
        if counter is None or (fromStart and isPartKey(counter)):
            return 0.0
        value = counterValue(counters, counter)
        return value if value is not None else 0.0

    @staticmethod
    def _counterUsed(task, counters):
        if not task["counter"]:
            return None
        value = counterValue(counters, task["counter"])
        if value is None:
            return None
        return max(0.0, value - (task["reference"] or 0.0))

    def _currentStatus(self, task, counters, now):
        # The state right after a change of the user's own; it is never alerted.
        return taskState(self._stateInput(task), counters, now)["status"]

    def _stateInput(self, task):
        counter = task["counter"]
        parsed = parsePartKey(counter)
        if parsed is not None:
            # A part counter stops with a retired or deleted part.
            parts = self._parts()
            disabled = parts is None or not parts.counts(parsed[0])
        else:
            active = self._activeCounters()
            disabled = bool(active is not None and counter and counter not in active)
        return {**task, "since": task["since"].timestamp(), "counterDisabled": disabled}


__all__ = ["TaskCompleted", "TaskNotFound", "TaskService", "TaskValidationError"]
