"""Tests for the plugin class and its module-level control properties."""

import logging
import os
import re
from datetime import datetime
from unittest import mock

import flask
import octoprint.plugin

import octoprint_MaintenanceManagerProPlus as plugin_module
from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55, 789217),
    "printTime": 3600,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "heaterTime": {"bed": 5400, "tool0": 4000},
}


class FakeSettings:
    """The subset of OctoPrint's PluginSettings the plugin uses."""

    def __init__(self, **values):
        self.values = values
        self.globals = {}
        self.saved = False

    def get(self, path):
        return self.values.get(path[0])

    def global_get(self, path):
        return self.globals.get(tuple(path))

    def set(self, path, value):
        self.values[path[0]] = value

    def save(self):
        self.saved = True

    def get_int(self, path):
        try:
            return int(self.values.get(path[0]))
        except (TypeError, ValueError):
            return None

    def get_boolean(self, path):
        return bool(self.values.get(path[0]))


def make_plugin(helper=None, **settings):
    plugin = MaintenanceManagerProPlusPlugin()
    defaults = {"mqttTopic": "maintenance", "mqttInterval": 60, "mqttRetain": True}
    plugin._settings = FakeSettings(**{**defaults, **settings})
    plugin._logger = logging.getLogger("test.mmpp")
    plugin.mqtt_helper = {"mqtt_publish": helper} if helper else None
    return plugin


def test_shutdown_saves_the_counters_and_closes_the_database():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin.trackingService = mock.Mock()
    plugin.databaseManager = mock.Mock()
    plugin.temperatureListener = mock.Mock()
    plugin._printer = mock.Mock()

    assert isinstance(plugin, octoprint.plugin.ShutdownPlugin)
    plugin.on_shutdown()

    plugin._printer.unregister_callback.assert_called_once_with(
        plugin.temperatureListener
    )
    plugin.trackingService.shutdown.assert_called_once_with()
    plugin.databaseManager.close.assert_called_once_with()


def test_startup_registers_the_temperature_listener():
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.temperatureListener = mock.Mock()
    plugin._printer = mock.Mock()
    plugin._plugin_manager = mock.Mock()

    plugin.on_after_startup()

    plugin._printer.register_callback.assert_called_once_with(
        plugin.temperatureListener
    )


def test_the_listener_is_a_printer_callback_and_forwards_temperatures():
    from octoprint.printer import PrinterCallback

    from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
        TemperatureListener,
    )

    service = mock.Mock()
    listener = TemperatureListener(service)
    data = {"time": 1, "bed": {"actual": 60.0, "target": 60.0}}
    listener.on_printer_add_temperature(data)

    assert isinstance(listener, PrinterCallback)
    service.processTemperatures.assert_called_once_with(data)


def test_the_listener_passes_on_only_the_heaters_of_the_profile():
    from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
        TemperatureListener,
    )

    service = mock.Mock()
    listener = TemperatureListener(service, lambda: {"tool0", "bed"})
    listener.on_printer_add_temperature(
        {
            "time": 1,
            "tool0": {"actual": 200.0, "target": 200.0},
            "bed": {"actual": 60.0, "target": 60.0},
            "chamber": {"actual": None, "target": None},
        }
    )

    service.processTemperatures.assert_called_once_with(
        {
            "tool0": {"actual": 200.0, "target": 200.0},
            "bed": {"actual": 60.0, "target": 60.0},
        }
    )


def test_the_plugin_takes_the_heaters_from_the_current_profile():
    plugin = make_plugin()
    plugin._printer_profile_manager = mock.Mock()
    plugin._printer_profile_manager.get_current_or_default.return_value = {
        "extruder": {"count": 2, "sharedNozzle": False},
        "heatedBed": True,
        "heatedChamber": False,
    }

    assert plugin._profileHeaters() == {"tool0", "tool1", "bed"}


def test_instance_name_is_derived_once_and_then_kept():
    plugin = make_plugin(instanceName="")
    plugin._settings.globals = {("appearance", "name"): "K9"}
    assert plugin._resolveInstanceName() == "K9"
    assert plugin._settings.values["instanceName"] == "K9"
    assert plugin._settings.saved

    plugin._settings.globals = {("appearance", "name"): "Renamed"}
    assert plugin._resolveInstanceName() == "K9"


def test_instance_name_falls_back_to_the_hostname(monkeypatch):
    monkeypatch.setattr(plugin_module.socket, "gethostname", lambda: "octopi")
    plugin = make_plugin(instanceName="")

    assert plugin._resolveInstanceName() == "octopi"


def test_plugin_check_accepts_octoprint_2():
    assert plugin_module.__plugin_check__() is True


def test_plugin_check_refuses_octoprint_1(monkeypatch, caplog):
    monkeypatch.setattr(plugin_module, "is_octoprint_compatible", lambda spec: False)
    monkeypatch.setattr(plugin_module, "get_octoprint_version_string", lambda: "1.11.8")

    with caplog.at_level(logging.ERROR):
        assert plugin_module.__plugin_check__() is False

    assert "requires OctoPrint >=2.0.0, but this is OctoPrint 1.11.8" in caplog.text


# ~~ MQTT


def test_payload_has_an_iso_date_and_a_plain_extrusion_value():
    helper = mock.Mock(return_value=True)
    assert make_plugin(helper).update_maintenance_stats(VALUES) is True

    (topic, payload), kwargs = helper.call_args
    assert topic == "maintenance"
    assert payload["tracking_started_datetime"] == "2026-11-28T16:21:55"
    assert payload["total_print_time"] == 3600
    assert payload["axis_movement"] == {"x": 1110.0, "y": 670.0, "z": 12.4, "e": 152.3}
    assert payload["heater_on_time"] == {"bed": 5400, "tool0": 4000}
    assert kwargs == {"retained": True, "allow_queueing": False}


def test_retain_follows_the_setting():
    helper = mock.Mock(return_value=True)
    make_plugin(helper, mqttRetain=False).update_maintenance_stats(VALUES)

    assert helper.call_args.kwargs["retained"] is False


def test_nothing_is_sent_without_mqtt_or_broker():
    assert make_plugin().update_maintenance_stats(VALUES) is False
    offline = make_plugin(mock.Mock(return_value=False))
    assert offline.update_maintenance_stats(VALUES) is False


def test_successful_publish_logs_at_debug_only(caplog):
    with caplog.at_level(logging.DEBUG, logger="test.mmpp"):
        make_plugin(mock.Mock(return_value=True)).update_maintenance_stats(VALUES)

    assert [record.levelname for record in caplog.records] == ["DEBUG"]


def test_a_failing_publish_is_logged_once(caplog):
    plugin = make_plugin(mock.Mock(side_effect=RuntimeError("boom")))
    with caplog.at_level(logging.DEBUG, logger="test.mmpp"):
        assert plugin.update_maintenance_stats(VALUES) is False
        assert plugin.update_maintenance_stats(VALUES) is False

    assert [record.levelname for record in caplog.records] == ["WARNING"]


def test_saving_the_settings_applies_the_publish_interval(monkeypatch):
    monkeypatch.setattr(
        octoprint.plugin.SettingsPlugin, "on_settings_save", lambda self, data: None
    )
    plugin = make_plugin(mqttInterval="15")
    plugin.trackingService = mock.Mock()
    plugin.on_settings_save({})
    assert plugin.trackingService.publishInterval == 15

    plugin._settings.values["mqttInterval"] = "0"
    plugin.on_settings_save({})
    assert plugin.trackingService.publishInterval == 1


def test_every_template_config_has_a_template_file():
    plugin = MaintenanceManagerProPlusPlugin()
    templates = os.path.join(os.path.dirname(plugin_module.__file__), "templates")
    for config in plugin.get_template_configs():
        name = "MaintenanceManagerProPlus_{}.jinja2".format(config["type"])
        assert os.path.isfile(os.path.join(templates, name)), name


# ~~ UI


def test_navbar_is_a_dropdown_and_the_tab_has_a_name():
    configs = {c["type"]: c for c in MaintenanceManagerProPlusPlugin().get_template_configs()}

    assert configs["navbar"]["classes"] == ["dropdown"]
    assert configs["navbar"]["custom_bindings"] is True
    assert configs["tab"]["name"] == "Maintenance"
    assert configs["tab"]["custom_bindings"] is True


def test_every_asset_exists():
    base = os.path.join(os.path.dirname(plugin_module.__file__), "static")
    for files in MaintenanceManagerProPlusPlugin().get_assets().values():
        for name in files:
            assert os.path.isfile(os.path.join(base, name)), name


def test_the_popup_is_off_by_default():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "test"
    defaults = plugin.get_settings_defaults()

    assert defaults["showPopup"] is False
    assert defaults["timeFormat"] == "dhms"


def test_counters_payload_has_raw_values_and_a_unix_timestamp():
    payload = MaintenanceManagerProPlusPlugin.countersPayload(VALUES)

    assert payload == {
        "trackingStarted": VALUES["trackingStarted"].timestamp(),
        "printTime": 3600,
        "axisX": 1110.0,
        "axisY": 670.0,
        "axisZ": 12.4,
        "extrusion": [152.3],
        "heaterTime": {"bed": 5400, "tool0": 4000},
    }


def test_counters_payload_without_a_start_date():
    payload = MaintenanceManagerProPlusPlugin.countersPayload({**VALUES, "trackingStarted": None})

    assert payload["trackingStarted"] is None


def test_push_sends_the_payload_as_plugin_message():
    plugin = make_plugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()

    plugin.push_counters(VALUES)

    plugin._plugin_manager.send_plugin_message.assert_called_once_with(
        "MaintenanceManagerProPlus",
        {"counters": MaintenanceManagerProPlusPlugin.countersPayload(VALUES)},
    )


def test_counters_api_returns_the_raw_payload():
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.trackingService.getCounters.return_value = VALUES

    with flask.Flask(__name__).app_context():
        response = plugin.getCounters()

    assert response.get_json() == {
        "counters": MaintenanceManagerProPlusPlugin.countersPayload(VALUES)
    }


def test_counters_api_before_initialisation():
    plugin = make_plugin()

    with flask.Flask(__name__).app_context():
        response = plugin.getCounters()

    assert response.get_json() == {"counters": None}


def test_the_plugin_name_has_no_suffix():
    # Shown in the settings dialog, the plugin manager and the update list.
    assert plugin_module.__plugin_name__ == "MaintenanceManagerProPlus"
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "test"
    info = plugin.get_update_information()
    assert info["MaintenanceManagerProPlus"]["displayName"] == "MaintenanceManagerProPlus"


def test_every_settings_tab_has_its_pane():
    path = os.path.join(
        os.path.dirname(plugin_module.__file__),
        "templates",
        "MaintenanceManagerProPlus_settings.jinja2",
    )
    with open(path, encoding="utf-8") as f:
        template = f.read()

    links = re.findall(r'href="#(mmpp_settings_tab_\w+)" data-toggle="tab"', template)
    panes = re.findall(r'class="tab-pane[^"]*" id="(mmpp_settings_tab_\w+)"', template)
    assert links == ["mmpp_settings_tab_display", "mmpp_settings_tab_mqtt"]
    assert panes == links
