"""Tests for SdUploadService: copies of SD uploads and their support points."""

import io
import json
import logging
import os

import pytest
from octoprint.filemanager.util import DiskFileWrapper, StreamWrapper

from octoprint_MaintenanceManagerProPlus.services.SdUploadService import (
    SdUploadService,
)

GCODE = b"G90\nM83\nG28 ; home\nG1 X5 E1\nG1 X10 Y10 E1\n"


class FakeTracking:
    def __init__(self, tools=1, changer=False, motorModel=None):
        self.tools = (tools, changer)
        self.model = motorModel
        self.g90 = False

    def toolConfig(self):
        return self.tools

    def motorModel(self):
        return self.model

    def g90Extruder(self):
        return self.g90


class FakeClock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value


def make(tmp_path, tools=1, changer=False):
    clock = FakeClock()
    folder = tmp_path / "sduploads"
    service = SdUploadService(
        FakeTracking(tools, changer),
        str(folder),
        logging.getLogger("test"),
        clock=clock,
    )
    service._spawn = lambda target, *args: target(*args)
    service.start()
    return service, folder, clock


def copies(folder):
    path = folder / "copies"
    return os.listdir(path) if path.is_dir() else []


def upload(service, path, data=GCODE):
    """An upload as OctoPrint's printer storage takes it: saved to a temp file."""
    wrapper = service.wrapUpload(path, StreamWrapper(path, io.BytesIO(data)))
    target = service._folder + "-saved"
    wrapper.save(target)
    return target


def test_a_streamed_upload_to_the_card_is_analysed(tmp_path):
    service, folder, _ = make(tmp_path)
    saved = upload(service, "print.gcode")

    with open(saved, "rb") as source:
        assert source.read() == GCODE
    assert service.isPending("print.gcode")
    assert service.lookup("print.gcode") is None

    service.onFileAdded("printer", "print.gcode")
    analysis = service.lookup("PRINT.GCODE")
    assert analysis["lines"] == 5
    assert analysis["points"][-1][2] == pytest.approx(10)
    assert not service.isPending("print.gcode")
    assert copies(folder) == []


def test_the_analysis_keeps_the_plate_the_upload_asks_for(tmp_path):
    service, _, _ = make(tmp_path)
    upload(service, "print.gcode", b"; mmpp_plate = #2\n" + GCODE)

    service.onFileAdded("printer", "print.gcode")

    assert service.lookup("print.gcode")["plate"]["plateRef"] == "#2"


def test_an_upload_on_disk_is_copied_at_once(tmp_path):
    service, folder, _ = make(tmp_path)
    source = tmp_path / "upload.tmp"
    source.write_bytes(GCODE)
    fileObject = DiskFileWrapper("print.gcode", str(source))

    assert service.wrapUpload("print.gcode", fileObject) is fileObject
    # The storage moves the original away.
    source.unlink()

    service.onFileAdded("printer", "print.gcode")
    assert service.lookup("print.gcode")["lines"] == 5
    assert copies(folder) == []


def test_an_upload_to_another_storage_is_dropped(tmp_path):
    service, folder, _ = make(tmp_path)
    upload(service, "print.gcode")

    service.onFileAdded("local", "print.gcode")
    assert service.lookup("print.gcode") is None
    assert not service.isPending("print.gcode")
    assert copies(folder) == []


def test_an_upload_closed_early_is_forgotten(tmp_path):
    service, folder, _ = make(tmp_path)
    wrapper = service.wrapUpload("print.gcode", StreamWrapper("p", io.BytesIO(GCODE)))
    stream = wrapper.stream()
    stream.read(4)
    stream.close()

    assert not service.isPending("print.gcode")
    service.onFileAdded("printer", "print.gcode")
    assert service.lookup("print.gcode") is None
    assert copies(folder) == []


def test_a_short_name_on_the_card_takes_the_newest_upload(tmp_path):
    service, _, clock = make(tmp_path)
    upload(service, "older.gcode", b"G1 X1\n")
    clock.value += 1
    upload(service, "My Print.gcode")

    service.onFileAdded("printer", "/MYPRIN~1.GCO")
    assert service.lookup("myprin~1.gco")["lines"] == 5
    assert service.isPending("older.gcode")


def test_the_leading_slash_and_case_do_not_matter(tmp_path):
    service, _, _ = make(tmp_path)
    upload(service, "print.gco")
    service.onFileAdded("printer", "print.gco")
    assert service.lookup("/PRINT.GCO") is not None


def test_a_failed_transfer_drops_the_analysis(tmp_path, caplog):
    service, _, _ = make(tmp_path)
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")

    with caplog.at_level(logging.INFO):
        service.onTransferFailed("print.gcode")
    assert service.lookup("print.gcode") is None
    assert "failed" in caplog.text


def test_a_transfer_failing_during_the_analysis_keeps_nothing(tmp_path):
    service, _, _ = make(tmp_path)
    pending = []
    service._spawn = lambda target, *args: pending.append((target, args))
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")
    assert service.isPending("print.gcode")

    service.onTransferFailed("print.gcode")
    target, args = pending[0]
    target(*args)
    assert service.lookup("print.gcode") is None
    assert not service.isPending("print.gcode")


def test_a_removed_file_loses_its_analysis(tmp_path):
    service, _, _ = make(tmp_path)
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")

    service.onFileRemoved("local", "print.gcode")
    assert service.lookup("print.gcode") is not None
    service.onFileRemoved("printer", "print.gcode")
    assert service.lookup("print.gcode") is None


def test_a_new_upload_replaces_the_analysis(tmp_path):
    service, _, _ = make(tmp_path)
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")
    upload(service, "print.gcode", b"G1 X1\n")
    service.onFileAdded("printer", "print.gcode")
    assert service.lookup("print.gcode")["lines"] == 1


def test_the_analysis_uses_the_tool_setup(tmp_path):
    service, _, _ = make(tmp_path, tools=2)
    upload(service, "print.gcode", b"T0\nG1 E1\nT1\nG1 E2\n")
    service.onFileAdded("printer", "print.gcode")
    analysis = service.lookup("print.gcode")
    assert analysis["tools"] == 2
    assert analysis["points"][-1][6] == [0, 1]


def test_the_analysis_follows_the_g90_setting(tmp_path):
    service, _, _ = make(tmp_path)
    for flag, extrusion in ((False, 30.0), (True, 20.0)):
        service._trackingService.g90 = flag
        upload(service, "print.gcode", b"M83\nG90\nG92 E0\nG1 X1 E10\nG1 X2 E20\n")
        service.onFileAdded("printer", "print.gcode")
        assert service.lookup("print.gcode")["points"][-1][5] == [extrusion]


def test_analyses_survive_a_restart(tmp_path):
    service, folder, _ = make(tmp_path)
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")

    again, _, _ = make(tmp_path)
    assert again.lookup("print.gcode") == service.lookup("print.gcode")


def test_only_the_newest_analyses_are_kept(tmp_path):
    service, folder, _ = make(tmp_path)
    service.MAX_FILES = 2
    for index, name in enumerate(["a.gco", "b.gco", "c.gco"]):
        upload(service, name)
        service.onFileAdded("printer", name)
        stored = service._storePath(name)
        os.utime(stored, (1000 + index, 1000 + index))
    upload(service, "d.gco")
    service.onFileAdded("printer", "d.gco")

    kept = [service.lookup(name + ".gco") is not None for name in "abcd"]
    assert kept == [False, False, True, True]


def test_a_broken_analysis_is_ignored(tmp_path, caplog):
    service, folder, _ = make(tmp_path)
    upload(service, "print.gcode")
    service.onFileAdded("printer", "print.gcode")
    with open(service._storePath("print.gcode"), "w") as broken:
        broken.write("{")

    assert service.lookup("print.gcode") is None
    assert "Could not read" in caplog.text

    with open(service._storePath("print.gcode"), "w") as other:
        json.dump(["not", "an", "analysis"], other)
    assert service.lookup("print.gcode") is None


def test_copies_waiting_too_long_are_dropped(tmp_path):
    service, folder, clock = make(tmp_path)
    upload(service, "print.gcode")
    clock.value += service.PENDING_TIMEOUT + 1

    service.onFileAdded("printer", "other.gcode")
    assert not service.isPending("print.gcode")
    assert service.lookup("other.gcode") is None
    assert copies(folder) == []


def test_start_removes_copies_left_behind(tmp_path):
    left = tmp_path / "sduploads" / "copies"
    left.mkdir(parents=True)
    (left / "upload-x.gcode").write_bytes(GCODE)
    make(tmp_path)
    assert not left.exists()
