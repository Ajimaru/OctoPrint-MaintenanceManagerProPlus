"""Tests for the task history export files."""

import csv
import io
from datetime import datetime

import pytest

from octoprint_MaintenanceManagerProPlus.utils.logexport import (
    DEFAULT_TEXTS,
    ExportValidationError,
    buildCsv,
    buildPdf,
    buildXlsx,
    exportRows,
    partsText,
    safeText,
    swapText,
    validateExport,
)

ENTRY = {
    "doneAt": datetime(2026, 12, 9, 14, 30),
    "taskName": "Nozzle",
    "recurring": True,
    "counter": "heater:tool0",
    "counterUsed": 5400.0,
    "secondsUsed": 3 * 86400 + 43200,
    "parts": [
        {"name": "Nozzle 0.4", "quantity": 2.0, "ref": "E3D-V6"},
        {"name": "Wiper", "quantity": 1.0, "ref": ""},
    ],
    "partSwap": {
        "out": {"id": 1, "name": "Nozzle"},
        "in": {"id": 2, "name": "Nozzle"},
    },
    "user": "alice",
    "note": "brass worn\n",
}
COUNTERS = {"heater:tool0": {"label": "Hotend heater", "unit": "h", "factor": 3600.0}}


def test_a_row_holds_the_entry_in_the_given_units():
    headers, rows = exportRows([ENTRY], COUNTERS, DEFAULT_TEXTS)

    assert headers == [
        "Date",
        "Task",
        "One-time",
        "Counter",
        "Used",
        "Unit",
        "Days",
        "Parts",
        "Part swap",
        "Done by",
        "Note",
    ]
    assert rows == [
        [
            datetime(2026, 12, 9, 14, 30),
            "Nozzle",
            "no",
            "Hotend heater",
            1.5,
            "h",
            3.5,
            "2 × Nozzle 0.4 (E3D-V6); Wiper",
            "#1 Nozzle → #2 Nozzle",
            "alice",
            "brass worn",
        ]
    ]


def test_a_row_without_counter_or_known_label_still_reads():
    plain = {"doneAt": None, "taskName": "Clean", "recurring": False}
    unknown = {**ENTRY, "counter": "fan:gone", "counterUsed": 60.0}

    _, rows = exportRows([plain, unknown], {}, DEFAULT_TEXTS)

    assert rows[0] == [None, "Clean", "yes", "", None, "", None, "", "", "", ""]
    assert rows[1][3:6] == ["fan:gone", 60.0, ""]


def test_parts_and_swaps_skip_broken_items():
    assert partsText([{"quantity": 1}, "x", {"name": "PTFE", "quantity": 0.25}]) == (
        "0.25 × PTFE"
    )
    assert partsText(None) == ""
    assert swapText({"out": {"id": 1}}) == ""
    assert swapText(None) == ""


@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"])
def test_text_that_looks_like_a_formula_is_neutralised(value):
    assert safeText(value) == "'" + value


def test_plain_text_and_numbers_stay():
    assert safeText("Nozzle") == "Nozzle"
    assert safeText(-1.5) == -1.5


def test_the_csv_is_utf8_with_a_bom_and_no_formulas():
    entry = {**ENTRY, "note": '=HYPERLINK("http://x")', "taskName": 'Düse, "0.4"'}
    headers, rows = exportRows([entry], COUNTERS, DEFAULT_TEXTS)

    text = buildCsv(headers, rows)

    assert text.startswith("\ufeff")
    parsed = list(csv.reader(io.StringIO(text[1:])))
    assert parsed[1][0] == "2026-12-09 14:30"
    assert parsed[1][1] == 'Düse, "0.4"'
    assert parsed[1][4] == "1.5"
    assert parsed[1][10] == '\'=HYPERLINK("http://x")'


def test_the_xlsx_keeps_types_and_stores_formulas_as_text():
    from openpyxl import load_workbook

    entry = {**ENTRY, "note": "=1+1"}
    headers, rows = exportRows([entry], COUNTERS, DEFAULT_TEXTS)

    sheet = load_workbook(
        io.BytesIO(buildXlsx(headers, rows, "=title", "sub: x/y"))
    ).active

    assert sheet["A1"].value == "=title" and sheet["A1"].data_type == "s"
    assert [cell.value for cell in sheet[4]][:2] == ["Date", "Task"]
    assert sheet["A5"].value == datetime(2026, 12, 9, 14, 30)
    assert sheet["E5"].value == 1.5
    assert sheet["K5"].value == "=1+1" and sheet["K5"].data_type == "s"
    assert sheet.auto_filter.ref == "A4:K5"


def test_the_xlsx_sheet_name_is_valid():
    from openpyxl import load_workbook

    workbook = load_workbook(
        io.BytesIO(buildXlsx(["A"], [], "Wartung: [K9] / " + "x" * 40, ""))
    )

    title = workbook.active.title
    assert len(title) <= 31
    assert not set(title) & set("[]:*?/\\")


def test_the_pdf_takes_markup_and_many_rows():
    entry = {**ENTRY, "note": "<b>bold & <i>broken\nline", "taskName": "a < b"}
    headers, rows = exportRows([entry] * 120, COUNTERS, DEFAULT_TEXTS)

    pdf = buildPdf(headers, rows, "History <K9>", "K9 & U1")

    assert pdf.startswith(b"%PDF")
    assert pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 2


def test_an_empty_pdf_and_xlsx_still_build():
    headers, rows = exportRows([], {}, DEFAULT_TEXTS)

    assert buildPdf(headers, rows, "t", "").startswith(b"%PDF")
    assert buildXlsx(headers, rows, "t", "")[:2] == b"PK"


def test_an_export_request_keeps_known_texts_and_counters():
    fmt, texts, counters = validateExport(
        {
            "format": "xlsx",
            "texts": {"task": "Aufgabe", "unknown": "ignored"},
            "counters": {
                "printTime": {"label": "Print time", "unit": "h", "factor": 3600}
            },
        }
    )

    assert fmt == "xlsx"
    assert texts["task"] == "Aufgabe" and texts["date"] == "Date"
    assert "unknown" not in texts
    assert counters == {
        "printTime": {"label": "Print time", "unit": "h", "factor": 3600.0}
    }


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"format": "txt"},
        {"format": "csv", "texts": []},
        {"format": "csv", "texts": {"task": "x" * 201}},
        {"format": "csv", "counters": {"a": {"factor": -1}}},
        {"format": "csv", "counters": {"a": {"factor": True}}},
        {"format": "csv", "counters": {"a": {"factor": float("inf")}}},
        {"format": "csv", "counters": {"a": {"label": 3}}},
        {"format": "csv", "counters": {str(n): {} for n in range(1001)}},
    ],
)
def test_a_bad_export_request_is_refused(data):
    with pytest.raises(ExportValidationError):
        validateExport(data)
