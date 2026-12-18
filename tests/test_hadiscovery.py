"""Tests for the Home Assistant discovery configs and the MQTT payloads."""

import json
from datetime import datetime

import jinja2
import pytest

from octoprint_MaintenanceManagerProPlus.utils import hadiscovery, mqttpayloads
from octoprint_MaintenanceManagerProPlus.utils.mqttcore import Identity

VALUES = {
    "trackingStarted": datetime(2026, 11, 28, 16, 21, 55),
    "printTime": 3600,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "heaterTime": {"bed": 5400, "tool0": 4000},
    "fanTime": {"fan0": 3000, "hotend0": 4100},
}

JOB_COUNTERS = {
    "printTime": 600,
    "axisX": 110.0,
    "axisY": 70.0,
    "axisZ": 2.4,
    "extrusion": [52.3],
    "heaterTime": {"bed": 700, "tool0": 650},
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


def local(value):
    return value.astimezone().isoformat(timespec="seconds")


def state(status, progress):
    return {"status": status, "progress": progress, "counter": None, "days": None}


STATES = [
    {
        "id": 1,
        "name": "Nozzle",
        "counter": "heater:tool0",
        "recurring": True,
        "alerts": True,
        "completed": None,
        "since": datetime(2026, 11, 1),
        "state": state("due", 1.02),
        "parts": [{"name": "Nozzle 0.4", "quantity": 1.0, "ref": "E3D-V6-04"}],
    },
    {
        "id": 3,
        "name": "Belts",
        "counter": None,
        "recurring": True,
        "alerts": False,
        "completed": None,
        "since": datetime(2026, 11, 10),
        "state": state("soon", 0.93),
    },
    {
        "id": 4,
        "name": "Once",
        "counter": None,
        "recurring": False,
        "alerts": True,
        "completed": datetime(2026, 11, 20),
        "since": datetime(2026, 11, 2),
        "state": None,
    },
]


def identity(**fields):
    values = dict(
        node="mmpp",
        base="octoprint/plugin/MaintenanceManagerProPlus",
        instance="K9",
        discovery=True,
    )
    values.update(fields)
    return Identity(**values)


def configs(**kwargs):
    raw = hadiscovery.buildConfigs(
        kwargs.pop("identity", identity()),
        kwargs.pop("heaters", ["bed", "tool0"]),
        kwargs.pop("tasks", [(1, "Nozzle"), (3, "Belts")]),
        kwargs.pop("alerts", True),
        "1.0.0",
        kwargs.pop("active", None),
        kwargs.pop("fans", None),
        kwargs.pop("filters", None),
    )
    return {topic: json.loads(payload) for topic, payload in raw.items()}


def render(template, payload):
    """Renders a Home Assistant template the way it sees value_json."""
    return jinja2.Environment().from_string(template).render(value_json=payload)


# ~~ payloads


def test_dates_carry_the_local_offset():
    assert mqttpayloads.isoDate(None) is None
    assert mqttpayloads.isoDate(datetime(2026, 11, 28, 16, 21, 55)) == local(
        datetime(2026, 11, 28, 16, 21, 55)
    )
    timestamp = datetime(2026, 12, 1, 10, 0).timestamp()
    assert mqttpayloads.isoDate(timestamp) == local(datetime(2026, 12, 1, 10, 0))


def test_counters_message():
    message = mqttpayloads.countersMessage(VALUES, TRIPS)

    assert message["tracking_started_datetime"] == local(VALUES["trackingStarted"])
    assert message["total_print_time"] == 3600
    assert message["axis_movement"] == {"x": 1110.0, "y": 670.0, "z": 12.4, "e": 152.3}
    assert message["heater_on_time"] == {"bed": 5400, "tool0": 4000}
    assert message["fan_on_time"] == {"fan0": 3000, "hotend0": 4100}
    assert message["job"] == {
        "started": local(datetime(2026, 11, 29, 14, 2, 0)),
        "ended": local(datetime(2026, 11, 29, 14, 12, 0)),
        "running": False,
        "total_print_time": 600,
        "prints": 0,
        "axis_movement": {"x": 110.0, "y": 70.0, "z": 2.4, "e": 52.3},
        "heater_on_time": {"bed": 700, "tool0": 650},
        "fan_on_time": {},
    }
    assert message["trip_a"]["since"] == local(datetime(2026, 11, 29, 9, 0, 0))
    assert message["trip_b"]["axis_movement"]["e"] == 152.3
    assert "_timestamp" in message


def test_the_power_on_time_is_published_once_counted():
    assert "power_on_time" not in mqttpayloads.countersMessage(VALUES)
    values = {**VALUES, "powerOnTime": 7200}
    assert mqttpayloads.countersMessage(values)["power_on_time"] == 7200
    message = mqttpayloads.countersMessage(values, active=["printTime"])
    assert "power_on_time" not in message


def test_counters_message_before_the_first_print_has_no_job():
    message = mqttpayloads.countersMessage(VALUES, {**TRIPS, "job": None})
    assert message["job"] is None
    assert "job" not in mqttpayloads.countersMessage(VALUES)


def test_tasks_message():
    message = mqttpayloads.tasksMessage(
        STATES, {1: {"dueAt": datetime(2026, 12, 1).timestamp(), "projected": True}}
    )

    assert message["due"] == 1
    assert message["soon"] == 1
    assert message["open"] == 2
    assert message["due_tasks"] == ["Nozzle"]
    assert message["soon_tasks"] == ["Belts"]
    assert message["tasks"]["1"] == {
        "name": "Nozzle",
        "status": "due",
        "progress": 1.02,
        "due_at": local(datetime(2026, 12, 1)),
        "projected": True,
        "counter": "heater:tool0",
        "recurring": True,
        "alerts": True,
        "since": local(datetime(2026, 11, 1)),
        "parts": [{"name": "Nozzle 0.4", "quantity": 1.0, "ref": "E3D-V6-04"}],
    }
    assert message["tasks"]["3"]["parts"] == []
    assert message["tasks"]["4"]["status"] == "completed"
    assert message["tasks"]["4"]["progress"] is None
    assert message["tasks"]["3"]["due_at"] is None


def test_the_tasks_signature_ignores_the_progress():
    moved = [dict(STATES[0], state=state("due", 1.5))] + STATES[1:]
    renamed = [dict(STATES[0], name="Hotend")] + STATES[1:]
    signature = mqttpayloads.tasksSignature(STATES)

    assert mqttpayloads.tasksSignature(moved) == signature
    assert mqttpayloads.tasksSignature(renamed) != signature


def test_the_tasks_signature_follows_the_parts():
    more = [dict(STATES[0], parts=STATES[0]["parts"] * 2)] + STATES[1:]
    counted = [
        dict(STATES[0], parts=[{**STATES[0]["parts"][0], "quantity": 2.0}])
    ] + STATES[1:]
    signature = mqttpayloads.tasksSignature(STATES)

    assert mqttpayloads.tasksSignature(more) != signature
    assert mqttpayloads.tasksSignature(counted) != signature


def test_alert_message_is_a_home_assistant_event():
    message = mqttpayloads.alertMessage(
        {
            "id": 1,
            "name": "Nozzle",
            "status": "due",
            "previous": "soon",
            "progress": 1.0,
            "counter": "heater:tool0",
            "alertedAt": datetime(2026, 12, 1, 10, 0),
        }
    )
    assert message["event_type"] == "due"
    assert message["task_id"] == 1
    assert message["task"] == "Nozzle"
    assert message["previous"] == "soon"
    assert message["alerted_at"] == local(datetime(2026, 12, 1, 10, 0))


# ~~ discovery


def test_heater_labels_follow_the_maintenance_tab():
    assert hadiscovery.heaterLabel("bed", 1) == "Bed heater"
    assert hadiscovery.heaterLabel("chamber", 1) == "Chamber heater"
    assert hadiscovery.heaterLabel("tool0", 1) == "Hotend heater"
    assert hadiscovery.heaterLabel("tool0", 2) == "Hotend heater 1"
    assert hadiscovery.heaterLabel("tool1", 1) == "Hotend heater 2"
    assert hadiscovery.heaterLabel("other", 1) == "other"


def test_no_configs_while_discovery_is_off():
    assert configs(identity=identity(discovery=False)) == {}


def test_the_config_topics():
    prefix = "homeassistant/sensor/mmpp_k9/"
    assert sorted(configs()) == sorted(
        [
            prefix + name + "/config"
            for name in (
                "print_time",
                "power_on_time",
                "prints",
                "axis_x",
                "axis_y",
                "axis_z",
                "extruder",
                "heater_bed",
                "heater_tool0",
                "tracking_started",
                "due_tasks",
                "task_1",
                "task_3",
            )
        ]
        + [
            "homeassistant/event/mmpp_k9/alert/config",
            "homeassistant/switch/mmpp_k9/maintenance_mode/config",
        ]
    )
    assert "homeassistant/event/mmpp_k9/alert/config" not in configs(alerts=False)


def test_every_config_has_device_availability_and_a_unique_id():
    for topic, config in configs().items():
        objectId = topic.split("/")[3]
        assert config["unique_id"] == "mmpp_k9_" + objectId
        assert config["availability_topic"] == (
            "octoprint/plugin/MaintenanceManagerProPlus/k9/status"
        )
        assert config["device"] == {
            "identifiers": ["mmpp_k9"],
            "name": "MaintenanceManagerProPlus (K9)",
            "manufacturer": "OctoPrint",
            "model": "OctoPrint-MaintenanceManagerProPlus",
            "sw_version": "1.0.0",
        }
        assert config["origin"]["name"] == "OctoPrint-MaintenanceManagerProPlus"


def test_entity_fields():
    sensor = "homeassistant/sensor/mmpp_k9/"
    result = configs()

    printTime = result[sensor + "print_time/config"]
    assert printTime["device_class"] == "duration"
    assert printTime["unit_of_measurement"] == "s"
    assert printTime["state_class"] == "total_increasing"
    assert printTime["state_topic"] == "octoprint/plugin/MaintenanceManagerProPlus/k9"

    extruder = result[sensor + "extruder/config"]
    assert (extruder["device_class"], extruder["unit_of_measurement"]) == (
        "distance",
        "mm",
    )
    assert result[sensor + "heater_tool0/config"]["name"] == "Hotend heater"
    assert result[sensor + "tracking_started/config"]["device_class"] == "timestamp"

    task = result[sensor + "task_1/config"]
    assert task["name"] == "Nozzle"
    assert task["device_class"] == "enum"
    assert task["options"] == ["ok", "soon", "due", "completed"]
    assert "state_class" not in task and "unit_of_measurement" not in task
    assert task["state_topic"].endswith("/k9/tasks")
    assert task["json_attributes_topic"] == task["state_topic"]

    event = result["homeassistant/event/mmpp_k9/alert/config"]
    assert event["event_types"] == ["soon", "due"]
    assert event["state_topic"].endswith("/k9/alert")


def test_the_templates_read_the_messages():
    result = configs()
    sensor = "homeassistant/sensor/mmpp_k9/"
    counters = json.loads(json.dumps(mqttpayloads.countersMessage(VALUES, TRIPS)))
    tasks = json.loads(json.dumps(mqttpayloads.tasksMessage(STATES)))

    def value(name, payload):
        return render(result[sensor + name + "/config"]["value_template"], payload)

    assert value("print_time", counters) == "3600"
    assert value("axis_x", counters) == "1110.0"
    assert value("extruder", counters) == "152.3"
    assert value("heater_bed", counters) == "5400"
    assert value("tracking_started", counters) == local(VALUES["trackingStarted"])
    assert value("due_tasks", tasks) == "1"
    assert value("task_1", tasks) == "due"
    assert value("task_3", tasks) == "soon"

    attributes = render(
        result[sensor + "task_1/config"]["json_attributes_template"], tasks
    )
    assert json.loads(attributes)["name"] == "Nozzle"
    summary = render(
        result[sensor + "due_tasks/config"]["json_attributes_template"], tasks
    )
    assert json.loads(summary) == {
        "soon": 1,
        "open": 2,
        "due_tasks": ["Nozzle"],
        "soon_tasks": ["Belts"],
    }


def test_a_task_missing_from_the_message_renders_unknown():
    task = configs(tasks=[(9, "Gone")])["homeassistant/sensor/mmpp_k9/task_9/config"]
    tasks = json.loads(json.dumps(mqttpayloads.tasksMessage(STATES)))

    assert render(task["value_template"], tasks) == "None"
    assert render(task["json_attributes_template"], tasks) == "{}"


def test_a_heater_missing_from_the_message_renders_unknown():
    heater = configs(heaters=["chamber"])[
        "homeassistant/sensor/mmpp_k9/heater_chamber/config"
    ]
    counters = json.loads(json.dumps(mqttpayloads.countersMessage(VALUES)))
    assert render(heater["value_template"], counters) == "None"


@pytest.mark.parametrize("name", ['Nozzle "0.4"', "it's {{ x }}", "Düse"])
def test_task_names_never_reach_a_template(name):
    task = configs(tasks=[(1, name)])["homeassistant/sensor/mmpp_k9/task_1/config"]
    assert task["name"] == name
    assert name not in task["value_template"]
    assert name not in task["json_attributes_template"]


def test_without_the_instance_name_the_topics_stay_on_the_base():
    result = configs(identity=identity(append=False))
    config = result["homeassistant/sensor/mmpp_k9/print_time/config"]
    assert config["state_topic"] == "octoprint/plugin/MaintenanceManagerProPlus"
    assert config["availability_topic"].endswith("MaintenanceManagerProPlus/status")


def test_entities_follow_the_counted_keys():
    from octoprint_MaintenanceManagerProPlus.utils import hadiscovery

    names = [
        objectId
        for _, objectId, _, _ in hadiscovery.entities(
            ["bed"], [], False, ["heater:bed", "axisZ"]
        )
    ]
    assert names[:2] == ["axis_z", "heater_bed"]
    assert "print_time" not in names
    assert "extruder" not in names

    every = [objectId for _, objectId, _, _ in hadiscovery.entities(["bed"], [], False)]
    assert every[:7] == [
        "print_time",
        "power_on_time",
        "prints",
        "axis_x",
        "axis_y",
        "axis_z",
        "extruder",
    ]


def test_counter_payload_leaves_out_what_is_not_counted():
    from octoprint_MaintenanceManagerProPlus.utils import mqttpayloads

    values = {
        "printTime": 10,
        "axisX": 1.0,
        "axisY": 2.0,
        "axisZ": 3.0,
        "extrusion": [4.0],
        "heaterTime": {"bed": 5, "tool0": 6},
        "fanTime": {"fan": 7, "cavity_fan": 8},
    }
    assert mqttpayloads.mqttCounters(values, ["heater:tool0", "fan:fan"]) == {
        "heater_on_time": {"tool0": 6},
        "fan_on_time": {"fan": 7},
    }
    assert mqttpayloads.mqttCounters(values)["axis_movement"] == {
        "x": 1.0,
        "y": 2.0,
        "z": 3.0,
        "e": 4.0,
    }


def test_one_sensor_per_counted_fan():
    found = configs(
        fans=[("fan0", "Part cooling fan"), ("e1 nozzle-fan", "Hotend fan 2")]
    )

    part = found["homeassistant/sensor/mmpp_k9/fan_fan0/config"]
    assert part["name"] == "Part cooling fan"
    assert part["device_class"] == "duration"
    assert part["unit_of_measurement"] == "s"
    assert part["state_class"] == "total_increasing"
    assert render(part["value_template"], {"fan_on_time": {"fan0": 3000}}) == "3000"
    hotend = found["homeassistant/sensor/mmpp_k9/fan_e1_nozzle_fan/config"]
    assert (
        render(hotend["value_template"], {"fan_on_time": {"e1 nozzle-fan": 12}}) == "12"
    )
    assert not any("/fan_" in topic for topic in configs())


def test_fan_labels_follow_the_tab():
    from octoprint_MaintenanceManagerProPlus.utils.fantime import fanEntry, fanLabel

    assert fanLabel(fanEntry("fan0", "part", 0), 1) == "Part cooling fan"
    assert fanLabel(fanEntry("e1_fan", "part", 1), 4) == "Part cooling fan 2"
    assert fanLabel(fanEntry("hotend0", "hotend", 0, assumed=True), 1) == "Hotend fan"
    assert fanLabel(fanEntry("chamber", "chamber"), 1) == "Chamber fan"
    assert fanLabel(fanEntry("aux", "aux"), 1) == "Auxiliary fan"
    assert fanLabel(fanEntry("fan2", "other"), 1) == "Fan 2"
    assert fanLabel(fanEntry("cavity_fan", "other"), 4) == "cavity_fan"


# ~~ tool heads

U1_ACTIVE = [
    "printTime",
    "heater:tool0",
    "extrusion",
    "toolChanges:tool0",
    "heater:tool1",
    "extrusion:tool1",
    "toolChanges:tool1",
]
U1_VALUES = {
    **VALUES,
    "extrusion": [152.3, 20.5],
    "toolChanges": [3, 4],
    "filamentChanges": 0,
}


def test_the_counter_payload_has_each_tool_head():
    payload = mqttpayloads.mqttCounters(U1_VALUES, U1_ACTIVE)

    assert payload["axis_movement"] == {"e": 152.3}
    assert payload["extrusion"] == {"tool1": 20.5}
    assert payload["tool_changes"] == {"tool0": 3, "tool1": 4}
    assert "filament_changes" not in payload


def test_one_head_has_neither_head_extrusion_nor_changes_in_the_payload():
    values = {**VALUES, "toolChanges": [0], "filamentChanges": 0}
    payload = mqttpayloads.mqttCounters(values)

    assert payload["axis_movement"]["e"] == 152.3
    assert "extrusion" not in payload
    assert "tool_changes" not in payload
    assert "filament_changes" not in payload
    assert mqttpayloads.mqttCounters(values, ["filamentChanges"]) == {
        "heater_on_time": {},
        "fan_on_time": {},
        "filament_changes": 0,
    }


def test_one_sensor_per_tool_head_and_change_counter():
    found = configs(heaters=["tool0", "tool1"], active=U1_ACTIVE)
    sensor = "homeassistant/sensor/mmpp_k9/"
    counters = json.loads(json.dumps(mqttpayloads.countersMessage(U1_VALUES)))

    first = found[sensor + "extruder/config"]
    second = found[sensor + "extruder_tool1/config"]
    changes = found[sensor + "tool_changes_tool1/config"]
    assert first["name"] == "Extruder 1"
    assert second["name"] == "Extruder 2"
    assert second["unit_of_measurement"] == "mm"
    assert changes["name"] == "Tool changes 2"
    assert "unit_of_measurement" not in changes
    assert "device_class" not in changes
    assert changes["state_class"] == "total_increasing"
    assert render(second["value_template"], counters) == "20.5"
    assert render(changes["value_template"], counters) == "4"
    assert render(changes["value_template"], {}) == "None"
    assert not any("filament_changes" in topic for topic in found)


def test_a_filament_changer_has_one_sensor():
    found = configs(active=["extrusion", "filamentChanges"])
    sensor = found["homeassistant/sensor/mmpp_k9/filament_changes/config"]
    counters = json.loads(
        json.dumps(mqttpayloads.countersMessage({**VALUES, "filamentChanges": 5}))
    )
    assert sensor["name"] == "Filament changes"
    assert found["homeassistant/sensor/mmpp_k9/extruder/config"]["name"] == "Extruder"
    assert render(sensor["value_template"], counters) == "5"


# ~~ motors of CoreXY and the like


def test_counted_motors_are_in_the_message():
    values = {
        "printTime": 10,
        "axisX": 1.0,
        "axisY": 2.0,
        "axisZ": 3.0,
        "extrusion": [4.0],
        "heaterTime": {},
        "fanTime": {},
        "motorTravel": {"a": 30.0, "b": 10.0},
    }
    assert mqttpayloads.mqttCounters(values, ["motor:a"])["motor_travel"] == {"a": 30.0}
    assert mqttpayloads.mqttCounters(values)["motor_travel"] == {"a": 30.0, "b": 10.0}
    assert "motor_travel" not in mqttpayloads.mqttCounters({**values, "motorTravel": {}})


def test_one_sensor_per_counted_motor():
    found = configs(active=["axisX", "motor:a", "motor:b"])

    motor = found["homeassistant/sensor/mmpp_k9/motor_a/config"]
    assert motor["name"] == "Motor A"
    assert motor["device_class"] == "distance"
    assert motor["unit_of_measurement"] == "mm"
    assert motor["state_class"] == "total_increasing"
    assert render(motor["value_template"], {"motor_travel": {"a": 1200.5}}) == "1200.5"
    assert "homeassistant/sensor/mmpp_k9/motor_b/config" in found
    assert not any("/motor_" in topic for topic in configs(active=["axisX"]))


# ~~ air filters


def test_an_air_filter_sensor_reads_its_run_time():
    result = configs(filters=[("3", "HEPA (lid)", False)])
    config = result["homeassistant/sensor/mmpp_k9/filter_3/config"]

    assert config["name"] == "HEPA (lid)"
    assert config["unique_id"] == "mmpp_k9_filter_3"
    assert config["unit_of_measurement"] == "s"
    assert config["state_class"] == "total_increasing"
    assert config["icon"] == "mdi:air-filter"
    template = config["value_template"]
    assert render(template, {"filter_on_time": {"3": 7200}}) == "7200"
    assert render(template, {}) == "None"
    assert "homeassistant/switch/mmpp_k9/filter_3_switch/config" not in result


def test_an_air_filter_run_by_hand_gets_a_switch():
    config = configs(filters=[("3", "HEPA", True)])[
        "homeassistant/switch/mmpp_k9/filter_3_switch/config"
    ]

    assert config["command_topic"].endswith("/filter/3/set")
    assert config["payload_on"] == "ON"
    assert config["state_off"] == "OFF"
    assert render(config["value_template"], {"filter_switch": {"3": "ON"}}) == "ON"


def test_the_maintenance_mode_is_a_switch_with_its_own_command_topic():
    config = configs()["homeassistant/switch/mmpp_k9/maintenance_mode/config"]

    assert config["name"] == "Maintenance mode"
    assert config["command_topic"] == identity().topic + "/maintenance_mode/set"
    assert config["state_topic"] == identity().topic
    assert config["payload_on"] == "ON"
    assert config["state_off"] == "OFF"
    assert "_commandMaintenance" not in config
    assert render(config["value_template"], {"maintenance_mode": "ON"}) == "ON"
    assert hadiscovery.filterCommandId(identity(), config["command_topic"]) is None


def test_the_counters_message_has_the_maintenance_mode():
    on = mqttpayloads.countersMessage(VALUES, maintenance=True)
    off = mqttpayloads.countersMessage(VALUES, maintenance=False)

    assert on["maintenance_mode"] == "ON"
    assert off["maintenance_mode"] == "OFF"
    assert "maintenance_mode" not in mqttpayloads.countersMessage(VALUES)


def test_command_topics_name_their_filter():
    ident = identity()

    assert (
        hadiscovery.filterCommandId(ident, hadiscovery.filterCommandTopic(ident, 12))
        == "12"
    )
    assert hadiscovery.filterCommandWildcard(ident) == ident.topic + "/filter/+/set"
    assert hadiscovery.filterCommandId(ident, ident.topic + "/filter/x/set") is None
    assert hadiscovery.filterCommandId(ident, ident.topic + "/filter/1/get") is None
    assert hadiscovery.filterCommandId(ident, "other/filter/1/set") is None


def test_the_payload_lists_counted_filters_and_their_switches():
    values = {
        "printTime": 1,
        "axisX": 0.0,
        "axisY": 0.0,
        "axisZ": 0.0,
        "extrusion": [0.0],
        "heaterTime": {},
        "filterTime": {"1": 60, "2": 5},
    }
    filters = [{"id": "1", "manual": False}, {"id": "2", "manual": None}]

    payload = mqttpayloads.mqttCounters(values, active=["filter:1"])
    assert payload["filter_on_time"] == {"1": 60}
    assert mqttpayloads.filterSwitches(filters) == {"1": "OFF"}
    assert mqttpayloads.filterSwitches(filters, active=["filter:2"]) == {}
    assert "filter_on_time" not in mqttpayloads.mqttCounters({**values, "filterTime": {}})
