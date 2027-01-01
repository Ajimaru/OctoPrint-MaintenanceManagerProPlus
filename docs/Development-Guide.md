# Development Guide

How Maintenance Manager Pro Plus is built and how to work on it. Function-level documentation
generated from the docstrings and JSDoc comments is on the [Code Reference][code-reference]
page.

## Setup

```bash
git clone https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus.git
cd OctoPrint-MaintenanceManagerProPlus
python -m venv .venv && source .venv/bin/activate
pip install "OctoPrint>=2,<3" pytest pre-commit
pip install -e .
pre-commit install               # lint and format hooks, the same ones CI runs

pytest -q                        # Python unit tests
node --test tests/js/*.test.js   # JavaScript unit tests (format, MQTT tab, printer setup)
pre-commit run --all-files
```

`pre-commit run --all-files` reports `don't commit to branch` as **Failed** while `main`,
`master`, `dev` or `testing` is checked out: the `no-commit-to-branch` hook blocks direct
commits to those branches on purpose. Work on a feature branch, or skip that hook for a
one-off check: `SKIP=no-commit-to-branch pre-commit run --all-files`.

Python lines are limited to 90 characters, comments, docstrings and strings included
(`ruff.toml`, `.flake8` and `.editorconfig` agree). The `ruff-check` hook and CI reject
longer lines, and `ruff format` does not wrap comments or strings, so break those by hand:
long strings by implicit concatenation, long dict values in parentheses. `# noqa: E501` is
only for what cannot be broken, such as URLs, long regexes or hex test data.

Every module, public class, function and method needs a docstring, and every named
JavaScript function, class and method a JSDoc block: they are what the
[Code Reference][code-reference] shows. The `check-code-docs` hook and CI reject code
without them; anonymous callbacks passed as object properties (`success:`, `read:`, ...)
are exempt. Check the whole plugin with `python .github/scripts/check_code_docs.py`.

The plugin needs OctoPrint 2.x: `__plugin_check__` refuses to load on 1.x. OctoPrint is
deliberately not a package requirement, so pip never upgrades a 1.x install. The runtime
dependencies are `peewee` (storage), `pymysql` and `cryptography` (external MySQL/MariaDB
database), `openpyxl` and `reportlab` (history export). CI runs the tests on every supported Python version
(3.9–3.15) and builds and loads the plugin.

## Project layout

| Path | Responsibility |
| --- | --- |
| `octoprint_MaintenanceManagerProPlus/__init__.py` | Plugin class: mixins, settings, events, G-code and capability hooks, permission, pushes to browsers and MQTT. |
| `api/MaintenanceManagerProPlusAPI.py` | Blueprint routes and the JSON payloads (counters, trips, tasks, alerts). |
| `DatabaseManager.py`, `models/` | Storage with peewee in SQLite or an external MySQL/MariaDB; tables `mmpp_<model>`, every row with its instance name; state, heartbeat, scheme upgrades. |
| `services/TransferService.py`, `utils/csvdata.py`, `utils/dbdump.py` | Export and import: tasks, parts and history as CSV files (columns, checks, examples), and the reader of SQL dumps. |
| `utils/dbbackend.py`, `utils/dbcopy.py` | MySQL connection (pool, `FOUND_ROWS`, column types), error texts and SQL dump; the copy of the local data with its id rewriting. |
| `services/TrackingService.py` | Counters, job and trips; the one-second timer that saves, publishes and pushes. |
| `services/TaskService.py` | Tasks, task states, history, alerts and the schedule. |
| `services/PrinterSetupService.py` | Printer detection, parts and counters, overrides. |
| `services/FanService.py` | Fan run times from G-code (sent, or in the file of a serial SD print), Moonraker polling or Bambu state; also reads the Klipper objects the air filters and the chamber heater need. |
| `services/FilamentService.py` | Filament changes a Bambu printer without a filament changer reports: its unloading stage. |
| `services/ToolChangeService.py` | Tool changes of a Klipper printer that counts the pickups of its tool heads itself, read with the fan query. |
| `services/PrinterPauseService.py` | Pauses made at a Klipper printer itself, which the Moonraker connector does not report; read with the fan query. |
| `services/ChamberHeaterService.py` | On-time of a chamber heater OctoPrint's temperatures do not carry: a Klipper heater by name or a Panda Breath via OctoPrint-PandaBreath's messages. |
| `services/AirFilterService.py` | Air filters: definitions, their sources' states (fans, heaters, print, Panda Breath via Klipper or plugin messages, the printer's own counter, switch) and which run. |
| `services/JobTravelService.py` | Travel of Bambu and Moonraker prints from the fetched print file, of serial SD prints from their upload's support points; hands the fan commands of SD prints to `FanService`. |
| `services/SdUploadService.py` | Copies uploads to a serial printer's SD card and keeps their support points and fan commands (`<data>/sduploads/`). |
| `services/TemperatureListener.py` | Printer callback feeding heater times (works with every connector); repeats steady temperatures on the one-second tick. |
| `services/PartService.py`, `utils/parts.py` | Tracked parts: stock, installs, removals, their places and what each counted. |
| `services/GuideService.py`, `utils/guides.py` | Guides: links to manuals and support documents, linked from tasks and parts. |
| `services/BuildPlateService.py`, `utils/buildplate.py`, `utils/slicerplate.py` | Build plate check: which plate a print file asks for (slicer plate type, `mmpp_plate` mark), compared with the installed plates; warning or swap (`<data>/buildplate.json`). |
| `services/MqttService.py` | Publishing through OctoPrint-MQTT, Home Assistant discovery. |
| `services/MaintenanceModeService.py`, `utils/printstart.py` | Maintenance mode: its state and which API requests load a file or start a print. |
| `utils/odometer.py` | Axis and extruder travel from `G0`–`G3`, tool and filament changes from `T<n>` (derived from OctoPrint's G-code interpreter). |
| `utils/gcodefile.py` | Follows a print file (or a 3mf plate) up to a byte offset or layer. |
| `utils/sdprint.py` | Support points of an SD upload; maps the offset on the card to the travel. |
| `utils/tasks.py`, `utils/forecast.py` | Task progress and status; due dates and projections. |
| `utils/logexport.py` | Task history export: CSV, XLSX (openpyxl) and PDF (reportlab) files from the log entries; the browser sends column names and counter units. |
| `utils/heatertime.py`, `utils/fantime.py`, `utils/filtertime.py`, `utils/headusage.py`, `utils/trips.py` | Heater, fan, air filter, tool head and trip bookkeeping. |
| `utils/printersetup.py`, `utils/moonraker.py` | Detection rules per connector. |
| `utils/mqttcore.py`, `utils/mqttpayloads.py`, `utils/hadiscovery.py` | Shared MQTT core, payloads, discovery config. |
| `templates/` | Navbar menu, Maintenance tab with dialogs, settings tabs. |
| `static/js/MaintenanceManagerProPlus.js` | Main view model: tab, navbar, dialogs, schedule, alerts, popup. |
| `static/js/MaintenanceManagerProPlus-*.js` | API client, formatting helpers, printer setup tab, Parts and Guides sub-tabs, shared MQTT tab and shared Export / Import tab (`-transfer.js`). |
| `static/js/settings_help.js`               | The "?" icons with help texts in the settings (`help()` macro in the template).                |
| `tests/`, `tests/js/` | pytest and `node --test` suites. |
| `docs/original-readmes/` | Archive of the upstream READMEs (not synced to the wiki). |
| `translations/`          | Babel catalogs (see `translations/README.txt`).           |

## Architecture

```mermaid
flowchart LR
    subgraph octoprint["OctoPrint"]
        gcode["G-code sent hook"]
        temps["Temperature callback"]
        events["Events<br/>print started / paused / done"]
        caps["M115 capability report"]
    end
    gcode --> tracking["TrackingService<br/>counters · job · trips"]
    gcode --> fans["FanService"]
    temps --> tracking
    temps --> fans
    fans --> tracking
    fans --> filters["AirFilterService"]
    temps --> filters
    plugins["Plugin messages<br/>OctoPrint-PandaBreath"] --> filters
    filters -->|"1 s tick"| tracking
    fans --> pickups["ToolChangeService"]
    pickups --> tracking
    fans --> pauses["PrinterPauseService"]
    pauses --> tracking
    fans --> chamber["ChamberHeaterService"]
    plugins --> chamber
    temps --> chamber
    chamber -->|"1 s tick"| tracking
    events --> tracking
    caps --> setup["PrinterSetupService"]
    setup -->|"active counters"| tracking
    tracking -->|"1 s tick"| db[("SQLite<br/>at most once a minute")]
    tracking -->|"1 s tick"| tasks["TaskService<br/>states · alerts"]
    tasks --> db
    tracking -->|"plugin message"| ui["Browser<br/>navbar · tab · popup"]
    tasks -->|"plugin message"| ui
    tracking --> mqtt["MqttService"]
    tasks --> mqtt
    mqtt --> broker["OctoPrint-MQTT<br/>→ broker / Home Assistant"]
    ui -->|"REST"| api["Blueprint API"]
    api --> tasks
    api --> setup
```

- **One timer:** `TrackingService` runs a `RepeatedTimer` every second. Each tick saves
  changed counters (at most once a minute, at once on pause, end and shutdown), publishes
  via MQTT within the minimum interval, pushes changed counters to the browsers and lets
  `TaskService` check task states and alerts, since the day intervals move with the time.
- **Pauses:** the Bambu connector sends neither `PrintPaused` nor `PrintResumed`, reports a
  resumed print as `PrintStarted` again and no end at all for a print cancelled during a
  pause. `TrackingService.notePrinterState` therefore follows `PrinterStateChanged`:
  `PAUSED` pauses, a start while paused resumes, and `PAUSED` straight to `OPERATIONAL`
  ends the print as cancelled. A print that goes idle before it printed (the dialog for the
  print options) is suspended, and the next start goes on with it. Until the printer prints,
  the connector may also report the end of the print before: such an end books no travel, and
  the next start of the same file is not counted as another print. An end more than a minute
  after the start may be a real one, so only a start within a minute after it goes on with
  that print. `CANCELLING` stops the clock, since the Moonraker connector reports the
  end only once the printer rests. That connector does not report a pause made at the
  printer itself either: `PrinterPauseService` follows Klipper's `print_stats.state` with
  the fan query, every five seconds, and leaves the pauses OctoPrint reports alone.
- **Lines sent again:** when a serial printer asks for a line again, OctoPrint calls the
  G-code sent hook for it once more. Such a line is told by its `tags` only: they are `None`,
  while every other line has at least an empty set. It is skipped, as it was counted the
  first time. Counted twice, a relative move would double and an arc would add a full circle.
- **First tool of a print:** a print selects its first tool itself, which is no tool change.
  The hook therefore calls `TrackingService.notePrintBegins` for a line tagged
  `trigger:comm.start_print`, which OctoPrint sends ahead of the file, and the tool of the
  print before is forgotten. `PrintStarted` is too late for that: when it is handled, the
  first lines are sent already, usually with the first `T<n>` among them.
- **`G90`/`G91` and the extruder:** whether they switch it between absolute and relative as
  well depends on a serial printer's firmware and is OctoPrint's own setting
  (`feature.g90InfluencesExtruder`). It is read at the start and after every change of the
  settings and applies to streamed prints and new uploads to the SD card. Files from a
  Klipper or Bambu printer do not follow it; Klipper never switches the extruder.
- **Files of a Bambu printer:** the connector's library reads files at the print start on the
  thread that also keeps the MQTT connection alive, and the printer serves hardly more than
  one transfer at a time. `JobTravelService` therefore waits `BAMBU_START_DELAY` before it
  fetches the print file; nothing is lost, as the travel is caught up from the layer. The
  connector names a print by its file only and reports a print from a folder as started
  twice, the second time without that folder; `TrackingService.file` keeps the path of the
  first start. A path the printer refuses is not asked for again: `utils/printerfiles.py`
  then looks for the newest file of that name in the connector's listing.
- **Counters by key:** `printTime`, `powerOnTime`, `prints`, `axisX`, `axisY`, `axisZ`, `extrusion` (first tool
  head), `extrusion:tool<n>` (further heads), `toolChanges:tool<n>`, `filamentChanges`,
  `heater:<name>`, `fan:<id>`, `motor:<id>`, `filter:<id>`. The printer setup decides which
  keys are active; inactive counters keep their value. Per-head values are lists indexed by
  head, stored as one row per head in `mmpp_toolcountersmodel` (database scheme 9).
- **Print time and prints per tool head** (database scheme 23): with several heads on a
  serial or Moonraker connection (`printersetup.countedHeads`) the snapshot has the lists
  `toolPrintTime` and `toolPrints`, and `utils/tasks.triggerValues` the keys
  `printTime:tool<n>` and `prints:tool<n>`. They are no task counters; only the parts at a
  head use them. `HeadUsage` shares the print time out by the extrusion of each head: for a
  streamed print from the lines sent, once per tick, else with each `addTravel`. Where a
  head's value is missing, the whole printer's stands for it (`utils/tasks.flatValue`,
  `counterValue`): on other printers, and in every baseline and usage day from before. The
  heads therefore start with the totals of the whole printer, so no part has to be
  converted. These hold a running print and its time so far, so a head that is added during
  a print counts that print only once.
- **Filament changes** come from the slot changes in the print file. On a Bambu printer
  known to have no filament changer (`printersetup.countsUnloading`), `FilamentService`
  counts each time the connector's `stage_id` turns to unloading instead, and the counter
  belongs to the tool head, with several heads to the whole printer. The snapshot's
  `filamentChangesCounted` tells whether the printer setup counts them at all.
- **Tool changes the printer counts itself:** some firmware keeps `switch_count` in
  Klipper's `extruder`, `extruder1`, … objects. It goes up with every pickup, whatever asked
  for it, and survives restarts. The field is read on every Klipper printer with several
  tool heads; the printer counts itself as long as its last answer had such numbers
  (`ToolChangeService.isCounting`), whatever its model. `ToolChangeService` books what they
  went up by since the last reading; the first reading of a printer and a number that went
  back are only a new start. The last numbers are kept in memory with the printer's address,
  not with the connection, so a lost connection costs nothing. `JobTravelService` leaves the
  tool changes of the print file out while the printer counts, or they would count twice.
  Without the numbers the print file counts them. `PrinterSetupService.payload` hands this on
  as the fact `toolChangeCounter`, for the note `printerCounter`.
- **Power-on time** (database scheme 22): `powerOnTime` in `mmpp_countersmodel` adds up the
  time between two ticks at which `printer.is_operational()` was true
  (`TrackingService.processConnection`). While no print runs the snapshot follows in steps
  of `POWER_ON_STEP`, so an idle printer causes no push every second and no write every
  minute; the database gets the exact value.
- **Counters added later:** `DatabaseManager.loadUsageBaseline` names the counters the
  oldest usage day of the window lacks (`added`), and `utils/forecast.usageRates` averages
  them from their first stored day.
- **Air filters:** `mmpp_airfiltermodel` (database scheme 11) holds each filter's
  definition, its seconds, the switch of a filter run by hand and the last reading of the
  printer's own counter. A deleted filter keeps its row (`deleted` set), so its id is never
  given again. `AirFilterService` only stores what its sources report (fan speeds, the
  temperature update, Klipper's `panda_breath` and `purifier` objects from the same query
  as the fans, OctoPrint-PandaBreath's `status` messages via `register_message_receiver`)
  and works out which filters run on the one-second tick, before the save. Klipper's state
  of a Panda Breath wins over the plugin's, which does not learn what Klipper switches.
- **Steady temperatures:** Klipper reports a temperature only when it changes, so a printer
  that holds its temperatures sends no update for minutes. `TemperatureListener.repeat`
  hands OctoPrint's current temperatures on again after `REPEAT_AFTER` seconds of silence
  while the printer is connected; without it `HeaterTime.MAX_GAP` would cut the heater time
  and the air filters would take the temperatures for stale.
- **Chamber heater:** `heater:chamber` counts the heater picked in the printer setup
  (`printersetup.chamberHeaterSource`). A heater OctoPrint reports comes with the
  temperature updates; a Klipper `heater_generic` picked by name (its `target` joins the
  fan query) or a Panda Breath of OctoPrint-PandaBreath is handed on by
  `ChamberHeaterService` on the one-second tick, and the temperature updates then leave
  `chamber` out. `HeaterTime` keeps an interval per source, so neither closes the other's.
- **Task parts:** tasks and history entries keep their parts as a JSON list in a
  `parts` column (database scheme 14); a damaged list reads as empty.
- **Tracked parts:** `mmpp_partmodel` (database scheme 15) holds each part: name, `ref`,
  notes, `status` (`stock`, `installed`, `retired`), `place` while installed and its
  install `periods` as JSON. An open period keeps the counters of its start (`baseline`,
  flat like `utils/tasks.triggerValues`, so a past installation date reads them from the
  usage days); a closed one keeps the full difference (`delta`) and what its place counted
  (`metrics`). A part's totals add the closed periods' metrics to the open period, by
  place-independent metric (`printTime`, `heaterTime`, `extrusion`, `travel`, `fanTime`,
  `toolChanges`, `filamentChanges`, `prints`; see `utils/parts.placeMetrics`). Tasks count on them as
  `part:<id>:<metric>`: `TaskService` adds the totals to the counters as `partMetrics`, a
  part task counts from the installation (reference 0), stops with a retired or deleted
  part and is projected from the rate of the part's place. A deleted part keeps its row
  (`deleted` set), so its number is never given again. A swap writes both parts, moves the
  tasks on the old part (`reference` 0) and, from *Done*, the task and its history entry
  (`partSwap` column of `mmpp_maintenancelogmodel`) in one transaction.
- **Part quantity** (database scheme 21): `quantity` in `mmpp_partmodel`, above 1 only for a
  part never installed that is no build plate (`utils/parts.quantityErrors`). Installing from
  such an entry, also with a *Done* swap, lowers it by one and creates the installed piece as
  a new part (`PartService._planEnter`) in one transaction. MQTT, the print report and the
  task counters only know installed or used parts, so they are always one piece. The spares of
  an installed or used part are the unused entries of the same name and part number
  (`utils/parts.sparesOf`, nothing stored); `PartService.create` and `update` add,
  change or delete their entry in the transaction that writes the part.
- **Part prices** (database scheme 18): `vendor`, `purchasedAt` (Unix time), `price`,
  `lifetime` and `lifetimeMetric` in `mmpp_partmodel`. The expected life is stored in the
  metric's raw unit (seconds, millimetres, count). `utils/parts.wearCost` spreads the
  price evenly over it; use beyond the life costs nothing, so a part's costs never add up
  to more than its price. A part made by a *Done* swap takes over vendor, price and life.
- **Prints and build plates** (database scheme 16): `prints` in `mmpp_countersmodel`
  counts the prints started; `TrackingService.startTracking` adds one after the job's
  baseline is taken, so the job, the trips and the parts count it (metric `prints`). A part's
  `bedTypes` (JSON list) makes it a build plate. The bed place is always offered, heated or
  not; a plate counts wherever it is installed. At print start `BuildPlateService` reads
  the plate from the file the plugin has anyway: OctoPrint's own file on a serial printer
  (its own thread), the upload of an SD print (`SdUploadService` keeps it with the
  analysis) and the file `JobTravelService` fetches on Bambu and Moonraker.
  `utils/slicerplate.py` reads 512 KB at both ends of the G-code: `curr_bed_type` (ignored
  with `support_multi_bed_types = 0`), the mark line `; mmpp_plate = …` and the mark in the
  notes. `utils/buildplate.match` lets the slicer's type win and the mark pick among the
  plates of that type. A swap (`PartService.swapPlate`, at the old plate's place, else the bed) closes and opens the periods with
  the job's baseline and start time. The last detection and an open warning live in
  `<data>/buildplate.json`, so the warning survives a restart.
- **Who did it** (database scheme 19): `user` in `mmpp_maintenancelogmodel` names the
  OctoPrint user who marked a task done; older entries have none. The history search
  filters dates and tasks in SQL and matches the text in Python, since the parts are
  stored as JSON with escaped characters.
- **Maintenance mode:** `mmpp_maintenancemodemodel` (database scheme 12) holds one row
  per instance: `active`, `since` (the last switch) and `user`. OctoPrint has no hook to
  refuse a file or a print start, so the plugin blocks three ways: a `before_request`
  handler answers `409` to the API requests `utils/printstart.py` names, `on_after_startup`
  wraps `printer.set_job` and `printer.start_print` (every load and start from OctoPrint,
  print after select included, ends there; `set_job(None)` passes), and in the browser the
  view model wraps `enablePrint` and `titlePrintButton` of `printerStateViewModel` and
  `enableSelect`/`enablePrint`/`enableSelectAndPrint` of `filesViewModel` before binding, so
  the buttons grey out; `onBeforeFileLoad` and `onBeforePrintStart` show a dialog as a
  fallback (another plugin's dialog returning `false` first would hide it). What the printer
  itself loads or starts stays inside its connector and is allowed.
  The other way round, `MaintenanceModeService.set` calls `beforeOn` before the mode goes
  on: it raises `JobLoaded` while a print runs or a file is loaded, or unloads the file when
  asked to. A running print is checked before unloading, as `is_ready()` of the Moonraker
  connector is true while it prints.
- **Display units:** the server only ever sends seconds, millimetres and counts.
  `MaintenanceManagerProPlus-format.js` formats them in the units of the settings
  `distanceUnit`, `extrusionUnit` and `timeUnit` (`fixedUnit`, `formatFixed`,
  `taskUnit`); task intervals are converted on entry and stored raw.
- **Status thresholds:** `utils/tasks.py` marks a task `soon` from 90 % (`SOON`) and `due`
  from 100 %; a task's progress is the higher of its counter and day triggers.
- **Robust storage:** an unreadable database is renamed to `.damaged-<date>` and a new one
  started; while the stored counters cannot be read, nothing is written.

## Hooks and events

| Hook or event | Used for |
| --- | --- |
| `octoprint.comm.protocol.gcode.sent` | travel (odometer) and serial fan states |
| `octoprint.comm.protocol.firmware.capability_report` | extruder count, chamber heater and SD card from `M115` |
| `octoprint.filemanager.preprocessor` | copy of G-code uploads while the printer's storage cannot hand files back (serial SD card) |
| `octoprint.access.permissions` | the permission *Manage maintenance* (`MANAGE`, admins by default) |
| `octoprint.plugin.softwareupdate.check_config` | update check against the GitHub releases |
| `octoprint.server.api.before_request` | `409` for file loads and print starts through the API in maintenance mode |
| `octoprint.events.register_custom_events` | the events `plugin_MaintenanceManagerProPlus_maintenance_mode_changed` and `plugin_MaintenanceManagerProPlus_job_maintenance_report` |
| `Connected`, `Disconnected`, `PrinterProfileModified` | printer detection, fan polling, air filter sources |
| Plugin messages of other plugins (`register_message_receiver`) | OctoPrint-PandaBreath's status for the air filters and the chamber heater |
| `PrintStarted`, `PrintPaused`, `PrintResumed`, `PrintDone`/`Failed`/`Cancelled` | job tracking, travel from the print file, the print start warning and the notice of a print started in maintenance mode |

### Job maintenance report

When a print ends (done, failed or cancelled), the plugin fires
`plugin_MaintenanceManagerProPlus_job_maintenance_report` once, for other plugins such as
Print Job History Extended to keep with the job:

| Field | Content |
| --- | --- |
| `apiVersion` | `1`; raised when a field changes meaning |
| `job` | `path` and `origin` of the print file, `status` (`success`, `failed`, `canceled`) |
| `startedAt`, `endedAt` | Unix timestamps of the job |
| `counters` | what the print counted, in the form of the job column of `GET /counters` (seconds, millimetres); with several tool heads counted apart also `toolPrintTime` and `toolPrints`, lists by head |
| `tasks` | open tasks the print moved: `id`, `name`, `counter`, `before` and `after` with `progress`, `status` and `counterProgress` |
| `parts` | tracked parts installed at the end of the print with what it added: `id`, `name`, `ref`, `place`, `metrics` (only values above zero), and `cost` for a part with a price and an expected life: its share of the price by what the print added to its life metric; reports from before scheme 15 have none |
| `partsCost`, `currency` | only when a part has a `cost`: their sum and the currency symbol of the settings |
| `buildPlate` | the plate the print file asked for, `null` when unknown or not read yet: `bedType`, `plateRef`, `refSource` (`gcode`, `notes`), `slicer`, `status` (`match`, `mismatch`, `ambiguous`, `unknown`, `none`) and `partId` |

In the browser, `window.MaintenanceManagerProPlusReport.text(report)` turns a report into
translated plain text with the user's display units. Travel that a Bambu or Moonraker
printer books after the end of the print, once its file is downloaded, is not in the report.
| `FileAdded`, `FileRemoved`, `TransferFailed` | SD uploads: analyse the copy of a file sent to the card, drop it when it is gone |

## REST API

All routes are under `/plugin/MaintenanceManagerProPlus`.

`GET /plugin/MaintenanceManagerProPlus/counters` (logged-in users) returns the raw counters
in seconds and millimetres, the tracking start as a Unix timestamp:

```json
{
  "counters": {
    "trackingStarted": 1764347000.0,
    "printTime": 3600,
    "powerOnTime": 9000,
    "axisX": 1110.0,
    "axisY": 670.0,
    "axisZ": 12.4,
    "extrusion": [152.3],
    "toolChanges": [0],
    "filamentChanges": 0,
    "prints": 42,
    "heaterTime": {"bed": 5400, "tool0": 4000},
    "fanTime": {"fan0": 3000, "hotend0": 4100},
    "filterTime": {"1": 7200}
  },
  "trips": {
    "job": {"startedAt": 1764421320.0, "endedAt": 1764421920.0, "running": false, "counters": {"printTime": 600, "...": "..."}},
    "a": {"startedAt": 1764403200.0, "counters": {"printTime": 1200, "...": "..."}},
    "b": {"startedAt": 1764347000.0, "counters": {"printTime": 3600, "...": "..."}}
  },
  "active": ["printTime", "powerOnTime", "prints", "axisX", "axisY", "axisZ", "heater:tool0", "extrusion", "heater:bed", "fan:fan0", "fan:hotend0"],
  "fans": [
    {"id": "fan0", "role": "part", "tool": 0, "assumed": false},
    {"id": "hotend0", "role": "hotend", "tool": 0, "assumed": true}
  ],
  "filters": [
    {"id": "1", "name": "HEPA", "place": "lid", "source": "manual", "ref": null, "manual": true, "running": true}
  ],
  "partMetrics": {"3": {"printTime": 72000.0, "heaterTime": 81000.0, "extrusion": 1250400.0}},
  "maintenanceMode": {"active": false, "since": 1764421920.0, "user": "admin"}
}
```

`trips` holds the job (`null` before the first print) and the trips `a` and `b`, each with
the counters as above but without `trackingStarted`. `active` lists the counted keys of the
[printer setup](Configuration.md#printer-setup) (see the counter keys above); the UI leaves
the others out. `fans` lists every fan of the
printer setup with its role (`part`, `hotend`, `aux`, `chamber` or `other`) and tool head,
which name the fans in the UI. `filters` lists the air filters with their source (`fan`,
`heater`, `print`, `pandaBreath`, `printerCounter` or `manual`, and `ref` naming the fan or
heater), `manual` (the switch, `null` for other sources) and whether each one `running`.
`partMetrics` holds the totals of every tracked part by its number.
Changes reach the browser as plugin messages with the same `counters`, `trips`, `active`,
`fans` and `filters`, at most once a second. With the
*Manage maintenance* permission, `POST /trips/<a|b>/reset` starts a trip from zero again and
answers with the new `trips`; an unknown trip gives `404`.

`GET /plugin/MaintenanceManagerProPlus/tasks` returns the maintenance tasks with their state,
the counters a task can use and whether the user may manage tasks. A completed one-time task
has a `completed` timestamp and no `state`. Intervals are in the
counter's unit (seconds, millimetres or a count), `since` is a Unix timestamp; `progress` is the share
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
      "notesDelta": "",
      "notesHtml": "",
      "parts": [{"name": "Nozzle 0.4", "quantity": 1.0, "ref": "E3D-V6-04"}],
      "guides": [1],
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
  "availableCounters": ["printTime", "powerOnTime", "prints", "axisX", "axisY", "axisZ", "extrusion", "heater:bed", "heater:tool0"],
  "canManage": true
}
```

With the *Manage maintenance* permission: `POST /tasks` adds a task (`name`, `counter`
or `null`, `interval`, `intervalDays`, `durationMinutes`, `notes`, `parts`, `guides`, `recurring` and `alerts`
(both default `true`), optional `lastDone` as a Unix timestamp; a `counter` without
`interval` counts as none, so `intervalDays` alone is enough), `PUT /tasks/<id>` changes one
(a `PUT` without `guides` keeps them), `DELETE /tasks/<id>` deletes one,
`POST /tasks/<id>/done` (optional `note`, `doneAt`, `parts`) marks one as done and
`POST /tasks/<id>/repeat` brings back a completed one-time task. A note is plain text
(`notes`, `note`, at most 2000 characters) with optional formatting: `notesDelta`/`noteDelta`
is the editor document (a Quill delta as JSON) and `notesHtml`/`noteHtml` its HTML, which
the server reduces to the editor's formatting (bold, italic, underline, colours, lists, links
to web and mail addresses, opening in a new tab). `parts` is a list of at most 30 objects
with `name` (required, at most 100 characters), `quantity` (above 0, at most 10000, default
1) and `ref` (part number or link, at most 300 characters); a missing list is empty. On
*done*, `parts` are the parts used: without it the entry takes the task's list, `[]` means
none; the task's own list stays. `guides` is a list of at most 20 guide ids (see Guides
below); an unknown id gives `400`. Each answers with the new
task list; invalid input gives `400` with an `errors` list. *Done* keeps the OctoPrint user
who marked it in the entry's `user`.

`GET /log` returns one page of the history, newest first. Parameters: `limit` (1–500,
default 100), `offset`, `q` (text in the task name, note, user, parts and swapped parts,
case ignored), `task` (`id:<task id>`, or `name:<name>` for entries without a task id),
`from` and `to` (Unix timestamps, entries done in `[from, to)`); a bad value gives `400`.
Each entry has `counter`, `counterUsed` and `secondsUsed` (what the task used since it was
last done), `parts` (the parts used), `partSwap`, `user` and `recurring`. The answer also
carries `total` (entries matching the filter), `tasks` (one `{key, name}` per logged task,
the newest name, for the filter), `repeatable` (task id → id of the newest entry of each
completed one-time task) and `counterKeys` (the trigger counters the log names).

`POST /log/export` answers with the filtered history (same `q`, `task`, `from`, `to`; at
most 10000 entries) as a file download. The JSON body holds `format` (`csv`, `xlsx` or
`pdf`), `texts` (column names and title, in the browser's language) and `counters`
(`{key: {label, unit, factor}}`: the divisor turns the stored seconds or millimetres into
the unit), so the export shows the counters like the task list. Text cells that start like
a spreadsheet formula (`=`, `+`, `-`, `@`) are stored as text. Task changes reach the browser as plugin messages with a `tasks`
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
`kinematics`, `filamentChanger`, `externalChamberHeater` and `airFilter`), `chamberHeater`
(the stored `override`, the `detected` choice, the `choices` this printer offers, Klipper's
`heaters` by kind, and the one in use: `value`, `kind`, `name`, `manual`, `missing`,
`external`), `fans`, the
`parts` with their counters (`key`, `available`, `reason`, `defaultOn`, `enabled`, `tasks`;
fans also `assumed`) and
`warnings` where printer and printer profile differ. `airFilters` holds the `filters`, the
`choices` (fans and heaters a filter can follow, and which other sources this printer
offers), the `suggestions` of detected filters and `printerCounterSeconds`, the printer's
own count used to prefill a new filter. The `parts` end with `airFilter`, one counter
`filter:<id>` per filter with its `filter` and the note `sourceMissing` when its source is
gone. `POST /printersetup/detect` reads the connected printer again and returns the same.

Air filters (settings permission; answers with the printer setup as above): `POST
/filters` adds one (`name`, `place`, `source`, `ref`; optionally `replaceAfterHours`,
`alreadyRanHours` and `taskName` for a recurring replacement task, which also needs *Manage
maintenance*; the answer adds `id`, `taskId` and `taskErrors`), `PUT /filters/<id>` changes
name, place and source, keeping the run time, and `DELETE /filters/<id>` deletes one with
its run time. With *Manage maintenance*, `POST /filters/<id>/manual` with `{"on": true}`
switches a filter run by hand and answers with `filters`. Invalid input gives `400`, an
unknown filter `404`, unreadable stored counters `409`.

Tracked parts: `GET /parts` (logged-in users) answers `parts`, `places` (each `key` with
the `metrics` it counts) and `canManage`. Each part has `id`, `name`, `ref`, the note
fields, `status`, `place`, `lastPlace`, `installedAt` (open period), `added`, `periods`
(`place`, `from`, `to`, `metrics`, and for a closed period `out`: `stock`, `retired`,
`moved` or `null` when unknown, and `replacedBy`: the id of the part installed at that
place at that moment, else `null`), `totals` by metric and `metrics`, the ones shown,
`vendor`, `purchasedAt`, `price`, `lifetime`, `lifetimeMetric` and `writtenOff`
(`share` of the life used, value `left`; `null` without price and life). With
*Manage maintenance*: `POST /parts` adds one (`name`, `ref`, notes; optional `place` to
install it and `installedAt` as a Unix timestamp; the answer adds `id`), `PUT /parts/<id>`
changes name, `ref`, notes and the purchase fields (a `PUT` without one keeps it),
`DELETE /parts/<id>` deletes one, `POST
/parts/<id>/install` installs or moves one (`place`, optional `replaces` with
`replacedTo` `retired` or `stock` and `moveTasks`; a part from stock takes `installedAt` as
a Unix timestamp, read like a new part's; the replaced part leaves at that moment; the
part's own periods from then on, and one at the same place running at that moment, are
dropped) and `POST /parts/<id>/remove` with
`{"to": "stock"}` or `"retired"` takes one out. `POST /tasks/<id>/done` takes an optional
`swap`: `out` (an installed part), `in` (a part in stock, or `"new"` for a new part with
the old one's name, `ref`, plate types, vendor, price and expected life) and `outTo`; the history entry keeps it as `partSwap`
(`place`, `outTo`, `out` and `in` with `id` and `name`). Each part change answers with
the parts as `GET /parts`; invalid input or a state that does not allow it gives `400`, an
unknown part `404`, unreadable stored counters `409`. Parts carry `quantity`, the pieces of
an unused entry: `POST` and `PUT /parts` take a whole number from 1 to 999 (a `PUT` without it
keeps it); `install` and a *done* `swap` take one piece from an entry with several, which gets
a new `id`. `PUT /parts` of an installed or used part that is no build plate, and `POST
/parts` of one with a `place`, also take `spares`, the unused pieces of the same name and
part number to have in stock (0 to 999; `400` when they are in several entries). For an installed
part both take `morePlaces`, a list of at most 19 places where further pieces are installed
since `installedAt` (`PUT`: `moreInstalledAt`); each becomes a part with its own `id`. `PUT`
takes `installedAt` as the corrected date of the part (`PartService._planStart`): the end of
the part it replaced moves along, and `reference` of the tasks on both by what their totals
changed. Parts carry `bedTypes`, the slicer
plate types of a build plate; `POST` and `PUT /parts` take them (a `PUT` without them keeps
them), and `GET /parts` adds `knownBedTypes`, the plate types of OrcaSlicer and Bambu Studio.
Parts also carry `guides`, guide ids like a task's; `POST` and `PUT /parts` take them (a
`PUT` without them keeps them).

Guides: `GET /guides` (logged-in users) answers `guides`, `kinds` (`maintenance`,
`support`, `manual`, `video`, `other`) and `canManage`. Each guide has `id`, `title`, `url`,
`kind` and the note fields. With *Manage maintenance*: `POST /guides` adds one (`title`, at
most 100 characters, `url`, at most 500, `kind`, default `manual`, and notes; the answer
adds `id`), `PUT /guides/<id>` changes one and `DELETE /guides/<id>` deletes one and takes it
off every task and part. A `url` without a scheme gets `https://`; anything but a web
(`http`, `https`) or mail (`mailto`) address gives `400`. Each answers like `GET /guides`;
an unknown guide gives `404`.

Build plates: `GET /buildplate` (logged-in users) answers `buildPlate`: `mode`
(`off`, `warn`, `swap`), `slicerType`, `installed` (the installed plates: `id`, `name`,
`bedTypes`), `lastDetected` (as the report's `buildPlate`, with `startedAt`, `path`,
`installedIds` and `conflict`), `mismatch` (the open warning: `lastDetected` plus
`expected` and `installed` with `id` and `name`, else `null`; `expected` is `null` with the
status `unknown`, when no plate fits the file) and `knownBedTypes`.
`POST /buildplate/dismiss` (*Manage maintenance*) closes the warning for everyone. `GET
/printersetup` carries the same `buildPlate`.

Maintenance mode: `GET /maintenancemode` (logged-in users) answers `maintenanceMode`
(`active`, `since` as a Unix timestamp of the last switch, `user`) and `canManage`; the
same `maintenanceMode` is part of `GET /counters`. `POST /maintenancemode` with
`{"on": true}` switches it (*Manage maintenance*, else `403`; anything but a boolean gives
`400`) and answers with `maintenanceMode`. While a print runs or a file is loaded it answers
`409` with `errors` and `job` (`printing`, `file`) and the mode stays off; `"unload": true`
(also needs `FILES_SELECT`, else `403`) takes a loaded file out first, never that of a
running print. While the mode is on, print starts through OctoPrint's API answer `409` with
`{"error": "Maintenance mode is on: print starts are blocked"}`, file loads with
`{"error": "Maintenance mode is on: loading files is blocked"}`.

Database: `GET /database` (*Settings*) answers `database` (as in `GET /counters`: `external`,
`status` — `ok`, `connecting`, `upgradeNeeded`, `newer`, `nameInUse` or, for the local
database, `upgradeFailed` —, `error` (why it is not reachable or was not upgraded),
`pluginScheme`, `databaseScheme`, `instanceName`, `host`, `name`, `fileLocation`,
`restartRequired`, `copyRequested`, `copyResult`), `own` (number of `tasks`, `parts` and `history`
entries of this instance in the database in use, `null` if it cannot be read), `local` (what a
copy would take from the
local file: `instanceName`, the name in use or `databaseCopySourceName`, `exists`, `scheme`,
`rows` of that name by table, and `error` if it cannot be read), `external` (`rows` of this
instance in the external database, `null` without one) and `canAdmin`. Other instances
sharing the database are not listed. `POST /database/test` (*Settings*) tries the `database*`
settings in the body (without `databasePassword` the stored one) for its `instanceName`
(without one the name in use) and answers `success`, `error`, `serverVersion`, `charset`,
`scheme`, `instanceName`, `rows` (of that name, by table) and `nameInUse` (another running
OctoPrint has that name there). `POST /database/delete` (*Admin*) takes the same settings,
deletes the data of the instance name in use from that database and answers
`deletedRowCount`; `400` with the reason if it cannot be reached or the database in use
stopped answering, `409` for the database in use while a print is running or paused.
`POST /database/upgrade` (*Admin*) upgrades the external scheme (`from`, `to`; `409` while
another instance upgrades). `GET /database/dump` (*Admin*) downloads an SQL dump of the
plugin's tables. Requests that read or write while the database is not usable answer `503`
with `errors` and `database` (the status), and so does deleting from a database with another
scheme or while another running OctoPrint has the name there.

Export and import: `GET /export/<kind>` (*Settings*; `tasks`, `parts` or `history`) downloads
a CSV file, `/export/<kind>/example` one with a value in every column, `GET /export/database`
(*Admin*) the local database. `POST /import/backup` (*Settings*) saves a backup of the database
in use on the server and answers `fileName` and `downloadable`; `GET /import/backup/<name>`
downloads it. `POST /import/csv` (form fields `file`, `kind` and `mode`: `append` with
*Settings*, `replace` with *Admin*) answers `imported`, `skipped` and `warnings`, or `400` with
`errors`: a summary, then one text per row error. `POST /import/database` and
`POST /import/dump` (*Admin*, `file`) replace the data of this instance and answer `tasks`,
`parts` and `history`. All of them answer `409` while a print is running or paused.

### Storage design

- SQLite is opened as before; an external database through a `PooledMySQLDatabase` with
  `CLIENT.FOUND_ROWS` (the update-else-insert paths need matched, not changed rows),
  `utf8mb4` and the column types `DOUBLE`, `DATETIME(6)` and `LONGTEXT`.
- An external database is created and upgraded under a MySQL `GET_LOCK`. Upgrades there run
  only by hand; each step must be safe to run again (MySQL commits table changes at once),
  and the version is written after each one. New columns should be nullable, so older
  plugins keep working where possible; an instance with an older plugin is read only on a
  newer scheme anyway.
- `mmpp_instancemodel` holds one row per instance name with a heartbeat (server time) every
  60 seconds; a name is free when its instance signed off or was silent for 180 seconds.
- The local file is upgraded at the start, in one transaction and after a copy of it. If
  either fails, its state is `upgradeFailed` until the next start: readable, as an unknown
  maintenance mode blocks every print start, but not writable, as a task marked as done
  would start from counters that could not be loaded.
- `DatabaseManager` raises `DatabaseUnavailable` for reads while the database is not
  usable and for writes unless its state is `ok`. A timer retries an unusable external
  database every 30 seconds; when it becomes usable, the plugin loads every service again.
- The copy of the local data runs at the start before the services load. The button in the
  settings only sets `databaseCopyOnStart`, since the services keep their data in memory,
  and `databaseCopySourceName`, since the name may change with the restart.
- Deleting the data of the instance uses a connection of its own and one transaction; the
  timer does nothing meanwhile. Whether the settings lead to the database in use is told by
  a key stored over that connection and looked for over the one in use, as a copy of the
  database holds the same registry. If they do, `JobTravelService.startOver` and
  `TrackingService.startOver` let no old value be counted or saved meanwhile, and afterwards
  the plugin loads the other services again. If the database in use does not answer, nothing
  is deleted once its data are in memory, as they would be saved again.
- Real-server tests: set `MMPP_TEST_MYSQL` to an empty test
  database, for example `mysql://user:password@127.0.0.1:3307/mmpp_test`, and run
  `pytest tests/test_database_mysql.py`.

### Plugin messages

The server pushes to the browsers with `send_plugin_message`:

| Key | When | Content |
| --- | --- | --- |
| `counters`, `trips`, `active`, `fans`, `filters`, `partMetrics` | counters changed or an air filter started or stopped (at most once a second) | as in `GET /counters` |
| `parts` | a tracked part was added, changed, installed, removed or deleted | as in `GET /parts` |
| `guides` | a guide was added, changed or deleted | `guides` as in `GET /guides` |
| `tasks` | task states changed | as in `GET /tasks` |
| `alerts` | a task became due soon or due | `id`, `name`, `status`, `previous`, `alertedAt` |
| `printStartWarning` | a print started elsewhere while tasks are due | `tasks` with `id` and `name` |
| `maintenanceMode` | the maintenance mode was switched (also sent with the counters) | as in `GET /maintenancemode` |
| `printStartBlocked` | the maintenance mode blocked a print start from the API or a plugin | `user` (or `null`) |
| `jobLoadBlocked` | the maintenance mode blocked loading a file from the API or a plugin | `user` (or `null`) |
| `maintenanceModeRefused` | the mode was switched on through MQTT while a job was in the way | `printing`, `file` |
| `maintenancePrintStarted` | a print started on the printer itself in maintenance mode | `true` |
| `buildPlate` | a print file was checked, or a build plate warning was solved or dismissed | as in `GET /buildplate` |
| `buildPlateSwapped` | the plate a print asked for was installed for it | `in` (`id`, `name`), `out` (the plates taken to stock) |
| `database` | the database state changed or the settings were saved | as `database` in `GET /database` |
| `dataDeleted` | the data of this instance was deleted from the database in use, or replaced by an import: load everything again | `true` |
| `disabledFilters` | comes with `dataDeleted`: the air filters of the new data that are switched off | `["filter:7"]` |

## Translations

English and German are included; the interface follows OctoPrint's language setting.

- Templates mark text with `{{ _("…") }}`, the JavaScript with `gettext()`. Sentences with
  values use placeholders, `_.sprintf(gettext("… %(name)s …"), {name: …})`, never concatenated
  pieces. In templates a literal `%` is written `%%`.
- `gettext` only exists once OctoPrint has started: call it inside functions or getters, never
  while a script loads.
- The setup, MQTT, parts and guides modules receive gettext as `t()`; `babel.cfg` extracts
  it as a keyword.
- Messages the server sends (API errors) stay English, as do the MQTT and Home Assistant names.
- Strings OctoPrint itself translates (Save, Cancel, …) take OctoPrint's German wording. All
  catalogs are merged at runtime, so a different translation would also change OctoPrint's own
  interface.
- The catalogs are `translations/messages.pot` and
  `translations/<locale>/LC_MESSAGES/messages.po` with its compiled `.mo`. Both files are copied
  to `octoprint_MaintenanceManagerProPlus/translations/`: templates read the `.mo`, the
  JavaScript strings come from the `.po`. `translations/README.txt` has the pybabel commands.
- The Translations job of the CI workflow fails when `messages.pot` or a catalog no longer
  matches the sources.

## Releases

The version lives only in `pyproject.toml`. Pushing a tag `vX.Y.Z` that matches it
runs `release.yaml`, which builds wheel, sdist and the plugin zip and creates a draft
release; publish it by hand. Tags with `a`, `b`, `rc` or `dev` become pre-releases.

## Documentation and wiki sync

`docs/` is the source of this wiki: every `docs/*.md` file is a wiki page and the filename is
the page name. The `wiki-sync` workflow copies them to the wiki on every push to the release
or the development branch that touches the docs, the screenshots or the code, and regenerates
the [Code Reference][code-reference] from the docstrings and JSDoc comments,
leaving out the `test/` and `tests/` folders. Edits made directly in the wiki are
overwritten by the next sync; change the file under `docs/` instead, and link another page as
`Page.md`: the sync turns that into a wiki link. `Home`, `_Sidebar` and `_Footer` live only
in the wiki. Preview the generated pages locally with:

```bash
python .github/scripts/build_wiki.py /tmp/wiki-preview
```

[code-reference]: https://github.com/Ajimaru/OctoPrint-MaintenanceManagerProPlus/wiki/Code-Reference
