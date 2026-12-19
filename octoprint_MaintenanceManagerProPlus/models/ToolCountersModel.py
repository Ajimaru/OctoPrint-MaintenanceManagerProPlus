"""Database model of the per tool head counters."""

import datetime

from peewee import CharField, DateTimeField, DoubleField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class ToolCountersModel(BaseModel):
    """Extrusion and tool changes of one tool head of one instance; a head is a row."""

    instanceName = CharField(max_length=191)
    tool = IntegerField()  # 0 for T0
    extrusion = DoubleField(default=0.0)  # mm
    toolChanges = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "tool"), True),)
