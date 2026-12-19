"""The task history as a CSV, XLSX or PDF file.

The browser names the columns and the counters (translated, in its display
units); this module only lays out the entries it is given.
"""

import csv
import io
import math
import os
from datetime import datetime
from xml.sax.saxutils import escape

# Media type and file extension of each export format.
FORMATS = {
    "csv": ("text/csv; charset=utf-8", "csv"),
    "xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xlsx",
    ),
    "pdf": ("application/pdf", "pdf"),
}
COLUMNS = (
    "date",
    "task",
    "oneTime",
    "counter",
    "used",
    "unit",
    "days",
    "parts",
    "swap",
    "user",
    "note",
)
# English texts; the browser sends translated ones.
DEFAULT_TEXTS = {
    "date": "Date",
    "task": "Task",
    "oneTime": "One-time",
    "counter": "Counter",
    "used": "Used",
    "unit": "Unit",
    "days": "Days",
    "parts": "Parts",
    "swap": "Part swap",
    "user": "Done by",
    "note": "Note",
    "yes": "yes",
    "no": "no",
    "title": "Maintenance history",
    "filter": "",
    "generated": "Generated",
}
TEXT_MAX = 200
COUNTERS_MAX = 1000
DATE_FORMAT = "%Y-%m-%d %H:%M"
# Characters that make a spreadsheet read a cell as a formula.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
# Fonts with more than Latin-1, tried in order for the PDF.
PDF_FONTS = (
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    (
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ),
)


class ExportValidationError(ValueError):
    """Invalid log export request; ``messages`` lists the problems."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = messages


def validateExport(data):
    """The format, texts and counter columns of an export request.

    data holds format ("csv", "xlsx" or "pdf"), texts (column names and the
    like, by DEFAULT_TEXTS key) and counters ({key: {label, unit, factor}}, the
    factor dividing the stored seconds or mm into the unit).
    Raises ExportValidationError.
    """
    if not isinstance(data, dict):
        raise ExportValidationError(["Expected a JSON object"])
    errors = []
    fmt = data.get("format")
    if fmt not in FORMATS:
        errors.append("format must be csv, xlsx or pdf")
    texts = dict(DEFAULT_TEXTS)
    given = data.get("texts")
    given = {} if given is None else given
    if not isinstance(given, dict):
        errors.append("texts must be an object")
        given = {}
    for key, value in given.items():
        if key not in DEFAULT_TEXTS:
            continue
        if not isinstance(value, str) or len(value) > TEXT_MAX:
            errors.append(
                "texts.%s must be text of at most %d characters" % (key, TEXT_MAX)
            )
            continue
        texts[key] = value
    counters = {}
    given = data.get("counters")
    given = {} if given is None else given
    if not isinstance(given, dict) or len(given) > COUNTERS_MAX:
        errors.append("counters must be an object of at most %d counters" % COUNTERS_MAX)
        given = {}
    for key, value in given.items():
        column = _counterColumn(value)
        if column is None:
            errors.append("counters must give a label, a unit and a positive factor")
            break
        counters[key] = column
    if errors:
        raise ExportValidationError(errors)
    return fmt, texts, counters


def _counterColumn(value):
    if not isinstance(value, dict):
        return None
    label = value.get("label", "")
    unit = value.get("unit", "")
    factor = value.get("factor", 1)
    if not isinstance(label, str) or not isinstance(unit, str):
        return None
    if len(label) > TEXT_MAX or len(unit) > TEXT_MAX:
        return None
    if isinstance(factor, bool) or not isinstance(factor, (int, float)):
        return None
    if not math.isfinite(factor) or factor <= 0:
        return None
    return {"label": label, "unit": unit, "factor": float(factor)}


def exportRows(entries, counters, texts):
    """The header row and one row per log entry (newest first, as given).

    Dates stay datetimes and amounts numbers; the file formats render them.
    """
    headers = [texts[column] for column in COLUMNS]
    rows = []
    for entry in entries:
        counter = entry.get("counter")
        used = entry.get("counterUsed")
        column = counters.get(counter) if counter else None
        if column is None and counter:
            column = {"label": counter, "unit": "", "factor": 1.0}
        if column is not None and isinstance(used, (int, float)):
            usedValue = _round(used / column["factor"])
        else:
            usedValue = None
        seconds = entry.get("secondsUsed")
        rows.append(
            [
                entry.get("doneAt"),
                entry.get("taskName") or "",
                texts["no"] if entry.get("recurring", True) else texts["yes"],
                column["label"] if column else "",
                usedValue,
                column["unit"] if column and usedValue is not None else "",
                _round(seconds / 86400) if isinstance(seconds, (int, float)) else None,
                partsText(entry.get("parts")),
                swapText(entry.get("partSwap")),
                entry.get("user") or "",
                (entry.get("note") or "").strip(),
            ]
        )
    return headers, rows


def _round(value):
    return round(value, 2)


def _quantity(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ""
    return ("%.3f" % value).rstrip("0").rstrip(".")


def partsText(parts):
    """The parts used, like "2 × Nozzle 0.4 (E3D-V6); Wiper"."""
    texts = []
    for part in parts or []:
        if not isinstance(part, dict) or not part.get("name"):
            continue
        quantity = _quantity(part.get("quantity"))
        text = str(part["name"])
        if quantity and quantity != "1":
            text = "%s × %s" % (quantity, text)
        if part.get("ref"):
            text += " (%s)" % part["ref"]
        texts.append(text)
    return "; ".join(texts)


def swapText(swap):
    """The swapped part, like "#1 Nozzle → #2 Nozzle"."""
    if not isinstance(swap, dict):
        return ""
    sides = [swap.get("out"), swap.get("in")]
    if not all(isinstance(side, dict) for side in sides):
        return ""
    return " → ".join(
        ("#%s %s" % (side.get("id", ""), side.get("name") or "")).strip()
        for side in sides
    )


def safeText(value):
    """Text a spreadsheet will not take for a formula."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def _cellText(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime(DATE_FORMAT)
    if isinstance(value, float):
        return ("%.2f" % value).rstrip("0").rstrip(".")
    return str(value)


def buildCsv(headers, rows):
    """CSV text with a byte order mark, so spreadsheets read it as UTF-8."""
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow([safeText(header) for header in headers])
    for row in rows:
        writer.writerow(
            [
                safeText(value) if isinstance(value, str) else _cellText(value)
                for value in row
            ]
        )
    return out.getvalue()


def buildXlsx(headers, rows, title, subtitle):
    """An XLSX workbook (bytes): title rows, then the table with a filter."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = _sheetTitle(title)
    sheet.append([title])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([subtitle])
    sheet.append([None])
    # Title, subtitle and an empty row; the table starts below them.
    headerRow = 4
    sheet.append(list(headers))
    fill = PatternFill("solid", fgColor="DDDDDD")
    for cell in sheet[headerRow]:
        cell.font = Font(bold=True)
        cell.fill = fill
    for row in rows:
        sheet.append(list(row))
    for row in sheet.iter_rows():
        for cell in row:
            # Text that looks like a formula stays text.
            if cell.data_type == "f":
                cell.data_type = "s"
            if isinstance(cell.value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm"
            elif isinstance(cell.value, str) and "\n" in cell.value:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    for index, header in enumerate(headers, start=1):
        width = max(
            [len(str(header))]
            + [len(_cellText(row[index - 1]).split("\n")[0]) for row in rows]
        )
        sheet.column_dimensions[get_column_letter(index)].width = min(60, width + 2)
    lastColumn = get_column_letter(len(headers))
    sheet.auto_filter.ref = "A%d:%s%d" % (headerRow, lastColumn, headerRow + len(rows))
    sheet.freeze_panes = "A%d" % (headerRow + 1)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _sheetTitle(title):
    # Sheet names have at most 31 characters and none of []:*?/\
    cleaned = "".join(" " if char in "[]:*?/\\" else char for char in title)
    return (cleaned.strip() or "History")[:31]


def buildPdf(headers, rows, title, subtitle):
    """A PDF (bytes) of the table on A4 landscape pages, the header row on each."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    regular, bold, unicode = _pdfFonts()
    out = io.BytesIO()
    document = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=title,
    )
    cellStyle = ParagraphStyle("cell", fontName=regular, fontSize=7, leading=8.5)
    headStyle = ParagraphStyle("head", parent=cellStyle, fontName=bold)
    titleStyle = ParagraphStyle("title", fontName=bold, fontSize=14, leading=17)
    subStyle = ParagraphStyle("sub", fontName=regular, fontSize=8, leading=10)

    def paragraph(value, style):
        text = _cellText(value)
        if not unicode:
            text = text.replace("→", "->")
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    data = [[paragraph(header, headStyle) for header in headers]]
    data += [[paragraph(value, cellStyle) for value in row] for row in rows]
    # Relative widths of COLUMNS; the note gets what is left.
    weights = (10, 13, 7, 12, 5, 4, 4, 14, 11, 7, 21)
    width = document.width
    columnWidths = [width * weight / sum(weights) for weight in weights]
    table = Table(data, colWidths=columnWidths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDDDDD")),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#999999")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F4F4F4")],
                ),
            ]
        )
    )
    story = [
        paragraph(title, titleStyle),
        paragraph(subtitle, subStyle),
        Spacer(1, 4 * mm),
        table,
    ]
    document.build(story)
    return out.getvalue()


def _pdfFonts():
    """Regular and bold font names, and whether they go beyond Latin-1."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for regularPath, boldPath in PDF_FONTS:
        if not (os.path.isfile(regularPath) and os.path.isfile(boldPath)):
            continue
        try:
            if "MmppSans" not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont("MmppSans", regularPath))
                pdfmetrics.registerFont(TTFont("MmppSans-Bold", boldPath))
            return "MmppSans", "MmppSans-Bold", True
        except Exception:
            continue
    return "Helvetica", "Helvetica-Bold", False


def build(fmt, entries, counters, texts, subtitle):
    """The file of one export: (bytes, media type, extension)."""
    headers, rows = exportRows(entries, counters, texts)
    mediaType, extension = FORMATS[fmt]
    if fmt == "csv":
        return buildCsv(headers, rows).encode("utf-8"), mediaType, extension
    if fmt == "xlsx":
        return buildXlsx(headers, rows, texts["title"], subtitle), mediaType, extension
    return buildPdf(headers, rows, texts["title"], subtitle), mediaType, extension
