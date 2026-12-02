"""MQTT for MaintenanceManagerProPlus: counters, task states, alerts, discovery."""

import collections
import logging
import threading
import time

from octoprint_MaintenanceManagerProPlus.utils import fantime, hadiscovery, mqttpayloads
from octoprint_MaintenanceManagerProPlus.utils.mqttcore import (
    DEFAULT_PREFIX,
    Identity,
    MqttCore,
    cleanTopic,
    coerceInt,
    lwtTopic,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import HEATER_PREFIX

DEFAULT_TOPIC = "octoprint/plugin/MaintenanceManagerProPlus"
# Topics of plugin versions before 1.0.0.dev18; their retained values are cleared.
LEGACY_TOPICS = (
    "octoPrint/plugin/MaintenanceManagerProPlus",
    "octoPrint/plugin/MaintenanceManagerProPlus/alert",
)
# Alerts sent while the broker is offline wait at most this long, this many.
ALERT_RETRY_LIMIT = 20
ALERT_RETRY_AGE = 24 * 3600.0


class MqttService:
    def __init__(self, plugin, logger=None, clock=time.monotonic, **coreOptions):
        self._plugin = plugin
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock
        self.core = MqttCore(
            self._logger, stateTopics=hadiscovery.stateTopics, clock=clock, **coreOptions
        )
        # Guards the task states and the alerts waiting for the broker.
        self._lock = threading.Lock()
        self._states = None
        self._tasksImmediate = False
        self._tasksDirty = False
        self._lastTasksSignature = None
        self._lastTasksAt = None
        self._pendingAlerts = collections.deque(maxlen=ALERT_RETRY_LIMIT)

    # ~~ settings

    def _setting(self, key):
        return self._plugin._settings.get([key])

    def _boolean(self, key):
        return bool(self._plugin._settings.get_boolean([key]))

    def identity(self):
        return Identity(
            hadiscovery.NODE,
            cleanTopic(self._setting("mqttTopicBase"), DEFAULT_TOPIC),
            self._setting("mqttInstanceName") or self._plugin.instanceName(),
            append=self._boolean("mqttAppendInstance"),
            prefix=self._setting("mqttDiscoveryPrefix") or DEFAULT_PREFIX,
            discovery=self._boolean("mqttDiscoveryEnabled"),
        )

    def _qos(self):
        return coerceInt(self._setting("mqttQos"), 0, 0, 2)

    def start(self, pluginManager, legacyTopics=()):
        self.core.start(
            pluginManager,
            self.identity(),
            self._boolean("mqttEnabled"),
            qos=self._qos(),
            retain=self._boolean("mqttRetain"),
            lwt=lwtTopic(self._plugin._settings.global_get),
            legacyTopics=tuple(LEGACY_TOPICS) + tuple(legacyTopics),
        )

    def reconfigure(self):
        self.core.reconfigure(
            self.identity(),
            self._boolean("mqttEnabled"),
            qos=self._qos(),
            retain=self._boolean("mqttRetain"),
        )
        with self._lock:
            self._tasksImmediate = True

    def statusInfo(self):
        return self.core.statusInfo()

    def shutdown(self):
        self.core.shutdown()

    # ~~ messages

    def publishCounters(self, values, trips=None):
        """True when sent or nothing is to be sent; False to try again later."""
        if not self.core.enabled or not self.core.available:
            return True
        identity = self.core.identity
        return self.core.publish(
            identity.topic,
            mqttpayloads.countersMessage(values, trips, self._activeCounters()),
        )

    def _activeCounters(self):
        active = getattr(self._plugin, "activeCounters", None)
        return active() if active is not None else None

    def noteTasks(self, states, immediate=False):
        """Takes the latest task states; the next tick publishes them."""
        with self._lock:
            self._states = list(states)
            self._tasksDirty = True
            if immediate:
                self._tasksImmediate = True

    def publishAlert(self, alert):
        """Sends an alert; one the broker can't take now waits for the next tick."""
        if not self.core.enabled:
            return False
        message = mqttpayloads.alertMessage(alert)
        with self._lock:
            waiting = bool(self._pendingAlerts)
            if not waiting and self._sendAlert(message):
                return True
            self._pendingAlerts.append((self._clock(), message))
        return False

    def _sendAlert(self, message):
        return self.core.publish(
            hadiscovery.alertTopic(self.core.identity), message, retained=False
        )

    # ~~ timer

    def tick(self):
        """Runs on the counter timer; True when the counters must be republished."""
        with self._lock:
            states = self._states
        tracking = self._plugin.trackingService
        active = self._activeCounters()
        if active is None:
            counters = tracking.getCounters()
            heaters = sorted((counters.get("heaterTime") or {}).keys())
            fans = [(name, name) for name in sorted(counters.get("fanTime") or {})]
        else:
            heaters = sorted(
                key[len(HEATER_PREFIX) :]
                for key in active
                if key.startswith(HEATER_PREFIX)
            )
            fans = self._countedFans()
        tasks = [(task["id"], task["name"]) for task in (states or [])]
        identity = self.core.identity
        desired = None
        if identity is not None:
            desired = hadiscovery.buildConfigs(
                identity,
                heaters,
                tasks,
                self._boolean("alerts"),
                self._plugin._plugin_version,
                active,
                fans,
            )
        reliable = states is not None and not tracking.readOnly
        republish = self.core.tick(desired, reliable)
        if republish:
            with self._lock:
                self._tasksImmediate = True
        self._publishTasks()
        self._retryAlerts()
        return republish

    def _countedFans(self):
        """(id, name) of every counted fan, as named in Home Assistant."""
        setupService = getattr(self._plugin, "setupService", None)
        if setupService is None:
            return []
        try:
            fans = setupService.countedFans()
            toolCount = fantime.fanToolCount(setupService.fans())
        except Exception:
            self._logger.exception("Could not read the counted fans")
            return []
        return [(fan["id"], fantime.fanLabel(fan, toolCount)) for fan in fans]

    def _publishTasks(self):
        with self._lock:
            states = self._states
            if states is None or not self.core.enabled:
                return
            signature = mqttpayloads.tasksSignature(states)
            now = self._clock()
            interval = self._plugin.trackingService.publishInterval
            due = self._tasksImmediate or signature != self._lastTasksSignature
            if not due and self._tasksDirty:
                due = self._lastTasksAt is None or now - self._lastTasksAt >= interval
            if not due:
                return
        try:
            forecasts = self._plugin.taskService.forecasts(states)
        except Exception:
            self._logger.exception("Working out when the tasks fall due failed")
            forecasts = {}
        message = mqttpayloads.tasksMessage(states, forecasts)
        if not self.core.publish(hadiscovery.tasksTopic(self.core.identity), message):
            return
        with self._lock:
            if self._states is states:
                self._tasksDirty = False
            self._tasksImmediate = False
            self._lastTasksSignature = signature
            self._lastTasksAt = now

    def _retryAlerts(self):
        with self._lock:
            now = self._clock()
            while self._pendingAlerts:
                queued, message = self._pendingAlerts[0]
                if now - queued > ALERT_RETRY_AGE or not self.core.enabled:
                    self._pendingAlerts.popleft()
                    continue
                if not self._sendAlert(message):
                    return
                self._pendingAlerts.popleft()
