"""Print time and prints of each tool head on a printer with several heads."""


class HeadUsage:
    """Shares the printer's print time out among its tool heads.

    The extrusion tells which head prints: the time up to it, with heating and picking up
    the head, goes to the head that extrudes next, the time after the last extrusion to
    the head that extruded last. A print counts for every head that extrudes in it.
    """

    def __init__(self, printTime=None, prints=None):
        """printTime (seconds) and prints are the stored lists by head; None while the
        heads are not counted apart."""
        self._printTime = None if printTime is None else [float(v) for v in printTime]
        self._prints = None if printTime is None else list(prints or [])
        # The heads that have counted the print, and the one that extruded last.
        self._counted = set()
        self._last = None
        # The printer's print time shared out so far; None before the first print.
        self._shared = None
        # The printer's print time when a head was added, which the head started with.
        self._addedAt = {}

    @property
    def counting(self):
        """Whether the heads are counted apart."""
        return self._printTime is not None

    def setHeads(self, count, printTime, prints):
        """Counts at least count heads apart.

        A new head goes on from the counters of the whole printer, which stood for every
        head until then (see utils/tasks.py HEAD_COUNTERS). They hold a running print
        already, with its time so far.
        """
        if self._printTime is None:
            self._printTime = []
            self._prints = []
        new = range(len(self._printTime), count)
        self._printTime.extend([float(printTime)] * len(new))
        self._prints.extend([prints] * (count - len(self._prints)))
        self._counted.update(new)
        self._addedAt.update(dict.fromkeys(new, printTime))

    def start(self, printTime):
        """A print starts at this print time of the printer."""
        self._counted = set()
        self._last = None
        self._shared = printTime

    def extruded(self, printTime, extrusion, countPrints=True):
        """Shares out the time up to printTime by what each head extruded meanwhile (mm
        by head)."""
        if not self.counting or self._shared is None:
            return
        amounts = {
            head: mm
            for head, mm in extrusion.items()
            if mm > 0 and head < len(self._printTime)
        }
        if not amounts:
            return
        total = sum(amounts.values())
        for head, mm in amounts.items():
            # A new head has the time before it was added already.
            since = max(self._shared, self._addedAt.get(head, 0))
            self._printTime[head] += max(printTime - since, 0) * mm / total
            if head not in self._counted:
                self._counted.add(head)
                if countPrints:
                    self._prints[head] += 1
        self._last = max(amounts, key=amounts.get)
        self._shared = printTime

    def finish(self, printTime):
        """The print ended at this print time.

        Without an extrusion so far the time stays open until the next print starts, as
        the print file may still be on its way.
        """
        if not self.counting or self._last is None:
            return
        self._printTime[self._last] += max(printTime - self._shared, 0)
        self._shared = printTime

    def printTimes(self):
        """The print time by head in whole seconds."""
        return [int(seconds) for seconds in self._printTime or ()]

    def prints(self):
        """The prints by head."""
        return list(self._prints or ())
