"""Tracked parts: stock, installs and removals, and what each part counted."""

import logging
import threading
import time
from contextlib import contextmanager
from datetime import datetime

from octoprint_MaintenanceManagerProPlus.DatabaseManager import DatabaseUnavailable
from octoprint_MaintenanceManagerProPlus.utils import parts as partutils
from octoprint_MaintenanceManagerProPlus.utils.buildplate import (
    installedPlates,
    platePlace,
)
from octoprint_MaintenanceManagerProPlus.utils.parts import (
    INSTALLED,
    MOVED,
    PERIOD_OUTS,
    RETIRED,
    STOCK,
    PartValidationError,
    flatPeriodMetrics,
    lastPlace,
    morePlacesErrors,
    openPeriod,
    parsePartKey,
    partQuantity,
    partValues,
    periodHistory,
    periodMetrics,
    placesFrom,
    quantityErrors,
    sameMoment,
    shownMetrics,
    sparesErrors,
    sparesOf,
    splitPart,
    validateInstall,
    validatePart,
    validateRemove,
    validateSwap,
    writtenOff,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    availableCounters,
    flatDifference,
    flatValue,
    triggerValues,
)

# Tasks named in the message that they count on parts.
TASKS_NAMED = 10


class PartNotFound(KeyError):
    """This instance has no part with that id."""


class PartsReadOnly(RuntimeError):
    """The stored counters could not be read, so no part can be stored."""


class PartStateError(ValueError):
    """The part cannot do that in its state; messages says why."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


class PartsInUse(PartStateError):
    """Open tasks count on the parts that would go."""


class PartService:
    """Keep the tracked parts (nozzles, belts, plates, ...) and their usage."""

    def __init__(
        self,
        plugin,
        database,
        trackingService,
        taskService=None,
        logger=None,
        clock=time.time,
    ):
        self._plugin = plugin
        self._database = database
        self._tracking = trackingService
        self._tasks = taskService
        self._logger = logger or logging.getLogger(__name__)
        self._clock = clock
        # Guards the parts in memory; never held while calling out.
        self._lock = threading.RLock()
        # Serialises every change, a done task with a part swap included.
        self._writeLock = threading.RLock()
        self._parts = {}
        self.loaded = False

    def initialize(self):
        """Load the stored parts from the database."""
        with self._lock:
            try:
                parts = self._database.loadParts()
            except DatabaseUnavailable as error:
                self._logger.warning("The tracked parts are not loaded yet: %s", error)
                return
            except Exception:
                self._logger.exception("Could not read the tracked parts")
                return
            self._parts = {part["id"]: part for part in parts}
            self.loaded = True
            return True

    @property
    def writeLock(self):
        """Held while the rows of the parts are replaced, so nobody changes one. Comes
        before the tasks' one."""
        return self._writeLock

    # ~~ reading

    def records(self):
        """Every part, oldest first."""
        with self._lock:
            return [self._parts[partId] for partId in sorted(self._parts)]

    def get(self, partId):
        """Return a part by id, or None if it does not exist."""
        with self._lock:
            return self._parts.get(int(partId))

    def counts(self, partId):
        """Whether tasks can count on the part: it exists and is not retired."""
        part = self.get(partId)
        return part is not None and part["status"] != RETIRED

    def withMetrics(self, counters):
        """counters with the totals of every part ("partMetrics")."""
        return partutils.withPartMetrics(counters, self.records())

    def metrics(self, counters):
        """The totals of every part, by id (a string)."""
        return {str(part["id"]): partValues(part, counters) for part in self.records()}

    def taskKeys(self, counters=None):
        """Return the part counters a task may use: those of stocked and installed
        parts.
        """
        if counters is None:
            counters = self._tracking.getCounters()
        return partutils.taskKeys(self.records(), counters)

    def rateKeys(self):
        """Map each installed part counter to the counter key of its place."""
        return partutils.rateKeys(self.records())

    def places(self, counters=None):
        """Where a part can go: what the printer setup counts (else every counter),
        plus where parts are installed now."""
        active = self._activeCounters()
        if active is None:
            if counters is None:
                counters = self._tracking.getCounters()
            active = availableCounters(counters)
        places = placesFrom(active, self._hasFilamentChanger())
        for part in self.records():
            place = part.get("place")
            if part["status"] == INSTALLED and place and place not in places:
                places.append(place)
        return places

    def info(self, counters=None):
        """Every part for the UI and the API, with its totals; dates as Unix time."""
        if counters is None:
            counters = self._tracking.getCounters()
        records = self.records()
        result = []
        for part in records:
            totals = partValues(part, counters)
            current = openPeriod(part)
            ends = periodHistory(part, records)
            result.append(
                {
                    "id": part["id"],
                    "name": part["name"],
                    "ref": part["ref"],
                    "notes": part["notes"],
                    "notesDelta": part["notesDelta"],
                    "notesHtml": part["notesHtml"],
                    "status": part["status"],
                    "place": part["place"],
                    "quantity": partQuantity(part),
                    "bedTypes": list(part.get("bedTypes") or []),
                    "guides": list(part.get("guides") or []),
                    "vendor": part.get("vendor") or "",
                    "purchasedAt": part.get("purchasedAt"),
                    "price": part.get("price"),
                    "lifetime": part.get("lifetime"),
                    "lifetimeMetric": part.get("lifetimeMetric"),
                    "writtenOff": writtenOff(part, totals),
                    "lastPlace": lastPlace(part),
                    "installedAt": current["from"] if current else None,
                    "added": part["created"].timestamp() if part.get("created") else None,
                    "periods": [
                        {
                            "place": period.get("place"),
                            "from": period.get("from"),
                            "to": period.get("to"),
                            "metrics": period.get("metrics")
                            if period.get("to") is not None
                            else periodMetrics(
                                period.get("place"), counters, period.get("baseline")
                            ),
                            "out": end["out"],
                            "replacedBy": end["replacedBy"],
                        }
                        for period, end in zip(part["periods"], ends)
                    ],
                    "totals": totals,
                    "metrics": shownMetrics(part, totals),
                }
            )
        return result

    def mqttInfo(self, counters):
        """(id, name, place, totals) of every installed part, for MQTT and HA."""
        return [
            (part["id"], part["name"], part["place"], partValues(part, counters))
            for part in self.records()
            if part["status"] == INSTALLED
        ]

    def installedAt(self, place):
        """The parts installed at a place, oldest first."""
        return [
            part
            for part in self.records()
            if part["status"] == INSTALLED and part["place"] == place
        ]

    # ~~ changes

    @contextmanager
    def writing(self):
        """Holds the write lock, for a done task that swaps a part."""
        self._requireWritable()
        with self._writeLock:
            yield

    def create(self, data):
        """Adds a part, in stock or installed at a place, maybe since a past date.

        morePlaces installs further pieces, each a part of its own. spares sets the
        unused pieces in stock next to an installed one, like update; a new entry takes
        the purchase date too, the pieces came together.
        """
        self._requireWritable()
        counters = self._tracking.getCounters()
        now = self._clock()
        fields = validatePart(
            data, self.places(counters), now=now, isNew=True, guides=self._guideIds()
        )
        place = fields.pop("place")
        installedAt = fields.pop("installedAt")
        more = fields.pop("morePlaces", [])
        spares = fields.pop("spares", None)
        with self._writeLock:
            new = {**fields, "status": INSTALLED if place else STOCK, "periods": []}
            plan = {"update": [], "create": new, "add": []}
            errors = quantityErrors(new)
            if more:
                errors += morePlacesErrors(new)
                self._planPieces(plan, new, more, installedAt, counters, now)
            if spares is not None:
                entries = sparesOf(new, self.records())
                errors += sparesErrors(new, entries)
                self._planSpares(plan, new, entries, spares)
            if errors:
                raise PartStateError(errors)
            if place is not None:
                new.update(self._installedSince(place, installedAt, counters, now))
            result = self._changeParts(plan)
            part = self._require(result["createdId"])
        self._logger.info(
            "Part #%s %r added%s%s",
            part["id"],
            part["name"],
            " at %s" % ", ".join([place, *more]) if place else " to stock",
            ", %d spare(s) in stock" % spares if spares is not None else "",
        )
        self._changed()
        return part

    def update(self, partId, data):
        """Changes a part's name, part number, notes, quantity and purchase data.

        morePlaces installs further pieces of an installed part, each a part of its
        own, since moreInstalledAt. installedAt corrects since when an installed part is
        in place. spares sets the unused pieces in stock of an installed or used part:
        their entry is added, changed or, at 0, deleted.
        """
        self._requireWritable()
        counters = self._tracking.getCounters()
        now = self._clock()
        fields = validatePart(
            data, self.places(counters), now=now, guides=self._guideIds()
        )
        installedAt = fields.pop("installedAt", None)
        moreInstalledAt = fields.pop("moreInstalledAt", None)
        more = fields.pop("morePlaces", [])
        spares = fields.pop("spares", None)
        with self._writeLock:
            current = self._require(partId)
            changed = {**current, **fields}
            errors = quantityErrors(changed)
            plan = {"update": [(current["id"], fields)], "add": []}
            if more:
                errors += morePlacesErrors(changed)
                self._planPieces(plan, changed, more, moreInstalledAt, counters, now)
            if installedAt is not None:
                errors += self._planStart(plan, current, installedAt, counters)
            if spares is not None:
                # The spares are those of the part as it was, also when it is renamed.
                entries = sparesOf(current, self.records())
                errors += sparesErrors(changed, entries)
                # When the new pieces were bought is not known.
                self._planSpares(plan, {**changed, "purchasedAt": None}, entries, spares)
            if errors:
                raise PartStateError(errors)
            result = self._changeParts(plan)
        if installedAt is not None:
            self._logger.info(
                "Part #%s %r: installed since %s",
                current["id"],
                changed["name"],
                datetime.fromtimestamp(installedAt).date(),
            )
        if more:
            self._logger.info(
                "Part #%s %r: further pieces at %s",
                current["id"],
                changed["name"],
                ", ".join(more),
            )
        if spares is not None:
            self._logger.info(
                "Part #%s %r: %d spare(s) in stock",
                current["id"],
                changed["name"],
                spares,
            )
        self._changed()
        return result["parts"][0]

    def delete(self, partId):
        """Deletes a part; its number is never given again."""
        self._requireWritable()
        counters = self._tracking.getCounters()
        with self._writeLock:
            current = self._require(partId)
            fields = {}
            if openPeriod(current) is not None:
                fields = self._leave(current, current["status"], counters, self._clock())
            if not self._database.deletePart(partId, fields):
                self._forget(partId)
                raise PartNotFound(partId)
            self._forget(partId)
        self._logger.info("Part #%s %r deleted", current["id"], current["name"])
        self._changed()
        return current

    def install(self, partId, data):
        """Installs a stocked part (or moves an installed one) at a place.

        It may replace a part installed there, which goes to stock or is retired;
        moveTasks hands the tasks on that part's counters to this one. From an entry
        with several pieces one is split off as a new part.
        """
        self._requireWritable()
        counters = self._tracking.getCounters()
        now = self._clock()
        fields = validateInstall(data, self.places(counters), now=now)
        installedAt = fields["installedAt"]
        with self._writeLock:
            part = self._require(partId)
            errors = []
            if part["status"] == RETIRED:
                errors.append("A retired part goes back to stock before it is installed")
            elif part["status"] == INSTALLED and part["place"] == fields["place"]:
                errors.append("The part is installed there already")
            # A past date: both sides of the swap are taken at the counters of that day.
            past = None
            dropped = 0
            if installedAt is not None:
                past = self._baselineAt(installedAt, counters)
                # Installs of the part since that date are covered by this one, as
                # is one at the same place that ran on that date (a date corrected).
                kept = [
                    period
                    for period in part["periods"]
                    if (period.get("from") or 0) < installedAt
                    and not (
                        (period.get("to") or 0) > installedAt
                        and period.get("place") == fields["place"]
                    )
                ]
                dropped = len(part["periods"]) - len(kept)
                if part["status"] != STOCK:
                    errors.append("Only a part from stock takes an installation date")
                elif kept and (kept[-1].get("to") or 0) > installedAt:
                    errors.append(
                        "The part was still installed elsewhere on the installation date"
                    )
                part = {**part, "periods": kept}
            plan = {"update": []}
            if fields["replaces"] is not None:
                replaced = self.get(fields["replaces"])
                if replaced is None:
                    raise PartNotFound(fields["replaces"])
                if replaced["id"] == part["id"]:
                    errors.append("A part cannot replace itself")
                elif (
                    replaced["status"] != INSTALLED
                    or replaced["place"] != fields["place"]
                ):
                    errors.append("The replaced part is not installed there")
                elif (
                    past is not None
                    and (openPeriod(replaced) or {}).get("from", 0) > installedAt
                ):
                    errors.append(
                        "The replaced part was installed after the installation date"
                    )
                elif past is not None:
                    plan["update"].append(
                        (
                            replaced["id"],
                            self._leaveAt(
                                replaced,
                                fields["replacedTo"],
                                past,
                                installedAt,
                                counters,
                            ),
                        )
                    )
                else:
                    plan["update"].append(
                        (
                            replaced["id"],
                            self._leave(replaced, fields["replacedTo"], counters, now),
                        )
                    )
                    if fields["moveTasks"]:
                        plan["retarget"] = (replaced["id"], part["id"])
            if errors:
                raise PartStateError(errors)
            if past is not None:
                entered = self._enterAt(part, fields["place"], past, installedAt)
            else:
                entered = self._enter(part, fields["place"], counters, now)
            self._planEnter(plan, part, entered)
            result = self._database.changeParts(plan)
            self._store(result["parts"])
            self._storeTasks(result["tasks"])
        self._logger.info(
            "Part #%s%s %r installed at %s%s%s",
            result["createdId"] or part["id"],
            " (from #%s)" % part["id"] if result["createdId"] else "",
            part["name"],
            fields["place"],
            " instead of #%s" % fields["replaces"] if fields["replaces"] else "",
            " since %s" % datetime.fromtimestamp(installedAt).date()
            if installedAt is not None
            else "",
        )
        if dropped:
            self._logger.info(
                "Part #%s: %d later install(s) replaced by the one since %s",
                part["id"],
                dropped,
                datetime.fromtimestamp(installedAt).date(),
            )
        self._changed()
        return result

    def remove(self, partId, data):
        """Takes a part out to stock or retires it; a retired part may return to stock."""
        self._requireWritable()
        counters = self._tracking.getCounters()
        fields = validateRemove(data)
        with self._writeLock:
            part = self._require(partId)
            if part["status"] == fields["to"]:
                raise PartStateError(
                    [
                        "The part is in stock already"
                        if fields["to"] == STOCK
                        else "The part is retired already"
                    ]
                )
            stored = self._database.updatePart(
                partId, self._leave(part, fields["to"], counters, self._clock())
            )
            if stored is None:
                self._forget(partId)
                raise PartNotFound(partId)
            self._store([stored])
        self._logger.info(
            "Part #%s %r %s",
            part["id"],
            part["name"],
            "retired" if fields["to"] == RETIRED else "back in stock",
        )
        self._changed()
        return stored

    def planSwap(self, data, counters, now):
        """The part plan of a done task that swaps a part; writes nothing.

        Returns (plan for the database, partSwap for the log entry). The new part
        takes the place of the old one; the tasks on the old part follow it.
        """
        fields = validateSwap(data)
        out = self.get(fields["out"])
        if out is None:
            raise PartNotFound(fields["out"])
        if out["status"] != INSTALLED:
            raise PartStateError(["The replaced part is not installed"])
        place = out["place"]
        plan = {"update": [(out["id"], self._leave(out, fields["outTo"], counters, now))]}
        if fields["in"] == "new":
            inPart = None
            # The same part again: it starts with the old one's purchase data.
            plan["create"] = {
                "name": out["name"],
                "ref": out["ref"],
                "vendor": out.get("vendor") or "",
                "price": out.get("price"),
                "lifetime": out.get("lifetime"),
                "lifetimeMetric": out.get("lifetimeMetric"),
                "bedTypes": list(out.get("bedTypes") or []),
                "status": INSTALLED,
                "place": place,
                "periods": [
                    {
                        "place": place,
                        "from": now,
                        "to": None,
                        "baseline": triggerValues(counters),
                    }
                ],
            }
            plan["retarget"] = (out["id"], None)
            inInfo = {"id": None, "name": out["name"]}
        else:
            inPart = self.get(fields["in"])
            if inPart is None:
                raise PartNotFound(fields["in"])
            if inPart["status"] != STOCK:
                raise PartStateError(["The new part is not in stock"])
            plan["retarget"] = (out["id"], inPart["id"])
            split = self._planEnter(
                plan, inPart, self._enter(inPart, place, counters, now)
            )
            # The id of a piece split off is known once it is stored.
            inInfo = {"id": None if split else inPart["id"], "name": inPart["name"]}
        swap = {
            "place": place,
            "outTo": fields["outTo"],
            "out": {"id": out["id"], "name": out["name"]},
            "in": inInfo,
        }
        return plan, swap

    def swapPlate(self, inId, baseline, at):
        """Installs the build plate a print asked for in place of the installed
        plates, which go to stock; both sides of the swap are taken at the print's
        start (baseline: its counters, at: its Unix time), so the print counts for
        the new plate. Tasks stay with their plates. Returns the plates taken out.
        """
        self._requireWritable()
        with self._writeLock:
            inPart = self._require(inId)
            if inPart["status"] != STOCK:
                raise PartStateError(["The plate is not in stock"])
            if partQuantity(inPart) > 1:
                # Each print would take another piece.
                raise PartStateError(["An entry with several pieces is no build plate"])
            out = [
                part
                for part in installedPlates(self.records())
                if part["id"] != inPart["id"]
            ]
            place = platePlace(out, self.places())
            plan = {
                "update": [
                    (part["id"], self._leave(part, STOCK, baseline, at)) for part in out
                ]
            }
            plan["update"].append(
                (inPart["id"], self._enter(inPart, place, baseline, at))
            )
            result = self._database.changeParts(plan)
            self._store(result["parts"])
        self._logger.info(
            "Build plate #%s %r installed at %s for the print%s",
            inPart["id"],
            inPart["name"],
            place,
            "".join(" instead of #%s" % part["id"] for part in out),
        )
        self._changed()
        return out

    def applyResult(self, result):
        """Takes the parts a done task with a part swap wrote."""
        if not result:
            return
        self._store(result["parts"])
        self._changed()

    # ~~ export and import

    def exportRecords(self):
        """Every part as a record of utils/csvdata.py."""
        fields = (
            "name",
            "ref",
            "status",
            "place",
            "vendor",
            "purchasedAt",
            "price",
            "lifetime",
            "lifetimeMetric",
            "bedTypes",
            "guides",
            "notes",
        )
        return [
            {
                **{name: part[name] for name in fields},
                "installedAt": (openPeriod(part) or {}).get("from"),
                "quantity": partQuantity(part),
            }
            for part in self.records()
        ]

    def importParts(self, records, replace=False):
        """Adds parts (checked records of utils/csvdata.py), all or none; replace deletes
        the parts there first, which open tasks must not count on."""
        self._requireWritable()
        counters = self._tracking.getCounters()
        now = self._clock()
        with self._writeLock:
            replaced = {}
            if replace:
                self._requireUnused()
                for part in self.records():
                    replaced[part["id"]] = (
                        self._leave(part, part["status"], counters, now)
                        if openPeriod(part) is not None
                        else {}
                    )
            parts = []
            for record in records:
                fields = {**record, "periods": []}
                installedAt = fields.pop("installedAt")
                if fields["status"] == INSTALLED:
                    fields.update(
                        self._installedSince(fields["place"], installedAt, counters, now)
                    )
                parts.append(fields)
            stored = self._database.importParts(parts, replaced)
            for partId in replaced:
                self._forget(partId)
            self._store(stored)
        self._logger.info(
            "%d part(s) imported%s",
            len(stored),
            " in place of the others" if replace else "",
        )
        self._changed()

    def _requireUnused(self):
        """Raises PartsInUse if open tasks count on parts."""
        names = [
            task["name"]
            for task in (self._tasks.openStateInputs() if self._tasks is not None else [])
            if self.get((parsePartKey(task["counter"]) or (0,))[0]) is not None
        ]
        if names:
            shown = ", ".join(names[:TASKS_NAMED])
            if len(names) > TASKS_NAMED:
                shown += " ... and {} more".format(len(names) - TASKS_NAMED)
            raise PartsInUse(
                [
                    "The parts cannot be replaced while open tasks count on them: {}. "
                    "Delete these tasks or give them another counter first.".format(shown)
                ]
            )

    # ~~ helpers

    @staticmethod
    def _planEnter(plan, part, entered):
        """Adds installing part (entered: its fields there) to plan; True when one piece
        is split off an entry with several, which stays in stock with the others."""
        quantity = partQuantity(part)
        if quantity == 1:
            plan["update"].append((part["id"], entered))
            return False
        plan["update"].append((part["id"], {"quantity": quantity - 1}))
        plan["create"] = {**splitPart(part), **entered}
        if plan.get("retarget") is not None:
            plan["retarget"] = (plan["retarget"][0], None)
        return True

    @staticmethod
    def _planSpares(plan, part, entries, count):
        """Adds to plan that count spares of part are in stock; entries: those there."""
        if entries:
            if count == 0:
                plan["delete"] = [entries[0]["id"]]
            elif count != partQuantity(entries[0]):
                plan["update"].append((entries[0]["id"], {"quantity": count}))
        elif count:
            plan["add"].append(
                {**splitPart(part), "quantity": count, "status": STOCK, "periods": []}
            )

    def _planPieces(self, plan, part, places, installedAt, counters, now):
        """Adds to plan further installed pieces of part, one at each of places."""
        for place in places:
            plan["add"].append(
                {
                    **splitPart(part),
                    **self._installedSince(place, installedAt, counters, now),
                }
            )

    def _installedSince(self, place, installedAt, counters, now):
        """The fields of a new part installed at place since installedAt, None for now."""
        baseline = (
            self._baselineAt(installedAt, counters)
            if installedAt is not None
            else triggerValues(counters)
        )
        since = installedAt if installedAt is not None else now
        return {
            "status": INSTALLED,
            "place": place,
            "periods": [
                {"place": place, "from": since, "to": None, "baseline": baseline}
            ],
        }

    def _changeParts(self, plan):
        """Writes a plan of create or update and takes over what it changed."""
        try:
            result = self._database.changeParts(plan)
        except KeyError as error:
            self._forget(error.args[0])
            raise PartNotFound(error.args[0]) from error
        self._store(result["parts"])
        for partId in plan.get("delete") or []:
            self._forget(partId)
        self._storeTasks(result["tasks"])
        return result

    def _planStart(self, plan, part, at, counters):
        """Adds to plan (update: the part first) that an installed part is in place since
        at; returns why that cannot be.

        The moment it was installed moves as a whole: the part it replaced, or its own
        place before a move, ends then too.
        """
        current = openPeriod(part)
        if part["status"] != INSTALLED or current is None:
            return ["Only an installed part takes an installation date"]
        values = self._baselineAt(at, counters)
        changed = [
            (part, [*part["periods"][:-1], {**current, "from": at, "baseline": values}])
        ]
        changed += [
            (other, list(other["periods"]))
            for other in self.records()
            if other["id"] != part["id"]
        ]
        plan["shift"] = []
        for owner, periods in changed:
            own = owner is part
            for index, period in enumerate(periods):
                if period.get("to") is None:
                    continue
                if not sameMoment(period["to"], current.get("from")) or (
                    not own and period.get("place") != current.get("place")
                ):
                    if own and period["to"] > at:
                        return [
                            "The part was still installed elsewhere on the installation "
                            "date"
                        ]
                    continue
                following = periods[index + 1] if index + 1 < len(periods) else None
                if (period.get("from") or 0) >= at or (
                    not own and following and (following.get("from") or 0) < at
                ):
                    return [
                        "The installation date does not fit what was installed there "
                        "before"
                    ]
                periods[index] = self._endedAt(period, current, values, at, counters)
            if periods == owner["periods"]:
                continue
            if own:
                plan["update"][0][1]["periods"] = periods
            else:
                plan["update"].append((owner["id"], {"periods": periods}))
            before = partValues(owner, counters)
            after = partValues({**owner, "periods": periods}, counters)
            plan["shift"].append(
                (
                    owner["id"],
                    {
                        metric: after.get(metric, 0.0) - before.get(metric, 0.0)
                        for metric in {*before, *after}
                    },
                )
            )
        return []

    def _endedAt(self, period, following, values, at, counters):
        """A closed period that ends at the flat counters values instead of those the
        following period started with."""
        delta = period.get("delta")
        if delta is None:
            return {**period, "to": at}
        ended = following.get("baseline") or {}
        baseline = {
            key: (flatValue(ended, key) or 0.0) - (flatValue(delta, key) or 0.0)
            for key in {*ended, *delta}
        }
        return self._closedAt(
            {**period, "baseline": baseline}, period.get("out"), values, at, counters
        )

    def _enter(self, part, place, counters, now):
        # A part moved from another place closes its period there first.
        periods = list(part["periods"])
        if openPeriod(part) is not None:
            periods[-1] = self._closed(periods[-1], counters, now, MOVED)
        periods.append(
            {"place": place, "from": now, "to": None, "baseline": triggerValues(counters)}
        )
        return {"status": INSTALLED, "place": place, "periods": periods}

    @staticmethod
    def _enterAt(part, place, values, at):
        """_enter for a stocked part installed at a past moment (values: the flat
        counters of then)."""
        periods = list(part["periods"])
        periods.append({"place": place, "from": at, "to": None, "baseline": dict(values)})
        return {"status": INSTALLED, "place": place, "periods": periods}

    @staticmethod
    def _leaveAt(part, status, values, at, counters):
        """_leave at a past moment: the open period ends with the flat counters of
        then."""
        periods = list(part["periods"])
        period = openPeriod(part)
        if period is not None:
            periods[-1] = PartService._closedAt(period, status, values, at, counters)
        return {"status": status, "place": None, "periods": periods}

    @staticmethod
    def _closedAt(period, out, values, at, counters):
        """period closed at a past moment with the flat counters of then."""
        baseline = period.get("baseline")
        heads = len((counters or {}).get("toolChanges") or [])
        return {
            "place": period.get("place"),
            "from": period.get("from"),
            "to": at,
            "out": out if out in PERIOD_OUTS else None,
            "delta": flatDifference(values, baseline),
            "metrics": flatPeriodMetrics(period.get("place"), values, baseline, heads),
        }

    def _leave(self, part, status, counters, now):
        periods = list(part["periods"])
        if openPeriod(part) is not None:
            periods[-1] = self._closed(periods[-1], counters, now, status)
        return {"status": status, "place": None, "periods": periods}

    @staticmethod
    def _closed(period, counters, now, out=None):
        # The full difference stays, so the period can be read for other metrics later.
        baseline = period.get("baseline")
        return {
            "place": period.get("place"),
            "from": period.get("from"),
            "to": now,
            "out": out if out in PERIOD_OUTS else None,
            "delta": flatDifference(triggerValues(counters), baseline),
            "metrics": periodMetrics(period.get("place"), counters, baseline),
        }

    def _baselineAt(self, since, counters):
        """The counters at a past moment: the last day saved before that day.

        Before the tracking start, or with nothing saved before, everything counts.
        """
        started = counters.get("trackingStarted")
        moment = datetime.fromtimestamp(since).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        if started is not None and moment <= started:
            return {}
        try:
            return self._database.loadUsageBefore(moment) or {}
        except Exception:
            self._logger.exception("Could not read the counters of %s", moment.date())
            return {}

    def storeParts(self, parts):
        """Takes parts changed elsewhere (a deleted guide taken off them)."""
        self._store(parts)

    def _guideIds(self):
        guides = getattr(self._plugin, "guideService", None)
        return guides.ids() if guides is not None else None

    def _hasFilamentChanger(self):
        has = getattr(self._plugin, "hasFilamentChanger", None)
        return has() if has is not None else True

    def _activeCounters(self):
        active = getattr(self._plugin, "activeCounters", None)
        return active() if active is not None else None

    def _require(self, partId):
        part = self.get(partId)
        if part is None:
            raise PartNotFound(partId)
        return part

    def _store(self, parts):
        with self._lock:
            for part in parts:
                self._parts[part["id"]] = part

    def _forget(self, partId):
        with self._lock:
            self._parts.pop(int(partId), None)

    def _storeTasks(self, tasks):
        if tasks and self._tasks is not None:
            self._tasks.storeTasks(tasks)

    def _requireWritable(self):
        if getattr(self._tracking, "readOnly", False):
            raise PartsReadOnly()

    def _changed(self):
        self._tracking.requestPush()
        self._tracking.republish()
        push = getattr(self._plugin, "push_parts", None)
        if push is not None:
            try:
                push()
            except Exception:
                self._logger.exception("Sending the parts to the browsers failed")


__all__ = [
    "PartNotFound",
    "PartService",
    "PartStateError",
    "PartValidationError",
    "PartsInUse",
    "PartsReadOnly",
]
