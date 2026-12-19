"""MQTT for MaintenanceManagerProPlus: counters, task states, alerts, discovery."""

import collections
import logging
import threading
import time

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils import fantime, hadiscovery, mqttpayloads
from octoprint_MaintenanceManagerProPlus.utils.mqttcore import (
    DEFAULT_PREFIX,
    Identity,
    MqttCore,
    cleanTopic,
    coerceInt,
    lwtTopic,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import FILTER_PREFIX, HEATER_PREFIX

DEFAULT_TOPIC = "octoprint/plugin/MaintenanceManagerProPlus"
# Topics of plugin versions before 1.0.0.dev18; their retained values are cleared.
LEGACY_TOPICS = (
    "octoPrint/plugin/MaintenanceManagerProPlus",
    "octoPrint/plugin/MaintenanceManagerProPlus/alert",
)
# Alerts sent while the broker is offline wait at most this long, this many.
ALERT_RETRY_LIMIT = 20
ALERT_RETRY_AGE = 24 * 3600.0
# Switch commands waiting for the next tick, at most.
COMMAND_LIMIT = 50
COMMAND_ON = "ON"
COMMAND_OFF = "OFF"


class MqttService:
    """Publish the plugin's counters and state via OctoPrint-MQTT."""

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
        # Commands from Home Assistant: (topic, payload), taken on the next tick.
        self._commands = collections.deque(maxlen=COMMAND_LIMIT)
        self._subscribe = None
        # Never unsubscribed: OctoPrint-MQTT shares one broker subscription per topic.
        self._commandTopics = set()

    # ~~ settings

    def _setting(self, key):
        return self._plugin._settings.get([key])

    def _boolean(self, key):
        return bool(self._plugin._settings.get_boolean([key]))

    def identity(self):
        """Return the MQTT identity (topics, instance name) built from the settings."""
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
        """Start publishing with the current settings.

        Args:
            pluginManager: OctoPrint's plugin manager, to find OctoPrint-MQTT.
            legacyTopics: Topics of older versions to clear.
        """
        self.core.start(
            pluginManager,
            self.identity(),
            self._boolean("mqttEnabled"),
            qos=self._qos(),
            retain=self._boolean("mqttRetain"),
            lwt=lwtTopic(self._plugin._settings.global_get),
            legacyTopics=tuple(LEGACY_TOPICS) + tuple(legacyTopics),
        )
        try:
            helpers = pluginManager.get_helpers("mqtt", "mqtt_subscribe") or {}
        except Exception as error:
            self._logger.debug("Could not query the MQTT plugin helpers: %s", error)
            helpers = {}
        self._subscribe = helpers.get("mqtt_subscribe")
        self._ensureCommandSubscription()

    def reconfigure(self):
        """Apply changed MQTT settings."""
        self.core.reconfigure(
            self.identity(),
            self._boolean("mqttEnabled"),
            qos=self._qos(),
            retain=self._boolean("mqttRetain"),
        )
        with self._lock:
            self._tasksImmediate = True

    def statusInfo(self):
        """Return the MQTT connection status for the settings dialog."""
        return self.core.statusInfo()

    def shutdown(self):
        """Stop publishing and send the offline status."""
        self.core.shutdown()

    # ~~ messages

    def publishCounters(self, values, trips=None):
        """True when sent or nothing is to be sent; False to try again later."""
        if not self.core.enabled or not self.core.available:
            return True
        identity = self.core.identity
        return self.core.publish(
            identity.topic,
            mqttpayloads.countersMessage(
                values,
                trips,
                self._activeCounters(),
                self._filterInfo(),
                self._maintenanceMode(),
                self._partInfo(values),
            ),
        )

    def _partInfo(self, values):
        partInfo = getattr(self._plugin, "partMqttInfo", None)
        if partInfo is None:
            return []
        try:
            return partInfo(values)
        except Exception:
            self._logger.exception("Could not read the tracked parts")
            return []

    def _maintenanceMode(self):
        active = getattr(self._plugin, "maintenanceModeActive", None)
        return active() if active is not None else None

    def _filterInfo(self):
        filterInfo = getattr(self._plugin, "filterInfo", None)
        if filterInfo is None:
            return []
        try:
            return filterInfo()
        except Exception:
            self._logger.exception("Could not read the air filters")
            return []

    # ~~ commands

    def _ensureCommandSubscription(self):
        # Called on the timer thread and from start(); OctoPrint-MQTT keeps the topic.
        identity = self.core.identity
        if self._subscribe is None or identity is None:
            return
        for topic in (
            hadiscovery.filterCommandWildcard(identity),
            hadiscovery.maintenanceCommandTopic(identity),
        ):
            if topic in self._commandTopics:
                continue
            try:
                self._subscribe(topic, self._onCommand)
            except Exception as error:
                self._logger.warning("Subscribing to %s failed: %s", topic, error)
                continue
            self._commandTopics.add(topic)

    def _onCommand(self, topic, payload, *args, **kwargs):
        # OctoPrint-MQTT's network thread: queue only. A retained command is stale.
        if kwargs.get("retained"):
            return
        self._commands.append((topic, payload))

    def _handleCommands(self):
        identity = self.core.identity
        while self._commands:
            topic, payload = self._commands.popleft()
            if identity is None or not self.core.enabled:
                continue
            maintenance = topic == hadiscovery.maintenanceCommandTopic(identity)
            filterId = hadiscovery.filterCommandId(identity, topic)
            if filterId is None and not maintenance:
                continue
            if isinstance(payload, bytes):
                payload = payload.decode("utf-8", "replace")
            command = str(payload or "").strip().upper()
            if command not in (COMMAND_ON, COMMAND_OFF):
                self._logger.info(
                    "Ignored the command %r for %s",
                    command,
                    "the maintenance mode" if maintenance else "air filter " + filterId,
                )
                continue
            if maintenance:
                setMode = getattr(self._plugin, "set_maintenance_mode", None)
                if setMode is not None:
                    setMode(command == COMMAND_ON)
                continue
            setManual = getattr(self._plugin, "set_filter_manual", None)
            if setManual is not None:
                setManual(filterId, command == COMMAND_ON)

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
        # A switch changed here goes out with this tick's counters.
        self._handleCommands()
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
                self._countedFilters(active),
                [(entry[0], entry[1], entry[2]) for entry in self._partInfo(None)],
            )
        # A failed part load must not clear the part sensors.
        partsLoaded = getattr(self._plugin, "partsLoaded", None)
        reliable = (
            states is not None
            and not tracking.readOnly
            and (partsLoaded is None or bool(partsLoaded()))
        )
        republish = self.core.tick(desired, reliable)
        # The identity may have moved with this tick.
        self._ensureCommandSubscription()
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

    def _countedFilters(self, active):
        """(id, name, manual) of every counted air filter, as named in Home Assistant."""
        return [
            (entry["id"], entry["name"], entry.get("manual") is not None)
            for entry in self._filterInfo()
            if active is None or FILTER_PREFIX + str(entry["id"]) in active
        ]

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
        except DatabaseUnavailable as error:
            # The database manager has logged its state; the due dates come back with it.
            self._logger.debug("No due dates for the tasks: %s", error)
            forecasts = {}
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
