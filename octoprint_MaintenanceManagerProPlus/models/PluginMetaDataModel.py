from peewee import CharField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PluginMetaDataModel(BaseModel):
    KEY_DATABASE_SCHEME_VERSION = "databaseSchemeVersion"

    key = CharField(unique=True)
    value = CharField()
