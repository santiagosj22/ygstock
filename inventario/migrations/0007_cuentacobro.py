from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0006_ofertabaratech"),
    ]

    operations = [
        migrations.CreateModel(
            name="CuentaCobro",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("cliente", models.CharField(max_length=160)),
                ("plazo", models.CharField(max_length=40)),
                ("vence_el", models.DateField()),
                ("creada_en", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "verbose_name": "cuenta por cobrar",
                "verbose_name_plural": "cuentas por cobrar",
                "ordering": ["vence_el", "-id"],
            },
        ),
        migrations.CreateModel(
            name="LineaCobro",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("codigo", models.CharField(blank=True, max_length=64)),
                ("nombre", models.CharField(max_length=500)),
                ("cantidad", models.PositiveIntegerField()),
                ("precio", models.DecimalField(decimal_places=2, max_digits=14)),
                (
                    "cuenta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lineas",
                        to="inventario.cuentacobro",
                    ),
                ),
            ],
            options={
                "verbose_name": "equipo entregado",
                "verbose_name_plural": "equipos entregados",
                "ordering": ["id"],
            },
        ),
        migrations.CreateModel(
            name="Abono",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("valor", models.DecimalField(decimal_places=2, max_digits=14)),
                ("nota", models.CharField(blank=True, max_length=200)),
                ("fecha", models.DateField()),
                ("creado_en", models.DateTimeField(auto_now_add=True)),
                (
                    "cuenta",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="abonos",
                        to="inventario.cuentacobro",
                    ),
                ),
            ],
            options={
                "verbose_name": "abono",
                "verbose_name_plural": "abonos",
                "ordering": ["-fecha", "-id"],
            },
        ),
    ]
