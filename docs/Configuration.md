# Configuration

All settings live in **Settings → MaintenanceManagerProPlus**, in four tabs. Changes apply
when the settings are saved.

## Printer setup

![Printer setup tab of the plugin settings](../assets/img/settings-setup.png)

The tab shows the parts of the printer and the counter each part feeds. The status line at
the top names the connection, the printer model, the printer profile and when the printer
was last read; **Detect again** reads the connected printer once more.

### What the plugin knows about the printer

- **Printer profile**: the number of extruders (one for a shared nozzle), *Heated bed* and
  *Heated chamber*. Tool heads, bed and chamber heater follow the profile, as OctoPrint
  reports temperatures by it; where the printer reports other parts, the tab says so.
- **Connection**, read after every connect and with *Detect again*:
  - serial: the firmware name, and from its `M115` answer the number of extruders and
    whether it has a chamber heater. Marlin does not report its kinematics: a rectangular
    bed in the printer profile is taken as Cartesian (shown as assumed), a round one as
    delta.
  - Bambu: the model, and with it the kinematics, the number of nozzles and whether there
    is a chamber heater; the AMS units and an air filter.
  - Klipper (Moonraker): kinematics, extruders, heaters, filament changers, air filters and
    fans from Klipper's configuration. `[fan]` is the part cooling fan of the first tool
    head; a `[heater_fan]` for a single extruder is that tool head's hotend fan, and a
    `[fan_generic]` on the same tool board its part cooling fan.
- **OctoPrint-PandaBreath**, once it is set up: an external chamber heater.

### Printer properties

| Setting | Default | Effect |
| --- | --- | --- |
| Kinematics | Auto | Cartesian, CoreXY, delta or other, where the detection is wrong or the printer cannot tell; CoreXY adds the motor counters |
| Filament changer | Auto | present or not present; on a single nozzle it adds the filament change counter |
| External chamber heater | Auto | present or not present |
| Air filter | Auto | present or not present |

*Auto* takes the detected value. A part that nothing reports, such as an air filter on a
serial printer, counts as not present. Parts without a counter yet (air filter, a Panda
Breath OctoPrint does not know as a heater) are listed already. A filament changer chosen
here counts once the settings are saved; on a printer with several tool heads it has no
counter.

### Parts and counters

Every counter can be switched off here; the tab tells how many tasks use each counter.

- Part cooling and hotend fans are counted from the start; every other fan (chamber,
  exhaust, mainboard, …) starts switched off.
- A counter that is off is not counted and leaves the navbar, the Maintenance tab, MQTT and
  Home Assistant. Its value is kept and goes on from there when it is switched on again.
- A maintenance task on a switched-off counter shows *Counter off* and waits on its days
  only.
- Each tool head has its extruder; with several heads also its tool change counter. The
  filament changer has the filament change counter.
- On CoreXY, CoreXZ and hybrid kinematics the motion system also has a counter for each
  motor that drives two axes, with the axes it follows (*Motor A (X+Y)*). Klipper names the
  kinematics; choosing CoreXY here counts like a CoreXY. Motor counters start at zero, as
  the earlier axis travel cannot be split into motor travel; delta printers have none yet.
  They follow the position the G-code gives, so jog moves before homing are counted from
  an assumed position.
- On Bambu and Moonraker connections, axis and extruder travel, motor travel, tool and
  filament changes come from the print file; manual moves are not counted. Bambu has no per-head counters:
  its print files name filament slots, not nozzles.
- On a serial printer, prints from its SD card count these counters only for files
  uploaded through OctoPrint; the note shows unless the firmware reports no SD card.

## Display

![Display tab of the plugin settings](../assets/img/settings-display.png)

| Setting | Default | Effect |
| --- | --- | --- |
| Show the counters in a popup | off | adds a popup in the lower right corner, as in the original plugin, next to the navbar menu and the Maintenance tab |
| Time format | `1d 04h 05m 09s` | or `28:05:09` |
| Week starts on | By language | first day of the week in the schedule: by OctoPrint's UI language, Monday or Sunday |

## Alerts

![Alerts tab of the plugin settings](../assets/img/settings-alerts.png)

| Setting | Default | Effect |
| --- | --- | --- |
| Maintenance alerts | off | a notice in every open browser and an MQTT message when a task becomes due soon (90 %) or due, once each time |
| Warn at print start | off | asks before a print started in OctoPrint while tasks are due; a print started elsewhere gets a notice once it runs |

A task with *Alerts* turned off in the task dialog raises neither. See
[Maintenance alerts](User-Guide.md#maintenance-alerts) for how the notices behave.

## MQTT

![MQTT tab of the plugin settings](../assets/img/settings-mqtt.png)

Publishing needs the [OctoPrint-MQTT](https://plugins.octoprint.org/plugins/mqtt/) plugin,
which holds the broker connection (host, login, TLS). Without it the settings are kept but
have no effect; the status line at the top of the tab says so. **Refresh** reads the status
again.

| Setting | Default | Effect |
| --- | --- | --- |
| Publish via MQTT | off | turns publishing on: counters, task states and alerts |
| Base topic | `octoprint/plugin/MaintenanceManagerProPlus` | first part of every topic |
| Append the instance name | on | adds `/<instance>` to the base topic |
| Instance name | appearance title, else the host name | must be unique on the broker |
| QoS | 0 | 0, 1 or 2 |
| Retain state messages | on | new subscribers such as Home Assistant get the last values right away |
| Minimum interval | 60 s | changed values go out at most once per interval while printing, at once at a pause or the end of a print |
| Announce as a Home Assistant device | off | MQTT discovery, see [MQTT](MQTT.md#home-assistant) |
| Discovery prefix | `homeassistant` | Home Assistant's discovery prefix |

The tab looks and works the same in SpoolManagerExtended, TempETA and this plugin. Topics
and payloads are described on the [MQTT](MQTT.md) page. Nothing in this plugin can be changed
via MQTT.

## Permissions

The plugin adds the permission **Manage maintenance** (by default the admins group, see
OctoPrint's *Access Control*). It is needed to add, change, delete or complete tasks and to
reset the trips. Every logged-in user sees the counters and the tasks.

## Storage

The counters, tasks and history are kept in an SQLite database,
`data/MaintenanceManagerProPlus/maintenanceManagerProPlus.db` inside OctoPrint's base folder
(`~/.octoprint` on OctoPi). It is part of OctoPrint's backup.
