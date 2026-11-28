"""Tests for the plugin class and its module-level control properties."""

import importlib
import logging
import os
from datetime import datetime
from unittest import mock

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

    assert isinstance(plugin, octoprint.plugin.ShutdownPlugin)
    plugin.on_shutdown()

    plugin.trackingService.shutdown.assert_called_once_with()
    plugin.databaseManager.close.assert_called_once_with()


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


def test_string_utils_import_prints_nothing(capsys):
    from octoprint_MaintenanceManagerProPlus.utils import StringUtils

    importlib.reload(StringUtils)
    assert capsys.readouterr().out == ""


def test_an_unknown_date_type_is_logged_not_printed(capsys, caplog):
    from octoprint_MaintenanceManagerProPlus.utils import StringUtils

    with caplog.at_level(logging.WARNING):
        assert StringUtils.formatDateTime("2026-11-28") == ""
    assert capsys.readouterr().out == ""
    assert [record.levelname for record in caplog.records] == ["WARNING"]
