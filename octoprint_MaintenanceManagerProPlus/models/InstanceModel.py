"""Database model of the OctoPrint instances using the database."""

from peewee import CharField, DateTimeField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class InstanceModel(BaseModel):
    """One row per OctoPrint instance using the database; tells a shared name apart."""

    instanceName = CharField(max_length=191, unique=True)
    # Kept in the plugin settings, so a restart of the same instance is recognised.
    instanceId = CharField(max_length=64)
    host = CharField(default="")
    pluginVersion = CharField(default="")
    schemeVersion = IntegerField(default=0)
    startedAt = DateTimeField(null=True)
    # Database server time of the last heartbeat; None once the instance has stopped.
    lastSeen = DateTimeField(null=True)
