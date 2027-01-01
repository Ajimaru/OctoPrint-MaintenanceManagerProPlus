# User Guide

Maintenance Manager Pro Plus works like an odometer for the printer: it adds up the print
time, how long the heaters, fans and air filters ran and the travel of every axis and the
extruder, and tells you when maintenance such as tightening belts, greasing rails or
replacing a nozzle or a filter is due.

The interface follows OctoPrint's language setting; English and German are included.

> [!CAUTION]
> This is a personal project in an early development stage. It has not been fully tested;
> use it at your own risk.

## Requirements

- **OctoPrint 2.0.0 or newer**, tested with 2.0.2. The plugin declines to load on a 1.x
  core.
- Travel is counted on the serial, Bambu and Klipper (Moonraker) connections. Print time
  and heater time come from OctoPrint itself and work with every connector that passes on
  temperatures.
- Optional: [OctoPrint-MQTT](https://plugins.octoprint.org/plugins/mqtt/) to publish the
  counters and tasks, see [MQTT](MQTT.md).

## What is counted

Counted from the plugin's first start, kept across restarts and never reset automatically:

| Counter | What it adds up |
| --- | --- |
| Print time | all prints from start to end or cancel; pauses are not counted (on a Klipper printer also those made at the printer itself, to about five seconds), nor the time a printer takes to cancel, nor the time a Bambu printer waits for the print options |
| Power-on time | how long the printer was connected to OctoPrint, idle, printing or paused (see below) |
| Prints | how many prints started, finished or not |
| Heater time | how long the bed, each hotend and the chamber heater had a target above zero, printing or not, so preheating counts as well |
| Fan run time | how long each fan ran at any speed above zero, printing or not |
| Air filter run time | how long each air filter you added ran, by the source you chose for it (see below) |
| Axis travel | the distance moved on X, Y and Z, each axis on its own (a diagonal move adds to both X and Y) |
| Motor travel | on CoreXY, CoreXZ and hybrid kinematics: how far each motor that drives two axes moved its belt (CoreXY: motor A follows X+Y, motor B X-Y) |
| Extruder travel | the distance each tool head's extruder motor moved, retractions included, so not the filament used |
| Tool changes | how often each tool head was picked up, on printers with several heads |
| Filament changes | how often a filament changer (AMS, MMU) switched the filament on a single nozzle; on a Bambu printer without one, how often it unloaded filament |
| Tracking start | when counting began |

The travel of a serial printer is counted from the G-code OctoPrint sends to it; a line the
printer asks for again counts once.

Heaters are those of the printer profile (*Heated bed*, the number of extruders, one for a
shared nozzle) and the chamber heater picked in the printer setup. The Bambu connector
reports only the active nozzle and the Moonraker connector only the first extruder; with
further heaters the Moonraker connector currently passes on no temperatures at all
([MoonrakerConnector #2](https://github.com/OctoPrint/OctoPrint-MoonrakerConnector/issues/2)).
On Klipper the plugin reads the chamber heater by name itself, so it counts whatever the
connector reports; a Panda Breath without Klipper counts through OctoPrint-PandaBreath
(see [Configuration](Configuration.md)).

Fans come from the connection:

- Klipper (Moonraker): every fan in Klipper's configuration, read every five seconds.
- Bambu: the part cooling and heatbreak fan, and on enclosed models the auxiliary and
  chamber fan. The heatbreak fan is assumed to run while the nozzle is at 50 °C or more,
  because the connection does not report it reliably.
- Serial: fans switched by `M106`/`M107` that OctoPrint sends or that stand in a file
  [printed from the SD card](#prints-from-a-serial-printers-sd-card) (`P0` is the part
  cooling fan). A hotend fan the firmware runs by itself never shows in the G-code; it is
  assumed to run while its hotend is at 50 °C or more, as Marlin does by default.

The power-on time is the time OctoPrint was connected to the printer, since no connection
tells whether the printer has power:

- A printer that runs while OctoPrint is off or disconnected is not counted.
- A serial board that keeps its USB power after the printer is switched off stays
  connected and is counted on.
- While the printer is idle the value moves in steps of five minutes.

Which counters run is set in the [printer setup](Configuration.md#printer-setup).

### Air filters

An air filter (HEPA, activated carbon) is added in the
[printer setup](Configuration.md#air-filters), with a name, an optional place and the source
it runs on:

| Source | The filter runs |
| --- | --- |
| A fan | while that fan runs at any speed, such as a Nevermore or a Bambu chamber fan; the fan's own counter may be off |
| A heater | while that heater has a target above zero, such as the chamber heater |
| While printing | from the start to the end of a print, pauses included |
| Panda Breath | while the Panda Breath runs its filter fan: switched on in manual or dry mode, or in auto mode once the bed is as warm as its filter threshold; read from Klipper if it runs the Panda Breath, else from OctoPrint-PandaBreath |
| The printer's own counter | the purifier of a Snapmaker U1 counts its own run time (`inner_fan_work_time`); what it counted while OctoPrint was off is added too |
| Switched by hand | while its switch in the *Counters* sub-tab or in Home Assistant is on; the switch is kept over a restart, the time OctoPrint was off is not counted |

Sources read from the printer count nothing while it is disconnected. The filter's run
time is a counter like any other: it shows in the navbar, the Maintenance tab (lifetime,
job and trips), MQTT and Home Assistant, and maintenance tasks can use it. With *Replace
after* the printer setup adds a recurring task on it right away, with one filter of that
name as its part; *Done* on that task means the filter was replaced.

### Travel

Travel is calculated from the moves (`G0`/`G1`) and arcs (`G2`/`G3`) OctoPrint sends to the
printer. Arcs are measured along the curve, so arc fitting in the slicer or ArcWelder makes
no difference. Moves from OctoPrint's *Control* tab count as well. Not counted:

- homing, and moves started on the printer's own display
- prints from the printer's SD card of files that did not come through OctoPrint (see
  below; their print time is counted)

### Tool heads and filament changes

`T<n>` (on Klipper also `ACTIVATE_EXTRUDER`) decides where the extrusion is booked. With
several tool heads in the printer profile, such as the four of a Snapmaker U1, each head
has its own extruder travel and tool change counter; `T<n>` picks up head `n`. With one
nozzle and a filament changer, `T<n>` selects a filament slot instead: the extrusion stays
on the one extruder and the slot changes are counted as filament changes. Bambu printers
always count this way, as their print files name slots, not nozzles.

Only a real change counts: a print starts with an unknown tool, so its first `T<n>` only
sets it. Tool numbers above 254 select no slot (Bambu uses `T255` and `T1000` for other
things) and are ignored, as is a tool the printer profile does not have.

Some Klipper printers count the pickups of each tool head themselves; the plugin finds out
on its own, there is nothing to set. There the tool changes come from the printer and not
from the print file, so every pickup counts, printing or not: also those for homing, in the
start code and by hand. The plugin reads the printer's numbers every five seconds and adds
what they went up by; they are not taken over as a whole, so your counters go on from where
they are. Pickups made while the connection to the printer was lost are added once it is
back, those made while OctoPrint was not running are not.

A Bambu printer without an AMS changes filament by its own *unload* function, printing or
not. Each unloading counts as one filament change, also for the parts at the tool head, as
the printer cuts the filament then. On a printer with two nozzles it counts for the whole
printer only. It counts only while the printer is connected to OctoPrint.

### Print time and prints per tool head

On a serial or Klipper/Moonraker printer with several tool heads, the
[parts](#parts) at a tool head count only the time in which their head prints, and only
the prints in which it extrudes. The time to heat up and pick up a head goes to the head
that extrudes next, the time after the last extrusion to the head that extruded last. A
head that does not extrude in a print gets no print time and no print from it, so its
parts are left out of the maintenance report of that print and cost it nothing. If it was
heated along or picked up all the same, its heater time and tool changes do count, and the
report lists its parts with them.

- *Print time* and *Prints* of the whole printer and of all other places stay as they are.
- Each head starts with the values of the whole printer at the time of the update. What
  a part counted until then stays, as it cannot be split among the heads later.
- A print stopped before anything was extruded counts for no head, nor does one whose
  print file could not be read.
- Bambu print files name no nozzles, so there every tool head counts the whole print.

### Print files

Bambu and Klipper/Moonraker printers get no G-code from OctoPrint, so travel is worked out
from the print file instead: it is fetched shortly after print start and followed up to Klipper's file
position or Bambu's current layer. Prints started on the printer count too; moves sent by
hand (*Control* tab, terminal) do not. A cancelled print counts up to where it stopped; a
print already running when OctoPrint starts counts from there on. Only the tool changes come
from the printer where [it counts them itself](#tool-heads-and-filament-changes).

### Prints from a serial printer's SD card

A print running from the printer's SD card gets no G-code from OctoPrint either, and the
printer cannot hand the file back. So the file is read while it is uploaded through
OctoPrint (*Upload to SD*); the plugin keeps support points along it and follows the
printer's position in the file (`M27`) during the print. A cancelled print counts up to
where it stopped.

The `M106`/`M107` commands in the file are kept too, so the fans and the air filters that
run with them count during the print. Cancelling the print ends their time.

Files written to the card some other way (on a computer, or copied or moved there from
OctoPrint's own storage) are not known: their travel and fans are not counted, and the log
says so at print start. A file on the card that no longer matches its upload (another size)
is not counted either. The printer setup notes this on a serial printer's travel and fan
counters. Fans of files uploaded with a version that did not keep the fan commands yet
count once the file is uploaded again.

## Navbar menu

![Navbar menu with due tasks and the lifetime counters](../assets/img/navbar-menu.png)

The gauge icon in the navbar takes the colour of the most urgent task. Its menu says how many
tasks are due or due soon (a click opens the task list) and lists the lifetime counters
with the air filters; fan times are left out. **Details…** opens the Maintenance tab.

While the [maintenance mode](#maintenance-mode) is on, a wrench shows next to the gauge, and
the menu says since when and who switched it on. With the permission *Manage maintenance*
the menu switches it on and off.

## Maintenance tab

The tab has six sub-tabs: *Counters*, *Schedule*, *Task list*, *Parts*, *Guides* and *Task
history*. Values update live while printing.

### Counters

![Counters sub-tab: lifetime, last job, Trip A and Trip B](../assets/img/counters.png)

| Column | Counts |
| --- | --- |
| Lifetime | from the plugin's first start; never reset |
| Last job | the running print, or the last one until the next print starts |
| Trip A, Trip B | since their last reset, like the trip meters in a car |

A print cut off by a restart or power cut ends with the counters last saved. Until the
first reset a trip equals the lifetime counters. The reset button next to a trip's name asks
first and needs the permission *Manage maintenance*.

An air filter switched by hand has a power button next to its name; green means it runs.
Switching it needs the permission *Manage maintenance*. A filter on another source shows a
small fan while it runs.

The lifetime counters cannot be reset: the tasks and the schedule count with them, so a
reset would move every task. To track a part, add it in [Parts](#parts), add a task for it
or use a trip.

Distances show in millimetres below one metre and as metres or kilometres with three
decimals above (`54.729 m`, `1.234 km`), with the decimal separator of OctoPrint's UI
language. Times read `1d 04h 05m 09s`, or `28:05:09`. Instead you can pick one unit for
distances, one for extrusion and one for times, such as kilometres for the axes, metres
for the filament and hours for the heaters (see [Display](Configuration.md#display)).

### Task list

![Task list sub-tab: two tasks due soon, the others in time](../assets/img/task-list.png)

The list shows the maintenance tasks, most urgent first. **Search** finds tasks by name,
note, counter, part name or part number and guide title, case ignored. Each task has a
progress bar per trigger:

- **Counter**: print time, power-on time, a heater, a fan, an air filter, an axis, a motor, an extruder,
  the tool or filament changes, or what a tracked part counted (see [Parts](#parts)), every
  so many hours, metres or changes (or the units picked in
  [Display](Configuration.md#display)) since the task was last done.
- **Days**: at the latest after so many days. They go on while the printer is off.
- **Both**: the task is due on whichever comes first, such as "nozzle: every 500 hotend
  hours, at the latest after 180 days".

A printer that is off does not wear, so a counter fits most tasks better than days:

| Work | Counter that fits |
| --- | --- |
| Clean or replace a fan | the run time of that fan |
| Grease rails and lead screws, tension belts | the travel of that axis or motor |
| Nozzle, extruder gears | the extruder travel or the hotend heater's time |
| Mainboard, power supply, general checks | the power-on time |
| What ages or gets dusty anyway: grease, desiccant | days |

A task turns orange from 90 % and red when it is due. The sub-tab shows the counts as
badges, and the navbar icon takes the colour of the most urgent task.

**Add task** and the pencil button open the task dialog:

![Dialog to edit a one-time maintenance task](../assets/img/task-dialog.png)

| Field | Meaning |
| --- | --- |
| Name | shown everywhere, also in MQTT and Home Assistant |
| Counter | the counter the interval runs on, or none for days only; a new task starts on the power-on time |
| Every | the interval in the counter's unit: hours or metres, or the unit picked in [Display](Configuration.md#display) |
| At the latest after … days | optional, also counts while the printer is off; due on whichever comes first. The counter interval, the days or both are enough (a counter without an interval counts as none) |
| Last done on | new tasks only: when it was last done, for the days |
| Recurring | on: *Done* starts the task again; off: a one-time task, completed once it is done |
| Alerts | off: no notice and no print start warning for this task; it still shows when due |
| Takes about | how long the work takes, in minutes |
| Parts | what the task uses: quantity, name and an optional part number or shop link (`http://` or `https://` links open in a new tab); names used before are offered while typing |
| Guides | the [guides](#guides) for the work; tick the ones that fit |
| Notes | text with bold, italic, underline, colours, lists and links |

A new task counts from now; for the days you can enter when it was last done. The task
list shows the parts and the guides under the task name.

**Done** shows the task's guides as links, then asks for the day (today or earlier), the
parts used and an optional note,
formatted like the task notes. The parts used start as the task's list: untick a part that
was not used, change its quantity, or add one. They go to the history; the task keeps its
own list.

![Done dialog of a recurring task](../assets/img/done-dialog.png)

- A **recurring** task starts again, its counter from the current value and its days from
  the done date.
*Done* also keeps the OctoPrint user who marked the task done.

- A **one-time** task, such as replacing a PTFE tube once, is completed: it leaves the task
  list, and its history entry gets a **Repeat** button that brings it back, counting from
  then.

With tracked parts installed, *Done* can also **replace a part**. *Replace a part* stands on
*No part*, so work such as cleaning leaves the parts alone. To swap one, pick the installed
part (the one the task counts on comes first), the part that replaces it (a spare in stock,
or a new part with the same name, part number and plate types) and whether the old one is
retired or goes back to stock. A build plate is only replaced by a build plate, which is a
part with plate types, and other parts never by one. A spare with the name of the old part is
picked at once, else the new part is. The new part takes the old one's place, the swap goes to the history, and
every task counting on the old part follows the new one, counting from zero.

### Parts

![Parts sub-tab with all parts: installed ones with what they counted, their purchase, how far they are used up and their spares in stock, equal spares in a group that shows its entries, a build plate in stock, a retired nozzle](../assets/img/parts.png)

The *Parts* sub-tab tracks single parts, such as a nozzle, a belt or a build plate. Each
part gets a number that is never given again (`#1 Nozzle 0.4`) and is in stock, installed
at a place, or retired. *Show* lists all parts or only those installed, in stock or
retired; **Search** narrows that down to the parts whose number, name, part number, plate
type, place, note, purchase or guide titles contain the text. Equal spares can share one
entry (see [Spares in stock](#spares-in-stock)). While a part is installed it counts what
its place counts:

| Place | Counts |
| --- | --- |
| Tool head | print time and prints (with several heads [those of this head](#print-time-and-prints-per-tool-head)), the hotend heater's time, extrusion, tool changes (several heads), filament changes (one head) |
| Bed | print time, prints, with a heated bed also the bed heater's time |
| Heated chamber | print time, prints, the heater's time |
| X, Y, Z axis, motor | print time, prints, travel |
| Fan | the fan's run time |
| Filament changer | print time, prints, filament changes |
| Whole printer | print time, prints |

The places come from the counters of the [printer setup](Configuration.md#printer-setup);
the bed is always there, heated or not.
A part's totals add up over every time it was installed, wherever that was: a nozzle moved
from the first to the second tool head keeps its extrusion. A part in stock or retired
keeps what it counted.

**Install history (N)** under a part opens a table of every time it was installed, newest
first: the place, when it was installed and removed, where it went (*→ stock*, *→ retired*
or *→ moved* to another place, and *for #N* when another part took its place), the days
and what it counted there. The *Total* row adds them up to the part's totals. Removals from
before this table existed show where the part went only when that can be told from what
followed.

![Install history of a build plate: three installs on the bed with what each counted](../assets/img/part-history.png)

**Add part** opens the part dialog:

![Part dialog: a build plate with its plate types, installed on the bed since a date, with vendor, price and an expected life of 2000 prints](../assets/img/part-dialog.png)

| Field | Meaning |
| --- | --- |
| Name | such as `Nozzle 0.4 hardened`; names of tasks and parts are offered while typing |
| Part number or link | optional; `http://` and `https://` links open in a new tab |
| Build plate | marks the part as a build plate, with the slicer plate types it stands for (see [Build plates](#build-plates)) |
| Where | new parts only: in stock as a spare, or installed at a place |
| Installed pieces | installed parts only: how many of the part are in the printer at the same time, such as one silicone sock per tool head (see [Several installed pieces](#several-installed-pieces)) |
| Further pieces at | the place of each further installed piece |
| Further pieces since | when further pieces are added to an installed part: their installation date |
| Installed on | installed parts only; it can be corrected later (see [Correcting the installation date](#correcting-the-installation-date)): a past date counts from the counters saved at the start of that day; a date before the tracking started counts everything since then |
| Quantity | unused parts in stock only: how many equal spares the entry holds (1 to 999) |
| Spares in stock | installed and used parts only, also when adding an installed one: how many unused spares of the part there are, without the part itself (0 to 999, see [Spares in stock](#spares-in-stock)) |
| Vendor | optional, where the part was bought; vendors of other parts are offered while typing |
| Purchased on | optional purchase date |
| Price | optional, per piece, in the currency symbol of the [display settings](Configuration.md#display) |
| Expected life | optional, with the counter it wears by, such as `500 h` print time for a nozzle; entered in the display units. An installed part offers the counters of its place; a place that does not have the chosen counter clears the value. Without a value it suggests the interval of a task on the part |
| Guides | the [guides](#guides) for the part, such as its data sheet; they show in the list |
| Notes | formatted like the task notes |

**Part costs:** a part with a price and an expected life costs each print its share of
the price by what the print added to the life counter: a 25 € nozzle that lasts 500 h
costs a 2 h print 0.10 €. Beyond the expected life a part costs nothing more, so its costs
never add up to more than its price. The list shows how much of the life is used and the
value left. The maintenance report of a print (see [Development Guide](Development-Guide.md#job-maintenance-report)) lists the cost of each part
and their sum; Print Job History Extended keeps the sum as the job's spare parts cost. A part
that replaces another one from *Done* starts with the old part's vendor, price and expected
life; change them in the part dialog.

The buttons of a row (their names show on hover):

- *Install it at a place* (a spare) or *Move it to another place* (an installed part) puts
  it at a place. It can replace a part installed there, which is retired or goes back to
  stock. A spare takes *Installed on*: a past day counts from the counters saved at the
  start of that day, and a part it replaces leaves on that day too (not before it was
  installed itself). Installs of the spare after that day are replaced, and so is one at
  the same place that ran on that day. To correct the date of an installed part, change
  *Installed on* in its dialog.
- *Replace it with a spare part* picks a spare that takes an installed part's place, one
  with the same name at once. A build plate is only offered for a build plate.
- *Remove it* takes an installed part out, to stock or retired; a spare can be retired, a
  retired part brought back to stock.
- *Copy to a new part* opens the part dialog with the data of the part: name, part number,
  plate types, guides, vendor, price, expected life and notes. The purchase date stays
  empty, and what the part counted is not copied.
- *Delete* removes a part with what it counted; its tasks stop.

![Install dialog: a spare replaces the installed nozzle, installed on a past day](../assets/img/install-dialog.png)

When a part is replaced here, *Tasks follow the new part* (on when the old part is retired)
moves the tasks counting on the old part to the new one, counting from zero, without a
history entry. To log the work, use *Done* on the task with *Replace a part* instead.

Tasks can count on a part: the counter list of the task dialog offers what each part in
stock or installed counts, such as `#1 Nozzle 0.4: Extrusion`. Such a task counts from
the part's installation, so "replace the nozzle after 2 km of filament" also counts what
the nozzle extruded before the task was added. The schedule projects it from the use of
the part's place. A task on a retired or deleted part stops counting.

### Several installed pieces

Each installed piece is a part with its own number, place, counters and history, so it can be
moved, replaced or retired without the others. *Installed pieces* in the part dialog adds
several in one go (at most 20):

- *Add part* with *Installed*: the number of pieces, and a place for each. Pieces at a tool
  head are offered the following tool heads, others the same place as the first.
- *Edit part* of an installed part: the field shows how many parts with the same name and
  part number are installed. A higher number adds further ones with the data of the part,
  installed now or on a past day. It does not take them from stock; to put in a spare, use
  *Install it at a place*. To have fewer, remove a piece in the list.

A price counts per piece: four installed pieces each add their share to the cost of a print.

![Adding four silicone socks, one at each tool head, with three spares in stock](../assets/img/part-pieces-dialog.png)

### Correcting the installation date

Change *Installed on* in the dialog of an installed part. Its totals are counted again from
the counters saved at the start of that day. A part it replaced leaves on that day too, so
what one counts more the other counts less. A date before the replaced part was installed,
or while the part itself was installed elsewhere, is refused. Tasks on the part that were
done keep what they counted since then.

A date that is not complete, such as one without a year, or that does not exist, such as
February 30, is not saved: the dialog names the field.

### Spares in stock

Several equal spares, such as a pack of five nozzles, are one entry with a *Quantity*; the
list shows it as `5×` before the name. Installing from it, here or with *Done* on a task,
takes one piece out: it becomes a part with its own number, its own counters and the same
data, and the entry stays in stock with the others. The last piece keeps the number of the
entry.

![Copy of a nozzle entry: a new part in stock with the same data, quantity 5 and its own purchase date](../assets/img/part-copy-dialog.png)

- Only parts never installed share an entry. A part that goes back to stock has counted
  something, so it stays an entry of its own.
- An installed or used part shows its spares, the unused parts in stock with the same name
  and part number, as *Spares in stock* in its dialog; the list names them under an
  installed part. Change the number there: without an entry one is added with the data of
  the part (the purchase date stays empty), else its quantity changes, and 0 deletes
  that entry only; the part itself stays. With several entries the field is locked: change
  the quantity of an entry in the list.
- *Add part* with *Installed* takes *Spares in stock* too: one piece installed and the rest of
  the pack in stock, with the same purchase date. Spares there are of the typed name and part
  number show in the field.
- New spares of the same kind: raise the quantity, or copy the entry when they were bought at
  another date or price. Entries with the same name and part number show as one row with
  their sum; click it to see them. Its install button takes from the oldest entry.
- *Retire it* and *Delete* act on the whole entry. If one piece is lost, lower the quantity.
- A build plate is always one piece, since prints find it by its number: copy it for another
  one of the same type.

![Edit dialog of an installed nozzle with three spares in stock](../assets/img/part-spares-dialog.png)

### Build plates

A build plate is a part with the plate types it stands for: tick *This part is a build
plate* in the part dialog, then the plate types of OrcaSlicer and Bambu Studio that fit it,
or type your own (comma separated), and install it at the bed; ticking the box picks the
bed for a new part. Every printer has the bed place, heated or not. A plate counts prints
and print time, with a heated bed also the bed heater's time; a print with the bed off in
the slicer adds no heater time. So a task such as "clean the textured plate every 30
prints" can count on it.

At every print start the plugin reads which plate the print file was sliced for and
compares it with the installed plate:

1. **The slicer's plate type** (`; curr_bed_type = Textured PEI Plate`), written by
   OrcaSlicer, Bambu Studio and their forks (Snapmaker Orca, Elegoo, …). It always wins,
   unless it is switched off in the [settings](Configuration.md#build-plate).
2. **Your own mark** `mmpp_plate`, written by the slicer from a custom G-code or a note
   (see below). It picks among several plates of the slicer's plate type, and it stands in
   for slicers without plate types. Its value is a part number (`#3`), a part name or a
   plate type. A mark that names a plate of another type is ignored and logged.

What happens then is set in the [settings](Configuration.md#build-plate):

![Build plate warning: the print file asks for another plate than the installed one](../assets/img/build-plate-notice.png)

- **Warn** (the default): a lasting browser notice says which plate the file asks for and
  which is installed. It stays, also after a reload, until that plate is installed (Parts
  sub-tab), a later print matches, or a user with the manage permission clicks *Ignore*.
  It also appears when none of your plates fits the file, for example a print sliced for
  the *Cool Plate* when no part has that plate type. Add the type to the installed plate
  if it does fit, and the notice goes.
- **Swap automatically**: the plate the file asks for is installed from stock at the old
  plate's place (else the bed), the old plate goes to stock, both
  as of the print's start, so the print already counts for the
  new plate. Tasks stay with their plates. If the swap is not possible, or none of your
  plates fits, it warns instead.
- **Off**: the print file is not read.

Nothing happens when no build plate is in stock or installed, when the file asks for no
plate, or when several plates fit and none of them is installed; the settings show what the
last print asked for.

The file is read where the plugin has it anyway: from OctoPrint's storage on a serial
printer, from the upload for prints from its SD card, and from the file fetched for the
travel counters on Bambu and Moonraker (for a Bambu project, the G-code of the printed
plate).

#### Slicer setup

| Slicer | What to do |
| --- | --- |
| OrcaSlicer, Snapmaker Orca, other Orca forks | Printer settings → *Basic information*: turn on *Support multi bed types*, then pick the plate type of each plate in the slicer. Without that option the file only carries the profile's default type, which the plugin ignores. |
| OrcaSlicer with a Bambu Lab printer, Bambu Studio | Nothing: pick the plate type in the slicer. |
| PrusaSlicer, SuperSlicer | Printer Settings → *Custom G-code* → *Start G-code*: add `; mmpp_plate = Textured PEI Plate` (or `; mmpp_plate = #3`). Use one printer preset per plate, or put the line into the filament's start G-code. |
| Cura | Preferences → Printers → *Machine Settings* → *Start G-code*: add `;mmpp_plate=Textured PEI Plate`. |
| Any other slicer | Add a comment line `; mmpp_plate = <value>` to the start G-code. |

To tell two plates of the same type apart in an Orca-type slicer, add the mark to the
profile that goes with the plate, either as a line `; mmpp_plate = #3` in the *Machine start
G-code* or the filament's *Start G-code*, or as `mmpp_plate=#3` in the printer, filament or
process notes. The part dialog shows the line with the plate's number. The mark is read in
any spelling: `; MMPP_PLATE: Satin` works as well.

### Guides

![Guides sub-tab: a manual, a maintenance guide and a video, with the tasks and parts that use them](../assets/img/guides.png)

Guides are links to the documents you need for maintenance: the printer's manual, a
maintenance guide, a video, a wiki page or the support's mail address. **Add guide** asks for
a title, the link, the kind (*Maintenance guide*, *Support*, *Manual*, *Video* or *Other*)
and an optional note. A link without `http://` or `https://` gets `https://`; only web and
mail addresses are taken. Guides open in a new tab. *Show* lists all guides or those of one
kind; **Search** narrows that down by title, link, kind, note and the tasks and parts that
use the guide.

![Guide dialog: title, link, kind and notes](../assets/img/guide-dialog.png)

Link a guide in the task dialog or the part dialog: tick it under *Guides*. A task's guides
show in the task list, in its *Schedule* details, in *Done* and in the alert notices and the
print start warning; a part's guides show in the *Parts* list. The *Used by* column lists
the open tasks and the parts that link to a guide. Deleting a guide removes it from them.

### Task history

![Task history sub-tab](../assets/img/task-history.png)

Every *Done* goes to the history with what the task used since it was last done (or
added), such as `312 h Hotend heater · 41 d`, the parts used, if any, a part swap
(`#1 Nozzle 0.4 → #2 Nozzle 0.4`) and, under the date, who marked it done (the OctoPrint
user; older entries have none). The history keeps its entries when the
task is deleted.

- **Search** finds entries by task name, note, user, part name or part number and swapped
  parts, case ignored.
- **Task** narrows it to one task; **From** and **To** to a span of days, both included.
  *Reset* clears the filter.
- The history shows 25, 50 or 100 entries per page; the arrows page to older and newer
  entries.
- **Export** downloads every entry that matches the filter, not only the shown page, as
  **CSV**, **Excel (XLSX)** or **PDF**: date, task, one-time, counter, used (in the display
  units of the task list), days, parts, part swap, done by and note. A file that can be
  imported again comes from the settings, see
  [Export / Import](Configuration.md#export--import).

![Task history searched for a belt task, export menu open](../assets/img/task-history-export.png)

### Schedule

![Schedule sub-tab with a done, a due, a due-soon and a planned task](../assets/img/schedule.png)

The schedule shows a month at a time: every *Done* on the day it was done, and every open
task on the day it falls due.

- A task on days has an exact date.
- For a counter the date is projected from how much that counter was used per day over the
  last 30 days, marked `≈`, so it moves with how much the printer is used. Until the plugin
  has kept a week of daily values, the average since the tracking start is taken. A counter
  that came later is averaged from its first day and has no date on that day.
- A due task stays on today until it is done.

Clicking an entry opens its details: when the task is due and why, both triggers, how long
it takes and its notes, with *Done* and *Edit* for users who may manage tasks. A done entry
shows what the task used and when it is due next.

![Details of a task due soon in the schedule](../assets/img/schedule-task.png)

![Details of a done entry in the schedule](../assets/img/schedule-done.png)

## How a task falls due

```mermaid
flowchart TD
    added["Task added or done<br/>(counter value and date noted)"] --> tick["Every second:<br/>counter used and days passed"]
    tick --> progress{"Progress<br/>(the higher of both triggers)"}
    progress -->|"below 90 %"| ok["ok"]
    progress -->|"90 % or more"| soon["due soon (orange)"]
    progress -->|"100 % or more"| due["due (red)"]
    ok --> tick
    soon -->|"first time"| alert["Alert: notice + MQTT<br/>(if alerts are on)"]
    due -->|"first time"| alert
    due --> done{"Done"}
    soon --> done
    ok --> done
    done -->|"recurring"| added
    done -->|"one-time"| completed["completed<br/>(Repeat in the history)"]
```

## Maintenance alerts

Both switches are in the [Alerts settings](Configuration.md#alerts) and off by default.

**Maintenance alerts**: when a task becomes due soon (90 %) or due, every open browser shows
a notice with a link to the task list and the task's guides, and an MQTT message goes out. Each change is alerted
once, and a restart doesn't repeat it. A browser that was closed at the time shows what it
missed the next time it is opened, until its notice is closed.

![Alert notice: one task due, one due soon](../assets/img/alert-notice.png)

**Warn at print start**: a print started in OctoPrint while tasks are due asks first. A
print started elsewhere (on the printer's display, in another interface or through the API)
can't be held back; open browsers get a notice once it runs.

![Print start warning listing the due task](../assets/img/print-start-warning.png)

Only what use and time bring about is alerted. Your own changes, such as adding a task that
is already due or making an interval shorter, are not. *Done* starts the alerts of a
recurring task again. A task with *Alerts* turned off raises neither alerts nor a print
start warning, but it still shows when it is due.

## Maintenance mode

![Bar above the Maintenance tab with the maintenance mode on](../assets/img/maintenance-tab.png)

While the printer is being serviced, the maintenance mode blocks loading files and every
print start from OctoPrint, so nobody starts a print by mistake or from afar. It is switched in the navbar
menu, in the bar above the Maintenance tab, through the API and, with MQTT, as a switch in
Home Assistant. Switching it needs the permission *Manage maintenance*; it stays on across
restarts.

![Navbar menu with the maintenance mode on](../assets/img/maintenance-navbar.png)

It only goes on while no job is in the way. OctoPrint keeps a file loaded after its print
has ended and has no button to unload it, so the plugin does that:

| When switched on | In OctoPrint | Through MQTT or Home Assistant |
| --- | --- | --- |
| nothing is loaded | goes on | goes on |
| a file is loaded, nothing prints | a dialog names the file and offers **Unload and turn on** | the file is unloaded and the mode goes on |
| a print is running or paused | stays off, a dialog says why | stays off; open browsers get a notice |

![Dialog that offers to unload the file and turn the maintenance mode on](../assets/img/maintenance-unload-dialog.png)

Unloading from OctoPrint also needs the permission to select files. A file that cannot be
unloaded, such as while Klipper reports an error, goes when the printer is disconnected.
The mode can be switched off at any time.

What it blocks:

- **Load**, **Print** and **Load and Print** in OctoPrint's UI are greyed out; the tooltip
  of **Print** says why. Should a file load or a print start from the browser some other
  way, a dialog says the mode is on; with *Manage maintenance* it offers to turn it off.
- Requests to OctoPrint's API, such as from apps, slicers or Home Assistant's OctoPrint
  integration: job start and restart, select, and slice or upload with select or print get
  `409 Conflict` with the message "Maintenance mode is on: print starts are blocked" or
  "Maintenance mode is on: loading files is blocked". An upload with select or print is
  refused as a whole; a plain upload works.
- Files loaded and prints started by other plugins, which go through OctoPrint's printer:
  nothing happens, and open browsers get a notice.

A print started on the printer itself (its display, Klipper's interface, the SD menu) is
allowed: whoever stands at the printer may print a test. Open browsers get a notice once it
runs. A file the printer itself reports, such as a Bambu printer's last one after
connecting, may show as loaded; its print start stays blocked. The counters keep
counting in maintenance mode, as heating or moving the printer wears it all the same.

Every switch fires the OctoPrint event `plugin_MaintenanceManagerProPlus_maintenance_mode_changed`
with `active`, `since`, `user` and `source` (`api` or `mqtt`), for example for an event
handler that switches a light.

## Counter popup

![Counter popup in the lower right corner](../assets/img/popup.png)

As in the original plugin, the lifetime counters can also show in a popup in the lower
right corner. It is off by default and switched on in [Display](Configuration.md#display).

## Storage and safety

The counters are saved at most once a minute while they change, and at once when a print
is paused or ends and when OctoPrint shuts down, so a crash or power cut loses at most the
last minute, and up to five minutes of an idle printer's power-on time. An unreadable database is renamed to
`maintenanceManagerProPlus.db.damaged-<date>` and a new one is started.

The data can also be kept in an external MySQL or MariaDB database that several OctoPrint
instances share, see [Configuration](Configuration.md#storage). While that database is
not usable, the Maintenance tab and the navbar menu show why (not reachable, scheme
outdated or newer, instance name in use), and a notice pops up once. The same goes for a
local database whose [scheme upgrade](Configuration.md#scheme-upgrades) failed.

## Migrating from MaintenanceManager

This plugin uses its own identifier, so OctoPrint treats it as a separate plugin: it starts
with empty counters and default settings, and nothing is taken over automatically. The
original plugin kept its counters in `data/MaintenanceManager/trackingValues.json`; this
plugin does not read that file.

- **Uninstall or disable the original MaintenanceManager**: with both active, both count
  and the original keeps showing its popup.
- MQTT is off by default and the topics carry the instance name, see [MQTT](MQTT.md).
  Versions before 1.0.0.dev18 published to `octoPrint/plugin/MaintenanceManagerProPlus`;
  their retained messages are cleared on the first start, and the old topic setting is
  dropped.

Reports and per-part tracking, planned in the original project, are not implemented yet.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| Axis and extruder travel stay at zero | the counters are off in the printer setup, or the connection is neither serial, Bambu nor Klipper; on Bambu and Klipper the log says when the print file could not be fetched; an SD print counts only files uploaded through OctoPrint |
| Extruder travel of a serial printer is far too high or too low | OctoPrint's setting *G90/G91 overrides relative extruder mode* (Settings > Features) does not match the firmware; Marlin 2 and Smoothieware need it on. Upload files on the SD card again after changing it |
| A heater is not counted | it is not in the printer profile, or the connector passes on no temperature for it |
| A fan is missing | only part cooling and hotend fans count from the start; switch the others on in the printer setup |
| A fan stands still during a print from the SD card | the file did not come through *Upload to SD*, or an older version of the plugin took the upload; upload it again |
| An air filter does not count | its source is not running or not reported (the printer setup says *Its source is not available on this printer*), the printer is disconnected, or its counter is off |
| Task shows *Counter off* | its counter is switched off in the printer setup; the task waits on its days only |
| No alerts | *Maintenance alerts* is off, or the task has *Alerts* off |
| Both plugins count | the original MaintenanceManager is still active; disable it |
| MQTT shows nothing | OctoPrint-MQTT is missing or *Publish via MQTT* is off; see the status line in the MQTT tab |
| *External database not reachable* | host, port, user or password are wrong, or the server is down; *Test Connection* on the *Storage* tab names the reason |
| *Database scheme is outdated* | the plugin was updated: an administrator presses *Upgrade database scheme* on the *Storage* tab |
| *Database scheme could not be upgraded* | the upgrade of the local database, or the backup before it, failed after an update of the plugin, for example on a full disk: fix what `octoprint.log` names and restart OctoPrint |
| *Database scheme is newer than this plugin* | another instance upgraded the shared database: update the plugin on this one |
| *Instance name in use* | another running OctoPrint has the same instance name, `octoprint.log` names its host and folder: give this one its own on the *Storage* tab and restart |
| Empty counters and tasks after switching the database | If you switched from local SQLite to an external database, [copy the local data](Configuration.md#copying-the-local-data) at the next start. If you switched from another external database, reconnect to the original one. The copy reads only local SQLite data. |
