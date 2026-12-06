"""Tests for kinematics: motor models and how far each motor turns."""

import math

import pytest

from octoprint_MaintenanceManagerProPlus.utils import kinematics
from octoprint_MaintenanceManagerProPlus.utils.odometer import Vector3D

COREXY_A = (1.0, 1.0, 0.0)
COREXY_B = (1.0, -1.0, 0.0)
COREXZ_A = (1.0, 0.0, 1.0)


def sampled(coefficients, start, center, radius, startAngle, sweep, plane, steps=20000):
    """Motor travel along an arc by fine sampling, for comparison."""
    first, second, linear = plane
    axes = kinematics.AXES
    travel = 0.0
    previous = None
    for step in range(steps + 1):
        share = step / steps
        angle = startAngle + sweep * share
        point = {
            first: center[0] + radius * math.cos(angle),
            second: center[1] + radius * math.sin(angle),
            linear: getattr(start, linear),
        }
        value = sum(c * point[axis] for c, axis in zip(coefficients, axes))
        if previous is not None:
            travel += abs(value - previous)
        previous = value
    return travel


# ~~ models


@pytest.mark.parametrize(
    "kinematicsValue, detail, model",
    [
        ("corexy", None, kinematics.COREXY),
        ("corexy", "corexy", kinematics.COREXY),
        ("corexy", "limited_corexy", kinematics.COREXY),
        ("corexy", "corexz", kinematics.COREXZ),
        ("corexy", "Limited_CoreXZ", kinematics.COREXZ),
        ("corexy", "hybrid_corexy", kinematics.HYBRID_COREXY),
        ("corexy", "hybrid_corexz", kinematics.HYBRID_COREXZ),
        ("corexy", "something_new", kinematics.COREXY),
        ("cartesian", None, None),
        ("delta", "delta", None),
        ("other", "rotary_delta", None),
        (None, None, None),
    ],
)
def test_model_of_a_kinematics_value(kinematicsValue, detail, model):
    assert kinematics.modelOf(kinematicsValue, detail) == model


def test_motors_that_follow_one_axis_are_left_out():
    assert kinematics.motorIds(kinematics.COREXY) == ["a", "b"]
    assert kinematics.motorIds(kinematics.COREXZ) == ["a", "b"]
    assert kinematics.motorIds(kinematics.HYBRID_COREXY) == ["a"]
    assert kinematics.motorIds(None) == []
    assert kinematics.motors("cartesian") == ()


@pytest.mark.parametrize(
    "coefficients, text",
    [
        (COREXY_A, "X+Y"),
        (COREXY_B, "X-Y"),
        ((1.0, 0.0, -1.0), "X-Z"),
        ((-1.0, 1.0, 0.0), "-X+Y"),
    ],
)
def test_formula_names_the_axes_a_motor_follows(coefficients, text):
    assert kinematics.formula(coefficients) == text


# ~~ straight moves


def test_corexy_motors_on_straight_moves():
    # Along X both motors turn; on the diagonal only one does.
    assert kinematics.lineTravel(COREXY_A, (10, 0, 0)) == 10
    assert kinematics.lineTravel(COREXY_B, (10, 0, 0)) == 10
    assert kinematics.lineTravel(COREXY_A, (10, 10, 0)) == 20
    assert kinematics.lineTravel(COREXY_B, (10, 10, 0)) == 0
    assert kinematics.lineTravel(COREXY_A, (0, 0, 5)) == 0


# ~~ arcs


@pytest.mark.parametrize("startAngle", [0.0, 0.3, math.pi / 4, 2.0])
@pytest.mark.parametrize("sweep", [math.pi / 3, -math.pi, 2 * math.pi, -5.0])
def test_corexy_arc_in_the_xy_plane_is_exact(startAngle, sweep):
    radius = 10.0
    center = (3.0, -2.0)
    start = Vector3D(
        center[0] + radius * math.cos(startAngle),
        center[1] + radius * math.sin(startAngle),
        0.0,
    )
    end = startAngle + sweep
    target = Vector3D(
        center[0] + radius * math.cos(end), center[1] + radius * math.sin(end), 0.0
    )
    plane = ("x", "y", "z")
    for coefficients in (COREXY_A, COREXY_B):
        exact = kinematics.arcTravel(
            coefficients, plane, center, radius, startAngle, sweep, start, target
        )
        assert exact == pytest.approx(
            sampled(coefficients, start, center, radius, startAngle, sweep, plane),
            rel=1e-6,
        )


def test_corexy_full_circle_turns_each_motor_four_times_the_diagonal_radius():
    start = Vector3D(10.0, 0.0, 0.0)
    travel = kinematics.arcTravel(
        COREXY_A, ("x", "y", "z"), (0.0, 0.0), 10.0, 0.0, 2 * math.pi, start, start
    )
    assert travel == pytest.approx(4 * math.sqrt(2) * 10)


def test_a_helix_whose_linear_axis_drives_the_motor_is_split_into_chords():
    # CoreXZ, arc in XY rising 5 mm in Z: motor a follows X+Z.
    radius = 10.0
    start = Vector3D(radius, 0.0, 0.0)
    target = Vector3D(radius, 0.0, 5.0)
    travel = kinematics.arcTravel(
        COREXZ_A, ("x", "y", "z"), (0.0, 0.0), radius, 0.0, 2 * math.pi, start, target
    )
    segments = math.ceil(2 * math.pi * radius / kinematics.ARC_SEGMENT)
    expected = 0.0
    previous = None
    for step in range(segments + 1):
        share = step / segments
        value = radius * math.cos(2 * math.pi * share) + 5.0 * share
        if previous is not None:
            expected += abs(value - previous)
        previous = value
    assert travel == pytest.approx(expected)
    # Within a fraction of a percent of the smooth curve.
    steps = 20000
    smooth = sum(
        abs(
            radius
            * (
                math.cos(2 * math.pi * (i + 1) / steps)
                - math.cos(2 * math.pi * i / steps)
            )
            + 5.0 / steps
        )
        for i in range(steps)
    )
    assert travel == pytest.approx(smooth, rel=0.001)


def test_a_helix_whose_linear_axis_does_not_drive_the_motor_stays_exact():
    # CoreXY, arc in XY rising in Z: Z has its own motor.
    start = Vector3D(10.0, 0.0, 0.0)
    target = Vector3D(10.0, 0.0, 3.0)
    travel = kinematics.arcTravel(
        COREXY_A, ("x", "y", "z"), (0.0, 0.0), 10.0, 0.0, 2 * math.pi, start, target
    )
    assert travel == pytest.approx(4 * math.sqrt(2) * 10)


def test_a_motor_without_a_share_in_the_plane_counts_the_rise():
    start = Vector3D(10.0, 0.0, 0.0)
    target = Vector3D(10.0, 0.0, 3.0)
    travel = kinematics.arcTravel(
        (0.0, 0.0, 1.0), ("x", "y", "z"), (0.0, 0.0), 10.0, 0.0, math.pi, start, target
    )
    # The half circle ends at X-10, then the straight piece back to X10 adds nothing.
    assert travel == pytest.approx(3.0)


def test_the_straight_piece_to_a_target_off_the_circle_is_added():
    start = Vector3D(10.0, 0.0, 0.0)
    # The firmware ends with a 1 mm move on X when the target is off the circle.
    target = Vector3D(11.0, 0.0, 0.0)
    travel = kinematics.arcTravel(
        COREXY_A, ("x", "y", "z"), (0.0, 0.0), 10.0, 0.0, 2 * math.pi, start, target
    )
    assert travel == pytest.approx(4 * math.sqrt(2) * 10 + 1.0)


def test_arc_axis_travel_splits_at_the_quarters():
    first, second = kinematics.arcAxisTravel(10.0, 0.0, math.pi)
    assert (first, second) == pytest.approx((20.0, 20.0))
