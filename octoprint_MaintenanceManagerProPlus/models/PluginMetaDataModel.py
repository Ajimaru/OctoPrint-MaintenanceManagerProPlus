"""Database model of the plugin's metadata, such as the schema version."""

from peewee import CharField

from octoprint_MaintenanceManagerProPlus.models.BaseModel import BaseModel


class PluginMetaDataModel(BaseModel):
    """A key/value pair of plugin metadata, such as the database schema version."""

    KEY_DATABASE_SCHEME_VERSION = "databaseSchemeVersion"

    key = CharField(max_length=191, unique=True)
    value = CharField()
