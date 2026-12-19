"""Database model of the maintenance tasks."""

import datetime

from peewee import (
    BooleanField,
    CharField,
    DateTimeField,
    DoubleField,
    IntegerField,
    TextField,
)

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class MaintenanceTaskModel(BaseModel):
    """A maintenance task of one instance, due on a counter interval, a day interval or
    both."""

    instanceName = CharField(max_length=191, index=True)
    name = CharField()
    # Trigger counter (utils/tasks.py), None for a task on days only.
    counter = CharField(null=True)
    interval = DoubleField(null=True)  # seconds or mm, like the counter
    # Counter value when the task was created or last done.
    reference = DoubleField(default=0.0)
    intervalDays = IntegerField(null=True)
    # When the task was created or last done; the day interval counts from here.
    since = DateTimeField(default=datetime.datetime.now)
    durationMinutes = IntegerField(null=True)
    # Plain text of the note, its editor document (JSON) and its sanitized HTML.
    notes = TextField(default="")
    notesDelta = TextField(default="")
    notesHtml = TextField(default="")
    # Parts the task uses, as a JSON list of name, quantity and part number or link.
    parts = TextField(default="[]")
    # Guides (GuideModel ids) for the task, as a JSON list.
    guides = TextField(default="[]")
    # A one-time task (recurring False) is completed when done and leaves the task list.
    recurring = BooleanField(default=True)
    completed = DateTimeField(null=True)
    # Off: the task raises no alerts and no print start warning.
    alerts = BooleanField(default=True)
    # The highest state alerted since the task was changed or done, and when.
    alertedStatus = CharField(default="ok")
    alertedAt = DateTimeField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)
