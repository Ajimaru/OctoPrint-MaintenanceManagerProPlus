"""Build plates: which tracked part a print file asks for, and the plate types of a part.

A build plate is a tracked part with the slicer plate types it stands for
(bedTypes), installed at the bed or, on a printer without a heated bed, at the
whole printer. The plate type the slicer wrote wins; the user's mark
(utils/slicerplate.py) picks among the plates of that type, and stands alone when
the slicer wrote none.
"""

from octoprint_MaintenanceManagerProPlus.utils.parts import (
    INSTALLED,
    PLACE_BED,
    PLACE_PRINTER,
    STOCK,
)

# What happens when the print file asks for another plate than the installed one.
MODE_OFF = "off"
MODE_WARN = "warn"
MODE_SWAP = "swap"
MODES = (MODE_OFF, MODE_WARN, MODE_SWAP)
DEFAULT_MODE = MODE_WARN

# Results of match().
STATUS_NONE = "none"  # nothing to go by, or no plate in stock or installed
STATUS_UNKNOWN = "unknown"  # no plate fits the file
STATUS_AMBIGUOUS = "ambiguous"  # several plates fit, none is installed
STATUS_MATCH = "match"  # an installed plate fits
STATUS_MISMATCH = "mismatch"  # exactly one plate fits and it is not installed

# Plate types of OrcaSlicer and Bambu Studio, offered in the part dialog.
KNOWN_BED_TYPES = (
    "Cool Plate",
    "Engineering Plate",
    "High Temp Plate",
    "Textured PEI Plate",
    "Textured Cool Plate",
    "Supertack Plate",
)


def cleanMode(value):
    """Return the build plate mode if it is known, else the default mode."""
    return value if value in MODES else DEFAULT_MODE


def isPlate(part):
    """Return whether a part is a build plate (it has bed types)."""
    return bool(part.get("bedTypes"))


def _eligible(part):
    """A part that can be the plate of a print: in stock or installed."""
    return part.get("status") in (STOCK, INSTALLED)


def _fits(part, bedType):
    folded = bedType.casefold()
    return any(item.casefold() == folded for item in part.get("bedTypes") or ())


def _resolve(ref, parts):
    """The parts a mark names: "#<id>", a plate type, else a part name."""
    if ref.startswith("#") and ref[1:].isdigit():
        partId = int(ref[1:])
        return [part for part in parts if part["id"] == partId]
    typed = [part for part in parts if _fits(part, ref)]
    if typed:
        return typed
    folded = ref.casefold()
    return [part for part in parts if (part.get("name") or "").casefold() == folded]


def installedPlates(parts):
    """The plates installed, wherever they are."""
    return [
        part for part in parts or () if part.get("status") == INSTALLED and isPlate(part)
    ]


def platePlace(installed, places):
    """Where a plate swapped in goes: where the plate it replaces is, else the bed,
    else the whole printer (a printer without a heated bed)."""
    for part in installed or ():
        if part.get("place"):
            return part["place"]
    return PLACE_BED if PLACE_BED in (places or ()) else PLACE_PRINTER


def match(info, parts):
    """Which plate the print file (utils/slicerplate.readPlateInfo) asks for.

    Returns status, partId (the plate that fits, else None), installedIds (the
    plates at the bed) and conflict (the mark named another plate than the
    slicer's type; the slicer won).
    """
    info = info or {}
    bedType = info.get("bedType")
    ref = info.get("plateRef")
    eligible = [part for part in parts or () if _eligible(part)]
    installed = installedPlates(parts)
    result = {
        "status": STATUS_NONE,
        "partId": None,
        "installedIds": [part["id"] for part in installed],
        "conflict": False,
    }
    if not bedType and not ref:
        return result
    named = _resolve(ref, eligible) if ref else []
    if bedType:
        typed = [part for part in eligible if _fits(part, bedType)]
        both = [part for part in named if part in typed]
        if both:
            candidates = both
        else:
            result["conflict"] = bool(named)
            candidates = typed
    else:
        candidates = named
    if not candidates:
        if any(isPlate(part) for part in eligible):
            result["status"] = STATUS_UNKNOWN
        return result
    for part in candidates:
        if part.get("status") == INSTALLED:
            result["status"] = STATUS_MATCH
            result["partId"] = part["id"]
            return result
    if len(candidates) == 1:
        result["status"] = STATUS_MISMATCH
        result["partId"] = candidates[0]["id"]
    else:
        result["status"] = STATUS_AMBIGUOUS
    return result
