"""Motor travel of printers whose motors do not each drive one axis.

Klipper drives every kinematics except the delta family by linear combinations of
the axes: a motor turns by c·Δp for a move Δp. Motors that drive one axis alone are
left out, since the axis counters count them already.
"""

import math

COREXY = "corexy"
COREXZ = "corexz"
HYBRID_COREXY = "hybrid_corexy"
HYBRID_COREXZ = "hybrid_corexz"

AXES = ("x", "y", "z")

# Motor id and its (x, y, z) coefficients, as Klipper's kinematics set them up.
MOTORS = {
    COREXY: (("a", (1.0, 1.0, 0.0)), ("b", (1.0, -1.0, 0.0))),
    COREXZ: (("a", (1.0, 0.0, 1.0)), ("b", (1.0, 0.0, -1.0))),
    HYBRID_COREXY: (("a", (1.0, -1.0, 0.0)),),
    HYBRID_COREXZ: (("a", (1.0, 0.0, -1.0)),),
}

# Klipper's kinematics names; the limited variants only cap the acceleration.
KLIPPER_MODELS = {
    "corexy": COREXY,
    "limited_corexy": COREXY,
    "corexz": COREXZ,
    "limited_corexz": COREXZ,
    "hybrid_corexy": HYBRID_COREXY,
    "hybrid_corexz": HYBRID_COREXZ,
}

# Arcs whose motors cannot be worked out exactly are split into chords of at most
# this length (mm), Marlin's default arc segment.
ARC_SEGMENT = 1.0
MAX_ARC_SEGMENTS = 10000


def modelOf(kinematics, detail=None):
    """The motor model of a kinematics property value, or None.

    detail is Klipper's own kinematics name; without it CoreXY is plain CoreXY.
    """
    if kinematics != COREXY:
        return None
    return KLIPPER_MODELS.get(str(detail or "").strip().lower(), COREXY)


def motors(model):
    """(motor id, (x, y, z) coefficients) of each counted motor of a model."""
    return MOTORS.get(model, ())


def motorIds(model):
    """Return the motor ids of a kinematics model."""
    return [motor for motor, _ in motors(model)]


def formula(coefficients):
    """The axes a motor follows, such as "X+Y" or "X-Z"."""
    text = ""
    for axis, factor in zip(AXES, coefficients):
        if not factor:
            continue
        sign = "-" if factor < 0 else ("+" if text else "")
        text += sign + axis.upper()
    return text


def lineTravel(coefficients, delta):
    """How far a motor turns on a straight move by delta (dx, dy, dz)."""
    return abs(sum(factor * value for factor, value in zip(coefficients, delta)))


def arcAxisTravel(radius, startAngle, sweep):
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


def arcTravel(coefficients, plane, center, radius, startAngle, sweep, start, target):
    """How far a motor turns on an arc of the odometer, see Odometer._processArc().

    plane names the first, second and linear axis. Exact when the linear axis does
    not move or does not drive the motor; otherwise the arc is split into chords,
    as the firmware does. The straight piece to a target off the circle is added.
    """
    first, second, linear = plane
    factors = dict(zip(AXES, coefficients))
    cp, cq, cl = factors[first], factors[second], factors[linear]
    rise = getattr(target, linear) - getattr(start, linear)
    turn = math.hypot(cp, cq)

    if turn and cl and rise:
        travel = _chordTravel(cp, cq, cl, radius, startAngle, sweep, rise)
    elif turn:
        # cp·cos(a) + cq·sin(a) = turn·sin(a + phase)
        phase = math.atan2(cp, cq)
        travel = turn * arcAxisTravel(radius, startAngle + phase, sweep)[1]
    else:
        travel = abs(cl * rise)

    endAngle = startAngle + sweep
    offFirst = getattr(target, first) - (center[0] + radius * math.cos(endAngle))
    offSecond = getattr(target, second) - (center[1] + radius * math.sin(endAngle))
    return travel + abs(cp * offFirst + cq * offSecond)


def _chordTravel(cp, cq, cl, radius, startAngle, sweep, rise):
    segments = math.ceil(abs(sweep) * radius / ARC_SEGMENT)
    segments = min(MAX_ARC_SEGMENTS, max(1, segments))
    travel = 0.0
    previous = None
    for step in range(segments + 1):
        share = step / segments
        angle = startAngle + sweep * share
        value = radius * (cp * math.cos(angle) + cq * math.sin(angle)) + cl * rise * share
        if previous is not None:
            travel += abs(value - previous)
        previous = value
    return travel
