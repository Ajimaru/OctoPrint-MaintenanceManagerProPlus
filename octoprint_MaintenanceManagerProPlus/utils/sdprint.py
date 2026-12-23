"""Travel of prints from a serial printer's SD card, worked out when the file is uploaded.

A serial printer cannot hand a file on its card back, so the upload is run through an
odometer on its way to the card. Support points tie offsets on the card to the totals
reached there. OctoPrint streams each line without its comment and drops blank lines;
the firmware ends each line on the card with its own line end. The M106/M107 commands
are kept with their own offsets, as OctoPrint never sees them during the print.
"""

import bisect
import math
import os

from octoprint_MaintenanceManagerProPlus.utils import fantime
from octoprint_MaintenanceManagerProPlus.utils.gcodefile import travelDelta
from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer

# Support points per file; axes and extrusion are interpolated between two of them.
SAMPLES = 1000
# Bytes per line end on the card when its size is unknown (Marlin writes "\r\n").
DEFAULT_LINE_END = 2.0
# Lines added by other preprocessors after the copy was taken raise the fitted line
# end; beyond this the file on the card is not the one analysed.
MAX_LINE_END = 8.0

# Fields of a support point: the totals after that line. Points stored before motors
# were counted end with FILAMENT_CHANGES.
BYTES, LINES, X, Y, Z, EXTRUSION, TOOL_CHANGES, FILAMENT_CHANGES, MOTORS = range(9)
# Fields of a fan command; BYTES and LINES as above, after its line.
FAN_ID, FAN_SPEED = 2, 3


def stripComment(line):
    """Cuts a line at the first ";" not escaped by a backslash, as OctoPrint does."""
    if ";" not in line:
        return line
    escaped = False
    result = []
    for char in line:
        if char == ";" and not escaped:
            break
        result.append(char)
        escaped = char == "\\" and not escaped
    return "".join(result)


def streamedLine(line):
    """The line as OctoPrint streams it to the card, or None when it is not sent."""
    return stripComment(line).strip() or None


def analyse(
    path,
    tools=1,
    filamentChanger=False,
    samples=SAMPLES,
    motorModel=None,
    g90Extruder=False,
):
    """Runs a G-code file through an odometer and returns its support points.

    The result: bytes and lines sent to the card (without line ends), the tool setup
    and motor model used, the points, the last one at the end of the file, and the
    commands that switch a fan on or off; a mere change of speed is left out.
    """
    odometer = Odometer(
        tools=tools, filamentChanger=filamentChanger, kinematicsModel=motorModel
    )
    odometer.set_g90_extruder(g90Extruder)
    # Sampled along the upload, so comments do not thin out the points.
    step = max(1, os.path.getsize(path) // max(1, samples))
    read = 0
    content = 0
    lines = 0
    nextAt = step
    points = []
    fans = []
    fansOn = {}
    # Opened as OctoPrint opens a file it streams, so lines split the same way.
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as source:
        for line in source:
            read += len(line.encode("utf-8"))
            command = streamedLine(line)
            if command is None:
                continue
            content += len(command.encode("utf-8"))
            lines += 1
            odometer.processGCodeLine(command)
            fan = fantime.parseFanCommand(command)
            if fan is not None:
                fanId, speed = fan
                on = fantime.isOn(speed)
                if fansOn.get(fanId) is not on:
                    fansOn[fanId] = on
                    fans.append([content, lines, fanId, round(speed, 3) if on else 0.0])
            if read >= nextAt:
                points.append(_point(odometer, content, lines))
                nextAt = read + step
    if lines and (not points or points[-1][LINES] != lines):
        points.append(_point(odometer, content, lines))
    return {
        "bytes": content,
        "lines": lines,
        "tools": odometer.tools,
        "changer": odometer.filamentChanger,
        "motorModel": odometer.kinematics,
        "points": points,
        "fans": fans,
    }


def _point(odometer, content, lines):
    axis = odometer.getTotalAxisTraveling()
    return [
        content,
        lines,
        round(axis.x, 3),
        round(axis.y, 3),
        round(axis.z, 3),
        [round(value, 3) for value in odometer.getTotalExtrusionTraveling()],
        list(odometer.getToolChanges()),
        odometer.getFilamentChanges(),
        {motor: round(mm, 3) for motor, mm in odometer.getMotorTravel().items()},
    ]


def lineEnd(analysis, sdSize=None):
    """Bytes per line end on the card, fitted to the file's size there.

    DEFAULT_LINE_END without a size; None when the size does not fit the analysis.
    """
    lines = analysis.get("lines") or 0
    if not lines or not _isNumber(sdSize) or sdSize <= 0:
        return DEFAULT_LINE_END
    value = (sdSize - analysis.get("bytes", 0)) / float(lines)
    if 0 <= value <= MAX_LINE_END:
        return value
    return None


class PointCursor:
    """Hands out the travel up to an offset on the card, like gcodefile.GCodeCursor.

    Axes and extrusion are interpolated between support points; tool and filament
    changes count once the point after them is passed. Fan commands come with
    takeFans().
    """

    path = None

    def __init__(self, analysis, end=DEFAULT_LINE_END):
        self._points = analysis.get("points") or []
        self._offsets = [point[BYTES] + point[LINES] * end for point in self._points]
        self.size = int(math.ceil(self._offsets[-1])) if self._offsets else 0
        self.offset = 0
        self._taken = self._totalsAt(0)
        # None for a file analysed before fan commands were kept.
        fans = analysis.get("fans")
        self.hasFans = fans is not None
        self._fans = [
            (fan[BYTES] + fan[LINES] * end, fan[FAN_ID], fan[FAN_SPEED])
            for fan in fans or []
        ]
        self._nextFan = 0

    def close(self):
        """Nothing to close."""
        pass

    def advanceTo(self, target):
        """Move forward to ``target``, never back and never past the end."""
        self.offset = max(self.offset, min(int(target), self.size))

    def advanceToEnd(self):
        """Move to the end."""
        self.offset = self.size

    def skipTo(self, target):
        """Moves to target without handing out the travel it covered.

        The fan commands stay: they tell which fans run at target.
        """
        self.advanceTo(target)
        self._taken = self._totalsAt(self.offset)

    def take(self):
        """The travel since the last take, shaped like GCodeCursor.take()."""
        totals = self._totalsAt(self.offset)
        before = self._taken
        self._taken = totals
        return travelDelta(totals, before)

    def takeFans(self):
        """The last speed of each fan switched since the last call, by fan id."""
        speeds = {}
        while self._nextFan < len(self._fans):
            offset, fanId, speed = self._fans[self._nextFan]
            # The size is rounded up, so the last command is always reached.
            if offset > self.offset:
                break
            speeds[fanId] = speed
            self._nextFan += 1
        return speeds

    def _totalsAt(self, offset):
        if not self._points:
            return (0.0, 0.0, 0.0, [], [], 0, {})
        index = bisect.bisect_right(self._offsets, offset)
        if index >= len(self._points):
            return _totals(self._points[-1])
        after = self._points[index]
        if index:
            before = self._points[index - 1]
            start = self._offsets[index - 1]
        else:
            before = None
            start = 0.0
        span = self._offsets[index] - start
        share = (offset - start) / span if span > 0 else 0.0
        base = _totals(before) if before else _zero(after)
        motors = _motors(after)
        return (
            _between(base[0], after[X], share),
            _between(base[1], after[Y], share),
            _between(base[2], after[Z], share),
            [
                _between(base[3][i] if i < len(base[3]) else 0.0, value, share)
                for i, value in enumerate(after[EXTRUSION])
            ],
            list(base[4]),
            base[5],
            {
                motor: _between(base[6].get(motor, 0.0), mm, share)
                for motor, mm in motors.items()
            },
        )


def _motors(point):
    return dict(point[MOTORS]) if len(point) > MOTORS else {}


def _totals(point):
    return (
        point[X],
        point[Y],
        point[Z],
        list(point[EXTRUSION]),
        list(point[TOOL_CHANGES]),
        point[FILAMENT_CHANGES],
        _motors(point),
    )


def _zero(point):
    return (
        0.0,
        0.0,
        0.0,
        [0.0] * len(point[EXTRUSION]),
        [0] * len(point[TOOL_CHANGES]),
        0,
        {motor: 0.0 for motor in _motors(point)},
    )


def _between(start, end, share):
    return start + (end - start) * share


def _isNumber(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)
