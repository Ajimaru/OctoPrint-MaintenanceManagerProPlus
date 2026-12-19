"""Database model of the maintenance mode state."""

from peewee import BooleanField, CharField, DateTimeField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class MaintenanceModeModel(BaseModel):
    """Whether the printer of one instance is being serviced, since when and by whom."""

    instanceName = CharField(max_length=191, unique=True)
    active = BooleanField(default=False)
    since = DateTimeField(null=True)
    # Who switched it last: a user name, or "mqtt".
    user = CharField(null=True)
