import csv
import io
from datetime import datetime

import pytest

from octoprint_MaintenanceManagerProPlus.utils import csvdata
from octoprint_MaintenanceManagerProPlus.utils.csvdata import (
    CsvImportError,
    References,
    counterFactor,
    parseCsv,
    protectText,
    unprotectText,
    writeCsv,
)

NOW = datetime(2026, 12, 27, 12, 0, 0).timestamp()
AVAILABLE = ["printTime", "axisX", "prints", "heater:bed", "part:5:extrusion", "filter:2"]
PLACES = ["printer", "tool0", "bed", "axisX"]
REFS = References(
    parts=[(5, "Nozzle 0.4"), (6, "Belt"), (7, "Belt")],
    filters=[(2, "HEPA: fine"), (3, "Carbon")],
    guides=[(1, "Oil the rods"), (4, "Clean | dry")],
    deletedParts=[(3, "Old belt"), (4, "Nozzle 0.4")],
    deletedFilters=[(1, "Prefilter")],
)


def at(*parts):
    return datetime(*parts).timestamp()


def task(**fields):
    return {
        "name": "Clean the nozzle",
        "counter": "printTime",
        "interval": 360000.0,
        "used": 4500.0,
        "intervalDays": 30,
        "lastDone": at(2026, 12, 1, 18, 30, 5),
        "durationMinutes": 15,
        "recurring": True,
        "alerts": False,
        "completed": None,
        "parts": [{"name": "Wiper", "quantity": 2.0, "ref": "W-1"}],
        "guides": [1],
        "notes": 'Warm it up,\nthen "wipe"',
        **fields,
    }


def part(**fields):
    return {
        "name": "Nozzle 0.6",
        "ref": "https://shop.example/n?a=1;b=2",
        "status": "installed",
        "place": "tool0",
        "installedAt": at(2026, 11, 2, 8, 0, 0),
        "quantity": 1,
        "vendor": "Shop",
        "purchasedAt": at(2026, 10, 1),
        "price": 12.5,
        "lifetime": 5000000.0,
        "lifetimeMetric": "extrusion",
        "bedTypes": [],
        "guides": [4],
        "notes": "hardened",
        **fields,
    }


def entry(**fields):
    return {
        "doneAt": at(2026, 12, 1, 18, 30, 5),
        "taskName": "Clean the nozzle",
        "recurring": True,
        "counter": "axisX",
        "counterUsed": 1234567.0,
        "secondsUsed": 129600.0,
        "parts": [{"name": "Wiper", "quantity": 1.0, "ref": ""}],
        "partSwap": {
            "place": "tool0",
            "out": {"id": 5, "name": "Nozzle 0.4"},
            "in": {"id": 3, "name": "Old belt"},
            "outTo": "retired",
        },
        "user": "admin",
        "note": "done",
        **fields,
    }


def check(kind, refs=REFS):
    return csvdata.checker(kind, refs, AVAILABLE, PLACES, NOW)


def read(kind, text, refs=REFS):
    return parseCsv(kind, io.StringIO(text, newline=""), refs, check(kind, refs))


def roundTrip(kind, *records, refs=REFS):
    return read(kind, writeCsv(kind, records, refs), refs).records


def line(*cells):
    return ",".join('"%s"' % cell for cell in cells) + "\n"


def errorsOf(kind, text):
    with pytest.raises(CsvImportError) as error:
        read(kind, text)
    return error.value.messages


# ~~ format


def test_the_columns_of_each_kind():
    labels = {
        kind: [column["label"] for column in columns]
        for kind, columns in csvdata.columnLists().items()
    }
    assert labels == {
        "tasks": [
            "Task Name",
            "Counter",
            "Interval",
            "Used",
            "Interval [days]",
            "Last Done",
            "Duration [min]",
            "Recurring",
            "Alerts",
            "Completed",
            "Parts",
            "Guides",
            "Note",
        ],
        "parts": [
            "Part Name",
            "Part Number",
            "Status",
            "Place",
            "Installed Since",
            "Quantity",
            "Vendor",
            "Purchased On",
            "Price",
            "Lifetime",
            "Lifetime Counter",
            "Plate Types",
            "Guides",
            "Note",
        ],
        "history": [
            "Date",
            "Task",
            "One-time",
            "Counter",
            "Used",
            "Days",
            "Parts",
            "Part Swap",
            "Done By",
            "Note",
        ],
    }
    mandatory = {
        kind: [column["label"] for column in columns if column["mandatory"]]
        for kind, columns in csvdata.columnLists().items()
    }
    assert mandatory == {
        "tasks": ["Task Name"],
        "parts": ["Part Name"],
        "history": ["Date", "Task"],
    }
    for columns in csvdata.columnLists().values():
        for column in columns:
            assert set(column) == {"label", "mandatory", "description"}
            assert isinstance(column["description"], str)


@pytest.mark.parametrize("kind", csvdata.KINDS)
def test_the_header_is_the_column_list(kind):
    text = writeCsv(kind, [], REFS)

    assert next(csv.reader([text])) == [
        column["label"] for column in csvdata.columnList(kind)
    ]
    assert text.startswith('"') and text.endswith('"\n') and "\r" not in text


def test_a_task_is_written_in_readable_units():
    row = list(csv.reader(io.StringIO(writeCsv("tasks", [task()], REFS))))[1]

    assert row == [
        "Clean the nozzle",
        "printTime",
        "100",
        "1.25",
        "30",
        "2026-12-01 18:30:05",
        "15",
        "yes",
        "no",
        "",
        "2 x Wiper | W-1",
        "Oil the rods",
        'Warm it up,\nthen "wipe"',
    ]


def test_a_part_is_written_in_readable_units():
    row = list(csv.reader(io.StringIO(writeCsv("parts", [part()], REFS))))[1]

    assert row == [
        "Nozzle 0.6",
        "https://shop.example/n?a=1;b=2",
        "installed",
        "tool0",
        "2026-11-02 08:00:00",
        "1",
        "Shop",
        "2026-10-01",
        "12.5",
        "5000",
        "extrusion",
        "",
        "Clean | dry",
        "hardened",
    ]


def test_a_history_entry_is_written_in_readable_units():
    row = list(csv.reader(io.StringIO(writeCsv("history", [entry()], REFS))))[1]

    assert row == [
        "2026-12-01 18:30:05",
        "Clean the nozzle",
        "no",
        "axisX",
        "1234.567",
        "1.5",
        "Wiper",
        "tool0 | Nozzle 0.4 | Old belt | retired",
        "admin",
        "done",
    ]


@pytest.mark.parametrize(
    ("counter", "factor"),
    [
        ("printTime", 3600),
        ("printTime:tool1", 3600),
        ("powerOnTime", 3600),
        ("heater:bed", 3600),
        ("fan:part", 3600),
        ("filter:2", 3600),
        ("part:5:heaterTime", 3600),
        ("part:5:fanTime", 3600),
        ("axisX", 1000),
        ("extrusion", 1000),
        ("extrusion:tool1", 1000),
        ("motor:a", 1000),
        ("part:5:extrusion", 1000),
        ("part:5:travel", 1000),
        ("prints", 1),
        ("prints:tool1", 1),
        ("filamentChanges", 1),
        ("toolChanges:tool0", 1),
        ("part:5:prints", 1),
    ],
)
def test_the_unit_of_a_counter(counter, factor):
    assert counterFactor(counter) == factor


# ~~ round trip


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"counter": None, "interval": None, "used": None},
        {"intervalDays": None, "durationMinutes": None, "lastDone": None},
        {"counter": "prints", "interval": 50.0, "used": 0.0},
        {"counter": "axisX", "interval": 1234567.891, "used": 0.001},
        {"used": 1234.56},
        {"recurring": False, "completed": at(2026, 12, 2, 1, 2, 3), "used": None},
        {"counter": "part:5:extrusion"},
        {"counter": "filter:2"},
        {"guides": [4, 1], "parts": [], "notes": ""},
        {"notes": "ünïcode, commas; and\r\nbreaks | pipes \\ 'quotes'"},
    ],
)
def test_a_task_survives_a_round_trip(fields):
    assert roundTrip("tasks", task(**fields)) == [task(**fields)]


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"status": "stock", "place": None, "installedAt": None, "quantity": 12},
        {"status": "retired", "place": None, "installedAt": None},
        {"installedAt": None},
        {"lifetime": None, "lifetimeMetric": None, "price": None, "purchasedAt": None},
        {"lifetime": 200.0, "lifetimeMetric": "prints", "price": 0.0},
        {"bedTypes": ["Textured PEI", "Cool; dry"], "place": "bed", "guides": []},
        {"ref": "", "vendor": "", "notes": ""},
    ],
)
def test_a_part_survives_a_round_trip(fields):
    assert roundTrip("parts", part(**fields)) == [part(**fields)]


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"counter": None, "counterUsed": None, "secondsUsed": None, "partSwap": None},
        {"recurring": False, "user": None, "note": "", "parts": []},
        {"counter": "part:5:extrusion"},
        # A counter this printer no longer has stays part of the history.
        {"counter": "motor:gone"},
        {"counter": "filter:1"},
        {"counter": "part:3:travel", "counterUsed": 5.0},
    ],
)
def test_a_history_entry_survives_a_round_trip(fields):
    assert roundTrip("history", entry(**fields)) == [entry(**fields)]


@pytest.mark.parametrize(
    "name",
    ["=1+1", "+49", "-", "-5", "@home", "'=x", "''-", "'quoted", "a;b|c\\d", "\\;", "x"],
)
def test_free_text_survives_whatever_it_starts_with(name):
    parts = [{"name": name, "quantity": 1.0, "ref": name}]
    record = task(name=name, notes=name, parts=parts)

    text = writeCsv("tasks", [record], REFS)

    assert roundTrip("tasks", record) == [record]
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        assert not any(cell.startswith(("=", "+", "-", "@")) for cell in row)


@pytest.mark.parametrize(
    "parts",
    [
        [{"name": "2 x Screw", "quantity": 1.0, "ref": ""}],
        [{"name": "2 x Screw", "quantity": 0.5, "ref": "a|b;c"}],
        [
            {"name": "A", "quantity": 1.0, "ref": ""},
            {"name": "B", "quantity": 10000.0, "ref": "https://x.example/?a;b"},
        ],
    ],
)
def test_a_parts_list_survives_a_round_trip(parts):
    assert roundTrip("tasks", task(parts=parts))[0]["parts"] == parts


def test_protection_is_removed_exactly_once():
    for text in ("=a", "'=a", "''=a", "plain", "'plain", "", "\tx"):
        assert unprotectText(protectText(text)) == text
    assert protectText("=a") == "'=a"
    assert protectText("'plain") == "'plain"


# ~~ names instead of ids


def test_parts_and_filters_are_named():
    assert REFS.counterText("part:5:extrusion") == "part:Nozzle 0.4:extrusion"
    assert REFS.counterText("filter:2") == "filter:HEPA: fine"
    # Several parts of one name are told apart by their number.
    assert REFS.counterText("part:6:travel") == "part:Belt #6:travel"
    assert REFS.counterText("part:4:travel") == "part:Nozzle 0.4 #4:travel"
    assert REFS.counterText("part:3:travel") == "part:Old belt:travel"
    assert REFS.counterText("heater:bed") == "heater:bed"

    for key in ("part:5:extrusion", "filter:2", "part:6:travel", "part:4:travel"):
        assert REFS.counterKey(REFS.counterText(key)) == key


@pytest.mark.parametrize(
    ("counter", "message"),
    [
        ("part:Gone:travel", "there is no part 'Gone'"),
        ("part:Belt:travel", "there are several parts 'Belt'"),
        ("part:Belt #5:travel", "there is no part 'Belt #5'"),
        ("part:Nozzle 0.4:weight", "'part:Nozzle 0.4:weight' is no counter"),
        ("part:Nozzle 0.4", "'part:Nozzle 0.4' is no counter"),
        ("filter:Gone", "there is no air filter 'Gone'"),
        ("axisQ", "'axisQ' is no counter"),
        ("heater:", "'heater:' is no counter"),
        ("motor:x", "'motor:x' is not counted on this printer"),
    ],
)
def test_an_unknown_counter_is_a_row_error(counter, message):
    text = line("Task Name", "Counter", "Interval") + line("A", counter, "5")

    (error,) = errorsOf("tasks", text)

    assert error.startswith("[2] Counter: " + message)


def test_an_unknown_guide_is_left_out_with_a_warning():
    text = line("Task Name", "Interval [days]", "Guides") + line(
        "A", "5", "Oil the rods; Gone"
    )

    result = read("tasks", text)

    assert result.records[0]["guides"] == [1]
    assert result.warnings == ["[2] Guides: there is no guide 'Gone', it is left out"]


def test_a_swapped_part_that_is_gone_keeps_its_name():
    text = line("Date", "Task", "Part Swap") + line(
        "2026-01-02", "A", "bed | Belt #6 | Gone #99 | stock"
    )

    assert read("history", text).records[0]["partSwap"] == {
        "place": "bed",
        "out": {"id": 6, "name": "Belt"},
        "in": {"id": None, "name": "Gone"},
        "outTo": "stock",
    }


# ~~ reading


def test_only_the_mandatory_column_and_a_rule_are_needed():
    result = read("tasks", "Task Name,Interval [days]\nOil,7\n")

    assert result.records == [
        task(
            name="Oil",
            counter=None,
            interval=None,
            used=None,
            intervalDays=7,
            lastDone=None,
            durationMinutes=None,
            alerts=True,
            parts=[],
            guides=[],
            notes="",
        )
    ]
    assert result.warnings == []


def test_a_part_without_a_status_goes_by_its_place():
    text = "Part Name,Place\nA,bed\nB,\nC,-\n"

    assert [
        (record["status"], record["place"]) for record in read("parts", text).records
    ] == [("installed", "bed"), ("stock", None), ("stock", None)]


def test_order_case_and_unknown_columns_do_not_matter():
    text = "Colour, interval [DAYS] ,Task Name,\nred,7,Oil,\n"

    assert read("tasks", text).records[0]["intervalDays"] == 7


def test_empty_lines_are_skipped_and_lines_counted_as_an_editor_does():
    text = (
        '\n"Task Name","Interval [days]","Note"\n\n,,\n"A","7","two\nlines"\n'
        '"B","x",""\n"","7",""\n'
    )

    assert errorsOf("tasks", text) == [
        "[7] Interval [days]: 'x' is not a number",
        "[8] Task Name: a value is needed",
    ]


def test_missing_cells_are_empty_and_surplus_ones_an_error():
    text = "Task Name,Interval [days],Note\nA,7\nB,7,,,\nC,7,n,more\n"

    assert errorsOf("tasks", text) == ["[4] more cells than the header has columns"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "The file is empty."),
        ("a,b\n1,2\n", "No known column was found."),
        ("Task Name;Interval [days]\nA;7\n", "separate the columns with commas"),
        ("Task Name,task name\nA,B\n", "The column 'Task Name' appears more than once."),
        ("Counter,Interval\nprints,5\n", "The mandatory column 'Task Name' is missing."),
        ("Task Name,Interval [days]\n", "The file has no rows to import."),
        ('Task Name,Note\n"A,b\n', "The file is no valid CSV from line 2 on."),
        ('Task Name,Note\n"A"b,c\n', "The file is no valid CSV from line 2 on."),
    ],
)
def test_a_file_that_is_no_export(text, message):
    (error,) = errorsOf("tasks", text)

    assert message in error


def test_a_file_that_is_not_utf8(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("Task Name,Interval [days]\nÖl,7\n".encode("latin-1"))

    with pytest.raises(CsvImportError) as error:
        csvdata.readCsvFile("tasks", str(path), REFS, check("tasks"))

    assert error.value.messages == [
        "The file is not UTF-8 encoded. Save it as CSV UTF-8 and try again."
    ]


def test_a_file_with_a_byte_order_mark(tmp_path):
    path = tmp_path / "a.csv"
    path.write_bytes("\ufeffTask Name,Interval [days]\r\nÖl,7\r\n".encode())

    result = csvdata.readCsvFile("tasks", str(path), REFS, check("tasks"))

    assert result.records[0]["name"] == "Öl"


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("Interval", "1,5", "not a number (use a point as decimal separator)"),
        ("Interval", "nan", "'nan' is not a number"),
        ("Interval", "inf", "'inf' is not a number"),
        ("Interval", "1_000", "'1_000' is not a number"),
        ("Interval", "1e999", "'1e999' is not a number"),
        ("Interval", "1e300", "'1e300' is too large"),
        ("Duration [min]", "9999999999", "'9999999999' is too large"),
        ("Interval", "0", "The counter interval must be a number above zero"),
        ("Interval", "", "Interval: a value is needed with a counter"),
        ("Used", "-1", "Used: must not be below zero"),
        ("Interval [days]", "2.5", "'2.5' is not a whole number"),
        ("Interval [days]", "0", "The interval in days must be a whole number"),
        ("Duration [min]", "0", "The duration must be a whole number of minutes"),
        ("Last Done", "yesterday", "'yesterday' is not a date like 2026-01-31 14:30:00"),
        ("Last Done", "2026-02-30", "'2026-02-30' is not a date"),
        ("Last Done", "0001-01-01", "Last Done"),
        ("Last Done", "2027-06-01", "The last done date lies in the future"),
        ("Recurring", "maybe", "'maybe' is neither yes nor no"),
        ("Completed", "2026-12-01", "Completed: only for a task that is not recurring"),
        ("Parts", "0 x Oil", "The quantity of part 1 must be a number above zero"),
        ("Parts", "a | b | c", "'a | b | c' is not a part like"),
        ("Task Name", "x" * 101, "The name is longer than 100 characters"),
        ("Note", "x" * 2001, "The notes are longer than 2000 characters"),
    ],
)
def test_a_task_value_that_does_not_fit(column, value, message):
    row = {"Task Name": "A", "Counter": "prints", "Interval": "5", column: value}
    text = line(*row) + line(*row.values())

    (error,) = errorsOf("tasks", text)

    assert error.startswith("[2] ")
    assert message in error


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"Interval": "5"}, "Counter: a value is needed with an interval"),
        ({"Used": "5", "Interval [days]": "5"}, "Used: only with a counter"),
        ({}, "A task needs a counter interval, an interval in days or both"),
    ],
)
def test_a_task_without_a_rule(row, message):
    row = {"Task Name": "A", **row}

    assert errorsOf("tasks", line(*row) + line(*row.values())) == ["[2] " + message]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"Status": "lost"}, "Status: 'lost' is not one of stock, installed, retired"),
        ({"Status": "installed"}, "Place: a value is needed for an installed part"),
        ({"Status": "stock", "Place": "bed"}, "Place: only for an installed part"),
        ({"Place": "tool9"}, "Unknown place: tool9"),
        (
            {"Installed Since": "2026-01-01"},
            "Only an installed part takes an installation date",
        ),
        ({"Quantity": "0"}, "The quantity must be a whole number from 1 to 999"),
        (
            {"Quantity": "2", "Place": "bed"},
            "Only a part never installed takes a quantity above 1",
        ),
        ({"Quantity": "2", "Plate Types": "PEI"}, "A build plate takes no quantity"),
        ({"Price": "-1"}, "The price must be a number from 0 to 1000000"),
        ({"Lifetime": "5"}, "The expected life needs a counter"),
        ({"Lifetime Counter": "travel"}, "Lifetime: a value is needed with a counter"),
        (
            {"Lifetime": "5", "Lifetime Counter": "weight"},
            "Lifetime Counter: 'weight' is not one of printTime,",
        ),
        ({"Purchased On": "2030-01-01"}, "The purchase date lies in the future"),
    ],
)
def test_a_part_value_that_does_not_fit(row, message):
    row = {"Part Name": "A", **row}

    (error,) = errorsOf("parts", line(*row) + line(*row.values()))

    assert error.startswith("[2] " + message)


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ({"Date": ""}, "Date: a value is needed"),
        ({"Date": "2030-01-01"}, "The done date lies in the future"),
        ({"Task": "x" * 101}, "The task name is longer than 100 characters"),
        ({"Used": "5"}, "Used: only with a counter"),
        ({"Used": "-5", "Counter": "prints"}, "Used: must not be below zero"),
        ({"Days": "-5"}, "Days: must not be below zero"),
        ({"Done By": "x" * 256}, "Done By: longer than 255 characters"),
        ({"Part Swap": "a | b"}, "Part Swap: 'a | b' is not a swap like"),
        ({"Part Swap": "bed | a | b | sold"}, "Part Swap: 'bed | a | b | sold' is not"),
        ({"Part Swap": "bed |  | b | stock"}, "Part Swap: 'bed |  | b | stock' is not"),
    ],
)
def test_a_history_value_that_does_not_fit(row, message):
    row = {"Date": "2026-01-01", "Task": "A", **row}

    (error,) = errorsOf("history", line(*row) + line(*row.values()))

    assert error.startswith("[2] " + message)


def test_every_error_of_every_row_is_told():
    text = "Task Name,Interval [days],Recurring\n,x,maybe\nA,2.5,yes\n"

    assert errorsOf("tasks", text) == [
        "[2] Task Name: a value is needed",
        "[2] Interval [days]: 'x' is not a number",
        "[2] Recurring: 'maybe' is neither yes nor no",
        "[3] Interval [days]: '2.5' is not a whole number",
    ]


def test_the_list_of_errors_is_capped():
    text = "Task Name,Interval [days]\n" + "A,x\n" * 60

    messages = errorsOf("tasks", text)

    assert len(messages) == 51
    assert messages[49].startswith("[51] ")
    assert messages[50] == "... and 10 more"


def test_a_long_value_is_not_repeated_whole():
    text = line("Task Name", "Interval [days]") + line("A", "x" * 5000)

    assert len(errorsOf("tasks", text)[0]) < 200


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-01-31 14:30:05", at(2026, 1, 31, 14, 30, 5)),
        ("2026-01-31T14:30:05", at(2026, 1, 31, 14, 30, 5)),
        ("2026-01-31 14:30", at(2026, 1, 31, 14, 30)),
        ("2026-01-31", at(2026, 1, 31)),
        ("31.01.2026 14:30", at(2026, 1, 31, 14, 30)),
        ("2026-01-31T14:30:05Z", 1769869805.0),
        ("2026-01-31T14:30:05+01:00", 1769866205.0),
    ],
)
def test_the_dates_that_are_read(value, expected):
    text = line("Task Name", "Interval [days]", "Last Done") + line("A", "7.0", value)

    assert read("tasks", text).records[0]["lastDone"] == expected


def test_only_the_day_of_a_purchase_counts():
    text = line("Part Name", "Purchased On") + line("A", "2026-01-31 14:30:05")

    assert read("parts", text).records[0]["purchasedAt"] == at(2026, 1, 31)


# ~~ example


@pytest.mark.parametrize("kind", csvdata.KINDS)
def test_the_example_fills_every_column_and_is_read_again(kind):
    text = csvdata.exampleCsv(kind)
    rows = list(csv.reader(io.StringIO(text)))

    assert rows[0] == [column["label"] for column in csvdata.columnList(kind)]
    for index, label in enumerate(rows[0]):
        assert any(row[index] for row in rows[1:]), label

    records, refs = csvdata.exampleRecords(kind)
    places = ["printer", "tool0", "bed"]
    counters = ["printTime", "powerOnTime", "prints"]
    # It can be tried on any printer, where its guides are missing.
    for known in (References(), refs):
        check = csvdata.checker(kind, known, counters, places, NOW)
        result = parseCsv(kind, io.StringIO(text, newline=""), known, check)
    assert result.records == records
    assert result.warnings == []
