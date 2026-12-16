"""Tests for the MQTT service of MaintenanceManagerProPlus."""

import json
import logging
from datetime import datetime

import pytest
from test_mqtt_core import Clock, FakeManager, FakeMqtt

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.services import MqttService as service_module
from octoprint_MaintenanceManagerProPlus.services.MqttService import MqttService
from octoprint_MaintenanceManagerProPlus.utils import mqttcore

BASE = "octoprint/plugin/MaintenanceManagerProPlus/k9"
CONFIG = "homeassistant/sensor/mmpp_k9/"

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55),
    "printTime": 3600,
    "axisX": 1.0,
    "axisY": 2.0,
    "axisZ": 3.0,
    "extrusion": [4.0],
    "heaterTime": {"bed": 10, "tool0": 20},
}


class Settings:
    def __init__(self, **values):
        self.values = {
            "mqttEnabled": True,
            "mqttTopicBase": "",
            "mqttAppendInstance": True,
            "mqttInstanceName": "K9",
            "mqttQos": 0,
            "mqttRetain": True,
            "mqttDiscoveryEnabled": True,
            "mqttDiscoveryPrefix": "",
            "alerts": True,
            **values,
        }
        self.globals = {}

    def get(self, path):
        return self.values.get(path[0])

    def get_boolean(self, path):
        return bool(self.values.get(path[0]))

    def global_get(self, path):
        return self.globals.get(tuple(path))


class Tracking:
    def __init__(self):
        self.values = dict(VALUES)
        self.readOnly = False
        self.publishInterval = 60

    def getCounters(self):
        return dict(self.values)


class Tasks:
    def __init__(self):
        self.forecastCalls = 0

    def forecasts(self, states):
        self.forecastCalls += 1
        return {task["id"]: {"dueAt": None, "projected": False} for task in states}


class Plugin:
    _plugin_version = "1.0.0"

    def __init__(self, **settings):
        self._settings = Settings(**settings)
        self.trackingService = Tracking()
        self.taskService = Tasks()

    def instanceName(self):
        return "K9"


def task(taskId, name, status="ok", progress=0.5):
    return {
        "id": taskId,
        "name": name,
        "counter": None,
        "recurring": True,
        "alerts": True,
        "completed": None,
        "since": datetime(2026, 11, 1),
        "state": {"status": status, "progress": progress},
    }


ALERT = {
    "id": 1,
    "name": "Nozzle",
    "status": "due",
    "previous": "ok",
    "progress": 1.0,
    "counter": None,
    "alertedAt": datetime(2026, 12, 1, 10, 0),
}


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def mqtt():
    return FakeMqtt()


def make(mqtt, clock, legacy=(), **settings):
    plugin = Plugin(**settings)
    service = MqttService(
        plugin,
        logging.getLogger("test.mqttservice"),
        clock=clock,
        wallClock=clock,
        rng=lambda: 0.0,
    )
    service.start(FakeManager(mqtt), legacy)
    return plugin, service


def settle(service, clock):
    clock.advance(mqttcore.REPUBLISH_DELAY)
    return service.tick()


def sentTo(mqtt, topic):
    return [payload for sent, payload, _, _ in mqtt.sent if sent == topic]


# ~~ counters


def test_counters_go_to_the_instance_topic(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)

    assert service.publishCounters(VALUES) is True
    topic, payload, retained, qos = mqtt.sent[-1]
    assert (topic, retained, qos) == (BASE, True, 0)
    assert payload["total_print_time"] == 3600


def test_counters_follow_qos_and_retain(mqtt, clock):
    _, service = make(mqtt, clock, mqttQos="1", mqttRetain=False)
    settle(service, clock)

    service.publishCounters(VALUES)

    assert mqtt.sent[-1][2:] == (False, 1)


def test_nothing_waits_while_mqtt_is_off(mqtt, clock):
    _, service = make(mqtt, clock, mqttEnabled=False)
    settle(service, clock)

    assert service.publishCounters(VALUES) is True
    # Only the topics of older versions are cleared.
    assert [payload for _, payload, _, _ in mqtt.sent] == ["", ""]


def test_an_offline_broker_keeps_the_counters_for_later(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    mqtt.connected = False

    assert service.publishCounters(VALUES) is False


def test_without_octoprint_mqtt_nothing_waits(clock):
    plugin = Plugin()
    service = MqttService(plugin, logging.getLogger("test"), clock=clock)
    service.start(FakeManager(None))
    assert service.publishCounters(VALUES) is True


def test_the_old_topics_are_cleared(mqtt, clock):
    _, service = make(mqtt, clock, legacy=["my/topic", "my/topic/alert"])
    settle(service, clock)

    cleared = [topic for topic, payload, _, _ in mqtt.sent if payload == ""]
    assert set(cleared) >= set(service_module.LEGACY_TOPICS) | {
        "my/topic",
        "my/topic/alert",
    }


def test_the_instance_name_falls_back_to_the_database_one(mqtt, clock):
    _, service = make(mqtt, clock, mqttInstanceName="")
    assert service.identity().topic == BASE


# ~~ discovery and tasks


def test_discovery_waits_for_the_task_states(mqtt, clock):
    _, service = make(mqtt, clock)
    assert settle(service, clock) is True
    assert CONFIG + "print_time/config" in mqtt.retained
    assert sentTo(mqtt, BASE + "/tasks") == []

    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    assert CONFIG + "task_1/config" in mqtt.retained
    message = sentTo(mqtt, BASE + "/tasks")[-1]
    assert message["tasks"]["1"]["name"] == "Nozzle"
    assert mqtt.retained[BASE + "/status"] == "online"


def test_an_unusable_database_costs_the_due_dates_only(mqtt, clock, caplog):
    plugin, service = make(mqtt, clock)
    settle(service, clock)

    def forecasts(states):
        raise DatabaseUnavailable("connecting")

    plugin.taskService.forecasts = forecasts
    service.noteTasks([task(1, "Nozzle")])
    with caplog.at_level(logging.INFO):
        service.tick()

    message = sentTo(mqtt, BASE + "/tasks")[-1]
    assert message["tasks"]["1"]["due_at"] is None
    # Expected in that state, so no error with a traceback.
    assert caplog.records == []


def test_heater_entities_follow_the_counters(mqtt, clock):
    plugin, service = make(mqtt, clock)
    settle(service, clock)
    assert CONFIG + "heater_tool1/config" not in mqtt.retained

    plugin.trackingService.values["heaterTime"] = {"bed": 1, "tool0": 2, "tool1": 3}
    service.tick()

    assert json.loads(mqtt.retained[CONFIG + "heater_tool1/config"])["name"] == (
        "Hotend heater 2"
    )
    assert json.loads(mqtt.retained[CONFIG + "heater_tool0/config"])["name"] == (
        "Hotend heater 1"
    )


def test_a_deleted_task_loses_its_entity(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle"), task(2, "Belts")])
    service.tick()

    service.noteTasks([task(1, "Nozzle")], immediate=True)
    service.tick()

    assert CONFIG + "task_2/config" not in mqtt.retained
    assert CONFIG + "task_1/config" in mqtt.retained


def test_a_renamed_task_keeps_its_entity(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    service.noteTasks([task(1, "Hotend")], immediate=True)
    service.tick()

    config = json.loads(mqtt.retained[CONFIG + "task_1/config"])
    assert (config["name"], config["unique_id"]) == ("Hotend", "mmpp_k9_task_1")


def test_stale_entities_stay_while_the_counters_are_unreadable(mqtt, clock):
    plugin, service = make(mqtt, clock)
    stale = CONFIG + "task_9/config"
    mqtt.deliver(stale, b"{}", retained=True)
    plugin.trackingService.readOnly = True
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    assert (stale, "", True, 0) not in mqtt.sent


def test_progress_alone_waits_for_the_interval(mqtt, clock):
    plugin, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle", progress=0.5)])
    service.tick()
    assert len(sentTo(mqtt, BASE + "/tasks")) == 1

    service.noteTasks([task(1, "Nozzle", progress=0.6)])
    clock.advance(1)
    service.tick()
    assert len(sentTo(mqtt, BASE + "/tasks")) == 1

    clock.advance(plugin.trackingService.publishInterval)
    service.tick()
    assert len(sentTo(mqtt, BASE + "/tasks")) == 2
    assert plugin.taskService.forecastCalls == 2


def test_a_new_status_goes_out_at_once(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    service.noteTasks([task(1, "Nozzle", status="soon", progress=0.9)])
    clock.advance(1)
    service.tick()

    assert sentTo(mqtt, BASE + "/tasks")[-1]["soon"] == 1


def test_a_change_by_the_user_goes_out_at_once(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle", progress=0.5)])
    service.tick()

    service.noteTasks([task(1, "Nozzle", progress=0.6)], immediate=True)
    clock.advance(1)
    service.tick()

    assert len(sentTo(mqtt, BASE + "/tasks")) == 2


def test_a_republish_sends_the_tasks_again(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    mqtt.deliver("homeassistant/status", b"online")
    service.tick()
    clock.advance(mqttcore.REPUBLISH_DELAY)
    assert service.tick() is True

    assert len(sentTo(mqtt, BASE + "/tasks")) == 2


def test_settings_changes_move_the_topics(mqtt, clock):
    plugin, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([task(1, "Nozzle")])
    service.tick()

    plugin._settings.values["mqttInstanceName"] = "Box"
    service.reconfigure()
    assert service.tick() is True

    box = "octoprint/plugin/MaintenanceManagerProPlus/box"
    assert BASE + "/status" not in mqtt.retained
    assert BASE + "/tasks" not in mqtt.retained
    assert CONFIG + "task_1/config" not in mqtt.retained
    assert box + "/tasks" in mqtt.retained

    # The new device waits until the old one is gone.
    clock.advance(mqttcore.SWITCH_DELAY)
    service.tick()
    assert mqtt.retained[box + "/status"] == "online"
    assert "homeassistant/sensor/mmpp_box/task_1/config" in mqtt.retained


def test_turning_alerts_off_removes_the_event(mqtt, clock):
    plugin, service = make(mqtt, clock)
    settle(service, clock)
    service.noteTasks([])
    service.tick()
    assert "homeassistant/event/mmpp_k9/alert/config" in mqtt.retained

    plugin._settings.values["alerts"] = False
    service.tick()

    assert "homeassistant/event/mmpp_k9/alert/config" not in mqtt.retained


# ~~ alerts


def test_an_alert_is_never_retained(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)

    assert service.publishAlert(ALERT) is True

    topic, payload, retained, _ = mqtt.sent[-1]
    assert (topic, retained, payload["event_type"]) == (BASE + "/alert", False, "due")


def test_an_alert_waits_for_the_broker(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    mqtt.connected = False
    assert service.publishAlert(ALERT) is False
    assert service.publishAlert({**ALERT, "id": 2}) is False

    mqtt.connected = True
    service.tick()

    alerts = [
        (payload["task_id"], retained)
        for topic, payload, retained, _ in mqtt.sent
        if topic == BASE + "/alert"
    ]
    assert alerts == [(1, False), (2, False)]


def test_waiting_alerts_expire_and_are_limited(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    mqtt.connected = False
    for index in range(service_module.ALERT_RETRY_LIMIT + 5):
        service.publishAlert({**ALERT, "id": index})
    assert len(service._pendingAlerts) == service_module.ALERT_RETRY_LIMIT

    clock.advance(service_module.ALERT_RETRY_AGE + 1)
    mqtt.connected = True
    service.tick()

    assert sentTo(mqtt, BASE + "/alert") == []
    assert len(service._pendingAlerts) == 0


def test_no_alert_while_mqtt_is_off(mqtt, clock):
    _, service = make(mqtt, clock, mqttEnabled=False)
    settle(service, clock)
    assert service.publishAlert(ALERT) is False
    assert sentTo(mqtt, BASE + "/alert") == []


# ~~ status and shutdown


def test_status_and_shutdown(mqtt, clock):
    _, service = make(mqtt, clock)
    settle(service, clock)
    assert service.statusInfo()["topic"] == BASE

    service.shutdown()

    assert mqtt.retained[BASE + "/status"] == "offline"


# ~~ printer setup


def test_only_counted_counters_are_published_and_discovered(mqtt, clock):
    plugin, service = make(mqtt, clock)
    plugin.activeCounters = lambda: ["printTime", "axisX", "heater:bed", "heater:tool1"]
    settle(service, clock)

    assert service.publishCounters(VALUES) is True
    payload = mqtt.sent[-1][1]
    assert payload["total_print_time"] == 3600
    assert payload["axis_movement"] == {"x": VALUES["axisX"]}
    assert set(payload["heater_on_time"]) <= {"bed", "tool1"}

    assert CONFIG + "print_time/config" in mqtt.retained
    assert CONFIG + "axis_x/config" in mqtt.retained
    assert CONFIG + "axis_y/config" not in mqtt.retained
    assert CONFIG + "extruder/config" not in mqtt.retained
    # Heaters of the setup get their entity before they are reported.
    assert CONFIG + "heater_tool1/config" in mqtt.retained
    assert CONFIG + "heater_tool0/config" not in mqtt.retained


def test_a_switched_off_counter_loses_its_entity(mqtt, clock):
    plugin, service = make(mqtt, clock)
    active = ["printTime", "axisX", "axisY", "axisZ", "extrusion"]
    plugin.activeCounters = lambda: list(active)
    settle(service, clock)
    service.noteTasks([])
    service.tick()
    assert CONFIG + "axis_z/config" in mqtt.retained

    active.remove("axisZ")
    service.tick()

    assert CONFIG + "axis_z/config" not in mqtt.retained


def test_counted_fans_get_an_entity_named_like_the_tab(mqtt, clock):
    from types import SimpleNamespace

    from octoprint_MaintenanceManagerProPlus.utils import fantime

    plugin, service = make(mqtt, clock)
    fans = fantime.serialFans(2, [1])
    counted = [fan for fan in fans if fan["defaultOn"]]
    plugin.activeCounters = lambda: (
        ["printTime"] + ["fan:" + fan["id"] for fan in counted]
    )
    plugin.setupService = SimpleNamespace(fans=lambda: fans, countedFans=lambda: counted)
    settle(service, clock)

    names = {
        objectId: json.loads(mqtt.retained[CONFIG + objectId + "/config"])["name"]
        for objectId in ("fan_fan0", "fan_hotend0", "fan_hotend1")
    }
    assert names == {
        "fan_fan0": "Part cooling fan 1",
        "fan_hotend0": "Hotend fan 1",
        "fan_hotend1": "Hotend fan 2",
    }
    assert CONFIG + "fan_fan1/config" not in mqtt.retained


# ~~ air filters

FILTERS = [
    {
        "id": "1",
        "name": "HEPA",
        "place": "lid",
        "source": "manual",
        "ref": None,
        "manual": True,
        "running": True,
    },
    {
        "id": "2",
        "name": "Carbon",
        "place": "",
        "source": "print",
        "ref": None,
        "manual": None,
        "running": False,
    },
]


def with_filters(plugin, active=None):
    switched = []
    plugin.filterInfo = lambda: [dict(entry) for entry in FILTERS]
    plugin.activeCounters = lambda: active
    plugin.set_filter_manual = lambda filterId, on: (
        switched.append((filterId, on)) or True
    )
    return switched


def test_air_filters_get_a_sensor_and_a_switch_when_run_by_hand(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_filters(plugin)
    settle(service, clock)

    sensor = json.loads(mqtt.retained["homeassistant/sensor/mmpp_k9/filter_1/config"])
    assert sensor["name"] == "HEPA"
    assert sensor["device_class"] == "duration"
    assert (
        sensor["value_template"] == "{{ value_json.get('filter_on_time', {}).get('1') }}"
    )
    switch = json.loads(
        mqtt.retained["homeassistant/switch/mmpp_k9/filter_1_switch/config"]
    )
    assert switch["command_topic"] == BASE + "/filter/1/set"
    assert switch["state_topic"] == BASE
    assert "_commandFilter" not in switch
    assert "homeassistant/sensor/mmpp_k9/filter_2/config" in mqtt.retained
    assert "homeassistant/switch/mmpp_k9/filter_2_switch/config" not in mqtt.retained


def test_only_counted_air_filters_get_entities(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_filters(plugin, active=["printTime", "filter:2"])
    settle(service, clock)

    assert "homeassistant/sensor/mmpp_k9/filter_1/config" not in mqtt.retained
    assert "homeassistant/sensor/mmpp_k9/filter_2/config" in mqtt.retained


def test_the_counters_message_has_the_run_time_and_the_switches(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_filters(plugin)
    settle(service, clock)

    assert service.publishCounters({**VALUES, "filterTime": {"1": 3600, "2": 60}})
    message = sentTo(mqtt, BASE)[-1]
    assert message["filter_on_time"] == {"1": 3600, "2": 60}
    assert message["filter_switch"] == {"1": "ON"}


def test_home_assistant_switches_a_filter_on_the_next_tick(mqtt, clock):
    plugin, service = make(mqtt, clock)
    switched = with_filters(plugin)
    settle(service, clock)

    assert any(topic == BASE + "/filter/+/set" for topic, _ in mqtt.subscriptions)
    mqtt.deliver(BASE + "/filter/1/set", b"off")
    mqtt.deliver(BASE + "/filter/1/set", "ON", retained=True)
    mqtt.deliver(BASE + "/filter/1/set", "toggle")
    mqtt.deliver(BASE + "/filter/x/set", "ON")
    assert switched == []

    service.tick()

    assert switched == [("1", False)]


def with_maintenance(plugin, active=False):
    switched = []
    plugin.maintenanceModeActive = lambda: active
    plugin.set_maintenance_mode = lambda on: switched.append(on) or True
    return switched


def test_home_assistant_switches_the_maintenance_mode(mqtt, clock):
    plugin, service = make(mqtt, clock)
    switched = with_maintenance(plugin)
    settle(service, clock)

    assert any(topic == BASE + "/maintenance_mode/set" for topic, _ in mqtt.subscriptions)
    mqtt.deliver(BASE + "/maintenance_mode/set", "on")
    mqtt.deliver(BASE + "/maintenance_mode/set", "OFF", retained=True)
    mqtt.deliver(BASE + "/maintenance_mode/set", "toggle")
    assert switched == []

    service.tick()

    assert switched == [True]
    switch = json.loads(
        mqtt.retained["homeassistant/switch/mmpp_k9/maintenance_mode/config"]
    )
    assert switch["command_topic"] == BASE + "/maintenance_mode/set"


def test_the_counters_message_says_whether_maintenance_mode_is_on(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_maintenance(plugin, active=True)
    settle(service, clock)

    assert service.publishCounters(VALUES)
    assert sentTo(mqtt, BASE)[-1]["maintenance_mode"] == "ON"


def test_switch_commands_wait_while_mqtt_is_off(mqtt, clock):
    plugin, service = make(mqtt, clock, mqttEnabled=False)
    switched = with_filters(plugin)
    settle(service, clock)

    mqtt.deliver(BASE + "/filter/1/set", "ON")
    service.tick()

    assert switched == []


def test_a_new_topic_is_subscribed_once_and_the_old_one_kept(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_filters(plugin)
    settle(service, clock)
    service.tick()

    plugin._settings.values["mqttInstanceName"] = "U1"
    service.reconfigure()
    service.tick()
    service.tick()

    commands = [
        topic for topic, _ in mqtt.subscriptions if topic.endswith("/filter/+/set")
    ]
    assert commands == [
        BASE + "/filter/+/set",
        "octoprint/plugin/MaintenanceManagerProPlus/u1/filter/+/set",
    ]


# ~~ tracked parts


def with_parts(plugin, parts):
    plugin.partMqttInfo = lambda counters: [tuple(entry) for entry in parts]


def test_installed_parts_get_a_sensor_named_by_number(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_parts(plugin, [(1, "Nozzle 0.4", "tool0", {}), (4, "Belt", "axisY", {})])
    settle(service, clock)

    nozzle = json.loads(mqtt.retained["homeassistant/sensor/mmpp_k9/part_1/config"])
    assert nozzle["name"] == "#1 Nozzle 0.4"
    assert nozzle["device_class"] == "distance"
    assert nozzle["value_template"] == (
        "{{ value_json.get('parts', {}).get('1', {}).get('extrusion') }}"
    )
    assert nozzle["json_attributes_topic"] == BASE
    belt = json.loads(mqtt.retained["homeassistant/sensor/mmpp_k9/part_4/config"])
    assert "get('travel')" in belt["value_template"]


def test_a_removed_part_loses_its_sensor(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_parts(plugin, [(1, "Nozzle 0.4", "tool0", {})])
    service.noteTasks([])
    settle(service, clock)
    assert "homeassistant/sensor/mmpp_k9/part_1/config" in mqtt.retained

    with_parts(plugin, [])
    service.tick()

    assert "homeassistant/sensor/mmpp_k9/part_1/config" not in mqtt.retained


def test_part_sensors_stay_while_the_parts_could_not_be_read(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_parts(plugin, [(1, "Nozzle 0.4", "tool0", {})])
    service.noteTasks([])
    settle(service, clock)

    with_parts(plugin, [])
    plugin.partsLoaded = lambda: False
    service.tick()

    assert "homeassistant/sensor/mmpp_k9/part_1/config" in mqtt.retained


def test_the_counters_message_has_the_installed_parts(mqtt, clock):
    plugin, service = make(mqtt, clock)
    with_parts(
        plugin,
        [(1, "Bed sheet", "bed", {"printTime": 600.0, "heaterTime": 900.0})],
    )
    settle(service, clock)

    assert service.publishCounters(VALUES)
    assert sentTo(mqtt, BASE)[-1]["parts"] == {
        "1": {
            "name": "Bed sheet",
            "place": "bed",
            "print_time": 600.0,
            "heater_time": 900.0,
        }
    }
