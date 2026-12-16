"""Tests for PartService and the part counters of TaskService, on a real database."""

from datetime import datetime
from unittest import mock

import pytest

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services.PartService import (
    PartNotFound,
    PartService,
    PartsReadOnly,
    PartStateError,
)
from octoprint_MaintenanceManagerProPlus.services.TaskService import (
    TaskService,
    TaskValidationError,
)
from octoprint_MaintenanceManagerProPlus.utils.parts import PartValidationError

NOW = 1_800_000_000.0
DAY = 86400.0


class FakeTracking:
    def __init__(self):
        self.readOnly = False
        self.pushes = 0
        self.republishes = 0
        self.counters = {
            "trackingStarted": datetime.fromtimestamp(NOW - 30 * DAY),
            "printTime": 3600,
            "axisX": 0.0,
            "axisY": 0.0,
            "axisZ": 0.0,
            "extrusion": [1000.0, 500.0],
            "toolChanges": [2, 2],
            "heaterTime": {"tool0": 4000, "tool1": 1000, "bed": 5000},
        }

    def getCounters(self):
        return dict(self.counters)

    def add(self, **changes):
        for key, value in changes.items():
            if isinstance(value, dict):
                self.counters[key] = {**self.counters[key], **value}
            else:
                self.counters[key] = value

    def requestPush(self):
        self.pushes += 1

    def republish(self):
        self.republishes += 1


class FakeClock:
    def __init__(self):
        self.value = NOW

    def __call__(self):
        return self.value


@pytest.fixture
def tracking():
    return FakeTracking()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def plugin():
    plugin = mock.Mock()
    plugin.activeCounters.return_value = None
    return plugin


@pytest.fixture
def make(tmp_path, tracking, clock, plugin):
    """(parts, tasks) on a real SQLite database; a second call acts as a restart."""

    def make():
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
        holder = {}
        tasks = TaskService(
            database, tracking, clock=clock, parts=lambda: holder.get("parts")
        )
        tasks.initialize()
        parts = PartService(plugin, database, tracking, tasks, clock=clock)
        parts.initialize()
        holder["parts"] = parts
        return parts, tasks

    return make


def payload(counters):
    return {"printTime": counters["printTime"]}


def test_a_new_part_goes_to_stock_or_is_installed(make, tracking, plugin):
    parts, _ = make()

    spare = parts.create({"name": "Nozzle 0.4", "ref": "E3D"})
    nozzle = parts.create({"name": "Nozzle 0.6", "place": "tool1"})

    assert (spare["id"], spare["status"], spare["place"]) == (1, "stock", None)
    assert (nozzle["status"], nozzle["place"]) == ("installed", "tool1")
    assert nozzle["periods"][0]["baseline"]["extrusion:tool1"] == 500.0
    assert plugin.push_parts.call_count == 2
    assert tracking.republishes == 2
    # Kept over a restart.
    parts, _ = make()
    assert [part["name"] for part in parts.records()] == ["Nozzle 0.4", "Nozzle 0.6"]


def test_an_installed_part_counts_what_its_place_counts(make, tracking):
    parts, _ = make()
    parts.create({"name": "Nozzle", "place": "tool0"})

    tracking.add(printTime=4600, extrusion=[1800.0, 900.0], heaterTime={"tool0": 4500})

    info = parts.info()[0]
    assert info["totals"] == {
        "printTime": 1000.0,
        "heaterTime": 500.0,
        "extrusion": 800.0,
        "toolChanges": 0.0,
    }
    assert info["metrics"] == ["printTime", "heaterTime", "extrusion", "toolChanges"]
    assert info["installedAt"] == NOW


def test_a_backdated_part_counts_from_that_day(make, tracking, tmp_path, monkeypatch):
    parts, _ = make()
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    monkeypatch.setattr(database, "loadUsageBefore", lambda moment: {"extrusion": 600.0})
    parts._database = database

    nozzle = parts.create(
        {"name": "Nozzle", "place": "tool0", "installedAt": NOW - 5 * DAY}
    )

    assert nozzle["periods"][0]["from"] == NOW - 5 * DAY
    assert parts.info()[0]["totals"]["extrusion"] == 400.0


def test_a_part_older_than_the_tracking_counts_everything(make):
    parts, _ = make()

    parts.create({"name": "Bed sheet", "place": "bed", "installedAt": NOW - 90 * DAY})

    assert parts.info()[0]["totals"]["heaterTime"] == 5000.0


def backdate(parts, tmp_path, monkeypatch, values):
    database = DatabaseManager(str(tmp_path), "test")
    database.initialize()
    monkeypatch.setattr(database, "loadUsageBefore", lambda moment: dict(values))
    parts._database = database


def test_a_spare_installed_since_a_past_day_swaps_on_that_day(
    make, tracking, clock, tmp_path, monkeypatch
):
    parts, _ = make()
    tracking.add(heaterTime={"bed": 500})
    clock.value = NOW - 10 * DAY
    old = parts.create({"name": "PEI", "place": "bed"})
    spare = parts.create({"name": "Glass"})
    clock.value = NOW
    tracking.add(heaterTime={"bed": 3000})
    backdate(parts, tmp_path, monkeypatch, {"heater:bed": 1500.0, "printTime": 2000.0})

    parts.install(
        spare["id"],
        {
            "place": "bed",
            "replaces": old["id"],
            "replacedTo": "stock",
            "installedAt": NOW - 5 * DAY,
        },
    )

    old, spare = parts.get(old["id"]), parts.get(spare["id"])
    assert old["status"] == "stock"
    assert old["periods"][-1]["to"] == NOW - 5 * DAY
    assert old["periods"][-1]["metrics"]["heaterTime"] == 1000.0
    assert spare["periods"][-1]["from"] == NOW - 5 * DAY
    assert parts.info()[1]["totals"]["heaterTime"] == 1500.0


def test_a_past_installation_date_must_fit_the_parts(
    make, tracking, clock, tmp_path, monkeypatch
):
    parts, _ = make()
    old = parts.create({"name": "PEI", "place": "bed"})
    spare = parts.create({"name": "Glass"})
    backdate(parts, tmp_path, monkeypatch, {})

    # The part on the bed came after that date.
    with pytest.raises(PartStateError) as error:
        parts.install(
            spare["id"],
            {"place": "bed", "replaces": old["id"], "installedAt": NOW - DAY},
        )
    assert "after the installation date" in error.value.messages[0]
    # Moving an installed part takes no date.
    with pytest.raises(PartStateError):
        parts.install(old["id"], {"place": "printer", "installedAt": NOW - DAY})
    # A spare still installed elsewhere on that date.
    clock.value = NOW - 3 * DAY
    other = parts.create({"name": "Satin", "place": "printer"})
    clock.value = NOW
    parts.remove(other["id"], {"to": "stock"})
    with pytest.raises(PartStateError) as error:
        parts.install(other["id"], {"place": "bed", "installedAt": NOW - 2 * DAY})
    assert "still installed elsewhere" in error.value.messages[0]


def test_a_later_installation_date_corrects_the_install_at_that_place(
    make, clock, tmp_path, monkeypatch
):
    parts, _ = make()
    backdate(parts, tmp_path, monkeypatch, {"heater:bed": 1000.0})
    plate = parts.create(
        {"name": "Snapmaker", "place": "bed", "installedAt": NOW - 20 * DAY}
    )
    parts.remove(plate["id"], {"to": "stock"})

    # It really went on ten days later.
    parts.install(plate["id"], {"place": "bed", "installedAt": NOW - 10 * DAY})

    periods = parts.get(plate["id"])["periods"]
    assert [(period["from"], period["to"]) for period in periods] == [
        (NOW - 10 * DAY, None)
    ]


def test_a_past_installation_date_replaces_the_installs_since(
    make, clock, tmp_path, monkeypatch
):
    parts, _ = make()
    plate = parts.create({"name": "BIQU", "place": "bed"})
    clock.value += 600
    parts.remove(plate["id"], {"to": "stock"})
    backdate(parts, tmp_path, monkeypatch, {"heater:bed": 1000.0})

    # Installed today by mistake, it really lay there since a past day.
    parts.install(plate["id"], {"place": "bed", "installedAt": NOW - 30 * DAY})

    periods = parts.get(plate["id"])["periods"]
    assert len(periods) == 1
    assert periods[0]["from"] == NOW - 30 * DAY
    assert periods[0]["to"] is None


def test_install_replaces_the_part_there_and_moves_its_tasks(make, tracking, clock):
    parts, tasks = make()
    old = parts.create({"name": "Nozzle", "place": "tool0"})
    spare = parts.create({"name": "Nozzle"})
    task = tasks.create(
        {"name": "Swap nozzle", "counter": "part:1:extrusion", "interval": 5000}
    )
    tracking.add(extrusion=[3000.0, 500.0])
    clock.value += DAY

    result = parts.install(spare["id"], {"place": "tool0", "replaces": old["id"]})

    assert [part["status"] for part in parts.records()] == ["retired", "installed"]
    retired = parts.get(old["id"])
    assert retired["periods"][0]["metrics"]["extrusion"] == 2000.0
    assert retired["periods"][0]["delta"]["extrusion"] == 2000.0
    assert [moved["id"] for moved in result["tasks"]] == [task["id"]]
    state = tasks.states()[0]
    assert state["counter"] == "part:2:extrusion"
    assert state["state"]["counter"]["used"] == 0.0
    tracking.add(extrusion=[3100.0, 500.0])
    assert tasks.states()[0]["state"]["counter"]["used"] == 100.0


def test_install_keeps_tasks_when_the_old_part_goes_to_stock(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle 0.4", "place": "tool0"})
    parts.create({"name": "Nozzle 0.6"})
    tasks.create({"name": "Check", "counter": "part:1:extrusion", "interval": 5000})

    parts.install(2, {"place": "tool0", "replaces": 1, "replacedTo": "stock"})

    assert parts.get(1)["status"] == "stock"
    assert tasks.states()[0]["counter"] == "part:1:extrusion"
    # A stocked part's counter stands still but still counts.
    assert tasks.states()[0]["state"]["counter"].get("disabled") is None


def test_a_part_moves_to_another_place(make, tracking):
    parts, _ = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    tracking.add(extrusion=[1500.0, 500.0])

    parts.install(1, {"place": "tool1"})
    tracking.add(extrusion=[1500.0, 800.0])

    assert parts.info()[0]["totals"]["extrusion"] == 800.0
    assert [period["place"] for period in parts.info()[0]["periods"]] == [
        "tool0",
        "tool1",
    ]


def test_the_install_history_says_where_each_install_ended(make, tracking, clock):
    parts, _ = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    parts.create({"name": "Spare"})
    clock.value += DAY
    parts.install(1, {"place": "tool1"})
    clock.value += DAY
    parts.install(2, {"place": "tool1", "replaces": 1, "replacedTo": "stock"})
    clock.value += DAY
    parts.remove(1, {"to": "retired"})

    old, spare = parts.info()
    assert [
        (period["place"], period["out"], period["replacedBy"])
        for period in old["periods"]
    ] == [("tool0", "moved", None), ("tool1", "stock", 2)]
    assert [(period["out"], period["replacedBy"]) for period in spare["periods"]] == [
        (None, None)
    ]
    # Kept over a restart.
    parts, _ = make()
    assert parts.get(1)["periods"][1]["out"] == "stock"


def test_a_backdated_swap_names_the_replacement(make, clock):
    parts, _ = make()
    parts.create({"name": "Bed plate", "place": "bed", "installedAt": NOW - 20 * DAY})
    parts.create({"name": "Smooth plate"})

    parts.install(2, {"place": "bed", "replaces": 1, "installedAt": NOW - 5 * DAY})

    period = parts.info()[0]["periods"][0]
    assert (period["to"], period["out"], period["replacedBy"]) == (
        NOW - 5 * DAY,
        "retired",
        2,
    )


def test_install_refuses_what_cannot_be(make):
    parts, _ = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    parts.create({"name": "Spare"})
    parts.create({"name": "Bed", "place": "bed"})

    with pytest.raises(PartStateError):
        parts.install(1, {"place": "tool0"})
    with pytest.raises(PartStateError):
        parts.install(2, {"place": "tool0", "replaces": 3})
    with pytest.raises(PartNotFound):
        parts.install(2, {"place": "tool0", "replaces": 9})
    with pytest.raises(PartValidationError):
        parts.install(2, {"place": "tool7"})
    parts.remove(2, {"to": "retired"})
    with pytest.raises(PartStateError):
        parts.install(2, {"place": "tool1"})


def test_remove_to_stock_retire_and_restore(make, tracking):
    parts, _ = make()
    parts.create({"name": "Belt", "place": "printer"})
    tracking.add(printTime=4600)

    parts.remove(1, {"to": "stock"})
    tracking.add(printTime=9000)

    assert parts.info()[0]["totals"] == {"printTime": 1000.0}
    with pytest.raises(PartStateError):
        parts.remove(1, {"to": "stock"})
    parts.remove(1, {"to": "retired"})
    parts.remove(1, {"to": "stock"})
    assert parts.get(1)["status"] == "stock"


def test_update_and_delete(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    tasks.create({"name": "Swap", "counter": "part:1:extrusion", "interval": 10})

    parts.update(1, {"name": "Nozzle 0.4 hardened", "ref": "https://example.com/n"})
    assert parts.get(1)["name"] == "Nozzle 0.4 hardened"
    parts.delete(1)

    assert parts.records() == []
    with pytest.raises(PartNotFound):
        parts.update(1, {"name": "x"})
    # Its tasks stop counting.
    assert tasks.states()[0]["state"]["counter"]["disabled"] is True
    assert parts.create({"name": "Next"})["id"] == 2


def test_nothing_is_stored_while_the_counters_are_read_only(make, tracking):
    parts, _ = make()
    tracking.readOnly = True
    with pytest.raises(PartsReadOnly):
        parts.create({"name": "Nozzle"})


def test_tasks_offer_the_counters_of_stocked_and_installed_parts(make):
    parts, tasks = make()
    parts.create({"name": "Bed sheet", "place": "bed"})
    parts.create({"name": "Spare"})
    parts.create({"name": "Old", "place": "printer"})
    parts.remove(3, {"to": "retired"})

    keys = tasks.availableCounters()

    assert "part:1:heaterTime" in keys
    assert not any(key.startswith("part:2:") for key in keys)
    assert not any(key.startswith("part:3:") for key in keys)
    with pytest.raises(TaskValidationError):
        tasks.create({"name": "x", "counter": "part:3:printTime", "interval": 1})


def test_a_part_task_counts_from_the_installation(make, tracking):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    tracking.add(extrusion=[1400.0, 500.0])

    tasks.create({"name": "Swap", "counter": "part:1:extrusion", "interval": 1000})

    assert tasks.states()[0]["state"]["counter"]["used"] == 400.0


def test_a_retired_part_stops_its_tasks(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    tasks.create({"name": "Swap", "counter": "part:1:extrusion", "interval": 1000})

    parts.remove(1, {"to": "retired"})

    assert tasks.states()[0]["state"]["counter"]["disabled"] is True


def test_part_tasks_project_from_the_rate_of_their_place(make, tracking, clock):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})

    rates = tasks.usageRates(tasks._counters(), clock.value)

    assert rates["part:1:extrusion"] == rates["extrusion"]
    assert rates["part:1:heaterTime"] == rates["heater:tool0"]
    assert rates["part:1:heaterTime"] != rates["heater:tool1"]


def test_done_with_a_new_part_swaps_and_logs(make, tracking, clock):
    parts, tasks = make()
    parts.create({"name": "Nozzle 0.4", "ref": "E3D", "place": "tool0"})
    task = tasks.create(
        {"name": "Swap nozzle", "counter": "part:1:extrusion", "interval": 500}
    )
    tracking.add(extrusion=[1800.0, 500.0])
    assert tasks.states()[0]["state"]["status"] == "due"

    with parts.writing():
        done, result = tasks.markDoneWithSwap(
            task["id"], {"note": "new one"}, payload, parts, {"out": 1, "in": "new"}
        )
        parts.applyResult(result)

    new = parts.get(2)
    assert (new["name"], new["ref"], new["place"]) == ("Nozzle 0.4", "E3D", "tool0")
    assert parts.get(1)["status"] == "retired"
    assert done["counter"] == "part:2:extrusion"
    state = tasks.states()[0]["state"]
    assert (state["status"], state["counter"]["used"]) == ("ok", 0.0)
    entry = tasks.log()[0]
    assert entry["counterUsed"] == 800.0
    assert entry["partSwap"] == {
        "place": "tool0",
        "outTo": "retired",
        "out": {"id": 1, "name": "Nozzle 0.4"},
        "in": {"id": 2, "name": "Nozzle 0.4"},
    }


def test_a_done_task_swap_shows_in_the_install_history(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    task = tasks.create({"name": "Swap", "intervalDays": 30})

    with parts.writing():
        _, result = tasks.markDoneWithSwap(
            task["id"], {}, payload, parts, {"out": 1, "in": "new"}
        )
        parts.applyResult(result)

    period = parts.info()[0]["periods"][0]
    assert (period["out"], period["replacedBy"]) == ("retired", 2)


def test_done_with_a_spare_from_stock(make, tracking):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    parts.create({"name": "Nozzle (spare)"})
    other = tasks.create({"name": "Clean", "counter": "part:1:printTime", "interval": 9})
    task = tasks.create({"name": "Swap", "intervalDays": 30})

    with parts.writing():
        _, result = tasks.markDoneWithSwap(
            task["id"], {}, payload, parts, {"out": 1, "in": 2, "outTo": "stock"}
        )
        parts.applyResult(result)

    assert parts.get(2)["place"] == "tool0"
    assert parts.get(1)["status"] == "stock"
    # Every task on the old part follows the new one.
    moved = [state for state in tasks.states() if state["id"] == other["id"]][0]
    assert moved["counter"] == "part:2:printTime"


def test_a_failed_swap_changes_nothing(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle", "place": "tool0"})
    parts.create({"name": "Other", "place": "bed"})
    task = tasks.create({"name": "Swap", "intervalDays": 30})

    with pytest.raises(PartStateError):
        with parts.writing():
            tasks.markDoneWithSwap(task["id"], {}, payload, parts, {"out": 1, "in": 2})

    assert tasks.log() == []
    assert parts.get(1)["status"] == "installed"


def test_places_come_from_the_printer_setup(make, plugin):
    parts, _ = make()
    plugin.activeCounters.return_value = ["printTime", "extrusion", "heater:tool0"]

    # The bed is there without a bed heater too.
    assert parts.places() == ["printer", "tool0", "bed"]
    parts.create({"name": "Nozzle", "place": "tool0"})
    plugin.activeCounters.return_value = ["printTime"]
    # An installed part keeps its place even when its counters are switched off.
    assert parts.places() == ["printer", "bed", "tool0"]


PURCHASE = {
    "vendor": "Shop",
    "purchasedAt": NOW - DAY,
    "price": 20.0,
    "lifetime": 7200.0,
    "lifetimeMetric": "printTime",
}


def test_purchase_data_is_stored_changed_and_written_off(make, tracking, clock):
    parts, _ = make()
    parts.create({"name": "Nozzle 0.4", "place": "tool0", **PURCHASE})
    tracking.add(printTime=5400)

    info = parts.info()[0]
    assert {name: info[name] for name in PURCHASE} == PURCHASE
    # 1800 s of 7200 s printed since it was installed.
    assert info["writtenOff"] == {"share": 0.25, "left": 15.0}

    parts.update(1, {"name": "Nozzle 0.4", "price": 40.0, "vendor": ""})
    info = parts.info()[0]
    assert (info["price"], info["vendor"], info["lifetime"]) == (40.0, "", 7200.0)
    assert info["writtenOff"] == {"share": 0.25, "left": 30.0}

    with pytest.raises(PartValidationError):
        parts.update(1, {"name": "Nozzle 0.4", "purchasedAt": clock() + DAY})


def test_a_new_part_from_a_done_swap_takes_the_purchase_data(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle 0.4", "ref": "E3D", "place": "tool0", **PURCHASE})
    task = tasks.create({"name": "Swap", "counter": "part:1:printTime", "interval": 60})

    with parts.writing():
        _, result = tasks.markDoneWithSwap(
            task["id"], {}, payload, parts, {"out": 1, "in": "new"}
        )
        parts.applyResult(result)

    new = parts.get(2)
    assert (new["vendor"], new["price"]) == ("Shop", 20.0)
    assert (new["lifetime"], new["lifetimeMetric"]) == (7200.0, "printTime")
    assert new["purchasedAt"] is None


# ~~ quantity

SPARES = {
    "name": "Nozzle 0.4",
    "ref": "E3D",
    "quantity": 3,
    "vendor": "Shop",
    "purchasedAt": NOW - 20 * DAY,
    "price": 10,
    "lifetime": 7200,
    "lifetimeMetric": "printTime",
}


def test_installing_from_several_spares_splits_one_off(make, tracking):
    parts, _ = make()
    parts.create(SPARES)

    parts.install(1, {"place": "tool0"})

    stock, installed = parts.info()
    assert (stock["id"], stock["status"], stock["quantity"]) == (1, "stock", 2)
    assert stock["periods"] == []
    assert (installed["id"], installed["status"], installed["quantity"]) == (
        2,
        "installed",
        1,
    )
    for name in ("name", "ref", "vendor", "purchasedAt", "price", "lifetime"):
        assert installed[name] == stock[name]
    tracking.add(printTime=7200)
    assert parts.info()[1]["totals"]["printTime"] == 3600
    assert parts.info()[0]["totals"] == {}
    # A restart reads the same.
    assert [part["quantity"] for part in make()[0].records()] == [2, 1]


def test_the_last_spare_is_installed_itself(make):
    parts, _ = make()
    parts.create({**SPARES, "quantity": 2})
    parts.install(1, {"place": "tool0"})
    parts.install(1, {"place": "tool1"})

    assert [(p["id"], p["place"], p["quantity"]) for p in parts.records()] == [
        (1, "tool1", 1),
        (2, "tool0", 1),
    ]


def test_a_split_spare_replaces_a_part_and_takes_its_tasks(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle 0.4", "place": "tool0"})
    parts.create(SPARES)
    tasks.create({"name": "Swap", "counter": "part:1:extrusion", "interval": 500})

    parts.install(2, {"place": "tool0", "replaces": 1})

    assert parts.get(1)["status"] == "retired"
    assert parts.get(2)["quantity"] == 2
    assert parts.get(3)["place"] == "tool0"
    assert tasks.states()[0]["counter"] == "part:3:extrusion"
    assert parts.info()[0]["periods"][0]["replacedBy"] == 3


def test_a_split_spare_can_be_installed_since_a_past_day(make, tmp_path, monkeypatch):
    parts, _ = make()
    parts.create(SPARES)
    backdate(parts, tmp_path, monkeypatch, {"printTime": 600.0})

    parts.install(1, {"place": "tool0", "installedAt": NOW - 5 * DAY})

    assert parts.get(1)["quantity"] == 2
    installed = parts.info()[1]
    assert installed["installedAt"] == NOW - 5 * DAY
    assert installed["totals"]["printTime"] == 3000.0


def test_done_with_one_of_several_spares_logs_the_new_part(make):
    parts, tasks = make()
    parts.create({"name": "Nozzle 0.4", "place": "tool0"})
    parts.create(SPARES)
    task = tasks.create({"name": "Swap", "counter": "part:1:printTime", "interval": 9})

    with parts.writing():
        done, result = tasks.markDoneWithSwap(
            task["id"], {}, payload, parts, {"out": 1, "in": 2}
        )
        parts.applyResult(result)

    assert parts.get(2)["quantity"] == 2
    assert parts.get(3)["status"] == "installed"
    assert done["counter"] == "part:3:printTime"
    assert tasks.log()[0]["partSwap"]["in"] == {"id": 3, "name": "Nozzle 0.4"}


def test_a_failed_split_changes_nothing(make):
    parts, _ = make()
    parts.create(SPARES)
    with mock.patch.object(
        parts._database, "_createPart", side_effect=RuntimeError("disk full")
    ):
        with pytest.raises(RuntimeError):
            parts.install(1, {"place": "tool0"})

    assert parts.get(1)["quantity"] == 3
    assert [part["quantity"] for part in make()[0].records()] == [3]


def test_the_quantity_can_be_changed_while_unused(make):
    parts, _ = make()
    parts.create(SPARES)
    assert parts.update(1, {"name": "Nozzle 0.4"})["quantity"] == 3
    assert parts.update(1, {"name": "Nozzle 0.4", "quantity": 7})["quantity"] == 7
    with pytest.raises(PartStateError):
        parts.update(1, {"name": "Nozzle 0.4", "bedTypes": ["Cool Plate"]})

    parts.create({"name": "Belt", "place": "axisX"})
    with pytest.raises(PartStateError):
        parts.update(2, {"name": "Belt", "quantity": 2})
    parts.remove(2, {"to": "stock"})
    with pytest.raises(PartStateError):
        parts.update(2, {"name": "Belt", "quantity": 2})


def test_a_new_installed_part_or_plate_is_one_piece(make):
    parts, _ = make()
    with pytest.raises(PartStateError):
        parts.create({**SPARES, "place": "tool0"})
    with pytest.raises(PartStateError):
        parts.create({**SPARES, "bedTypes": ["Cool Plate"]})
    assert parts.records() == []


def test_an_entry_with_several_pieces_is_not_swapped_in_as_a_plate(make, tracking):
    parts, _ = make()
    parts.create(SPARES)
    with pytest.raises(PartStateError):
        parts.swapPlate(1, tracking.getCounters(), NOW)
    assert parts.get(1)["quantity"] == 3
