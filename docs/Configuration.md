# Configuration

All settings live in **Settings → Maintenance Manager Pro Plus**, in seven tabs. Changes apply
when the settings are saved; air filters are the exception, they are stored at once, and the
database settings apply after a restart of OctoPrint.

## Printer setup

![Printer setup tab of the plugin settings](../assets/img/settings-setup.png)

The tab shows the parts of the printer and the counter each part feeds. The status line at
the top names the connection, the printer model, the printer profile and when the printer
was last read; **Detect again** reads the connected printer once more.

### What the plugin knows about the printer

- **Printer profile**: the number of extruders (one for a shared nozzle), *Heated bed* and
  *Heated chamber*. Tool heads and bed follow the profile, as OctoPrint reports
  temperatures by it; where the printer reports other parts, the tab says so. The chamber
  heater whose on-time counts is picked under *Printer properties* (see below).
- **Connection**, read after every connect and with *Detect again*:
  - serial: the firmware name, and from its `M115` answer the number of extruders and
    whether it has a chamber heater. Marlin does not report its kinematics: a rectangular
    bed in the printer profile is taken as Cartesian (shown as assumed), a round one as
    delta.
  - Bambu: the model, and with it the kinematics, the number of nozzles and whether there
    is a chamber heater; the AMS units and an air filter.
  - Klipper (Moonraker): kinematics, extruders, heaters (every `[heater_generic]` by
    name; a Panda Breath and a DragonBreath are recognised), filament changers, air filters
    (a `[purifier]` or a fan named like a filter: nevermore, bento, filter, scrubber) and
    fans from Klipper's configuration. `[fan]` is the part cooling fan of the first tool
    head; a `[heater_fan]` for a single extruder is that tool head's hotend fan, and a
    `[fan_generic]` on the same tool board its part cooling fan.
- **OctoPrint-PandaBreath**, once it is set up: an external chamber heater.

### Printer properties

| Setting | Default | Effect |
| --- | --- | --- |
| Kinematics | Auto | Cartesian, CoreXY, delta or other, where the detection is wrong or the printer cannot tell; CoreXY adds the motor counters |
| Filament changer | Auto | present or not present; on a single nozzle it adds the filament change counter |
| External chamber heater | Auto | the device: Panda Breath, DragonBreath, other or not present |
| Counted chamber heater | Auto | which heater's on-time counts as the chamber heater, often the external one (see below) |
| Air filter | Auto | present or not present; *Not present* hides the suggested air filters, filters you added stay |
| Tool heads | – | shown only: the number of heads from the printer profile (one for a shared nozzle); Klipper and Bambu printers confirm it or show what they report |
| Heated bed | – | shown only: present or not, from the printer profile; Klipper printers confirm it or show what they report |

*Auto* takes the detected value. Tool heads and the heated bed are set in OctoPrint's
printer profile (Settings → Printer Profiles); a printer that reports otherwise gets a
warning at the top of the tab. A part that nothing reports, such as an air filter on a
serial printer, counts as not present. A filament changer chosen here counts once the
settings are saved; on a printer with several tool heads it has no counter.

*External chamber heater* names the device that is fitted; **Counted chamber heater**
picks the one heater whose on-time counts as *Chamber heater*. Both rows often mean the
same device, such as a Panda Breath that Klipper runs as its `panda_breath` heater: it is
counted once, and the tab says *Same device as the external chamber heater*. It counts
whether or not the printer profile has *Heated chamber*. The choices depend on the
printer:

- **Klipper heater *name***: any `[heater_generic]` of Klipper's configuration, read by the
  plugin itself every five seconds (on while its target is above zero). *Auto* takes a
  heater named like `chamber`, else a DragonBreath, else a Panda Breath.
- **Reported by the printer** (serial and Bambu): the chamber heater OctoPrint reports.
  *Auto* takes it where the printer profile has *Heated chamber* or the Bambu model has a
  chamber heater (X1E, H2S, H2D).
- **Panda Breath (OctoPrint-PandaBreath)**, once that plugin is set up: on while the Panda
  Breath is switched on and works (manual and dry mode, in auto mode once the bed is as warm
  as its filter threshold). The device does not report when its heater draws power, so this
  is the time it runs. *Auto* takes it where the printer has no chamber heater of its own.
- **Not present**: no chamber heater is counted.

A heater picked for another printer stays set; the tab marks it as not on this printer and
nothing is counted until it is there again.

### Build plate

| Setting | Default | Effect |
| --- | --- | --- |
| Detection | Warn until the plate is swapped | *Off* does not read the print file; *Warn* shows a lasting browser notice when the file asks for another plate than the installed one, or for one none of your plates fits; *Swap automatically* installs that plate for the print |
| Use the plate type of the slicer | on | takes the plate type OrcaSlicer and Bambu Studio write; off, only the mark `mmpp_plate` counts |

Below the settings the tab shows the installed plates and what the last print
file asked for. The plates themselves are parts (Maintenance tab → *Parts*); see
[Build plates](User-Guide.md#build-plates) for how a file names its plate and what to set
in each slicer.

### Parts and counters

Every counter can be switched off here; the tab tells how many tasks use each counter.
The whole printer has *Print time*, *Power-on time* (how long it was connected) and
*Prints*, the number of prints started.

- Part cooling and hotend fans are counted from the start; every other fan (chamber,
  exhaust, mainboard, …) starts switched off.
- A counter that is off is not counted and leaves the navbar, the Maintenance tab, MQTT and
  Home Assistant. Its value is kept and goes on from there when it is switched on again.
- A maintenance task on a switched-off counter shows *Counter off* and waits on its days
  only.
- Each tool head has its extruder; with several heads also its tool change counter. The
  filament changer has the filament change counter; on a Bambu printer without one, the
  tool head has it (with two nozzles the whole printer) and counts each unloading of
  filament.
- On CoreXY, CoreXZ and hybrid kinematics the motion system also has a counter for each
  motor that drives two axes, with the axes it follows (*Motor A (X+Y)*). Klipper names the
  kinematics; choosing CoreXY here counts like a CoreXY. Motor counters start at zero, as
  the earlier axis travel cannot be split into motor travel; delta printers have none yet.
  They follow the position the G-code gives, so jog moves before homing are counted from
  an assumed position.
- On Bambu and Moonraker connections, axis and extruder travel, motor travel, tool and
  filament changes come from the print file; manual moves are not counted. Without a
  filament changer a Bambu printer reports its filament changes itself. Bambu has no per-head counters:
  its print files name filament slots, not nozzles.
- Some Klipper printers count their tool changes themselves; the note *Counted by the
  printer itself* then stands at each of these counters. They include the pickups outside of
  prints, see
  [Tool heads and filament changes](User-Guide.md#tool-heads-and-filament-changes).
- On a serial printer, prints from its SD card count these counters and the fans switched
  by `M106` only for files uploaded through OctoPrint; the note shows unless the firmware
  reports no SD card.

### Air filters

![Editor for a new air filter with a replacement task](../assets/img/settings-air-filter.png)

The *Air filters* row lists every air filter with its counter switch and what it runs on.
**Add air filter** opens the editor below the table; filters the printer reports appear as
*Detected:* with an **Add** button that fills in the source:

| Detected | Suggested source |
| --- | --- |
| Klipper `[purifier]` (Snapmaker U1) | the printer's own counter |
| Klipper fan named like a filter | that fan |
| Bambu printer with air filtration and a chamber fan | the chamber (exhaust) fan |
| Panda Breath (Klipper or OctoPrint-PandaBreath) | its filter fan |

| Field | Effect |
| --- | --- |
| Name, Place | how the filter is named everywhere, such as *HEPA (lid)* |
| Runs | the source, see [Air filters](User-Guide.md#air-filters); a fan or a heater is picked from the printer setup |
| Replace after | optional, only when adding: a recurring maintenance task on the filter's run time, with the filter as its part; needs the permission *Manage maintenance* |
| Already ran | how long the filter in place has run so far; the task counts it; prefilled with the printer's own counter |

Both run times are entered in the time unit picked in [Display](#display), in hours while
it is automatic.
| Task name | defaults to *Replace &lt;name&gt;* |

Air filters are added, changed and deleted at once, without saving the settings. A changed
source keeps the run time. Deleting a filter deletes its run time; tasks on it stay and wait
on their days only. A filter whose source the printer no longer offers stays counted and
says so.

## Display

![Display tab of the plugin settings](../assets/img/settings-display.png)

| Setting | Default | Effect |
| --- | --- | --- |
| Show the counters in a popup | off | adds a popup in the lower right corner, as in the original plugin, next to the navbar menu and the Maintenance tab |
| Distances | Automatic | unit of the axes and motors: automatic (`mm` below a metre, `m`, `km` above), or always `mm`, `cm`, `m` or `km` |
| Extrusion | Automatic | the same for the extruders |
| Times | Automatic (`1d 04h 05m 09s`) | print time, heaters, fans and air filters: automatic as `1d 04h 05m 09s` or `28:05:09`, or always `min`, `h` or `d` |
| Week starts on | By language | first day of the week in the schedule: by OctoPrint's UI language, Monday or Sunday |
| Currency symbol | `€` | shown with part prices and costs; the maintenance report sends it along with the costs of a print |

The units apply to the navbar menu, the Maintenance tab, the popup and the maintenance
tasks; the task dialog and the air filter editor take intervals in them too. With
*Automatic*, tasks use hours and metres. The stored values don't change, so switching a
unit never moves a task. MQTT and Home Assistant keep seconds and millimetres; Home
Assistant can show another unit per entity.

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

The tab looks and works the same in Spool Manager Extended, Temperature ETA and this plugin. Topics
and payloads are described on the [MQTT](MQTT.md) page. Via MQTT only air filters switched
by hand can be switched.

## Permissions

The plugin adds the permission **Manage maintenance** (by default the admins group, see
OctoPrint's *Access Control*). It is needed to add, change, delete or complete tasks, to
add, install, remove and delete tracked parts, to reset the trips and to switch air filters
run by hand. Adding, changing and deleting air
filters needs OctoPrint's *Settings* permission, like the rest of this dialog. Every
logged-in user sees the counters, the tasks and the parts.

## Export / Import

The tab works on the **database in use**, named at its top. Another one selected in the
Storage tab counts after saving and a restart of OctoPrint. The tab is built the same way in
Spool Manager Extended, Print Job History Extended and Maintenance Manager Pro Plus.

| Export | Content |
| --- | --- |
| CSV file | the *Tasks*, the *Parts* or the *Task history* of this printer, for a spreadsheet or for the CSV import |
| Database file (.db) | a complete copy of the local database (administrators) |
| SQL dump (.sql) | a complete copy of the plugin's tables in the external database, with the data of all printers (administrators) |

| Import | What it does |
| --- | --- |
| CSV Import | **Append** adds the entries of the file; history entries already there (same time and task) are skipped. **Replace** deletes the tasks, the parts or the history of this printer first (administrators) |
| Database File Restore (.db) | replaces all data of this printer by that in a copy of the local database, also one of an older version (administrators) |
| SQL Dump Import (.sql) | replaces all data of this printer by that in an SQL dump of this plugin with the same database scheme version (administrators) |

- Before every import, a backup of the database in use is made and downloaded. If that fails,
  nothing is imported. The backup of an external database holds the data of all printers: for
  users who are not administrators it stays on the server, in
  `data/MaintenanceManagerProPlus/`.
- Replace asks first and names what is deleted. If a file has an error, nothing is imported
  and the data is as before; errors in a CSV file are listed with row and column.
- While the printer is printing or paused, imports are refused. A file may have up to 100 MB.
- The parts cannot be replaced while a task counts on one of them: change or delete that task
  first.
- The database file and the SQL dump replace counters, tasks, history, parts, guides and air
  filters together, since they refer to each other. The printer setup and the maintenance mode
  stay as they are, and so does the data of other printers in an external database. The
  entries get new numbers, with the same consequences as
  [copying the local data](#copying-the-local-data).
- The file must hold data under the name of this instance. A local database also takes a file
  with exactly one other name, to move the data to a new OctoPrint.

### CSV format

- One header row, then one row per entry; separator comma, encoding UTF-8 (files saved by
  Excel as "CSV UTF-8" work too). Empty rows are skipped.
- The columns may be in any order and unknown ones are skipped. Mandatory are `Task Name`,
  `Part Name`, or `Date` and `Task` for the history. The tab lists the columns of the chosen
  content, **Download example CSV** has a value in each.
- Numbers have a decimal point, dates are written like `2026-01-31 14:30:00`. An empty cell or
  a `-` stands for no value.
- Counters have their key as name, like `printTime`, `axisX` or `heater:bed`; a tracked part is
  `part:<name>:extrusion`, an air filter `filter:<name>`. Times are in hours, distances in
  metres.
- Lists are separated by semicolons. A needed part is written like
  `2 x Nozzle 0.4 | part number or link`, a part swap like
  `tool0 | old part | new part | retired`.
- Guides go by their title; one that is not there is left out, and the result names it. If two
  parts, air filters or guides have the same name, the export adds the number, like
  `Nozzle 0.4 #12`.
- A task needs an interval of a counter, an interval in days, or both, as in the dialog. After
  Replace the history belongs to the new task of the same name.
- The use of an installed part counts from *Installed Since* on, as when it is added by hand.
- Counter readings, the guides themselves, air filters, the formatting of notes and earlier
  uses of a part are not in a CSV file. Use the database file or the SQL dump to move everything.

### File names

| File | Name |
| --- | --- |
| CSV files | `MaintenanceManagerProPlus-tasks-K9-20261227-1430.csv`, `…-parts-K9-….csv`, `…-history-K9-….csv` (with the instance name) |
| Example | `MaintenanceManagerProPlus-tasks-example.csv` |
| Database | `MaintenanceManagerProPlus-database-….db`, `…-sql-dump-….sql` |
| Backup before an import | `MaintenanceManagerProPlus-backup-before-import-….db` or `.sql` |
| History report | `MaintenanceManagerProPlus-history-report-K9-….csv`, `.xlsx` or `.pdf`, from the *Task history* sub-tab; it follows the filter and the language and cannot be imported |

## Storage

![Storage tab of the plugin settings with an external MariaDB](../assets/img/settings-database.png)

Where the counters, tasks, parts, guides and history are kept. Every changed setting on
this tab applies after a restart of OctoPrint, since the plugin holds its data in memory
while it runs. Until the restart the tab names the database still in use.

| Setting | Meaning |
| --- | --- |
| OctoPrint Name | The instance name: names this OctoPrint in the database (filled on the first start from OctoPrint's name or the host name). Each instance sharing an external database needs its own. Renaming starts with empty counters, tasks and parts: the data stays under the old name. |
| Use local SQLite3 database | Default. *Database file location* shows the file. |
| Use external database | A MySQL or MariaDB server. You are responsible for its backups. |
| Host, Port, Database Name, User, Password | The external database. The database must exist; the user needs the rights to create and alter tables in it. Only administrators see the password. |
| Test Connection | Tries the settings as typed, before saving, and names the reason if that fails. |
| Trash icon | Deletes the data of this instance in the external database (administrators), [see below](#deleting-the-data-in-the-external-database). |
| Copy Data from Internal DB | Available after a successful test, [see below](#copying-the-local-data). |
| Download icon | Downloads an SQL dump of the external database in use (administrators), as on the [Export / Import](#export--import) tab. |
| Database scheme | Scheme version of the local file and of the external database in use or last tested, with the tasks and history entries of this instance, and the version this plugin needs. Offers the [scheme upgrade](#scheme-upgrades) of an older external database. |

### Local SQLite database

`data/MaintenanceManagerProPlus/maintenanceManagerProPlus.db` inside OctoPrint's base folder
(`~/.octoprint` on OctoPi). It is part of OctoPrint's backup. Before a
[scheme upgrade](#scheme-upgrades) the plugin saves a copy of it in the same folder, named by
scheme version, date and time, like `maintenanceManagerProPlus-backup-V22-20200812-0924.db`.
To go back to an older plugin version, stop OctoPrint and put that copy in the place of the
file. The plugin does not delete these copies.

### External MySQL or MariaDB database

Several OctoPrint instances can share one database, for example one MariaDB for all
printers of a workshop. Each row carries the instance name, so every instance sees and
changes only its own data. The plugin's tables start with `mmpp_`, so the database can be
shared with other plugins such as Spool Manager Extended or Print Job History Extended.

- **Server**: MySQL 5.7.9 or newer, or MariaDB 10.2.2 or newer. The tables are made with
  `utf8mb4`, so notes keep any character. The plugin needs PyMySQL and cryptography, which
  are installed with it. The connection is not encrypted, like the ones of
  Spool Manager Extended and Print Job History Extended: keep the database in a trusted network.
- **Set up**, for example on MariaDB:

  ```sql
  CREATE DATABASE maintenancemanager CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
  CREATE USER 'mmpp'@'%' IDENTIFIED BY 'a-password';
  GRANT ALL PRIVILEGES ON maintenancemanager.* TO 'mmpp'@'%';
  ```

  Enter the connection on the *Storage* tab, test it, save and restart OctoPrint. The
  first start makes the tables.
- **Instance names**: a second running instance with the same name (names differing only
  in case count as the same) does not use the database. It shows *Instance name in use*
  until the other one stops or it gets a name of its own; `octoprint.log` names the host and
  the folder of the other one. A stopped instance frees its name at once; one that was cut
  off frees it after three minutes.
- **Not reachable**: when the database cannot be reached at the start (for example a
  MariaDB on the same Raspberry Pi that starts later), the plugin tries again every
  30 seconds and loads its data once it can. What was counted meanwhile is dropped; it is
  usually only the seconds after a boot. Until then, and while a scheme upgrade waits, no
  counters and tasks go out over MQTT, so Home Assistant keeps the last values (with *Retain
  state messages*) instead of seeing a reset to zero. Later outages lose nothing: the
  counters stay in memory and are saved once the database answers again.
- **Backups**: OctoPrint's backup does not hold an external database. Back it up on the
  server, or download an SQL dump of the plugin's tables (all instances) with the download
  icon next to *Copy Data from Internal DB* (administrators).

### Copying the local data

Select *Use external database*, press *Test Connection*, then *Copy Data from Internal DB*,
confirm, save the settings and restart OctoPrint. Until then the tab shows that a copy is
waiting, and *Undo* takes it back. At the start, before anything is loaded, the plugin
copies this instance's rows from the local file into the external database and reports the
outcome in the settings and as a notice. The local file stays as it is.

- The button stays off, and the tab says why, when the external database already holds
  tasks, history, parts, guides or air filters of the instance name in the dialog, when
  another running OctoPrint uses that name there, when the scheme version differs, and when
  there is no local data. For data in the database in use it does so without a test. The
  counters in the external database are replaced by the local ones. To copy again,
  [delete the data](#deleting-the-data-in-the-external-database) there first.
- To give the instance a new name along the way, for example because another OctoPrint
  already uses the old one in the external database, enter it before pressing *Test
  Connection*. The local data is then copied under the new name.
- The copied rows get new numbers. Every reference is rewritten (task counters, guides,
  part swaps in the history, counter switches, the build plate state), but:
  - Home Assistant entities of parts, air filters and tasks are made anew; their history
    stays with the old entities, and automations that name them need the new ones.
  - A build plate mark with a part number (`mmpp_plate = #12`) in a slicer profile or a
    print file must be changed to the new number. The notice lists the new part numbers.

The copy takes the local data of the name in use when the button is pressed. If OctoPrint
was already restarted under a new name, set `databaseCopySourceName` to the old one in the
plugin settings in `config.yaml` and copy as above. The same way copies the data of a local
name longer than the 191 characters allowed in an external database: give `instanceName` a
shorter one. The copied rows get the new name; the source name is cleared after the copy.

### Deleting the data in the external database

The trash icon asks first, then deletes the counters, tasks, history, parts, guides and air
filters of this instance from the external database described in the dialog, saved or not.
It cannot be undone; for the database in use the download icon makes a backup first.

- The instance name in use counts, not one typed in the dialog but not used yet. Data of
  other names stays. Two OctoPrints with the same name are one instance to the database:
  deleting removes the data of both. It is refused while another running OctoPrint uses
  the name there.
- If that database is in use, the plugin starts over at once, without a restart: every
  counter and trip at zero. This is refused while a print is running or paused.
- If the database in use stopped answering, nothing is deleted, since the dialog may lead
  to the same one: try again later, or restart OctoPrint first.
- The maintenance mode and what was detected about the printer stay as they are.

### Scheme upgrades

The local file is upgraded on its own when the plugin is updated, after a
[copy of it](#local-sqlite-database) was saved; without that copy it is not upgraded. If the
copy or the upgrade fails, the instance shows *Database scheme could not be upgraded* and
which of the two it was. The stored data is kept, but the plugin only reads it: nothing is
saved, counters may show zero, and a maintenance mode that is on stays on. The OctoPrint log
tells the cause, for example a full disk; a restart of OctoPrint tries again.

An external database is not upgraded on its own, since other instances share it: after an
update the instance shows *Database scheme is outdated* and saves nothing until an
administrator presses *Upgrade database scheme* on the *Storage* tab. The browser first
downloads an SQL dump as a backup, and the server saves one to
`data/MaintenanceManagerProPlus/backups/` before it changes anything (no backup, no
upgrade); two instances cannot upgrade at the same time. Update the plugin on every
instance: an instance with an older plugin can only read an upgraded database (*Database
scheme is newer than this plugin*).

## Info

Links to this wiki and names the original maintainers of the plugin.
