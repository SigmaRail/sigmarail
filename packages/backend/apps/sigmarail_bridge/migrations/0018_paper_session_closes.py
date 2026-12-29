"""One row per paper deployment and session: a copy of the close its engine wrote (ADR 0161, #1654)."""

import django.db.models.deletion
from django.db import migrations, models

import apps.sigmarail_bridge.fields


class Migration(migrations.Migration):

    dependencies = [
        ('sigmarail_bridge', '0017_saved_screens_keep_their_text'),
    ]

    operations = [
        migrations.CreateModel(
            name='PaperSessionClose',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('session', models.DateField()),
                ('line', apps.sigmarail_bridge.fields.DocumentJSONField()),
                ('deployment', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='closes', to='sigmarail_bridge.workspacedeploymentreference')),
            ],
            options={
                'ordering': ['session'],
                'constraints': [models.UniqueConstraint(fields=('deployment', 'session'), name='one_paper_close_per_session')],
            },
        ),
    ]
