"""Which requests to OctoPrint's API load a file or start a print, for the maintenance
mode."""

# Flask endpoints of the core API that can load a file or start a print.
JOB_ENDPOINT = "api.controlJob"
FILE_COMMAND_ENDPOINT = "api.gcodeFileCommand"
UPLOAD_ENDPOINT = "api.uploadGcodeFile"
ENDPOINTS = frozenset((JOB_ENDPOINT, FILE_COMMAND_ENDPOINT, UPLOAD_ENDPOINT))

# As OctoPrint reads a boolean request field.
TRUES = frozenset(("true", "yes", "y", "1"))

MESSAGE = "Maintenance mode is on: print starts are blocked"
LOAD_MESSAGE = "Maintenance mode is on: loading files is blocked"


def isTrue(value):
    """Return whether a request value means true (True, 1 or a true word)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value == 1
    return isinstance(value, str) and value.strip().lower() in TRUES


def startsPrint(endpoint, method, data, values=None):
    """True for a request that starts a print.

    data is the JSON body, values the form fields of an upload. Covers a job start
    or restart, select or slice with print, and an upload with print.
    """
    if method != "POST" or endpoint not in ENDPOINTS:
        return False
    if endpoint == JOB_ENDPOINT:
        return isinstance(data, dict) and data.get("command") in ("start", "restart")
    if endpoint == FILE_COMMAND_ENDPOINT:
        return (
            isinstance(data, dict)
            and data.get("command") in ("select", "slice")
            and isTrue(data.get("print"))
        )
    return values is not None and isTrue(values.get("print"))


def loadsJob(endpoint, method, data, values=None):
    """True for a request that loads a file for printing, with or without a start.

    Covers select, and slice or an upload with select or print.
    """
    if method != "POST":
        return False
    if endpoint == FILE_COMMAND_ENDPOINT:
        if not isinstance(data, dict):
            return False
        command = data.get("command")
        return command == "select" or (
            command == "slice"
            and (isTrue(data.get("select")) or isTrue(data.get("print")))
        )
    if endpoint == UPLOAD_ENDPOINT:
        return values is not None and (
            isTrue(values.get("select")) or isTrue(values.get("print"))
        )
    return False
