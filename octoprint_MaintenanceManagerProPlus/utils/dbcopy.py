"""Copies one instance's rows from the local database into a shared one.

Rows get new ids there, so every stored reference to a guide, air filter, part or
task is rewritten: counter keys, id lists, JSON counters, the part swap of a done
task, and outside the database the counter switches and the build plate state.
"""

import json
import math
from datetime import date, datetime

from peewee import DateField, DateTimeField, FloatField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.AirFilterModel import AirFilterModel
from octoprint_MaintenanceManagerProPlus.models.CountersModel import CountersModel
from octoprint_MaintenanceManagerProPlus.models.FanTimeModel import FanTimeModel
from octoprint_MaintenanceManagerProPlus.models.GuideModel import GuideModel
from octoprint_MaintenanceManagerProPlus.models.HeaterTimeModel import HeaterTimeModel
from octoprint_MaintenanceManagerProPlus.models.MaintenanceLogModel import (
    MaintenanceLogModel,
)
from octoprint_MaintenanceManagerProPlus.models.MaintenanceModeModel import (
    MaintenanceModeModel,
)
from octoprint_MaintenanceManagerProPlus.models.MaintenanceTaskModel import (
    MaintenanceTaskModel,
)
from octoprint_MaintenanceManagerProPlus.models.MotorTravelModel import MotorTravelModel
from octoprint_MaintenanceManagerProPlus.models.PartModel import PartModel
from octoprint_MaintenanceManagerProPlus.models.PrinterSetupModel import (
    PrinterSetupModel,
)
from octoprint_MaintenanceManagerProPlus.models.ToolCountersModel import (
    ToolCountersModel,
)
from octoprint_MaintenanceManagerProPlus.models.TripModel import TripModel
from octoprint_MaintenanceManagerProPlus.models.UsageDayModel import UsageDayModel
from octoprint_MaintenanceManagerProPlus.utils.notes import sanitizeHtml
from octoprint_MaintenanceManagerProPlus.utils.parts import parsePartKey, partKey
from octoprint_MaintenanceManagerProPlus.utils.tasks import FILTER_PREFIX, filterKey

GUIDE = "guide"
FILTER = "filter"
PART = "part"
TASK = "task"

# What the user made: the target must hold none of this instance's rows.
USER_MODELS = (
    GuideModel,
    AirFilterModel,
    PartModel,
    MaintenanceTaskModel,
    MaintenanceLogModel,
)
# One row per counter of an instance: the target's rows of this instance are replaced
# (a start on the empty shared database has already written fresh ones).
REPLACED_MODELS = (
    CountersModel,
    HeaterTimeModel,
    FanTimeModel,
    ToolCountersModel,
    MotorTravelModel,
    UsageDayModel,
    TripModel,
    PrinterSetupModel,
    MaintenanceModeModel,
)
# Referenced rows first, so their new ids are known when the references are copied.
COPY_ORDER = USER_MODELS + REPLACED_MODELS
# What deleting an instance's data takes. The maintenance mode must not end unnoticed, and
# the printer stays the same.
DELETED_MODELS = tuple(
    model
    for model in COPY_ORDER
    if model not in (PrinterSetupModel, MaintenanceModeModel)
)
# Which map a model's new ids go to.
ID_MAPS = {
    GuideModel: GUIDE,
    AirFilterModel: FILTER,
    PartModel: PART,
    MaintenanceTaskModel: TASK,
}
# Notes as HTML, which the page shows as such.
HTML_FIELDS = ("notesHtml", "noteHtml")
# JSON objects; what else is stored as JSON may be damaged, it reads as empty then.
OBJECT_FIELDS = {
    MaintenanceLogModel: ("counters",),
    UsageDayModel: ("counters",),
    TripModel: ("baseline", "final"),
}


class CopyRefused(Exception):
    """The target already holds data of this instance."""

    def __init__(self, tables):
        super().__init__(
            "The external database already holds data of this instance: %s"
            % ", ".join(tables)
        )
        self.tables = list(tables)


def emptyMaps():
    """Return empty old-to-new id maps for guides, filters, parts and tasks."""
    return {GUIDE: {}, FILTER: {}, PART: {}, TASK: {}}


def _mapId(maps, kind, value):
    """The new id of an old one (int or digit string, type kept), or None."""
    try:
        old = int(value)
    except (TypeError, ValueError):
        return None
    new = maps[kind].get(old)
    if new is None:
        return None
    return str(new) if isinstance(value, str) else new


def remapKey(key, maps):
    """A counter key with its part or air filter id rewritten; other keys stay."""
    if not isinstance(key, str):
        return key
    parsed = parsePartKey(key)
    if parsed is not None:
        new = maps[PART].get(parsed[0])
        return partKey(new, parsed[1]) if new is not None else key
    if key.startswith(FILTER_PREFIX):
        digits = key[len(FILTER_PREFIX) :]
        if digits.isdigit():
            new = maps[FILTER].get(int(digits))
            return filterKey(new) if new is not None else key
    return key


def _remapIdKeys(value, maps, kind):
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        new = _mapId(maps, kind, key)
        result[new if new is not None else key] = item
    return result


def remapCounters(value, maps):
    """Counter keys and id-keyed counters (filterTime, partMetrics), at any depth."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "filterTime":
                result[key] = _remapIdKeys(item, maps, FILTER)
            elif key == "partMetrics":
                result[key] = _remapIdKeys(item, maps, PART)
            else:
                result[remapKey(key, maps)] = remapCounters(item, maps)
        return result
    if isinstance(value, list):
        return [remapCounters(item, maps) for item in value]
    if isinstance(value, str):
        return remapKey(value, maps)
    return value


def remapIdList(ids, maps, kind):
    """The new ids of a list of ids; ids without a new one are left out."""
    result = []
    for value in ids or []:
        new = _mapId(maps, kind, value)
        if new is not None:
            result.append(new)
    return result


def remapPartSwap(swap, maps):
    """The parts of a done task's swap; a part that is gone keeps its name only."""
    if not isinstance(swap, dict):
        return swap
    result = dict(swap)
    for side in ("in", "out"):
        part = swap.get(side)
        if isinstance(part, dict):
            result[side] = _remapSwapPart(part, maps)
        elif isinstance(part, list):
            result[side] = [_remapSwapPart(item, maps) for item in part]
    return result


def _remapSwapPart(part, maps):
    if not isinstance(part, dict) or part.get("id") is None:
        return part
    return {**part, "id": _mapId(maps, PART, part["id"])}


def remapBuildPlate(state, maps):
    """The build plate state file: the parts of the last print and of the warning."""
    if not isinstance(state, dict):
        return state
    result = dict(state)
    detected = state.get("lastDetected")
    if isinstance(detected, dict):
        detected = dict(detected)
        if detected.get("partId") is not None:
            detected["partId"] = _mapId(maps, PART, detected["partId"])
        if isinstance(detected.get("installedIds"), list):
            detected["installedIds"] = remapIdList(detected["installedIds"], maps, PART)
        result["lastDetected"] = detected
    mismatch = state.get("mismatch")
    if isinstance(mismatch, dict):
        mismatch = dict(mismatch)
        if mismatch.get("partId") is not None:
            mismatch["partId"] = _mapId(maps, PART, mismatch["partId"])
        if isinstance(mismatch.get("installedIds"), list):
            mismatch["installedIds"] = remapIdList(mismatch["installedIds"], maps, PART)
        if isinstance(mismatch.get("expected"), dict):
            mismatch["expected"] = _remapSwapPart(mismatch["expected"], maps)
        if isinstance(mismatch.get("installed"), list):
            mismatch["installed"] = [
                _remapSwapPart(item, maps) for item in mismatch["installed"]
            ]
        result["mismatch"] = mismatch
    return result


def remapKeyList(keys, maps):
    """A settings list of counter keys (counter switches)."""
    return [remapKey(key, maps) for key in keys or []]


def _json(text, default):
    if text is None:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _dump(value, sortKeys=True):
    return json.dumps(value, separators=(",", ":"), sort_keys=sortKeys)


def remapRow(model, row, maps):
    """One row (field name -> value) ready for the target; the id is left out."""
    row = dict(row)
    row.pop("databaseId", None)
    if model is PartModel:
        guides = _json(row.get("guides"), [])
        if isinstance(guides, list):
            row["guides"] = _dump(remapIdList(guides, maps, GUIDE), sortKeys=False)
        periods = _json(row.get("periods"), None)
        if isinstance(periods, list):
            row["periods"] = _dump(remapCounters(periods, maps))
    elif model is MaintenanceTaskModel:
        row["counter"] = remapKey(row.get("counter"), maps)
        guides = _json(row.get("guides"), [])
        if isinstance(guides, list):
            row["guides"] = _dump(remapIdList(guides, maps, GUIDE), sortKeys=False)
    elif model is MaintenanceLogModel:
        # A deleted task's number could name another task in the shared database;
        # without one the history groups the entry by name.
        row["taskId"] = _mapId(maps, TASK, row.get("taskId"))
        row["counter"] = remapKey(row.get("counter"), maps)
        counters = _json(row.get("counters"), None)
        if isinstance(counters, dict):
            row["counters"] = _dump(remapCounters(counters, maps))
        swap = _json(row.get("partSwap"), None)
        if isinstance(swap, dict):
            row["partSwap"] = _dump(remapPartSwap(swap, maps))
    elif model is UsageDayModel:
        counters = _json(row.get("counters"), None)
        if isinstance(counters, dict):
            row["counters"] = _dump(remapCounters(counters, maps))
    elif model is TripModel:
        for name in ("baseline", "final"):
            value = _json(row.get(name), None)
            if isinstance(value, dict):
                row[name] = _dump(remapCounters(value, maps))
    return row


def ownRows(model, database, instanceName):
    """Return the rows of a model that belong to an instance, as dicts by id."""
    query = (
        model.select()
        .where(model.instanceName == instanceName)
        .order_by(model.databaseId)
        .bind(database)
        .dicts()
    )
    return list(query)


def existingUserTables(database, instanceName):
    """The tables of the target that already hold rows this instance made."""
    return [
        model._meta.table_name
        for model in USER_MODELS
        if model.select().where(model.instanceName == instanceName).bind(database).count()
        > 0
    ]


def prepareImport(database, instanceName):
    """Readies the rows of an instance in the disposable copy of an imported file.

    SQLite stores any value in any column: raises TypeError or ValueError for one the
    plugin could not read later. Notes lose what the editor does not offer, e.g. scripts.
    """
    with database.atomic():
        for model in DELETED_MODELS:
            for row in ownRows(model, database, instanceName):
                for field in model._meta.sorted_fields:
                    _checkValue(field, row[field.name])
                for name in OBJECT_FIELDS.get(model, ()):
                    if row[name] and not isinstance(json.loads(row[name]), dict):
                        raise ValueError("%s is no object" % name)
                notes = {
                    name: sanitizeHtml(row[name]) for name in HTML_FIELDS if row.get(name)
                }
                if any(row[name] != html for name, html in notes.items()):
                    model.update(**notes).where(
                        model.databaseId == row["databaseId"]
                    ).bind(database).execute()


def _checkValue(field, value):
    # peewee hands out as it is what it cannot convert.
    if value is None:
        fits = field.null
    elif isinstance(field, DateTimeField):
        fits = isinstance(value, datetime)
    elif isinstance(field, DateField):
        fits = isinstance(value, date)
    elif isinstance(field, IntegerField):
        fits = isinstance(value, int)
    elif isinstance(field, FloatField):
        fits = isinstance(value, float) and math.isfinite(value)
    else:
        fits = True
    if not fits:
        raise ValueError("%s holds a value of another kind" % field.name)


def createdTimes(database, instanceName):
    """{map name: {id: creation time}} of the filters and parts of an instance, which
    the settings and the build plate state refer to."""
    return {
        ID_MAPS[model]: {
            row["databaseId"]: row["created"]
            for row in ownRows(model, database, instanceName)
        }
        for model in (AirFilterModel, PartModel)
    }


def followRows(before, copied, maps):
    """The maps from the replaced rows (createdTimes() of the target) to the new ones.

    A copy keeps the creation time, so it tells which row of the source (copied) a
    replaced one was; maps are those of copyInstance(). Rows without one are missing.
    """
    result = emptyMaps()
    for kind, times in before.items():
        found = {}
        for number, created in copied[kind].items():
            found.setdefault(created, []).append(number)
        for number, created in times.items():
            same = found.get(created, [])
            if len(same) == 1 and list(times.values()).count(created) == 1:
                result[kind][number] = maps[kind][same[0]]
    return result


def copyInstance(source, target, instanceName, sourceName=None, replace=False):
    """Copies the rows of instanceName; returns (maps, row counts by table).

    Both databases must be connected. Everything is written in one transaction of
    the target; CopyRefused when it already holds rows the user made. With replace the
    copy takes their place instead, and what DELETED_MODELS leaves out stays as it is.
    """
    models = DELETED_MODELS if replace else COPY_ORDER
    rows = {model: ownRows(model, source, sourceName or instanceName) for model in models}
    if not any(rows.values()):
        raise ValueError("No local data for the selected instance name")
    existing = [] if replace else existingUserTables(target, instanceName)
    if existing:
        raise CopyRefused(existing)
    maps = emptyMaps()
    counts = {}
    with target.atomic():
        for model in DELETED_MODELS if replace else REPLACED_MODELS:
            model.delete().where(model.instanceName == instanceName).bind(
                target
            ).execute()
        for model in models:
            kind = ID_MAPS.get(model)
            for row in rows[model]:
                row["instanceName"] = instanceName
                newId = model.insert(**remapRow(model, row, maps)).bind(target).execute()
                if kind is not None:
                    maps[kind][int(row["databaseId"])] = int(newId)
            counts[model._meta.table_name] = len(rows[model])
    return maps, counts
