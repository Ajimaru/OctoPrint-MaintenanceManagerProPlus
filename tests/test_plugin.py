"""Tests for the plugin class and its module-level control properties."""

import logging
import os
import re
import time
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import flask
import octoprint.plugin
import pytest
from octoprint.events import Events
from octoprint.settings import Settings

import octoprint_MaintenanceManagerProPlus as plugin_module
from octoprint_MaintenanceManagerProPlus import MaintenanceManagerProPlusPlugin
from octoprint_MaintenanceManagerProPlus.utils.csvdata import columnLists

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55, 789217),
    "printTime": 3600,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "toolChanges": [0],
    "filamentChanges": 0,
    "heaterTime": {"bed": 5400, "tool0": 4000},
    "fanTime": {"fan0": 3000},
    "motorTravel": {"a": 1780.0, "b": 440.0},
}

JOB_COUNTERS = {
    "printTime": 600,
    "powerOnTime": 0,
    "axisX": 110.0,
    "axisY": 70.0,
    "axisZ": 2.4,
    "extrusion": [52.3],
    "toolChanges": [0],
    "filamentChanges": 0,
    "prints": 1,
    "heaterTime": {"bed": 700, "tool0": 650},
    "fanTime": {"fan0": 500},
    "motorTravel": {"a": 180.0, "b": 40.0},
    "filterTime": {},
}
TRIPS = {
    "job": {
        "startedAt": datetime(2026, 11, 29, 14, 2, 0),
        "endedAt": datetime(2026, 11, 29, 14, 12, 0),
        "running": False,
        "counters": JOB_COUNTERS,
    },
    "a": {"startedAt": datetime(2026, 11, 29, 9, 0, 0), "counters": JOB_COUNTERS},
    "b": {"startedAt": VALUES["trackingStarted"], "counters": VALUES},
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

    def global_get_boolean(self, path):
        return bool(self.global_get(path))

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

    def remove(self, path):
        self.values.pop(path[0], None)


def make_plugin(**settings):
    plugin = MaintenanceManagerProPlusPlugin()
    defaults = {"mqttTopicBase": "maintenance", "mqttInterval": 60, "mqttRetain": True}
    plugin._settings = FakeSettings(**{**defaults, **settings})
    plugin._logger = logging.getLogger("test.mmpp")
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

    plugin._printer.register_callback.assert_called_once_with(plugin.temperatureListener)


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

    assert plugin._countedHeaters() == {"tool0", "tool1", "bed"}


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


def test_counters_go_to_the_mqtt_service():
    plugin = make_plugin()
    plugin.mqttService = mock.Mock()
    plugin.mqttService.publishCounters.return_value = False

    assert plugin.update_maintenance_stats(VALUES, TRIPS) is False
    plugin.mqttService.publishCounters.assert_called_once_with(VALUES, TRIPS)


def test_without_the_mqtt_service_nothing_waits_to_be_sent():
    assert make_plugin().update_maintenance_stats(VALUES) is True
    assert make_plugin().mqtt_tick() is False


def test_the_mqtt_tick_is_passed_on():
    plugin = make_plugin()
    plugin.mqttService = mock.Mock()
    plugin.mqttService.tick.return_value = True

    assert plugin.mqtt_tick() is True


def test_the_mqtt_instance_name_is_filled_once_and_the_old_topic_dropped():
    plugin = make_plugin(mqttInstanceName="", mqttTopic="my/topic")
    plugin._instanceName = "K9"

    assert plugin._prepareMqttSettings() == ["my/topic", "my/topic/alert"]
    assert plugin._settings.values["mqttInstanceName"] == "K9"
    assert "mqttTopic" not in plugin._settings.values
    assert plugin._settings.saved

    plugin._settings.saved = False
    plugin._settings.values["mqttInstanceName"] = "Box"
    assert plugin._prepareMqttSettings() == []
    assert plugin._settings.values["mqttInstanceName"] == "Box"
    assert not plugin._settings.saved


def test_mqtt_settings_defaults():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "1.0.0"
    defaults = plugin.get_settings_defaults()

    assert defaults["mqttEnabled"] is False
    assert defaults["mqttTopicBase"] == "octoprint/plugin/MaintenanceManagerProPlus"
    assert defaults["mqttAppendInstance"] is True
    assert defaults["mqttQos"] == 0
    assert defaults["mqttRetain"] is True
    assert defaults["mqttInterval"] == 60
    assert defaults["mqttDiscoveryEnabled"] is False
    assert defaults["mqttDiscoveryPrefix"] == "homeassistant"
    assert "mqttTopic" not in defaults


def test_the_plugin_shuts_down_before_octoprint_mqtt_disconnects():
    plugin = MaintenanceManagerProPlusPlugin()
    assert plugin.get_sorting_key("ShutdownPlugin.on_shutdown") == 1
    assert plugin.get_sorting_key("StartupPlugin.on_startup") is None


def test_shutdown_marks_mqtt_offline_after_the_last_counters():
    plugin = MaintenanceManagerProPlusPlugin()
    calls = mock.Mock()
    plugin.trackingService = calls.tracking
    plugin.mqttService = calls.mqtt
    plugin.databaseManager = calls.database
    plugin.temperatureListener = mock.Mock()
    plugin._printer = mock.Mock()

    plugin.on_shutdown()

    assert [name for name, _, _ in calls.mock_calls] == [
        "tracking.shutdown",
        "mqtt.shutdown",
        "database.close",
    ]


def test_saving_the_settings_moves_the_mqtt_topics(monkeypatch):
    monkeypatch.setattr(
        octoprint.plugin.SettingsPlugin, "on_settings_save", lambda self, data: None
    )
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.mqttService = mock.Mock()

    plugin.on_settings_save({})

    plugin.mqttService.reconfigure.assert_called_once_with()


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
    configs = {
        c["type"]: c for c in MaintenanceManagerProPlusPlugin().get_template_configs()
    }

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


def test_display_units_are_automatic_by_default():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "test"
    defaults = plugin.get_settings_defaults()

    assert defaults["distanceUnit"] == "auto"
    assert defaults["extrusionUnit"] == "auto"
    assert defaults["timeUnit"] == "dhms"
    assert "timeFormat" not in defaults


@pytest.mark.parametrize("old", ["dhms", "hms"])
def test_the_old_time_format_becomes_the_time_unit(old):
    plugin = make_plugin(timeFormat=old)

    plugin._migrateTimeFormat()

    assert plugin._settings.values["timeUnit"] == old
    assert "timeFormat" not in plugin._settings.values
    assert plugin._settings.saved


def test_an_unknown_old_time_format_is_only_dropped():
    plugin = make_plugin(timeFormat="weird")

    plugin._migrateTimeFormat()

    assert "timeUnit" not in plugin._settings.values
    assert "timeFormat" not in plugin._settings.values


def test_without_an_old_time_format_nothing_is_saved():
    plugin = make_plugin()

    plugin._migrateTimeFormat()

    assert not plugin._settings.saved


def test_counters_payload_has_raw_values_and_a_unix_timestamp():
    payload = MaintenanceManagerProPlusPlugin.countersPayload(VALUES)

    assert payload == {
        "trackingStarted": VALUES["trackingStarted"].timestamp(),
        "printTime": 3600,
        "powerOnTime": 0,
        "axisX": 1110.0,
        "axisY": 670.0,
        "axisZ": 12.4,
        "extrusion": [152.3],
        "toolChanges": [0],
        "filamentChanges": 0,
        "prints": 0,
        "heaterTime": {"bed": 5400, "tool0": 4000},
        "fanTime": {"fan0": 3000},
        "motorTravel": {"a": 1780.0, "b": 440.0},
        "filterTime": {},
    }


def test_the_printer_counts_as_connected_while_it_is_operational():
    plugin = make_plugin()
    plugin._printer = mock.Mock()
    plugin._printer.is_operational.return_value = True
    assert plugin.printer_connected() is True
    plugin._printer.is_operational.return_value = False
    assert plugin.printer_connected() is False
    plugin._printer = None
    assert plugin.printer_connected() is False


def test_counters_payload_without_a_start_date():
    payload = MaintenanceManagerProPlusPlugin.countersPayload(
        {**VALUES, "trackingStarted": None}
    )

    assert payload["trackingStarted"] is None


def test_push_sends_the_payload_as_plugin_message():
    plugin = make_plugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()

    plugin.push_counters(VALUES, TRIPS)

    plugin._plugin_manager.send_plugin_message.assert_called_once_with(
        "MaintenanceManagerProPlus",
        {
            "counters": MaintenanceManagerProPlusPlugin.countersPayload(VALUES),
            "trips": MaintenanceManagerProPlusPlugin.tripsPayload(TRIPS),
            "active": None,
            "fans": [],
            "filters": [],
            "partMetrics": {},
            "maintenanceMode": {"active": False, "since": None, "user": None},
        },
    )


def test_counters_api_returns_the_raw_payload():
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.trackingService.getCountersAndTrips.return_value = (VALUES, TRIPS)

    with flask.Flask(__name__).app_context():
        response = plugin.getCounters()

    assert response.get_json() == {
        "counters": MaintenanceManagerProPlusPlugin.countersPayload(VALUES),
        "trips": MaintenanceManagerProPlusPlugin.tripsPayload(TRIPS),
        "active": None,
        "fans": [],
        "filters": [],
        "partMetrics": {},
        "maintenanceMode": {"active": False, "since": None, "user": None},
        "database": None,
    }


def test_counters_api_before_initialisation():
    plugin = make_plugin()

    with flask.Flask(__name__).app_context():
        response = plugin.getCounters()

    assert response.get_json() == {
        "counters": None,
        "trips": None,
        "active": None,
        "fans": [],
        "filters": [],
        "partMetrics": {},
        "maintenanceMode": {"active": False, "since": None, "user": None},
        "database": None,
    }


def test_the_trips_payload_has_unix_timestamps_and_raw_values():
    payload = MaintenanceManagerProPlusPlugin.tripsPayload(TRIPS)

    assert payload["job"] == {
        "startedAt": datetime(2026, 11, 29, 14, 2, 0).timestamp(),
        "endedAt": datetime(2026, 11, 29, 14, 12, 0).timestamp(),
        "running": False,
        "counters": JOB_COUNTERS,
    }
    assert payload["a"] == {
        "startedAt": datetime(2026, 11, 29, 9, 0, 0).timestamp(),
        "counters": JOB_COUNTERS,
    }
    # A trip has neither an end nor the tracking start.
    assert set(payload["b"]) == {"startedAt", "counters"}
    assert "trackingStarted" not in payload["b"]["counters"]


def test_before_the_first_print_the_job_is_none():
    payload = MaintenanceManagerProPlusPlugin.tripsPayload({**TRIPS, "job": None})

    assert payload["job"] is None
    assert MaintenanceManagerProPlusPlugin.tripsPayload(None) is None


def make_trip_plugin(tmp_path, canManage=True):
    from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
    from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
        TrackingService,
    )

    plugin = make_plugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()
    plugin._logger = logging.getLogger("test")
    plugin._canManage = lambda: canManage
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    plugin.trackingService = TrackingService(plugin)
    with mock.patch(
        "octoprint_MaintenanceManagerProPlus.services.TrackingService.RepeatedTimer"
    ):
        plugin.trackingService.initialize(database)
    return plugin


def test_a_trip_is_reset_and_returned(tmp_path):
    plugin = make_trip_plugin(tmp_path)
    plugin.trackingService.processGCodeLine("G1 X100")

    response = call(plugin, "resetTrip", "POST", key="a")

    assert response.status_code == 200
    trips = response.get_json()["trips"]
    assert trips["a"]["counters"]["axisX"] == 0
    assert trips["b"]["counters"]["axisX"] == 100
    assert trips["job"] is None


def send(plugin, *lines, tags=frozenset({"source:file"})):
    for line in lines:
        plugin.sentGCodeHook(None, "sent", line, None, None, subcode=None, tags=tags)


def travel(plugin):
    axes = plugin.trackingService.getAxisTraveling()
    return (
        [round(axis, 3) for axis in (axes.x, axes.y, axes.z)],
        [round(mm, 3) for mm in plugin.trackingService.getExtrusionTraveling()],
    )


@pytest.mark.parametrize(
    "start, repeated",
    [
        pytest.param(["M83"], ["G1 X10 E5"], id="relative extrusion"),
        pytest.param(["G91"], ["G1 X10 Y5"], id="relative move"),
        # from its own end it is a full circle
        pytest.param(["G1 X10"], ["G3 X0 Y10 I-10 J0"], id="arc"),
        pytest.param(["G90", "M82"], ["G1 X100 E9", "G1 X0 E18"], id="two lines"),
        pytest.param(["M82"], ["G1 E100", "G92 E0"], id="reset of E"),
    ],
)
def test_lines_the_printer_asks_for_again_count_once(tmp_path, start, repeated):
    plugin = make_trip_plugin(tmp_path)
    send(plugin, *start, *repeated)
    counted = travel(plugin)

    # OctoPrint calls the hook once more, and what tells such a line is that it has no
    # tags, not even an empty set.
    send(plugin, *repeated, tags=None)

    assert travel(plugin) == counted


def test_a_line_that_is_not_from_a_file_counts(tmp_path):
    # typed into the terminal, or a move from the Control tab
    plugin = make_trip_plugin(tmp_path)

    send(plugin, "G91", "G1 X10", tags=set())
    # no word about tags is no line without tags
    plugin.sentGCodeHook(None, "sent", "G1 X5", None, None)

    assert travel(plugin) == ([15.0, 0.0, 0.0], [0.0])


@pytest.mark.parametrize(
    "isReportedFirst",
    [pytest.param(False, id="first line first"), pytest.param(True, id="event first")],
)
def test_the_first_tool_of_a_print_is_no_change(tmp_path, isReportedFirst):
    plugin = make_trip_plugin(tmp_path)
    tracking = plugin.trackingService
    tracking.setTools(2)
    send(plugin, "T0", "T1")
    assert tracking.getCounters()["toolChanges"] == [0, 1]

    # Usually OctoPrint has sent the first lines of the file by the time the event about
    # the start arrives.
    if isReportedFirst:
        tracking.startTracking("part.gcode")
    send(plugin, "M110 N0", tags={"trigger:comm.start_print"})
    send(plugin, "T0")
    if not isReportedFirst:
        tracking.startTracking("part.gcode")
    send(plugin, "T1", "T0", "T1")

    assert tracking.getCounters()["toolChanges"] == [1, 3]


def test_a_fan_follows_a_line_when_it_is_sent_first(tmp_path):
    plugin = make_trip_plugin(tmp_path)
    plugin.fanService = mock.Mock()

    send(plugin, "M106 S255", "M107")
    send(plugin, "M106 S255", "M107", tags=None)

    noted = [note.args[0] for note in plugin.fanService.noteGCode.call_args_list]
    assert noted == ["M106 S255", "M107"]


def test_resetting_a_trip_needs_the_manage_permission(tmp_path):
    plugin = make_trip_plugin(tmp_path, canManage=False)

    assert call(plugin, "resetTrip", "POST", key="a").status_code == 403


def test_the_job_and_unknown_trips_cannot_be_reset(tmp_path):
    plugin = make_trip_plugin(tmp_path)

    for key in ("job", "c", "A"):
        response = call(plugin, "resetTrip", "POST", key=key)
        assert response.status_code == 404
        assert response.get_json() == {"errors": ["No such trip counter"]}


def test_no_trip_is_reset_while_the_counters_are_unreadable(tmp_path):
    plugin = make_trip_plugin(tmp_path)
    plugin.trackingService._readOnly = True

    response = call(plugin, "resetTrip", "POST", key="b")

    assert response.status_code == 409


def test_a_failing_trip_write_is_reported(tmp_path, monkeypatch, caplog):
    plugin = make_trip_plugin(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(plugin.trackingService.database, "saveTrip", fail)

    response = call(plugin, "resetTrip", "POST", key="a")

    assert response.status_code == 500
    assert "Resetting trip a failed" in caplog.text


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

    links = re.findall(r'href="#(mmpp_settings_tab_\w+)"\s+data-toggle="tab"', template)
    panes = re.findall(r'class="tab-pane[^"]*" id="(mmpp_settings_tab_\w+)"', template)
    assert links == [
        "mmpp_settings_tab_setup",
        "mmpp_settings_tab_display",
        "mmpp_settings_tab_alerts",
        "mmpp_settings_tab_mqtt",
        "mmpp_settings_tab_transfer",
        "mmpp_settings_tab_database",
        "mmpp_settings_tab_info",
    ]
    assert panes == links


def render_settings():
    import jinja2

    folder = os.path.join(os.path.dirname(plugin_module.__file__), "templates")
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(folder),
        autoescape=True,
        extensions=["jinja2.ext.i18n"],
    )
    # New-style gettext formats every text, as OctoPrint's does.
    env.install_null_translations(newstyle=True)
    env.globals["url_for"] = lambda endpoint, filename: f"/{endpoint}/{filename}"
    return env.get_template("MaintenanceManagerProPlus_settings.jinja2").render(
        plugin_MaintenanceManagerProPlus_csvColumns=columnLists()
    )


def test_the_mqtt_pane_includes_the_shared_tab():
    html = render_settings()
    pane = html.split('id="mmpp_settings_tab_mqtt"', 1)[1]

    assert 'data-bind="with: mqtt"' in pane
    assert 'id="mmpp_mqtt"' in pane
    assert "#mmpp_mqtt .mqtt-status" in pane
    assert "The counters, the task states and the alerts." in pane
    assert "one sensor per task and an alert event." in pane
    for binding in (
        "checked: enabled",
        "value: base",
        "checked: append",
        "value: instance",
        "value: qos",
        "checked: retain",
        "value: interval",
        "checked: discovery",
        "value: prefix",
        "foreach: topics",
        "click: refresh",
        "text: deviceName",
    ):
        assert binding in pane, binding


def test_the_shared_core_names_no_plugin():
    # The same file lives in sibling plugins, so it must not name this one.
    folder = os.path.dirname(plugin_module.__file__)
    with open(os.path.join(folder, "utils", "mqttcore.py"), encoding="utf-8") as f:
        core = f.read()
    assert "Keep this file identical in" in core
    assert "MaintenanceManagerProPlus" not in core.split('"""', 2)[2]


def test_the_task_bars_keep_their_state_colours_under_ui_themes():
    # Themes paint ".progress .bar" with four classes; these rules must outrank that.
    path = os.path.join(
        os.path.dirname(plugin_module.__file__),
        "static",
        "css",
        "MaintenanceManagerProPlus.css",
    )
    with open(path, encoding="utf-8") as f:
        css = f.read()
    for state in ("success", "warning", "danger"):
        selector = ".mmpp-task-part div.progress.progress-%s > div.bar {" % state
        assert selector in css
        rule = css.split(selector, 1)[1].split("}", 1)[0]
        assert "background-color" in rule and "background-image" in rule


def test_template_texts_have_no_bare_percent_sign():
    # Jinja's gettext formats every text, so a lone % breaks the whole template.
    folder = os.path.join(os.path.dirname(plugin_module.__file__), "templates")
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            texts = re.findall(r"_\((['\"])(.*?)\1\)", f.read())
        for _quote, text in texts:
            assert re.search(r"%(?!%|\(\w+\)[sd])", text.replace("%%", "")) is None, (
                name,
                text,
            )


def test_the_maintenance_tab_has_six_sub_tabs():
    path = os.path.join(
        os.path.dirname(plugin_module.__file__),
        "templates",
        "MaintenanceManagerProPlus_tab.jinja2",
    )
    with open(path, encoding="utf-8") as f:
        template = f.read()

    links = re.findall(r'href="#(mmpp_tab_\w+)" data-toggle="tab"', template)
    panes = re.findall(r'class="tab-pane[^"]*" id="(mmpp_tab_\w+)"', template)
    assert links == [
        "mmpp_tab_counters",
        "mmpp_tab_schedule",
        "mmpp_tab_tasks",
        "mmpp_tab_parts",
        "mmpp_tab_guides",
        "mmpp_tab_history",
    ]
    assert panes == links
    assert 'class="tab-pane active" id="mmpp_tab_counters"' in template


# ~~ maintenance tasks


def test_the_manage_permission_defaults_to_admins():
    from octoprint.access import ADMIN_GROUP

    permissions = MaintenanceManagerProPlusPlugin().get_additional_permissions()

    assert [p["key"] for p in permissions] == ["MANAGE"]
    assert permissions[0]["default_groups"] == [ADMIN_GROUP]
    # It covers the tasks and the trip reset; the key stays, so granted rights stay too.
    assert permissions[0]["name"] == "Manage maintenance"
    assert "trip counters" in permissions[0]["description"]


def test_the_permission_hook_is_registered():
    plugin_module.__plugin_load__()
    hooks = plugin_module.__plugin_hooks__
    assert hooks["octoprint.access.permissions"].__name__ == "get_additional_permissions"


class FakeTracking:
    def __init__(self):
        self.values = dict(VALUES)

    def getCounters(self):
        return dict(self.values)

    def startTracking(self, file=None):
        return True


def make_task_plugin(tmp_path, canManage=True, mqtt=None, **settings):
    from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
    from octoprint_MaintenanceManagerProPlus.services.TaskService import TaskService

    plugin = make_plugin(**settings)
    plugin.mqttService = mqtt
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()
    plugin._canManage = lambda: canManage
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    plugin.trackingService = FakeTracking()
    plugin.taskService = TaskService(database, plugin.trackingService)
    plugin.taskService.initialize()
    return plugin


def call(plugin, handler, method="GET", json=None, query="", **kwargs):
    app = flask.Flask(__name__)
    with app.test_request_context("/" + query, method=method, json=json):
        try:
            return getattr(plugin, handler)(**kwargs)
        except Exception as error:
            # flask.abort raises an HTTPException that carries the status.
            if hasattr(error, "code"):
                return flask.Response(status=error.code)
            raise


NOZZLE = {
    "name": "Nozzle",
    "counter": "heater:tool0",
    "interval": 3600,
    "intervalDays": 30,
}


def test_tasks_not_loaded_yet_do_not_reach_mqtt(tmp_path):
    mqtt = mock.Mock()
    plugin = make_task_plugin(tmp_path, mqtt=mqtt)
    plugin.taskService.create({"name": "Nozzle", "intervalDays": 30})
    database = plugin.taskService.database
    database._status = "upgradeNeeded"
    plugin.taskService = type(plugin.taskService)(database, plugin.trackingService)
    plugin.taskService.initialize()

    plugin.push_changed_tasks(plugin.trackingService.getCounters())

    # An empty list would blank the task sensors in Home Assistant.
    mqtt.noteTasks.assert_not_called()

    database._status = "ok"
    plugin.taskService.initialize()
    plugin.push_changed_tasks(plugin.trackingService.getCounters())

    states = mqtt.noteTasks.call_args.args[0]
    assert [state["name"] for state in states] == ["Nozzle"]


def test_a_task_is_added_listed_and_pushed(tmp_path):
    plugin = make_task_plugin(tmp_path)

    response = call(plugin, "createTask", "POST", NOZZLE)

    assert response.status_code == 201
    body = response.get_json()
    assert body["id"] == 1
    assert body["tasks"][0]["name"] == "Nozzle"
    assert body["tasks"][0]["state"]["status"] == "ok"
    message = plugin._plugin_manager.send_plugin_message.call_args.args[1]
    assert message == {"tasks": body["tasks"]}

    listing = call(plugin, "getTasks").get_json()
    assert listing["tasks"] == body["tasks"]
    assert listing["canManage"] is True
    assert "heater:tool0" in listing["availableCounters"]


def test_the_task_payload_has_unix_timestamps_and_no_reference(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", {**NOZZLE, "lastDone": 1_700_000_000})

    task = call(plugin, "getTasks").get_json()["tasks"][0]

    assert task["since"] == 1_700_000_000
    assert "reference" not in task
    assert set(task) == {
        "id",
        "name",
        "counter",
        "interval",
        "intervalDays",
        "since",
        "durationMinutes",
        "notes",
        "notesDelta",
        "notesHtml",
        "parts",
        "guides",
        "recurring",
        "completed",
        "alerts",
        "alertedAt",
        "state",
    }


def test_an_invalid_task_gets_400_with_the_messages(tmp_path):
    plugin = make_task_plugin(tmp_path)

    response = call(plugin, "createTask", "POST", {"name": ""})

    assert response.status_code == 400
    assert "A name is required" in response.get_json()["errors"]
    plugin._plugin_manager.send_plugin_message.assert_not_called()


def test_a_task_is_changed_completed_and_deleted(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", NOZZLE)

    changed = call(
        plugin, "updateTask", "PUT", {**NOZZLE, "name": "Nozzle 0.6"}, taskId=1
    )
    assert changed.get_json()["tasks"][0]["name"] == "Nozzle 0.6"

    done = call(plugin, "markTaskDone", "POST", {"note": "swapped"}, taskId=1)
    assert done.status_code == 200
    log = call(plugin, "getLog", query="?limit=5").get_json()["log"]
    assert [(entry["taskName"], entry["note"]) for entry in log] == [
        ("Nozzle 0.6", "swapped")
    ]
    assert isinstance(log[0]["doneAt"], float)

    deleted = call(plugin, "deleteTask", "DELETE", taskId=1)
    assert deleted.get_json()["tasks"] == []
    assert len(call(plugin, "getLog").get_json()["log"]) == 1


def test_a_one_time_task_is_completed_and_can_be_repeated(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", {**NOZZLE, "recurring": False})

    done = call(plugin, "markTaskDone", "POST", {"note": "once"}, taskId=1).get_json()
    task = done["tasks"][0]
    assert task["recurring"] is False
    assert isinstance(task["completed"], float)
    assert task["state"] is None

    again = call(plugin, "markTaskDone", "POST", {}, taskId=1)
    assert again.status_code == 400
    assert again.get_json()["errors"] == ["This one-time task is already completed"]

    repeated = call(plugin, "repeatTask", "POST", taskId=1).get_json()["tasks"][0]
    assert repeated["completed"] is None
    assert repeated["state"]["status"] == "ok"
    log = call(plugin, "getLog").get_json()["log"]
    assert [(entry["note"], entry["recurring"]) for entry in log] == [("once", False)]


def test_formatted_notes_are_stored_sanitized(tmp_path):
    plugin = make_task_plugin(tmp_path)
    delta = '{"ops":[{"insert":"brass","attributes":{"bold":true}},{"insert":"\\n"}]}'

    task = call(
        plugin,
        "createTask",
        "POST",
        {
            **NOZZLE,
            "notes": "brass",
            "notesDelta": delta,
            "notesHtml": '<p><strong>brass</strong><img src="x" onerror="alert(1)"></p>',
        },
    ).get_json()["tasks"][0]
    call(
        plugin,
        "markTaskDone",
        "POST",
        {"note": "guide", "noteHtml": '<p><a href="javascript:alert(1)">guide</a></p>'},
        taskId=task["id"],
    )

    assert (task["notes"], task["notesDelta"], task["notesHtml"]) == (
        "brass",
        delta,
        "<p><strong>brass</strong></p>",
    )
    entry = call(plugin, "getLog").get_json()["log"][0]
    assert entry["noteHtml"] == "<p><span>guide</span></p>"


def test_the_log_payload_says_what_was_used(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", NOZZLE)
    call(plugin, "markTaskDone", "POST", {}, taskId=1)

    entry = call(plugin, "getLog").get_json()["log"][0]

    assert set(entry) == {
        "id",
        "taskId",
        "taskName",
        "doneAt",
        "note",
        "noteDelta",
        "noteHtml",
        "parts",
        "counter",
        "counterUsed",
        "secondsUsed",
        "recurring",
        "partSwap",
        "user",
    }
    assert entry["counter"] == "heater:tool0"
    assert entry["counterUsed"] == 0.0


def test_unknown_tasks_get_404(tmp_path):
    plugin = make_task_plugin(tmp_path)

    assert call(plugin, "updateTask", "PUT", NOZZLE, taskId=7).status_code == 404
    assert call(plugin, "deleteTask", "DELETE", taskId=7).status_code == 404
    assert call(plugin, "markTaskDone", "POST", {}, taskId=7).status_code == 404
    assert call(plugin, "repeatTask", "POST", taskId=7).status_code == 404


def test_changes_need_the_manage_permission(tmp_path):
    plugin = make_task_plugin(tmp_path, canManage=False)

    assert call(plugin, "createTask", "POST", NOZZLE).status_code == 403
    assert call(plugin, "updateTask", "PUT", NOZZLE, taskId=1).status_code == 403
    assert call(plugin, "deleteTask", "DELETE", taskId=1).status_code == 403
    assert call(plugin, "markTaskDone", "POST", {}, taskId=1).status_code == 403
    assert call(plugin, "repeatTask", "POST", taskId=1).status_code == 403
    listing = call(plugin, "getTasks").get_json()
    assert listing["tasks"] == []
    assert listing["canManage"] is False


def test_the_log_limit_is_kept_in_range(tmp_path):
    plugin = make_task_plugin(tmp_path)
    plugin.taskService.history = mock.Mock(
        return_value={
            "entries": [],
            "total": 0,
            "tasks": [],
            "repeatable": {},
            "counterKeys": [],
        }
    )

    call(plugin, "getLog", query="?limit=0")
    call(plugin, "getLog", query="?limit=100000")
    call(plugin, "getLog")

    calls = plugin.taskService.history.call_args_list
    assert [c.kwargs["limit"] for c in calls] == [1, 500, 100]


def done_tasks(plugin):
    """Two tasks done by two users; a one-time one is completed."""
    plugin._currentUserName = lambda: "alice"
    call(plugin, "createTask", "POST", NOZZLE)
    call(plugin, "createTask", "POST", {**NOZZLE, "name": "Belts", "recurring": False})
    call(plugin, "markTaskDone", "POST", {"note": "brass worn"}, taskId=1)
    plugin._currentUserName = lambda: "bob"
    call(plugin, "markTaskDone", "POST", {"note": "tensioned"}, taskId=2)
    call(plugin, "markTaskDone", "POST", {"note": "again"}, taskId=1)


def test_done_keeps_who_marked_it(tmp_path):
    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    body = call(plugin, "getLog").get_json()

    assert [(e["note"], e["user"]) for e in body["log"]] == [
        ("again", "bob"),
        ("tensioned", "bob"),
        ("brass worn", "alice"),
    ]


def test_done_without_a_user_keeps_none(tmp_path):
    plugin = make_task_plugin(tmp_path)
    plugin._currentUserName = lambda: None
    call(plugin, "createTask", "POST", NOZZLE)
    call(plugin, "markTaskDone", "POST", {}, taskId=1)

    assert call(plugin, "getLog").get_json()["log"][0]["user"] is None


def test_the_log_answers_a_page_with_its_filter_options(tmp_path):
    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    body = call(plugin, "getLog", query="?limit=1&offset=1").get_json()

    assert [e["note"] for e in body["log"]] == ["tensioned"]
    assert body["total"] == 3
    assert body["offset"] == 1
    assert body["tasks"] == [
        {"key": "id:2", "name": "Belts"},
        {"key": "id:1", "name": "Nozzle"},
    ]
    belts = [e for e in call(plugin, "getLog").get_json()["log"] if e["taskId"] == 2]
    assert body["repeatable"] == {"2": belts[0]["id"]}
    assert body["counterKeys"] == ["heater:tool0"]


@pytest.mark.parametrize(
    "query, expected",
    [
        ("?q=BOB", ["again", "tensioned"]),
        ("?q=brass", ["brass worn"]),
        ("?task=id:2", ["tensioned"]),
        ("?task=id:1&q=again", ["again"]),
        ("?from=1", ["again", "tensioned", "brass worn"]),
        ("?to=1000", []),
    ],
)
def test_the_log_is_filtered(tmp_path, query, expected):
    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    body = call(plugin, "getLog", query=query).get_json()

    assert [e["note"] for e in body["log"]] == expected
    assert body["total"] == len(expected)


@pytest.mark.parametrize(
    "query",
    [
        "?task=nope",
        "?task=id:x",
        "?from=abc",
        "?from=-5",
        "?from=nan",
        "?from=200&to=100",
        "?q=" + "x" * 201,
    ],
)
def test_a_bad_log_filter_is_refused(tmp_path, query):
    plugin = make_task_plugin(tmp_path)

    response = call(plugin, "getLog", query=query)

    assert response.status_code == 400
    assert "<" not in response.get_data(as_text=True)


EXPORT_TEXTS = {"title": "Wartungsverlauf", "task": "Aufgabe", "filter": "Suche: bob"}
EXPORT_COUNTERS = {
    "heater:tool0": {"label": "Hotend heater", "unit": "h", "factor": 3600}
}


def export(plugin, fmt, **extra):
    body = {"format": fmt, "texts": EXPORT_TEXTS, "counters": EXPORT_COUNTERS, **extra}
    return call(plugin, "exportLog", "POST", body)


def test_the_log_exports_as_csv_with_the_filter(tmp_path):
    import csv
    import io

    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    response = export(plugin, "csv", q="bob")

    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    disposition = response.headers["Content-Disposition"]
    assert re.match(
        r'attachment; filename="MaintenanceManagerProPlus-history-report-'
        r'\d{8}-\d{4}\.csv"$',
        disposition,
    )
    text = response.get_data().decode("utf-8")
    assert text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text[1:])))
    assert rows[0][:4] == ["Date", "Aufgabe", "One-time", "Counter"]
    assert [row[10] for row in rows[1:]] == ["again", "tensioned"]
    assert {row[9] for row in rows[1:]} == {"bob"}
    assert rows[1][3] == "Hotend heater"


def test_the_log_exports_as_xlsx(tmp_path):
    import io

    from openpyxl import load_workbook

    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    response = export(plugin, "xlsx", task="id:1")

    assert response.status_code == 200
    assert response.mimetype.endswith("spreadsheetml.sheet")
    sheet = load_workbook(io.BytesIO(response.get_data())).active
    assert sheet["A1"].value == "Wartungsverlauf"
    assert "Suche: bob" in sheet["A2"].value
    assert [cell.value for cell in sheet["K"]][4:] == ["again", "brass worn"]
    assert isinstance(sheet["A5"].value, datetime)


def test_the_log_exports_as_pdf(tmp_path):
    plugin = make_task_plugin(tmp_path)
    done_tasks(plugin)

    response = export(plugin, "pdf")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.get_data().startswith(b"%PDF")


@pytest.mark.parametrize(
    "body",
    [
        {"format": "doc"},
        {"format": "<script>"},
        {"format": "csv", "texts": {"title": 5}},
        {"format": "csv", "counters": {"x": {"label": "X", "factor": 0}}},
        {"format": "csv", "counters": {"x": {"label": "X", "factor": "big"}}},
        {"format": "csv", "task": "nope"},
        [],
    ],
)
def test_a_bad_export_request_is_refused(tmp_path, body):
    plugin = make_task_plugin(tmp_path)

    response = call(plugin, "exportLog", "POST", body)

    assert response.status_code == 400
    assert "<script>" not in response.get_data(as_text=True)


def test_task_states_are_pushed_on_a_tick_only_when_changed(tmp_path):
    plugin = make_task_plugin(tmp_path)
    plugin.push_changed_tasks(VALUES)
    plugin.push_changed_tasks(VALUES)

    assert plugin._plugin_manager.send_plugin_message.call_count == 1
    assert plugin._plugin_manager.send_plugin_message.call_args.args[1] == {"tasks": []}


def test_no_task_push_before_initialisation():
    plugin = make_plugin()
    plugin._plugin_manager = mock.Mock()

    plugin.push_changed_tasks(VALUES)

    plugin._plugin_manager.send_plugin_message.assert_not_called()


def test_the_week_starts_after_the_language_by_default():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "test"

    assert plugin.get_settings_defaults()["weekStart"] == "locale"


def test_the_schedule_has_done_entries_and_open_tasks_with_a_forecast(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", NOZZLE)
    call(plugin, "markTaskDone", "POST", {"note": "brass"}, taskId=1)
    now = time.time()

    body = call(
        plugin, "getSchedule", query="?start=%f&end=%f" % (now - 86400, now + 86400)
    ).get_json()

    assert [entry["note"] for entry in body["done"]] == ["brass"]
    task = body["tasks"][0]
    assert {"id", "name", "since", "durationMinutes", "state", "forecast", "rate"} <= set(
        task
    )
    assert set(task["forecast"]) == {
        "dueAt",
        "trigger",
        "projected",
        "dueSince",
        "daysDueAt",
        "counterDueAt",
    }
    assert isinstance(body["now"], float)


def test_the_schedule_needs_a_valid_span(tmp_path):
    plugin = make_task_plugin(tmp_path)

    for query in (
        "",
        "?start=1",
        "?start=abc&end=2",
        "?start=10&end=5",
        "?start=nan&end=5",
        "?start=0&end=5",
        "?start=1&end=%d" % (63 * 86400),
    ):
        response = call(plugin, "getSchedule", query=query)
        assert response.status_code == 400, query


# ~~ alerts


def used(plugin, seconds):
    """Lets the hotend run seconds past the nozzle task's reference (4000 s)."""
    values = {**VALUES, "heaterTime": {"bed": 5400, "tool0": 4000 + seconds}}
    plugin.trackingService.values = values
    return values


def messages(plugin):
    return [
        call.args[1] for call in plugin._plugin_manager.send_plugin_message.call_args_list
    ]


def test_alerts_and_the_print_start_warning_are_off_by_default():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "test"
    defaults = plugin.get_settings_defaults()
    assert defaults["alerts"] is False
    assert defaults["printStartWarning"] is False


def test_an_alert_goes_to_the_browsers_and_mqtt_once(tmp_path):
    mqtt = mock.Mock()
    plugin = make_task_plugin(tmp_path, mqtt=mqtt, alerts=True)
    call(plugin, "createTask", "POST", NOZZLE)
    plugin._plugin_manager.reset_mock()

    values = used(plugin, 3600)
    plugin.push_changed_tasks(values)
    plugin.push_changed_tasks(values)

    sent = messages(plugin)
    alertedAt = sent[0]["alerts"][0]["alertedAt"]
    assert sent[0] == {
        "alerts": [
            {
                "id": 1,
                "name": "Nozzle",
                "status": "due",
                "previous": "ok",
                "alertedAt": alertedAt,
            }
        ]
    }
    assert abs(alertedAt - time.time()) < 60
    # The task push follows and carries the time of the alert.
    assert sent[1]["tasks"][0]["alertedAt"] == alertedAt
    assert len(sent) == 2

    mqtt.publishAlert.assert_called_once()
    alert = mqtt.publishAlert.call_args[0][0]
    assert {
        key: alert[key] for key in ("id", "name", "status", "previous", "counter")
    } == {
        "id": 1,
        "name": "Nozzle",
        "status": "due",
        "previous": "ok",
        "counter": "heater:tool0",
    }
    assert alert["progress"] == 1.0


def test_no_alert_is_sent_while_alerts_are_off(tmp_path):
    mqtt = mock.Mock()
    plugin = make_task_plugin(tmp_path, mqtt=mqtt)
    call(plugin, "createTask", "POST", NOZZLE)
    plugin._plugin_manager.reset_mock()

    plugin.push_changed_tasks(used(plugin, 3600))

    assert [list(message) for message in messages(plugin)] == [["tasks"]]
    mqtt.publishAlert.assert_not_called()
    # Still stored, so turning alerts on brings no flood of old alerts.
    assert plugin.taskService.states()[0]["alertedStatus"] == "due"


def test_an_alert_without_mqtt_still_reaches_the_browsers(tmp_path):
    plugin = make_task_plugin(tmp_path, alerts=True)
    call(plugin, "createTask", "POST", NOZZLE)
    plugin._plugin_manager.reset_mock()

    plugin.push_changed_tasks(used(plugin, 3600))

    assert "alerts" in messages(plugin)[0]


def test_task_changes_reach_mqtt_at_once_and_ticks_later(tmp_path):
    mqtt = mock.Mock()
    plugin = make_task_plugin(tmp_path, mqtt=mqtt)

    call(plugin, "createTask", "POST", NOZZLE)
    states, immediate = mqtt.noteTasks.call_args[0]
    assert [task["name"] for task in states] == ["Nozzle"]
    assert immediate is True

    plugin.push_changed_tasks(used(plugin, 1800))
    assert mqtt.noteTasks.call_args[0][1] is False


def test_the_mqtt_status_needs_the_settings_permission(tmp_path, monkeypatch):
    from octoprint.access.permissions import Permissions

    mqtt = mock.Mock()
    mqtt.statusInfo.return_value = {"pluginInstalled": True}
    plugin = make_task_plugin(tmp_path, mqtt=mqtt)
    plugin._instanceName = "K9"

    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: False)
    assert call(plugin, "getMqttStatus").status_code == 403

    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: True)
    body = call(plugin, "getMqttStatus").get_json()
    assert body == {"status": {"pluginInstalled": True}, "instancePlaceholder": "K9"}


def test_a_print_start_with_due_tasks_warns_the_browsers(tmp_path):
    plugin = make_task_plugin(tmp_path, printStartWarning=True)
    call(plugin, "createTask", "POST", NOZZLE)
    call(plugin, "createTask", "POST", {**NOZZLE, "name": "Quiet", "alerts": False})
    used(plugin, 3600)
    plugin._plugin_manager.reset_mock()

    plugin.on_event(plugin_module.Events.PRINT_STARTED, {})

    assert messages(plugin) == [
        {"printStartWarning": {"tasks": [{"id": 1, "name": "Nozzle"}]}}
    ]


def test_no_print_start_warning_when_off_or_nothing_is_due(tmp_path):
    plugin = make_task_plugin(tmp_path)
    call(plugin, "createTask", "POST", NOZZLE)
    used(plugin, 3600)
    plugin._plugin_manager.reset_mock()
    plugin.on_event(plugin_module.Events.PRINT_STARTED, {})
    assert messages(plugin) == []

    plugin._settings.values["printStartWarning"] = True
    used(plugin, 0)
    plugin.on_event(plugin_module.Events.PRINT_STARTED, {})
    assert messages(plugin) == []


# ~~ printer setup


def test_printer_setup_settings_defaults():
    plugin = MaintenanceManagerProPlusPlugin()
    plugin._plugin_version = "1.0.0"
    defaults = plugin.get_settings_defaults()

    assert defaults["disabledCounters"] == []
    assert defaults["setupOverrides"] == {
        "kinematics": "auto",
        "filamentChanger": "auto",
        "externalChamberHeater": "auto",
        "airFilter": "auto",
        "chamberHeater": "auto",
    }


def test_a_connect_detects_the_printer_setup():
    plugin = make_plugin()
    plugin.setupService = mock.Mock()
    plugin._printer = mock.Mock(current_connection=None)

    plugin.on_event(plugin_module.Events.CONNECTED, {"connector": "serial"})
    plugin.setupService.detectSoon.assert_called_once_with()

    plugin.on_event(
        plugin_module.Events.PRINTER_PROFILE_MODIFIED, {"identifier": "_default"}
    )
    plugin.setupService.apply.assert_called_once_with()
    plugin.setupService.detectSoon.assert_called_once_with()


def test_a_changed_profile_reads_a_connected_printer_again():
    plugin = make_plugin()
    plugin.setupService = mock.Mock()
    plugin._printer = mock.Mock(current_connection=mock.Mock(connector="serial"))

    plugin.on_event(
        plugin_module.Events.PRINTER_PROFILE_MODIFIED, {"identifier": "_default"}
    )
    plugin.setupService.apply.assert_called_once_with()
    plugin.setupService.detectSoon.assert_called_once_with()


def test_startup_detects_a_printer_that_is_already_connected():
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.temperatureListener = mock.Mock()
    plugin.setupService = mock.Mock()
    plugin._printer = mock.Mock()
    plugin._plugin_manager = mock.Mock()

    plugin.on_after_startup()
    plugin.setupService.detectSoon.assert_called_once_with()

    plugin.setupService.reset_mock()
    plugin._printer.current_connection = None
    plugin.on_after_startup()
    plugin.setupService.detectSoon.assert_not_called()


def test_the_capability_report_reaches_the_printer_setup():
    plugin = make_plugin()
    plugin.capabilityReportHook(mock.Mock(), {"EEPROM": True})

    plugin.setupService = mock.Mock()
    plugin.capabilityReportHook(mock.Mock(), {"EEPROM": True})
    plugin.setupService.noteCapabilities.assert_called_once_with({"EEPROM": True})


def test_the_capability_report_hook_is_registered():
    plugin_module.__plugin_load__()
    hooks = plugin_module.__plugin_hooks__
    assert "octoprint.comm.protocol.firmware.capability_report" in hooks


def test_saving_the_settings_applies_the_printer_setup(monkeypatch):
    monkeypatch.setattr(
        octoprint.plugin.SettingsPlugin, "on_settings_save", lambda self, data: None
    )
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.setupService = mock.Mock()

    plugin.on_settings_save({"disabledCounters": ["axisZ"]})

    plugin.setupService.apply.assert_called_once_with()


def test_octoprints_g90_setting_reaches_the_tracking(tmp_path):
    # OctoPrint's real settings, as a fake would answer for any path.
    settings = Settings(basedir=str(tmp_path))
    plugin = make_plugin()
    plugin._settings = octoprint.plugin.plugin_settings(
        "MaintenanceManagerProPlus", {}, settings=settings
    )
    plugin.trackingService = mock.Mock()
    plugin._applyG90Setting()
    plugin.trackingService.setG90Extruder.assert_called_once_with(False)

    settings.setBoolean(["feature", "g90InfluencesExtruder"], True)
    plugin.on_event(Events.SETTINGS_UPDATED, {})
    plugin.trackingService.setG90Extruder.assert_called_with(True)


def test_the_counted_keys_reach_tracking_heaters_and_the_browsers():
    plugin = make_plugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()
    plugin.trackingService = mock.Mock()
    plugin.setupService = mock.Mock()
    plugin.setupService.activeCounters.return_value = ["printTime", "heater:bed"]
    plugin.setupService.countedHeaters.return_value = {"bed"}
    plugin.setupService.toolConfig.return_value = (2, False)
    plugin.setupService.countedHeads.return_value = 2
    plugin.setupService.motorModel.return_value = "corexy"
    plugin.setupService.fans.return_value = [
        {"id": "fan0", "role": "part", "tool": 0, "source": "M106 P0", "assumed": False}
    ]

    plugin.on_counters_changed(["printTime", "heater:bed"])
    plugin.trackingService.setTools.assert_called_once_with(2, False)
    plugin.trackingService.setCountedHeads.assert_called_once_with(2)
    plugin.trackingService.setMotorModel.assert_called_once_with("corexy")
    plugin.trackingService.setActiveCounters.assert_called_once_with(
        ["printTime", "heater:bed"]
    )
    assert plugin._countedHeaters() == {"bed"}

    plugin.push_counters(VALUES, TRIPS)
    message = plugin._plugin_manager.send_plugin_message.call_args[0][1]
    assert message["active"] == ["printTime", "heater:bed"]
    assert message["fans"] == [
        {"id": "fan0", "role": "part", "tool": 0, "assumed": False}
    ]


def make_setup_plugin(tmp_path):
    from octoprint_MaintenanceManagerProPlus.services.PrinterSetupService import (
        PrinterSetupService,
    )

    plugin = make_task_plugin(tmp_path)
    plugin._printer = mock.Mock()
    plugin._printer.current_connection = mock.Mock(
        connector="serial", name="Serial Connection"
    )
    plugin._printer.current_connection.name = "Serial Connection"
    plugin._printer.firmware_info = {"name": "Marlin", "data": {}}
    plugin._printer_profile_manager = mock.Mock()
    plugin._printer_profile_manager.get_current_or_default.return_value = {
        "id": "_default",
        "name": "K9",
        "model": "Easythreed K9",
        "extruder": {"count": 1, "sharedNozzle": False},
        "heatedBed": True,
        "heatedChamber": False,
    }
    plugin._plugin_manager.get_plugin_info.return_value = None
    plugin.setupService = PrinterSetupService(
        plugin, plugin.taskService.database, plugin._logger
    )
    plugin.on_counters_changed = mock.Mock()
    plugin.setupService.initialize()
    return plugin


def test_the_printer_setup_api_needs_the_settings_permission(tmp_path, monkeypatch):
    from octoprint.access.permissions import Permissions

    plugin = make_setup_plugin(tmp_path)
    call(
        plugin, "createTask", "POST", {"name": "Z", "counter": "axisZ", "interval": 1000}
    )

    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: False)
    assert call(plugin, "getPrinterSetup").status_code == 403
    assert call(plugin, "detectPrinterSetup", "POST").status_code == 403

    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: True)
    body = call(plugin, "getPrinterSetup").get_json()
    assert body["connector"] is None
    assert body["detectedAt"] is None

    body = call(plugin, "detectPrinterSetup", "POST").get_json()
    assert body["connector"] == "serial"
    assert body["firmware"] == "Marlin"
    assert [part["key"] for part in body["parts"]] == [
        "printer",
        "motion",
        "tool0",
        "bed",
        "fans",
        "airFilter",
    ]
    axisZ = body["parts"][1]["counters"][2]
    assert axisZ == {
        "key": "axisZ",
        "available": True,
        "reason": None,
        # The firmware did not say it has no SD card.
        "note": "sdUpload",
        "defaultOn": True,
        "enabled": True,
        "tasks": 1,
    }


def test_the_printer_setup_api_before_initialisation(monkeypatch):
    from octoprint.access.permissions import Permissions

    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: True)
    plugin = make_plugin()
    assert call(plugin, "getPrinterSetup").status_code == 503


# ~~ travel from the print file


def test_print_events_reach_the_job_travel_before_the_job_ends():
    plugin = make_plugin()
    calls = mock.Mock()
    plugin.trackingService = calls.tracking
    plugin.jobTravelService = calls.travel
    Events = plugin_module.Events

    plugin.on_event(Events.CONNECTED, {"connector": "bambu"})
    plugin.on_event(Events.PRINT_STARTED, {})
    plugin.on_event(Events.PRINT_DONE, {})
    plugin.on_event(Events.PRINT_FAILED, {})
    plugin.on_event(Events.PRINT_CANCELLED, {})
    plugin.on_event(Events.DISCONNECTED, {})

    names = [
        name for name, _, _ in calls.mock_calls if not name.startswith("tracking.get")
    ]
    assert names == [
        "travel.connected",
        "tracking.startTracking",
        "travel.jobStarted",
        "travel.jobDone",
        "tracking.stopTracking",
        "travel.jobStopped",
        "tracking.stopTracking",
        "travel.jobStopped",
        "tracking.stopTracking",
        "travel.jobStopped",
    ]


# ~~ uploads to a serial printer's SD card


@pytest.fixture
def gcodeFiles(monkeypatch):
    # OctoPrint's check needs the plugin manager for its file types.
    monkeypatch.setattr(
        plugin_module,
        "valid_file_type",
        lambda path, type=None: path.endswith((".gcode", ".gco")),
    )


def sdPlugin(capabilities):
    plugin = make_plugin()
    plugin.sdUploadService = mock.Mock()
    plugin.sdUploadService.wrapUpload.return_value = "wrapped"
    plugin._printer = SimpleNamespace(
        current_connection=SimpleNamespace(current_storage_capabilities=capabilities)
    )
    return plugin


def test_uploads_are_copied_while_the_card_cannot_hand_files_back(gcodeFiles):
    from octoprint.filemanager.storage.common import StorageCapabilities

    card = StorageCapabilities(write_file=True)
    plugin = sdPlugin(card)
    assert plugin.filePreprocessorHook("print.gcode", "file") == "wrapped"
    plugin.sdUploadService.wrapUpload.assert_called_once_with("print.gcode", "file")

    # Not G-code, uploads to the card switched off, or a printer that can read back.
    assert plugin.filePreprocessorHook("model.stl", "file") == "file"
    for capabilities in (
        StorageCapabilities(write_file=False),
        StorageCapabilities(write_file=True, read_file=True),
        None,
    ):
        plugin = sdPlugin(capabilities)
        assert plugin.filePreprocessorHook("print.gcode", "file") == "file"
        plugin.sdUploadService.wrapUpload.assert_not_called()


def test_a_failing_copy_leaves_the_upload_as_it_is(gcodeFiles):
    from octoprint.filemanager.storage.common import StorageCapabilities

    plugin = sdPlugin(StorageCapabilities(write_file=True))
    plugin.sdUploadService.wrapUpload.side_effect = OSError("disk full")
    assert plugin.filePreprocessorHook("print.gcode", "file") == "file"

    plugin._printer = SimpleNamespace(current_connection=None)
    assert plugin.filePreprocessorHook("print.gcode", "file") == "file"


def test_file_events_reach_the_sd_uploads():
    plugin = make_plugin()
    plugin.sdUploadService = mock.Mock()
    Events = plugin_module.Events

    plugin.on_event(Events.FILE_ADDED, {"storage": "printer", "path": "a.gco"})
    plugin.on_event(Events.FILE_REMOVED, {"storage": "printer", "path": "a.gco"})
    plugin.on_event(Events.TRANSFER_FAILED, {"local": "a.gco", "remote": "a.gco"})

    uploads = plugin.sdUploadService
    uploads.onFileAdded.assert_called_once_with("printer", "a.gco")
    uploads.onFileRemoved.assert_called_once_with("printer", "a.gco")
    uploads.onTransferFailed.assert_called_once_with("a.gco")


def test_the_file_preprocessor_hook_is_registered():
    plugin_module.__plugin_load__()
    hooks = plugin_module.__plugin_hooks__
    assert hooks["octoprint.filemanager.preprocessor"].__name__ == "filePreprocessorHook"


# ~~ air filters


class FilterTracking(FakeTracking):
    TRACKING_STATE_STOPPED = "stopped"

    def __init__(self):
        super().__init__()
        self.values["filterTime"] = {}
        self.currentTrackingState = "stopped"
        self.readOnly = False
        self.on = set()

    def addFilter(self, filterId):
        self.values["filterTime"].setdefault(filterId, 0)

    def removeFilter(self, filterId):
        self.values["filterTime"].pop(filterId, None)

    def forgetFilterBase(self, filterId):
        pass

    def processFilterStates(self, on, readings=None):
        self.on = set(on)

    def requestPush(self):
        pass

    def republish(self):
        pass


def make_filter_plugin(tmp_path, monkeypatch, canManage=True, settings=True):
    from octoprint.access.permissions import Permissions

    from octoprint_MaintenanceManagerProPlus.services.AirFilterService import (
        AirFilterService,
    )

    plugin = make_setup_plugin(tmp_path)
    plugin._canManage = lambda: canManage
    tracking = FilterTracking()
    plugin.trackingService = tracking
    plugin.taskService.trackingService = tracking
    plugin.airFilterService = AirFilterService(
        plugin, plugin.taskService.database, tracking, plugin._logger
    )
    plugin.airFilterService.initialize()
    plugin.setupService._filters = plugin.airFilterService.definitions
    monkeypatch.setattr(type(Permissions.SETTINGS), "can", lambda self: settings)
    return plugin


HEPA = {"name": "HEPA", "place": "lid", "source": "manual"}


def test_an_air_filter_is_added_with_its_replacement_task(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch)

    response = call(
        plugin,
        "createFilter",
        "POST",
        {
            **HEPA,
            "replaceAfterHours": 300,
            "alreadyRanHours": 12,
            "taskName": "Replace HEPA",
        },
    )

    assert response.status_code == 201
    body = response.get_json()
    assert body["id"] == "1"
    assert body["taskErrors"] == []
    assert body["parts"][-1]["counters"][0]["key"] == "filter:1"
    task = plugin.taskService.states()[0]
    assert task["id"] == body["taskId"]
    assert task["counter"] == "filter:1"
    assert task["interval"] == 300 * 3600.0
    assert task["state"]["counter"]["used"] == 12 * 3600.0
    # The new filter is the part the task replaces.
    assert task["parts"] == [{"name": HEPA["name"], "quantity": 1.0, "ref": ""}]
    message = plugin._plugin_manager.send_plugin_message.call_args.args[1]
    assert message["tasks"][0]["name"] == "Replace HEPA"
    assert plugin.filterInfo()[0]["manual"] is False


def test_a_replacement_task_needs_the_manage_permission(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch, canManage=False)

    refused = call(
        plugin,
        "createFilter",
        "POST",
        {**HEPA, "replaceAfterHours": 300, "taskName": "T"},
    )
    added = call(plugin, "createFilter", "POST", HEPA)

    assert refused.status_code == 403
    assert added.status_code == 201
    assert [entry["id"] for entry in plugin.filterInfo()] == ["1"]


def test_air_filters_are_set_up_with_the_settings_permission(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch, settings=False)

    assert call(plugin, "createFilter", "POST", HEPA).status_code == 403
    assert call(plugin, "updateFilter", "PUT", HEPA, filterId=1).status_code == 403
    assert call(plugin, "deleteFilter", "DELETE", filterId=1).status_code == 403


def test_an_invalid_air_filter_is_refused(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch)

    response = call(plugin, "createFilter", "POST", {"name": "", "source": "smartPlug"})

    assert response.status_code == 400
    assert "A name is required" in response.get_json()["errors"]
    assert plugin.filterInfo() == []


def test_an_air_filter_is_changed_and_deleted(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch)
    call(plugin, "createFilter", "POST", HEPA)

    changed = call(
        plugin,
        "updateFilter",
        "PUT",
        {**HEPA, "name": "Carbon", "source": "print"},
        filterId=1,
    )
    assert changed.status_code == 200
    assert plugin.filterInfo()[0]["name"] == "Carbon"
    assert plugin.filterInfo()[0]["manual"] is None
    assert call(plugin, "updateFilter", "PUT", HEPA, filterId=9).status_code == 404

    deleted = call(plugin, "deleteFilter", "DELETE", filterId=1)
    assert deleted.status_code == 200
    assert plugin.filterInfo() == []
    assert call(plugin, "deleteFilter", "DELETE", filterId=1).status_code == 404


def test_a_filter_run_by_hand_is_switched_with_the_manage_permission(
    tmp_path, monkeypatch
):
    plugin = make_filter_plugin(tmp_path, monkeypatch)
    call(plugin, "createFilter", "POST", HEPA)
    call(plugin, "createFilter", "POST", {**HEPA, "source": "print"})

    response = call(plugin, "switchFilter", "POST", {"on": True}, filterId=1)
    assert response.status_code == 200
    assert response.get_json()["filters"][0]["manual"] is True
    assert (
        call(plugin, "switchFilter", "POST", {"on": "yes"}, filterId=1).status_code == 400
    )
    assert (
        call(plugin, "switchFilter", "POST", {"on": True}, filterId=2).status_code == 400
    )
    assert (
        call(plugin, "switchFilter", "POST", {"on": True}, filterId=9).status_code == 404
    )

    plugin._canManage = lambda: False
    assert (
        call(plugin, "switchFilter", "POST", {"on": False}, filterId=1).status_code == 403
    )


def test_nothing_is_stored_while_the_counters_are_unreadable(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch)
    call(plugin, "createFilter", "POST", HEPA)
    plugin.trackingService.readOnly = True

    assert call(plugin, "createFilter", "POST", HEPA).status_code == 409
    assert (
        call(plugin, "switchFilter", "POST", {"on": True}, filterId=1).status_code == 409
    )
    assert call(plugin, "deleteFilter", "DELETE", filterId=1).status_code == 409


def test_mqtt_switches_go_through_the_air_filter_service(tmp_path, monkeypatch):
    plugin = make_filter_plugin(tmp_path, monkeypatch)
    call(plugin, "createFilter", "POST", HEPA)

    assert plugin.set_filter_manual("1", True) is True
    assert plugin.filterInfo()[0]["manual"] is True
    assert plugin.set_filter_manual("9", True) is False
    plugin.airFilterService = None
    assert plugin.set_filter_manual("1", False) is False


def test_the_temperature_listeners_get_every_update_first():
    from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
        TemperatureListener,
    )

    service = mock.Mock()
    seen = []

    def failing(data):
        raise RuntimeError("boom")

    listener = TemperatureListener(
        service, lambda: {"bed"}, (failing, seen.append), logging.getLogger("test")
    )
    data = {"bed": {"target": 60.0}, "chamber": {"target": 40.0}}
    listener.on_printer_add_temperature(data)

    assert seen == [data]
    service.processTemperatures.assert_called_once_with({"bed": {"target": 60.0}})


class ListenerClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


STEADY = {
    "bed": {"actual": 55.0, "target": 55.0, "offset": 0},
    "tool0": {"actual": 205.0, "target": 205.0, "offset": 0},
}


def make_listener(service, clock, listeners=()):
    from octoprint_MaintenanceManagerProPlus.services.TemperatureListener import (
        TemperatureListener,
    )

    return TemperatureListener(
        service, listeners=listeners, logger=logging.getLogger("test"), clock=clock
    )


def test_steady_temperatures_are_handed_on_again_after_a_while():
    service, clock, seen = mock.Mock(), ListenerClock(), []
    listener = make_listener(service, clock, (seen.append,))
    listener.on_printer_add_temperature(STEADY)

    clock.now += listener.REPEAT_AFTER - 1
    listener.repeat(lambda: STEADY)
    assert len(seen) == 1

    clock.now += 1
    listener.repeat(lambda: STEADY)
    listener.repeat(lambda: STEADY)
    assert seen == [STEADY, STEADY]
    assert service.processTemperatures.call_count == 2


def test_nothing_is_repeated_without_temperatures():
    service, clock = mock.Mock(), ListenerClock()
    listener = make_listener(service, clock)
    listener.repeat(dict)

    service.processTemperatures.assert_not_called()


def test_an_update_during_the_repeat_wins():
    service, clock = mock.Mock(), ListenerClock()
    listener = make_listener(service, clock)
    off = {"bed": {"actual": 55.0, "target": 0.0}}

    def current():
        clock.now += 0.1
        listener.on_printer_add_temperature(off)
        return STEADY

    listener.repeat(current)

    service.processTemperatures.assert_called_once_with(off)


def test_heaters_count_in_full_while_the_temperatures_hold():
    from octoprint_MaintenanceManagerProPlus.utils.heatertime import HeaterTime

    clock, heaters = ListenerClock(), HeaterTime()
    service = mock.Mock()
    service.processTemperatures.side_effect = lambda data: heaters.update(data, clock.now)
    listener = make_listener(service, clock)
    listener.on_printer_add_temperature(STEADY)
    for _ in range(3600):
        clock.now += 1
        listener.repeat(lambda: STEADY)

    assert heaters.totals() == {"bed": 3600.0, "tool0": 3600.0}


def test_the_counter_timer_repeats_temperatures_only_while_connected():
    plugin = make_plugin()
    plugin._printer = mock.Mock()
    plugin.temperatureListener = mock.Mock()
    plugin.chamberHeaterService = None
    plugin.airFilterService = mock.Mock()

    plugin._printer.is_operational.return_value = False
    plugin.filter_tick()
    plugin.temperatureListener.repeat.assert_not_called()

    plugin._printer.is_operational.return_value = True
    plugin.filter_tick()
    plugin.temperatureListener.repeat.assert_called_once_with(
        plugin._printer.get_current_temperatures
    )

    # A failure there leaves the air filters counting.
    plugin.temperatureListener.repeat.side_effect = RuntimeError("boom")
    plugin.filter_tick()
    assert plugin.airFilterService.tick.call_count == 3


def make_reporting_plugin(job):
    plugin = make_plugin()
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._event_bus = mock.Mock()
    plugin.trackingService = mock.Mock()
    plugin.trackingService.stopTracking.side_effect = [job, None]
    plugin.taskService = mock.Mock()
    plugin.taskService.openStateInputs.return_value = []
    plugin.jobTravelService = None
    return plugin


ENDED_JOB = {
    "startedAt": datetime(2026, 12, 8, 10, 0, 0),
    "endedAt": datetime(2026, 12, 8, 10, 30, 0),
    "baseline": {
        "printTime": 0,
        "axisX": 0.0,
        "axisY": 0.0,
        "axisZ": 0.0,
        "extrusion": [0.0],
        "heaterTime": {},
    },
    "final": {
        "printTime": 1800,
        "axisX": 10.0,
        "axisY": 0.0,
        "axisZ": 0.0,
        "extrusion": [5.0],
        "heaterTime": {},
    },
}


def test_the_job_report_event_is_registered():
    plugin = make_plugin()

    assert "job_maintenance_report" in plugin.get_custom_events()


def test_a_cancelled_print_fires_one_report_with_its_status_and_file():
    plugin = make_reporting_plugin(ENDED_JOB)
    payload = {"path": "folder/part.gcode", "origin": "local"}

    plugin.on_event(plugin_module.Events.PRINT_CANCELLED, payload)
    plugin.on_event(plugin_module.Events.PRINT_FAILED, payload)

    plugin._event_bus.fire.assert_called_once()
    (event,) = plugin._event_bus.fire.call_args.args
    report = plugin._event_bus.fire.call_args.kwargs["payload"]
    assert event == "plugin_MaintenanceManagerProPlus_job_maintenance_report"
    assert report["job"] == {
        "path": "folder/part.gcode",
        "origin": "local",
        "status": "canceled",
    }
    assert report["counters"]["printTime"] == 1800


def test_a_failing_report_does_not_break_the_print_end(caplog):
    plugin = make_reporting_plugin(ENDED_JOB)
    plugin.taskService.openStateInputs.side_effect = RuntimeError("boom")

    plugin.on_event(plugin_module.Events.PRINT_DONE, {"path": "part.gcode"})

    plugin._event_bus.fire.assert_not_called()
    assert "Could not build the maintenance report" in caplog.text


def test_the_chamber_heater_service_follows_the_plugins_life():
    plugin = make_plugin()
    plugin.trackingService = mock.Mock()
    plugin.databaseManager = mock.Mock()
    plugin.temperatureListener = mock.Mock()
    plugin.chamberHeaterService = mock.Mock()
    plugin.airFilterService = mock.Mock()
    plugin._printer = mock.Mock(current_connection=None)
    plugin._plugin_manager = mock.Mock()

    plugin.on_after_startup()
    plugin.chamberHeaterService.start.assert_called_once_with()
    plugin.on_event(plugin_module.Events.CONNECTED, {"connector": "moonraker"})
    plugin.chamberHeaterService.connected.assert_called_once_with()
    plugin.on_event(plugin_module.Events.DISCONNECTED, {})
    plugin.chamberHeaterService.disconnected.assert_called_once_with()

    # The counter timer ticks the chamber heater before the air filters; a failure
    # there leaves the filters counting.
    plugin.chamberHeaterService.tick.side_effect = RuntimeError("boom")
    plugin.filter_tick()
    plugin.chamberHeaterService.tick.assert_called_once_with()
    plugin.airFilterService.tick.assert_called_once_with()

    plugin.on_shutdown()
    plugin.chamberHeaterService.shutdown.assert_called_once_with()


# ~~ tracked parts


class PartTracking(FakeTracking):
    readOnly = False

    def requestPush(self):
        pass

    def republish(self):
        pass


def make_part_plugin(tmp_path, canManage=True):
    from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
    from octoprint_MaintenanceManagerProPlus.services.PartService import PartService
    from octoprint_MaintenanceManagerProPlus.services.TaskService import TaskService

    plugin = make_plugin()
    plugin.mqttService = None
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._plugin_manager = mock.Mock()
    plugin._canManage = lambda: canManage
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    plugin.trackingService = PartTracking()
    plugin.taskService = TaskService(
        database, plugin.trackingService, parts=lambda: plugin.partService
    )
    plugin.taskService.initialize()
    plugin.partService = PartService(
        plugin, database, plugin.trackingService, plugin.taskService
    )
    plugin.partService.initialize()
    return plugin


def test_parts_are_added_installed_and_listed(tmp_path):
    plugin = make_part_plugin(tmp_path)

    response = call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})

    assert response.status_code == 201
    body = response.get_json()
    assert body["id"] == 1
    assert body["parts"][0]["status"] == "installed"
    metrics = {place["key"]: place["metrics"] for place in body["places"]}
    assert metrics["tool0"][:4] == ["printTime", "prints", "heaterTime", "extrusion"]
    assert body["canManage"] is True
    # Every browser gets the parts and the tasks that count on them.
    messages = [
        c.args[1] for c in plugin._plugin_manager.send_plugin_message.call_args_list
    ]
    assert any("parts" in message for message in messages)
    assert any("tasks" in message for message in messages)
    listed = call(plugin, "getParts").get_json()
    assert [part["name"] for part in listed["parts"]] == ["Nozzle"]


def test_a_place_lists_the_counters_the_printer_setup_counts(tmp_path):
    plugin = make_part_plugin(tmp_path)
    plugin.activeCounters = lambda: ["printTime", "extrusion", "filamentChanges"]
    plugin.hasFilamentChanger = lambda: False

    places = call(plugin, "getParts").get_json()["places"]

    metrics = {place["key"]: place["metrics"] for place in places}
    assert metrics["tool0"] == ["printTime", "extrusion", "filamentChanges"]
    assert "filamentChanger" not in metrics


def test_the_counter_timer_counts_reported_filament_changes():
    plugin = make_plugin()
    plugin._logger = mock.Mock()
    plugin.filamentService = mock.Mock()
    plugin.filter_tick()
    plugin.filamentService.tick.assert_called_once_with()

    # A failure must not stop the other counters.
    plugin.filamentService.tick.side_effect = RuntimeError
    plugin.airFilterService = mock.Mock()
    plugin.filter_tick()
    plugin.airFilterService.tick.assert_called_once_with()


def test_the_filament_changer_is_assumed_before_the_setup_is_known():
    plugin = make_plugin()
    plugin.setupService = None
    assert plugin.hasFilamentChanger() is True
    plugin.setupService = mock.Mock()
    plugin.setupService.hasFilamentChanger.return_value = False
    assert plugin.hasFilamentChanger() is False


def test_spares_are_added_with_a_quantity(tmp_path):
    plugin = make_part_plugin(tmp_path)

    added = call(plugin, "createPart", "POST", {"name": "Nozzle", "quantity": 3})
    assert added.status_code == 201
    assert added.get_json()["parts"][0]["quantity"] == 3
    body = call(plugin, "installPart", "POST", {"place": "tool0"}, partId=1).get_json()
    assert [part["quantity"] for part in body["parts"]] == [2, 1]
    refused = call(
        plugin, "updatePart", "PUT", {"name": "Nozzle", "quantity": 2}, partId=2
    )
    assert refused.status_code == 400


def test_an_installed_part_sets_its_spares(tmp_path):
    plugin = make_part_plugin(tmp_path)
    call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})

    body = {"name": "Nozzle", "spares": 3}
    answer = call(plugin, "updatePart", "PUT", body, partId=1)
    assert answer.status_code == 200
    assert [
        (part["status"], part["quantity"]) for part in answer.get_json()["parts"]
    ] == [("installed", 1), ("stock", 3)]
    refused = call(plugin, "updatePart", "PUT", body, partId=2)
    assert refused.status_code == 400

    body = {"name": "Belt", "place": "axisX", "spares": 2}
    added = call(plugin, "createPart", "POST", body).get_json()
    assert added["id"] == 3
    assert [part["quantity"] for part in added["parts"]] == [1, 3, 1, 2]


def test_part_changes_need_the_manage_permission(tmp_path):
    plugin = make_part_plugin(tmp_path, canManage=False)

    assert call(plugin, "createPart", "POST", {"name": "Nozzle"}).status_code == 403
    assert call(plugin, "deletePart", "DELETE", partId=1).status_code == 403
    assert call(plugin, "getParts").status_code == 200


def test_part_errors_answer_with_their_status(tmp_path):
    plugin = make_part_plugin(tmp_path)
    call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})

    invalid = call(plugin, "createPart", "POST", {"name": ""})
    assert (invalid.status_code, invalid.get_json()) == (
        400,
        {"errors": ["A name is required"]},
    )
    assert call(plugin, "updatePart", "PUT", {"name": "x"}, partId=9).status_code == 404
    again = call(plugin, "installPart", "POST", {"place": "tool0"}, partId=1)
    assert again.status_code == 400
    plugin.trackingService.readOnly = True
    assert (
        call(plugin, "removePart", "POST", {"to": "stock"}, partId=1).status_code == 409
    )


def test_install_remove_and_delete_through_the_api(tmp_path):
    plugin = make_part_plugin(tmp_path)
    call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})
    call(plugin, "createPart", "POST", {"name": "Spare"})

    installed = call(
        plugin, "installPart", "POST", {"place": "tool0", "replaces": 1}, partId=2
    ).get_json()
    assert [part["status"] for part in installed["parts"]] == ["retired", "installed"]
    removed = call(plugin, "removePart", "POST", {"to": "stock"}, partId=2).get_json()
    assert removed["parts"][1]["status"] == "stock"
    deleted = call(plugin, "deletePart", "DELETE", partId=1).get_json()
    assert [part["id"] for part in deleted["parts"]] == [2]


def test_done_with_a_part_swap_through_the_api(tmp_path):
    plugin = make_part_plugin(tmp_path)
    call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})
    call(
        plugin,
        "createTask",
        "POST",
        {"name": "Swap", "counter": "part:1:extrusion", "interval": 1000},
    )

    response = call(
        plugin,
        "markTaskDone",
        "POST",
        {"note": "", "swap": {"out": 1, "in": "new"}},
        taskId=1,
    )

    assert response.status_code == 200
    assert response.get_json()["tasks"][0]["counter"] == "part:2:extrusion"
    entry = call(plugin, "getLog").get_json()["log"][0]
    assert entry["partSwap"]["in"] == {"id": 2, "name": "Nozzle"}
    bad = call(
        plugin, "markTaskDone", "POST", {"swap": {"out": 1, "in": "new"}}, taskId=1
    )
    assert (bad.status_code, bad.get_json()) == (
        400,
        {"errors": ["The replaced part is not installed"]},
    )


def test_the_counters_carry_the_part_totals(tmp_path):
    plugin = make_part_plugin(tmp_path)
    call(plugin, "createPart", "POST", {"name": "Nozzle", "place": "tool0"})
    plugin.trackingService.values = {
        **plugin.trackingService.values,
        "extrusion": [VALUES["extrusion"][0] + 50.0],
    }

    plugin.push_counters(plugin.trackingService.getCounters(), None)

    message = plugin._plugin_manager.send_plugin_message.call_args.args[1]
    assert message["partMetrics"]["1"]["extrusion"] == 50.0


def test_the_build_plate_check_is_read_and_its_warning_dismissed(tmp_path):
    from octoprint_MaintenanceManagerProPlus.services.BuildPlateService import (
        BuildPlateService,
    )

    plugin = make_part_plugin(tmp_path)
    assert call(plugin, "getBuildPlate").get_json() == {"buildPlate": None}

    plugin.buildPlateService = BuildPlateService(
        plugin, plugin.partService, plugin.trackingService, str(tmp_path)
    )
    plugin._settings.values["buildPlateMode"] = "swap"
    plugin.buildPlateService._state["mismatch"] = {"expected": {"id": 2}}

    body = call(plugin, "getBuildPlate").get_json()["buildPlate"]
    assert body["mode"] == "swap"
    assert body["mismatch"] == {"expected": {"id": 2}}
    assert "Textured PEI Plate" in body["knownBedTypes"]

    body = call(plugin, "dismissBuildPlate", "POST").get_json()["buildPlate"]
    assert body["mismatch"] is None


def test_only_managers_dismiss_the_build_plate_warning(tmp_path):
    plugin = make_part_plugin(tmp_path, canManage=False)

    assert call(plugin, "dismissBuildPlate", "POST").status_code == 403


def test_parts_carry_their_plate_types(tmp_path):
    plugin = make_part_plugin(tmp_path)

    response = call(
        plugin,
        "createPart",
        "POST",
        {"name": "Satin", "bedTypes": ["Textured PEI Plate", " Satin "]},
    )

    body = response.get_json()
    assert body["parts"][0]["bedTypes"] == ["Textured PEI Plate", "Satin"]
    assert "Cool Plate" in body["knownBedTypes"]


# ~~ guides


def make_guide_plugin(tmp_path, canManage=True):
    from octoprint_MaintenanceManagerProPlus.services.GuideService import GuideService

    plugin = make_part_plugin(tmp_path, canManage=canManage)
    plugin.taskService._guides = lambda: plugin.guideService
    plugin.guideService = GuideService(
        plugin,
        plugin.partService._database,
        plugin.taskService,
        plugin.partService,
    )
    plugin.guideService.initialize()
    return plugin


CLEAN_TASK = {"name": "Clean the bed", "intervalDays": 30}
MANUAL = {"title": "Hotend manual", "url": "example.com/hotend.pdf", "kind": "manual"}


def test_guides_are_added_listed_and_pushed(tmp_path):
    plugin = make_guide_plugin(tmp_path)

    response = call(plugin, "createGuide", "POST", MANUAL)

    assert response.status_code == 201
    body = response.get_json()
    assert body["id"] == 1
    assert body["kinds"] == ["maintenance", "support", "manual", "video", "other"]
    assert body["guides"] == [
        {
            "id": 1,
            "title": "Hotend manual",
            "url": "https://example.com/hotend.pdf",
            "kind": "manual",
            "notes": "",
            "notesDelta": "",
            "notesHtml": "",
        }
    ]
    messages = [
        args.args[1] for args in plugin._plugin_manager.send_plugin_message.call_args_list
    ]
    assert {"guides": body["guides"]} in messages
    assert call(plugin, "getGuides").get_json()["guides"] == body["guides"]


def test_an_unsafe_guide_link_gets_400(tmp_path):
    plugin = make_guide_plugin(tmp_path)

    response = call(
        plugin, "createGuide", "POST", {"title": "x", "url": "javascript:alert(1)"}
    )

    assert response.status_code == 400
    assert response.get_json()["errors"] == ["The link must be a web or mail address"]


def test_changing_guides_needs_the_manage_permission(tmp_path):
    plugin = make_guide_plugin(tmp_path, canManage=False)

    assert call(plugin, "createGuide", "POST", MANUAL).status_code == 403
    assert call(plugin, "updateGuide", "PUT", MANUAL, guideId=1).status_code == 403
    assert call(plugin, "deleteGuide", "DELETE", guideId=1).status_code == 403
    assert call(plugin, "getGuides").status_code == 200


def test_a_missing_guide_gets_404(tmp_path):
    plugin = make_guide_plugin(tmp_path)

    assert call(plugin, "updateGuide", "PUT", MANUAL, guideId=7).status_code == 404
    assert call(plugin, "deleteGuide", "DELETE", guideId=7).status_code == 404


def test_guides_answer_503_before_they_are_loaded(tmp_path):
    plugin = make_guide_plugin(tmp_path)
    plugin.guideService.loaded = False

    assert call(plugin, "getGuides").status_code == 503


def test_tasks_and_parts_link_to_guides_and_lose_a_deleted_one(tmp_path):
    plugin = make_guide_plugin(tmp_path)
    call(plugin, "createGuide", "POST", MANUAL)
    call(plugin, "createGuide", "POST", {**MANUAL, "title": "Video", "kind": "video"})

    task = call(plugin, "createTask", "POST", {**CLEAN_TASK, "guides": [2, 1]})
    assert task.status_code == 201
    assert task.get_json()["tasks"][0]["guides"] == [2, 1]
    part = call(plugin, "createPart", "POST", {"name": "Nozzle", "guides": [1]})
    assert part.get_json()["parts"][0]["guides"] == [1]

    # A change that does not send the guides keeps them.
    response = call(plugin, "updateTask", "PUT", CLEAN_TASK, taskId=1)
    assert response.get_json()["tasks"][0]["guides"] == [2, 1]

    response = call(plugin, "deleteGuide", "DELETE", guideId=1)

    assert response.status_code == 200
    assert [guide["id"] for guide in response.get_json()["guides"]] == [2]
    assert call(plugin, "getTasks").get_json()["tasks"][0]["guides"] == [2]
    assert call(plugin, "getParts").get_json()["parts"][0]["guides"] == []


def test_a_task_or_part_with_an_unknown_guide_gets_400(tmp_path):
    plugin = make_guide_plugin(tmp_path)

    task = call(plugin, "createTask", "POST", {**CLEAN_TASK, "guides": [5]})
    part = call(plugin, "createPart", "POST", {"name": "Nozzle", "guides": [5]})

    assert task.status_code == 400
    assert task.get_json()["errors"] == ["Unknown guide: 5"]
    assert part.status_code == 400
    assert part.get_json()["errors"] == ["Unknown guide: 5"]
