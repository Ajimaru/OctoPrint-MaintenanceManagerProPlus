"""Tests for utils/printerfiles.py: a print's file under the names connectors give it."""

import ftplib
from types import SimpleNamespace

import pytest

from octoprint_MaintenanceManagerProPlus.utils import printerfiles


@pytest.mark.parametrize(
    "reported, path, same",
    [
        ("box.gcode.3mf", "box.gcode.3mf", True),
        ("box.gcode.3mf", "archive/box.gcode.3mf", True),
        ("box.gcode.3mf", "archive/old/box.gcode.3mf", True),
        ("box.gcode.3mf", "archive/box.gcode", True),
        ("box.gcode.3mf", "archive/big_box.gcode.3mf", False),
        ("box.gcode.3mf", "archive/box.3mf", False),
        ("box.gcode", "archive/box.gcode.3mf", False),
        ("archive/box.gcode.3mf", "box.gcode.3mf", False),
        ("???", "archive/box.gcode.3mf", False),
        (None, "box.gcode.3mf", False),
        ("box.gcode.3mf", None, False),
        (None, None, False),
    ],
)
def test_a_reported_name_stands_for_a_file(reported, path, same):
    assert printerfiles.isSameFile(reported, path) is same


def failure(cause):
    error = RuntimeError("There was an error downloading file")
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    "error, refused",
    [
        (failure(ftplib.error_perm("550 ")), True),
        (failure(failure(ftplib.error_perm("550 no such file"))), True),
        (failure(ftplib.error_perm("530 not logged in")), False),
        (failure(ftplib.error_temp("425 no connection")), False),
        (failure(TimeoutError()), False),
        (failure(None), False),
    ],
)
def test_only_a_missing_file_is_a_refusal(error, refused):
    assert printerfiles.isRefused(error) is refused


def connection(**dates):
    files = [
        SimpleNamespace(path=path.replace("__", "/") + ".gcode.3mf", date=date)
        for path, date in dates.items()
    ]
    return SimpleNamespace(get_printer_files=lambda: files)


def test_the_newest_file_of_that_name_is_found():
    printer = connection(a__box=100, b__box=300, c__box=200, d__box=None, d__lid=900)

    assert printerfiles.find(printer, "box.gcode.3mf") == "b/box.gcode.3mf"
    assert (
        printerfiles.find(printer, "box.gcode.3mf", {"b/box.gcode.3mf"})
        == "c/box.gcode.3mf"
    )
    # The folder it was in says nothing about where it went.
    assert printerfiles.find(printer, "gone/box.gcode.3mf") == "b/box.gcode.3mf"
    assert printerfiles.find(printer, "/internal/box.gcode.3mf") is None
    assert printerfiles.find(printer, "other.gcode.3mf") is None


def test_a_file_without_a_date_is_found():
    assert printerfiles.find(connection(a__box=None), "box.gcode.3mf") is not None


def test_no_listing_finds_nothing():
    def broken():
        raise OSError("gone")

    for files in (broken, lambda: None, list):
        printer = SimpleNamespace(get_printer_files=files)
        assert printerfiles.find(printer, "box.gcode.3mf") is None
