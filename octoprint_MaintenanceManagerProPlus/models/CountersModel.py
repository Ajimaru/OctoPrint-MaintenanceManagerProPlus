import datetime

from peewee import CharField, DateTimeField, FloatField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class CountersModel(BaseModel):
    """One row per OctoPrint instance; a new counter is a new column (scheme upgrade)."""

    instanceName = CharField(unique=True)
    trackingStarted = DateTimeField()
    printTime = IntegerField(default=0)  # seconds
    axisX = FloatField(default=0.0)  # mm
    axisY = FloatField(default=0.0)
    axisZ = FloatField(default=0.0)
    # Extrusion per tool head is in ToolCountersModel.
    filamentChanges = IntegerField(default=0)
    # Prints started, whatever their end.
    prints = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)
