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


# ~~ homing


@pytest.mark.parametrize(
    "line, expected",
    [
        ("G28", (0, 0, 0)),
        ("G28 T145", (0, 0, 0)),
        ("G28 X", (0, 175, 5)),
        ("G28 Z P0 T300", (50, 175, 0)),
        ("G28 X Y", (0, 0, 5)),
        ("G28 X0 Y0", (0, 0, 5)),
    ],
)
def test_homing_resets_only_the_axes_it_names(line, expected):
    odometer = run("G1 X50 Y175 Z5", line)
    assert position(odometer) == expected


def test_after_homing_z_the_next_move_starts_where_the_head_is():
    # Start code of a Bambu Lab A1 mini: it homes Z twice at a place of its choice.
    odometer = run("G1 X50 Y175 Z5", "G28 Z P0 T300", "G1 X85 Y185")
    assert axes(odometer) == (85, 185, 5)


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


# ~~ tool heads and filament changes


def run_tools(tools, changer, *lines):
    odometer = Odometer(tools=tools, filamentChanger=changer)
    for line in lines:
        odometer.processGCodeLine(line)
    return odometer


def heads(odometer):
    return pytest.approx(odometer.getTotalExtrusionTraveling(), abs=1e-9)


def test_one_head_without_a_changer_ignores_tool_commands():
    odometer = run_tools(1, False, "M83", "T0", "G1 E1", "T1", "G1 E2", "T0")
    assert heads(odometer) == [3]
    assert odometer.getToolChanges() == [0]
    assert odometer.getFilamentChanges() == 0


def test_each_head_gets_its_own_extrusion():
    odometer = run_tools(
        4, False, "M83", "T0", "G1 E1", "T1", "G1 E2", "T3", "G1 E4", "T0", "G1 E0.5"
    )
    assert heads(odometer) == [1.5, 2, 0, 4]


def test_only_a_real_change_counts_and_the_first_tool_just_sets_the_head():
    odometer = run_tools(4, False, "T2", "T1", "T1", "T0", "T1")
    assert odometer.getToolChanges() == [1, 2, 0, 0]


def test_extrusion_before_the_first_tool_command_goes_to_the_first_head():
    odometer = run_tools(2, False, "M83", "G1 E1", "T1", "G1 E2")
    assert heads(odometer) == [1, 2]
    assert odometer.getToolChanges() == [0, 0]


def test_a_tool_the_printer_does_not_have_is_ignored():
    odometer = run_tools(2, False, "M83", "T0", "T5", "G1 E1", "T255")
    assert heads(odometer) == [1, 0]
    assert odometer.getToolChanges() == [0, 0]


def test_forgetting_the_tool_makes_the_next_command_set_it_only():
    odometer = run_tools(2, False, "T0", "T1")
    odometer.forgetTool()
    for line in ("T0", "T1"):
        odometer.processGCodeLine(line)
    assert odometer.getToolChanges() == [0, 2]


def test_absolute_extrusion_is_kept_per_head():
    odometer = run_tools(2, False, "M82", "T0", "G1 E5", "T1", "G1 E3", "T0", "G1 E6")
    assert heads(odometer) == [6, 3]


def test_klipper_activate_extruder_picks_up_a_head():
    odometer = run_tools(
        3,
        False,
        "M83",
        "ACTIVATE_EXTRUDER EXTRUDER=extruder",
        "G1 E1",
        "ACTIVATE_EXTRUDER EXTRUDER=extruder2",
        "G1 E2",
        "ACTIVATE_EXTRUDER EXTRUDER=extruder_stepper",
        "G1 E3",
    )
    assert heads(odometer) == [1, 0, 5]
    assert odometer.getToolChanges() == [0, 0, 1]


def test_a_filament_changer_counts_slot_changes_on_the_one_head():
    odometer = run_tools(
        1, True, "M83", "T0", "G1 E1", "T1", "G1 E2", "T1", "T1000", "T255", "T3"
    )
    assert heads(odometer) == [3]
    assert odometer.getFilamentChanges() == 2
    assert odometer.getToolChanges() == [0]


def test_several_heads_never_count_filament_changes():
    odometer = run_tools(2, True, "T0", "T1")
    assert odometer.getFilamentChanges() == 0
    assert odometer.getToolChanges() == [0, 1]


def test_stored_totals_go_on_and_grow_to_the_heads():
    odometer = Odometer(
        totalExtrusionTraveleing=[10.0],
        toolChanges=[3],
        filamentChanges=4,
        tools=2,
    )
    for line in ("M83", "T0", "T1", "G1 E1"):
        odometer.processGCodeLine(line)
    assert heads(odometer) == [10, 1]
    assert odometer.getToolChanges() == [3, 1]
    assert odometer.getFilamentChanges() == 4


def test_fewer_heads_move_the_extrusion_back_to_the_first():
    odometer = run_tools(3, False, "M83", "T2")
    odometer.setTools(1)
    odometer.processGCodeLine("G1 E1")
    assert heads(odometer) == [1, 0, 0]


# ~~ motors of CoreXY and the like


def motors(odometer):
    return pytest.approx(odometer.getMotorTravel(), abs=1e-9)


def run_model(model, *lines):
    odometer = Odometer(kinematicsModel=model)
    for line in lines:
        odometer.processGCodeLine(line)
    return odometer


def test_without_a_motor_model_only_the_axes_count():
    odometer = run("G1 X10 Y10")
    assert odometer.getMotorTravel() == {}
    assert odometer.kinematics is None


def test_corexy_motors_follow_the_sum_and_difference_of_x_and_y():
    odometer = run_model("corexy", "G1 X10", "G1 Y10", "G1 X0 Y0", "G1 Z5")
    assert motors(odometer) == {"a": 40, "b": 20}
    assert axes(odometer) == (20, 20, 5)


def test_corexz_motors_follow_x_and_z():
    odometer = run_model("corexz", "G1 X10 Z10", "G1 Y50")
    assert motors(odometer) == {"a": 20, "b": 0}


def test_corexy_arcs_count_along_the_curve():
    # Full circle of radius 10 around the origin.
    odometer = run_model("corexy", "G92 X10 Y0", "G2 X10 Y0 I-10 J0")
    expected = 4 * math.sqrt(2) * 10
    assert motors(odometer) == {"a": expected, "b": expected}


def test_corexy_arcs_in_other_planes_use_their_axes():
    # Semicircle in the ZX plane: X goes 0 -> 20 and Z up 10 and back.
    odometer = run_model("corexy", "G18", "G2 X20 Z0 I10 K0")
    assert motors(odometer) == {"a": 20, "b": 20}


def test_an_invalid_arc_moves_no_motor():
    odometer = run_model("corexy", "G2 X10 Y10")
    assert motors(odometer) == {"a": 0, "b": 0}


def test_stored_motor_travel_goes_on_and_survives_a_model_change():
    odometer = Odometer(motorTravel={"a": 100.0, "b": 50.0}, kinematicsModel="corexy")
    odometer.processGCodeLine("G1 X10")
    assert motors(odometer) == {"a": 110, "b": 60}

    odometer.setKinematics(None)
    odometer.processGCodeLine("G1 X20")
    assert motors(odometer) == {"a": 110, "b": 60}

    odometer.setKinematics("hybrid_corexy")
    odometer.processGCodeLine("G1 X30 Y10")
    assert motors(odometer) == {"a": 110, "b": 60}
    odometer.processGCodeLine("G1 X40 Y0")
    assert motors(odometer) == {"a": 130, "b": 60}
