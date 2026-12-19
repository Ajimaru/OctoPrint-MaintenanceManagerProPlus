"""Works out axis and extruder travel from a print file, for printers without G-code
hooks.

The odometer follows the file up to the point the printer has reached, given as a
byte offset (Klipper's file position) or as the start of a layer (Bambu).
"""

import os
import re
import shutil
import zipfile

from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer

PLATE_PATTERN = re.compile(r"^Metadata/plate_(\d+)\.gcode$")
LAYER_PATTERN = re.compile(rb"^\s*M73\s+L(\d+)")
CHANGE_LAYER = b"; CHANGE_LAYER"

COPY_CHUNK = 1024 * 1024


def extractGcode(source, plate, target):
    """Writes the G-code of a print file to target and returns target.

    A 3mf project holds one G-code file per plate; a plain G-code file is copied.
    Raises ValueError when a project has no G-code for the plate.
    """
    if not zipfile.is_zipfile(source):
        shutil.copyfile(source, target)
        return target
    with zipfile.ZipFile(source) as project:
        plates = {}
        for name in project.namelist():
            match = PLATE_PATTERN.match(name)
            if match:
                plates[int(match.group(1))] = name
        name = plates.get(plate or 1)
        if name is None and len(plates) == 1:
            name = next(iter(plates.values()))
        if name is None:
            raise ValueError("No G-code for plate %s in the project" % plate)
        with project.open(name) as entry, open(target, "wb") as out:
            shutil.copyfileobj(entry, out, COPY_CHUNK)
    return target


def layerOffsets(path):
    """The byte offset at which each layer starts ({layer: offset}).

    Bambu Studio marks a layer with M73 L<n>; without those marks the CHANGE_LAYER
    comments are counted from 1.
    """
    marked = {}
    counted = {}
    offset = 0
    with open(path, "rb") as gcode:
        for line in gcode:
            match = LAYER_PATTERN.match(line)
            if match:
                marked.setdefault(int(match.group(1)), offset)
            elif line.startswith(CHANGE_LAYER):
                counted[len(counted) + 1] = offset
            offset += len(line)
    return marked or counted


def layerOffset(layers, layer):
    """Where the given layer starts: everything before it is printed."""
    reached = [offset for number, offset in layers.items() if number <= layer]
    return max(reached) if reached else 0


def gcodeOf(line):
    """The command of a file line without its comment, or an empty string."""
    text = line.decode("utf-8", "replace")
    comment = text.find(";")
    if comment >= 0:
        text = text[:comment]
    return text.strip()


class GCodeCursor:
    """Feeds a G-code file into its own odometer up to a byte offset.

    The travel is handed out with take(): what was added since the last take.
    """

    def __init__(self, path, odometer=None):
        self.path = path
        self.size = os.path.getsize(path)
        self.offset = 0
        self.odometer = odometer or Odometer()
        self._file = open(path, "rb")
        self._taken = self._totals()

    def close(self):
        """Close the G-code file."""
        if self._file is not None:
            self._file.close()
            self._file = None

    def advanceTo(self, target):
        """Runs every whole line that ends at or before target."""
        if self._file is None:
            return
        target = min(target, self.size)
        while self.offset < target:
            line = self._file.readline()
            if not line:
                break
            end = self.offset + len(line)
            if end > target:
                self._file.seek(self.offset)
                break
            self.offset = end
            command = gcodeOf(line)
            if command:
                self.odometer.processGCodeLine(command)

    def advanceToEnd(self):
        """Follow the file up to its end."""
        self.advanceTo(self.size)

    def skipTo(self, target):
        """Follows the file up to target without handing out what it covered."""
        self.advanceTo(target)
        self._taken = self._totals()

    def take(self):
        """What was counted since the last take: (x, y, z, extrusion, toolChanges,
        filamentChanges, motors); axes in mm, extrusion (mm) and tool changes per tool
        head, travel (mm) per motor id."""
        totals = self._totals()
        before = self._taken
        self._taken = totals
        return travelDelta(totals, before)

    def _totals(self):
        axis = self.odometer.getTotalAxisTraveling()
        return (
            axis.x,
            axis.y,
            axis.z,
            list(self.odometer.getTotalExtrusionTraveling()),
            list(self.odometer.getToolChanges()),
            self.odometer.getFilamentChanges(),
            dict(self.odometer.getMotorTravel()),
        )


def travelDelta(totals, before):
    """What was added from before to totals, both shaped like take()'s result."""
    return (
        totals[0] - before[0],
        totals[1] - before[1],
        totals[2] - before[2],
        _listDelta(totals[3], before[3]),
        _listDelta(totals[4], before[4]),
        totals[5] - before[5],
        {
            motor: mm - before[6].get(motor, 0.0)
            for motor, mm in totals[6].items()
            if mm - before[6].get(motor, 0.0)
        },
    )


def _listDelta(now, before):
    return [
        value - (before[index] if index < len(before) else 0)
        for index, value in enumerate(now)
    ]
