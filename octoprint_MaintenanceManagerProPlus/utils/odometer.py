"""Count axis travel, extrusion, motor travel and tool changes from G-code."""

import math
import re

from octoprint_MaintenanceManagerProPlus.utils import kinematics

# copied from gcodeinterpreter.py Version OP 1.7.2


class Vector3D:
    """
    3D vector value

    Supports addition, subtraction and multiplication with a scalar value (float, int) as
    well as calculating the length of the vector.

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
        """Return the Euclidean length of the vector."""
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

# Klipper's own tool selection, as some print files use it instead of T<n>.
regex_activate_extruder = re.compile(
    r"^\s*ACTIVATE_EXTRUDER\b.*\bEXTRUDER=extruder(?P<tool>\d*)\b", re.IGNORECASE
)

# Higher tool numbers select no filament slot but firmware functions (Bambu T255, T1000).
MAX_FILAMENT_SLOT = 254

# Arc planes as in Marlin: first axis, second axis, linear axis and the offset codes
# of the first and second axis.
ARC_PLANES = {
    "G17": ("x", "y", "z", "I", "J"),
    "G18": ("z", "x", "y", "K", "I"),
    "G19": ("y", "z", "x", "J", "K"),
}

# An arc whose target is this close to its start is a full circle (Marlin's NEAR).
ARC_EPSILON = 0.000001


class Odometer:
    """Follow G-code lines and add up travel, extrusion and tool and filament changes."""

    def __init__(
        self,
        extrusionChangedListener=None,
        totalAxisTraveling=None,
        totalExtrusionTraveleing=None,
        toolChanges=None,
        filamentChanges=0,
        tools=1,
        filamentChanger=False,
        motorTravel=None,
        kinematicsModel=None,
    ):
        # self._logger = logging.getLogger(__name__)
        self.extrusionChangedListener = extrusionChangedListener
        self.g90_extruder = False

        self.scale = 1.0  # mm or inch
        if totalAxisTraveling == None:
            self.totalAxisTraveling = Vector3D(0.0, 0.0, 0.0)
        else:
            self.totalAxisTraveling = totalAxisTraveling
        if totalExtrusionTraveleing == None:
            self.totalExtrusionTraveleing = [0.0]
        else:
            self.totalExtrusionTraveleing = totalExtrusionTraveleing
        # How often each tool head was picked up, and filament changes on one nozzle.
        self.toolChanges = list(toolChanges) if toolChanges else [0]
        self.filamentChanges = filamentChanges or 0
        self.tools = 1
        self.filamentChanger = False
        # Travel per motor id, for kinematics whose motors drive several axes.
        self.totalMotorTravel = dict(motorTravel or {})
        self.kinematics = None
        self._motors = ()
        self.reset()
        self.setTools(tools, filamentChanger)
        self.setKinematics(kinematicsModel)

    def setTools(self, tools=1, filamentChanger=False):
        """Sets the tool heads and whether one nozzle takes filament from a changer.

        With several heads T<n> picks up head n; with one head and a changer it
        selects a filament slot; otherwise it is ignored.
        """
        self.tools = max(1, int(tools or 1))
        self.filamentChanger = bool(filamentChanger) and self.tools == 1
        self._ensureTools(self.tools)
        if self.currentExtruder >= self.tools:
            self.currentExtruder = 0
        self.forgetTool()

    def setKinematics(self, model=None):
        """Sets the motor model (utils/kinematics.py); None counts the axes only."""
        self._motors = kinematics.motors(model)
        self.kinematics = model if self._motors else None
        for motor, _ in self._motors:
            self.totalMotorTravel.setdefault(motor, 0.0)

    def forgetTool(self):
        """The selected head or slot is unknown again: the next T<n> only sets it."""
        self.activeTool = None

    def set_g90_extruder(self, flag=False):
        """Set whether G90/G91 also switch the extruder between absolute and relative
        mode.
        """
        self.g90_extruder = flag

    def reset(self):
        """Reset position and extrusion state, as at the start of a print."""
        self.currentE = [0.0]
        self.totalExtrusion = [0.0]
        self.lastTotalExtrusion = [0.0]
        self.maxExtrusion = [0.0]
        self.currentExtruder = 0  # Tool head the extrusion is booked on
        # Selected head or filament slot, None while unknown.
        self.activeTool = None
        self.relativeE = False
        self.relativeMode = False
        self.duplicationMode = False
        self.scale = 1.0
        self.arcPlane = "G17"
        self.lastPos = Vector3D(0.0, 0.0, 0.0)
        self.pos = Vector3D(0.0, 0.0, 0.0)
        self._ensureTools(self.tools)
        # self.totalAxisTraveling = Vector3D(0.0, 0.0, 0.0)
        # self.totalExtrusionTraveleing = [0.0]
        # self._fireExtrusionChangedEvent()
        pass

    # reset only the extruded amount, the other values like relative/absolute mode must be
    # untouched
    def reset_extruded_length(self):
        """Keep the last extruded length for the UI; nothing is reset."""
        # for toolIndex in range(len(self.maxExtrusion)):
        # 	self.maxExtrusion[toolIndex] = 0.0
        # 	self.totalExtrusion[toolIndex] = 0.0
        # yes, it it changed, but the UI should present last used value
        # self._fireExtrusionChangedEvent()
        pass

    def _ensureTools(self, count):
        """Makes every per-head list at least count long."""
        for values in (
            self.currentE,
            self.totalExtrusion,
            self.lastTotalExtrusion,
            self.maxExtrusion,
            self.totalExtrusionTraveleing,
        ):
            values.extend([0.0] * (count - len(values)))
        self.toolChanges.extend([0] * (count - len(self.toolChanges)))

    def _selectTool(self, number):
        """T<n>: picks up head n or selects filament slot n; counts a real change."""
        if self.tools > 1:
            if number >= self.tools:
                return
            if self.activeTool is not None and number != self.activeTool:
                self.toolChanges[number] += 1
            self.activeTool = number
            self.currentExtruder = number
        elif self.filamentChanger:
            if number > MAX_FILAMENT_SLOT:
                return
            if self.activeTool is not None and number != self.activeTool:
                self.filamentChanges += 1
            self.activeTool = number

    def processGCodeLine(self, line):
        """Update position and counters from one G-code line."""

        # save last position
        self.lastPos = self.pos
        self.lastTotalExtrusion = self.totalExtrusion.copy()

        # Per-axis distance of this line, None if the head did not move
        travel = None
        match = regex_command.search(line)
        gcode = None
        if match:
            values = match.groupdict()
            if "codeGM" in values and values["codeGM"]:
                gcode = values["codeGM"]
            elif "codeT" in values and values["codeT"]:
                gcode = values["codeT"]

        # G codes
        if gcode == "T":  # Tool change
            self._selectTool(int(values["tool"]))
        elif gcode is None and self.tools > 1:
            activate = regex_activate_extruder.search(line)
            if activate:
                self._selectTool(int(activate.group("tool") or 0))
        elif gcode in ("G0", "G1"):  # Move
            x = self._getCodeFloat(line, "X")
            y = self._getCodeFloat(line, "Y")
            z = self._getCodeFloat(line, "Z")

            self.pos = self._targetPosition(x, y, z)
            if x is not None or y is not None or z is not None:
                delta = self.pos - self.lastPos
                travel = abs(delta)
                if self._motors:
                    self._addMotorTravel(
                        {
                            motor: kinematics.lineTravel(
                                coefficients, (delta.x, delta.y, delta.z)
                            )
                            for motor, coefficients in self._motors
                        }
                    )
            self._processExtrusion(self._getCodeFloat(line, "E"))

        elif gcode in ("G2", "G3"):  # Arc move, G2 clockwise
            arc = self._processArc(gcode == "G2", line)
            # The firmware rejects an arc without a valid center, so nothing moves
            if arc is not None:
                self.pos, travel, motorTravel = arc
                self._addMotorTravel(motorTravel)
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

        elif gcode == "G92":  # Set Position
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

        currentExtrusionTraveling = self._calcCurrentExtrusionTraveleing(
            self.totalExtrusion, self.lastTotalExtrusion
        )
        self.totalExtrusionTraveleing = self._calcTotalExtrusionTraveling(
            currentExtrusionTraveling, self.totalExtrusionTraveleing
        )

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
            self.maxExtrusion[self.currentExtruder],
            self.totalExtrusion[self.currentExtruder],
        )

        if self.currentExtruder == 0 and len(self.currentE) > 1 and self.duplicationMode:
            # Copy first extruder length to other extruders
            for i in range(1, len(self.currentE)):
                self.totalExtrusion[i] += e
                self.currentE[i] += e
                self.maxExtrusion[i] = max(self.maxExtrusion[i], self.totalExtrusion[i])

    def _addMotorTravel(self, travel):
        for motor, mm in travel.items():
            self.totalMotorTravel[motor] = self.totalMotorTravel.get(motor, 0.0) + mm

    def _processArc(self, clockwise, line):
        """End point, per-axis and per-motor travel of a G2/G3 arc, None if the arc
        is invalid.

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

        travelP, travelQ = kinematics.arcAxisTravel(radius, startAngle, sweep)
        # The firmware ends with a straight segment if the target is not on the circle
        endAngle = startAngle + sweep
        travelP += abs(p1 - (centerP + radius * math.cos(endAngle)))
        travelQ += abs(q1 - (centerQ + radius * math.sin(endAngle)))

        travel = Vector3D(0.0, 0.0, 0.0)
        setattr(travel, first, travelP)
        setattr(travel, second, travelQ)
        setattr(travel, linear, abs(getattr(target, linear) - getattr(start, linear)))
        motorTravel = {
            motor: kinematics.arcTravel(
                coefficients,
                (first, second, linear),
                (centerP, centerQ),
                radius,
                startAngle,
                sweep,
                start,
                target,
            )
            for motor, coefficients in self._motors
        }
        return target, travel, motorTravel

    def getTotalAxisTraveling(self):
        """Return the total axis travel."""
        return self.totalAxisTraveling

    def getTotalExtrusionTraveling(self):
        """Return the total extrusion length."""
        return self.totalExtrusionTraveleing

    def getLastExtrusion(self):
        """(tool head, mm) the last line extruded or retracted."""
        head = self.currentExtruder
        before = self.lastTotalExtrusion
        last = before[head] if head < len(before) else 0.0
        return head, abs(self.totalExtrusion[head] - last)

    def getMotorTravel(self):
        """Return the travel per motor."""
        return self.totalMotorTravel

    def getToolChanges(self):
        """Return the number of tool changes."""
        return self.toolChanges

    def getFilamentChanges(self):
        """Return the number of filament changes."""
        return self.filamentChanges

    def _fireExtrusionChangedEvent(self):
        if self.extrusionChangedListener != None:
            self.extrusionChangedListener(self.getExtrusionAmount())

    def _calcCurrentExtrusionTraveleing(self, totalExtrusion, lastTotalExtrusion):
        result = []
        for toolIndex in range(len(totalExtrusion)):
            total = totalExtrusion[toolIndex]
            last = (
                lastTotalExtrusion[toolIndex]
                if toolIndex < len(lastTotalExtrusion)
                else 0.0
            )
            result.append(abs(last - total))
        return result

    def _calcTotalExtrusionTraveling(
        self, currentExtrusionTraveling, totalExtrusionTraveleing
    ):
        # Heads beyond either list keep their total or count from zero.
        result = list(totalExtrusionTraveleing)
        result.extend([0.0] * (len(currentExtrusionTraveling) - len(result)))
        for toolIndex, currentTravel in enumerate(currentExtrusionTraveling):
            result[toolIndex] += currentTravel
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
