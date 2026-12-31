"""Reads Klipper printer objects through Moonraker, for the Moonraker connector.

Only queries: a subscription on the connector's connection would replace the
connector's own.
"""

import logging
import shutil
from urllib.parse import quote

import requests

TIMEOUT = 5
DEFAULT_PORT = 7125
# Connect and read timeout of a file download, in seconds.
DOWNLOAD_TIMEOUT = (5, 60)
DOWNLOAD_CHUNK = 1024 * 1024

_logger = logging.getLogger(__name__)


def address(connection):
    """Host and port of the connection's Moonraker, or None without a host."""
    parameters = _parameters(connection)
    host = parameters.get("host")
    return (host, parameters.get("port") or DEFAULT_PORT) if host else None


def queryObjects(connection, objects, timeout=TIMEOUT, logger=None):
    """The status of the printer objects ({name: fields or None}), or None.

    Asks through the connector's websocket when it has one, else over HTTP with
    the connection's host, port and API key.
    """
    logger = logger or _logger
    client = getattr(connection, "_client", None)
    call = getattr(client, "call_method", None)
    if callable(call):
        try:
            result = call("printer.objects.query", params={"objects": objects}).result(
                timeout=timeout
            )
            status = result.get("status") if isinstance(result, dict) else None
            if isinstance(status, dict):
                return status
        except Exception as error:
            logger.debug("Moonraker query through the connector failed: %s", error)
    return queryObjectsHttp(connection, objects, timeout, logger)


def listObjects(connection, timeout=TIMEOUT, logger=None):
    """The names of all printer objects, or None."""
    logger = logger or _logger
    client = getattr(connection, "_client", None)
    call = getattr(client, "call_method", None)
    if callable(call):
        try:
            result = call("printer.objects.list").result(timeout=timeout)
            names = result.get("objects") if isinstance(result, dict) else None
            if isinstance(names, list):
                return [str(name) for name in names]
        except Exception as error:
            logger.debug("Moonraker object list through the connector failed: %s", error)
    result = _http(connection, "get", "/printer/objects/list", None, timeout, logger)
    names = result.get("objects") if isinstance(result, dict) else None
    return [str(name) for name in names] if isinstance(names, list) else None


def queryObjectsHttp(connection, objects, timeout=TIMEOUT, logger=None):
    """Query Klipper objects over Moonraker's HTTP API.

    Returns:
        The status of the queried objects, or None on failure.
    """
    result = _http(
        connection,
        "post",
        "/printer/objects/query",
        {"objects": objects},
        timeout,
        logger,
    )
    status = result.get("status") if isinstance(result, dict) else None
    return status if isinstance(status, dict) else None


def downloadFile(connection, path, target, timeout=DOWNLOAD_TIMEOUT, logger=None):
    """Saves a file of Moonraker's gcodes root to target; True when it worked.

    Over HTTP with a timeout when the connection names its host, else through the
    connector's own download.
    """
    logger = logger or _logger
    url, headers = _endpoint(connection, "/server/files/gcodes/" + quote(path))
    try:
        if url is not None:
            with requests.get(url, headers=headers, stream=True, timeout=timeout) as r:
                r.raise_for_status()
                with open(target, "wb") as out:
                    for chunk in r.iter_content(DOWNLOAD_CHUNK):
                        out.write(chunk)
            return True
        stream = connection.download_printer_file(path)
        # A raw HTTP stream is still compressed unless told to decode.
        if hasattr(stream, "decode_content"):
            stream.decode_content = True
        try:
            with open(target, "wb") as out:
                shutil.copyfileobj(stream, out, DOWNLOAD_CHUNK)
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
        return True
    except Exception as error:
        logger.warning("Downloading %s from Moonraker failed: %s", path, error)
        return False


def _parameters(connection):
    """What the connection was opened with, empty when it does not tell."""
    try:
        return connection.connection_parameters or {}
    except Exception:
        return {}


def _endpoint(connection, path):
    """The URL and headers for a Moonraker path, or (None, None) without a host."""
    place = address(connection)
    if place is None:
        return None, None
    apikey = _parameters(connection).get("apikey")
    url = "http://{}:{}{}".format(*place, path)
    return url, ({"X-Api-Key": apikey} if apikey else {})


def _http(connection, method, path, body, timeout, logger):
    logger = logger or _logger
    url, headers = _endpoint(connection, path)
    if url is None:
        return None
    try:
        response = requests.request(
            method,
            url,
            json=body,
            headers=headers,
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["result"]
    except Exception as error:
        logger.debug("Moonraker request %s failed: %s", path, error)
        return None
