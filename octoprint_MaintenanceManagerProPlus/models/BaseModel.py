"""Base class of the plugin's database models."""

import datetime

from peewee import AutoField, DateTimeField, Model


def make_table_name(model_class):
    """Return the table name of a model: ``mmpp_`` plus the lower-case class name."""
    return "mmpp_" + model_class.__name__.lower()


class BaseModel(Model):
    """Base model with an auto id and a creation time; table names get the ``mmpp_``
    prefix.
    """

    databaseId = AutoField()
    created = DateTimeField(default=datetime.datetime.now)

    class Meta:
        table_function = make_table_name
