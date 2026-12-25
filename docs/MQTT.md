# MQTT

With the [OctoPrint-MQTT](https://plugins.octoprint.org/plugins/mqtt/) plugin installed and
**Publish via MQTT** on (see [Configuration](Configuration.md#mqtt)), the plugin publishes the
counters, the task states and the alerts. The broker (host, login, TLS) is set in
OctoPrint-MQTT. The only things that can be changed via MQTT are the
[maintenance mode](User-Guide.md#maintenance-mode) and the switch of an air filter run by
hand.

Only changed values are sent: while printing at most once per *Minimum interval*, at once
when a print is paused or ends. A task that becomes due soon or due, every change you make
to a task, a trip reset, a switched air filter and the maintenance mode go out at once.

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
| `<t>/filter/<id>/set` | never | subscribed: `ON` or `OFF` switches the air filter `<id>` if it is switched by hand |
| `<t>/maintenance_mode/set` | never | subscribed: `ON` or `OFF` switches the maintenance mode; `ON` unloads a loaded file and is refused while a print runs or is paused |

A switch command is taken on the next second, only while *Publish via MQTT* is on;
retained commands are ignored. Anyone who can publish on the broker can switch these
filters and the maintenance mode, so protect the broker with a login.

## Payloads

Counters in seconds, millimetres and counts, heater times by OctoPrint's heater name, fan times by
the fan's id in the printer setup (the Klipper name, `part`/`aux`/`chamber`/`heatbreak` on
Bambu printers, `fan<P>` and `hotend<n>` on serial ones), air filter times by the filter's
id, dates in ISO 8601 with the local offset:

```json
{
  "tracking_started_datetime": "2026-11-28T16:21:55+01:00",
  "total_print_time": 3600,
  "power_on_time": 9000,
  "prints": 42,
  "axis_movement": {"x": 1110.0, "y": 670.0, "z": 12.4, "e": 152.3},
  "motor_travel": {"a": 1420.6, "b": 980.2},
  "heater_on_time": {"bed": 5400, "tool0": 4000},
  "fan_on_time": {"fan0": 3000, "hotend0": 4100},
  "filter_on_time": {"1": 7200, "2": 3600},
  "filter_switch": {"2": "ON"},
  "maintenance_mode": "OFF",
  "extrusion": {"tool1": 20.5},
  "tool_changes": {"tool0": 3, "tool1": 4},
  "parts": {
    "3": {
      "name": "Nozzle 0.4",
      "place": "tool0",
      "print_time": 72000,
      "prints": 31,
      "heater_time": 81000,
      "extrusion": 1250400.0,
      "tool_changes": 12
    }
  },
  "job": {
    "started": "2026-11-29T14:02:00+01:00",
    "ended": "2026-11-29T14:12:00+01:00",
    "running": false,
    "total_print_time": 600,
    "power_on_time": 600,
    "prints": 1,
    "axis_movement": {"x": 110.0, "y": 70.0, "z": 2.4, "e": 52.3},
    "heater_on_time": {"bed": 700, "tool0": 650},
    "fan_on_time": {"fan0": 500, "hotend0": 640}
  },
  "trip_a": {"since": "2026-11-29T09:00:00+01:00", "total_print_time": 1200, "...": "..."},
  "trip_b": {"since": "2026-11-28T16:21:55+01:00", "total_print_time": 3600, "...": "..."},
  "_timestamp": 1764347000.5
}
```

`power_on_time` holds the seconds the printer was connected, printing or not; it moves in
steps of five minutes while the printer is idle.
`prints` counts the prints started, finished or not; the job has 1. `axis_movement.e` is
the first tool head; further heads follow in `extrusion`, the tool
changes per head in `tool_changes` (only with several heads) and the filament changes of a
single nozzle in `filament_changes`. `motor_travel` (millimetres per motor) is there on
CoreXY, CoreXZ and hybrid kinematics only. `filter_on_time` is there once an air filter
is counted, also in the job and the trips; `filter_switch` (top level only) holds the
switch of every counted air filter run by hand, `maintenance_mode` (top level only) is
`ON` while loading files and print starts are blocked. Counters that are switched off are left out. The
values stay in seconds and millimetres whatever units the UI shows.

`parts` (top level only) holds every installed part by its number: its name, its place
(`tool<n>`, `bed`, `chamber`, `axisX`, `motor:<id>`, `fan:<id>`, `filamentChanger`,
`printer`) and what it counted at its place over every time it was installed:
`print_time`, `heater_time`, `fan_time` (seconds), `extrusion`, `travel` (millimetres),
`prints`, `tool_changes`, `filament_changes`. At a tool head of a printer with several,
`print_time` and `prints` are [those of this head](User-Guide.md#print-time-and-prints-per-tool-head).
A task on a part shows its counter as
`part:<number>:<metric>`, such as `part:3:extrusion`.

`job` is `null` before the first print; `trip_a` and `trip_b` have the same fields as the
job, with `since` for the last reset. A reset is published at once.

The task states, by task id; a completed one-time task has the status `completed`.
`progress` is the share of the interval used, `due_at` when the task falls due
(`projected` when worked out from the average use), `parts` the parts the task uses
(`ref` is the part number or link, empty if none):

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
      "since": "2026-11-01T00:00:00+01:00",
      "parts": [{"name": "Nozzle 0.4", "quantity": 1, "ref": "E3D-V6-04"}]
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

- sensors for the print time, the power-on time, the number of prints, the X, Y and Z axis, each motor that drives two axes, each
  extruder, the on-time of every heater and the run time of every counted fan and air
  filter (seconds and millimetres; Home Assistant can show them in hours or metres), the
  tool changes per head and the filament changes, and the tracking start
- a switch for every counted air filter run by hand, named like the filter
- one sensor per installed part, named `#<number> <name>`: the extrusion of a part at a
  tool head, the travel at an axis or motor, the run time at a fan, the filament changes at
  a filament changer, else the heater time or the print time; the other values as
  attributes. A part that is removed or retired loses its sensor
- the switch *Maintenance mode*, which blocks loading files and print starts while it is on;
  it stays off while a print runs or is paused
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
