from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0009_plantillamensaje_activa"),
    ]

    operations = [
        migrations.AddField(
            model_name="cuentacobro",
            name="factura",
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name="cuentacobro",
            name="envio",
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
    ]
