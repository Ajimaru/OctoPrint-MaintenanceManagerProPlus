"""Which build plate a print file asks for, read from the slicer's comments.

OrcaSlicer, Bambu Studio and their forks write the plate type of the print
(curr_bed_type) with their settings, at the start or the end of the G-code. Any
slicer can carry a mark of the user's own, "; mmpp_plate = <value>", added to a
custom start G-code; Orca-type slicers also take "mmpp_plate=<value>" in their
printer, filament or process notes. The value names a part ("#3"), a part name or
a plate type.
"""

import os
import re

# Bytes read at either end of the file; the settings and the start G-code are there.
REGION_BYTES = 512 * 1024

SETTING_PATTERN = re.compile(
    r"^;\s*(curr_bed_type|support_multi_bed_types|printer_model|filament_notes|notes"
    r"|printer_notes)\s*=\s*(.*?)\s*$"
)
# OrcaSlicer offers the plate types for these printers even without the option.
BAMBU_MODEL_PREFIX = "bambu lab"
MARK_LINE_PATTERN = re.compile(r"^;\s*mmpp_plate\s*[=:]\s*(.*?)\s*$", re.IGNORECASE)
# In a notes value line breaks are written as "\n" and lists as "a";"b".
MARK_IN_NOTES_PATTERN = re.compile(r"mmpp_plate\s*[=:]\s*([^\\\";\r\n]*)", re.IGNORECASE)
GENERATOR_PATTERN = re.compile(
    r"^;\s*generated (?:by|with)\s+(.+?)(?:\s+on\s+\d.*)?\s*$", re.IGNORECASE
)
# Notes in the order they are searched for a mark.
NOTE_KEYS = ("filament_notes", "notes", "printer_notes")
VALUE_MAX_LENGTH = 100

SOURCE_GCODE = "gcode"
SOURCE_NOTES = "notes"


def readPlateInfo(path):
    """The plate a G-code file asks for: bedType (the slicer's plate type, None
    when the slicer offers no choice), plateRef (the user's mark), refSource
    (gcode or notes) and slicer (its name and version), each None when missing."""
    size = os.path.getsize(path)
    with open(path, "rb") as source:
        if size <= 2 * REGION_BYTES:
            lines = _lines(source.read())
        else:
            head = source.read(REGION_BYTES)
            source.seek(size - REGION_BYTES)
            tail = source.read(REGION_BYTES)
            # The first line of the tail may be cut, the last one of the head too.
            lines = _lines(head)[:-1] + _lines(tail)[1:]
    return parseLines(lines)


def parseLines(lines):
    """readPlateInfo for lines already read."""
    settings = {}
    mark = None
    slicer = None
    for line in lines:
        if not line.startswith(";"):
            continue
        match = SETTING_PATTERN.match(line)
        if match:
            settings.setdefault(match.group(1), match.group(2))
            continue
        match = MARK_LINE_PATTERN.match(line)
        if match and mark is None:
            mark = _clean(match.group(1))
            continue
        if slicer is None:
            match = GENERATOR_PATTERN.match(line)
            if match:
                slicer = _clean(match.group(1))
    refSource = SOURCE_GCODE if mark else None
    if not mark:
        for key in NOTE_KEYS:
            match = MARK_IN_NOTES_PATTERN.search(settings.get(key) or "")
            if match and _clean(match.group(1)):
                mark = _clean(match.group(1))
                refSource = SOURCE_NOTES
                break
    bedType = _clean(settings.get("curr_bed_type"))
    # Without the choice of several plate types the value is only the default.
    if not _offersPlateTypes(settings):
        bedType = None
    return {
        "bedType": bedType,
        "plateRef": mark or None,
        "refSource": refSource,
        "slicer": slicer,
    }


def _offersPlateTypes(settings):
    """Whether the slicer lets the user pick the plate type for this printer."""
    if _clean(settings.get("support_multi_bed_types")) != "0":
        return True
    model = _clean(settings.get("printer_model")) or ""
    return model.casefold().startswith(BAMBU_MODEL_PREFIX)


def _lines(data):
    return data.decode("utf-8", errors="replace").splitlines()


def _clean(value):
    if value is None:
        return None
    value = value.strip().strip('"').strip()
    return value[:VALUE_MAX_LENGTH] or None
