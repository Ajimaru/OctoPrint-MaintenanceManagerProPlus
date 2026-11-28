"""Tests for the plugin class itself."""

from unittest import mock

import octoprint.plugin

from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin


def test_shutdown_saves_the_counters():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin.trackingService = mock.Mock()

    assert isinstance(plugin, octoprint.plugin.ShutdownPlugin)
    plugin.on_shutdown()

    plugin.trackingService.shutdown.assert_called_once_with()
