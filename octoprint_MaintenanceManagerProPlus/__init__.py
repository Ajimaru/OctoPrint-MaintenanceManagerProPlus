# coding=utf-8
from __future__ import absolute_import

import logging
import socket
import time

import octoprint.plugin
from flask_babel import gettext
from octoprint.access import ADMIN_GROUP
from octoprint.events import Events
from octoprint.util.version import get_octoprint_version_string, is_octoprint_compatible

from octoprint_MaintenanceManagerProPlus.api.MaintenanceManagerProPlusAPI import MaintenanceManagerProPlusAPI
from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services.TaskService import TaskService
from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
    TemperatureListener,
)
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService
from octoprint_MaintenanceManagerProPlus.utils.heatertime import profileHeaters
from octoprint_MaintenanceManagerProPlus.utils.trips import JOB, TRIPS


def isoDate(value):
    return value.isoformat(timespec="seconds") if value else None


class MaintenanceManagerProPlusPlugin(
    MaintenanceManagerProPlusAPI,
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.ShutdownPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.EventHandlerPlugin,
):
    def is_template_autoescaped(self):
        return True

    def __init__(self):
        self.mqtt_publish = lambda *args, **kwargs: None
        self.mqtt_helper = None  # Initialize the attribute
        # Logs a failing publish once instead of on every retry.
        self._mqttFailing = False

    def initialize(self):
        self.databaseManager = DatabaseManager(
            self.get_plugin_data_folder(), self._resolveInstanceName(), self._logger
        )
        self.databaseManager.initialize()
        self.trackingService = TrackingService(self)
        self.trackingService.initialize(self.databaseManager, self._logger)
        self.taskService = TaskService(
            self.databaseManager, self.trackingService, self._logger
        )
        self.taskService.initialize()
        self.temperatureListener = TemperatureListener(
            self.trackingService, self._profileHeaters
        )

    def _profileHeaters(self):
        return profileHeaters(self._printer_profile_manager.get_current_or_default())

    def _resolveInstanceName(self):
        """Names this OctoPrint instance in the database; derived once, then kept.

        A name derived anew on every start would change with the hostname and orphan
        the stored counters.
        """
        instanceName = self._settings.get(["instanceName"])
        if instanceName:
            return instanceName

        instanceName = self._settings.global_get(["appearance", "name"]) or socket.gethostname()
        self._settings.set(["instanceName"], instanceName)
        self._settings.save()
        self._logger.info("Instance name for the counter database: %s", instanceName)
        return instanceName

    def on_after_startup(self):
        self._logger.info(
            "************************************ MaintenanceManagerProPlus starting ************************************"
        )
        self._logger.info(
            "MaintenanceManagerProPlus topic: %s" % self._settings.get(["mqttTopic"])
        )

        self.mqtt_helper = self._plugin_manager.get_helpers("mqtt", "mqtt_publish")
        self._applyPublishInterval()
        # Temperature updates come from every connector, unlike the G-code hooks.
        self._printer.register_callback(self.temperatureListener)

    def on_shutdown(self):
        self._printer.unregister_callback(self.temperatureListener)
        # Keeps the time of a running print and stops the storage timer.
        self.trackingService.shutdown()
        self.databaseManager.close()

    @staticmethod
    def mqttCounters(values):
        """The counter fields of an MQTT message: seconds and millimetres."""
        return {
            "total_print_time": values["printTime"],
            "axis_movement": {
                "x": values["axisX"],
                "y": values["axisY"],
                "z": values["axisZ"],
                "e": sum(values["extrusion"]),
            },
            # Seconds with a target temperature set, by OctoPrint heater name.
            "heater_on_time": dict(values["heaterTime"]),
        }

    @classmethod
    def mqttTrips(cls, trips):
        """The job (None before the first print) and the trips for an MQTT message."""
        job = trips.get(JOB)
        payload = {
            "job": None
            if job is None
            else {
                "started": isoDate(job["startedAt"]),
                "ended": isoDate(job["endedAt"]),
                "running": job["running"],
                **cls.mqttCounters(job["counters"]),
            }
        }
        for key in TRIPS:
            trip = trips[key]
            payload["trip_" + key] = {
                "since": isoDate(trip["startedAt"]),
                **cls.mqttCounters(trip["counters"]),
            }
        return payload

    def update_maintenance_stats(self, values, trips=None):
        """Publishes the counters via OctoPrint-MQTT; returns False when nothing was sent."""
        if not self.mqtt_helper:
            return False

        topic = self._settings.get(["mqttTopic"])
        payload = {
            "tracking_started_datetime": isoDate(values["trackingStarted"]),
            **self.mqttCounters(values),
            **(self.mqttTrips(trips) if trips is not None else {}),
            "_timestamp": time.time(),
        }
        try:
            # Without queueing a disconnected broker returns False and the
            # caller retries, so an outage never piles up messages.
            result = self.mqtt_helper["mqtt_publish"](
                topic,
                payload,
                retained=self._settings.get_boolean(["mqttRetain"]),
                allow_queueing=False,
            )
        except Exception as e:
            if not self._mqttFailing:
                self._logger.warning("Failed to publish to MQTT: %s", e)
            self._mqttFailing = True
            return False

        self._mqttFailing = False
        if result is False:
            self._logger.debug("MQTT broker not connected, publishing later")
            return False
        self._logger.debug("Maintenance data published to MQTT.")
        return True

    def push_counters(self, values, trips=None):
        """Sends the counters, the job and the trips to the browser clients."""
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {"counters": self.countersPayload(values), "trips": self.tripsPayload(trips)},
        )

    def push_tasks(self, states):
        """Sends the task states to the browser clients."""
        self._plugin_manager.send_plugin_message(
            self._identifier, {"tasks": self.tasksPayload(states)}
        )

    def push_changed_tasks(self, values):
        """Sends new alerts and pushes the task states if they changed.

        Runs on every timer tick: the day intervals move on with the time, not
        only with the counters. Alerts come first, so the push has their time.
        """
        taskService = getattr(self, "taskService", None)
        if taskService is None:
            return
        alerts = taskService.checkAlerts(values)
        if alerts and self._settings.get_boolean(["alerts"]):
            self.send_alerts(alerts)
        states = taskService.changedStates(values)
        if states is not None:
            self.push_tasks(states)

    def send_alerts(self, alerts):
        """Tells the browsers and MQTT that tasks became due soon or due."""
        self._plugin_manager.send_plugin_message(
            self._identifier, {"alerts": [self.alertPayload(alert) for alert in alerts]}
        )
        for alert in alerts:
            self.publish_alert(alert)

    def publish_alert(self, alert):
        """Publishes one alert via OctoPrint-MQTT; returns False when nothing was sent."""
        if not self.mqtt_helper:
            return False
        topic = self._settings.get(["mqttTopic"]) + "/alert"
        payload = {
            "id": alert["id"],
            "name": alert["name"],
            "status": alert["status"],
            "previous": alert["previous"],
            "progress": alert["progress"],
            "counter": alert["counter"],
            "_timestamp": time.time(),
        }
        try:
            # An event, so not retained; queued, so a broker outage doesn't lose it.
            result = self.mqtt_helper["mqtt_publish"](
                topic, payload, retained=False, allow_queueing=True
            )
        except Exception as e:
            self._logger.warning("Failed to publish the alert to MQTT: %s", e)
            return False
        return result is not False

    def warn_at_print_start(self):
        """Tells the browsers that a print started while tasks are due.

        Covers starts from the printer's display, another UI or the API; a start
        from OctoPrint's UI has asked already (onBeforePrintStart).
        """
        if not self._settings.get_boolean(["printStartWarning"]):
            return
        taskService = getattr(self, "taskService", None)
        if taskService is None:
            return
        due = taskService.dueTasks()
        if not due:
            return
        self._plugin_manager.send_plugin_message(
            self._identifier,
            {
                "printStartWarning": {
                    "tasks": [{"id": task["id"], "name": task["name"]} for task in due]
                }
            },
        )

    def on_event(self, event, payload):
        if event == Events.PRINT_STARTED:
            self.trackingService.startTracking()
            self.warn_at_print_start()
            return
        if event == Events.PRINT_PAUSED:
            self.trackingService.pauseTracking()
            return
        if event == Events.PRINT_RESUMED:
            self.trackingService.resumeTracking()
            return
        if (
            event == Events.PRINT_DONE
            or event == Events.PRINT_FAILED
            or event == Events.PRINT_CANCELLED
        ):
            self.trackingService.stopTracking()
            return

    # eval g-code (comm.sending_thread)
    def sentGCodeHook(
        self, comm_instance, phase, cmd, cmd_type, gcode, *args, **kwargs
    ):
        self.trackingService.processGCodeLine(cmd)  # cmd = M110 N0, gcode = M110

    ##~~ Permissions hook
    def get_additional_permissions(self, *args, **kwargs):
        return [
            {
                "key": "MANAGE",
                "name": "Manage maintenance",
                "description": gettext(
                    "Allows to add, change, delete and complete maintenance tasks "
                    "and to reset the trip counters"
                ),
                "default_groups": [ADMIN_GROUP],
                "roles": ["manage"],
            }
        ]

    ##~~ SettingsPlugin mixin
    def get_settings_defaults(self):
        return dict(
            installed_version=self._plugin_version,
            mqttTopic="octoPrint/plugin/MaintenanceManagerProPlus",
            mqttInterval=60,
            mqttRetain=True,
            # The navbar menu and the tab replace the popup; it stays as an option.
            showPopup=False,
            # "dhms" = 1d 04h 05m 09s, "hms" = 28:05:09
            timeFormat="dhms",
            # First day of the week in the schedule: "locale" follows OctoPrint's
            # language, else "monday" or "sunday".
            weekStart="locale",
            # Browser notice and MQTT message when a task becomes due soon or due.
            alerts=False,
            # Asks before a print starts while tasks are due.
            printStartWarning=False,
            # Filled on first start, see _resolveInstanceName().
            instanceName="",
        )

    def on_settings_save(self, data):
        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        self._applyPublishInterval()

    def _applyPublishInterval(self):
        interval = self._settings.get_int(["mqttInterval"])
        if interval is None:
            interval = TrackingService.PUBLISH_INTERVAL
        self.trackingService.publishInterval = max(1, interval)

    ## ~~ TemplatePlugin mixin
    def get_template_configs(self):
        return [
            dict(type="navbar", custom_bindings=True, classes=["dropdown"]),
            dict(type="tab", name=gettext("Maintenance"), custom_bindings=True),
            dict(type="settings", custom_bindings=False),
        ]

    ##~~ AssetPlugin mixin
    def get_assets(self):
        return {
            "js": [
                "js/MaintenanceManagerProPlus-format.js",
                "js/MaintenanceManagerProPlus-APIClient.js",
                "js/MaintenanceManagerProPlus.js",
            ],
            "css": ["css/MaintenanceManagerProPlus.css"],
        }

    ##~~ Softwareupdate hook
    def get_update_information(self):
        # Define the configuration for your plugin to use with the Software Update
        # Plugin here. See https://docs.octoprint.org/en/master/bundledplugins/softwareupdate.html
        # for details.
        return dict(
            MaintenanceManagerProPlus=dict(
                displayName="MaintenanceManagerProPlus",
                displayVersion=self._plugin_version,
                # version check: github repository
                type="github_release",
                user="Ajimaru",
                repo="OctoPrint-MaintenanceManagerProPlus",
                current=self._plugin_version,
                # Release channels. All releases are tagged on master; the pre-release
                # channel needs its own key, a channel equal to the stable one counts as stable.
                stable_branch=dict(
                    name="Only Release", branch="master", commitish=["master"]
                ),
                prerelease_branches=[
                    dict(
                        name="Release & Pre-Release",
                        branch="prerelease",
                        commitish=["master"],
                    ),
                ],
                # update method: pip
                pip="https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases/download/{target_version}/master.zip",
            )
        )


# If you want your plugin to be registered within OctoPrint under a different name than what you defined in setup.py
# ("OctoPrint-PluginSkeleton"), you may define that here. Same goes for the other metadata derived from setup.py that
# can be overwritten via __plugin_xyz__ control properties. See the documentation for that.
__plugin_name__ = "MaintenanceManagerProPlus"

__plugin_pythoncompat__ = ">=3.11,<3.15"

# OctoPrint only gates the Python version on its own. __plugin_check__ runs before the
# plugin is loaded and refuses the load on OctoPrint 1.x; ">=2.0.0" also accepts the
# 2.0.0 release candidates.
OCTOPRINT_COMPAT = ">=2.0.0"


def __plugin_check__():
    if is_octoprint_compatible(OCTOPRINT_COMPAT):
        return True

    logging.getLogger("octoprint.plugins.MaintenanceManagerProPlus").error(
        "MaintenanceManagerProPlus requires OctoPrint %s, but this is OctoPrint %s. "
        "The plugin will not be loaded. Please update OctoPrint.",
        OCTOPRINT_COMPAT,
        get_octoprint_version_string(),
    )
    return False


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = MaintenanceManagerProPlusPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information,
        "octoprint.comm.protocol.gcode.sent": __plugin_implementation__.sentGCodeHook,
        "octoprint.access.permissions": __plugin_implementation__.get_additional_permissions,
    }
