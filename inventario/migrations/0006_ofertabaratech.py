from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0005_cotizacionproveedor"),
    ]

    operations = [
        migrations.CreateModel(
            name="OfertaBaratech",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nombre", models.CharField(db_index=True, max_length=400)),
                ("condicion", models.CharField(db_index=True, max_length=40)),
                ("proveedor", models.CharField(db_index=True, max_length=120)),
                ("precio", models.DecimalField(decimal_places=2, max_digits=14)),
                ("colores", models.CharField(blank=True, max_length=200)),
                ("descargada_en", models.DateTimeField()),
            ],
            options={
                "verbose_name": "oferta de Baratech",
                "verbose_name_plural": "ofertas de Baratech",
                "ordering": ["nombre", "condicion", "proveedor", "id"],
            },
        ),
    ]
