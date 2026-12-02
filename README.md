<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img
    src="assets/img/maintenancemanagerproplus.svg"
    alt="MaintenanceManagerProPlus logo"
    width="64"
    height="64"
  />
</p>
<h1 align="center">OctoPrint-MaintenanceManagerProPlus</h1>
<!-- markdownlint-enable MD033 MD041 -->

[![License][badge-license]](LICENSE)
[![Python][badge-python]](https://python.org)
[![OctoPrint][badge-octoprint]](https://octoprint.org)
[![Latest Release][badge-release]](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases/latest)
[![Pre-release][badge-prerelease]](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases)
[![Downloads][badge-downloads]](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases)
[![Made with Love][badge-love]](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus)

[badge-license]: https://img.shields.io/github/license/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=gnu&logoColor=white
[badge-python]: https://img.shields.io/badge/python-3.9--3.15-blue.svg?style=flat-square&logo=python&logoColor=white
[badge-octoprint]: https://img.shields.io/badge/OctoPrint-2.0.0%2B-blue.svg?style=flat-square&logo=octoprint&logoColor=white
[badge-release]: https://img.shields.io/github/v/release/Ajimaru/OctoPrint-MaintenanceManagerProPlus?style=flat-square&logo=github&logoColor=white
[badge-prerelease]: https://img.shields.io/github/v/release/Ajimaru/OctoPrint-MaintenanceManagerProPlus?include_prereleases&label=prerelease&style=flat-square&logo=github&logoColor=white
[badge-downloads]: https://img.shields.io/github/downloads/Ajimaru/OctoPrint-MaintenanceManagerProPlus/total.svg?style=flat-square&logo=github&logoColor=white
[badge-love]: https://img.shields.io/badge/made_with-%E2%9D%A4%EF%B8%8F-ff69b4?style=flat-square

An OctoPrint plugin that works like an odometer for your printer: it adds up the print time,
how long the heaters and fans were on and the travel of every axis and the extruder, and tells you
when maintenance such as tightening belts, greasing rails or replacing a nozzle is due.

## Disclaimer

> [!CAUTION]
> **About the codebase.** This is a personal project, in an early development stage,
> and I make no guarantees about its functionality or safety.
> It has not been fully tested and should not be used in production environments.
> **Use at your own risk.**

> [!NOTE]
> **About this project.** I maintain this fork for my own printer setup with AI,
> and if it helps others, even better.
> I have tested it to the best of my knowledge and ability.
> Disclosed here per the OctoPrint plugin guidelines. Issues and PRs are welcome.

## Origin

This plugin is a fork descending from:

- [OllisGit/OctoPrint-MaintenanceManager](https://github.com/OllisGit/OctoPrint-MaintenanceManager) — original project
- [viktak/OctoPrint-MaintenanceManager](https://github.com/viktak/OctoPrint-MaintenanceManager) — fork this repository is based on (MQTT support)

The original README is archived in [docs/original-readmes/](docs/original-readmes/).

This fork is maintained by [Ajimaru](https://github.com/Ajimaru).

## Requirements

- **OctoPrint 2.0.0 or newer**, tested with 2.0.2. The OctoPrint 1.x branch is **not
  supported**: the plugin declines to load on a 1.x core. Travel is counted for printers
  connected through OctoPrint's serial connector. Print time and heater time come from
  OctoPrint itself and work with every connector that passes on temperatures.
- **Python 3.9 to 3.15**, the versions OctoPrint 2.x runs on.

## Installation

> [!WARNING]
> Create a backup of your OctoPrint instance before installing this plugin. If you already
> use the original MaintenanceManager plugin, read
> [Migrating from MaintenanceManager](#migrating-from-maintenancemanager) first.

This URL always installs the **latest version**, and updates an existing installation
in place:

```text
https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/archive/master.zip
```

### Via OctoPrint's Plugin Manager

*Settings* → *Plugin Manager* → *Get More…* → *… from URL*, paste the URL and
click *Install*, then restart OctoPrint.

### Via pip

Use the pip of the Python environment OctoPrint runs under, then restart OctoPrint:

```bash
pip install --upgrade https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/archive/master.zip
```

### Installing a specific version

All released versions are listed on the
[releases page](https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/releases).

## Features

Counted from the plugin's first start, kept across restarts and never reset automatically:

- **Print time** — the total time of all prints, from start to end or cancel; pauses are not counted
- **Heater time** — how long the heated bed, each hotend and the chamber heater had a target
  temperature above zero, printing or not, so preheating counts as well. Counted are the
  heaters of the printer profile (*Heated bed*, *Heated chamber*, the number of extruders,
  one for a shared nozzle), see [Printer setup](#printer-setup). The Bambu
  connector reports only the active nozzle and the Moonraker connector only the first
  extruder. With further heaters, such as a second extruder, the Moonraker connector
  currently passes on no temperatures at all
  ([MoonrakerConnector #2](https://github.com/OctoPrint/OctoPrint-MoonrakerConnector/issues/2)).
  A chamber heater OctoPrint does not know as a heater, such as a Panda Breath, is not counted
- **Fan run time** — how long each fan ran (any speed above zero), printing or not. The fans
  come from the connection (see [Printer setup](#printer-setup)):
  - Klipper (Moonraker): every fan in Klipper's configuration, read every five seconds
  - Bambu: the part cooling and heatbreak fan, and on enclosed models the auxiliary and
    chamber fan
  - serial: fans switched by `M106`/`M107` that OctoPrint sends (`P0` is the part cooling
    fan). A hotend fan the firmware runs by itself never shows in the G-code; it is assumed
    to run while its hotend is at 50 °C or more, as Marlin does by default

  Part cooling and hotend fans are counted from the start; every other fan (chamber,
  exhaust, mainboard, …) only once switched on in the printer setup. Fan times show in the
  *Counters* sub-tab, MQTT and Home Assistant, not in the navbar menu or the popup
- **Axis travel** — the distance moved on X, Y and Z, each axis counted on its own
  (a diagonal move adds to both X and Y)
- **Extruder travel** — the distance the extruder motor moved, retractions included,
  so this is not the filament used
- **Tracking start** — when counting began

Next to these lifetime counters the *Counters* sub-tab shows the same counters

- for the **job**: the running print, or the last one until the next print starts
  (a print cut off by a restart or power cut ends with the counters last saved)
- for **Trip A** and **Trip B**, like the trip meters in a car: each counts from its last
  reset, for example the work of a day or of a batch. Until the first reset a trip equals the
  lifetime counters. The reset button next to the trip's name asks first; it needs the
  permission *Manage maintenance*

The lifetime counters themselves cannot be reset: the maintenance tasks and the schedule's
projections count with them, so a reset would move every task. To track a part, add a
maintenance task for it (see [Maintenance tasks](#maintenance-tasks)) or use a trip.

The current values are shown

- in a **navbar menu**: click the gauge icon for a quick look at the lifetime counters
- on the **Maintenance tab**, which has four sub-tabs: *Counters*, *Schedule*, *Task list*
  and *Task history*
- optionally in a **popup** in the lower right corner, as in the original plugin; off by
  default, switched on in the plugin settings

<!-- markdownlint-disable MD033 -->
<p>
  <img src="screenshots/navbar-menu.png" alt="Navbar menu: due tasks and all counters" width="420">
  <img src="screenshots/counters.png" alt="Counters sub-tab: lifetime, last job, Trip A and Trip B with reset buttons, heater and fan times" width="600">
</p>
<!-- markdownlint-enable MD033 -->

They update live while printing. Distances are shown in millimetres below one metre and as
metres or kilometres with three decimals above (`54.729 m`, `1.234 km`), with the decimal
separator of OctoPrint's UI language. Times read `1d 04h 05m 09s`, or `28:05:09` if you
pick that format in the plugin settings. The counters can also be published via MQTT
(see [MQTT](#mqtt)).

The counters are kept in an SQLite database, `data/<plugin identifier>/maintenanceManagerProPlus.db`
inside OctoPrint's base folder (`~/.octoprint` on OctoPi). They are saved at most once a
minute while they change, and at once when a print is paused or ends and when OctoPrint
shuts down, so a crash or power cut loses at most the last minute. An unreadable database
is renamed to `maintenanceManagerProPlus.db.damaged-<date>` and a new one is started.

Travel is calculated from the moves (`G0`/`G1`) and arcs (`G2`/`G3`) OctoPrint sends to the
printer; arcs are measured along the curve, so arc fitting in the slicer or ArcWelder makes
no difference. Moves from OctoPrint's *Control* tab are counted too. Not counted:

- homing, and moves started on the printer's own display
- prints running from the printer's SD card (their print time is counted)
- extruders other than the first

### Printer setup

The settings tab *Printer setup* shows the parts of the printer and the counter each part
feeds. Every counter can be switched off there.

The plugin takes what it knows about the printer from

- the **printer profile**: the number of extruders (one for a shared nozzle), *Heated bed*
  and *Heated chamber*. Tool heads, bed and chamber heater follow the profile, as OctoPrint
  reports temperatures by it; where the printer reports other parts, the tab says so
- the **connection**, read after every connect and with *Detect again*:
  - serial: the firmware name, and from its `M115` answer the number of extruders and
    whether it has a chamber heater. Marlin does not report its kinematics: a rectangular
    bed in the printer profile is taken as Cartesian (shown as assumed), a round one as delta
  - Bambu: the model, and with it the kinematics, the number of nozzles and whether there
    is a chamber heater; the AMS units and an air filter
  - Klipper (Moonraker): kinematics, extruders, heaters, filament changers, air filters and
    fans from Klipper's configuration. `[fan]` is the part cooling fan of the first tool
    head; a `[heater_fan]` for a single extruder is that tool head's hotend fan, and a
    `[fan_generic]` on the same tool board its part cooling fan
- **OctoPrint-PandaBreath**, once it is set up: an external chamber heater

Kinematics, filament changer, external chamber heater and air filter can be set by hand
where the detection is wrong or the printer cannot tell; *Auto* takes the detected value.
A part that nothing reports, such as an air filter on a serial printer, counts as not
present.
Parts without a counter yet (filament changer, air filter, a Panda Breath OctoPrint does
not know as a heater) are listed already; their counters will follow.

Fans other than the part cooling and hotend fans start switched off. A counter that is
switched off is not counted and leaves the navbar, the Maintenance tab, MQTT and Home
Assistant. Its value is kept and goes on from there when it is switched on
again. Axis and extruder travel are off on Bambu and Moonraker connections, which pass on
no G-code. A maintenance task on a switched-off counter shows *Counter off* and waits on
its days only; the tab tells how many tasks use each counter. Changes apply when the
settings are saved.

<!-- markdownlint-disable MD033 -->
<p>
  <img src="screenshots/settings-printer-setup.png" alt="Printer setup tab of the plugin settings: detected properties, and the parts of a Klipper printer with four tool heads, its fans and their counters" width="760">
</p>
<!-- markdownlint-enable MD033 -->

### Maintenance tasks

The *Task list* sub-tab lists your maintenance tasks, most urgent first, each with a
progress bar per trigger:

- **Counter** — print time, one of the heaters or fans, an axis or the extruder, every so many hours
  or metres since the task was last done
- **Days** — every so many days
- or **both**: the task is due on whichever comes first, such as "nozzle: every 500 hotend
  hours or every 180 days"

<!-- markdownlint-disable MD033 -->
<img src="screenshots/task-list.png" alt="Task list sub-tab: one task due, one due soon, the others in time" width="760">
<!-- markdownlint-enable MD033 -->

A task turns orange from 90 % and red when it is due; the gauge icon in the navbar takes the
colour of the most urgent task, its menu says how many tasks are due, and the sub-tab shows
the same count as a badge. A new task counts from now; for the days you can enter when it
was last done.

*Done* (with an optional note, and that day or an earlier one) depends on *Recurring*, which
is on by default:

- a **recurring** task starts again, its counter from the current value and its days from
  the done date
- a **one-time** task, such as replacing a PTFE tube once, is completed: it leaves the task
  list, and its entry in the task history gets a *Repeat* button that brings it back, counting
  from then

<!-- markdownlint-disable MD033 -->
<p>
  <img src="screenshots/task-dialog.png" alt="Dialog to add a maintenance task, here a one-time task" width="400">
  <img src="screenshots/done-dialog.png" alt="Done dialog of a one-time task" width="400">
</p>
<!-- markdownlint-enable MD033 -->

Every *Done* goes to the *Task history* sub-tab with what the task used since it was
last done (or added), such as `312 h Hotend heater · 41 d`. The history can be narrowed to
one task and keeps its entries when the task is deleted.

<!-- markdownlint-disable MD033 -->
<img src="screenshots/task-history.png" alt="Task history sub-tab with Repeat on completed one-time tasks" width="760">
<!-- markdownlint-enable MD033 -->

Only users with the permission *Manage maintenance* (by default the admins, see
OctoPrint's *Access Control*) can add, change, delete or complete tasks and reset the
trips; every logged-in user sees them. On printers that are not on the serial connection, such as Bambu or
Klipper/Moonraker printers, axis and extruder travel stay at zero, so use print time,
heater time or days there.

### Schedule

The *Schedule* sub-tab shows a month at a time: every *Done* on the day it was done, and
every open task on the day it falls due. A task on days has an exact date. For a counter
the date is projected from how much that counter was used per day over the last 30 days
(marked `≈`), so it moves with how much the printer is used; until the plugin has kept a
week of daily values, the average since the tracking start is taken. A due task stays on
today until it is done. The week starts as OctoPrint's language has it, or on Monday or
Sunday as set in the plugin settings.

<!-- markdownlint-disable MD033 -->
<img src="screenshots/schedule.png" alt="Schedule sub-tab: November with a done task, an overdue one on today and a projected one in December" width="760">
<!-- markdownlint-enable MD033 -->

Clicking an entry opens its details: when the task is due and why, both triggers, how long
it takes and its notes, with *Done* and *Edit* for users who may manage tasks; for a done
entry, what the task used and when it is due next.

<!-- markdownlint-disable MD033 -->
<p>
  <img src="screenshots/schedule-task.png" alt="Details of a task in the schedule, due in about five days" width="400">
  <img src="screenshots/schedule-done.png" alt="Details of a done entry in the schedule" width="400">
</p>
<!-- markdownlint-enable MD033 -->

### Maintenance alerts

Two switches in the plugin settings (tab *Alerts*), both **off** by default:

- **Maintenance alerts**: when a task becomes due soon (90 %) or due, every open browser
  shows a notice with a link to the task list, and an MQTT message goes out (see below).
  Each change is alerted once, and a restart doesn't repeat it. A browser that was closed at
  the time shows what it missed the next time it is opened, until its notice is closed.
- **Warn at print start**: a print started in OctoPrint while tasks are due asks first
  (*Print anyway* or *Cancel*). A print started elsewhere (on the printer's display, in
  another interface or through the API) can't be held back; open browsers get a notice once
  it runs.

<!-- markdownlint-disable MD033 -->
<img src="screenshots/settings-alerts.png" alt="Alerts tab of the plugin settings with both switches on" width="760">
<!-- markdownlint-enable MD033 -->

Only what use and time bring about is alerted. Your own changes, such as adding a task that
is already due or making an interval shorter, are not. *Done* starts the alerts of a
recurring task again. A task with *Alerts* turned off in the task dialog raises neither
alerts nor a print start warning, but it still shows when it is due.

<!-- markdownlint-disable MD033 -->
<p>
  <img src="screenshots/alert-notice.png" alt="Alert notice: one task due, one due soon, with a link to the task list" width="380">
  <img src="screenshots/print-start-warning.png" alt="Print start warning listing the due task, with Cancel and Print anyway" width="420">
</p>
<!-- markdownlint-enable MD033 -->

> [!NOTE]
> Reports and per-part tracking, planned in the original project, are not implemented yet.

## Optional plugins

- [MQTT](https://plugins.octoprint.org/plugins/mqtt/) — publishes the counters, the task
  states and the alerts to the broker set up in that plugin, and can announce them to
  Home Assistant. Without it, the MQTT settings have no effect; the status line at the top
  of the settings tab *MQTT* says so.

### MQTT

The settings tab *MQTT* looks and works the same in SpoolManagerExtended, TempETA and
this plugin. It is **off** by default:

- **Publish via MQTT** turns everything on. The broker (host, login, TLS) is set in the
  OctoPrint-MQTT plugin.
- **Base topic** (default `octoprint/plugin/MaintenanceManagerProPlus`), **Append the
  instance name** (default on) and **Instance name** give the topics below. The instance
  name is taken from *Settings › Appearance › Title* on the first start, the host name
  without one. It must be unique on the broker: several OctoPrint instances sharing one
  broker would otherwise overwrite each other. *Active topics* shows the result.
- **QoS** (0–2), **Retain state messages** (default on) and **Minimum interval** (default
  60 s): only changed values are sent, at once when a print is paused or ends, at most once
  per interval otherwise. A task that becomes due soon or due, and every change you make to
  a task, goes out at once.
- **Announce as a Home Assistant device** (default off) and the **discovery prefix**
  (default `homeassistant`), see below.

`<t>` is `<base topic>/<instance>`, with the instance name in lower case and `_` for
spaces and other characters (`K9` → `k9`, `A1 mini` → `a1_mini`), or just the base topic
without the instance name:

| Topic | Retained | Content |
| --- | --- | --- |
| `<t>` | as set | the counters, the job and the trips |
| `<t>/tasks` | as set | the task states |
| `<t>/alert` | never | a task became due soon or due (with *Maintenance alerts* on) |
| `<t>/status` | always | `online` while OctoPrint runs, `offline` after it stopped |

Counters in seconds and millimetres, heater times by OctoPrint's heater name, fan times by
the fan's id in the printer setup (the Klipper name, `part`/`aux`/`chamber`/`heatbreak` on
Bambu printers, `fan<P>` and `hotend<n>` on serial ones), dates in ISO 8601 with the local
offset:

```json
{
  "tracking_started_datetime": "2026-11-28T16:21:55+01:00",
  "total_print_time": 3600,
  "axis_movement": {"x": 1110.0, "y": 670.0, "z": 12.4, "e": 152.3},
  "heater_on_time": {"bed": 5400, "tool0": 4000},
  "fan_on_time": {"fan0": 3000, "hotend0": 4100},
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

#### Home Assistant

Home Assistant must use the same broker as OctoPrint-MQTT, directly or through a bridge;
with its own broker it never sees the messages.

With **Announce as a Home Assistant device** on, each OctoPrint instance appears in Home
Assistant as the device *MaintenanceManagerProPlus (instance)*, with:

- sensors for the print time, the X, Y and Z axis, the extruder, the on-time of every
  heater and the run time of every counted fan (seconds and millimetres; Home Assistant can
  show them in hours or metres), and the tracking start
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

## API

`GET /plugin/MaintenanceManagerProPlus/counters` (logged-in users) returns the raw counters
in seconds and millimetres, the tracking start as a Unix timestamp:

```json
{
  "counters": {
    "trackingStarted": 1764347000.0,
    "printTime": 3600,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "heaterTime": {"bed": 5400, "tool0": 4000},
    "fanTime": {"fan0": 3000, "hotend0": 4100}
  },
  "trips": {
    "job": {"startedAt": 1764421320.0, "endedAt": 1764421920.0, "running": false, "counters": {"printTime": 600, "...": "..."}},
    "a": {"startedAt": 1764403200.0, "counters": {"printTime": 1200, "...": "..."}},
    "b": {"startedAt": 1764347000.0, "counters": {"printTime": 3600, "...": "..."}}
  },
  "active": ["printTime", "axisX", "axisY", "axisZ", "heater:tool0", "extrusion", "heater:bed", "fan:fan0", "fan:hotend0"],
  "fans": [
    {"id": "fan0", "role": "part", "tool": 0, "assumed": false},
    {"id": "hotend0", "role": "hotend", "tool": 0, "assumed": true}
  ]
}
```

`trips` holds the job (`null` before the first print) and the trips `a` and `b`, each with
the counters as above but without `trackingStarted`. `active` lists the counted keys of the
[printer setup](#printer-setup) (`printTime`, `axisX`, `axisY`, `axisZ`, `extrusion`,
`heater:<name>`, `fan:<id>`); the UI leaves the others out. `fans` lists every fan of the
printer setup with its role (`part`, `hotend`, `aux`, `chamber` or `other`) and tool head,
which name the fans in the UI. Changes reach the browser as plugin messages with the same
`counters`, `trips`, `active` and `fans`, at most once a second. With the
*Manage maintenance* permission, `POST /trips/<a|b>/reset` starts a trip from zero again and
answers with the new `trips`; an unknown trip gives `404`.

`GET /plugin/MaintenanceManagerProPlus/tasks` returns the maintenance tasks with their state,
the counters a task can use and whether the user may manage tasks. A completed one-time task
has a `completed` timestamp and no `state`. Intervals are in the
counter's unit (seconds or millimetres), `since` is a Unix timestamp; `progress` is the share
of the interval used, above 1 when overdue, and `status` is `ok`, `soon` (from 90 %) or `due`:

```json
{
  "tasks": [
    {
      "id": 1,
      "name": "Nozzle",
      "counter": "heater:tool0",
      "interval": 1800000.0,
      "intervalDays": 180,
      "since": 1764400000.0,
      "durationMinutes": 15,
      "notes": "",
      "recurring": true,
      "completed": null,
      "alerts": true,
      "alertedAt": null,
      "state": {
        "counter": {"used": 1123200.0, "interval": 1800000.0, "progress": 0.624, "status": "ok"},
        "days": {"used": 3542400.0, "interval": 180, "progress": 0.228, "status": "ok"},
        "progress": 0.624,
        "status": "ok"
      }
    }
  ],
  "availableCounters": ["printTime", "axisX", "axisY", "axisZ", "extrusion", "heater:bed", "heater:tool0"],
  "canManage": true
}
```

With the *Manage maintenance* permission: `POST /tasks` adds a task (`name`, `counter`
or `null`, `interval`, `intervalDays`, `durationMinutes`, `notes`, `recurring` and `alerts`
(both default `true`), optional `lastDone` as a Unix timestamp), `PUT /tasks/<id>` changes one, `DELETE /tasks/<id>` deletes one,
`POST /tasks/<id>/done` (optional `note`, `doneAt`) marks one as done and
`POST /tasks/<id>/repeat` brings back a completed one-time task. Each answers with the new
task list; invalid input gives `400` with an `errors` list. `GET /log?limit=100` returns the
latest history entries, each with `counter`, `counterUsed` and `secondsUsed` (what the task
used since it was last done) and `recurring`. Task changes reach the browser as plugin messages with a `tasks`
list. `alertedAt` is when the task last became due soon or due. Alerts arrive as an
`alerts` list (`id`, `name`, `status`, `previous`, `alertedAt`), a print started elsewhere
while tasks are due as `printStartWarning` with the due `tasks`.

`GET /schedule?start=<ts>&end=<ts>` (Unix timestamps, at most 62 days apart) returns the
history entries done in that span (`done`, as in `/log`) and every open task (`tasks`, as in
`/tasks`) with when it falls due and the average use of its counter:

```json
{
  "forecast": {
    "dueAt": 1764806400.0,
    "trigger": "counter",
    "projected": true,
    "dueSince": null,
    "daysDueAt": 1768694400.0,
    "counterDueAt": 1764806400.0
  },
  "rate": {"perDay": 5760.0, "days": 30.5, "basis": "recent"}
}
```

`dueAt` is the earlier of `daysDueAt` (exact) and `counterDueAt` (projected from `rate`, in
the counter's unit per day; `basis` is `recent` for the daily values, `lifetime` for the
average since the tracking start). For a due task `dueSince` gives the day date if that has
passed.

`GET /mqtt/status` (settings permission) returns what the status line of the *MQTT*
settings tab shows: `status` with `pluginInstalled`, `enabled`, `connected` (`null` until
the first message), `lastPublishAge` in seconds, `discovery`, `entities` and `topic`, and
`instancePlaceholder`, the name used while the instance name is empty.

`GET /printersetup` (settings permission) returns what the *Printer setup* settings tab
shows: the connection (`connected`, `connector`, `connectorName`, `firmware`), `model`,
`profile`, `detectedAt`, the detected `properties` (value, source and detail of
`kinematics`, `filamentChanger`, `externalChamberHeater` and `airFilter`), `fans`, the
`parts` with their counters (`key`, `available`, `reason`, `defaultOn`, `enabled`, `tasks`;
fans also `assumed`) and
`warnings` where printer and printer profile differ. `POST /printersetup/detect` reads the
connected printer again and returns the same.

## Migrating from MaintenanceManager

This plugin uses its own identifier, so OctoPrint treats it as a separate plugin: it starts
with empty counters and default settings, and nothing is taken over automatically.

The counters of the original plugin are not taken over: it kept them in
`data/MaintenanceManager/trackingValues.json`, while this plugin keeps them in an SQLite
database (see [Features](#features)) and does not read that file.

Good to know:

- **Uninstall or disable the original MaintenanceManager** — with both active, both count
  and the original keeps showing its popup.
- MQTT is off by default and the topics carry the instance name, see [MQTT](#mqtt).
  Versions before 1.0.0.dev18 published to `octoPrint/plugin/MaintenanceManagerProPlus`;
  their retained messages are cleared on the first start, and the old topic setting is
  dropped.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).

## License

AGPLv3 — see [LICENSE](LICENSE).

The original repository ships the GPLv3 text in its `LICENSE` file, while its code declares
AGPLv3 (`setup.py`, JavaScript header). This fork ships the AGPLv3 text to match.

`utils/odometer.py` is derived from OctoPrint's G-code interpreter, which is AGPLv3 as well.
