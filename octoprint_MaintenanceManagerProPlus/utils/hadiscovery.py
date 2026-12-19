"""Home Assistant discovery configs of MaintenanceManagerProPlus."""

import json
import re

from octoprint_MaintenanceManagerProPlus.utils.mqttpayloads import PART_METRIC_FIELDS
from octoprint_MaintenanceManagerProPlus.utils.parts import primaryMetric
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    FILAMENT_CHANGES,
    MOTOR_PREFIX,
    POWER_ON,
    PRINTS,
    extrusionIndex,
    toolChangesIndex,
)

# Marks the switch of an air filter; buildConfigs puts its command topic there.
COMMAND_FILTER = "_commandFilter"
# Marks the maintenance mode switch, likewise.
COMMAND_MAINTENANCE = "_commandMaintenance"

NODE = "mmpp"
PRODUCT = "MaintenanceManagerProPlus"
MODEL = "OctoPrint-MaintenanceManagerProPlus"
SUPPORT_URL = "https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus"

TASK_OPTIONS = ["ok", "soon", "due", "completed"]
ALERT_EVENTS = ["soon", "due"]


def stateTopics(identity):
    """The retained topics besides the status topic; cleared when they move."""
    return [identity.topic, tasksTopic(identity)]


def tasksTopic(identity):
    """Return the MQTT topic of the task states."""
    return identity.topic + "/tasks"


def alertTopic(identity):
    """Return the MQTT topic of the due task alert."""
    return identity.topic + "/alert"


def filterCommandTopic(identity, filterId):
    """Where Home Assistant switches an air filter run by hand."""
    return "%s/filter/%s/set" % (identity.topic, filterId)


def maintenanceCommandTopic(identity):
    """Where Home Assistant switches the maintenance mode."""
    return identity.topic + "/maintenance_mode/set"


def filterCommandWildcard(identity):
    """Return the MQTT pattern matching the command topics of all filters."""
    return identity.topic + "/filter/+/set"


def filterCommandId(identity, topic):
    """The filter id (a string) a command topic of this identity names, or None."""
    prefix = identity.topic + "/filter/"
    if not isinstance(topic, str) or not topic.startswith(prefix):
        return None
    rest = topic[len(prefix) :]
    if not rest.endswith("/set"):
        return None
    filterId = rest[: -len("/set")]
    return filterId if filterId.isdigit() else None


def toolIndex(name):
    """0 for tool0 and so on; None for the bed, the chamber and other names."""
    match = re.match(r"^tool(\d+)$", str(name))
    return int(match.group(1)) if match else None


def heaterLabel(name, toolCount):
    """Heater names as in the Maintenance tab."""
    if name == "bed":
        return "Bed heater"
    if name == "chamber":
        return "Chamber heater"
    index = toolIndex(name)
    if index is None:
        return name
    return numberedLabel("Hotend heater", index, toolCount)


def numberedLabel(label, index, toolCount):
    """A per-head label numbered from 1, as in the Maintenance tab."""
    if toolCount > 1 or index > 0:
        return "%s %d" % (label, index + 1)
    return label


def _counter(name, template, deviceClass, unit, icon, precision=0):
    """A counter sensor; a plain count has no device class and no unit."""
    config = {
        "name": name,
        "value_template": template,
        "device_class": deviceClass,
        "unit_of_measurement": unit,
        "state_class": "total_increasing",
        "suggested_display_precision": precision,
        "icon": icon,
    }
    return {key: value for key, value in config.items() if value is not None}


def objectIdPart(value):
    """A fan id as part of an object id: lower case letters, digits and underscores."""
    return re.sub(r"[^a-z0-9_]", "_", str(value).lower())


# Device class, unit and icon of a part sensor, by the metric it shows.
PART_SENSORS = {
    "printTime": ("duration", "s"),
    "heaterTime": ("duration", "s"),
    "fanTime": ("duration", "s"),
    "extrusion": ("distance", "mm"),
    "travel": ("distance", "mm"),
    "toolChanges": (None, None),
    "filamentChanges": (None, None),
    "prints": (None, None),
}


def partEntity(partId, name, place):
    """The sensor of an installed part: the metric that wears it most, the others as
    attributes."""
    key = str(int(partId))
    metric = primaryMetric(place)
    deviceClass, unit = PART_SENSORS[metric]
    config = _counter(
        "#%s %s" % (key, name),
        "{{ value_json.get('parts', {}).get('%s', {}).get('%s') }}"
        % (key, PART_METRIC_FIELDS[metric]),
        deviceClass,
        unit,
        "mdi:puzzle",
    )
    config["json_attributes_template"] = (
        "{{ value_json.get('parts', {}).get('%s', {}) | tojson }}" % key
    )
    return ("sensor", "part_" + key, "state", config)


def entities(heaters, tasks, alerts, active=None, fans=None, filters=None, parts=None):
    """(component, objectId, topic kind, config) of every entity.

    heaters are OctoPrint heater names, fans (id, name) pairs, filters (id, name,
    manual) of the counted air filters, parts (id, name, place) of the installed
    parts and tasks (id, name) pairs; the alert event
    exists only while alerts are on. active holds the counted keys of the
    printer setup; None has every counter. Topic kind state, tasks or alert
    names the topic the entity reads.
    """

    def counted(key):
        return active is None or key in active

    result = []
    if counted("printTime"):
        result.append(
            (
                "sensor",
                "print_time",
                "state",
                _counter(
                    "Print time",
                    "{{ value_json.total_print_time }}",
                    "duration",
                    "s",
                    "mdi:printer-3d",
                ),
            )
        )
    if counted(POWER_ON):
        result.append(
            (
                "sensor",
                "power_on_time",
                "state",
                _counter(
                    "Power-on time",
                    "{{ value_json.power_on_time }}",
                    "duration",
                    "s",
                    "mdi:power",
                ),
            )
        )
    if counted(PRINTS):
        result.append(
            (
                "sensor",
                "prints",
                "state",
                _counter(
                    "Prints",
                    "{{ value_json.prints }}",
                    None,
                    None,
                    "mdi:counter",
                ),
            )
        )
    for axis in ("x", "y", "z"):
        if not counted("axis" + axis.upper()):
            continue
        result.append(
            (
                "sensor",
                "axis_" + axis,
                "state",
                _counter(
                    "%s axis" % axis.upper(),
                    "{{ value_json.axis_movement.%s }}" % axis,
                    "distance",
                    "mm",
                    "mdi:axis-%s-arrow" % axis,
                ),
            )
        )
    keys = list(active or [])
    for motor in sorted(
        key[len(MOTOR_PREFIX) :] for key in keys if key.startswith(MOTOR_PREFIX)
    ):
        result.append(
            (
                "sensor",
                "motor_" + objectIdPart(motor),
                "state",
                _counter(
                    "Motor %s" % motor.upper(),
                    "{{ value_json.get('motor_travel', {}).get('%s') }}" % motor,
                    "distance",
                    "mm",
                    "mdi:cog",
                ),
            )
        )
    heads = sorted(
        index
        for index in (extrusionIndex(key) for key in keys)
        if index is not None and index > 0
    )
    changes = sorted(
        index for index in (toolChangesIndex(key) for key in keys) if index is not None
    )
    headCount = len(heads) + 1
    if counted("extrusion"):
        result.append(
            (
                "sensor",
                "extruder",
                "state",
                _counter(
                    numberedLabel("Extruder", 0, headCount),
                    "{{ value_json.axis_movement.e }}",
                    "distance",
                    "mm",
                    "mdi:printer-3d-nozzle",
                ),
            )
        )
    for index in heads:
        result.append(
            (
                "sensor",
                "extruder_tool%d" % index,
                "state",
                _counter(
                    numberedLabel("Extruder", index, headCount),
                    "{{ value_json.get('extrusion', {}).get('tool%d') }}" % index,
                    "distance",
                    "mm",
                    "mdi:printer-3d-nozzle",
                ),
            )
        )
    for index in changes:
        result.append(
            (
                "sensor",
                "tool_changes_tool%d" % index,
                "state",
                _counter(
                    numberedLabel("Tool changes", index, len(changes)),
                    "{{ value_json.get('tool_changes', {}).get('tool%d') }}" % index,
                    None,
                    None,
                    "mdi:swap-horizontal",
                ),
            )
        )
    if active is not None and FILAMENT_CHANGES in active:
        result.append(
            (
                "sensor",
                "filament_changes",
                "state",
                _counter(
                    "Filament changes",
                    "{{ value_json.filament_changes }}",
                    None,
                    None,
                    "mdi:swap-vertical",
                ),
            )
        )
    toolCount = sum(1 for name in heaters if toolIndex(name) is not None)
    for name in sorted(heaters):
        result.append(
            (
                "sensor",
                "heater_" + name,
                "state",
                _counter(
                    heaterLabel(name, toolCount),
                    "{{ value_json.heater_on_time.get('%s') }}" % name,
                    "duration",
                    "s",
                    "mdi:heat-wave",
                ),
            )
        )
    for fanId, name in fans or []:
        result.append(
            (
                "sensor",
                "fan_" + objectIdPart(fanId),
                "state",
                _counter(
                    name,
                    "{{ value_json.fan_on_time.get('%s') }}"
                    % str(fanId).replace("'", ""),
                    "duration",
                    "s",
                    "mdi:fan",
                ),
            )
        )
    for filterId, name, manual in filters or []:
        key = str(int(filterId))
        result.append(
            (
                "sensor",
                "filter_" + key,
                "state",
                _counter(
                    name,
                    "{{ value_json.get('filter_on_time', {}).get('%s') }}" % key,
                    "duration",
                    "s",
                    "mdi:air-filter",
                ),
            )
        )
        if manual:
            result.append(
                (
                    "switch",
                    "filter_%s_switch" % key,
                    "state",
                    {
                        "name": name,
                        "value_template": (
                            "{{ value_json.get('filter_switch', {}).get('%s') }}" % key
                        ),
                        "payload_on": "ON",
                        "payload_off": "OFF",
                        "state_on": "ON",
                        "state_off": "OFF",
                        "icon": "mdi:air-purifier",
                        COMMAND_FILTER: key,
                    },
                )
            )
    for partId, name, place in parts or []:
        result.append(partEntity(partId, name, place))
    result.append(
        (
            "switch",
            "maintenance_mode",
            "state",
            {
                "name": "Maintenance mode",
                "value_template": "{{ value_json.get('maintenance_mode') }}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "state_on": "ON",
                "state_off": "OFF",
                "icon": "mdi:account-wrench",
                COMMAND_MAINTENANCE: True,
            },
        )
    )
    result.append(
        (
            "sensor",
            "tracking_started",
            "state",
            {
                "name": "Tracking started",
                "value_template": "{{ value_json.tracking_started_datetime }}",
                "device_class": "timestamp",
                "entity_category": "diagnostic",
                "icon": "mdi:calendar-start",
            },
        )
    )
    result.append(
        (
            "sensor",
            "due_tasks",
            "tasks",
            {
                "name": "Due tasks",
                "value_template": "{{ value_json.due }}",
                "state_class": "measurement",
                "json_attributes_template": (
                    "{{ {'soon': value_json.soon, 'open': value_json.open, "
                    "'due_tasks': value_json.due_tasks, "
                    "'soon_tasks': value_json.soon_tasks} | tojson }}"
                ),
                "icon": "mdi:wrench-clock",
            },
        )
    )
    for taskId, name in sorted(tasks):
        key = str(int(taskId))
        result.append(
            (
                "sensor",
                "task_" + key,
                "tasks",
                {
                    "name": name,
                    "value_template": (
                        "{{ value_json.tasks.get('%s', {}).get('status') }}" % key
                    ),
                    "device_class": "enum",
                    "options": TASK_OPTIONS,
                    "json_attributes_template": (
                        "{{ value_json.tasks.get('%s', {}) | tojson }}" % key
                    ),
                    "icon": "mdi:wrench",
                },
            )
        )
    if alerts:
        result.append(
            (
                "event",
                "alert",
                "alert",
                {
                    "name": "Maintenance alert",
                    "event_types": ALERT_EVENTS,
                    "icon": "mdi:bell-alert",
                },
            )
        )
    return result


def buildConfigs(
    identity,
    heaters,
    tasks,
    alerts,
    version,
    active=None,
    fans=None,
    filters=None,
    parts=None,
):
    """Config topic to JSON payload for every entity; empty while discovery is off."""
    if not identity.discovery:
        return {}
    topics = {
        "state": identity.topic,
        "tasks": tasksTopic(identity),
        "alert": alertTopic(identity),
    }
    device = identity.device(PRODUCT, MODEL, version)
    origin = {"name": MODEL, "sw_version": version, "support_url": SUPPORT_URL}
    configs = {}
    for component, objectId, kind, fields in entities(
        heaters, tasks, alerts, active, fans, filters, parts
    ):
        fields = dict(fields)
        commandFilter = fields.pop(COMMAND_FILTER, None)
        if commandFilter is not None:
            fields["command_topic"] = filterCommandTopic(identity, commandFilter)
        if fields.pop(COMMAND_MAINTENANCE, None):
            fields["command_topic"] = maintenanceCommandTopic(identity)
        config = {
            **fields,
            "unique_id": "%s_%s" % (identity.deviceId, objectId),
            "state_topic": topics[kind],
            "availability_topic": identity.statusTopic,
            "device": device,
            "origin": origin,
        }
        if "json_attributes_template" in config:
            config["json_attributes_topic"] = topics[kind]
        configs[identity.configTopic(component, objectId)] = json.dumps(
            config, sort_keys=True
        )
    return configs
