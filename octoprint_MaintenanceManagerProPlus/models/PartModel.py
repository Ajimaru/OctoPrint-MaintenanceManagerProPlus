import datetime

from peewee import CharField, DateTimeField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PartModel(BaseModel):
    """A tracked part of one instance: stocked, installed at a place or retired.

    A deleted part keeps its row (deleted set), so its number is never given again
    and tasks left on its counters never move to another part.
    """

    instanceName = CharField(index=True)
    name = CharField()
    # Part number or shop link.
    ref = CharField(default="")
    # Plain text of the notes, their editor document (JSON) and their sanitized HTML.
    notes = TextField(default="")
    notesDelta = TextField(default="")
    notesHtml = TextField(default="")
    # utils/parts.py STATUSES; place is set while installed.
    status = CharField(default="stock")
    place = CharField(null=True)
    # Install periods as JSON (utils/parts.py): place, from, to, out, baseline, delta,
    # metrics.
    periods = TextField(default="[]")
    # Slicer plate types a build plate stands for, as JSON (utils/buildplate.py).
    bedTypes = TextField(default="[]")
    # Guides (GuideModel ids) for the part, as a JSON list.
    guides = TextField(default="[]")
    deleted = DateTimeField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)
