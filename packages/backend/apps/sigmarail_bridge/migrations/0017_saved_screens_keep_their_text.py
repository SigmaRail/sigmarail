"""Saved screens are stored as Postgres json, which keeps their key order (#1142).

A screen's spec is a version 3 query, and its fields' order is its column order (ADR 0113 rules
1-3). jsonb reorders object keys, so a saved screen came back with its columns in another order.
Rows already saved keep the order jsonb gave them; the next save stores the author's order.
"""

from django.db import migrations

import apps.sigmarail_bridge.fields


class Migration(migrations.Migration):

    dependencies = [
        ('sigmarail_bridge', '0016_evidence_append_only'),
    ]

    operations = [
        migrations.AlterField(
            model_name='workspacescreen',
            name='spec',
            field=apps.sigmarail_bridge.fields.DocumentJSONField(),
        ),
    ]
