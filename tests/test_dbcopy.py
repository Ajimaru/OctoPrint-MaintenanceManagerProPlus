"""Rewriting the ids of copied rows (utils/dbcopy.py)."""

import json

from octoprint_MaintenanceManagerProPlus.models.MaintenanceLogModel import (
    MaintenanceLogModel,
)
from octoprint_MaintenanceManagerProPlus.models.MaintenanceTaskModel import (
    MaintenanceTaskModel,
)
from octoprint_MaintenanceManagerProPlus.models.PartModel import PartModel
from octoprint_MaintenanceManagerProPlus.models.TripModel import TripModel
from octoprint_MaintenanceManagerProPlus.models.UsageDayModel import UsageDayModel
from octoprint_MaintenanceManagerProPlus.utils import dbcopy

MAPS = {
    dbcopy.GUIDE: {1: 11, 2: 12},
    dbcopy.FILTER: {3: 33},
    dbcopy.PART: {4: 44, 5: 55},
    dbcopy.TASK: {6: 66},
}


def test_counter_keys_of_parts_and_filters_get_the_new_ids():
    assert dbcopy.remapKey("part:4:printTime", MAPS) == "part:44:printTime"
    assert dbcopy.remapKey("filter:3", MAPS) == "filter:33"


def test_other_keys_and_unknown_ids_stay():
    assert dbcopy.remapKey("printTime", MAPS) == "printTime"
    assert dbcopy.remapKey("heater:bed", MAPS) == "heater:bed"
    assert dbcopy.remapKey("filter:9", MAPS) == "filter:9"
    assert dbcopy.remapKey("part:9:printTime", MAPS) == "part:9:printTime"
    assert dbcopy.remapKey(None, MAPS) is None


def test_counters_rewrite_keys_and_id_keyed_dicts_at_any_depth():
    counters = {
        "printTime": 10,
        "filter:3": 120,
        "filterTime": {"3": 120, "9": 1},
        "partMetrics": {"4": {"printTime": 5}},
        "nested": [{"part:5:prints": 2}],
    }

    assert dbcopy.remapCounters(counters, MAPS) == {
        "printTime": 10,
        "filter:33": 120,
        "filterTime": {"33": 120, "9": 1},
        "partMetrics": {"44": {"printTime": 5}},
        "nested": [{"part:55:prints": 2}],
    }


def test_id_lists_drop_ids_without_a_new_one():
    assert dbcopy.remapIdList([1, 2, 7], MAPS, dbcopy.GUIDE) == [11, 12]


def test_a_part_swap_keeps_a_gone_part_by_name():
    swap = {"in": {"id": 4, "name": "New"}, "out": {"id": 8, "name": "Old"}}

    assert dbcopy.remapPartSwap(swap, MAPS) == {
        "in": {"id": 44, "name": "New"},
        "out": {"id": None, "name": "Old"},
    }


def test_the_build_plate_state_gets_the_new_part_ids():
    state = {
        "lastDetected": {"partId": 4, "installedIds": [4, 5], "bedType": "PEI"},
        "mismatch": {
            "partId": 5,
            "installedIds": [4, 5],
            "expected": {"id": 5, "name": "Smooth"},
            "installed": [{"id": 4, "name": "Textured"}],
        },
    }

    assert dbcopy.remapBuildPlate(state, MAPS) == {
        "lastDetected": {"partId": 44, "installedIds": [44, 55], "bedType": "PEI"},
        "mismatch": {
            "partId": 55,
            "installedIds": [44, 55],
            "expected": {"id": 55, "name": "Smooth"},
            "installed": [{"id": 44, "name": "Textured"}],
        },
    }


def test_the_counter_switches_get_the_new_filter_ids():
    assert dbcopy.remapKeyList(["filter:3", "fan:part"], MAPS) == [
        "filter:33",
        "fan:part",
    ]


def test_a_task_row_gets_new_counter_and_guides_and_no_id():
    row = {"databaseId": 6, "counter": "part:4:printTime", "guides": "[1,7]"}

    result = dbcopy.remapRow(MaintenanceTaskModel, row, MAPS)

    assert "databaseId" not in result
    assert result["counter"] == "part:44:printTime"
    assert json.loads(result["guides"]) == [11]


def test_a_log_row_of_a_deleted_task_loses_the_task_id():
    row = {
        "databaseId": 1,
        "taskId": 99,
        "counter": "filter:3",
        "counters": json.dumps({"filterTime": {"3": 7}}),
        "partSwap": json.dumps({"in": {"id": 5, "name": "N"}}),
    }

    result = dbcopy.remapRow(MaintenanceLogModel, row, MAPS)

    assert result["taskId"] is None
    assert result["counter"] == "filter:33"
    assert json.loads(result["counters"]) == {"filterTime": {"33": 7}}
    assert json.loads(result["partSwap"]) == {"in": {"id": 55, "name": "N"}}


def test_a_log_row_of_a_copied_task_points_to_its_new_id():
    result = dbcopy.remapRow(MaintenanceLogModel, {"taskId": 6}, MAPS)

    assert result["taskId"] == 66


def test_part_periods_usage_days_and_trips_get_new_keys():
    part = dbcopy.remapRow(
        PartModel,
        {"guides": "[2]", "periods": json.dumps([{"baseline": {"filter:3": 1}}])},
        MAPS,
    )
    day = dbcopy.remapRow(UsageDayModel, {"counters": '{"filter:3": 4}'}, MAPS)
    trip = dbcopy.remapRow(
        TripModel,
        {"baseline": '{"filterTime": {"3": 1}}', "final": None},
        MAPS,
    )

    assert json.loads(part["guides"]) == [12]
    assert json.loads(part["periods"]) == [{"baseline": {"filter:33": 1}}]
    assert json.loads(day["counters"]) == {"filter:33": 4}
    assert json.loads(trip["baseline"]) == {"filterTime": {"33": 1}}
    assert trip["final"] is None


def test_damaged_json_is_copied_as_it_is():
    result = dbcopy.remapRow(UsageDayModel, {"counters": "{oops"}, MAPS)

    assert result["counters"] == "{oops"
