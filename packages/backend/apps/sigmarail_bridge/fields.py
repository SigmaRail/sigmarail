"""Model fields for stored strategy documents."""

import json

from django.db import models


class DocumentJSONField(models.JSONField):
    """A JSON field stored as Postgres ``json`` rather than ``jsonb``, so a saved document reads back
    with its own text: its key order and its number forms (#837). jsonb reorders object keys, and a
    universe query's ``fields`` order is its result table's column order. ``json`` has no equality
    operator, so these columns are never compared or made distinct in SQL."""

    def db_type(self, connection):
        return "json" if connection.vendor == "postgresql" else super().db_type(connection)

    def get_db_prep_value(self, value, connection, prepared=False):
        if connection.vendor != "postgresql":
            return super().get_db_prep_value(value, connection, prepared)
        if not prepared:
            value = self.get_prep_value(value)
        # The JSON text itself: Django's adapter casts to jsonb, which would reorder the keys.
        return json.dumps(value, cls=self.encoder)

    def from_db_value(self, value, expression, connection):
        if value is not None and not isinstance(value, str):
            return value  # psycopg decodes json itself (Django turns its decoding off only for jsonb)
        return super().from_db_value(value, expression, connection)
