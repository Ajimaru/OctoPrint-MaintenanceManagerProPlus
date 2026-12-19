"""Database model of the job and trip counters."""

import datetime

from peewee import CharField, DateTimeField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class TripModel(BaseModel):
    """The job and the trip counters of one instance: the counters they start from."""

    instanceName = CharField(max_length=191)
    trip = CharField()  # utils/trips.py KEYS
    startedAt = DateTimeField()
    # Only a job ends; None while it runs and for the trips.
    endedAt = DateTimeField(null=True)
    # The counters at the start (utils/trips.py core), as JSON.
    baseline = TextField(default="{}")
    # A job's counters at its end, as JSON.
    final = TextField(null=True)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "trip"), True),)
