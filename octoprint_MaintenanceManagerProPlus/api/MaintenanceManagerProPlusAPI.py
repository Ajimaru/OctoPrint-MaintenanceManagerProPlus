import math

import flask
import octoprint.plugin
from octoprint.access.permissions import Permissions

from octoprint_MaintenanceManagerProPlus.services.TaskService import (
    TaskCompleted,
    TaskNotFound,
    TaskValidationError,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
    CountersReadOnly,
)
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS

LOG_LIMIT_DEFAULT = 100
LOG_LIMIT_MAX = 500
# The schedule asks for one month view at a time: six weeks at most.
SCHEDULE_MAX_SPAN = 62 * 86400


def timestamp(value):
    return value.timestamp() if value else None


class MaintenanceManagerProPlusAPI(octoprint.plugin.BlueprintPlugin):
    @staticmethod
    def countersPayload(values):
        """Raw counters for the UI: seconds, millimetres and a Unix timestamp.

        The browser formats them, so units and date follow the viewer's settings.
        """
        return {
            "trackingStarted": timestamp(values["trackingStarted"]),
            **MaintenanceManagerProPlusAPI.counterFields(values),
        }

    @staticmethod
    def counterFields(values):
        """The raw counters of a snapshot, a job or a trip."""
        return {
            "printTime": values["printTime"],
            "axisX": values["axisX"],
            "axisY": values["axisY"],
            "axisZ": values["axisZ"],
            "extrusion": list(values["extrusion"]),
            "toolChanges": list(values.get("toolChanges") or []),
            "filamentChanges": values.get("filamentChanges") or 0,
            "heaterTime": dict(values["heaterTime"]),
            "fanTime": dict(values.get("fanTime") or {}),
            "motorTravel": dict(values.get("motorTravel") or {}),
        }

    @classmethod
    def tripsPayload(cls, trips):
        """The job (None before the first print) and the trips, by key."""
        if trips is None:
            return None
        payload = {}
        for key, state in trips.items():
            if state is None:
                payload[key] = None
                continue
            entry = {
                "startedAt": timestamp(state["startedAt"]),
                "counters": cls.counterFields(state["counters"]),
            }
            if key == JOB:
                entry["endedAt"] = timestamp(state["endedAt"])
                entry["running"] = state["running"]
            payload[key] = entry
        return payload

    @staticmethod
    def taskPayload(task):
        """A task for the UI, with its due state when it has one; dates as Unix timestamps."""
        payload = {
            "id": task["id"],
            "name": task["name"],
            "counter": task["counter"],
            "interval": task["interval"],
            "intervalDays": task["intervalDays"],
            "since": timestamp(task["since"]),
            "durationMinutes": task["durationMinutes"],
            "notes": task["notes"],
            "recurring": task["recurring"],
            "completed": timestamp(task["completed"]),
            "alerts": task["alerts"],
            # When the task last became due soon or due; browsers that missed it catch up.
            "alertedAt": timestamp(task["alertedAt"]),
        }
        if "state" in task:
            payload["state"] = task["state"]
        return payload

    @staticmethod
    def alertPayload(alert):
        """A task that became due soon or due, for the browsers."""
        return {
            "id": alert["id"],
            "name": alert["name"],
            "status": alert["status"],
            "previous": alert["previous"],
            "alertedAt": timestamp(alert["alertedAt"]),
        }

    @staticmethod
    def logPayload(entry):
        return {
            "id": entry["id"],
            "taskId": entry["taskId"],
            "taskName": entry["taskName"],
            "doneAt": timestamp(entry["doneAt"]),
            "note": entry["note"],
            "counter": entry["counter"],
            "counterUsed": entry["counterUsed"],
            "secondsUsed": entry["secondsUsed"],
            "recurring": entry["recurring"],
        }

    def tasksPayload(self, states):
        return [self.taskPayload(task) for task in states]

    @classmethod
    def scheduleTaskPayload(cls, task):
        """An open task with when it falls due and the average use of its counter."""
        return {
            **cls.taskPayload(task),
            "forecast": task["forecast"],
            "rate": task["rate"],
        }

    def _canManage(self):
        return Permissions.PLUGIN_MAINTENANCEMANAGERPROPLUS_MANAGE.can()

    def _requireManage(self):
        if not self._canManage():
            flask.abort(403)

    @staticmethod
    def _errors(messages, status=400):
        return flask.make_response(flask.jsonify({"errors": messages}), status)

    def _tasksResponse(self, status=200, **extra):
        # Every change goes to the other browsers as well.
        states = self.taskService.changedStates(force=True)
        self.push_tasks(states, immediate=True)
        body = {"tasks": self.tasksPayload(states), **extra}
        return flask.make_response(flask.jsonify(body), status)

    # ~~ MQTT

    @octoprint.plugin.BlueprintPlugin.route("/mqtt/status", methods=["GET"])
    def getMqttStatus(self):
        # Shown in the settings dialog, which needs the settings permission.
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        mqttService = getattr(self, "mqttService", None)
        status = mqttService.statusInfo() if mqttService is not None else None
        return flask.jsonify(
            {
                "status": status,
                "instancePlaceholder": self.instanceName(),
            }
        )

    # ~~ counters

    @octoprint.plugin.BlueprintPlugin.route("/counters", methods=["GET"])
    def getCounters(self):
        trackingService = getattr(self, "trackingService", None)
        counters = None
        trips = None
        if trackingService is not None:
            values, states = trackingService.getCountersAndTrips()
            counters = self.countersPayload(values)
            trips = self.tripsPayload(states)
        return flask.jsonify(
            {
                "counters": counters,
                "trips": trips,
                "active": self.activeCounters(),
                "fans": self.fanInfo(),
            }
        )

    # ~~ printer setup

    def _printerSetupResponse(self):
        taskService = getattr(self, "taskService", None)
        usage = taskService.counterUsage() if taskService is not None else {}
        return flask.jsonify(self.setupService.payload(usage))

    @octoprint.plugin.BlueprintPlugin.route("/printersetup", methods=["GET"])
    def getPrinterSetup(self):
        # Shown in the settings dialog, which needs the settings permission.
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if getattr(self, "setupService", None) is None:
            return self._errors(["The printer setup is not ready yet"], 503)
        return self._printerSetupResponse()

    @octoprint.plugin.BlueprintPlugin.route("/printersetup/detect", methods=["POST"])
    def detectPrinterSetup(self):
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if getattr(self, "setupService", None) is None:
            return self._errors(["The printer setup is not ready yet"], 503)
        try:
            self.setupService.detect()
        except Exception:
            self._logger.exception("Detecting the printer setup failed")
            return self._errors(["Detecting the printer setup failed"], 500)
        return self._printerSetupResponse()

    @octoprint.plugin.BlueprintPlugin.route("/trips/<key>/reset", methods=["POST"])
    def resetTrip(self, key):
        # The other browsers get the new trip with the next push.
        self._requireManage()
        if key not in TRIPS:
            return self._errors(["No such trip counter"], 404)
        try:
            trips = self.trackingService.resetTrip(key)
        except CountersReadOnly:
            return self._errors(
                [
                    "The stored counters could not be read, so nothing is reset until OctoPrint restarts"
                ],
                409,
            )
        except Exception:
            self._logger.exception("Resetting trip %s failed", key)
            return self._errors(["The trip counter could not be saved"], 500)
        return flask.jsonify({"trips": self.tripsPayload(trips)})

    # ~~ maintenance tasks

    @octoprint.plugin.BlueprintPlugin.route("/tasks", methods=["GET"])
    def getTasks(self):
        return flask.jsonify(
            {
                "tasks": self.tasksPayload(self.taskService.states()),
                "availableCounters": self.taskService.availableCounters(),
                "canManage": self._canManage(),
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/tasks", methods=["POST"])
    def createTask(self):
        self._requireManage()
        try:
            task = self.taskService.create(flask.request.get_json(silent=True))
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse(201, id=task["id"])

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>", methods=["PUT"])
    def updateTask(self, taskId):
        self._requireManage()
        try:
            self.taskService.update(taskId, flask.request.get_json(silent=True))
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>", methods=["DELETE"])
    def deleteTask(self, taskId):
        self._requireManage()
        try:
            self.taskService.delete(taskId)
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/tasks/<int:taskId>/done", methods=["POST"])
    def markTaskDone(self, taskId):
        self._requireManage()
        try:
            self.taskService.markDone(
                taskId, flask.request.get_json(silent=True), self.countersPayload
            )
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        except TaskCompleted:
            return self._errors(["This one-time task is already completed"])
        except TaskValidationError as error:
            return self._errors(error.messages)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route(
        "/tasks/<int:taskId>/repeat", methods=["POST"]
    )
    def repeatTask(self, taskId):
        self._requireManage()
        try:
            self.taskService.repeat(taskId)
        except TaskNotFound:
            return self._errors(["No such task"], 404)
        return self._tasksResponse()

    @octoprint.plugin.BlueprintPlugin.route("/schedule", methods=["GET"])
    def getSchedule(self):
        start = flask.request.args.get("start", type=float)
        end = flask.request.args.get("end", type=float)
        if (
            start is None
            or end is None
            or not math.isfinite(start)
            or not math.isfinite(end)
            or start <= 0
            or not 0 < end - start <= SCHEDULE_MAX_SPAN
        ):
            return self._errors(
                [
                    "start and end must be Unix timestamps, end after start and at most 62 days later"
                ]
            )
        schedule = self.taskService.schedule(start, end)
        return flask.jsonify(
            {
                "now": schedule["now"],
                "done": [self.logPayload(entry) for entry in schedule["done"]],
                "tasks": [self.scheduleTaskPayload(task) for task in schedule["tasks"]],
            }
        )

    @octoprint.plugin.BlueprintPlugin.route("/log", methods=["GET"])
    def getLog(self):
        limit = flask.request.args.get("limit", LOG_LIMIT_DEFAULT, type=int)
        limit = max(1, min(LOG_LIMIT_MAX, limit))
        entries = self.taskService.log(limit)
        return flask.jsonify({"log": [self.logPayload(entry) for entry in entries]})
