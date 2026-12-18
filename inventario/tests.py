from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from inventario.baratech import cotizaciones, precio_sugerido, promedio_diferencia, usar_catalogo
from inventario.carga import depurar_cargas, importar_excel
from inventario.models import (
    Abono,
    CotizacionProveedor,
    CuentaCobro,
    ItemInventario,
    LineaCobro,
    OfertaBaratech,
    PlantillaMensaje,
    PrecioReferencia,
)
from inventario.parser import parse_descripcion
from inventario.templatetags.inventario_extras import peso, punto_color

usar_catalogo([])


class ParserTests(TestCase):
    def test_separa_las_descripciones_de_celulares(self):
        casos = [
            (
                "CELULAR APPLE IPHONE 15 PRO MAX 5G 8+256GB E-SIM NATURAL TITANIUM EXH",
                {
                    "clase": "Exhibición",
                    "color": "Natural Titanio",
                    "red": "5G",
                    "tipo_sim": "E-SIM",
                    "ram": "8 GB",
                    "almacenamiento": "256 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 13 PRO 5G 6+1TB E-SIM AZUL EXH",
                {
                    "clase": "Exhibición",
                    "color": "Azul",
                    "red": "5G",
                    "tipo_sim": "E-SIM",
                    "ram": "6 GB",
                    "almacenamiento": "1 TB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS ROSADO EXH",
                {
                    "clase": "Exhibición",
                    "color": "Rosa",
                    "red": "5G",
                    "tipo_sim": "SIM física",
                    "ram": "6 GB",
                    "almacenamiento": "128 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 15 PRO 5G 8+1TB E-SIM NEGRO TITANIO EXH",
                {
                    "clase": "Exhibición",
                    "color": "Negro Titanio",
                    "red": "5G",
                    "tipo_sim": "E-SIM",
                    "ram": "8 GB",
                    "almacenamiento": "1 TB",
                },
            ),
            (
                "CELULAR APPLE IPHONE XR 4G 4+64GB S-FIS NEGRO EXH",
                {
                    "clase": "Exhibición",
                    "color": "Negro",
                    "red": "4G",
                    "tipo_sim": "SIM física",
                    "ram": "4 GB",
                    "almacenamiento": "64 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 11 4G 4+64GB S-FIS BLANCO USADO",
                {
                    "clase": "Usado",
                    "color": "Blanco",
                    "red": "4G",
                    "tipo_sim": "SIM física",
                    "ram": "4 GB",
                    "almacenamiento": "64 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 11 PRO MAX 4G 4+256GB S-FIS VERDE EXH",
                {
                    "clase": "Exhibición",
                    "color": "Verde",
                    "red": "4G",
                    "tipo_sim": "SIM física",
                    "ram": "4 GB",
                    "almacenamiento": "256 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 17 5G 12+256GB E - SIM  LILA NUEVO",
                {
                    "clase": "Nuevo",
                    "color": "Lila",
                    "red": "5G",
                    "tipo_sim": "E-SIM",
                    "ram": "12 GB",
                    "almacenamiento": "256 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 15 PRO 5G 8+128GB S - FIS NEGRO TITANIUM EXH",
                {
                    "clase": "Exhibición",
                    "color": "Negro Titanio",
                    "red": "5G",
                    "tipo_sim": "SIM física",
                    "ram": "8 GB",
                    "almacenamiento": "128 GB",
                },
            ),
            (
                "CELULAR POCO X8 PRO 5G 8+512 GB VERDE NUEVO",
                {
                    "clase": "Nuevo",
                    "color": "Verde",
                    "red": "5G",
                    "tipo_sim": "",
                    "ram": "8 GB",
                    "almacenamiento": "512 GB",
                },
            ),
            (
                "CELULAR SAMSUNG GALAXY A56 5G 8+128GB S-FIS NEGRO OPEN BOX",
                {
                    "clase": "Open box",
                    "color": "Negro",
                    "red": "5G",
                    "tipo_sim": "SIM física",
                    "ram": "8 GB",
                    "almacenamiento": "128 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 17 AIR 5G 12+256GB AZUL E-SIM USADO",
                {
                    "clase": "Usado",
                    "color": "Azul",
                    "red": "5G",
                    "tipo_sim": "E-SIM",
                    "ram": "12 GB",
                    "almacenamiento": "256 GB",
                },
            ),
            (
                "CELULAR APPLE IPHONE 13 4+128GB S-FIS ROJO EXH",
                {
                    "clase": "Exhibición",
                    "color": "Rojo",
                    "red": "",
                    "tipo_sim": "SIM física",
                    "ram": "4 GB",
                    "almacenamiento": "128 GB",
                },
            ),
            (
                "LAPTOP APPLE MACBOOK AIR 2022 M2 13\" 8+256GB USADO DORADO",
                {
                    "clase": "Usado",
                    "color": "Dorado",
                    "red": "",
                    "tipo_sim": "",
                    "ram": "8 GB",
                    "almacenamiento": "256 GB",
                },
            ),
            (
                "VIDRIO CERAMICO GENERICO IPHONE 8 PLASTICO NEGRO",
                {
                    "clase": "",
                    "color": "Negro",
                    "red": "",
                    "tipo_sim": "",
                    "ram": "",
                    "almacenamiento": "",
                },
            ),
            (
                "AUDIFONOS APPLE AIRPODS PRO 2 REPLICA 1.1 NUEVO BLANCO",
                {
                    "clase": "Nuevo",
                    "color": "Blanco",
                    "red": "",
                    "tipo_sim": "",
                    "ram": "",
                    "almacenamiento": "",
                },
            ),
            (
                "FUNDA DE SILICONA PARA IPHONE 17 PRO MAX AZUL CLARO",
                {
                    "clase": "",
                    "color": "Azul Claro",
                    "red": "",
                    "tipo_sim": "",
                    "ram": "",
                    "almacenamiento": "",
                },
            ),
            (
                "BATERIA 16 PRO MAX SIN FLEX NUEVA",
                {
                    "clase": "Nuevo",
                    "color": "",
                    "red": "",
                    "tipo_sim": "",
                    "ram": "",
                    "almacenamiento": "",
                },
            ),
        ]
        for descripcion, esperado in casos:
            with self.subTest(descripcion=descripcion):
                self.assertEqual(parse_descripcion(descripcion), esperado)


class CargaTests(TestCase):
    def test_acumula_cortes_y_marca_si_el_precio_sube_o_baja(self):
        primero = _excel(
            [
                ("0001", "Celular negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 1000, 2),
                ("0001", "Celular negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "5-ALMACENAMIENTO", 1000, 4),
                ("0002", "Otro celular", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL EXH", "CELULARES", "2-TIENDA CENTRO", 3500, 10),
                ("0099", "Vidrio", "VIDRIO CERAMICO GENERICO IPHONE 8 PLASTICO BLANCO", "ACCESORIOS", "5-ALMACENAMIENTO", 3500, 10),
                ("0001", "Celular negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "8-REPUESTOS", 1000, 1),
            ],
            "2026-11-20 10:00 am",
            "corte-viejo.xlsx",
        )
        carga = importar_excel(primero)
        self.assertEqual(carga.productos, 2)
        self.assertEqual(carga.filas, 3)
        self.assertEqual(carga.sin_historial, 2)
        self.assertEqual(carga.fecha_corte, timezone.make_aware(datetime(2026, 11, 20, 10, 0)))

        item = carga.items.get(codigo="0001", bodega="4-MONTERREY")
        self.assertEqual(item.clase, "Exhibición")
        self.assertEqual(item.color, "Negro")
        self.assertEqual(item.red, "5G")
        self.assertEqual(item.tipo_sim, "SIM física")
        self.assertEqual(item.ram, "6 GB")
        self.assertEqual(item.almacenamiento, "128 GB")
        self.assertEqual(item.existencia, Decimal("2.00"))

        segundo = _excel(
            [
                ("0001", "Celular negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 1200, 1),
                ("0001", "Celular negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "5-ALMACENAMIENTO", 1200, 3),
                ("0002", "Otro celular", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL EXH", "CELULARES", "2-TIENDA CENTRO", 3000, 8),
                ("0003", "Cable", "CELULAR APPLE IPHONE 12 4G 4+64GB S-FIS BLANCO NUEVO", "CELULARES", "2-TIENDA CENTRO", 500, 6),
            ],
            "2026-11-24 7:38 pm",
            "INFORME INVENTARIO DE PRODUCTOS 2026-11-24 19_38_13.xlsx",
        )
        reciente = importar_excel(segundo)
        self.assertEqual(reciente.subieron, 1)
        self.assertEqual(reciente.bajaron, 1)
        self.assertEqual(reciente.sin_historial, 1)
        self.assertEqual(reciente.productos, 3)

        subio = reciente.items.filter(codigo="0001").first()
        self.assertEqual(subio.variacion, ItemInventario.Variacion.SUBIO)
        self.assertEqual(subio.diferencia, Decimal("200.00"))
        bajo = reciente.items.get(codigo="0002")
        self.assertEqual(bajo.variacion, ItemInventario.Variacion.BAJO)
        self.assertEqual(bajo.diferencia, Decimal("-500.00"))

    def test_un_corte_viejo_recalcula_el_posterior(self):
        importar_excel(
            _excel(
                [("0001", "A", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "2-TIENDA CENTRO", 100, 1)],
                "2026-11-24 10:00 am",
                "nuevo.xlsx",
            )
        )
        importar_excel(
            _excel(
                [("0001", "A", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "2-TIENDA CENTRO", 80, 1)],
                "2026-11-20 10:00 am",
                "viejo.xlsx",
            )
        )
        reciente = ItemInventario.objects.get(carga__fecha_corte__day=24)
        anterior = ItemInventario.objects.get(carga__fecha_corte__day=20)
        self.assertEqual(anterior.variacion, ItemInventario.Variacion.SIN_HISTORIAL)
        self.assertEqual(reciente.variacion, ItemInventario.Variacion.SUBIO)
        self.assertEqual(reciente.costo_anterior, Decimal("80.00"))

    def test_la_lista_muestra_tabla_y_tarjetas(self):
        importar_excel(
            _excel(
                [("0001", "iPhone 15", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS ROSADO EXH", "CELULARES", "2-TIENDA CENTRO", 1000, 2)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.get("/")
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'id="tabla-inventario"')
        self.assertContains(respuesta, "datatables.min.js")
        self.assertEqual(respuesta.content.decode().count('class="marcar"'), 1)
        self.assertContains(respuesta, 'data-etiqueta="Bodegas"')
        self.assertContains(respuesta, 'data-etiqueta="Otros proveedores"')
        self.assertContains(respuesta, "iPhone 15")
        self.assertContains(respuesta, 'aria-label="Rosa"')
        self.assertContains(respuesta, 'class="punto"')
        self.assertContains(respuesta, "Primera vez")
        self.assertContains(respuesta, "Difusión")
        self.assertContains(respuesta, 'class="precio-fijo">1<')
        self.assertContains(respuesta, 'class="precio-fijo">2<')
        self.assertNotContains(respuesta, "Costo promedio")
        self.assertContains(respuesta, "Centro")
        self.assertContains(respuesta, 'class="marcar"')
        self.assertContains(respuesta, "WhatsApp")
        self.assertContains(respuesta, "menu-movil")
        self.assertContains(respuesta, 'data-copiar="0001"')
        self.assertContains(respuesta, 'data-ram="6 GB"')
        self.assertContains(respuesta, 'data-clase="Exhibición"')
        self.assertContains(respuesta, 'data-bodegas="Centro"')
        self.assertContains(respuesta, "inventario/mensaje.js")
        self.assertContains(respuesta, "Agrupar por referencia")
        self.assertContains(respuesta, "Agrupar por clase")
        self.assertContains(respuesta, "Copiar código")
        self.assertContains(respuesta, 'name="ram"')
        self.assertContains(respuesta, "Memoria")

        historial = self.client.get("/producto/0001/")
        self.assertEqual(historial.status_code, 200)
        self.assertContains(historial, "$ 1")

    def test_promedia_el_costo_y_suma_la_existencia(self):
        importar_excel(
            _excel(
                [
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 320, 1),
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "5-ALMACENAMIENTO", 330, 3),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.get("/")
        self.assertContains(respuesta, 'class="precio-fijo">1<')
        self.assertContains(respuesta, "Monterrey")
        self.assertContains(respuesta, "Almacenamiento")
        self.assertContains(respuesta, "Costo promedio")
        self.assertContains(respuesta, "Monterrey C1 P")
        self.assertContains(respuesta, "Almacenamiento C3 P")
        self.assertContains(respuesta, 'class="existencia">4<')

    def test_el_excel_descarga_lo_filtrado(self):
        importar_excel(
            _excel(
                [
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 320, 1),
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "5-ALMACENAMIENTO", 330, 3),
                    ("0002", "Otro", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL EXH", "CELULARES", "2-TIENDA CENTRO", 100, 1),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.get("/descargar/?clase=Exhibición&color=Negro")
        self.assertEqual(
            respuesta["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        libro = load_workbook(BytesIO(respuesta.content))
        filas = list(libro.active.iter_rows(values_only=True))
        self.assertEqual(filas[1][0], "0001")
        self.assertIsNone(filas[1][9])
        self.assertEqual(filas[1][11], 325)
        self.assertEqual(filas[1][12], 338.13)
        self.assertEqual(filas[1][13], 6.5)
        self.assertEqual(filas[1][14], 2)
        self.assertEqual(filas[1][17], "Sí")
        self.assertEqual(len(filas), 2)

    def test_un_filtro_acepta_varias_opciones(self):
        importar_excel(
            _excel(
                [
                    ("0001", "Negro", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 320, 1),
                    ("0002", "Azul", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 100, 1),
                    ("0003", "Verde", "CELULAR APPLE IPHONE 12 5G 4+128GB S-FIS VERDE USADO", "CELULARES", "2-TIENDA CENTRO", 80, 1),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.get("/?clase=Exhibición&clase=Nuevo")
        self.assertContains(respuesta, "0001")
        self.assertContains(respuesta, "0002")
        self.assertNotContains(respuesta, "0003")
        self.assertContains(respuesta, "multiple")

    def test_marcar_pinta_la_fila_y_se_puede_filtrar(self):
        importar_excel(
            _excel(
                [
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS NEGRO EXH", "CELULARES", "4-MONTERREY", 320, 1),
                    ("0002", "Otro", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 100, 1),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.post("/marcar/", {"codigo": "0001"})
        self.assertEqual(respuesta.status_code, 200)
        self.assertTrue(respuesta.json()["marcado"])
        pagina = self.client.get("/")
        self.assertContains(pagina, 'class="marcada" data-fila="0001"')
        self.assertContains(pagina, "Desmarcar")
        self.assertContains(pagina, "Desmarcar todo")
        ocultos = self.client.get("/?marcado=sin_marcar")
        self.assertNotContains(ocultos, 'data-fila="0001"')
        self.assertContains(ocultos, 'data-fila="0002"')
        carga = ItemInventario.objects.get(codigo="0001").carga_id
        self.client.post("/desmarcar/", {"carga": carga, "siguiente": "/"})
        self.assertFalse(PrecioReferencia.objects.get(codigo="0001").marcado)

    def test_los_margenes_se_pueden_cambiar(self):
        importar_excel(
            _excel(
                [("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000000, 1)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.post("/margenes/", {"minimo": "10", "maximo": "20", "siguiente": "/"})
        self.assertEqual(respuesta.status_code, 302)
        pagina = self.client.get("/")
        self.assertContains(pagina, 'class="precio-fijo">1100<')
        self.assertContains(pagina, 'data-campo="difusion" value="1122"')
        self.assertContains(pagina, 'class="precio-fijo">1200<')

    def test_editar_el_margen_recalcula_difusion_y_renta(self):
        importar_excel(
            _excel(
                [("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000000, 1)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.post("/precios/", {"codigo": "0001", "campo": "margen", "valor": "4"})
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertEqual(datos["texto"]["minimo"], "$ 1.020")
        self.assertEqual(datos["texto"]["maximo"], "$ 1.040")
        self.assertEqual(datos["texto"]["difusion"], "$ 1.061")
        self.assertEqual(datos["texto"]["renta"], "$ 40")
        self.assertEqual(datos["texto"]["margen"], "4.00%")
        self.assertEqual(ItemInventario.objects.get(codigo="0001").costo, Decimal("1000000.00"))

        difundido = self.client.post("/precios/", {"codigo": "0001", "campo": "difusion", "valor": "1061"})
        self.assertEqual(difundido.status_code, 200)
        self.assertEqual(difundido.json()["texto"]["margen"], "4.02%")
        self.assertEqual(ItemInventario.objects.get(codigo="0001").costo, Decimal("1000000.00"))

        pagina = self.client.get("/")
        self.assertContains(pagina, "Editar precios")
        self.assertContains(pagina, 'data-campo="renta"')

    def test_el_margen_masivo_solo_toca_la_vista_filtrada(self):
        importar_excel(
            _excel(
                [
                    ("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL EXH", "CELULARES", "4-MONTERREY", 1000000, 1),
                    ("0002", "Otro", "CELULAR APPLE IPHONE 13 5G 4+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000000, 1),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        respuesta = self.client.post(
            "/margen-vista/",
            {"margen": "8", "siguiente": "/?clase=Exhibición"},
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(PrecioReferencia.objects.get(codigo="0001").margen, Decimal("8.00"))
        self.assertFalse(PrecioReferencia.objects.filter(codigo="0002").exists())
        pagina = self.client.get("/?clase=Exhibición")
        self.assertContains(pagina, "Aplicar a la vista")
        self.assertContains(pagina, 'data-campo="difusion" value="1102"')
        self.assertContains(pagina, 'class="precio-fijo">1020<')

    def test_el_filtro_de_equipos_agrupa_el_modelo_sin_caracteristicas(self):
        importar_excel(
            _excel(
                [
                    ("0001", "A", "CELULAR APPLE IPHONE 17 5G 12+256GB E-SIM LILA NUEVO", "CELULARES", "4-MONTERREY", 1000, 1),
                    ("0002", "B", "CELULAR APPLE IPHONE 17 PRO 5G 12+256GB E-SIM NEGRO NUEVO", "CELULARES", "4-MONTERREY", 1000, 1),
                    ("0003", "C", "CELULAR APPLE IPHONE 17 PRO MAX 5G 12+512GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000, 1),
                    ("0004", "D", "CELULAR APPLE IPHONE 17 5G 8+128GB S-FIS NEGRO EXH", "CELULARES", "2-TIENDA CENTRO", 1000, 1),
                ],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        pagina = self.client.get("/")
        self.assertContains(pagina, 'name="equipo"')
        self.assertContains(pagina, ">iPhone 17<")
        self.assertContains(pagina, ">iPhone 17 Pro<")
        self.assertContains(pagina, ">iPhone 17 Pro Max<")
        solo = self.client.get("/", {"equipo": "IPHONE 17"})
        self.assertContains(solo, 'data-fila="0001"')
        self.assertContains(solo, 'data-fila="0004"')
        self.assertNotContains(solo, 'data-fila="0002"')
        self.assertNotContains(solo, 'data-fila="0003"')

    def test_la_tabla_de_equipos_usa_datatables(self):
        filas = [
            (
                f"{indice:04d}",
                f"Equipo {indice:02d}",
                "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO",
                "CELULARES",
                "4-MONTERREY",
                1000,
                1,
            )
            for indice in range(1, 26)
        ]
        importar_excel(_excel(filas, "2026-11-24 7:38 pm", "informe.xlsx"))
        pagina = self.client.get("/")
        html = pagina.content.decode()
        self.assertContains(pagina, 'id="tabla-inventario"')
        self.assertContains(pagina, "datatables.min.js")
        self.assertContains(pagina, "Mostrar _MENU_ equipos")
        self.assertContains(pagina, ">Facturar<")
        self.assertContains(pagina, 'data-fila="0001"')
        self.assertContains(pagina, 'data-fila="0021"')
        self.assertNotContains(pagina, 'name="por_pagina"')
        self.assertEqual(html.count('class="marcar"'), 25)

    def test_margen_renta_y_difusion_pueden_ser_negativos(self):
        importar_excel(
            _excel(
                [("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000000, 1)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        margen = self.client.post("/precios/", {"codigo": "0001", "campo": "margen", "valor": "-10"})
        self.assertEqual(margen.status_code, 200)
        self.assertEqual(margen.json()["texto"]["margen"], "-10.00%")
        self.assertEqual(margen.json()["texto"]["renta"], "−$ 100")
        self.assertEqual(margen.json()["texto"]["difusion"], "$ 918")
        renta = self.client.post("/precios/", {"codigo": "0001", "campo": "renta", "valor": "-50"})
        self.assertEqual(renta.status_code, 200)
        self.assertEqual(renta.json()["texto"]["margen"], "-5.00%")
        difusion = self.client.post("/precios/", {"codigo": "0001", "campo": "difusion", "valor": "-100"})
        self.assertEqual(difusion.status_code, 200)
        self.assertEqual(difusion.json()["texto"]["difusion"], "−$ 100")
        self.assertTrue(difusion.json()["texto"]["margen"].startswith("-"))
        masivo = self.client.post("/margen-vista/", {"margen": "-4", "siguiente": "/"})
        self.assertEqual(masivo.status_code, 302)
        self.assertEqual(PrecioReferencia.objects.get(codigo="0001").margen, Decimal("-4.00"))

    def test_depura_familias_y_bodegas_que_no_entran(self):
        carga = importar_excel(
            _excel(
                [("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000, 1)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        ItemInventario.objects.create(
            carga=carga,
            codigo="0099",
            nombre="Vidrio",
            familia="ACCESORIOS",
            bodega="5-ALMACENAMIENTO",
            costo=Decimal("10.00"),
            existencia=Decimal("1.00"),
            variacion=ItemInventario.Variacion.SIN_HISTORIAL,
        )
        depurar_cargas()
        self.assertFalse(carga.items.filter(codigo="0099").exists())
        self.assertEqual(carga.items.count(), 1)

    def test_el_punto_de_color_no_depende_de_mayusculas(self):
        self.assertEqual(punto_color("Azul Claro"), "#7dd3fc")
        self.assertEqual(punto_color("Negro Titanio"), "#3f3a36")
        self.assertEqual(punto_color("Desert Titanio"), "#c4b49a")
        self.assertTrue(punto_color("Color Raro").startswith("hsl("))

    def test_el_precio_se_muestra_en_miles_redondeado_hacia_arriba(self):
        self.assertEqual(peso(Decimal("1332800")), "$ 1.333")
        self.assertEqual(peso(Decimal("960938")), "$ 961")
        self.assertEqual(peso(Decimal("1332000")), "$ 1.332")
        self.assertEqual(peso(Decimal("2139592.08")), "$ 2.140")


class BaratechTests(TestCase):
    def tearDown(self):
        usar_catalogo([])

    def test_compara_cada_proveedor_con_la_difusion(self):
        referencia = type(
            "Referencia",
            (),
            {
                "descripcion": "CELULAR APPLE IPHONE 15 PRO MAX 5G 8+256GB E-SIM NEGRO TITANIUM EXH",
                "nombre": "iPhone 15 Pro Max",
                "clase": "Exhibición",
                "color": "Negro Titanio",
                "difusion": Decimal("5000000"),
                "almacenamiento": "256 GB",
                "tipo_sim": "E-SIM",
            },
        )()
        ofertas = cotizaciones(
            referencia,
            [
                {
                    "nombre": "iPhone 15 Pro Max 256GB e-SIM",
                    "condicion": "grado_a",
                    "ofertas": [
                        {"proveedor": "Villegas", "precio": "4800000.00", "etiquetas": {"colores": ["negro"]}},
                        {"proveedor": "Boom", "precio": "5200000.00", "etiquetas": {"colores": ["negro"]}},
                        {"proveedor": "Igual", "precio": "5000000.00", "etiquetas": {"colores": ["negro"]}},
                        {"proveedor": "Otro color", "precio": "1000000.00", "etiquetas": {"colores": ["blanco"]}},
                    ],
                },
                {
                    "nombre": "iPhone 15 Pro Max 256GB e-SIM",
                    "condicion": "usado",
                    "ofertas": [
                        {"proveedor": "No entra", "precio": "3000000.00", "etiquetas": {"colores": ["negro"]}},
                    ],
                },
            ],
        )
        self.assertEqual([oferta["proveedor"] for oferta in ofertas], ["Villegas", "Igual", "Boom"])
        self.assertEqual([oferta["simbolo"] for oferta in ofertas], ["↑", "=", "↓"])
        self.assertEqual(ofertas[0]["condicion"], "Grado A")
        self.assertEqual(
            promedio_diferencia(Decimal("1140000"), [Decimal("1080000"), Decimal("1150000"), Decimal("1180000")]),
            Decimal("3333.33"),
        )
        self.assertEqual(
            precio_sugerido([Decimal("1080000"), Decimal("1150000"), Decimal("1180000")]),
            Decimal("1136666.67"),
        )

    def test_la_consulta_guarda_solo_el_grado_de_la_clase(self):
        usar_catalogo(
            [
                {
                    "nombre": "iPhone 15 128GB SIM-F",
                    "condicion": "grado_a",
                    "ofertas": [
                        {"proveedor": "Villegas", "precio": "900.00", "etiquetas": {"colores": ["rosa"]}},
                        {"proveedor": "Boom", "precio": "2000.00", "etiquetas": {"colores": ["rosa"]}},
                    ],
                },
                {
                    "nombre": "iPhone 15 128GB SIM-F",
                    "condicion": "usado",
                    "ofertas": [
                        {"proveedor": "No entra", "precio": "100.00", "etiquetas": {"colores": ["rosa"]}},
                    ],
                },
            ]
        )
        carga = importar_excel(
            _excel(
                [("0001", "iPhone 15", "CELULAR APPLE IPHONE 15 5G 6+128GB S-FIS ROSADO EXH", "CELULARES", "2-TIENDA CENTRO", 1000, 2)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        antes = self.client.get("/")
        self.assertContains(antes, "Consultar otros proveedores")
        self.assertContains(antes, "Proveedores")
        self.assertContains(antes, 'id="consultar-proveedores"')
        self.assertContains(antes, "spinner")
        self.assertNotContains(antes, "Villegas")
        self.assertNotContains(antes, ">Variación<")
        self.assertContains(antes, "existencia-bloque")
        CotizacionProveedor.objects.create(
            codigo="9999",
            proveedor="Viejo",
            condicion="Grado A",
            precio=Decimal("1"),
            orden=0,
        )
        respuesta = self.client.post(
            "/proveedores/",
            {"carga": carga.pk, "siguiente": "/"},
            follow=True,
        )
        self.assertContains(respuesta, "Se cruzó 1 producto del corte 24/11/2026 19:38.")
        self.assertFalse(CotizacionProveedor.objects.filter(proveedor="Viejo").exists())
        self.assertTrue(CotizacionProveedor.objects.filter(proveedor="Villegas", codigo="0001").exists())
        self.assertTrue(OfertaBaratech.objects.filter(proveedor="Villegas").exists())
        self.assertTrue(OfertaBaratech.objects.filter(proveedor="No entra").exists())
        html = respuesta.content.decode()
        self.assertLess(html.index(">Bodegas<"), html.index(">Otros proveedores<"))
        self.assertContains(respuesta, "Villegas")
        self.assertContains(respuesta, "Boom")
        self.assertContains(respuesta, "Grado A")
        self.assertNotContains(respuesta, "No entra")
        self.assertContains(respuesta, "flecha-sube")
        self.assertContains(respuesta, "flecha-baja")
        self.assertContains(respuesta, 'stroke-width="2.6"')
        self.assertContains(respuesta, "Diferencia Promedio")
        self.assertContains(respuesta, "Sugerido")
        self.assertContains(respuesta, "−$ 1")
        CotizacionProveedor.objects.create(
            codigo="9999",
            proveedor="Viejo",
            condicion="Grado A",
            precio=Decimal("1"),
            orden=0,
        )
        descarga = self.client.post("/proveedores/", {"accion": "descargar", "carga": carga.pk})
        self.assertTrue(descarga.json()["ok"])
        self.assertGreater(descarga.json()["ofertas"], 0)
        tabla = self.client.get("/proveedores/tabla/")
        self.assertContains(tabla, "Villegas")
        self.assertContains(tabla, "Boom")
        self.assertContains(tabla, "Precio desde")
        self.assertContains(tabla, "name=\"proveedor\"")
        solo = self.client.get("/proveedores/tabla/?proveedor=Villegas")
        self.assertContains(solo, "<td>Villegas</td>")
        self.assertNotContains(solo, "<td>Boom</td>")
        caros = self.client.get("/proveedores/tabla/?desde=2&hasta=2")
        self.assertContains(caros, "<td>Boom</td>")
        self.assertNotContains(caros, "<td>Villegas</td>")
        por_precio = self.client.get("/proveedores/tabla/?orden=-precio").content.decode()
        self.assertLess(por_precio.index("<td>Boom</td>"), por_precio.index("<td>Villegas</td>"))
        cruce = self.client.post(
            "/proveedores/",
            {"accion": "cruzar", "inicio": "0", "carga": carga.pk, "siguiente": "/"},
        )
        self.assertTrue(cruce.json()["terminado"])
        self.assertEqual(cruce.json()["mensaje"], "Se cruzó 1 producto del corte 24/11/2026 19:38.")
        self.assertFalse(CotizacionProveedor.objects.filter(proveedor="Viejo").exists())


class MensajeTests(TestCase):
    def test_hay_cuatro_plantillas_y_se_puede_elegir_cual_aplicar(self):
        self.assertEqual(PlantillaMensaje.objects.count(), 4)
        nombres = set(PlantillaMensaje.objects.values_list("nombre", flat=True))
        self.assertEqual(
            nombres,
            {"iPhones mayoristas", "Listado general", "Equipos usados", "Cierre iQlick"},
        )
        self.assertTrue(PlantillaMensaje.objects.get(nombre="iPhones mayoristas").aplicada)
        self.assertTrue(PlantillaMensaje.objects.get(nombre="Cierre iQlick").aplicada)
        pagina = self.client.get("/mensajes/")
        self.assertContains(pagina, "iPhones mayoristas")
        self.assertContains(pagina, "Nueva plantilla")
        self.assertContains(pagina, 'class="suiche suiche-on"')
        self.assertContains(pagina, ">Estado<")
        inventario = self.client.get("/")
        self.assertEqual(inventario.status_code, 302 if inventario.status_code == 302 else 200)
        crear = self.client.post(
            "/mensajes/nueva/",
            {"nombre": "Promo semana", "tipo": "encabezado", "mensaje": "Hola mayoristas", "aplicar": "1"},
        )
        self.assertRedirects(crear, "/mensajes/")
        promo = PlantillaMensaje.objects.get(nombre="Promo semana")
        self.assertTrue(promo.aplicada)
        self.assertFalse(PlantillaMensaje.objects.get(nombre="iPhones mayoristas").aplicada)
        self.assertTrue(PlantillaMensaje.objects.get(nombre="Cierre iQlick").aplicada)
        editar = self.client.post(
            f"/mensajes/{promo.pk}/",
            {"nombre": "Promo semana", "tipo": "encabezado", "mensaje": "Hola de nuevo"},
        )
        self.assertRedirects(editar, "/mensajes/")
        promo.refresh_from_db()
        self.assertEqual(promo.mensaje, "Hola de nuevo")
        self.assertFalse(promo.aplicada)
        self.client.post(f"/mensajes/{promo.pk}/eliminar/")
        self.assertFalse(PlantillaMensaje.objects.filter(nombre="Promo semana").exists())

    def test_el_inventario_ofrece_seleccionar_la_plantilla(self):
        importar_excel(
            _excel(
                [("0001", "iPhone", "CELULAR APPLE IPHONE 15 5G 6+128GB E-SIM AZUL NUEVO", "CELULARES", "4-MONTERREY", 1000, 1)],
                "2026-11-24 7:38 pm",
                "informe.xlsx",
            )
        )
        pagina = self.client.get("/")
        html = pagina.content.decode()
        cabecera = html.split("</header>", 1)[0]
        self.assertIn('href="/mensajes/"', cabecera)
        self.assertIn("Mensajes", cabecera)
        self.assertContains(pagina, "Seleccionar mensaje")
        self.assertContains(pagina, "iPhones mayoristas")
        self.assertContains(pagina, "Listado general")
        self.assertContains(pagina, "Equipos usados")
        barra = html.split('id="barra-difusion"', 1)[1].split("</div>", 1)[0]
        self.assertIn(">Mensaje<", barra)
        self.assertIn(">Facturar<", barra)
        self.assertIn("/facturar/?carga=", barra)
        self.assertNotContains(pagina, "panel-carrito")
        acciones = html.split('class="acciones-lista"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn(">Mensajes<", acciones)
        self.assertNotIn("abrir-facturar", acciones)
        usados = PlantillaMensaje.objects.get(nombre="Equipos usados")
        self.client.post(f"/mensajes/{usados.pk}/estado/", {})
        usados.refresh_from_db()
        self.assertFalse(usados.activa)
        self.assertNotContains(self.client.get("/"), "Equipos usados")
        iphones = PlantillaMensaje.objects.get(nombre="iPhones mayoristas")
        self.client.post(f"/mensajes/{iphones.pk}/estado/", {})
        iphones.refresh_from_db()
        self.assertFalse(iphones.activa)
        self.assertFalse(iphones.aplicada)
        self.assertNotContains(self.client.get("/"), "iPhones mayoristas")


class CarteraTests(TestCase):
    def test_facturar_guarda_la_entrega_y_el_abono_no_pasa_del_saldo(self):
        import json

        respuesta = self.client.post(
            "/cartera/guardar/",
            {
                "cliente": "Juan Pérez",
                "factura": "F-100",
                "bodega": "Mayorista",
                "observaciones": "Entregar en la tarde",
                "plazo": "8",
                "lineas": json.dumps(
                    [{"codigo": "0001", "nombre": "iPhone 15", "cantidad": 2, "precio": "1140"}]
                ),
            },
        )
        cuenta = CuentaCobro.objects.prefetch_related("lineas", "abonos").get()
        self.assertEqual(cuenta.cliente, "Juan Pérez")
        self.assertEqual(cuenta.factura, "F-100")
        self.assertEqual(cuenta.bodega, "Mayorista")
        self.assertEqual(cuenta.observaciones, "Entregar en la tarde")
        self.assertEqual(cuenta.plazo, "8 días")
        self.assertEqual(cuenta.situacion, "vigente")
        self.assertEqual(cuenta.total, Decimal("2280000.00"))
        self.assertEqual(cuenta.saldo, Decimal("2280000.00"))
        self.assertRedirects(respuesta, f"/cartera/{cuenta.pk}/?guardada=1")
        listado = self.client.get("/cartera/")
        self.assertContains(listado, "Juan Pérez")
        self.assertContains(listado, "F-100")
        self.assertContains(listado, "estado-vigente")
        self.assertContains(listado, f"factura: {timezone.localtime(cuenta.creada_en):%d/%m/%Y}")
        self.assertContains(listado, f"vence: {cuenta.vence_el:%d/%m/%Y}")
        self.assertContains(listado, "te recuerdo la compra")
        self.assertContains(listado, "Factura: F-100")
        self.assertContains(listado, "Bodega: Mayorista")
        self.assertContains(listado, "Observaciones: Entregar en la tarde")
        self.assertContains(listado, "Acuerdo de pago: 8 días")
        self.assertContains(listado, "Estado: Vigente")
        self.assertContains(listado, "2 × iPhone 15")
        self.assertContains(listado, "No hay abonos reportados.")
        self.assertContains(listado, "Saldo pendiente: $ 2.280")
        abono = self.client.post(
            f"/cartera/{cuenta.pk}/abonar/",
            {"valor": "1000", "nota": "primer abono"},
        )
        self.assertEqual(abono.status_code, 302)
        cuenta = CuentaCobro.objects.prefetch_related("lineas", "abonos").get()
        self.assertEqual(cuenta.pagado, Decimal("1000000.00"))
        self.assertEqual(cuenta.saldo, Decimal("1280000.00"))
        self.client.post(f"/cartera/{cuenta.pk}/abonar/", {"valor": "2000"})
        self.client.post(f"/cartera/{cuenta.pk}/abonar/", {"valor": "0"})
        self.assertEqual(Abono.objects.count(), 1)
        detalle = self.client.get(f"/cartera/{cuenta.pk}/")
        self.assertContains(detalle, "primer abono")
        self.assertContains(detalle, "Bodega Mayorista")
        self.assertContains(detalle, "Observaciones: Entregar en la tarde")
        self.assertContains(detalle, "iPhone 15")
        self.assertContains(detalle, "Pagado: $ 1.000")
        self.assertContains(detalle, "Saldo pendiente: $ 1.280")
        vacio = self.client.post("/cartera/guardar/", {"cliente": "", "plazo": "contado", "lineas": "[]"})
        self.assertEqual(vacio.status_code, 302)
        self.assertEqual(CuentaCobro.objects.count(), 1)
        sin_bodega = self.client.post(
            "/cartera/guardar/",
            {
                "cliente": "Juan Pérez",
                "factura": "F-101",
                "plazo": "contado",
                "lineas": json.dumps([{"codigo": "1", "nombre": "Equipo", "cantidad": 1, "precio": "10"}]),
            },
        )
        self.assertEqual(sin_bodega.status_code, 302)
        self.assertEqual(CuentaCobro.objects.count(), 1)

    def test_un_precio_negativo_queda_en_la_cuenta(self):
        import json

        self.client.post(
            "/cartera/guardar/",
            {
                "cliente": "Salida de stock",
                "factura": "F-0",
                "bodega": "Centro",
                "plazo": "contado",
                "lineas": json.dumps(
                    [{"codigo": "9", "nombre": "Equipo parado", "cantidad": 1, "precio": "-10"}]
                ),
            },
        )
        cuenta = CuentaCobro.objects.prefetch_related("lineas").get()
        self.assertEqual(cuenta.lineas.get().precio, Decimal("-10000.00"))
        self.assertEqual(cuenta.saldo, Decimal("-10000.00"))
        self.assertEqual(cuenta.estado, "Pagada")

    def test_la_devolucion_resta_el_saldo_y_se_puede_deshacer(self):
        import json

        self.client.post(
            "/cartera/guardar/",
            {
                "cliente": "Ana",
                "factura": "DEV-1",
                "bodega": "Monterrey",
                "plazo": "contado",
                "lineas": json.dumps(
                    [
                        {"codigo": "1", "nombre": "iPhone enviado", "cantidad": 1, "precio": "1000"},
                        {"codigo": "2", "nombre": "iPhone devuelto", "cantidad": 1, "precio": "500"},
                    ]
                ),
            },
        )
        cuenta = CuentaCobro.objects.prefetch_related("lineas", "abonos").get()
        self.assertEqual(cuenta.total, Decimal("1500000.00"))
        self.assertEqual(cuenta.devolucion, Decimal("0.00"))
        self.assertEqual(cuenta.saldo, Decimal("1500000.00"))
        devuelta = cuenta.lineas.get(nombre="iPhone devuelto")
        self.assertEqual(devuelta.estado, "enviado")
        detalle = self.client.get(f"/cartera/{cuenta.pk}/")
        self.assertContains(detalle, "estado-enviado")
        self.assertContains(detalle, ">Devolución<")
        marcada = self.client.post(f"/cartera/{cuenta.pk}/lineas/{devuelta.pk}/estado/")
        self.assertRedirects(marcada, f"/cartera/{cuenta.pk}/")
        cuenta = CuentaCobro.objects.prefetch_related("lineas", "abonos").get()
        self.assertEqual(cuenta.lineas.get(nombre="iPhone devuelto").estado, "devolucion")
        self.assertEqual(cuenta.devolucion, Decimal("500000.00"))
        self.assertEqual(cuenta.saldo, Decimal("1000000.00"))
        detalle = self.client.get(f"/cartera/{cuenta.pk}/")
        self.assertContains(detalle, "estado-devolucion")
        self.assertContains(detalle, "$ 1.500")
        self.assertContains(detalle, "$ 500")
        self.assertContains(detalle, "$ 1.000")
        self.assertContains(detalle, "Devolución: $ 500")
        self.assertContains(detalle, "iPhone devuelto — $ 500 — $ 500 — devolución")
        self.client.post(f"/cartera/{cuenta.pk}/abonar/", {"valor": "2000"})
        self.assertEqual(Abono.objects.count(), 0)
        self.client.post(f"/cartera/{cuenta.pk}/lineas/{devuelta.pk}/estado/")
        cuenta = CuentaCobro.objects.prefetch_related("lineas").get()
        self.assertEqual(cuenta.lineas.get(pk=devuelta.pk).estado, "enviado")
        self.assertEqual(cuenta.saldo, Decimal("1500000.00"))

    def test_facturar_abre_una_pantalla(self):
        pagina = self.client.get("/facturar/?carga=3")
        self.assertContains(pagina, "Guardar entrega")
        self.assertContains(pagina, "Tiempo de pago")
        self.assertContains(pagina, "Factura")
        self.assertContains(pagina, 'name="bodega"')
        self.assertContains(pagina, "Monterrey")
        self.assertContains(pagina, "Almacenamiento")
        self.assertContains(pagina, "Centro")
        self.assertContains(pagina, "Mayorista")
        self.assertContains(pagina, 'name="observaciones"')
        self.assertContains(pagina, 'name="envio"')
        self.assertContains(pagina, 'name="carga" value="3"')
        self.assertContains(pagina, "Volver al inventario")
        self.assertNotContains(pagina, "panel-carrito")

    def test_el_mismo_envio_no_guarda_dos_veces(self):
        import json

        datos = {
            "cliente": "Prueba",
            "factura": "99",
            "bodega": "Almacenamiento",
            "plazo": "contado",
            "envio": "envio-unico",
            "lineas": json.dumps([{"codigo": "1", "nombre": "Equipo", "cantidad": 1, "precio": "10"}]),
        }
        self.client.post("/cartera/guardar/", datos)
        repetido = self.client.post("/cartera/guardar/", datos)
        self.assertEqual(CuentaCobro.objects.count(), 1)
        cuenta = CuentaCobro.objects.get()
        self.assertRedirects(repetido, f"/cartera/{cuenta.pk}/?guardada=1")

    def test_cartera_filtra_cliente_fecha_y_estado(self):
        hoy = timezone.localdate()
        cuentas = {
            "vigente": CuentaCobro.objects.create(cliente="Ana", factura="FAC-VIG", plazo="30 días", vence_el=hoy + timedelta(days=20)),
            "alerta": CuentaCobro.objects.create(cliente="Ana", factura="FAC-ALE", plazo="8 días", vence_el=hoy + timedelta(days=5)),
            "proximo": CuentaCobro.objects.create(cliente="Luis", factura="FAC-PRO", plazo="8 días", vence_el=hoy + timedelta(days=1)),
            "vencido": CuentaCobro.objects.create(cliente="Luis", factura="FAC-VEN", plazo="Contado", vence_el=hoy - timedelta(days=2)),
        }
        for cuenta in cuentas.values():
            LineaCobro.objects.create(cuenta=cuenta, nombre="Equipo", cantidad=1, precio=Decimal("1000"))
        pagina = self.client.get("/cartera/", {"cliente": "Ana", "estado": "alerta"})
        self.assertContains(pagina, "estado-alerta")
        self.assertContains(pagina, "FAC-ALE")
        self.assertNotContains(pagina, "FAC-VIG")
        self.assertNotContains(pagina, "FAC-PRO")
        fechas = self.client.get(
            "/cartera/",
            {"desde": (hoy - timedelta(days=2)).isoformat(), "hasta": hoy.isoformat()},
        )
        self.assertContains(fechas, "FAC-VEN")
        self.assertNotContains(fechas, "FAC-ALE")
        self.assertNotContains(fechas, "FAC-PRO")
        self.assertContains(self.client.get("/cartera/", {"estado": "vencido"}), "estado-vencido")
        self.assertContains(self.client.get("/cartera/", {"estado": "proximo"}), "estado-proximo")
        self.assertContains(self.client.get("/cartera/", {"estado": "vigente"}), "estado-vigente")
        varios = self.client.get("/cartera/", {"cliente": ["Ana", "Luis"], "estado": ["vigente", "vencido"]})
        self.assertContains(varios, "FAC-VIG")
        self.assertContains(varios, "FAC-VEN")
        self.assertNotContains(varios, "FAC-ALE")
        self.assertNotContains(varios, "FAC-PRO")
        self.assertContains(varios, "select2.min.js")
        self.assertContains(varios, 'name="cliente" multiple')
        self.assertContains(varios, 'name="estado" multiple')
        self.assertContains(varios, 'data-etiqueta="Factura"')


def _excel(filas, fecha, nombre):
    libro = Workbook()
    hoja = libro.active
    hoja.append(["1"])
    hoja.append(["901981867 - 5"])
    hoja.append(["INFORME INVENTARIO DE PRODUCTOS"])
    hoja.append([])
    hoja.append(["Código", "Nombre", "Descripcion", "Familia", "Bodega", "Imp. Venta", "Costo", "Precio V.", "Existencia", "Fecha exportacion"])
    for codigo, nombre_producto, descripcion, familia, bodega, costo, existencia in filas:
        hoja.append([codigo, nombre_producto, descripcion, familia, bodega, None, costo, costo, existencia, fecha])
    buffer = BytesIO()
    libro.save(buffer)
    return SimpleUploadedFile(
        nombre,
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
