from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0004_precioreferencia_marcado"),
    ]

    operations = [
        migrations.CreateModel(
            name="CotizacionProveedor",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("codigo", models.CharField(db_index=True, max_length=64)),
                ("proveedor", models.CharField(max_length=120)),
                ("condicion", models.CharField(max_length=40)),
                ("precio", models.DecimalField(decimal_places=2, max_digits=14)),
                ("orden", models.PositiveIntegerField(default=0)),
            ],
            options={
                "verbose_name": "cotización de proveedor",
                "verbose_name_plural": "cotizaciones de proveedores",
                "ordering": ["codigo", "orden", "id"],
            },
        ),
    ]
