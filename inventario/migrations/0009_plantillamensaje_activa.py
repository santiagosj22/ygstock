from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0008_plantillamensaje"),
    ]

    operations = [
        migrations.AddField(
            model_name="plantillamensaje",
            name="activa",
            field=models.BooleanField(default=True),
        ),
    ]
