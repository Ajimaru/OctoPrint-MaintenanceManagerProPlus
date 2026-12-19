"""Database model of the daily counter snapshots used by the schedule."""

import datetime

from peewee import CharField, DateField, DateTimeField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class UsageDayModel(BaseModel):
    """The trigger counters at the last save of a day; the schedule projects from them."""

    instanceName = CharField(max_length=191)
    day = DateField()
    # Trigger key -> value (utils/tasks.py triggerValues), as JSON.
    counters = TextField(default="{}")
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "day"), True),)
