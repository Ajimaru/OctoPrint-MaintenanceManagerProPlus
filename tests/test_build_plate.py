import pytest

from octoprint_MaintenanceManagerProPlus.utils import buildplate, parts


def plate(partId, bedTypes, status="stock", place=None, name=None):
    return {
        "id": partId,
        "name": name or "Plate %d" % partId,
        "status": status,
        "place": place,
        "bedTypes": bedTypes,
        "periods": [],
    }


SMOOTH = plate(1, ["High Temp Plate"], "installed", "bed", "Smooth PEI")
TEXTURED = plate(2, ["Textured PEI Plate"], name="Textured PEI")
SATIN = plate(3, ["Textured PEI Plate", "Satin"], name="Satin")
HEATER = {**plate(4, [], "installed", "bed", "Bed heater")}
PLATES = [SMOOTH, TEXTURED, SATIN, HEATER]


def info(bedType=None, plateRef=None):
    return {"bedType": bedType, "plateRef": plateRef}


def test_the_installed_plate_fits():
    result = buildplate.match(info("High Temp Plate"), PLATES)

    assert result == {
        "status": "match",
        "partId": 1,
        "installedIds": [1],
        "conflict": False,
    }


def test_the_plate_type_is_compared_without_case():
    assert buildplate.match(info("high temp plate"), PLATES)["status"] == "match"


def test_two_plates_of_a_type_need_a_mark():
    assert buildplate.match(info("Textured PEI Plate"), PLATES)["status"] == "ambiguous"

    result = buildplate.match(info("Textured PEI Plate", "#3"), PLATES)
    assert result["status"] == "mismatch"
    assert result["partId"] == 3
    # By name or by a type only one of them has.
    assert buildplate.match(info("Textured PEI Plate", "satin"), PLATES)["partId"] == 3
    assert (
        buildplate.match(info("Textured PEI Plate", "Textured PEI"), PLATES)["partId"]
        == 2
    )


def test_the_slicer_type_wins_over_a_mark_that_names_another_plate():
    result = buildplate.match(info("High Temp Plate", "#3"), PLATES)

    assert result["status"] == "match"
    assert result["partId"] == 1
    assert result["conflict"] is True


def test_without_a_slicer_type_the_mark_decides():
    assert buildplate.match(info(None, "#2"), PLATES)["partId"] == 2
    assert buildplate.match(info(None, "Satin"), PLATES)["status"] == "mismatch"
    assert buildplate.match(info(None, "#1"), PLATES)["status"] == "match"


def test_nothing_to_go_by_or_no_plates_is_none():
    assert buildplate.match(info(), PLATES)["status"] == "none"
    assert buildplate.match(info("High Temp Plate"), [HEATER])["status"] == "none"


def test_a_type_no_plate_has_is_unknown():
    result = buildplate.match(info("Cool Plate"), PLATES)

    assert result["status"] == "unknown"
    assert result["partId"] is None
    assert buildplate.match(info(None, "#99"), PLATES)["status"] == "unknown"


def test_retired_plates_do_not_count():
    retired = {**TEXTURED, "status": "retired"}

    result = buildplate.match(info("Textured PEI Plate"), [SMOOTH, retired])

    assert result["status"] == "unknown"


def test_with_only_retired_plates_there_is_none_to_go_by():
    retired = {**TEXTURED, "status": "retired"}

    result = buildplate.match(info("Cool Plate"), [HEATER, retired])

    assert result["status"] == "none"


def test_a_plate_counts_wherever_it_is_installed():
    # A printer without a heated bed has its plate at the whole printer.
    printer = {**SATIN, "status": "installed", "place": "printer"}

    result = buildplate.match(info("Textured PEI Plate", "#3"), [printer, TEXTURED])

    assert result["status"] == "match"
    assert result["installedIds"] == [3]
    assert [part["id"] for part in buildplate.installedPlates([printer, HEATER])] == [3]


def test_a_swapped_plate_goes_where_the_old_one_is_else_bed_else_printer():
    printer = {**SATIN, "status": "installed", "place": "printer"}

    assert buildplate.platePlace([printer], ["printer", "bed"]) == "printer"
    assert buildplate.platePlace([], ["printer", "bed"]) == "bed"
    assert buildplate.platePlace([], ["printer", "tool0"]) == "printer"


def test_with_no_plate_installed_the_one_that_fits_is_a_mismatch():
    result = buildplate.match(info("High Temp Plate"), [{**SMOOTH, "status": "stock"}])

    assert result["status"] == "mismatch"
    assert result["installedIds"] == []


def test_a_mark_may_name_a_part_without_plate_types():
    result = buildplate.match(info(None, "#4"), PLATES)

    assert result["status"] == "match"
    assert result["partId"] == 4


def test_the_mode_falls_back_to_warn():
    assert buildplate.cleanMode("swap") == "swap"
    assert buildplate.cleanMode("nonsense") == "warn"
    assert buildplate.cleanMode(None) == "warn"


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, []),
        ([" Satin ", "satin", "", "Cool Plate"], ["Satin", "Cool Plate"]),
    ],
)
def test_plate_types_are_trimmed_and_kept_once(value, expected):
    errors = []
    assert parts.validateBedTypes(value, errors) == expected
    assert errors == []


@pytest.mark.parametrize(
    "value",
    ["Cool Plate", [1], ["x" * 61], ["type %d" % index for index in range(11)]],
)
def test_bad_plate_types_are_refused(value):
    errors = []
    parts.validateBedTypes(value, errors)
    assert errors


def test_a_part_change_without_plate_types_leaves_them():
    fields = parts.validatePart({"name": "Satin"})
    assert "bedTypes" not in fields

    fields = parts.validatePart({"name": "Satin", "bedTypes": ["Satin"]})
    assert fields["bedTypes"] == ["Satin"]

    fields = parts.validatePart({"name": "Satin"}, places=[], isNew=True)
    assert fields["bedTypes"] == []

    with pytest.raises(parts.PartValidationError):
        parts.validatePart({"name": "Satin", "bedTypes": "Satin"})
