"""Database model of the counters of each instance."""

import datetime

from peewee import CharField, DateTimeField, DoubleField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class CountersModel(BaseModel):
    """One row per OctoPrint instance; a new counter is a new column (scheme upgrade)."""

    instanceName = CharField(max_length=191, unique=True)
    trackingStarted = DateTimeField()
    printTime = IntegerField(default=0)  # seconds
    # Seconds the printer was connected, printing or not.
    powerOnTime = IntegerField(default=0)
    axisX = DoubleField(default=0.0)  # mm
    axisY = DoubleField(default=0.0)
    axisZ = DoubleField(default=0.0)
    # Extrusion per tool head is in ToolCountersModel.
    filamentChanges = IntegerField(default=0)
    # Prints started, whatever their end.
    prints = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)
