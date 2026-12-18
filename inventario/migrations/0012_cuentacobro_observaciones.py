from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0011_cuentacobro_bodega"),
    ]

    operations = [
        migrations.AddField(
            model_name="cuentacobro",
            name="observaciones",
            field=models.TextField(blank=True),
        ),
    ]
