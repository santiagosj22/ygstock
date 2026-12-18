from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0012_cuentacobro_observaciones"),
    ]

    operations = [
        migrations.AddField(
            model_name="lineacobro",
            name="estado",
            field=models.CharField(
                choices=[("enviado", "Enviado"), ("devolucion", "Devolución")],
                default="enviado",
                max_length=20,
            ),
        ),
    ]
