"""Database model of the heater on-times."""

import datetime

from peewee import CharField, DateTimeField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class HeaterTimeModel(BaseModel):
    """On-time of one heater of one instance; a new heater is a new row, not a column."""

    instanceName = CharField(max_length=191)
    heater = CharField()  # OctoPrint's name: bed, chamber, tool0, ...
    seconds = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "heater"), True),)
