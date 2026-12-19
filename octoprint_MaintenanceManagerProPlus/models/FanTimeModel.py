"""Database model of the fan run times."""

import datetime

from peewee import CharField, DateTimeField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class FanTimeModel(BaseModel):
    """Run time of one fan of one instance; a new fan is a new row, not a column."""

    instanceName = CharField(max_length=191)
    fan = CharField()  # fan id of the printer setup (utils/fantime.py)
    seconds = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "fan"), True),)
