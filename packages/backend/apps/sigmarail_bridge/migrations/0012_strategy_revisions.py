"""Strategy revisions and run copies (strategy-editing design, section 4.1; ADR 0026).

Backfills one ``import`` revision per stored version 3 strategy, dated at its last save, so
every editable strategy has a history from the start. Schema 2 records get none (ADR 0025).
"""

import django.db.models.deletion
import hashlib
import json
import uuid
from django.conf import settings
from django.db import migrations, models


def backfill_revisions(apps, schema_editor):
    Strategy = apps.get_model("sigmarail_bridge", "WorkspaceStrategyReference")
    Revision = apps.get_model("sigmarail_bridge", "StrategyRevision")
    for strategy in Strategy.objects.filter(spec_schema_version=3, spec__kind="sigmarail.strategy").iterator():
        if Revision.objects.filter(strategy=strategy).exists():
            continue
        content_hash = strategy.content_hash or hashlib.sha256(
            json.dumps(strategy.spec, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).hexdigest()
        revision = Revision.objects.create(
            strategy=strategy, tenant_id=strategy.tenant_id, content_hash=content_hash, title=strategy.title,
            document=strategy.spec, source="import", user_id=strategy.owner_user_id or strategy.created_by_id,
        )
        # created_at is auto_now_add; date the revision at the strategy's last save instead.
        Revision.objects.filter(pk=revision.pk).update(created_at=strategy.updated_at)


class Migration(migrations.Migration):
    dependencies = [
        ('multitenancy', '0023_alter_permission_category'),
        ('sigmarail_bridge', '0011_strategy_revision_hashes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='workspacedeploymentreference',
            name='strategy_snapshot',
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='workspaceoptimizerreference',
            name='strategy_snapshot',
            field=models.JSONField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='StrategyRevision',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('content_hash', models.CharField(max_length=64)),
                ('title', models.CharField(blank=True, default='', max_length=255)),
                ('document', models.JSONField()),
                (
                    'source',
                    models.CharField(
                        choices=[('studio', 'Studio'), ('mcp', 'SigmaRail MCP'), ('api', 'API'), ('import', 'Import')],
                        max_length=16,
                    ),
                ),
                ('operations', models.JSONField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                (
                    'strategy',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='revisions',
                        to='sigmarail_bridge.workspacestrategyreference',
                    ),
                ),
                (
                    'tenant',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='sigmarail_strategy_revisions',
                        to='multitenancy.tenant',
                    ),
                ),
                (
                    'user',
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='sigmarail_strategy_revisions',
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                'ordering': ['-created_at'],
                'indexes': [models.Index(fields=['strategy', 'created_at'], name='sigmarail_revision_by_time')],
            },
        ),
        migrations.RunPython(backfill_revisions, migrations.RunPython.noop),
    ]
