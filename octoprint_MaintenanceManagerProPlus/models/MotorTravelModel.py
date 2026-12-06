import datetime

from peewee import CharField, DateTimeField, FloatField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class MotorTravelModel(BaseModel):
    """Travel of one motor of one instance that drives several axes; a motor is a row."""

    instanceName = CharField()
    motor = CharField()  # motor id of the kinematics (utils/kinematics.py)
    travel = FloatField(default=0.0)  # mm
    updated = DateTimeField(default=datetime.datetime.now)

    class Meta:
        indexes = ((("instanceName", "motor"), True),)
