import datetime

from peewee import CharField, DateTimeField, FloatField, IntegerField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class ToolCountersModel(BaseModel):
    """Extrusion and tool changes of one tool head of one instance; a head is a row."""

    instanceName = CharField()
    tool = IntegerField()  # 0 for T0
    extrusion = FloatField(default=0.0)  # mm
    toolChanges = IntegerField(default=0)
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "tool"), True),)
