"""Tests for TransferService: tasks, parts and history as CSV files, on a real
database that a second instance shares."""

import csv
import io
import sqlite3
from contextlib import closing
from datetime import datetime
from unittest import mock

import pytest
from peewee import IntegrityError

from octoprint_MaintenanceManagerProPlus.DatabaseManager import (
    DatabaseManager,
    DatabaseUnavailable,
)
from octoprint_MaintenanceManagerProPlus.services.GuideService import GuideService
from octoprint_MaintenanceManagerProPlus.services.PartService import (
    PartService,
    PartsInUse,
)
from octoprint_MaintenanceManagerProPlus.services.TaskService import TaskService
from octoprint_MaintenanceManagerProPlus.services.TrackingService import (
    CountersReadOnly,
)
from octoprint_MaintenanceManagerProPlus.services.TransferService import TransferService
from octoprint_MaintenanceManagerProPlus.utils.csvdata import CsvImportError

NOW = 1_800_000_000.0
DAY = 86400.0
FILTER = {"name": "HEPA", "source": "printTime", "ref": None, "manualOn": False}
GUIDE = {"title": "Oiling", "url": "https://example.com/", "kind": "manual"}


class FakeTracking:
    def __init__(self):
        self.readOnly = False
        self.pushes = 0
        self.republishes = 0
        self.counters = {
            "trackingStarted": datetime.fromtimestamp(NOW - 300 * DAY),
            "printTime": 360000,
            "prints": 50,
            "axisX": 9000.0,
            "axisY": 0.0,
            "axisZ": 0.0,
            "extrusion": [100000.0],
            "toolChanges": [0],
            "heaterTime": {"tool0": 4000, "bed": 5000},
            "filterTime": {"1": 7200},
        }

    def getCounters(self):
        return dict(self.counters)

    def requestPush(self):
        self.pushes += 1

    def republish(self):
        self.republishes += 1


class Setup:
    """One instance's services on the shared file."""

    def __init__(self, folder, name="K9"):
        self.now = NOW
        self.plugin = mock.Mock()
        self.plugin.activeCounters.return_value = None
        self.tracking = FakeTracking()
        self.database = DatabaseManager(str(folder), name)
        self.database.initialize()
        clock = lambda: self.now
        self.tasks = TaskService(
            self.database,
            self.tracking,
            clock=clock,
            parts=lambda: getattr(self, "parts", None),
            guides=lambda: getattr(self, "guides", None),
        )
        self.parts = PartService(
            self.plugin, self.database, self.tracking, self.tasks, clock=clock
        )
        self.guides = GuideService(self.plugin, self.database, self.tasks, self.parts)
        self.plugin.guideService = self.guides
        for service in (self.tasks, self.parts, self.guides):
            service.initialize()
        self.transfer = TransferService(
            self.database, self.tasks, self.parts, self.guides, clock=clock
        )
        self.folder = folder

    def load(self, kind, text, replace=False):
        path = self.folder / "upload.csv"
        path.write_text(text, encoding="utf-8")
        return self.transfer.importCsv(kind, str(path), replace)

    def done(self, taskId, **data):
        return self.tasks.markDone(taskId, data, lambda counters: {}, user="admin")


@pytest.fixture
def own(tmp_path):
    return Setup(tmp_path)


@pytest.fixture
def full(tmp_path):
    """Two printers with data of every kind."""
    other = Setup(tmp_path, "U1")
    fill(other)
    setup = Setup(tmp_path)
    fill(setup)
    return setup


def fill(setup):
    guide = setup.guides.create(GUIDE)["id"]
    airFilter = setup.database.createFilter(FILTER)["id"]
    setup.tracking.counters["filterTime"] = {airFilter: 7200}
    nozzle = setup.parts.create(
        {"name": "Nozzle", "place": "tool0", "guides": [guide], "price": 9.5}
    )["id"]
    setup.parts.create({"name": "Plate", "bedTypes": ["PEI"]})
    setup.tracking.counters["extrusion"] = [150000.0]
    task = setup.tasks.create
    task(
        {
            "name": "Clean",
            "counter": "part:%s:extrusion" % nozzle,
            "interval": 90000,
            "guides": [guide],
            "notes": "gently",
            "parts": [{"name": "Wiper", "quantity": 2, "ref": "W1"}],
        }
    )
    task({"name": "Air", "counter": "filter:%s" % airFilter, "interval": 36000})
    task({"name": "Once", "intervalDays": 5, "recurring": False, "alerts": False})
    ids = {state["name"]: state["id"] for state in setup.tasks.states()}
    setup.now += 60
    setup.done(ids["Once"], note="finished")
    setup.done(ids["Air"], doneAt=NOW - DAY)
    setup.tracking.counters["filterTime"] = {airFilter: 9000}


def rows(folder, table, name=None):
    with closing(sqlite3.connect(str(folder / "maintenanceManagerProPlus.db"))) as db:
        db.row_factory = sqlite3.Row
        found = [dict(row) for row in db.execute("SELECT * FROM %s" % table)]
    return [row for row in found if name is None or row["instanceName"] == name]


TABLES = (
    "mmpp_maintenancetaskmodel",
    "mmpp_partmodel",
    "mmpp_maintenancelogmodel",
    "mmpp_airfiltermodel",
    "mmpp_guidemodel",
)


def allRows(folder, name):
    return {table: rows(folder, table, name) for table in TABLES}


def cells(text):
    return list(csv.DictReader(io.StringIO(text)))


def states(setup):
    return {state["name"]: state for state in setup.tasks.states()}


# ~~ export


def test_the_exports_name_parts_and_filters(full):
    tasks = {row["Task Name"]: row for row in cells(full.transfer.exportCsv("tasks"))}
    assert tasks["Clean"]["Counter"] == "part:Nozzle:extrusion"
    assert (tasks["Clean"]["Interval"], tasks["Clean"]["Used"]) == ("90", "50")
    assert tasks["Clean"]["Guides"] == "Oiling"
    assert tasks["Air"]["Counter"] == "filter:HEPA"
    assert tasks["Air"]["Used"] == "0.5"
    assert tasks["Once"]["Completed"] and tasks["Once"]["Recurring"] == "no"

    parts = {row["Part Name"]: row for row in cells(full.transfer.exportCsv("parts"))}
    assert parts["Nozzle"]["Status"] == "installed"
    assert parts["Nozzle"]["Place"] == "tool0"
    assert parts["Nozzle"]["Installed Since"] == datetime.fromtimestamp(NOW).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    assert parts["Plate"]["Plate Types"] == "PEI"

    history = cells(full.transfer.exportCsv("history"))
    assert [row["Task"] for row in history] == ["Once", "Air"]
    assert [row["One-time"] for row in history] == ["yes", "no"]
    assert history[0]["Done By"] == "admin"


def test_nothing_is_exported_before_it_is_loaded(full):
    full.tasks.loaded = False
    with pytest.raises(DatabaseUnavailable):
        full.transfer.exportCsv("tasks")
    with pytest.raises(DatabaseUnavailable):
        full.load("tasks", "Task Name,Interval [days]\nA,1\n", replace=True)


# ~~ round trip


@pytest.mark.parametrize("kind", ["tasks", "history"])
def test_an_export_replaces_itself(full, kind):
    before = full.transfer.exportCsv(kind)
    others = allRows(full.folder, "U1")

    result = full.load(kind, before, replace=True)

    assert result == {"imported": len(cells(before)), "skipped": 0, "warnings": []}
    assert full.transfer.exportCsv(kind) == before
    restarted = Setup(full.folder)
    restarted.tracking.counters = full.tracking.counters
    assert restarted.transfer.exportCsv(kind) == before
    assert allRows(full.folder, "U1") == others


def test_exported_parts_replace_themselves(full):
    full.tasks.delete(states(full)["Clean"]["id"])
    before = full.transfer.exportCsv("parts")
    others = allRows(full.folder, "U1")
    old = [part["id"] for part in full.parts.records()]

    assert full.load("parts", before, replace=True)["imported"] == 2

    assert full.transfer.exportCsv("parts") == before
    assert allRows(full.folder, "U1") == others
    # The replaced ones are deleted like by hand: their numbers are not given again.
    stored = {row["databaseId"]: row for row in rows(full.folder, "mmpp_partmodel", "K9")}
    assert all(stored[partId]["deleted"] for partId in old)
    assert '"to":%s' % full.now in stored[old[0]]["periods"]
    assert not set(old) & {part["id"] for part in full.parts.records()}
    assert [part["id"] for part in Setup(full.folder).parts.records()] == [
        part["id"] for part in full.parts.records()
    ]


def test_everything_moves_to_another_printer(full, tmp_path_factory):
    texts = {
        kind: full.transfer.exportCsv(kind) for kind in ("parts", "tasks", "history")
    }
    new = Setup(tmp_path_factory.mktemp("new"), "New")
    airFilter = new.database.createFilter(FILTER)["id"]
    new.tracking.counters["filterTime"] = {airFilter: 0}
    new.guides.create({**GUIDE, "title": "Other"})
    new.now = full.now

    warnings = []
    for kind, text in texts.items():
        warnings += new.load(kind, text)["warnings"]

    assert warnings == [
        "[2] Guides: there is no guide 'Oiling', it is left out",
        "[2] Guides: there is no guide 'Oiling', it is left out",
    ]
    tasks = states(new)
    nozzle = new.parts.records()[0]
    assert tasks["Clean"]["counter"] == "part:%s:extrusion" % nozzle["id"]
    assert tasks["Air"]["counter"] == "filter:%s" % airFilter
    # More was used than this printer counted: it goes on from there.
    assert tasks["Air"]["state"]["counter"]["used"] == 1800.0
    assert [entry["taskId"] for entry in new.tasks.log()] == [
        tasks["Once"]["id"],
        tasks["Air"]["id"],
    ]
    assert new.tasks.history()["repeatable"]


# ~~ tasks


def test_appended_tasks_join_the_others(full):
    before = states(full)

    result = full.load(
        "tasks",
        "Task Name,Counter,Interval,Used,Interval [days],Last Done\n"
        "Clean,axisX,5,2,,\nNew,,,,10,2027-01-10\nNew,prints,3,,,\n",
    )

    assert result == {"imported": 3, "skipped": 0, "warnings": []}
    tasks = full.tasks.states()
    assert len(tasks) == len(before) + 3
    assert {task["id"]: task for task in tasks if task["id"] in range(4, 7)} == {
        task["id"]: task for task in before.values()
    }
    axis, days, prints = tasks[-3:]
    assert axis["reference"] == 7000.0
    assert axis["state"]["counter"]["used"] == 2000.0
    assert days["since"] == datetime(2027, 1, 10)
    # Without a value it counts from now on, as when added by hand.
    assert prints["reference"] == 50.0
    assert prints["since"] == datetime.fromtimestamp(full.now)


def test_an_imported_task_that_is_due_gives_no_alert(own):
    own.load("tasks", "Task Name,Counter,Interval,Used\nA,prints,5,7\n")

    assert states(own)["A"]["alertedStatus"] == "due"
    assert own.tasks.checkAlerts() == []


def test_a_task_on_a_counter_switched_off_can_be_imported_again(own):
    own.tasks.create({"name": "A", "counter": "axisX", "interval": 5000})
    own.plugin.activeCounters.return_value = ["printTime"]
    own.tasks._activeCounters = lambda: ["printTime"]
    text = own.transfer.exportCsv("tasks")

    assert own.load("tasks", text, replace=True)["imported"] == 1
    with pytest.raises(CsvImportError, match="'axisY' is not counted on this printer"):
        own.load("tasks", "Task Name,Counter,Interval\nA,axisY,5\n")


def test_the_history_follows_replaced_tasks(full):
    text = "Task Name,Interval [days]\nOther,4\nTwice,1\nAir,3\nTwice,1\n"
    full.tasks.create({"name": "Twice", "intervalDays": 1})
    full.done(states(full)["Twice"]["id"])
    others = allRows(full.folder, "U1")

    full.load("tasks", text, replace=True)

    assert allRows(full.folder, "U1") == others
    log = {entry["taskName"]: entry["taskId"] for entry in full.tasks.log()}
    # SQLite gives the numbers of deleted tasks again, so none may be left behind.
    assert log == {"Twice": None, "Once": None, "Air": states(full)["Air"]["id"]}


def test_a_failure_in_the_middle_changes_nothing(full, monkeypatch):
    before = {name: allRows(full.folder, name) for name in ("K9", "U1")}
    inMemory = full.tasks.states()
    create = full.database._createTask
    calls = []

    def failing(fields):
        calls.append(fields)
        if len(calls) == 2:
            raise IntegrityError("no")
        return create(fields)

    monkeypatch.setattr(full.database, "_createTask", failing)
    with pytest.raises(IntegrityError):
        full.load("tasks", "Task Name,Interval [days]\nA,1\nB,1\nC,1\n", replace=True)

    assert {name: allRows(full.folder, name) for name in ("K9", "U1")} == before
    assert full.tasks.states() == inMemory


def test_row_errors_change_nothing(full):
    before = allRows(full.folder, "K9")

    with pytest.raises(CsvImportError) as error:
        full.load("tasks", "Task Name,Interval [days]\nA,1\nB,\n", replace=True)

    assert error.value.messages == [
        "[3] A task needs a counter interval, an interval in days or both"
    ]
    assert allRows(full.folder, "K9") == before


# ~~ parts


def test_appended_parts_join_the_others(full):
    text = (
        "Part Name,Status,Place,Installed Since,Quantity,Note\n"
        "Belt,installed,axisX,2020-01-01,,tight\nSpare,,,,4,\nOld,retired,,,,\n"
    )
    pushes = full.plugin.push_parts.call_count

    assert full.load("parts", text)["imported"] == 3

    parts = {part["name"]: part for part in full.parts.info()}
    assert len(parts) == 5
    # Installed before the tracking began: everything counted since is its own.
    assert parts["Belt"]["totals"]["travel"] == 9000.0
    assert parts["Belt"]["installedAt"] == datetime(2020, 1, 1).timestamp()
    assert (parts["Spare"]["status"], parts["Spare"]["quantity"]) == ("stock", 4)
    assert parts["Old"]["status"] == "retired"
    # One refresh for all of them.
    assert full.plugin.push_parts.call_count == pushes + 1
    assert Setup(full.folder).parts.records() == full.parts.records()


def test_parts_that_open_tasks_count_on_are_not_replaced(full):
    before = allRows(full.folder, "K9")

    with pytest.raises(PartsInUse) as error:
        full.load("parts", "Part Name\nA\n", replace=True)

    assert error.value.messages == [
        "The parts cannot be replaced while open tasks count on them: Clean. Delete "
        "these tasks or give them another counter first."
    ]
    assert allRows(full.folder, "K9") == before


def test_a_completed_task_does_not_keep_parts(full):
    nozzle = full.parts.records()[0]["id"]
    full.tasks.delete(states(full)["Clean"]["id"])
    task = full.tasks.create(
        {
            "name": "Swap",
            "counter": "part:%s:extrusion" % nozzle,
            "interval": 5,
            "recurring": False,
        }
    )
    full.done(task["id"])

    assert full.load("parts", "Part Name\nA\n", replace=True)["imported"] == 1
    assert [part["name"] for part in full.parts.records()] == ["A"]


@pytest.mark.parametrize("kind", ["tasks", "parts"])
def test_nothing_is_counted_on_counters_that_are_not_loaded(full, kind):
    full.tracking.readOnly = True

    with pytest.raises(CountersReadOnly):
        full.load(kind, "Task Name,Part Name,Interval [days]\nA,A,3\n")
    with pytest.raises(CountersReadOnly):
        full.transfer.exportCsv(kind)


# ~~ history


def test_appended_history_skips_what_is_there(full):
    text = full.transfer.exportCsv("history")
    others = allRows(full.folder, "U1")

    assert full.load("history", text) == {"imported": 0, "skipped": 2, "warnings": []}

    text += '"2026-05-01 10:00:00","Air","no","prints","5","2","","","",""\n'
    assert full.load("history", text) == {"imported": 1, "skipped": 2, "warnings": []}
    oldest = full.tasks.log()[-1]
    assert oldest["taskId"] == states(full)["Air"]["id"]
    assert oldest["doneAt"] == datetime(2026, 5, 1, 10)
    assert (oldest["counterUsed"], oldest["secondsUsed"]) == (5.0, 2 * DAY)
    assert allRows(full.folder, "U1") == others


def test_entries_of_one_second_keep_their_order(own):
    text = "Date,Task\n" + "".join("2026-01-01,%s\n" % name for name in "ABC")

    own.load("history", text, replace=True)

    assert [entry["taskName"] for entry in own.tasks.log()] == ["A", "B", "C"]


def test_the_same_moment_of_another_task_is_no_duplicate(full):
    text = full.transfer.exportCsv("history").replace('"Air"', '"Water"')

    assert full.load("history", text)["imported"] == 1


# ~~ numbers


def test_the_counts_of_this_instance(full):
    full.parts.delete(full.parts.create({"name": "gone"})["id"])

    assert full.database.ownCounts() == {"tasks": 3, "parts": 2, "history": 2}
