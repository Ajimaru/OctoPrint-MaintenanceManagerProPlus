"""Reads the plugin's own SQL dumps (dbbackend.dumpLines) as plain values.

A dump may come from anywhere, so nothing of it is ever executed: whatever the plugin does
not write itself is refused.
"""

import re

from octoprint_MaintenanceManagerProPlus.utils.dbbackend import DUMP_END, DUMP_MARKER

_SCHEME_VERSION = re.compile(r"-- schemeVersion: (\d{1,9})", re.ASCII)
_INSERT = re.compile(
    r"INSERT INTO `(\w+)` \((`\w+`(?:, `\w+`)*)\) VALUES \((.*)\);", re.ASCII | re.DOTALL
)
_VALUE = re.compile(
    r"'(?P<text>[^'\\]*(?:(?:\\.|'')[^'\\]*)*)'"
    r"|(?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|NULL",
    re.ASCII | re.DOTALL,
)
_ESCAPED = re.compile(r"\\(.)|''", re.DOTALL)
_ESCAPES = {"0": "\0", "n": "\n", "r": "\r", "t": "\t", "b": "\b", "Z": "\x1a"}
_SETTINGS = (
    "SET NAMES utf8mb4;",
    "SET @mmpp_saved_mode = @@SESSION.sql_mode;",
    "SET SESSION sql_mode = '';",
)


class DumpRefused(ValueError):
    """The file cannot be read as a dump; the message is meant for the user."""


class _Malformed(Exception):
    """A statement the plugin does not write."""


def dumpRows(lines, models, schemeVersion):
    """Yields (model, {column: value}) for every row of a dump.

    lines are its lines, split at line feeds only: the driver escapes these within a
    text, but no other separator. Raises DumpRefused, for a file that was cut off only
    at its end, so nothing may be kept before.
    """
    lines = iter(lines)
    _checkHeader(lines, schemeVersion)
    tables = {model._meta.table_name: model for model in models}
    ended = False
    malformed = False
    for statement in _statements(lines):
        if malformed or ended:
            raise DumpRefused("The dump file holds something this plugin does not write.")
        if statement == DUMP_END:
            ended = True
            continue
        try:
            row = _readStatement(statement, tables)
        except _Malformed:
            # The last one of the file is one that was cut off.
            malformed = True
            continue
        if row is not None:
            yield row
    if not ended:
        raise DumpRefused("The dump file is incomplete. Export it again.")


def _checkHeader(lines, schemeVersion):
    if next(lines, "").strip() == DUMP_MARKER:
        for line in lines:
            match = _SCHEME_VERSION.fullmatch(line.strip())
            if match is not None:
                version = int(match.group(1))
                if version == schemeVersion:
                    return
                raise DumpRefused(
                    "The dump has database scheme version {}, this plugin needs {}. "
                    "Export and import it with the same plugin version.".format(
                        version, schemeVersion
                    )
                )
            if not line.startswith("--"):
                break
    raise DumpRefused("This is no database dump of this plugin.")


def _statements(lines):
    """The statements; the last one lacks its semicolon if the file was cut off."""
    current = []
    for line in lines:
        line = line.rstrip("\r\n")
        if not current and (not line.strip() or line.startswith("--")):
            continue
        current.append(line)
        if line.endswith(";"):
            yield "\n".join(current)
            current = []
    if current:
        yield "\n".join(current)


def _readStatement(statement, tables):
    """(model, {column: value}) of an INSERT, None for what the import does itself."""
    if statement in _SETTINGS:
        return None
    match = _INSERT.fullmatch(statement)
    if match is None:
        for table in tables:
            if statement == "DROP TABLE IF EXISTS `%s`;" % table or (
                statement.startswith("CREATE TABLE `%s` (" % table)
                and statement.endswith(";")
            ):
                return None
        raise _Malformed()
    model = tables.get(match.group(1))
    if model is None:
        raise _Malformed()
    columns = [name.strip("`") for name in match.group(2).split(", ")]
    values = _readValues(match.group(3))
    if (
        len(columns) != len(values)
        or len(set(columns)) != len(columns)
        or not set(columns) <= set(model._meta.columns)
    ):
        raise _Malformed()
    return model, dict(zip(columns, values))


def _readValues(text):
    values = []
    position = 0
    while True:
        match = _VALUE.match(text, position)
        if match is None:
            raise _Malformed()
        values.append(_value(match))
        position = match.end()
        if position == len(text):
            return values
        if not text.startswith(", ", position):
            raise _Malformed()
        position += 2


def _value(match):
    if match.group("text") is not None:
        return _ESCAPED.sub(_unescape, match.group("text"))
    number = match.group("number")
    if number is None:
        return None
    return int(number) if number.lstrip("-").isdigit() else float(number)


def _unescape(match):
    character = match.group(1)
    return "'" if character is None else _ESCAPES.get(character, character)
