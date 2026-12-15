from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0010_cuentacobro_factura_envio"),
    ]

    operations = [
        migrations.AddField(
            model_name="cuentacobro",
            name="bodega",
            field=models.CharField(blank=True, max_length=40),
        ),
    ]
