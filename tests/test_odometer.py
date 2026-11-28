"""Tests for the Odometer: axis and extruder travel from G-code lines."""

import math

import pytest

from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer


def run(*lines):
    odometer = Odometer()
    for line in lines:
        odometer.processGCodeLine(line)
    return odometer


def axes(odometer):
    travel = odometer.getTotalAxisTraveling()
    return pytest.approx((travel.x, travel.y, travel.z), abs=1e-9)


def position(odometer):
    return pytest.approx((odometer.pos.x, odometer.pos.y, odometer.pos.z), abs=1e-9)


def extrusion(odometer):
    return pytest.approx(odometer.getTotalExtrusionTraveling()[0], abs=1e-9)


# ~~ linear moves


def test_linear_moves_count_each_axis_on_its_own():
    odometer = run("G1 X10 Y5", "G91", "G1 X-3 Z0.2")
    assert axes(odometer) == (13, 5, 0.2)
    assert position(odometer) == (7, 5, 0.2)


# ~~ arcs


def test_arc_is_counted_and_the_next_move_starts_at_its_end():
    # Semicircle over the top, then 10 mm on Y.
    odometer = run("G2 X20 Y0 I10 J0", "G1 Y10")
    assert axes(odometer) == (20, 30, 0)
    assert position(odometer) == (20, 10, 0)


def test_counterclockwise_arc_takes_the_other_side():
    odometer = run("G3 X20 Y0 I10 J0")
    assert axes(odometer) == (20, 20, 0)
    assert position(odometer) == (20, 0, 0)


def test_arc_over_an_extreme_point_counts_the_way_there_and_back():
    a = 10 / math.sqrt(2)
    odometer = run(f"G92 X{a} Y{a}", f"G3 X{-a} Y{a} I{-a} J{-a}")
    # 45 to 135 degrees on r = 10: X straight across, Y up to 10 and back.
    assert axes(odometer) == (2 * a, 2 * (10 - a), 0)


def test_arc_ending_at_its_start_is_a_full_circle():
    odometer = run("G2 I10")
    assert axes(odometer) == (40, 40, 0)
    assert position(odometer) == (0, 0, 0)


def test_radius_form_takes_the_short_way_for_a_positive_radius():
    odometer = run("G92 X10 Y0", "G3 X0 Y10 R10")
    assert axes(odometer) == (10, 10, 0)
    assert position(odometer) == (0, 10, 0)


def test_radius_form_takes_the_long_way_for_a_negative_radius():
    odometer = run("G92 X10 Y0", "G3 X0 Y10 R-10")
    assert axes(odometer) == (30, 30, 0)


def test_clockwise_radius_form_mirrors_the_center():
    # Same end points as above, clockwise: center at (10, 10), quarter circle.
    odometer = run("G92 X10 Y0", "G2 X0 Y10 R10")
    assert axes(odometer) == (10, 10, 0)


def test_target_off_the_circle_adds_the_final_straight_segment():
    # Firmware runs the circle of the start radius and goes straight to the target.
    odometer = run("G2 X20 Y1 I10 J0")
    arcEndY = 10 * math.sin(math.atan2(1, 10))
    # Y: up to 10, down to the arc end, then the last bit up to 1.
    assert axes(odometer) == (20, 10 + (10 - arcEndY) + (1 - arcEndY), 0)
    assert position(odometer) == (20, 1, 0)


def test_relative_arc_end_point_is_added_to_the_position():
    odometer = run("G92 X5 Y5", "G91", "G2 X20 Y0 I10 J0")
    assert axes(odometer) == (20, 20, 0)
    assert position(odometer) == (25, 5, 0)


def test_helical_arc_counts_the_linear_axis():
    odometer = run("G2 X20 Y0 Z2 I10 J0")
    assert axes(odometer) == (20, 20, 2)


def test_inch_units_apply_to_the_arc_offsets():
    odometer = run("G20", "G2 X1 Y0 I0.5 J0")
    assert axes(odometer) == (25.4, 25.4, 0)
    assert position(odometer) == (25.4, 0, 0)


def test_arc_in_the_zx_plane_moves_x_and_z():
    odometer = run("G18", "G2 X20 Z0 I10 K0")
    assert axes(odometer) == (20, 0, 20)
    assert position(odometer) == (20, 0, 0)


def test_back_to_the_xy_plane():
    odometer = run("G19", "G17", "G2 X20 Y0 I10 J0")
    assert axes(odometer) == (20, 20, 0)


def test_extrusion_on_arcs_in_absolute_and_relative_mode():
    odometer = run(
        "M82",
        "G92 E0",
        "G2 X20 Y0 I10 J0 E1.5",
        "M83",
        "G3 X0 Y0 I-10 J0 E0.5",
    )
    assert extrusion(odometer) == 2.0


@pytest.mark.parametrize(
    "line",
    [
        "G2 X10 Y0 E1",  # no center
        "G2 X10 Y0 I0 J0 E1",  # center on the start point
        "G2 R5 E1",  # radius form cannot draw a full circle
        "G2 X10 Y0 R0 E1",
    ],
)
def test_invalid_arc_is_ignored_like_the_firmware_does(line):
    odometer = run("M82", line)
    assert axes(odometer) == (0, 0, 0)
    assert position(odometer) == (0, 0, 0)
    assert extrusion(odometer) == 0
