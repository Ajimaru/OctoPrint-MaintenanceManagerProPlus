import datetime

from peewee import AutoField, DateTimeField, Model


def make_table_name(model_class):
    return "mmpp_" + model_class.__name__.lower()


class BaseModel(Model):
    databaseId = AutoField()
    created = DateTimeField(default=datetime.datetime.now)

    class Meta:
        table_function = make_table_name
