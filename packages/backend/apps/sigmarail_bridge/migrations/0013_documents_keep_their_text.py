"""Strategy documents are stored as Postgres json, which keeps their key order (#837).

jsonb reorders object keys, so a universe query's columns came back in another order after a
save. Rows already saved keep the order jsonb gave them; the next save stores the author's order.
"""

from django.db import migrations

import apps.sigmarail_bridge.fields


def _document(null=True):
    return apps.sigmarail_bridge.fields.DocumentJSONField(null=null, blank=null)


class Migration(migrations.Migration):

    dependencies = [
        ('sigmarail_bridge', '0012_strategy_revisions'),
    ]

    operations = [
        migrations.AlterField(model_name='workspacestrategyreference', name='spec', field=_document()),
        migrations.AlterField(model_name='strategyrevision', name='document', field=_document(null=False)),
        migrations.AlterField(model_name='workspacebacktestreference', name='strategy_snapshot', field=_document()),
        migrations.AlterField(model_name='workspaceoptimizerreference', name='strategy_snapshot', field=_document()),
        migrations.AlterField(model_name='workspacedeploymentreference', name='strategy_snapshot', field=_document()),
    ]
