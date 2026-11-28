
# coding=utf-8
from __future__ import absolute_import

import math
import re
# copied from gcodeinterpreter.py Version OP 1.7.2

class Vector3D(object):
    """
    3D vector value

    Supports addition, subtraction and multiplication with a scalar value (float, int) as well as calculating the
    length of the vector.

    Examples:

    >>> a = Vector3D(1.0, 1.0, 1.0)
    >>> b = Vector3D(4.0, 4.0, 4.0)
    >>> a + b == Vector3D(5.0, 5.0, 5.0)
    True
    >>> b - a == Vector3D(3.0, 3.0, 3.0)
    True
    >>> abs(a - b) == Vector3D(3.0, 3.0, 3.0)
    True
    >>> a * 2 == Vector3D(2.0, 2.0, 2.0)
    True
    >>> a * 2 == 2 * a
    True
    >>> a.length == math.sqrt(a.x ** 2 + a.y ** 2 + a.z ** 2)
    True
    >>> copied_a = Vector3D(a)
    >>> a == copied_a
    True
    >>> copied_a.x == a.x and copied_a.y == a.y and copied_a.z == a.z
    True
    """

    def __init__(self, *args):
        if len(args) == 3:
            (self.x, self.y, self.z) = args

        elif len(args) == 1:
            # copy constructor
            other = args[0]
            if not isinstance(other, Vector3D):
                raise ValueError("Object to copy must be a Vector3D instance")

            self.x = other.x
            self.y = other.y
            self.z = other.z

    @property
    def length(self):
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)

    def __add__(self, other):
        try:
            if len(other) == 3:
                return Vector3D(self.x + other[0], self.y + other[1], self.z + other[2])
        except TypeError:
            # doesn't look like a 3-tuple
            pass

        try:
            return Vector3D(self.x + other.x, self.y + other.y, self.z + other.z)
        except AttributeError:
            # also doesn't look like a Vector3D
            pass

        raise TypeError(
            "other must be a Vector3D instance or a list or tuple of length 3"
        )

    def __sub__(self, other):
        try:
            if len(other) == 3:
                return Vector3D(self.x - other[0], self.y - other[1], self.z - other[2])
        except TypeError:
            # doesn't look like a 3-tuple
            pass

        try:
            return Vector3D(self.x - other.x, self.y - other.y, self.z - other.z)
        except AttributeError:
            # also doesn't look like a Vector3D
            pass

        raise TypeError(
            "other must be a Vector3D instance or a list or tuple of length 3"
        )

    def __mul__(self, other):
        try:
            return Vector3D(self.x * other, self.y * other, self.z * other)
        except TypeError:
            # doesn't look like a scalar
            pass

        raise ValueError("other must be a float or int value")

    def __rmul__(self, other):
        return self.__mul__(other)

    def __abs__(self):
        return Vector3D(abs(self.x), abs(self.y), abs(self.z))

    def __eq__(self, other):
        if not isinstance(other, Vector3D):
            return False
        return self.x == other.x and self.y == other.y and self.z == other.z

    def __str__(self):
        return "Vector3D(x={}, y={}, z={}, length={})".format(
            self.x, self.y, self.z, self.length
        )


regex_command = re.compile(
    r"^\s*((?P<codeGM>[GM]\d+)(\.(?P<subcode>\d+))?|(?P<codeT>T)(?P<tool>\d+))"
)
"""Regex for a GCODE command."""

# Arc planes as in Marlin: first axis, second axis, linear axis and the offset codes
# of the first and second axis.
ARC_PLANES = {
    "G17": ("x", "y", "z", "I", "J"),
    "G18": ("z", "x", "y", "K", "I"),
    "G19": ("y", "z", "x", "J", "K"),
}

# An arc whose target is this close to its start is a full circle (Marlin's NEAR).
ARC_EPSILON = 0.000001


def _arcTravel(radius, startAngle, sweep):
    """Distance covered on each of the two plane axes by a circular arc.

    Between multiples of 90 degrees both coordinates change monotonically, so the arc
    is split there and the coordinate changes of the pieces are summed up.
    """
    low, high = sorted((startAngle, startAngle + sweep))
    quarter = math.pi / 2
    angles = [low]
    k = math.floor(low / quarter) + 1
    while k * quarter < high:
        angles.append(k * quarter)
        k += 1
    angles.append(high)

    first = second = 0.0
    for a, b in zip(angles, angles[1:]):
        first += abs(math.cos(b) - math.cos(a))
        second += abs(math.sin(b) - math.sin(a))
    return first * radius, second * radius


class Odometer(object):

    def __init__(self, extrusionChangedListener=None, totalAxisTraveling = None, totalExtrusionTraveleing = None):
        # self._logger = logging.getLogger(__name__)
        self.extrusionChangedListener = extrusionChangedListener
        self.max_extruders = 10
        self.g90_extruder = False

        self.scale = 1.0    # mm or inch
        if (totalAxisTraveling == None):
            self.totalAxisTraveling = Vector3D(0.0, 0.0, 0.0)
        else:
            self.totalAxisTraveling = totalAxisTraveling
        if (totalExtrusionTraveleing == None):
            self.totalExtrusionTraveleing = [0.0]
        else:
            self.totalExtrusionTraveleing = totalExtrusionTraveleing
        self.reset()

    def set_g90_extruder(self, flag=False):
        self.g90_extruder = flag

    def reset(self):
        self.currentE = [0.0]
        self.totalExtrusion = [0.0]
        self.lastTotalExtrusion = [0.0]
        self.maxExtrusion = [0.0]
        self.currentExtruder = 0    # Tool Id
        self.relativeE = False
        self.relativeMode = False
        self.duplicationMode = False
        self.scale = 1.0
        self.arcPlane = "G17"
        self.lastPos = Vector3D(0.0, 0.0, 0.0)
        self.pos = Vector3D(0.0, 0.0, 0.0)
        # self.totalAxisTraveling = Vector3D(0.0, 0.0, 0.0)
        # self.totalExtrusionTraveleing = [0.0]
        # self._fireExtrusionChangedEvent()
        pass

    # reset only the extruded ammount, the other values like relative/absolute mode must be untouched
    def reset_extruded_length(self):
        # for toolIndex in range(len(self.maxExtrusion)):
        # 	self.maxExtrusion[toolIndex] = 0.0
        # 	self.totalExtrusion[toolIndex] = 0.0
        # yes, it it changed, but the UI should present last used value self._fireExtrusionChangedEvent()
        pass

    def processGCodeLine(self, line):

        # save last position
        self.lastPos = self.pos
        self.lastTotalExtrusion = self.totalExtrusion.copy()

        # Per-axis distance of this line, None if the head did not move
        travel = None
        match = regex_command.search(line)
        gcode = tool = None
        if match:
            values = match.groupdict()
            if "codeGM" in values and values["codeGM"]:
                gcode = values["codeGM"]
            elif "codeT" in values and values["codeT"]:
                gcode = values["codeT"]
                tool = int(values["tool"])

        # G codes
        if gcode in ("G0", "G1"):  # Move
            x = self._getCodeFloat(line, "X")
            y = self._getCodeFloat(line, "Y")
            z = self._getCodeFloat(line, "Z")

            self.pos = self._targetPosition(x, y, z)
            if x is not None or y is not None or z is not None:
                travel = abs(self.pos - self.lastPos)
            self._processExtrusion(self._getCodeFloat(line, "E"))

        elif gcode in ("G2", "G3"):  # Arc move, G2 clockwise
            arc = self._processArc(gcode == "G2", line)
            # The firmware rejects an arc without a valid center, so nothing moves
            if arc is not None:
                self.pos, travel = arc
                self._processExtrusion(self._getCodeFloat(line, "E"))

        elif gcode in ARC_PLANES:  # Plane for arcs
            self.arcPlane = gcode
        elif gcode == "G20":  # Units are inches
            self.scale = 25.4
        elif gcode == "G21":  # Units are mm
            self.scale = 1.0
        elif gcode == "G28":  # Home
            x = self._getCodeFloat(line, "X")
            y = self._getCodeFloat(line, "Y")
            z = self._getCodeFloat(line, "Z")
            origin = Vector3D(0.0, 0.0, 0.0)
            if x is None and y is None and z is None:
                self.pos = origin
            else:
                self.pos = Vector3D(self.pos)
                if x is not None:
                    self.pos.x = origin.x
                if y is not None:
                    self.pos.y = origin.y
                if z is not None:
                    self.pos.z = origin.z
        elif gcode == "G90":  # Absolute position
            self.relativeMode = False
            if self.g90_extruder:
                self.relativeE = False
        elif gcode == "G91":  # Relative position
            self.relativeMode = True
            if self.g90_extruder:
                self.relativeE = True

        elif gcode == "G92":    # Set Position
            x = self._getCodeFloat(line, "X")
            y = self._getCodeFloat(line, "Y")
            z = self._getCodeFloat(line, "Z")
            e = self._getCodeFloat(line, "E")

            if e is None and x is None and y is None and z is None:
                # no parameters, set all axis to 0
                self.currentE[self.currentExtruder] = 0.0
                self.pos.x = 0.0
                self.pos.y = 0.0
                self.pos.z = 0.0
            else:
                # some parameters set, only set provided axes
                if e is not None:
                    self.currentE[self.currentExtruder] = e
                if x is not None:
                    self.pos.x = x
                if y is not None:
                    self.pos.y = y
                if z is not None:
                    self.pos.z = z
        # M codes
        elif gcode == "M82":  # Absolute E
            self.relativeE = False
        elif gcode == "M83":  # Relative E
            self.relativeE = True

        if travel is not None:
            self.totalAxisTraveling.x = self.totalAxisTraveling.x + travel.x
            self.totalAxisTraveling.y = self.totalAxisTraveling.y + travel.y
            self.totalAxisTraveling.z = self.totalAxisTraveling.z + travel.z

        currentExtrusionTraveling = self._calcCurrentExtrusionTraveleing(self.totalExtrusion, self.lastTotalExtrusion)
        self.totalExtrusionTraveleing = self._calcTotalExtrusionTraveling(currentExtrusionTraveling, self.totalExtrusionTraveleing)

    def _targetPosition(self, x, y, z):
        """End point of a move; an omitted axis keeps its position."""
        if self.relativeMode:
            return self.pos + (
                x * self.scale if x is not None else 0.0,
                y * self.scale if y is not None else 0.0,
                z * self.scale if z is not None else 0.0,
            )
        return Vector3D(
            x * self.scale if x is not None else self.pos.x,
            y * self.scale if y is not None else self.pos.y,
            z * self.scale if z is not None else self.pos.z,
        )

    def _processExtrusion(self, e):
        if e is None:
            return
        if not (self.relativeMode or self.relativeE):
            # absolute E: the amount is the difference to the current value
            e -= self.currentE[self.currentExtruder]

        self.totalExtrusion[self.currentExtruder] += e
        self.currentE[self.currentExtruder] += e
        self.maxExtrusion[self.currentExtruder] = max(
            self.maxExtrusion[self.currentExtruder], self.totalExtrusion[self.currentExtruder]
        )

        if self.currentExtruder == 0 and len(self.currentE) > 1 and self.duplicationMode:
            # Copy first extruder length to other extruders
            for i in range(1, len(self.currentE)):
                self.totalExtrusion[i] += e
                self.currentE[i] += e
                self.maxExtrusion[i] = max(self.maxExtrusion[i], self.totalExtrusion[i])

    def _processArc(self, clockwise, line):
        """End point and per-axis travel of a G2/G3 arc, None if the arc is invalid.

        Follows Marlin: I/J/K are relative to the start, R > 0 takes the short way,
        R < 0 the long way, and an arc ending at its start is a full circle.
        """
        first, second, linear, firstOffset, secondOffset = ARC_PLANES[self.arcPlane]
        start = self.pos
        target = self._targetPosition(
            self._getCodeFloat(line, "X"),
            self._getCodeFloat(line, "Y"),
            self._getCodeFloat(line, "Z"),
        )
        p0, q0 = getattr(start, first), getattr(start, second)
        p1, q1 = getattr(target, first), getattr(target, second)
        endsAtStart = abs(p1 - p0) < ARC_EPSILON and abs(q1 - q0) < ARC_EPSILON

        # Offset from the start to the center
        offsetP = offsetQ = 0.0
        r = self._getCodeFloat(line, "R")
        if r is not None:
            r *= self.scale
            if r and not endsAtStart:
                dx, dy = p1 - p0, q1 - q0
                d = math.hypot(dx, dy)
                sign = -1.0 if clockwise != (r < 0) else 1.0
                h2 = (r - d / 2) * (r + d / 2)
                h = math.sqrt(h2) if h2 > 0 else 0.0
                offsetP = (p0 + p1) / 2 - sign * h * dy / d - p0
                offsetQ = (q0 + q1) / 2 + sign * h * dx / d - q0
        else:
            offsetP = (self._getCodeFloat(line, firstOffset) or 0.0) * self.scale
            offsetQ = (self._getCodeFloat(line, secondOffset) or 0.0) * self.scale
        if not offsetP and not offsetQ:
            return None

        centerP, centerQ = p0 + offsetP, q0 + offsetQ
        radius = math.hypot(offsetP, offsetQ)
        startAngle = math.atan2(-offsetQ, -offsetP)

        if endsAtStart:
            sweep = -2 * math.pi if clockwise else 2 * math.pi
        else:
            # Signed angle from the start vector to the target vector
            tP, tQ = p1 - centerP, q1 - centerQ
            sweep = math.atan2(-offsetP * tQ + offsetQ * tP, -offsetP * tP - offsetQ * tQ)
            if clockwise and sweep > 0:
                sweep -= 2 * math.pi
            elif not clockwise and sweep < 0:
                sweep += 2 * math.pi

        travelP, travelQ = _arcTravel(radius, startAngle, sweep)
        # The firmware ends with a straight segment if the target is not on the circle
        endAngle = startAngle + sweep
        travelP += abs(p1 - (centerP + radius * math.cos(endAngle)))
        travelQ += abs(q1 - (centerQ + radius * math.sin(endAngle)))

        travel = Vector3D(0.0, 0.0, 0.0)
        setattr(travel, first, travelP)
        setattr(travel, second, travelQ)
        setattr(travel, linear, abs(getattr(target, linear) - getattr(start, linear)))
        return target, travel


    def getTotalAxisTraveling(self):
        return self.totalAxisTraveling

    def getTotalExtrusionTraveling(self):
        return self.totalExtrusionTraveleing


    def _fireExtrusionChangedEvent(self):
        if (self.extrusionChangedListener != None):
            self.extrusionChangedListener(self.getExtrusionAmount())

    def _calcCurrentExtrusionTraveleing(self, totalExtrusion, lastTotalExtrusion):
        result = []
        for toolIndex in range(len(totalExtrusion)):
            total = totalExtrusion[toolIndex]
            last = lastTotalExtrusion[toolIndex]
            result.append(abs(last - total))
        return result

    def _calcTotalExtrusionTraveling(self, currentExtrusionTraveling, totalExtrusionTraveleing):
        result = []
        for toolIndex in range(len(currentExtrusionTraveling)):
            currentTravel = currentExtrusionTraveling[toolIndex]
            totalTravel = totalExtrusionTraveleing[toolIndex]
            result.append(totalTravel + currentTravel)
        return result


    def _getCodeInt(self, line, code):
        return self._getCode(line, code, int)

    def _getCodeFloat(self, line, code):
        return self._getCode(line, code, float)

    def _getCode(self, line, code, c):
        n = line.find(code) + 1
        if n < 1:
            return None
        m = line.find(" ", n)
        try:
            if m < 0:
                result = c(line[n:])
            else:
                result = c(line[n:m])
        except ValueError:
            return None

        if math.isnan(result) or math.isinf(result):
            return None

        return result




if __name__ == "__main__":
    print("START !!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
    odometer = Odometer()

    odometer.processGCodeLine("G0 X12")
    # odometer.processGCodeLine("G0 X-12")
    # odometer.processGCodeLine("G91")
    # odometer.processGCodeLine("G0 X-1")
    # odometer.processGCodeLine("G0 X12")

    # odometer.processGCodeLine("G0 E12")
    # odometer.processGCodeLine("G91")
    # odometer.processGCodeLine("G0 E-13")



    # odometer.processGCodeLine("G2 X125 Y32 I10.5 J10.5")
    # odometer.processGCodeLine("G0 F1500 ; set the feedrate to 1500 mm/min")
    # odometer.processGCodeLine("G1 X90.6 Y13.8 ; move to 90.6mm on the X axis and 13.8mm on the Y axis")

    # filename = "/Users/o0632/Library/Application Support/OctoPrint/uploads/prusa22-messschieber_boden.gcode"
    filename = "/Users/o0632/0_Projekte/3DDruck/OctoPrint/OctoPrint-MaintenanceManager/testdata/xyzCalibration_cube.gcode"
    lines = None
    with open(filename) as file:
        lines = file.readlines()
    for line in lines:
        odometer.processGCodeLine(line)

    print("Axis-Traveling: " + str(odometer.getTotalAxisTraveling()))
    print("Extrusion-Traveling: " + str(odometer.getTotalExtrusionTraveling()))
