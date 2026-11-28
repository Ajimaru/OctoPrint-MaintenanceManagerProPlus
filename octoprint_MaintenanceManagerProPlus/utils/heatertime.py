"""On-time of the heaters, added up from OctoPrint's temperature updates."""

import re

# OctoPrint's heater names; other keys ("time", custom sensors) are not heaters.
HEATER_NAME = re.compile(r"^(bed|chamber|tool\d+)$")


def profileHeaters(profile):
    """The heaters a printer profile declares, as OctoPrint's temperature tab shows them.

    Connectors also report heaters a printer lacks, so only these are counted.
    Returns None without a profile, which counts every reported heater.
    """
    if not profile:
        return None
    extruder = profile.get("extruder") or {}
    try:
        count = max(1, int(extruder.get("count", 1)))
    except (TypeError, ValueError):
        count = 1
    if extruder.get("sharedNozzle"):
        count = 1
    heaters = {"tool{}".format(index) for index in range(count)}
    if profile.get("heatedBed"):
        heaters.add("bed")
    if profile.get("heatedChamber"):
        heaters.add("chamber")
    return heaters


def isHeaterOn(values):
    """A heater is on while its target temperature is above zero."""
    if not isinstance(values, dict):
        return False
    target = values.get("target")
    if isinstance(target, bool) or not isinstance(target, (int, float)):
        return False
    return target > 0


class HeaterTime:
    """Seconds each heater had a target above zero, by OctoPrint heater name.

    The time between two updates counts for every heater that was on at the
    earlier one. An update without heaters, as OctoPrint sends on disconnect,
    closes all intervals.
    """

    # Longest interval that counts in full; the heater state in a longer gap is unknown.
    MAX_GAP = 300.0

    def __init__(self, totals=None):
        self._totals = {name: float(seconds) for name, seconds in (totals or {}).items()}
        # (timestamp, names of the heaters that were on) of the last update
        self._last = None

    def update(self, data, timestamp):
        """Adds the time since the last update; timestamp must come from a monotonic clock."""
        heaters = {
            name: values
            for name, values in (data or {}).items()
            if isinstance(name, str) and HEATER_NAME.match(name)
        }
        for name in heaters:
            self._totals.setdefault(name, 0.0)

        if self._last is not None:
            lastTime, lastOn = self._last
            elapsed = min(max(0.0, timestamp - lastTime), self.MAX_GAP)
            for name in lastOn:
                self._totals[name] += elapsed

        on = {name for name, values in heaters.items() if isHeaterOn(values)}
        self._last = (timestamp, on)

    def totals(self):
        """Seconds per heater, including heaters that were reported but never on."""
        return dict(self._totals)
