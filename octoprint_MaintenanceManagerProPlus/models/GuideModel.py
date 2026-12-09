import datetime

from peewee import CharField, DateTimeField, TextField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class GuideModel(BaseModel):
    """A link to a maintenance or support document of one instance."""

    instanceName = CharField(index=True)
    title = CharField()
    url = TextField()
    # utils/guides.py KINDS.
    kind = CharField(default="manual")
    # Plain text of the notes, their editor document (JSON) and their sanitized HTML.
    notes = TextField(default="")
    notesDelta = TextField(default="")
    notesHtml = TextField(default="")
    updated = DateTimeField(default=datetime.datetime.now)
