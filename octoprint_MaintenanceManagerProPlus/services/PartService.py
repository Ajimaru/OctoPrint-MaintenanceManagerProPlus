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
    openPeriod,
    partQuantity,
    partValues,
    periodHistory,
    periodMetrics,
    placesFrom,
    quantityErrors,
    shownMetrics,
    splitPart,
    validateInstall,
    validatePart,
    validateRemove,
    validateSwap,
    writtenOff,
)
from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    availableCounters,
    triggerValues,
)


class PartNotFound(KeyError):
    """This instance has no part with that id."""


class PartsReadOnly(RuntimeError):
    """The stored counters could not be read, so no part can be stored."""


class PartStateError(ValueError):
    """The part cannot do that in its state; messages says why."""

    def __init__(self, messages):
        super().__init__("; ".join(messages))
        self.messages = list(messages)


class PartService:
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

    # ~~ reading

    def records(self):
        """Every part, oldest first."""
        with self._lock:
            return [self._parts[partId] for partId in sorted(self._parts)]

    def get(self, partId):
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
        if counters is None:
            counters = self._tracking.getCounters()
        return partutils.taskKeys(self.records(), counters)

    def rateKeys(self):
        return partutils.rateKeys(self.records())

    def places(self, counters=None):
        """Where a part can go: what the printer setup counts (else every counter),
        plus where parts are installed now."""
        active = self._activeCounters()
        if active is None:
            if counters is None:
                counters = self._tracking.getCounters()
            active = availableCounters(counters)
        places = placesFrom(active)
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
        """Adds a part, in stock or installed at a place, maybe since a past date."""
        self._requireWritable()
        counters = self._tracking.getCounters()
        now = self._clock()
        fields = validatePart(
            data, self.places(counters), now=now, isNew=True, guides=self._guideIds()
        )
        place = fields.pop("place")
        installedAt = fields.pop("installedAt")
        errors = quantityErrors({**fields, "status": INSTALLED if place else STOCK})
        if errors:
            raise PartStateError(errors)
        with self._writeLock:
            if place is None:
                part = self._database.createPart(
                    {**fields, "status": STOCK, "periods": []}
                )
            else:
                since = installedAt if installedAt is not None else now
                baseline = (
                    self._baselineAt(since, counters)
                    if installedAt is not None
                    else triggerValues(counters)
                )
                part = self._database.createPart(
                    {
                        **fields,
                        "status": INSTALLED,
                        "place": place,
                        "periods": [
                            {
                                "place": place,
                                "from": since,
                                "to": None,
                                "baseline": baseline,
                            }
                        ],
                    }
                )
            self._store([part])
        self._logger.info(
            "Part #%s %r added%s",
            part["id"],
            part["name"],
            " at %s" % place if place else " to stock",
        )
        self._changed()
        return part

    def update(self, partId, data):
        """Changes a part's name, part number, notes, quantity and purchase data."""
        self._requireWritable()
        fields = validatePart(data, now=self._clock(), guides=self._guideIds())
        with self._writeLock:
            current = self._require(partId)
            errors = quantityErrors({**current, **fields})
            if errors:
                raise PartStateError(errors)
            part = self._database.updatePart(partId, fields)
            if part is None:
                self._forget(partId)
                raise PartNotFound(partId)
            self._store([part])
        self._changed()
        return part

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
        """_leave at a past moment: the open period ends with the flat counters of then."""
        periods = list(part["periods"])
        period = openPeriod(part)
        if period is not None:
            baseline = period.get("baseline") or {}
            heads = len((counters or {}).get("toolChanges") or [])
            periods[-1] = {
                "place": period.get("place"),
                "from": period.get("from"),
                "to": at,
                "out": status if status in PERIOD_OUTS else None,
                "delta": {
                    key: max(value - (baseline.get(key) or 0.0), 0.0)
                    for key, value in values.items()
                },
                "metrics": flatPeriodMetrics(
                    period.get("place"), values, baseline, heads
                ),
            }
        return {"status": status, "place": None, "periods": periods}

    def _leave(self, part, status, counters, now):
        periods = list(part["periods"])
        if openPeriod(part) is not None:
            periods[-1] = self._closed(periods[-1], counters, now, status)
        return {"status": status, "place": None, "periods": periods}

    @staticmethod
    def _closed(period, counters, now, out=None):
        # The full difference stays, so the period can be read for other metrics later.
        baseline = period.get("baseline") or {}
        values = triggerValues(counters)
        delta = {
            key: max(value - (baseline.get(key) or 0.0), 0.0)
            for key, value in values.items()
        }
        return {
            "place": period.get("place"),
            "from": period.get("from"),
            "to": now,
            "out": out if out in PERIOD_OUTS else None,
            "delta": delta,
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
    "PartsReadOnly",
]
