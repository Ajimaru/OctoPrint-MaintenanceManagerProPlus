import datetime

from peewee import (
    BooleanField,
    CharField,
    DateTimeField,
    FloatField,
    IntegerField,
    TextField,
)

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class MaintenanceLogModel(BaseModel):
    """One done maintenance task; kept when the task is deleted."""

    instanceName = CharField(index=True)
    # No foreign key, so deleting a task leaves its log entries.
    taskId = IntegerField(null=True)
    taskName = CharField()
    doneAt = DateTimeField(default=datetime.datetime.now)
    # Plain text of the note, its editor document (JSON) and its sanitized HTML.
    note = TextField(default="")
    noteDelta = TextField(default="")
    noteHtml = TextField(default="")
    # Parts used that time, as a JSON list like the task's.
    parts = TextField(default="[]")
    # What the task used since it was last done (or added): its counter and the time.
    counter = CharField(null=True)
    counterUsed = FloatField(null=True)  # seconds or mm, like the counter
    secondsUsed = FloatField(null=True)
    recurring = BooleanField(default=True)
    # All counters at that moment, as JSON.
    counters = TextField(default="{}")
    # The tracked part swapped that time (out, in, outTo, place), as JSON.
    partSwap = TextField(null=True)
    # Who marked the task done (OctoPrint user name), if known.
    user = CharField(null=True)
