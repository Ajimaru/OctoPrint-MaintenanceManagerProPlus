"""Finds a print's file on the printer, whatever the connector calls it.

A connector may name a print by its file only, without the folder it was started from,
and append ".3mf" to the name of a plain G-code file.
"""

import ftplib


def isSameFile(reported, path):
    """Whether the reported name can stand for the file at path."""
    if not reported or not path:
        return False
    names = [reported]
    if reported.endswith(".3mf"):
        names.append(reported[: -len(".3mf")])
    return any(path == name or path.endswith("/" + name) for name in names)


def isRefused(error):
    """Whether the printer has no such file; any other failure may pass."""
    while error is not None:
        if isinstance(error, ftplib.error_perm) and str(error).startswith("550"):
            return True
        error = error.__cause__
    return False


def find(connection, reported, refused=()):
    """The newest file of that name on the printer, in any folder, or None.

    Files at a refused path are left out: the connector's listing may be outdated.
    """
    if reported.startswith("/"):
        # Internal to the printer, so its name says nothing.
        return None
    try:
        files = list(connection.get_printer_files() or ())
    except Exception:
        return None
    name = reported.rsplit("/", 1)[-1]
    matches = [
        (getattr(file, "date", None), file.path)
        for file in files
        if isSameFile(name, file.path) and file.path not in refused
    ]
    dated = [match for match in matches if match[0] is not None]
    return max(dated or matches, default=(None, None))[1]
