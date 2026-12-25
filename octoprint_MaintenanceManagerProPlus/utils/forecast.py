"""When maintenance tasks fall due: average use per day and the projected dates."""

from datetime import datetime, timedelta

from octoprint_MaintenanceManagerProPlus.utils.tasks import (
    STATUS_DUE,
    flatValue,
    isNumber,
)

DAY = 86400.0
# The average use is taken over this many days ...
WINDOW_DAYS = 30
# ... or over the stored days once they span at least this many ...
MIN_WINDOW_DAYS = 7
# ... else over the whole tracking time, once it spans this many. A counter that came
# later is averaged from its first stored day, once that is as long ago.
MIN_LIFETIME_DAYS = 1

BASIS_RECENT = "recent"
BASIS_LIFETIME = "lifetime"


def windowStart(now):
    """Start of the averaging window: local midnight WINDOW_DAYS days before today.

    Starting at midnight keeps every save of that day after the start.
    """
    today = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=WINDOW_DAYS)).timestamp()


def usageRates(current, baseline, trackingStarted, now, start):
    """Average use per day of each trigger counter.

    current maps trigger keys to their values now. baseline is the stored state
    at the window start ({"updated": Unix timestamp, "counters": {...}, "added":
    {key: {"updated", "value"}} for counters first stored after it}) or None;
    start is the window start, trackingStarted a Unix timestamp or None.
    Returns key -> {"perDay", "days", "basis"}; a counter without enough data is left out.
    """
    since = None
    added = (baseline or {}).get("added") or {}
    if baseline is not None:
        # A row from before the window holds the values at its start; a later one
        # holds its own.
        since = max(baseline["updated"], start)
        if now - since < MIN_WINDOW_DAYS * DAY:
            since = None
    lifetime = (
        isNumber(trackingStarted) and now - trackingStarted >= MIN_LIFETIME_DAYS * DAY
    )

    rates = {}
    for key, value in current.items():
        if not isNumber(value):
            continue
        if key in added:
            first = added[key]
            if now - first["updated"] < MIN_LIFETIME_DAYS * DAY:
                continue
            used = value - first["value"]
            days = (now - first["updated"]) / DAY
            basis = BASIS_RECENT
        elif since is not None:
            # A counter missing from the row started later, so from zero.
            used = value - (flatValue(baseline["counters"], key) or 0.0)
            days = (now - since) / DAY
            basis = BASIS_RECENT
        elif lifetime:
            used = value
            days = (now - trackingStarted) / DAY
            basis = BASIS_LIFETIME
        else:
            continue
        rates[key] = {
            # A counter that went back (reset) counts as unused.
            "perDay": max(0.0, used) / days,
            "days": round(days, 1),
            "basis": basis,
        }
    return rates


def taskForecast(task, state, rates, now):
    """When an open task falls due.

    task holds counter, interval, intervalDays and since (Unix timestamp); state is
    its due state (utils/tasks.py taskState), rates come from usageRates. The day
    interval gives an exact date, the counter interval one projected from its
    average use; the earlier one counts. dueSince is the day date of a task that
    is due on its days.
    """
    daysDueAt = None
    if task.get("intervalDays"):
        daysDueAt = task["since"] + task["intervalDays"] * DAY

    counterDueAt = None
    counterPart = (state or {}).get("counter")
    if (
        counterPart
        and not counterPart.get("disabled")
        and isNumber(counterPart.get("used"))
        and task.get("interval")
    ):
        left = task["interval"] - counterPart["used"]
        rate = rates.get(task.get("counter")) or {}
        if left <= 0:
            counterDueAt = now
        elif isNumber(rate.get("perDay")) and rate["perDay"] > 0:
            counterDueAt = now + left / rate["perDay"] * DAY

    candidates = []
    if daysDueAt is not None:
        candidates.append((daysDueAt, "days", False))
    if counterDueAt is not None:
        candidates.append((counterDueAt, "counter", counterDueAt > now))
    dueAt, trigger, projected = min(candidates) if candidates else (None, None, False)

    due = (state or {}).get("status") == STATUS_DUE
    return {
        "dueAt": dueAt,
        "trigger": trigger,
        "projected": projected and not due,
        "dueSince": daysDueAt
        if due and daysDueAt is not None and daysDueAt <= now
        else None,
        "daysDueAt": daysDueAt,
        "counterDueAt": counterDueAt,
    }
