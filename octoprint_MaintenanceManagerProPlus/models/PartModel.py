"""Database model of the tracked parts."""

import datetime

from peewee import CharField, DateTimeField, DoubleField, IntegerField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PartModel(BaseModel):
    """A tracked part of one instance: stocked, installed at a place or retired.

    A deleted part keeps its row (deleted set), so its number is never given again
    and tasks left on its counters never move to another part.
    """

    instanceName = CharField(max_length=191, index=True)
    name = CharField()
    # Part number or shop link; the input check allows 300 characters.
    ref = CharField(max_length=300, default="")
    # Plain text of the notes, their editor document (JSON) and their sanitized HTML.
    notes = TextField(default="")
    notesDelta = TextField(default="")
    notesHtml = TextField(default="")
    # utils/parts.py STATUSES; place is set while installed.
    status = CharField(default="stock")
    place = CharField(null=True)
    # Pieces of an unused part kept as one entry; a part in use is always one piece.
    quantity = IntegerField(default=1)
    # Install periods as JSON (utils/parts.py): place, from, to, out, baseline, delta,
    # metrics.
    periods = TextField(default="[]")
    # Slicer plate types a build plate stands for, as JSON (utils/buildplate.py).
    bedTypes = TextField(default="[]")
    # Guides (GuideModel ids) for the part, as a JSON list.
    guides = TextField(default="[]")
    # Purchase data: shop, purchase day (Unix time), price in the set currency.
    vendor = CharField(default="")
    purchasedAt = DoubleField(null=True)
    price = DoubleField(null=True)
    # Expected life in the unit of lifetimeMetric (utils/parts.py METRICS); spreads the
    # price over the use.
    lifetime = DoubleField(null=True)
    lifetimeMetric = CharField(null=True)
    deleted = DateTimeField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)
