# coding=utf-8
from __future__ import absolute_import

import logging
import time

import octoprint.plugin
from octoprint.events import Events
from octoprint.util.version import get_octoprint_version_string, is_octoprint_compatible

from octoprint_MaintenanceManagerProPlus.api.MaintenanceManagerProPlusAPI import MaintenanceManagerProPlusAPI
from octoprint_MaintenanceManagerProPlus.services.MaintenanceService import MaintenanceService
from octoprint_MaintenanceManagerProPlus.services.TrackingService import TrackingService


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

    def initialize(self):
        self.maintenanceService = MaintenanceService()
        self.trackingService = TrackingService(self)
        self.trackingService.initialize(self.get_plugin_data_folder(), self._logger)

    def on_after_startup(self):
        self._logger.info(
            "************************************ MaintenanceManagerProPlus starting ************************************"
        )
        self._logger.info(
            "MaintenanceManagerProPlus topic: %s" % self._settings.get(["mqttTopic"])
        )

        self.mqtt_helper = self._plugin_manager.get_helpers("mqtt", "mqtt_publish")
        self.tracking_service = TrackingService(self)

    def on_shutdown(self):
        # Keeps the time of a running print and stops the storage timer.
        self.trackingService.shutdown()

    def update_maintenance_stats(
        self,
        total_time,
        x_movement,
        y_movement,
        z_movement,
        e_movement,
        trackingStartedDateTime,
    ):
        # Your existing MQTT publishing logic here
        if self.mqtt_helper:
            topic = self._settings.get(["mqttTopic"])
            payload = {
                "tracking_started_datetime": trackingStartedDateTime.strftime(
                    "%B %d, %Y at %H:%M"
                ),
                "total_print_time": total_time,
                "axis_movement": {
                    "x": x_movement,
                    "y": y_movement,
                    "z": z_movement,
                    "e": e_movement,
                },
                "_timestamp": time.time(),
            }
            try:
                self.mqtt_helper["mqtt_publish"](topic, payload, allow_queueing=True)
                self._logger.info("Maintenance data published to MQTT.")
            except Exception as e:
                self._logger.error(f"Failed to publish to MQTT: {e}")

    def on_event(self, event, payload):
        if event == Events.PRINT_STARTED:
            self.trackingService.startTracking()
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
        # self.maintenanceService.analyseGCode(gcode, cmd) # cmd = M110 N0, gcode = M110
        self.trackingService.processGCodeLine(cmd)  # cmd = M110 N0, gcode = M110

        return

    ##~~ SettingsPlugin mixin
    def get_settings_defaults(self):
        return dict(
            installed_version=self._plugin_version,
            mqttTopic="octoPrint/plugin/MaintenanceManagerProPlus",  
        )

    ## ~~ TemplatePlugin mixin
    def get_template_configs(self):
        return [
            dict(type="navbar", custom_bindings=False),
            dict(type="settings", custom_bindings=False),
        ]

    ##~~ AssetPlugin mixin
    def get_assets(self):
        # Define your plugin's asset files to automatically include in the
        # core UI here.
        return {
            "js": ["js/MaintenanceManagerProPlus.js", "js/MaintenanceManagerProPlus-APIClient.js"],
            "css": ["css/MaintenanceManagerProPlus.css"],
            "less": ["less/MaintenanceManagerProPlus.less"],
        }

    ##~~ Softwareupdate hook
    def get_update_information(self):
        # Define the configuration for your plugin to use with the Software Update
        # Plugin here. See https://docs.octoprint.org/en/master/bundledplugins/softwareupdate.html
        # for details.
        return dict(
            MaintenanceManagerProPlus=dict(
                displayName="MaintenanceManagerProPlus Plugin",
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

    # def on_settings_save(self, data):
    #     old_mqttTopic = self._settings.get(["mqttTopic"])

    #     octoprint.plugin.SettingsPlugin.on_settings_save(self, data)

    #     new_mqttTopic = self._settings.get(["mqttTopic"])

    #     self._logger.info("MaintenanceManagerProPlus settings saved.")


# If you want your plugin to be registered within OctoPrint under a different name than what you defined in setup.py
# ("OctoPrint-PluginSkeleton"), you may define that here. Same goes for the other metadata derived from setup.py that
# can be overwritten via __plugin_xyz__ control properties. See the documentation for that.
__plugin_name__ = "MaintenanceManagerProPlus Plugin"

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
    }
