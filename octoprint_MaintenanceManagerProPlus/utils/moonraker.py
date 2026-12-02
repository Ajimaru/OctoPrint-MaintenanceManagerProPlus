"""Reads Klipper printer objects through Moonraker, for the Moonraker connector.

Only queries: a subscription on the connector's connection would replace the
connector's own.
"""

import logging

import requests

TIMEOUT = 5

_logger = logging.getLogger(__name__)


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


def _http(connection, method, path, body, timeout, logger):
    logger = logger or _logger
    try:
        parameters = connection.connection_parameters or {}
    except Exception:
        return None
    host = parameters.get("host")
    if not host:
        return None
    apikey = parameters.get("apikey")
    url = "http://{}:{}{}".format(host, parameters.get("port") or 7125, path)
    try:
        response = requests.request(
            method,
            url,
            json=body,
            headers={"X-Api-Key": apikey} if apikey else {},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["result"]
    except Exception as error:
        logger.debug("Moonraker request %s failed: %s", path, error)
        return None
