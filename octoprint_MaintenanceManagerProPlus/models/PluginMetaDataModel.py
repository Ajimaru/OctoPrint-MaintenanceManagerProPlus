from peewee import CharField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PluginMetaDataModel(BaseModel):
    KEY_DATABASE_SCHEME_VERSION = "databaseSchemeVersion"

    key = CharField(max_length=191, unique=True)
    value = CharField()
