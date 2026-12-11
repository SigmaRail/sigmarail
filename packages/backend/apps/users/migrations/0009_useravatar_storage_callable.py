"""The avatar fields' storage is the ``get_public_storage`` callable, so the migration state is
the same whatever ``STORAGE_BACKEND`` the environment sets. 0006 froze the instance staging made
(LocalMediaStorage). State only: storage isn't a database column."""

import common.storages
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0008_userprofile_benchmark_preferences"),
    ]

    operations = [
        migrations.AlterField(
            model_name="useravatar",
            name="original",
            field=models.ImageField(
                null=True,
                storage=common.storages.get_public_storage,
                upload_to=common.storages.UniqueFilePathGenerator("avatars"),
            ),
        ),
        migrations.AlterField(
            model_name="useravatar",
            name="thumbnail",
            field=models.ImageField(
                null=True,
                storage=common.storages.get_public_storage,
                upload_to=common.storages.UniqueFilePathGenerator("avatars/thumbnails"),
            ),
        ),
    ]
