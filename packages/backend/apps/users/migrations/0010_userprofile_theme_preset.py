from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0009_useravatar_storage_callable"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="theme_preset",
            field=models.CharField(
                choices=[
                    ("ocean", "Ocean"),
                    ("forest", "Forest"),
                    ("plum", "Plum"),
                    ("copper", "Copper"),
                    ("neutral", "Neutral"),
                ],
                default="ocean",
                help_text="User's preferred colour theme across devices",
                max_length=10,
            ),
        ),
    ]
