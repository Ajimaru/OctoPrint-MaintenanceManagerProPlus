"""Database model of the air filters."""

import datetime

from peewee import BooleanField, CharField, DateTimeField, DoubleField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class AirFilterModel(BaseModel):
    """An air filter of one instance: what it runs on and the seconds it ran.

    A deleted filter keeps its row (deleted set), so its id is never given again and
    tasks left on its counter never move to another filter.
    """

    instanceName = CharField(max_length=191, index=True)
    name = CharField()
    place = CharField(default="")
    # utils/filtertime.py SOURCES; ref names the fan or heater it follows.
    source = CharField()
    ref = CharField(null=True)
    manualOn = BooleanField(default=False)
    seconds = IntegerField(default=0)
    # Last reading of a counter the printer keeps itself, and when (Unix time).
    printerRaw = DoubleField(null=True)
    printerRawAt = DoubleField(null=True)
    deleted = DateTimeField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)
