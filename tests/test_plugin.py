"""Tests for the plugin class and its module-level control properties."""

import logging
from unittest import mock

import octoprint.plugin

import octoprint_MaintenanceManagerProPlus as plugin_module
from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin


def test_shutdown_saves_the_counters():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin.trackingService = mock.Mock()

    assert isinstance(plugin, octoprint.plugin.ShutdownPlugin)
    plugin.on_shutdown()

    plugin.trackingService.shutdown.assert_called_once_with()


def test_plugin_check_accepts_octoprint_2():
    assert plugin_module.__plugin_check__() is True


def test_plugin_check_refuses_octoprint_1(monkeypatch, caplog):
    monkeypatch.setattr(plugin_module, "is_octoprint_compatible", lambda spec: False)
    monkeypatch.setattr(plugin_module, "get_octoprint_version_string", lambda: "1.11.8")

    with caplog.at_level(logging.ERROR):
        assert plugin_module.__plugin_check__() is False

    assert "requires OctoPrint >=2.0.0, but this is OctoPrint 1.11.8" in caplog.text
