"""Tasks, parts and history as CSV files that can be imported again.

Other than the history report (utils/logexport.py) these files have fixed English
columns. Times are hours, distances metres; tracked parts, air filters and guides go by
their name, since every database numbers them anew.
"""

import csv
import io
import math
import re
from collections import namedtuple
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.utils.parts import EXTRUSION as EXTRUSION_METRIC
from octoprint_MaintenanceManagerProPlus.utils.parts import (
    FAN_TIME,
    FILAMENT_CHANGES_METRIC,
    HEATER_TIME,
    INSTALLED,
    METRICS,
    OUT_STATES,
    PRINT_TIME,
    PRINTS_METRIC,
    RETIRED,
    STATUSES,
    STOCK,
    TOOL_CHANGES,
    PartValidationError,
    parsePartKey,
    partKey,
    quantityErrors,
    validatePart,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    FAN_PREFIX,
    FILAMENT_CHANGES,
    FILTER_PREFIX,
    FIXED_COUNTERS,
    HEATER_PREFIX,
    MOTOR_PREFIX,
    NAME_MAX_LENGTH,
    PART_PREFIX,
    POWER_ON,
    TOOL_CHANGES_PREFIX,
    TaskValidationError,
    extrusionIndex,
    filterId,
    filterKey,
    toolChangesIndex,
    validateDone,
    validateTask,
    wholePrinterKey,
)

TASKS = "tasks"
PARTS = "parts"
HISTORY = "history"
KINDS = (TASKS, PARTS, HISTORY)

DATE_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DATE_FORMAT = "%Y-%m-%d"
# Also read: what spreadsheets and other programs make of a date.
READABLE_DATE_FORMATS = (
    DATE_TIME_FORMAT,
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    DATE_FORMAT,
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S%z",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
)
SECONDS_PER_HOUR = 3600
MM_PER_METRE = 1000
SECONDS_PER_DAY = 86400
MAX_REPORTED_ERRORS = 50
# Characters of a message and of a value it repeats.
MESSAGE_MAX_LENGTH = 300
SHOWN_MAX_LENGTH = 60
COUNTER_MAX_LENGTH = 255
USER_MAX_LENGTH = 255
PLACE_MAX_LENGTH = 100
# Beyond these the database refuses a value or keeps it inexactly.
WHOLE_MAX = 2147483647
NUMBER_MAX = 1e12

# A spreadsheet reads such a cell as a formula; the apostrophes in front keep a value
# that starts with one itself apart from a protected one.
_FORMULA = re.compile(r"'*[=+\-@\t\r]")
_PROTECTED = re.compile(r"'+[=+\-@\t\r]")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", re.ASCII)
_QUANTITY = re.compile(r"(\d[\d.,]*)\s*[x×]\s+", re.ASCII)
_NUMBERED = re.compile(r"(.*\S) #(\d{1,18})", re.ASCII | re.DOTALL)
_SEPARATORS = re.compile(r"\\[\\;|]|[;|]")

Column = namedtuple("Column", "label field mandatory description codec")
Result = namedtuple("Result", "records warnings")


def N_(text):
    """Mark a text for the translation catalog; the template translates it."""
    return text


class CsvImportError(ValueError):
    """The file cannot be imported; messages lists every problem, up to a limit."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = capped(messages)


def capped(messages):
    """The first messages of a list, and how many more there are."""
    surplus = len(messages) - MAX_REPORTED_ERRORS
    if surplus <= 0:
        return list(messages)
    return messages[:MAX_REPORTED_ERRORS] + ["... and {} more".format(surplus)]


# ~~ names instead of ids


class _Names:
    """The names of one kind of rows, live ones before deleted ones."""

    def __init__(self, label, live, deleted=()):
        self.label = label
        self.byId = {}
        self._pools = ({}, {})
        for pool, entries in zip(self._pools, (live, deleted)):
            for number, name in entries:
                self.byId[int(number)] = name
                pool.setdefault(name, []).append(int(number))

    def find(self, text):
        """The numbers a name can mean: one, several or none."""
        numbered = _NUMBERED.fullmatch(text)
        if numbered and self.byId.get(int(numbered.group(2))) == numbered.group(1):
            return [int(numbered.group(2))]
        for pool in self._pools:
            if text in pool:
                return pool[text]
        return []

    def text(self, number, name=None):
        """A name that leads back to the number, which is added where needed."""
        name = self.byId.get(number) if name is None else name
        if name is not None and self.find(name) == [number]:
            return name
        return "{} #{}".format(name or "", number).strip()

    def number(self, text):
        """The number a name stands for; ValueError if that is not clear."""
        found = self.find(text)
        if len(found) == 1:
            return found[0]
        if found:
            raise ValueError(
                "there are several {}s {}; add the number, like '{} #{}'".format(
                    self.label, _shown(text), _shorten(text), found[0]
                )
            )
        raise ValueError("there is no {} {}".format(self.label, _shown(text)))


class References:
    """The parts, air filters and guides a file names; (id, name) pairs."""

    def __init__(
        self, parts=(), filters=(), guides=(), deletedParts=(), deletedFilters=()
    ):
        self.parts = _Names("part", parts, deletedParts)
        self.filters = _Names("air filter", filters, deletedFilters)
        self.guides = _Names("guide", guides)

    def counterText(self, counter):
        """A counter key with the name of its part or air filter."""
        parsed = parsePartKey(counter)
        if parsed is not None:
            return "{}{}:{}".format(PART_PREFIX, self.parts.text(parsed[0]), parsed[1])
        airFilter = filterId(counter)
        if airFilter is not None:
            return FILTER_PREFIX + self.filters.text(int(airFilter))
        return counter or ""

    def counterKey(self, text):
        """The counter key of counterText(); ValueError if there is none."""
        if text.startswith(PART_PREFIX):
            name, _, metric = text[len(PART_PREFIX) :].rpartition(":")
            if name.strip() and metric in METRICS:
                return partKey(self.parts.number(name.strip()), metric)
        elif text.startswith(FILTER_PREFIX):
            name = text[len(FILTER_PREFIX) :].strip()
            if name:
                return filterKey(self.filters.number(name))
        elif _isCounter(text):
            return text
        raise ValueError("{} is no counter".format(_shown(text)))


def _isCounter(text):
    if len(text) > COUNTER_MAX_LENGTH:
        return False
    return (
        text in FIXED_COUNTERS
        or text == FILAMENT_CHANGES
        or wholePrinterKey(text) != text
        or extrusionIndex(text) is not None
        or toolChangesIndex(text) is not None
        or any(
            text.startswith(prefix) and text != prefix
            for prefix in (HEATER_PREFIX, FAN_PREFIX, MOTOR_PREFIX)
        )
    )


def counterFactor(counter):
    """What one unit in the file is in the unit the counter is stored in: hours are kept
    as seconds, metres as millimetres, the rest is counted."""
    parsed = parsePartKey(counter)
    metric = parsed[1] if parsed is not None else wholePrinterKey(counter)
    if metric in (PRINT_TIME, POWER_ON, HEATER_TIME, FAN_TIME) or metric.startswith(
        (HEATER_PREFIX, FAN_PREFIX, FILTER_PREFIX)
    ):
        return SECONDS_PER_HOUR
    if metric in (
        PRINTS_METRIC,
        TOOL_CHANGES,
        FILAMENT_CHANGES_METRIC,
    ) or metric.startswith(TOOL_CHANGES_PREFIX):
        return 1
    return MM_PER_METRE


# ~~ cells


def protectText(text):
    """A text no spreadsheet takes for a formula."""
    return "'" + text if _FORMULA.match(text) else text


def unprotectText(text):
    """The text protectText() was given."""
    return text[1:] if _PROTECTED.match(text) else text


def _shorten(text):
    return text if len(text) <= SHOWN_MAX_LENGTH else text[:SHOWN_MAX_LENGTH] + "..."


def _shown(text):
    return "'{}'".format(_shorten(text))


def formatNumber(value):
    """A number with a decimal point and no more digits than needed."""
    return ("%.6f" % value).rstrip("0").rstrip(".")


def _parseNumber(text):
    number = float(text) if _NUMBER.fullmatch(text) else math.nan
    if abs(number) > NUMBER_MAX and math.isfinite(number):
        raise ValueError("{} is too large".format(_shown(text)))
    if math.isfinite(number):
        return number
    message = "{} is not a number".format(_shown(text))
    if "," in text:
        message += " (use a point as decimal separator)"
    raise ValueError(message)


def _parseAmount(text):
    number = _parseNumber(text)
    if number < 0:
        raise ValueError("must not be below zero")
    return number


def _parseWhole(text):
    number = _parseNumber(text)
    if number != int(number):
        raise ValueError("{} is not a whole number".format(_shown(text)))
    if abs(number) > WHOLE_MAX:
        raise ValueError("{} is too large".format(_shown(text)))
    return int(number)


def _parseFlag(text):
    if text.lower() in ("yes", "true", "1"):
        return True
    if text.lower() in ("no", "false", "0"):
        return False
    raise ValueError("{} is neither yes nor no".format(_shown(text)))


def _parseDate(text, example="2026-01-31 14:30:00"):
    for dateFormat in READABLE_DATE_FORMATS:
        try:
            moment = datetime.strptime(text, dateFormat)
            if moment.timestamp() > 0:
                return moment.astimezone() if moment.tzinfo else moment
        except (ValueError, OverflowError, OSError):
            continue
    raise ValueError("{} is not a date like {}".format(_shown(text), example))


def _parseDay(text):
    day = _parseDate(text, "2026-01-31")
    return datetime(day.year, day.month, day.day).timestamp()


def _split(text, separator):
    # At every separator without a backslash in front.
    parts = [""]
    end = 0
    for match in _SEPARATORS.finditer(text):
        if match.group() == separator:
            parts[-1] += text[end : match.start()]
            parts.append("")
            end = match.end()
    parts[-1] += text[end:]
    return [part.strip() for part in parts]


def _escape(text, separators):
    text = text.replace("\\", "\\\\")
    for separator in separators:
        text = text.replace(separator, "\\" + separator)
    return text


def _unescape(text):
    return _SEPARATORS.sub(lambda match: match.group()[-1], text)


def _items(text):
    return [item for item in _split(text, ";") if item]


def _formatParts(parts):
    texts = []
    for part in parts or []:
        name = part.get("name") or ""
        quantity = part.get("quantity", 1)
        text = _escape(name, ";|")
        if quantity != 1 or _QUANTITY.match(name):
            text = "{} x {}".format(formatNumber(quantity), text)
        if part.get("ref"):
            text += " | " + _escape(part["ref"], ";|")
        texts.append(text)
    return "; ".join(texts)


def _parseParts(text):
    parts = []
    for item in _items(text):
        fields = _split(item, "|")
        if len(fields) > 2:
            raise ValueError(
                "{} is not a part like '2 x Nozzle | part number'".format(_shown(item))
            )
        quantity = _QUANTITY.match(fields[0])
        parts.append(
            {
                "name": _unescape(fields[0][quantity.end() :] if quantity else fields[0]),
                "quantity": _parseNumber(quantity.group(1)) if quantity else 1.0,
                "ref": _unescape(fields[1]) if len(fields) > 1 else "",
            }
        )
    return parts


def _formatSwap(swap, refs):
    if not isinstance(swap, dict):
        return ""
    sides = [swap.get("out"), swap.get("in")]
    if not all(isinstance(side, dict) and side.get("name") for side in sides):
        return ""
    names = [
        side["name"]
        if side.get("id") is None
        else refs.parts.text(side["id"], side["name"])
        for side in sides
    ]
    cells = [swap.get("place") or "", *names, swap.get("outTo") or RETIRED]
    return " | ".join(_escape(cell, ";|") for cell in cells)


def _parseSwap(text, refs):
    cells = [_unescape(cell) for cell in _split(text, "|")]
    if (
        len(cells) != 4
        or cells[3] not in OUT_STATES
        or not all(0 < len(name) <= COUNTER_MAX_LENGTH for name in cells[1:3])
        or len(cells[0]) > PLACE_MAX_LENGTH
    ):
        raise ValueError(
            "{} is not a swap like 'tool0 | old part | new part | retired'".format(
                _shown(text)
            )
        )
    out, new = (_swapPart(name, refs) for name in cells[1:3])
    return {"place": cells[0] or None, "out": out, "in": new, "outTo": cells[3]}


def _swapPart(text, refs):
    # A part that is gone keeps its name only.
    found = refs.parts.find(text)
    numbered = _NUMBERED.fullmatch(text)
    if len(found) == 1:
        named = refs.parts.byId[found[0]]
        return {"id": found[0], "name": named}
    return {"id": None, "name": numbered.group(1) if numbered else text}


# How a value is written and read; reading raises ValueError. Both get the References.
Codec = namedtuple("Codec", "write read")
_TEXT = Codec(lambda value, refs: value, lambda text, refs: text)
_AMOUNT = Codec(
    lambda value, refs: formatNumber(value), lambda text, refs: _parseAmount(text)
)
_NUMBER_VALUE = Codec(
    lambda value, refs: formatNumber(value), lambda text, refs: _parseNumber(text)
)
_WHOLE = Codec(
    lambda value, refs: formatNumber(value), lambda text, refs: _parseWhole(text)
)
_FLAG = Codec(
    lambda value, refs: "yes" if value else "no", lambda text, refs: _parseFlag(text)
)
_ONE_TIME = Codec(
    lambda value, refs: "no" if value else "yes",
    lambda text, refs: not _parseFlag(text),
)
_DATE_TIME = Codec(
    lambda value, refs: datetime.fromtimestamp(int(value)).strftime(DATE_TIME_FORMAT),
    lambda text, refs: _parseDate(text).timestamp(),
)
_DAY = Codec(
    lambda value, refs: datetime.fromtimestamp(int(value)).strftime(DATE_FORMAT),
    lambda text, refs: _parseDay(text),
)
_DAYS = Codec(
    lambda value, refs: formatNumber(round(value) / SECONDS_PER_DAY),
    lambda text, refs: float(round(_parseAmount(text) * SECONDS_PER_DAY)),
)
_COUNTER = Codec(
    lambda value, refs: refs.counterText(value),
    lambda text, refs: refs.counterKey(text),
)
_PART_LIST = Codec(
    lambda value, refs: _formatParts(value), lambda text, refs: _parseParts(text)
)
_SWAP = Codec(_formatSwap, _parseSwap)
_TEXT_LIST = Codec(
    lambda value, refs: "; ".join(_escape(item, ";") for item in value),
    lambda text, refs: [_unescape(item) for item in _items(text)],
)
# Read as titles; _resolveGuides() turns them into ids.
_GUIDES = Codec(
    lambda value, refs: "; ".join(
        _escape(refs.guides.text(item), ";") for item in value if item in refs.guides.byId
    ),
    _TEXT_LIST.read,
)


def _oneOf(values):
    def read(text, refs):
        if text not in values:
            raise ValueError(
                "{} is not one of {}".format(_shown(text), ", ".join(values))
            )
        return text

    return Codec(lambda value, refs: value, read)


# ~~ columns

_COUNTER_HINT = N_(
    "like printTime, axisX or heater:bed; a tracked part as part:<name>:extrusion, an "
    "air filter as filter:<name>"
)
_UNIT_HINT = N_("hours for times, metres for distances, else a number")
_DATE_HINT = N_("like 2026-01-31 14:30:00")
_PARTS_HINT = N_("like 2 x Nozzle 0.4 | part number or link; separated by semicolons")
_GUIDES_HINT = N_("titles separated by semicolons; unknown guides are left out")
_YES_HINT = N_("yes or no, yes if left out")

COLUMNS = {
    TASKS: (
        Column("Task Name", "name", True, "", _TEXT),
        Column("Counter", "counter", False, _COUNTER_HINT, _COUNTER),
        Column("Interval", "interval", False, _UNIT_HINT, _NUMBER_VALUE),
        Column(
            "Used",
            "used",
            False,
            N_("since it was last done, in the unit of the interval"),
            _AMOUNT,
        ),
        Column("Interval [days]", "intervalDays", False, N_("whole number"), _WHOLE),
        Column(
            "Last Done",
            "lastDone",
            False,
            N_("like 2026-01-31 14:30:00, now if left out"),
            _DATE_TIME,
        ),
        Column("Duration [min]", "durationMinutes", False, N_("whole number"), _WHOLE),
        Column("Recurring", "recurring", False, _YES_HINT, _FLAG),
        Column("Alerts", "alerts", False, _YES_HINT, _FLAG),
        Column(
            "Completed",
            "completed",
            False,
            N_("when a task that is not recurring was done"),
            _DATE_TIME,
        ),
        Column("Parts", "parts", False, _PARTS_HINT, _PART_LIST),
        Column("Guides", "guides", False, _GUIDES_HINT, _GUIDES),
        Column("Note", "notes", False, N_("plain text"), _TEXT),
    ),
    PARTS: (
        Column("Part Name", "name", True, "", _TEXT),
        Column("Part Number", "ref", False, N_("part number or link"), _TEXT),
        Column(
            "Status",
            "status",
            False,
            N_("stock, installed or retired; goes by the place if left out"),
            _oneOf(STATUSES),
        ),
        Column(
            "Place",
            "place",
            False,
            N_("of an installed part, like tool0, bed, axisX or printer"),
            _TEXT,
        ),
        Column(
            "Installed Since",
            "installedAt",
            False,
            N_("its use counts from that day on, now if left out"),
            _DATE_TIME,
        ),
        Column(
            "Quantity",
            "quantity",
            False,
            N_("whole number, 1 if left out; only a part never installed has more"),
            _WHOLE,
        ),
        Column("Vendor", "vendor", False, "", _TEXT),
        Column("Purchased On", "purchasedAt", False, N_("like 2026-01-31"), _DAY),
        Column("Price", "price", False, N_("number"), _NUMBER_VALUE),
        Column("Lifetime", "lifetime", False, _UNIT_HINT, _NUMBER_VALUE),
        Column(
            "Lifetime Counter",
            "lifetimeMetric",
            False,
            N_(
                "printTime, prints, heaterTime, extrusion, travel, fanTime, toolChanges "
                "or filamentChanges"
            ),
            _oneOf(METRICS),
        ),
        Column(
            "Plate Types",
            "bedTypes",
            False,
            N_("slicer names of a build plate, separated by semicolons"),
            _TEXT_LIST,
        ),
        Column("Guides", "guides", False, _GUIDES_HINT, _GUIDES),
        Column("Note", "notes", False, N_("plain text"), _TEXT),
    ),
    HISTORY: (
        Column("Date", "doneAt", True, _DATE_HINT, _DATE_TIME),
        Column("Task", "taskName", True, "", _TEXT),
        Column(
            "One-time", "recurring", False, N_("yes or no, no if left out"), _ONE_TIME
        ),
        Column("Counter", "counter", False, _COUNTER_HINT, _COUNTER),
        Column("Used", "counterUsed", False, _UNIT_HINT, _AMOUNT),
        Column("Days", "secondsUsed", False, N_("since it was done before"), _DAYS),
        Column("Parts", "parts", False, _PARTS_HINT, _PART_LIST),
        Column(
            "Part Swap",
            "partSwap",
            False,
            N_("like tool0 | old part | new part | retired (or stock)"),
            _SWAP,
        ),
        Column("Done By", "user", False, "", _TEXT),
        Column("Note", "note", False, N_("plain text"), _TEXT),
    ),
}
# What an empty cell of a list or text means; the others have no value then.
_EMPTY = {
    "parts": list,
    "guides": list,
    "bedTypes": list,
    "notes": str,
    "note": str,
    "ref": str,
    "vendor": str,
}


def columnList(kind):
    """The columns of a kind for the settings: label, mandatory and description."""
    return [
        {
            "label": column.label,
            "mandatory": column.mandatory,
            "description": column.description,
        }
        for column in COLUMNS[kind]
    ]


def columnLists():
    """The column list of every kind."""
    return {kind: columnList(kind) for kind in KINDS}


def _scaled(kind, record):
    """(field, factor) of the amounts that are written in the unit of a counter."""
    if kind == PARTS:
        # The metrics count like the counters of a part.
        metric = record["lifetimeMetric"]
        return [("lifetime", counterFactor(metric))] if metric else []
    if not record["counter"]:
        return []
    fields = ("interval", "used") if kind == TASKS else ("counterUsed",)
    return [(field, counterFactor(record["counter"])) for field in fields]


# ~~ writing


def writeCsv(kind, records, refs):
    """The CSV text of records, the header first.

    A record has the field of every column (COLUMNS), in the units of the database and
    with dates as Unix time.
    """
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writerow([column.label for column in COLUMNS[kind]])
    for record in records:
        writer.writerow(_cells(kind, record, refs))
    return out.getvalue()


def _cells(kind, record, refs):
    record = dict(record)
    for field, factor in _scaled(kind, record):
        if record[field] is not None:
            record[field] = record[field] / factor
    return [
        ""
        if record[column.field] is None
        else protectText(column.codec.write(record[column.field], refs))
        for column in COLUMNS[kind]
    ]


# ~~ reading


def readCsvFile(kind, path, refs, check):
    """parseCsv() of a file."""
    with open(path, encoding="utf-8-sig", newline="") as source:
        return parseCsv(kind, source, refs, check)


def parseCsv(kind, lines, refs, check):
    """Reads a CSV file into (records, warnings), all of it or nothing.

    lines yields the lines of the text; check(record) returns a record checked
    (checker()) or raises an error with messages. Raises CsvImportError.
    """
    errors = []
    warnings = []
    records = []
    header = None
    columns = {}
    start = 1
    reader = csv.reader(lines, strict=True)
    try:
        for row in reader:
            # A cell may span several lines: name the one the row starts on.
            number, start = start, reader.line_num + 1
            if not any(cell.strip() for cell in row):
                continue
            if header is None:
                header = row
                columns = _readHeader(kind, row)
                continue
            if any(cell.strip() for cell in row[len(header) :]):
                problems = ["more cells than the header has columns"]
            else:
                record, problems, notes = _readRow(kind, row, columns, refs, check)
                records.append(record)
                warnings += ["[{}] {}".format(number, note) for note in notes]
            errors += [_clipped("[{}] {}".format(number, text)) for text in problems]
    except UnicodeDecodeError:
        raise CsvImportError(
            ["The file is not UTF-8 encoded. Save it as CSV UTF-8 and try again."]
        ) from None
    except csv.Error:
        errors.append("The file is no valid CSV from line {} on.".format(start))
    if header is None and not errors:
        errors.append("The file is empty.")
    elif not records and not errors:
        errors.append("The file has no rows to import.")
    if errors:
        raise CsvImportError(errors)
    return Result(records, capped(warnings))


def _clipped(message):
    if len(message) <= MESSAGE_MAX_LENGTH:
        return message
    return message[:MESSAGE_MAX_LENGTH] + "..."


def _readHeader(kind, row):
    """The columns by their position in the file; unknown ones are left out."""
    known = {column.label.casefold(): column for column in COLUMNS[kind]}
    columns = {}
    errors = []
    for index, label in enumerate(row):
        column = known.get(label.strip().casefold())
        if column is None:
            continue
        if column in columns.values():
            errors.append("The column '{}' appears more than once.".format(column.label))
        columns[index] = column
    if not columns:
        message = "No known column was found. "
        if len(row) == 1 and ";" in row[0]:
            message += "Please separate the columns with commas, not with semicolons."
        else:
            message += "Please use a file like the example CSV."
        raise CsvImportError([message])
    errors += [
        "The mandatory column '{}' is missing.".format(column.label)
        for column in COLUMNS[kind]
        if column.mandatory and column not in columns.values()
    ]
    if errors:
        raise CsvImportError(errors)
    return columns


def _readRow(kind, row, columns, refs, check):
    """(record, errors, warnings) of one row."""
    record = {
        column.field: _EMPTY.get(column.field, lambda: None)() for column in COLUMNS[kind]
    }
    errors = []
    warnings = []
    for index, column in columns.items():
        text = row[index].strip() if index < len(row) else ""
        if text in ("", "-"):
            if column.mandatory:
                errors.append("{}: a value is needed".format(column.label))
            continue
        try:
            value = column.codec.read(unprotectText(text), refs)
            if column.codec is _GUIDES:
                value = _resolveGuides(value, refs, warnings)
        except ValueError as error:
            errors.append("{}: {}".format(column.label, error))
        else:
            record[column.field] = value
    if errors:
        return record, errors, warnings
    for field, factor in _scaled(kind, record):
        if record[field] is not None:
            # Hundredths of a second and micrometres, so no rounding of the file is left.
            digits = {SECONDS_PER_HOUR: 2, MM_PER_METRE: 3}.get(factor, 6)
            record[field] = round(record[field] * factor, digits)
    try:
        return check(record), [], warnings
    except (TaskValidationError, PartValidationError) as error:
        return record, error.messages, warnings


def _resolveGuides(titles, refs, warnings):
    # Guides are not part of the file, so a missing one must not keep a task out.
    ids = []
    for title in titles:
        try:
            ids.append(refs.guides.number(title))
        except ValueError as error:
            warnings.append(_clipped("Guides: {}, it is left out".format(error)))
    return ids


# ~~ checks


def checker(kind, refs, counters, places, now):
    """The check of a record for parseCsv(): the rules of adding one by hand.

    counters are those a task may use, places those a part can be installed at.
    """
    if kind == TASKS:
        return lambda record: _checkTask(record, refs, counters, now)
    if kind == PARTS:
        return lambda record: _checkPart(record, places, now)
    return lambda record: _checkEntry(record, now)


def _taken(record, fields):
    # The checked fields a file has; a plain note has no formatting.
    return {name: fields.get(name, value) for name, value in record.items()}


def _checkTask(record, refs, counters, now):
    errors = []
    counter = record["counter"]
    if counter is None:
        if record["interval"] is not None:
            errors.append("Counter: a value is needed with an interval")
        elif record["used"] is not None:
            errors.append("Used: only with a counter")
    elif record["interval"] is None:
        errors.append("Interval: a value is needed with a counter")
    elif counter not in counters:
        errors.append(
            "Counter: {} is not counted on this printer".format(
                _shown(refs.counterText(counter))
            )
        )
    completed = record["completed"]
    if completed is not None:
        if record["recurring"] is not False:
            errors.append("Completed: only for a task that is not recurring")
        elif completed > now + 60:
            errors.append("Completed: the date lies in the future")
    if errors:
        raise TaskValidationError(errors)
    return _taken(record, validateTask(record, counters, now=now))


def _checkPart(record, places, now):
    status = record["status"] or (INSTALLED if record["place"] else STOCK)
    errors = []
    if status == INSTALLED and not record["place"]:
        errors.append("Place: a value is needed for an installed part")
    if status != INSTALLED and record["place"]:
        errors.append("Place: only for an installed part")
    if record["lifetimeMetric"] and record["lifetime"] is None:
        errors.append("Lifetime: a value is needed with a counter")
    if errors:
        raise PartValidationError(errors)
    part = _taken(record, validatePart(record, places, now=now, isNew=True))
    part["status"] = status
    errors = quantityErrors(part)
    if errors:
        raise PartValidationError(errors)
    return part


def _checkEntry(record, now):
    errors = []
    if len(record["taskName"]) > NAME_MAX_LENGTH:
        errors.append(
            "The task name is longer than {} characters".format(NAME_MAX_LENGTH)
        )
    if record["counter"] is None and record["counterUsed"] is not None:
        errors.append("Used: only with a counter")
    if len(record["user"] or "") > USER_MAX_LENGTH:
        errors.append("Done By: longer than {} characters".format(USER_MAX_LENGTH))
    if errors:
        raise TaskValidationError(errors)
    note, _, parts = validateDone(record, now=now)
    recurring = record["recurring"] is not False
    return {**record, "note": note["note"], "parts": parts, "recurring": recurring}


# ~~ example


def _day(*parts):
    return datetime(*parts).timestamp()


def exampleRecords(kind):
    """(records, references) of the example file, with a value in every column."""
    refs = References(guides=[(1, "Lubricating the printer")])
    if kind == TASKS:
        base = {
            "counter": None,
            "interval": None,
            "used": None,
            "intervalDays": None,
            "lastDone": _day(2026, 1, 31, 14, 30),
            "durationMinutes": 20,
            "recurring": True,
            "alerts": True,
            "completed": None,
            "parts": [],
            "guides": [],
            "notes": "",
        }
        return [
            {
                **base,
                "name": "Lubricate the axes",
                "counter": "printTime",
                "interval": 200.0 * SECONDS_PER_HOUR,
                "used": 12.5 * SECONDS_PER_HOUR,
                "intervalDays": 90,
                "parts": [
                    {"name": "Lubricant", "quantity": 1.0, "ref": "PTFE-50"},
                    {"name": "Lint-free cloth", "quantity": 2.0, "ref": ""},
                ],
                "guides": [1],
                "notes": "Wipe the old grease off first,\nthen move every axis twice.",
            },
            {
                **base,
                "name": "Tighten the frame screws",
                "intervalDays": 30,
                "recurring": False,
                "alerts": False,
                "completed": _day(2026, 2, 15, 9, 0),
            },
        ], refs
    if kind == PARTS:
        return [
            {
                "name": "Nozzle 0.4 hardened",
                "ref": "NZ-04-HS",
                "status": INSTALLED,
                "place": "tool0",
                "installedAt": _day(2026, 1, 31, 14, 30),
                "quantity": 1,
                "vendor": "Example Shop",
                "purchasedAt": _day(2026, 1, 15),
                "price": 19.9,
                "lifetime": 5000.0 * MM_PER_METRE,
                "lifetimeMetric": EXTRUSION_METRIC,
                "bedTypes": [],
                "guides": [1],
                "notes": "Good for filled filaments, up to 280 °C.",
            },
            {
                "name": "Textured plate",
                "ref": "",
                "status": STOCK,
                "place": None,
                "installedAt": None,
                "quantity": 1,
                "vendor": "",
                "purchasedAt": None,
                "price": None,
                "lifetime": None,
                "lifetimeMetric": None,
                "bedTypes": ["Textured PEI Plate", "Smooth PEI Plate"],
                "guides": [],
                "notes": "",
            },
            {
                "name": "Nozzle 0.4 brass",
                "ref": "https://shop.example/nozzle-04",
                "status": STOCK,
                "place": None,
                "installedAt": None,
                "quantity": 5,
                "vendor": "Example Shop",
                "purchasedAt": _day(2026, 1, 15),
                "price": 2.5,
                "lifetime": 300.0,
                "lifetimeMetric": PRINTS_METRIC,
                "bedTypes": [],
                "guides": [],
                "notes": "",
            },
        ], refs
    return [
        {
            "doneAt": _day(2026, 1, 31, 14, 30),
            "taskName": "Replace the nozzle",
            "recurring": True,
            "counter": "printTime",
            "counterUsed": 187.25 * SECONDS_PER_HOUR,
            "secondsUsed": 45.5 * SECONDS_PER_DAY,
            "parts": [{"name": "Thermal paste", "quantity": 0.5, "ref": "TP-1"}],
            "partSwap": {
                "place": "tool0",
                "out": {"id": None, "name": "Nozzle 0.4 brass"},
                "in": {"id": None, "name": "Nozzle 0.4 hardened"},
                "outTo": RETIRED,
            },
            "user": "admin",
            "note": "Heated to 250 °C, then swapped.",
        },
        {
            "doneAt": _day(2026, 2, 15, 9, 0),
            "taskName": "Tighten the frame screws",
            "recurring": False,
            "counter": None,
            "counterUsed": None,
            "secondsUsed": 15.0 * SECONDS_PER_DAY,
            "parts": [],
            "partSwap": None,
            "user": None,
            "note": "",
        },
    ], refs


def exampleCsv(kind):
    """The example file of a kind."""
    return writeCsv(kind, *exampleRecords(kind))
