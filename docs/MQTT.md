# MQTT

With the [OctoPrint-MQTT](https://plugins.octoprint.org/plugins/mqtt/) plugin installed and
**Publish via MQTT** on (see [Configuration](Configuration.md#mqtt)), the plugin publishes the
counters, the task states and the alerts. The broker (host, login, TLS) is set in
OctoPrint-MQTT. Nothing in this plugin can be changed via MQTT.

Only changed values are sent: while printing at most once per *Minimum interval*, at once
when a print is paused or ends. A task that becomes due soon or due, every change you make
to a task and a trip reset go out at once.

## Topics

`<t>` is `<base topic>/<instance>`, with the instance name in lower case and `_` for
spaces and other characters (`K9` → `k9`, `A1 mini` → `a1_mini`), or just the base topic
without the instance name:

| Topic | Retained | Content |
| --- | --- | --- |
| `<t>` | as set | the counters, the job and the trips |
| `<t>/tasks` | as set | the task states |
| `<t>/alert` | never | a task became due soon or due (with *Maintenance alerts* on) |
| `<t>/status` | always | `online` while OctoPrint runs, `offline` after it stopped |

## Payloads

Counters in seconds, millimetres and counts, heater times by OctoPrint's heater name, fan times by
the fan's id in the printer setup (the Klipper name, `part`/`aux`/`chamber`/`heatbreak` on
Bambu printers, `fan<P>` and `hotend<n>` on serial ones), dates in ISO 8601 with the local
offset:

```json
{
  "tracking_started_datetime": "2026-11-28T16:21:55+01:00",
  "total_print_time": 3600,
  "axis_movement": {"x": 1110.0, "y": 670.0, "z": 12.4, "e": 152.3},
  "motor_travel": {"a": 1420.6, "b": 980.2},
  "heater_on_time": {"bed": 5400, "tool0": 4000},
  "fan_on_time": {"fan0": 3000, "hotend0": 4100},
  "extrusion": {"tool1": 20.5},
  "tool_changes": {"tool0": 3, "tool1": 4},
  "job": {
    "started": "2026-11-29T14:02:00+01:00",
    "ended": "2026-11-29T14:12:00+01:00",
    "running": false,
    "total_print_time": 600,
    "axis_movement": {"x": 110.0, "y": 70.0, "z": 2.4, "e": 52.3},
    "heater_on_time": {"bed": 700, "tool0": 650},
    "fan_on_time": {"fan0": 500, "hotend0": 640}
  },
  "trip_a": {"since": "2026-11-29T09:00:00+01:00", "total_print_time": 1200, "...": "..."},
  "trip_b": {"since": "2026-11-28T16:21:55+01:00", "total_print_time": 3600, "...": "..."},
  "_timestamp": 1764347000.5
}
```

`axis_movement.e` is the first tool head; further heads follow in `extrusion`, the tool
changes per head in `tool_changes` (only with several heads) and the filament changes of a
single nozzle in `filament_changes`. `motor_travel` (millimetres per motor) is there on
CoreXY, CoreXZ and hybrid kinematics only. Counters that are switched off are left out.

`job` is `null` before the first print; `trip_a` and `trip_b` have the same fields as the
job, with `since` for the last reset. A reset is published at once.

The task states, by task id; a completed one-time task has the status `completed`.
`progress` is the share of the interval used, `due_at` when the task falls due
(`projected` when worked out from the average use):

```json
{
  "due": 1,
  "soon": 0,
  "open": 2,
  "due_tasks": ["Nozzle"],
  "soon_tasks": [],
  "tasks": {
    "1": {
      "name": "Nozzle",
      "status": "due",
      "progress": 1.02,
      "due_at": "2026-12-01T10:00:00+01:00",
      "projected": true,
      "counter": "heater:tool0",
      "recurring": true,
      "alerts": true,
      "since": "2026-11-01T00:00:00+01:00"
    }
  },
  "_timestamp": 1764347000.5
}
```

An alert is an event, so it is never retained. One that the broker can't take is sent
again once it is back (up to 20 alerts, for at most a day):

```json
{
  "event_type": "due",
  "task_id": 1,
  "task": "Nozzle",
  "previous": "soon",
  "progress": 1.0,
  "counter": "heater:tool0",
  "alerted_at": "2026-12-01T10:00:00+01:00",
  "_timestamp": 1764347000.5
}
```

## Home Assistant

Home Assistant must use the same broker as OctoPrint-MQTT, directly or through a bridge;
with its own broker it never sees the messages.

With **Announce as a Home Assistant device** on, each OctoPrint instance appears in Home
Assistant as the device *MaintenanceManagerProPlus (instance)*, with:

- sensors for the print time, the X, Y and Z axis, each motor that drives two axes, each
  extruder, the on-time of every heater and the run time of every counted fan (seconds and
  millimetres; Home Assistant can show them in hours or metres), the tool changes per head
  and the filament changes, and the tracking start
- *Due tasks*: how many tasks are due, with the due-soon and open counts and the task names
  as attributes
- one sensor per task, `ok`, `soon`, `due` or `completed`, with its progress and due date
  as attributes; a renamed task keeps its entity, a deleted task loses it
- the event *Maintenance alert* (`soon`, `due`) for automations, while *Maintenance alerts*
  is on

The device is unavailable while OctoPrint is stopped. It is announced again when Home
Assistant or the broker restarts, and entities that no longer exist are removed. After a
crash or a power cut the device stays available until OctoPrint is back: OctoPrint-MQTT
has one last will for the whole instance, not one per plugin. Turning the discovery off
removes the device.
