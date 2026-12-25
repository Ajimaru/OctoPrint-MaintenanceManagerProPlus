"""Database model of the per tool head counters."""

import datetime

from peewee import CharField, DateTimeField, DoubleField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class ToolCountersModel(BaseModel):
    """The counters of one tool head of one instance; a head is a row."""

    instanceName = CharField(max_length=191)
    tool = IntegerField()  # 0 for T0
    extrusion = DoubleField(default=0.0)  # mm
    toolChanges = IntegerField(default=0)
    # Print time (seconds) and prints of the head; empty while the heads are not counted
    # apart, as with one head.
    printTime = IntegerField(null=True)
    prints = IntegerField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "tool"), True),)
