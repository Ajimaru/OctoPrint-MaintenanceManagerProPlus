"""Tracked parts: where a part sits, what it counted since it was installed, input checks.

A part (a nozzle, a belt, a build plate) is stocked, installed at a place or retired.
Each time it is installed it opens a period; the period keeps the counters of that
moment (flat, as utils/tasks.py triggerValues gives them) and, once closed, what the
place counted meanwhile. A part's totals add up the periods, wherever they were, by
metric: print time, heater time, extrusion, travel, fan time and the change counts.
Tasks count on them as "part:<id>:<metric>".

Unused parts of one kind can be one entry with a quantity; installing from it splits one
piece off as a part of its own.
"""

import math
import numbers
import re

from octoprint_MaintenanceManagerProPlus.utils.guides import validateGuideIds
from octoprint_MaintenanceManagerProPlus.utils.notes import validateNote
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    FAN_PREFIX,
    FILAMENT_CHANGES,
    HEATER_PREFIX,
    MOTOR_PREFIX,
    PART_PREFIX,
    PRINTS,
    counterValue,
    extrusionIndex,
    extrusionKey,
    flatValue,
    headKey,
    toolChangesKey,
    wholePrinterKey,
)

STOCK = "stock"
INSTALLED = "installed"
RETIRED = "retired"
STATUSES = (STOCK, INSTALLED, RETIRED)
# Where a part goes when it leaves its place.
OUT_STATES = (STOCK, RETIRED)
# A closed period also ends when the part moves to another place.
MOVED = "moved"
PERIOD_OUTS = (STOCK, RETIRED, MOVED)
# Seconds two period ends may lie apart and still be one swap or move.
SAME_MOMENT = 1.0

PRINT_TIME = "printTime"
HEATER_TIME = "heaterTime"
EXTRUSION = "extrusion"
TRAVEL = "travel"
FAN_TIME = "fanTime"
TOOL_CHANGES = "toolChanges"
FILAMENT_CHANGES_METRIC = "filamentChanges"
PRINTS_METRIC = "prints"
METRICS = (
    PRINT_TIME,
    PRINTS_METRIC,
    HEATER_TIME,
    EXTRUSION,
    TRAVEL,
    FAN_TIME,
    TOOL_CHANGES,
    FILAMENT_CHANGES_METRIC,
)

PLACE_PRINTER = "printer"
PLACE_BED = "bed"
PLACE_CHAMBER = "chamber"
PLACE_FILAMENT_CHANGER = "filamentChanger"
AXIS_PLACES = ("axisX", "axisY", "axisZ")
TOOL_PLACE = re.compile(r"^tool(0|[1-9]\d*)$")

NAME_MAX_LENGTH = 100
REF_MAX_LENGTH = 300
# Slicer plate types a build plate stands for (utils/buildplate.py).
BED_TYPES_MAX = 10
BED_TYPE_MAX_LENGTH = 60
VENDOR_MAX_LENGTH = 100
PRICE_MAX = 1000000.0
QUANTITY_MAX = 999
# Further pieces of a part installed in one go; each is a part of its own.
MORE_PLACES_MAX = 19
# What a piece taken from a stock entry has in common with the others.
SPLIT_FIELDS = (
    "name",
    "ref",
    "notes",
    "notesDelta",
    "notesHtml",
    "bedTypes",
    "guides",
    "vendor",
    "purchasedAt",
    "price",
    "lifetime",
    "lifetimeMetric",
)


class PartValidationError(ValueError):
    """The submitted part or action is not valid; messages lists every problem."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


# ~~ keys


def partKey(partId, metric):
    """The task counter of one metric of a part."""
    return "%s%s:%s" % (PART_PREFIX, int(partId), metric)


def parsePartKey(key):
    """(part id, metric) of a part counter, or None."""
    if not isinstance(key, str) or not key.startswith(PART_PREFIX):
        return None
    rest = key[len(PART_PREFIX) :]
    digits, _, metric = rest.partition(":")
    if not digits.isdigit() or (len(digits) > 1 and digits[0] == "0"):
        return None
    if metric not in METRICS:
        return None
    return int(digits), metric


def isPartKey(key):
    """Return whether the key is a part counter key."""
    return parsePartKey(key) is not None


def retargetKey(key, outId, inId):
    """The counter key moved from part outId to part inId; other keys stay."""
    parsed = parsePartKey(key)
    if parsed is None or parsed[0] != int(outId):
        return key
    return partKey(inId, parsed[1])


# ~~ places


def toolPlaceIndex(place):
    """Return the tool index of a tool place, or None for other places."""
    match = TOOL_PLACE.match(str(place or ""))
    return int(match.group(1)) if match else None


def placeMetrics(place):
    """(metric, counter key) pairs a place counts, in display order.

    A tool head has pairs for one head and for several; see isHeadMetric.
    """
    printed = [(PRINT_TIME, "printTime"), (PRINTS_METRIC, PRINTS)]
    index = toolPlaceIndex(place)
    if index is not None:
        return [(metric, headKey(key, index)) for metric, key in printed] + [
            (HEATER_TIME, "%stool%d" % (HEATER_PREFIX, index)),
            (EXTRUSION, extrusionKey(index)),
            (TOOL_CHANGES, toolChangesKey(index)),
            (FILAMENT_CHANGES_METRIC, FILAMENT_CHANGES),
        ]
    if place == PLACE_BED:
        return printed + [(HEATER_TIME, HEATER_PREFIX + "bed")]
    if place == PLACE_CHAMBER:
        return printed + [(HEATER_TIME, HEATER_PREFIX + "chamber")]
    if place in AXIS_PLACES:
        return printed + [(TRAVEL, place)]
    if isinstance(place, str) and place.startswith(MOTOR_PREFIX):
        return printed + [(TRAVEL, place)]
    if isinstance(place, str) and place.startswith(FAN_PREFIX):
        return [(FAN_TIME, place)]
    if place == PLACE_FILAMENT_CHANGER:
        return printed + [(FILAMENT_CHANGES_METRIC, FILAMENT_CHANGES)]
    if place == PLACE_PRINTER:
        return printed
    return []


def isHeadMetric(place, metric, heads):
    """Whether a place counts the metric on a printer with this many tool heads.

    Tool changes need several heads; filament changes belong to a head only if it is the
    only one.
    """
    if toolPlaceIndex(place) is None:
        return True
    if metric == TOOL_CHANGES:
        return heads > 1
    if metric == FILAMENT_CHANGES_METRIC:
        return heads < 2
    return True


def countedMetrics(place, keys=None):
    """The metrics a place counts when only keys (printer setup) are counted; None counts
    everything."""
    pairs = placeMetrics(place)
    if keys is None:
        return [metric for metric, _ in pairs]
    keys = set(keys)
    heads = len(_toolsOf(keys))
    return [
        metric
        for metric, key in pairs
        if wholePrinterKey(key) in keys and isHeadMetric(place, metric, heads)
    ]


def primaryMetric(place):
    """The metric that sums a place up best: what wears a part there most."""
    pairs = [metric for metric, _ in placeMetrics(place)]
    for metric in (EXTRUSION, TRAVEL, FAN_TIME, FILAMENT_CHANGES_METRIC, HEATER_TIME):
        if metric in pairs:
            return metric
    return PRINT_TIME


def placesFrom(keys, filamentChanger=True):
    """Every place the counted keys (printer setup, or all counters) offer, in order;
    filamentChanger tells whether the printer has one."""
    keys = list(keys or [])
    keySet = set(keys)
    tools = _toolsOf(keys)
    # Every printer has a bed, heated or not; a build plate lies on it.
    places = [PLACE_PRINTER] + ["tool%d" % index for index in sorted(tools)]
    places.append(PLACE_BED)
    if HEATER_PREFIX + "chamber" in keySet:
        places.append(PLACE_CHAMBER)
    places += [axis for axis in AXIS_PLACES if axis in keySet]
    places += sorted(key for key in keys if key.startswith(MOTOR_PREFIX))
    places += [key for key in keys if key.startswith(FAN_PREFIX)]
    if FILAMENT_CHANGES in keySet and filamentChanger:
        places.append(PLACE_FILAMENT_CHANGER)
    return places


def _toolsOf(keys):
    """The tool heads whose extrusion or heater the keys count."""
    tools = {extrusionIndex(key) for key in keys}
    tools |= {
        toolPlaceIndex(key[len(HEATER_PREFIX) :])
        for key in keys
        if key.startswith(HEATER_PREFIX)
    }
    return tools - {None}


def isPlace(place):
    """Return whether the place has metrics, i.e. is a known place."""
    return bool(placeMetrics(place))


# ~~ values


def periodMetrics(place, current, baseline):
    """What a place counted between baseline (flat values) and current counters.

    A counter the place lacks right now is left out; one missing from the baseline
    counts from zero.
    """
    current = current or {}
    result = {}
    heads = len(current.get("toolChanges") or [])
    for metric, key in placeMetrics(place):
        if not isHeadMetric(place, metric, heads):
            continue
        value = counterValue(current, key)
        if value is None:
            continue
        # Every snapshot has the filament changes, also of a printer that counts none.
        if (
            metric == FILAMENT_CHANGES_METRIC
            and place != PLACE_FILAMENT_CHANGER
            and not value
            and current.get("filamentChangesCounted") is False
        ):
            continue
        result[metric] = max(value - (flatValue(baseline, key) or 0.0), 0.0)
    return result


def flatPeriodMetrics(place, values, baseline, heads):
    """periodMetrics between two flat value sets (utils/tasks.py triggerValues), such
    as the counters saved for a past day; heads is the number of tool heads."""
    result = {}
    for metric, key in placeMetrics(place):
        if not isHeadMetric(place, metric, heads):
            continue
        value = flatValue(values, key)
        if value is None:
            continue
        result[metric] = max(value - (flatValue(baseline, key) or 0.0), 0.0)
    return result


def addMetrics(total, more):
    """Add the numeric metrics of ``more`` to ``total`` and return ``total``."""
    for metric, value in (more or {}).items():
        if _isNumber(value):
            total[metric] = total.get(metric, 0.0) + value
    return total


def openPeriod(part):
    """The period of an installed part, or None."""
    periods = part.get("periods") or []
    if part.get("status") == INSTALLED and periods and periods[-1].get("to") is None:
        return periods[-1]
    return None


def partValues(part, counters):
    """A part's totals by metric: its closed periods plus the open one up to counters."""
    totals = {}
    for period in part.get("periods") or []:
        if period.get("to") is not None:
            addMetrics(totals, period.get("metrics"))
    current = openPeriod(part)
    if current is not None and counters is not None:
        addMetrics(
            totals, periodMetrics(current["place"], counters, current.get("baseline"))
        )
    return totals


def periodHistory(part, parts):
    """Where each install period of a part ended: [{out, replacedBy}], one per period.

    out is the stored destination (stock, retired, moved); periods closed before it
    was stored take it from what followed: an own install at the same moment is a
    move, the last period ends in the part's status now, else it stays None.
    replacedBy is the part installed at the same place at the moment it left.
    """
    periods = part.get("periods") or []
    result = []
    for index, period in enumerate(periods):
        end = period.get("to")
        if end is None:
            result.append({"out": None, "replacedBy": None})
            continue
        out = period.get("out")
        if out not in PERIOD_OUTS:
            out = None
            following = periods[index + 1] if index + 1 < len(periods) else None
            if following is not None and sameMoment(following.get("from"), end):
                out = MOVED
            elif following is None and part.get("status") in OUT_STATES:
                out = part["status"]
        result.append({"out": out, "replacedBy": _replacedBy(part, period, end, parts)})
    return result


def _replacedBy(part, period, end, parts):
    for other in parts or []:
        if other.get("id") == part.get("id"):
            continue
        for candidate in other.get("periods") or []:
            if candidate.get("place") == period.get("place") and sameMoment(
                candidate.get("from"), end
            ):
                return other["id"]
    return None


def sameMoment(a, b):
    """Whether two Unix times are one swap or move."""
    return _isNumber(a) and _isNumber(b) and abs(a - b) <= SAME_MOMENT


def shownMetrics(part, totals):
    """The metrics a part counted, at its place now or before, in display order."""
    return [metric for metric in METRICS if metric in (totals or {})]


def lastPlace(part):
    """Return the place of a part's last period, or None."""
    periods = part.get("periods") or []
    return periods[-1].get("place") if periods else None


def withPartMetrics(counters, parts):
    """A copy of counters with "partMetrics": the totals of every part by id."""
    if counters is None:
        return None
    result = dict(counters)
    result["partMetrics"] = {
        str(part["id"]): partValues(part, counters) for part in parts or []
    }
    return result


def taskKeys(parts, counters=None):
    """The part counters a task may use: what stocked and installed parts count.

    A spare never installed counts nothing yet, so it offers none.
    """
    keys = []
    for part in parts or []:
        if part.get("status") == RETIRED:
            continue
        totals = partValues(part, counters)
        keys += [partKey(part["id"], metric) for metric in METRICS if metric in totals]
    return keys


def rateKeys(parts):
    """Part counter -> counter key of its place, for every installed part."""
    result = {}
    for part in parts or []:
        if part.get("status") != INSTALLED:
            continue
        for metric, key in placeMetrics(part.get("place")):
            result[partKey(part["id"], metric)] = key
    return result


def jobParts(parts, baseline, final):
    """What a print added to every part installed at its end, by place metric."""
    result = []
    heads = len((final or {}).get("toolChanges") or [])
    for part in parts or []:
        if part.get("status") != INSTALLED:
            continue
        added = {}
        for metric, key in placeMetrics(part.get("place")):
            if not isHeadMetric(part.get("place"), metric, heads):
                continue
            after = counterValue(final, key)
            if after is None:
                continue
            before = counterValue(baseline, key) or 0.0
            value = max(after - before, 0.0)
            if value > 0:
                added[metric] = value
        if added:
            entry = {
                "id": part["id"],
                "name": part["name"],
                "ref": part.get("ref") or "",
                "place": part.get("place"),
                "metrics": added,
            }
            cost = jobCost(part, partValues(part, final), added)
            if cost is not None:
                entry["cost"] = round(cost, 4)
            result.append(entry)
    return result


def jobPartsCost(entries):
    """The summed cost of the parts of a job report, None when none has a cost."""
    costs = [entry["cost"] for entry in entries or [] if "cost" in entry]
    return round(sum(costs), 4) if costs else None


# ~~ quantity


def partQuantity(part):
    """The pieces of a part entry, at least one."""
    return max(int(part.get("quantity") or 1), 1)


def quantityErrors(part):
    """Why a part (as it would be stored) cannot have its quantity; empty if it can.

    Only unused parts are alike; a build plate is found by its number.
    """
    if partQuantity(part) == 1:
        return []
    if not isUnused(part):
        return ["Only a part never installed takes a quantity above 1"]
    if part.get("bedTypes"):
        return ["A build plate takes no quantity above 1; add each plate on its own"]
    return []


def isUnused(part):
    """Whether a part was never installed, so it is like any other of its kind."""
    return part.get("status") != INSTALLED and not part.get("periods")


def isSameKind(part, other):
    """Whether two parts have the same name and part number, whatever the case."""
    return all(
        (part.get(name) or "").strip().lower() == (other.get(name) or "").strip().lower()
        for name in ("name", "ref")
    )


def sparesOf(part, parts):
    """The stock entries of parts with unused pieces of part's kind, no build plates."""
    return [
        spare
        for spare in parts
        if spare.get("status") == STOCK
        and isUnused(spare)
        and not spare.get("bedTypes")
        and isSameKind(spare, part)
    ]


def sparesErrors(part, spares):
    """Why the spares (sparesOf) of a part cannot be set with it; empty if they can."""
    if isUnused(part):
        return ["An unused part takes a quantity, not a number of spares"]
    if part.get("bedTypes"):
        return ["A build plate takes no number of spares; add each plate on its own"]
    if len(spares) > 1:
        return ["The spares are in several entries; change the quantity of one of them"]
    return []


def morePlacesErrors(part):
    """Why further pieces of a part cannot be installed with it; empty if they can."""
    if part.get("status") != INSTALLED:
        return ["Only an installed part takes further installed pieces"]
    if part.get("bedTypes"):
        return ["A build plate takes no further pieces; add each plate on its own"]
    return []


def splitPart(part):
    """One piece of a stock entry as a new part, without where it goes."""
    return {**{name: part.get(name) for name in SPLIT_FIELDS}, "quantity": 1}


# ~~ costs


def hasCost(part):
    """Whether a part has a price and an expected life to spread it over."""
    return (
        _isNumber(part.get("price"))
        and _isNumber(part.get("lifetime"))
        and part["lifetime"] > 0
        and part.get("lifetimeMetric") in METRICS
    )


def wearCost(part, before, after):
    """The share of a part's price used between two values of its life metric.

    The price is spread evenly over the expected life; use beyond it costs nothing,
    so the costs of a part never add up to more than its price. None without a
    price or an expected life.
    """
    if not hasCost(part):
        return None
    life = part["lifetime"]
    before = min(max(before or 0.0, 0.0), life)
    after = min(max(after or 0.0, 0.0), life)
    return part["price"] * max(after - before, 0.0) / life


def jobCost(part, totals, added):
    """The cost of one print for a part: its life metric's use during the print.

    totals are the part's totals at the print's end, added what the print counted.
    """
    if not hasCost(part):
        return None
    metric = part["lifetimeMetric"]
    after = (totals or {}).get(metric) or 0.0
    during = (added or {}).get(metric) or 0.0
    return wearCost(part, after - during, after)


def writtenOff(part, totals):
    """How far a part is used up: {share 0..1, value left}, None without costs."""
    if not hasCost(part):
        return None
    used = (totals or {}).get(part["lifetimeMetric"]) or 0.0
    share = min(max(used / part["lifetime"], 0.0), 1.0)
    return {"share": share, "left": part["price"] * (1.0 - share)}


# ~~ input checks


def validatePart(data, places=None, now=None, isNew=False, guides=None):
    """Checks a submitted part; returns name, ref, the note fields, bedTypes, guides,
    quantity and the purchase fields (validatePurchase).

    A new part also takes where it goes: place (None keeps it in stock) and
    installedAt, the Unix time it was installed (defaults to now, never later).
    spares, if sent, are the unused pieces of the part's kind to have in stock;
    morePlaces, if sent, where further pieces are installed, since the same date. A
    changed part takes installedAt as its corrected date and moreInstalledAt, the date of
    the further pieces.
    guides is the set of existing guide ids, None skips that check.
    """
    if not isinstance(data, dict):
        raise PartValidationError(["The part must be a JSON object"])
    errors = []
    name = data.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        errors.append("A name is required")
    elif len(name) > NAME_MAX_LENGTH:
        errors.append("The name is longer than {} characters".format(NAME_MAX_LENGTH))
    ref = data.get("ref")
    if ref is None:
        ref = ""
    if not isinstance(ref, str):
        errors.append("The part number or link must be text")
        ref = ""
    ref = ref.strip()
    if len(ref) > REF_MAX_LENGTH:
        errors.append(
            "The part number or link is longer than {} characters".format(REF_MAX_LENGTH)
        )
    notes, notesDelta, notesHtml = validateNote(
        data, "notes", "notesDelta", "notesHtml", "notes", errors
    )
    fields = {
        "name": name,
        "ref": ref,
        "notes": notes,
        "notesDelta": notesDelta,
        "notesHtml": notesHtml,
    }
    # Left as it is when a change does not send it.
    if isNew or "bedTypes" in data:
        fields["bedTypes"] = validateBedTypes(data.get("bedTypes"), errors)
    if isNew or "guides" in data:
        fields["guides"] = validateGuideIds(data.get("guides"), errors, guides)
    if isNew or "quantity" in data:
        fields["quantity"] = validateQuantity(data.get("quantity"), errors)
    if data.get("spares") is not None:
        fields["spares"] = validateQuantity(
            data["spares"], errors, name="number of spares", least=0
        )
    more = validateMorePlaces(data.get("morePlaces"), places or [], errors)
    if more:
        fields["morePlaces"] = more
    fields.update(validatePurchase(data, isNew, now, errors))
    installedAt = data.get("installedAt")
    if isNew:
        place = data.get("place") or None
        if place is not None and (
            not isinstance(place, str) or place not in (places or [])
        ):
            errors.append("Unknown place: {}".format(place))
            place = None
        if place is None and installedAt is not None:
            errors.append("Only an installed part takes an installation date")
            installedAt = None
        fields["place"] = place
        fields["installedAt"] = _installedAt(installedAt, now, errors)
    else:
        if installedAt is not None:
            fields["installedAt"] = _installedAt(installedAt, now, errors)
        if more:
            fields["moreInstalledAt"] = _installedAt(
                data.get("moreInstalledAt"), now, errors
            )
    if errors:
        raise PartValidationError(errors)
    return fields


def validateMorePlaces(value, places, errors):
    """The places of further pieces: a list of known ones, empty when missing."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MORE_PLACES_MAX:
        errors.append(
            "The further places must be a list of at most {}".format(MORE_PLACES_MAX)
        )
        return []
    unknown = [
        place for place in value if not isinstance(place, str) or place not in places
    ]
    errors.extend("Unknown place: {}".format(place) for place in unknown)
    return [] if unknown else value


def validateQuantity(value, errors, name="quantity", least=1):
    """The pieces of a part entry: a whole number from least on, 1 when missing.

    name is what an error calls it.
    """
    if value is None:
        return 1
    if (
        isinstance(value, bool)
        or not isinstance(value, numbers.Integral)
        or not least <= value <= QUANTITY_MAX
    ):
        errors.append(
            "The {} must be a whole number from {} to {}".format(
                name, least, QUANTITY_MAX
            )
        )
        return least
    return int(value)


def validatePurchase(data, isNew, now, errors):
    """The purchase fields of a part that data sends (all for a new part).

    vendor is text, purchasedAt a Unix time not in the future, price a sum of at
    least zero; lifetime (above zero) and lifetimeMetric come as a pair. Empty values
    clear a field.
    """
    fields = {}
    if isNew or "vendor" in data:
        vendor = data.get("vendor")
        if vendor is None:
            vendor = ""
        if not isinstance(vendor, str):
            errors.append("The vendor must be text")
            vendor = ""
        vendor = vendor.strip()
        if len(vendor) > VENDOR_MAX_LENGTH:
            errors.append(
                "The vendor is longer than {} characters".format(VENDOR_MAX_LENGTH)
            )
        fields["vendor"] = vendor
    if isNew or "purchasedAt" in data:
        purchasedAt = _optionalNumber(data.get("purchasedAt"))
        if purchasedAt is False or (purchasedAt is not None and purchasedAt <= 0):
            errors.append("The purchase date must be a Unix timestamp")
            purchasedAt = None
        elif purchasedAt is not None and now is not None and purchasedAt > now + 60:
            errors.append("The purchase date lies in the future")
            purchasedAt = None
        fields["purchasedAt"] = purchasedAt
    if isNew or "price" in data:
        price = _optionalNumber(data.get("price"))
        if price is False or (price is not None and not 0 <= price <= PRICE_MAX):
            errors.append("The price must be a number from 0 to {:.0f}".format(PRICE_MAX))
            price = None
        fields["price"] = price
    if isNew or "lifetime" in data or "lifetimeMetric" in data:
        lifetime = _optionalNumber(data.get("lifetime"))
        metric = data.get("lifetimeMetric") or None
        if lifetime is False or (lifetime is not None and lifetime <= 0):
            errors.append("The expected life must be a number above 0")
            lifetime = None
        if lifetime is None:
            metric = None
        elif metric not in METRICS:
            errors.append("The expected life needs a counter")
            metric = None
        fields["lifetime"] = lifetime
        fields["lifetimeMetric"] = metric
    return fields


def _optionalNumber(value):
    """A number as float, None for no value, False for anything else."""
    if value is None or value == "":
        return None
    if not _isNumber(value):
        return False
    return float(value)


def validateBedTypes(value, errors):
    """The plate types of a part: trimmed text, each once (case ignored)."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        errors.append("The plate types must be a list of text")
        return []
    result = []
    seen = set()
    for item in value:
        item = item.strip()
        if not item or item.casefold() in seen:
            continue
        if len(item) > BED_TYPE_MAX_LENGTH:
            errors.append(
                "A plate type is longer than {} characters".format(BED_TYPE_MAX_LENGTH)
            )
            continue
        seen.add(item.casefold())
        result.append(item)
    if len(result) > BED_TYPES_MAX:
        errors.append("A part takes at most {} plate types".format(BED_TYPES_MAX))
    return result


def validateInstall(data, places, now=None):
    """Checks an install request: place, the part it replaces and where that goes,
    and installedAt, the Unix time a part from stock was installed (None: now)."""
    if not isinstance(data, dict):
        raise PartValidationError(["The request must be a JSON object"])
    errors = []
    place = data.get("place")
    if not isinstance(place, str) or place not in (places or []):
        errors.append("Unknown place: {}".format(place))
    replaces = _optionalId(data.get("replaces"), "replaced part", errors)
    replacedTo = data.get("replacedTo", RETIRED)
    if replacedTo not in OUT_STATES:
        errors.append("The replaced part goes to stock or is retired")
    moveTasks = data.get("moveTasks", replacedTo == RETIRED)
    if not isinstance(moveTasks, bool):
        errors.append("moveTasks must be true or false")
        moveTasks = False
    installedAt = _installedAt(data.get("installedAt"), now, errors)
    if errors:
        raise PartValidationError(errors)
    return {
        "place": place,
        "replaces": replaces,
        "replacedTo": replacedTo,
        "moveTasks": moveTasks and replaces is not None,
        "installedAt": installedAt,
    }


def _installedAt(value, now, errors):
    """An installation date as a Unix timestamp, not in the future; None stays None."""
    if value is None:
        return None
    if not _isNumber(value) or value <= 0:
        errors.append("The installation date must be a Unix timestamp")
        return None
    if now is not None and value > now + 60:
        errors.append("The installation date lies in the future")
        return None
    return float(value)


def validateRemove(data):
    """Checks a remove request: the part goes to stock or is retired."""
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise PartValidationError(["The request must be a JSON object"])
    to = data.get("to", STOCK)
    if to not in OUT_STATES:
        raise PartValidationError(["A part goes to stock or is retired"])
    return {"to": to}


def validateSwap(data):
    """Checks the part swap of a done task: out, in (a part id or "new") and outTo."""
    if not isinstance(data, dict):
        raise PartValidationError(["The part swap must be a JSON object"])
    errors = []
    out = _optionalId(data.get("out"), "replaced part", errors)
    if out is None and not errors:
        errors.append("The part swap needs the replaced part")
    newPart = data.get("in")
    if newPart != "new":
        newPart = _optionalId(newPart, "new part", errors)
        if newPart is None and len(errors) == 0:
            errors.append("The part swap needs the new part")
    outTo = data.get("outTo", RETIRED)
    if outTo not in OUT_STATES:
        errors.append("The replaced part goes to stock or is retired")
    if errors:
        raise PartValidationError(errors)
    return {"out": out, "in": newPart, "outTo": outTo}


def _optionalId(value, label, errors):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        errors.append("The {} must be a part id".format(label))
        return None
    text = str(value)
    if not text.isdigit() or int(text) <= 0:
        errors.append("The {} must be a part id".format(label))
        return None
    return int(text)


def _isNumber(value):
    return (
        isinstance(value, numbers.Real)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
