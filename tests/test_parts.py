"""Tests for utils/parts.py: places, keys, totals over install periods, input checks."""

import pytest

from octoprint_MaintenanceManagerProPlus.utils import parts
from octoprint_MaintenanceManagerProPlus.utils.parts import PartValidationError
from octoprint_MaintenanceManagerProPlus.utils.tasks import counterValue

COUNTERS = {
    "printTime": 7200,
    "axisX": 1000.0,
    "axisY": 800.0,
    "axisZ": 50.0,
    "extrusion": [3000.0, 1200.0],
    "toolChanges": [4, 3],
    "filamentChanges": 0,
    "heaterTime": {"tool0": 5000, "tool1": 2000, "bed": 6000},
    "fanTime": {"fan0": 900},
    "motorTravel": {"a": 2000.0},
    "filterTime": {},
}


def installed(place, baseline, periods=()):
    return {
        "id": 1,
        "name": "Nozzle 0.4",
        "status": parts.INSTALLED,
        "place": place,
        "periods": list(periods)
        + [{"place": place, "from": 1.0, "to": None, "baseline": baseline}],
    }


def test_part_keys_round_trip():
    key = parts.partKey(3, "extrusion")
    assert key == "part:3:extrusion"
    assert parts.parsePartKey(key) == (3, "extrusion")
    for bad in ("part:03:extrusion", "part:3:colour", "part:x:printTime", "fan:3", None):
        assert parts.parsePartKey(bad) is None
    assert parts.retargetKey("part:3:travel", 3, 7) == "part:7:travel"
    assert parts.retargetKey("part:31:travel", 3, 7) == "part:31:travel"
    assert parts.retargetKey("heater:bed", 3, 7) == "heater:bed"


def test_places_follow_the_counted_keys():
    keys = [
        "printTime",
        "axisX",
        "extrusion",
        "extrusion:tool1",
        "heater:tool0",
        "heater:bed",
        "fan:fan0",
        "motor:a",
        "filamentChanges",
        "filter:2",
    ]
    assert parts.placesFrom(keys) == [
        "printer",
        "tool0",
        "tool1",
        "bed",
        "axisX",
        "motor:a",
        "fan:fan0",
        "filamentChanger",
    ]


def test_the_bed_is_a_place_without_a_heated_bed_too():
    places = parts.placesFrom(["printTime", "extrusion", "heater:tool0"])

    assert places == ["printer", "tool0", "bed"]
    # Without a bed heater it counts the prints and the print time only.
    counters = {"printTime": 100, "prints": 3, "heaterTime": {"tool0": 50}}
    assert parts.periodMetrics("bed", counters, {}) == {"printTime": 100.0, "prints": 3.0}


def test_each_place_counts_its_own_counters():
    assert parts.placeMetrics("tool1") == [
        ("printTime", "printTime:tool1"),
        ("prints", "prints:tool1"),
        ("heaterTime", "heater:tool1"),
        ("extrusion", "extrusion:tool1"),
        ("toolChanges", "toolChanges:tool1"),
        ("filamentChanges", "filamentChanges"),
    ]
    assert parts.placeMetrics("bed")[0] == ("printTime", "printTime")
    assert parts.placeMetrics("tool0")[3] == ("extrusion", "extrusion")
    assert parts.placeMetrics("fan:fan0") == [("fanTime", "fan:fan0")]
    assert parts.placeMetrics("nowhere") == []
    assert parts.primaryMetric("tool0") == "extrusion"
    assert parts.primaryMetric("axisY") == "travel"
    assert parts.primaryMetric("bed") == "heaterTime"
    assert parts.primaryMetric("printer") == "printTime"


def test_tool_changes_count_only_between_several_heads():
    single = {**COUNTERS, "toolChanges": [4], "extrusion": [3000.0]}

    assert "toolChanges" not in parts.partValues(installed("tool0", {}), single)
    assert parts.partValues(installed("tool0", {}), COUNTERS)["toolChanges"] == 4.0


PER_HEAD = {**COUNTERS, "prints": 9, "toolPrintTime": [7000, 300], "toolPrints": [8, 2]}


def test_several_heads_count_print_time_and_prints_apart():
    assert parts.partValues(installed("tool1", {}), PER_HEAD) == {
        "printTime": 300.0,
        "prints": 2.0,
        "heaterTime": 2000.0,
        "extrusion": 1200.0,
        "toolChanges": 3.0,
    }
    # Every other place counts the whole printer's.
    assert parts.partValues(installed("bed", {}), PER_HEAD)["printTime"] == 7200.0


def test_a_baseline_from_before_the_heads_counted_apart_holds_the_whole_printers():
    part = installed("tool1", {"printTime": 100, "prints": 1})

    assert parts.partValues(part, PER_HEAD)["printTime"] == 200.0
    assert parts.partValues(part, PER_HEAD)["prints"] == 1.0
    part = installed("tool1", {"printTime": 100, "printTime:tool1": 250})
    assert parts.partValues(part, PER_HEAD)["printTime"] == 50.0
    # Between two stored days the same holds.
    old, new = {"printTime": 100}, {"printTime": 7200, "printTime:tool1": 300}
    assert parts.flatPeriodMetrics("tool1", new, old, 2) == {"printTime": 200.0}
    assert parts.flatPeriodMetrics("tool1", old, {}, 2) == {"printTime": 100.0}


def test_filament_changes_wear_the_only_head():
    single = {**COUNTERS, "toolChanges": [0], "extrusion": [3000.0]}
    changed = {**single, "filamentChanges": 4, "filamentChangesCounted": True}
    nozzle = installed("tool0", {"filamentChanges": 1})

    assert parts.partValues(nozzle, changed)["filamentChanges"] == 3.0
    # Counted, but none so far.
    counted = {**single, "filamentChangesCounted": True}
    assert parts.partValues(nozzle, counted)["filamentChanges"] == 0.0
    unknown = {**single, "filamentChangesCounted": False}
    assert "filamentChanges" not in parts.partValues(nozzle, unknown)
    # With several heads nothing tells which one it was.
    assert "filamentChanges" not in parts.partValues(
        nozzle, {**changed, "toolChanges": [0, 0]}
    )


def test_a_place_offers_what_the_printer_setup_counts():
    keys = ["printTime", "prints", "extrusion", "heater:tool0", "filamentChanges"]
    several = [*keys, "extrusion:tool1", "toolChanges:tool0", "toolChanges:tool1"]

    assert parts.countedMetrics("tool0", keys) == [
        "printTime",
        "prints",
        "heaterTime",
        "extrusion",
        "filamentChanges",
    ]
    assert parts.countedMetrics("tool1", several) == [
        "printTime",
        "prints",
        "extrusion",
        "toolChanges",
    ]
    assert parts.countedMetrics("tool0", ["extrusion"]) == ["extrusion"]
    assert parts.countedMetrics("bed", keys) == ["printTime", "prints"]
    assert parts.countedMetrics("fan:fan0", ["fan:fan0"]) == ["fanTime"]
    assert parts.countedMetrics("fan:fan0") == ["fanTime"]


def test_without_a_filament_changer_it_is_no_place():
    keys = ["extrusion", "filamentChanges"]

    assert "filamentChanger" in parts.placesFrom(keys)
    assert "filamentChanger" not in parts.placesFrom(keys, filamentChanger=False)


def test_a_print_wears_only_the_heads_it_used():
    records = [
        {**installed("tool0", {}), "id": 1, "price": 10.0, "lifetime": 1000.0}
        | {"lifetimeMetric": "printTime"},
        {**installed("tool1", {}), "id": 2, "price": 10.0, "lifetime": 1000.0}
        | {"lifetimeMetric": "printTime"},
    ]
    before = {**PER_HEAD, "toolPrintTime": [0, 0], "toolPrints": [0, 0]}
    after = {
        **before,
        "printTime": 7300,
        "prints": 10,
        "extrusion": [3500.0, 1200.0],
        "toolPrintTime": [100, 0],
        "toolPrints": [1, 0],
    }

    report = parts.jobParts(records, before, after)

    assert [entry["id"] for entry in report] == [1]
    assert report[0]["metrics"] == {"printTime": 100.0, "prints": 1.0, "extrusion": 500.0}
    assert parts.jobPartsCost(report) == 1.0


def test_an_installed_part_counts_from_its_baseline():
    part = installed("tool1", {"printTime": 7000, "extrusion:tool1": 1000.0})

    assert parts.partValues(part, COUNTERS) == {
        "printTime": 200.0,
        # Missing from the baseline: counted from zero.
        "heaterTime": 2000.0,
        "extrusion": 200.0,
        "toolChanges": 3.0,
    }


def test_totals_add_up_periods_at_other_places():
    closed = {
        "place": "tool0",
        "from": 0.0,
        "to": 1.0,
        "metrics": {"printTime": 100.0, "extrusion": 500.0},
    }
    part = installed(
        "tool1",
        {"printTime": 7000, "extrusion:tool1": 1000.0, "heater:tool1": 2000},
        [closed],
    )

    totals = parts.partValues(part, COUNTERS)

    assert totals["extrusion"] == 700.0
    assert totals["printTime"] == 300.0
    assert parts.shownMetrics(part, totals) == [
        "printTime",
        "heaterTime",
        "extrusion",
        "toolChanges",
    ]


def test_a_stocked_part_keeps_its_totals():
    part = {
        "id": 2,
        "status": parts.STOCK,
        "place": None,
        "periods": [{"place": "bed", "to": 5.0, "metrics": {"heaterTime": 60.0}}],
    }
    assert parts.partValues(part, COUNTERS) == {"heaterTime": 60.0}
    assert parts.shownMetrics(part, {"heaterTime": 60.0}) == ["heaterTime"]


def test_period_history_keeps_where_each_install_ended():
    part = {
        "id": 1,
        "status": parts.STOCK,
        "periods": [
            {"place": "bed", "from": 0.0, "to": 100.0, "out": "retired"},
            {"place": "bed", "from": 200.0, "to": 300.0, "out": "stock"},
        ],
    }
    assert parts.periodHistory(part, [part]) == [
        {"out": "retired", "replacedBy": None},
        {"out": "stock", "replacedBy": None},
    ]


def test_period_history_derives_the_end_of_older_periods():
    part = {
        "id": 1,
        "status": parts.RETIRED,
        "periods": [
            # Followed by an own install at the same moment: a move.
            {"place": "tool0", "from": 0.0, "to": 100.0},
            # A gap before the next install: unknown.
            {"place": "tool1", "from": 100.5, "to": 200.0},
            # The last one ends in the status now.
            {"place": "tool0", "from": 300.0, "to": 400.0},
        ],
    }
    assert [end["out"] for end in parts.periodHistory(part, [part])] == [
        parts.MOVED,
        None,
        parts.RETIRED,
    ]


def test_period_history_names_the_part_installed_in_its_place():
    old = {
        "id": 3,
        "status": parts.STOCK,
        "periods": [
            {"place": "bed", "from": 0.0, "to": 100.0, "out": "stock"},
            {"place": "bed", "from": 200.0, "to": 300.0, "out": "stock"},
        ],
    }
    new = {
        "id": 7,
        "status": parts.INSTALLED,
        "periods": [
            {"place": "bed", "from": 100.4, "to": 200.0, "out": "stock"},
            # Another place at the same moment does not replace it.
            {"place": "printer", "from": 300.0, "to": None},
        ],
    }
    assert [end["replacedBy"] for end in parts.periodHistory(old, [old, new])] == [
        7,
        None,
    ]
    assert parts.periodHistory(new, [old, new]) == [
        {"out": "stock", "replacedBy": 3},
        {"out": None, "replacedBy": None},
    ]


def test_tasks_read_part_counters_from_the_part_metrics():
    part = installed("tool0", {"extrusion": 2000.0})
    counters = parts.withPartMetrics(COUNTERS, [part])

    assert "partMetrics" not in COUNTERS
    assert counterValue(counters, "part:1:extrusion") == 1000.0
    assert counterValue(counters, "part:1:travel") is None
    assert counterValue(COUNTERS, "part:1:extrusion") is None


def test_task_keys_leave_retired_parts_out():
    stock = {"id": 2, "status": parts.STOCK, "place": None, "periods": []}
    retired = {**installed("bed", {}), "id": 3, "status": parts.RETIRED}

    keys = parts.taskKeys([installed("bed", {}), stock, retired], COUNTERS)

    # The spare was never installed, so it counts nothing yet.
    assert keys == ["part:1:printTime", "part:1:heaterTime"]
    assert parts.rateKeys([installed("bed", {}), stock]) == {
        "part:1:printTime": "printTime",
        "part:1:prints": "prints",
        "part:1:heaterTime": "heater:bed",
    }


def test_job_parts_list_what_the_print_added():
    baseline = {**COUNTERS, "extrusion": [2900.0, 1200.0], "printTime": 7000}
    stock = {"id": 2, "name": "Spare", "status": parts.STOCK, "place": None}

    assert parts.jobParts([installed("tool0", {}), stock], baseline, COUNTERS) == [
        {
            "id": 1,
            "name": "Nozzle 0.4",
            "ref": "",
            "place": "tool0",
            "metrics": {"printTime": 200.0, "extrusion": 100.0},
        }
    ]


def test_a_new_part_is_checked():
    fields = parts.validatePart(
        {"name": " Nozzle 0.4 ", "ref": "E3D", "place": "tool0", "installedAt": 100.0},
        ["printer", "tool0"],
        now=200.0,
        isNew=True,
    )
    assert fields["name"] == "Nozzle 0.4"
    assert (fields["place"], fields["installedAt"]) == ("tool0", 100.0)

    with pytest.raises(PartValidationError) as error:
        parts.validatePart(
            {"name": "", "ref": 5, "place": "tool9", "installedAt": 500.0},
            ["printer"],
            now=200.0,
            isNew=True,
        )
    assert error.value.messages == [
        "A name is required",
        "The part number or link must be text",
        "Unknown place: tool9",
        "Only an installed part takes an installation date",
    ]
    with pytest.raises(PartValidationError) as error:
        parts.validatePart(
            {"name": "x", "place": "tool0", "installedAt": 5000.0},
            ["tool0"],
            now=200.0,
            isNew=True,
        )
    assert error.value.messages == ["The installation date lies in the future"]


@pytest.mark.parametrize("value", [0, 1000, -1, 1.5, True, "3", ""])
def test_a_quantity_is_a_whole_number(value):
    with pytest.raises(PartValidationError) as error:
        parts.validatePart({"name": "x", "quantity": value})
    assert error.value.messages == ["The quantity must be a whole number from 1 to 999"]


def test_a_quantity_is_one_for_a_new_part_and_kept_by_an_edit_without_it():
    assert parts.validatePart({"name": "x"}, isNew=True)["quantity"] == 1
    assert parts.validatePart({"name": "x", "quantity": 5})["quantity"] == 5
    assert "quantity" not in parts.validatePart({"name": "x"})


def test_only_unused_parts_that_are_no_plates_take_a_quantity():
    spare = {"status": "stock", "quantity": 3, "periods": [], "bedTypes": []}
    assert parts.quantityErrors(spare) == []
    assert parts.quantityErrors({**spare, "status": "retired"}) == []
    assert parts.quantityErrors({**spare, "status": "installed"})
    assert parts.quantityErrors({**spare, "periods": [{"place": "bed"}]})
    assert parts.quantityErrors({**spare, "bedTypes": ["Cool Plate"]})
    used = {"status": "installed", "quantity": 1, "periods": [{}], "bedTypes": ["x"]}
    assert parts.quantityErrors(used) == []


@pytest.mark.parametrize("value", [-1, 1000, 1.5, True, "3", ""])
def test_the_number_of_spares_is_a_whole_number(value):
    with pytest.raises(PartValidationError) as error:
        parts.validatePart({"name": "x", "spares": value})
    assert error.value.messages == [
        "The number of spares must be a whole number from 0 to 999"
    ]


def test_spares_are_only_there_when_sent():
    assert parts.validatePart({"name": "x", "spares": 0})["spares"] == 0
    assert "spares" not in parts.validatePart({"name": "x"})
    assert "spares" not in parts.validatePart({"name": "x", "spares": None})
    assert parts.validatePart({"name": "x", "spares": 3}, isNew=True)["spares"] == 3


def test_spares_are_unused_parts_in_stock_with_the_same_name_and_number():
    part = {"name": "Nozzle", "ref": "E3D", "status": "installed", "periods": [{}]}
    spare = {"name": " nozzle", "ref": "e3d ", "status": "stock", "periods": []}
    others = [
        {**spare, "ref": ""},
        {**spare, "name": "Belt"},
        {**spare, "status": "retired"},
        {**spare, "periods": [{}]},
        {**spare, "bedTypes": ["Cool Plate"]},
    ]
    assert parts.sparesOf(part, [part, spare, *others]) == [spare]
    assert parts.sparesErrors(part, [spare]) == []
    assert parts.sparesErrors(part, [spare, spare])
    assert parts.sparesErrors(spare, [])
    assert parts.sparesErrors({**part, "bedTypes": ["Cool Plate"]}, [])


def test_further_pieces_go_to_known_places():
    places = ["tool0", "tool1"]
    part = {"name": "x", "morePlaces": ["tool1", "tool1"], "installedAt": 100.0}
    for isNew in (True, False):
        fields = parts.validatePart(
            {**part, "place": "tool0", "moreInstalledAt": 150.0},
            places,
            now=200.0,
            isNew=isNew,
        )
        assert fields["morePlaces"] == ["tool1", "tool1"]
        assert fields["installedAt"] == 100.0
        assert fields.get("moreInstalledAt") == (None if isNew else 150.0)
        assert ("place" in fields) is isNew
    assert "installedAt" not in parts.validatePart({"name": "x"})
    for value in (None, []):
        assert "morePlaces" not in parts.validatePart({"name": "x", "morePlaces": value})

    for value in ("tool0", ["tool0"] * 20):
        with pytest.raises(PartValidationError) as error:
            parts.validatePart({"name": "x", "morePlaces": value}, places)
        assert error.value.messages == ["The further places must be a list of at most 19"]
    with pytest.raises(PartValidationError) as error:
        parts.validatePart({"name": "x", "morePlaces": ["tool0", "tool7", 3]}, places)
    assert error.value.messages == ["Unknown place: tool7", "Unknown place: 3"]
    for field in ("installedAt", "moreInstalledAt"):
        with pytest.raises(PartValidationError) as error:
            parts.validatePart({**part, field: 5000.0}, places, now=200.0)
        assert error.value.messages == ["The installation date lies in the future"]


def test_only_an_installed_part_that_is_no_plate_takes_further_pieces():
    assert parts.morePlacesErrors({"status": "installed"}) == []
    assert parts.morePlacesErrors({"status": "stock"})
    assert parts.morePlacesErrors({"status": "installed", "bedTypes": ["Cool Plate"]})


def test_an_edit_takes_no_place():
    fields = parts.validatePart({"name": "Belt", "place": "axisX"})
    assert "place" not in fields


def test_install_remove_and_swap_requests_are_checked():
    assert parts.validateInstall({"place": "tool0", "replaces": "4"}, ["tool0"]) == {
        "place": "tool0",
        "replaces": 4,
        "replacedTo": "retired",
        "moveTasks": True,
        "installedAt": None,
    }
    assert (
        parts.validateInstall(
            {"place": "tool0", "replaces": 4, "replacedTo": "stock"}, ["tool0"]
        )["moveTasks"]
        is False
    )
    # Nothing replaced, so no tasks to move.
    assert parts.validateInstall({"place": "tool0"}, ["tool0"])["moveTasks"] is False
    with pytest.raises(PartValidationError):
        parts.validateInstall({"place": "bed", "replacedTo": "bin"}, ["tool0"])
    # A past installation date; none in the future or of another kind.
    since = parts.validateInstall(
        {"place": "tool0", "installedAt": 1000}, ["tool0"], 5000
    )
    assert since["installedAt"] == 1000.0
    for value in (9000, "yesterday", -1, True):
        with pytest.raises(PartValidationError):
            parts.validateInstall(
                {"place": "tool0", "installedAt": value}, ["tool0"], 5000
            )
    assert parts.validateRemove(None) == {"to": "stock"}
    with pytest.raises(PartValidationError):
        parts.validateRemove({"to": "installed"})
    assert parts.validateSwap({"out": 1, "in": "new"}) == {
        "out": 1,
        "in": "new",
        "outTo": "retired",
    }
    with pytest.raises(PartValidationError) as error:
        parts.validateSwap({"in": True})
    assert error.value.messages == [
        "The part swap needs the replaced part",
        "The new part must be a part id",
    ]


PRICED = {"price": 20.0, "lifetime": 100.0, "lifetimeMetric": "printTime"}


def test_the_wear_cost_spreads_the_price_over_the_life():
    assert parts.wearCost(PRICED, 0.0, 25.0) == 5.0
    assert parts.wearCost(PRICED, 90.0, 120.0) == 2.0
    assert parts.wearCost(PRICED, 120.0, 150.0) == 0.0
    assert parts.wearCost({"price": 20.0}, 0.0, 10.0) is None
    assert parts.wearCost({**PRICED, "lifetimeMetric": "colour"}, 0.0, 10.0) is None


def test_written_off_shows_the_share_used_and_the_value_left():
    assert parts.writtenOff(PRICED, {"printTime": 25.0}) == {"share": 0.25, "left": 15.0}
    assert parts.writtenOff(PRICED, {"printTime": 500.0}) == {"share": 1.0, "left": 0.0}
    assert parts.writtenOff(PRICED, {}) == {"share": 0.0, "left": 20.0}
    assert parts.writtenOff({"name": "x"}, {}) is None


def test_job_parts_cost_sums_the_parts_with_a_cost():
    assert parts.jobPartsCost([{"cost": 1.25}, {}, {"cost": 0.5}]) == 1.75
    assert parts.jobPartsCost([{}]) is None
    assert parts.jobPartsCost([]) is None


def test_purchase_data_is_checked():
    fields = parts.validatePart(
        {
            "name": "Nozzle",
            "vendor": " Shop ",
            "purchasedAt": 100,
            "price": "",
            "lifetime": 3600,
            "lifetimeMetric": "printTime",
        },
        now=200.0,
    )
    assert fields["vendor"] == "Shop"
    assert fields["purchasedAt"] == 100.0
    assert fields["price"] is None
    assert (fields["lifetime"], fields["lifetimeMetric"]) == (3600.0, "printTime")

    with pytest.raises(PartValidationError) as error:
        parts.validatePart(
            {
                "name": "x",
                "vendor": 3,
                "purchasedAt": 5000,
                "price": -1,
                "lifetime": 10,
                "lifetimeMetric": "colour",
            },
            now=200.0,
        )
    assert error.value.messages == [
        "The vendor must be text",
        "The purchase date lies in the future",
        "The price must be a number from 0 to 1000000",
        "The expected life needs a counter",
    ]
    with pytest.raises(PartValidationError) as error:
        parts.validatePart({"name": "x", "price": "cheap", "lifetime": 0})
    assert error.value.messages == [
        "The price must be a number from 0 to 1000000",
        "The expected life must be a number above 0",
    ]


def test_an_edit_keeps_purchase_data_it_does_not_send():
    fields = parts.validatePart({"name": "Belt"})
    for name in ("vendor", "purchasedAt", "price", "lifetime", "lifetimeMetric"):
        assert name not in fields
    cleared = parts.validatePart({"name": "Belt", "lifetime": None})
    assert (cleared["lifetime"], cleared["lifetimeMetric"]) == (None, None)
    new = parts.validatePart({"name": "Belt"}, isNew=True)
    assert (new["vendor"], new["price"], new["lifetime"]) == ("", None, None)
