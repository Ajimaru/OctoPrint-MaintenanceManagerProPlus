"""Tests for gcodefile: following a print file up to the printer's progress."""

import zipfile

import pytest

from octoprint_MaintenanceManagerProPlus.utils import gcodefile
from octoprint_MaintenanceManagerProPlus.utils.odometer import Odometer

LINES = [
    "; header with X99 Y99 in a comment\n",
    "G90\n",
    "M83\n",
    "G1 X10 Y0 E1 ; first move\n",
    "G1 X10 Y10 E2\n",
    "G1 Z0.4\n",
]


def write(tmp_path, lines, name="print.gcode"):
    path = tmp_path / name
    path.write_bytes("".join(lines).encode())
    return path


def offsetAfter(lines, count):
    """The byte offset after the first count lines."""
    return sum(len(line.encode()) for line in lines[:count])


def travel(values):
    return pytest.approx(values, abs=1e-9)


def axes(taken):
    """x, y, z and the extrusion of all heads from a take()."""
    x, y, z, extrusion, _changes, _filament, _motors = taken
    return (x, y, z, sum(extrusion))


# ~~ cursor


def test_the_whole_file_counts_every_move_and_skips_comments(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, LINES)))
    cursor.advanceToEnd()
    assert axes(cursor.take()) == travel((10, 10, 0.4, 3))
    assert axes(cursor.take()) == travel((0, 0, 0, 0))
    cursor.close()


def test_only_lines_that_end_before_the_offset_count(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, LINES)))
    # Ends in the middle of the second move.
    cursor.advanceTo(offsetAfter(LINES, 4) + 5)
    assert axes(cursor.take()) == travel((10, 0, 0, 1))
    assert cursor.offset == offsetAfter(LINES, 4)

    cursor.advanceTo(offsetAfter(LINES, 5))
    assert axes(cursor.take()) == travel((0, 10, 0, 2))
    cursor.close()


def test_the_offset_never_goes_back(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, LINES)))
    cursor.advanceTo(offsetAfter(LINES, 5))
    axes(cursor.take())
    cursor.advanceTo(offsetAfter(LINES, 2))
    assert axes(cursor.take()) == travel((0, 0, 0, 0))
    cursor.close()


def test_skip_follows_the_position_without_counting(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, LINES)))
    cursor.skipTo(offsetAfter(LINES, 4))
    assert axes(cursor.take()) == travel((0, 0, 0, 0))
    cursor.advanceToEnd()
    # From X10 Y0 on, as if the first move had been seen.
    assert axes(cursor.take()) == travel((0, 10, 0.4, 2))
    cursor.close()


def test_arcs_count_along_the_curve(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, ["G2 X20 Y0 I10 J0\n"])))
    cursor.advanceToEnd()
    assert axes(cursor.take()) == travel((20, 20, 0, 0))
    cursor.close()


def test_a_last_line_without_newline_counts_at_the_end(tmp_path):
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, ["G1 X5\n", "G1 X8"])))
    cursor.advanceToEnd()
    assert axes(cursor.take()) == travel((8, 0, 0, 0))
    cursor.close()


# ~~ layers


def test_bambu_layers_start_at_their_m73_mark(tmp_path):
    lines = [
        "G28\n",
        "; CHANGE_LAYER\n",
        "M73 L1\n",
        "G1 X1\n",
        "; CHANGE_LAYER\n",
        "M73 L2\n",
        "G1 X2\n",
        "M73 L2\n",
    ]
    layers = gcodefile.layerOffsets(str(write(tmp_path, lines)))
    assert layers == {1: offsetAfter(lines, 2), 2: offsetAfter(lines, 5)}


def test_without_m73_marks_the_layer_changes_are_counted(tmp_path):
    lines = ["G28\n", "; CHANGE_LAYER\n", "G1 X1\n", "; CHANGE_LAYER\n", "G1 X2\n"]
    layers = gcodefile.layerOffsets(str(write(tmp_path, lines)))
    assert layers == {1: offsetAfter(lines, 1), 2: offsetAfter(lines, 3)}


def test_a_layer_counts_what_comes_before_it():
    layers = {1: 100, 2: 200, 3: 300}
    assert gcodefile.layerOffset(layers, 0) == 0
    assert gcodefile.layerOffset(layers, 2) == 200
    # A layer past the last mark keeps the last one.
    assert gcodefile.layerOffset(layers, 9) == 300


# ~~ extraction


def project(tmp_path, entries):
    path = tmp_path / "print.gcode.3mf"
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in entries.items():
            archive.writestr(name, text)
    return str(path)


def test_a_project_gives_the_gcode_of_its_plate(tmp_path):
    source = project(
        tmp_path,
        {
            "Metadata/plate_1.gcode": "G1 X1\n",
            "Metadata/plate_2.gcode": "G1 X2\n",
            "Metadata/slice_info.config": "<config/>",
        },
    )
    target = str(tmp_path / "out.gcode")
    assert gcodefile.extractGcode(source, 2, target) == target
    assert (tmp_path / "out.gcode").read_text() == "G1 X2\n"


def test_a_project_with_one_plate_gives_that_one(tmp_path):
    source = project(tmp_path, {"Metadata/plate_3.gcode": "G1 X3\n"})
    target = str(tmp_path / "out.gcode")
    gcodefile.extractGcode(source, 1, target)
    assert (tmp_path / "out.gcode").read_text() == "G1 X3\n"


def test_a_project_without_the_plate_fails(tmp_path):
    source = project(
        tmp_path,
        {"Metadata/plate_1.gcode": "G1 X1\n", "Metadata/plate_2.gcode": "G1 X2\n"},
    )
    with pytest.raises(ValueError):
        gcodefile.extractGcode(source, 5, str(tmp_path / "out.gcode"))


def test_a_plain_gcode_file_is_copied(tmp_path):
    source = str(write(tmp_path, LINES))
    target = str(tmp_path / "out.gcode")
    gcodefile.extractGcode(source, 1, target)
    assert (tmp_path / "out.gcode").read_text() == "".join(LINES)


def test_take_hands_out_extrusion_and_changes_per_tool_head(tmp_path):
    lines = ["M83\n", "T0\n", "G1 E1\n", "T1\n", "G1 E2\n", "T0\n"]
    cursor = gcodefile.GCodeCursor(str(write(tmp_path, lines)), Odometer(tools=2))
    cursor.advanceTo(offsetAfter(lines, 5))
    assert cursor.take() == (0, 0, 0, [1, 2], [0, 1], 0, {})
    cursor.advanceToEnd()
    assert cursor.take() == (0, 0, 0, [0, 0], [1, 0], 0, {})
