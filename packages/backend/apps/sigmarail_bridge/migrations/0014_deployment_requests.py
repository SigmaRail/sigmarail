"""A deployment records the requested action and what the paper runner sees (ADR 0100 rule 1, #883)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sigmarail_bridge', '0013_documents_keep_their_text'),
    ]

    operations = [
        migrations.AddField(model_name='workspacedeploymentreference', name='requested_action',
                            field=models.CharField(blank=True, default='', max_length=24)),
        migrations.AddField(model_name='workspacedeploymentreference', name='requested_at',
                            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='workspacedeploymentreference', name='runner_status',
                            field=models.CharField(blank=True, default='', max_length=24)),
        migrations.AddField(model_name='workspacedeploymentreference', name='container_name',
                            field=models.CharField(blank=True, default='', max_length=128)),
        migrations.AddField(model_name='workspacedeploymentreference', name='heartbeat_at',
                            field=models.DateTimeField(blank=True, null=True)),
    ]
