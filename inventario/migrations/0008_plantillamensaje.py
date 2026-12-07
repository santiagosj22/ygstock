from django.db import migrations, models


def crear_ejemplos(apps, schema_editor):
    PlantillaMensaje = apps.get_model("inventario", "PlantillaMensaje")
    if PlantillaMensaje.objects.exists():
        return
    PlantillaMensaje.objects.bulk_create(
        [
            PlantillaMensaje(
                nombre="iPhones mayoristas",
                tipo="encabezado",
                aplicada=True,
                mensaje=(
                    "🚨🍎 iQLICK – LISTADO DE IPHONES 🍎🚨\n"
                    "\n"
                    "{aviso}\n"
                    "📱 Excelente variedad de referencias.\n"
                    "💰 Precios especiales para mayoristas y distribuidores."
                ),
            ),
            PlantillaMensaje(
                nombre="Listado general",
                tipo="encabezado",
                aplicada=False,
                mensaje=(
                    "🚨📱 iQLICK – LISTADO DE EQUIPOS 📱🚨\n"
                    "\n"
                    "{aviso}\n"
                    "📱 Referencias disponibles para entrega inmediata.\n"
                    "💰 Precios especiales para mayoristas y distribuidores."
                ),
            ),
            PlantillaMensaje(
                nombre="Equipos usados",
                tipo="encabezado",
                aplicada=False,
                mensaje=(
                    "🚨🔥 iQLICK – EQUIPOS USADOS 🔥🚨\n"
                    "\n"
                    "📱 Buen estado y listos para rotar inventario.\n"
                    "💰 Precios especiales para mayoristas y distribuidores."
                ),
            ),
            PlantillaMensaje(
                nombre="Cierre iQlick",
                tipo="cierre",
                aplicada=True,
                mensaje=(
                    "━━━━━━━━━━━━━━━━━━\n"
                    "\n"
                    "{cierre}\n"
                    "\n"
                    "📲 Escríbenos para consultar disponibilidad y separar tus equipos.\n"
                    "\n"
                    "🤝 Atención personalizada\n"
                    "💰 Precios competitivos\n"
                    "🚀 ¡Grandes oportunidades para tu negocio!\n"
                    "\n"
                    "🍎 iQLICK – TU ALIADO EN TECNOLOGÍA."
                ),
            ),
        ]
    )


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0007_cuentacobro"),
    ]

    operations = [
        migrations.CreateModel(
            name="PlantillaMensaje",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nombre", models.CharField(max_length=120)),
                ("tipo", models.CharField(max_length=20, choices=[("encabezado", "Encabezado"), ("cierre", "Cierre")])),
                ("mensaje", models.TextField()),
                ("aplicada", models.BooleanField(default=False)),
            ],
            options={
                "verbose_name": "plantilla de mensaje",
                "verbose_name_plural": "plantillas de mensaje",
                "ordering": ["tipo", "nombre", "id"],
            },
        ),
        migrations.RunPython(crear_ejemplos, migrations.RunPython.noop),
    ]
