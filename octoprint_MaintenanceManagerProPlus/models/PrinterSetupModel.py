"""Database model of the detected printer setup."""

import datetime

from peewee import CharField, DateTimeField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PrinterSetupModel(BaseModel):
    """What the last connection told about the printer of one instance."""

    instanceName = CharField(max_length=191, unique=True)
    # The detected facts (utils/printersetup.py), as JSON.
    facts = TextField(default="{}")
    detectedAt = DateTimeField(default=datetime.datetime.now)
