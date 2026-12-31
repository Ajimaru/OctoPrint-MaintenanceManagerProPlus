"""Tests for BuildPlateService and PartService.swapPlate, on a real database."""

import json
import os
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

import pytest

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseManager
from octoprint_MaintenanceManagerProPlus.services import BuildPlateService as module
from octoprint_MaintenanceManagerProPlus.services.BuildPlateService import (
    STATE_FILE,
    BuildPlateService,
)
from octoprint_MaintenanceManagerProPlus.services.PartService import PartService
from octoprint_MaintenanceManagerProPlus.utils.parts import partValues

NOW = 1_800_000_000.0
STARTED = datetime.fromtimestamp(NOW - 600)


class FakeTracking:
    readOnly = False

    def __init__(self):
        self.counters = {
            "trackingStarted": datetime.fromtimestamp(NOW - 86400),
            "printTime": 3600,
            "prints": 10,
            "axisX": 0.0,
            "axisY": 0.0,
            "axisZ": 0.0,
            "extrusion": [1000.0],
            "heaterTime": {"tool0": 4000, "bed": 5000},
        }
        self.job = None

    def getCounters(self):
        return dict(self.counters)

    def startPrint(self, startedAt=STARTED):
        baseline = {k: v for k, v in self.counters.items() if k != "trackingStarted"}
        self.job = (startedAt, baseline)
        self.counters["prints"] += 1

    def jobStart(self):
        return self.job

    def requestPush(self):
        pass

    def republish(self):
        pass


class SyncThread:
    """Runs the target at once, so the file check is done when jobStarted returns."""

    def __init__(self, target, args=(), **kwargs):
        self._target = target
        self._args = args

    def start(self):
        self._target(*self._args)


@pytest.fixture(autouse=True)
def sync_threads(monkeypatch):
    monkeypatch.setattr(module.threading, "Thread", SyncThread)


@pytest.fixture
def settings():
    return {"buildPlateMode": "warn", "buildPlateSlicerType": True}


@pytest.fixture
def plugin(settings):
    plugin = mock.Mock()
    plugin.activeCounters.return_value = None
    plugin._identifier = "MaintenanceManagerProPlus"
    plugin._settings.get.side_effect = lambda path: settings.get(path[0])
    plugin._settings.get_boolean.side_effect = lambda path: settings.get(path[0])
    return plugin


@pytest.fixture
def tracking():
    return FakeTracking()


@pytest.fixture
def make(tmp_path, tracking, plugin):
    """(plates, parts) on a real SQLite database; a second call acts as a restart."""

    def make():
        database = DatabaseManager(str(tmp_path), "test")
        database.initialize()
        parts = PartService(plugin, database, tracking, clock=lambda: NOW - 3600)
        parts.initialize()
        plates = BuildPlateService(plugin, parts, tracking, str(tmp_path))
        plates.initialize()
        return plates, parts

    return make


@pytest.fixture
def setup(make):
    plates, parts = make()
    parts.create({"name": "Smooth PEI", "place": "bed", "bedTypes": ["High Temp Plate"]})
    parts.create({"name": "Textured PEI", "bedTypes": ["Textured PEI Plate"]})
    parts.create({"name": "Satin", "bedTypes": ["Textured PEI Plate", "Satin"]})
    return plates, parts


def gcode(tmp_path, *lines):
    path = tmp_path / "print.gcode"
    path.write_text("\n".join(lines + ("G28", "G1 X10")) + "\n", encoding="utf-8")
    return str(path)


def serial(path):
    job = SimpleNamespace(path="print.gcode", storage="local", path_on_disk=path)
    return SimpleNamespace(connector="serial", current_job=job)


def start(plates, tracking, path):
    tracking.startPrint()
    plates.jobStarted(serial(path))


def messages(plugin, key):
    return [
        call.args[1][key]
        for call in plugin._plugin_manager.send_plugin_message.call_args_list
        if key in call.args[1]
    ]


def test_a_print_for_another_plate_warns_until_dismissed(
    setup, tracking, plugin, tmp_path, make
):
    plates, parts = setup

    start(
        plates,
        tracking,
        gcode(tmp_path, "; curr_bed_type = Textured PEI Plate", "; mmpp_plate = #2"),
    )

    mismatch = plates.payload()["mismatch"]
    assert mismatch["expected"] == {"id": 2, "name": "Textured PEI"}
    assert mismatch["installed"] == [{"id": 1, "name": "Smooth PEI"}]
    assert mismatch["bedType"] == "Textured PEI Plate"
    assert mismatch["path"] == "print.gcode"
    assert messages(plugin, "buildPlate")[-1]["mismatch"] == mismatch
    # Nothing was swapped.
    assert parts.get(1)["status"] == "installed"
    # The warning outlasts a restart.
    restarted, _ = make()
    assert restarted.payload()["mismatch"]["expected"]["id"] == 2

    assert plates.dismiss() is True
    assert plates.payload()["mismatch"] is None
    assert plates.dismiss() is False
    with open(os.path.join(str(tmp_path), STATE_FILE), encoding="utf-8") as stored:
        assert json.load(stored)["mismatch"] is None


def test_the_warning_goes_once_the_plate_is_installed(setup, tracking, tmp_path):
    plates, parts = setup
    start(plates, tracking, gcode(tmp_path, "; mmpp_plate = Satin"))
    assert plates.payload()["mismatch"]["expected"]["id"] == 3

    parts.install(3, {"place": "bed", "replaces": 1, "replacedTo": "stock"})
    plates.partsChanged()

    assert plates.payload()["mismatch"] is None
    assert plates.payload()["installed"][0]["id"] == 3


def test_a_matching_print_clears_an_old_warning(setup, tracking, tmp_path):
    plates, _ = setup
    start(plates, tracking, gcode(tmp_path, "; mmpp_plate = #2"))
    assert plates.payload()["mismatch"] is not None

    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = High Temp Plate"))

    assert plates.payload()["mismatch"] is None
    assert plates.payload()["lastDetected"]["status"] == "match"


@pytest.mark.parametrize("mode", ["warn", "swap"])
def test_a_print_no_plate_fits_warns(
    setup, tracking, plugin, settings, tmp_path, make, mode
):
    settings["buildPlateMode"] = mode
    plates, parts = setup

    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))

    mismatch = plates.payload()["mismatch"]
    assert mismatch["status"] == "unknown"
    assert mismatch["expected"] is None
    assert mismatch["bedType"] == "Cool Plate"
    assert mismatch["installed"] == [{"id": 1, "name": "Smooth PEI"}]
    assert messages(plugin, "buildPlate")[-1]["mismatch"] == mismatch
    assert messages(plugin, "buildPlateSwapped") == []
    assert parts.get(1)["status"] == "installed"
    restarted, _ = make()
    assert restarted.payload()["mismatch"] == mismatch
    assert plates.dismiss() is True
    assert plates.payload()["mismatch"] is None


def test_without_build_plates_no_print_warns(make, tracking, tmp_path):
    plates, parts = make()
    parts.create({"name": "Bed heater", "place": "bed"})

    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))

    assert plates.payload()["lastDetected"]["status"] == "none"
    assert plates.payload()["mismatch"] is None


def test_the_warning_goes_once_the_installed_plate_has_the_type(
    setup, tracking, plugin, tmp_path
):
    plates, parts = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))
    # A change that solves nothing leaves the warning alone.
    sent = len(messages(plugin, "buildPlate"))
    parts.update(3, {"name": "Satin", "bedTypes": ["Satin"]})
    plates.partsChanged()
    assert plates.payload()["mismatch"]["expected"] is None
    assert len(messages(plugin, "buildPlate")) == sent

    parts.update(1, {"name": "Smooth PEI", "bedTypes": ["High Temp Plate", "Cool Plate"]})
    plates.partsChanged()

    assert plates.payload()["mismatch"] is None
    assert messages(plugin, "buildPlate")[-1]["mismatch"] is None


def test_the_warning_stays_while_the_parts_are_not_loaded(setup, tracking, tmp_path):
    plates, parts = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))

    # The external database is not reachable yet after a restart.
    with mock.patch.multiple(parts, loaded=False, _parts={}):
        plates.partsChanged()

    assert plates.payload()["mismatch"]["bedType"] == "Cool Plate"


def test_a_new_plate_in_stock_that_fits_is_the_expected_one(setup, tracking, tmp_path):
    plates, parts = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))

    parts.create({"name": "Cold", "bedTypes": ["Cool Plate"]})
    plates.partsChanged()

    mismatch = plates.payload()["mismatch"]
    assert mismatch["status"] == "mismatch"
    assert mismatch["partId"] == 4
    assert mismatch["expected"] == {"id": 4, "name": "Cold"}
    parts.install(4, {"place": "bed", "replaces": 1, "replacedTo": "stock"})
    plates.partsChanged()
    assert plates.payload()["mismatch"] is None


def test_swap_mode_installs_the_plate_for_the_print(
    setup, tracking, plugin, settings, tmp_path
):
    settings["buildPlateMode"] = "swap"
    plates, parts = setup

    start(
        plates,
        tracking,
        gcode(tmp_path, "; curr_bed_type = Textured PEI Plate", "; mmpp_plate = #2"),
    )
    tracking.counters["printTime"] += 900

    assert plates.payload()["mismatch"] is None
    assert messages(plugin, "buildPlateSwapped") == [
        {
            "in": {"id": 2, "name": "Textured PEI"},
            "out": [{"id": 1, "name": "Smooth PEI"}],
        }
    ]
    smooth, textured = parts.get(1), parts.get(2)
    assert (smooth["status"], textured["status"]) == ("stock", "installed")
    assert textured["periods"][-1]["from"] == STARTED.timestamp()
    assert smooth["periods"][-1]["to"] == STARTED.timestamp()
    ended = parts.info()[0]["periods"][-1]
    assert (ended["out"], ended["replacedBy"]) == ("stock", 2)
    # The print counts for the new plate from its start, not for the old one.
    counters = tracking.getCounters()
    assert partValues(textured, counters)["prints"] == 1
    assert partValues(textured, counters)["printTime"] == 900
    assert partValues(smooth, counters)["prints"] == 0


def test_without_a_heated_bed_the_plate_sits_at_the_whole_printer(
    make, tracking, settings, tmp_path
):
    # No bed heater: the printer setup offers no bed place.
    del tracking.counters["heaterTime"]["bed"]
    settings["buildPlateMode"] = "swap"
    plates, parts = make()
    parts.create({"name": "PEI", "place": "printer", "bedTypes": ["High Temp Plate"]})
    parts.create({"name": "Glass", "bedTypes": ["Glass"]})
    assert [plate["id"] for plate in plates.payload()["installed"]] == [1]

    start(plates, tracking, gcode(tmp_path, "; mmpp_plate = Glass"))

    glass = parts.get(2)
    assert (glass["status"], glass["place"]) == ("installed", "printer")
    assert parts.get(1)["status"] == "stock"


def test_swap_mode_warns_when_the_swap_fails(setup, tracking, settings, tmp_path):
    settings["buildPlateMode"] = "swap"
    plates, parts = setup
    parts.remove(2, {"to": "retired"})
    parts.update(3, {"name": "Satin", "bedTypes": ["Satin"]})
    with mock.patch.object(parts, "swapPlate", side_effect=RuntimeError("disk full")):
        start(plates, tracking, gcode(tmp_path, "; mmpp_plate = #3"))

    assert plates.payload()["mismatch"]["expected"]["id"] == 3


def test_off_reads_nothing(setup, tracking, plugin, settings, tmp_path):
    settings["buildPlateMode"] = "off"
    plates, _ = setup

    start(plates, tracking, gcode(tmp_path, "; mmpp_plate = #2"))

    assert plates.payload()["lastDetected"] is None
    assert messages(plugin, "buildPlate") == []


def test_without_the_slicer_type_only_the_mark_counts(
    setup, tracking, settings, tmp_path
):
    settings["buildPlateSlicerType"] = False
    plates, _ = setup

    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Textured PEI Plate"))
    assert plates.payload()["lastDetected"]["status"] == "none"

    start(
        plates,
        tracking,
        gcode(tmp_path, "; curr_bed_type = High Temp Plate", "; mmpp_plate = #3"),
    )
    assert plates.payload()["mismatch"]["expected"]["id"] == 3


def test_files_of_other_connectors_come_through_job_travel(setup, tracking, tmp_path):
    plates, _ = setup
    tracking.startPrint()
    connection = SimpleNamespace(
        connector="bambu", current_job=SimpleNamespace(path="a.3mf", storage="printer")
    )
    plates.jobStarted(connection)
    assert plates.payload()["lastDetected"] is None

    plates.noteFile(gcode(tmp_path, "; curr_bed_type = Textured PEI Plate"))
    assert plates.payload()["lastDetected"]["status"] == "ambiguous"
    assert plates.payload()["lastDetected"]["path"] == "a.3mf"

    # An SD card print hands over what was read at the upload.
    plates.plateInfo({"bedType": None, "plateRef": "#2"})
    assert plates.payload()["mismatch"]["expected"]["id"] == 2


def test_the_file_of_an_earlier_print_is_ignored(setup, tracking, tmp_path):
    plates, _ = setup
    tracking.startPrint()
    plates.jobStarted(serial(None))

    plates.plateInfo({"plateRef": "#2"}, startedAt=STARTED.timestamp() - 1)

    assert plates.payload()["lastDetected"] is None


def test_the_report_has_the_plate_of_its_print(setup, tracking, tmp_path):
    plates, _ = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = High Temp Plate"))

    assert plates.reportFor({"startedAt": STARTED}) == {
        "bedType": "High Temp Plate",
        "plateRef": None,
        "refSource": None,
        "slicer": None,
        "status": "match",
        "partId": 1,
    }
    assert plates.reportFor({"startedAt": datetime.fromtimestamp(NOW)}) is None


def test_an_import_renumbers_the_plates_of_the_state(setup, make, tracking, tmp_path):
    plates, _ = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Satin"))
    assert plates.payload()["mismatch"]["expected"]["id"] == 3

    # The plate at the bed is not in the imported data.
    plates.remap({"part": {3: 7}})

    mismatch = plates.payload()["mismatch"]
    assert mismatch["expected"] == {"id": 7, "name": "Satin"}
    assert mismatch["installed"] == [{"id": None, "name": "Smooth PEI"}]
    assert plates.payload()["lastDetected"]["partId"] == 7
    restarted, _ = make()
    assert restarted.payload()["mismatch"] == mismatch


def test_the_warning_goes_with_the_plate_an_import_does_not_bring(
    setup, tracking, tmp_path
):
    plates, _ = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Satin"))

    plates.remap({"part": {}})

    assert plates.payload()["mismatch"] is None
    assert plates.payload()["lastDetected"]["partId"] is None
    plates.partsChanged()


def test_a_warning_without_a_fitting_plate_outlasts_an_import(setup, tracking, tmp_path):
    plates, _ = setup
    start(plates, tracking, gcode(tmp_path, "; curr_bed_type = Cool Plate"))

    plates.remap({"part": {1: 5}})

    mismatch = plates.payload()["mismatch"]
    assert mismatch["expected"] is None
    assert mismatch["installed"] == [{"id": 5, "name": "Smooth PEI"}]


def test_a_damaged_state_file_starts_empty(tmp_path, make):
    (tmp_path / STATE_FILE).write_text("{broken", encoding="utf-8")

    plates, _ = make()

    assert plates.payload()["mismatch"] is None
