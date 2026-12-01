from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("sigmarail_bridge", "0010_postgres_control_records")]

    operations = [
        migrations.AddField(
            model_name="workspacestrategyreference",
            name="authored_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="workspacestrategyreference",
            name="compiled_hash",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
