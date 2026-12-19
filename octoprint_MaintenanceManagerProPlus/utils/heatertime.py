"""On-time of the heaters, added up from OctoPrint's temperature updates."""

import re

# OctoPrint's heater names; other keys ("time", custom sensors) are not heaters.
HEATER_NAME = re.compile(r"^(bed|chamber|tool\d+)$")

# Where an update comes from: OctoPrint's temperature updates, or the chamber heater
# read by the plugin itself (a Klipper heater or the Panda Breath plugin).
SOURCE_PRINTER = "printer"
SOURCE_CHAMBER = "chamber"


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

    The time between two updates of a source counts for every heater that was on
    at its earlier one. An update without heaters, as OctoPrint sends on disconnect,
    closes all intervals of that source.
    """

    # Longest interval that counts in full; the heater state in a longer gap is unknown.
    MAX_GAP = 300.0

    def __init__(self, totals=None):
        self._totals = {name: float(seconds) for name, seconds in (totals or {}).items()}
        # Per source: (timestamp, names of the heaters that were on) of its last update
        self._last = {}

    def update(self, data, timestamp, source=SOURCE_PRINTER):
        """Adds the time since the last update; timestamp must come from a monotonic
        clock."""
        heaters = {
            name: values
            for name, values in (data or {}).items()
            if isinstance(name, str) and HEATER_NAME.match(name)
        }
        for name in heaters:
            self._totals.setdefault(name, 0.0)

        last = self._last.get(source)
        if last is not None:
            lastTime, lastOn = last
            elapsed = min(max(0.0, timestamp - lastTime), self.MAX_GAP)
            for name in lastOn:
                self._totals[name] += elapsed

        on = {name for name, values in heaters.items() if isHeaterOn(values)}
        self._last[source] = (timestamp, on)

    def totals(self):
        """Seconds per heater, including heaters that were reported but never on."""
        return dict(self._totals)
