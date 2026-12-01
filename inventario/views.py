import logging
from decimal import Decimal, InvalidOperation
from io import BytesIO
from itertools import groupby
from urllib.parse import urlsplit

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.http import Http404, HttpResponse, JsonResponse, QueryDict, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from openpyxl import Workbook

from inventario.baratech import con_flecha, cotizaciones, descarga_con_pasos, precio_sugerido, promedio_diferencia

logger = logging.getLogger(__name__)
from inventario.carga import ErrorCarga, carga_siguiente, importar_excel, recalcular_variacion
from inventario.models import CargaInventario, CotizacionProveedor, ItemInventario, PrecioReferencia, margen_actual
from inventario.referencias import FACTOR_DIFUSION, listar_referencias, precios_de, promedio
from inventario.templatetags.inventario_extras import delta, en_miles, peso
from inventario.seleccion import etiqueta_bodega, orden_bodega


def lista(request):
    cargas = CargaInventario.objects.all()
    if request.GET.get("carga"):
        carga = get_object_or_404(CargaInventario, pk=request.GET.get("carga"))
    else:
        carga = cargas.first()

    filtros = _filtros(request)
    margen = margen_actual()
    referencias = []
    opciones = {}
    if carga:
        opciones = _opciones(carga)
        referencias = listar_referencias(carga, filtros, margen)

    paginador = Paginator(referencias, 30)
    pagina = paginador.get_page(request.GET.get("page"))
    if carga:
        _adjuntar_guardadas(pagina.object_list)
    parametros = request.GET.copy()
    parametros.pop("page", None)

    return render(
        request,
        "inventario/lista.html",
        {
            "cargas": cargas,
            "carga": carga,
            "pagina": pagina,
            "filtros": filtros,
            "opciones": opciones,
            "consulta": parametros.urlencode(),
            "hay_filtros": any(filtros.values()),
            "filtrados": len(referencias),
            "variaciones": ItemInventario.Variacion.choices,
            "margen": margen,
        },
    )


def descargar(request):
    if request.GET.get("carga"):
        carga = get_object_or_404(CargaInventario, pk=request.GET.get("carga"))
    else:
        carga = CargaInventario.objects.first()
    if carga is None:
        raise Http404("No hay inventario para descargar.")

    referencias = listar_referencias(carga, _filtros(request), margen_actual())
    _adjuntar_guardadas(referencias)
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Inventario"
    hoja.append(
        [
            "Código",
            "Nombre",
            "Clase",
            "Color",
            "Red",
            "SIM",
            "RAM",
            "Almacenamiento",
            "Bodegas",
            "Otros proveedores",
            "Existencia",
            "Costo",
            "Difusión",
            "Renta",
            "Margen %",
            "Precio mínimo",
            "Precio máximo",
            "Promediado",
            "Variación",
        ]
    )
    for fila in referencias:
        hoja.append(
            [
                fila.codigo,
                fila.nombre,
                fila.clase,
                fila.color,
                fila.red,
                fila.tipo_sim,
                fila.ram,
                fila.almacenamiento,
                ", ".join(
                    f"{sede['etiqueta']} C{_entero(sede['existencia'])} P {sede['costo']}"
                    for sede in fila.bodegas
                ),
                _texto_proveedores(fila.proveedores, fila.difusion),
                float(fila.existencia),
                float(fila.costo),
                float(fila.difusion),
                float(fila.renta),
                float(fila.margen_porcentaje),
                float(fila.precio_minimo),
                float(fila.precio_maximo),
                "Sí" if fila.promediado else "No",
                fila.get_variacion_display(),
            ]
        )

    buffer = BytesIO()
    libro.save(buffer)
    respuesta = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    respuesta["Content-Disposition"] = 'attachment; filename="inventario-ygstock.xlsx"'
    return respuesta


def cargar(request):
    if request.method == "POST":
        archivo = request.FILES.get("archivo")
        if not archivo:
            messages.error(request, "Selecciona el Excel descargado de YG.")
            return redirect("inventario:cargar")
        try:
            carga = importar_excel(archivo)
        except ErrorCarga as exc:
            messages.error(request, str(exc))
            return redirect("inventario:cargar")
        messages.success(request, _mensaje_carga(carga))
        return redirect(f"/?carga={carga.pk}")
    return render(request, "inventario/cargar.html")


def cargas(request):
    return render(request, "inventario/cargas.html", {"cargas": CargaInventario.objects.all()})


@require_POST
def eliminar_carga(request, pk):
    carga = get_object_or_404(CargaInventario, pk=pk)
    siguiente = carga_siguiente(carga)
    archivo = carga.archivo
    carga.delete()
    if siguiente:
        recalcular_variacion(siguiente)
    messages.success(request, f"Se eliminó la carga {archivo}.")
    return redirect("inventario:cargas")


@require_POST
def guardar_margenes(request):
    margen = margen_actual()
    destino = _destino(request.POST.get("siguiente"))
    try:
        minimo = Decimal((request.POST.get("minimo") or "2").replace(",", "."))
        maximo = Decimal((request.POST.get("maximo") or "4").replace(",", "."))
    except InvalidOperation:
        messages.error(request, "Los porcentajes deben ser números.")
        return redirect(destino)
    if minimo < 0 or maximo < 0 or maximo < minimo:
        messages.error(request, "El máximo tiene que ser igual o mayor que el mínimo.")
        return redirect(destino)
    margen.porcentaje_minimo = minimo.quantize(Decimal("0.01"))
    margen.porcentaje_maximo = maximo.quantize(Decimal("0.01"))
    margen.save()
    messages.success(
        request,
        f"Rango sobre el costo: mínimo {margen.porcentaje_minimo}% y máximo {margen.porcentaje_maximo}%.",
    )
    return redirect(destino)


@require_POST
def aplicar_margen_vista(request):
    destino = _destino(request.POST.get("siguiente"))
    try:
        margen = Decimal((request.POST.get("margen") or "").replace(",", ".").replace("%", ""))
    except InvalidOperation:
        messages.error(request, "El margen tiene que ser un número.")
        return redirect(destino)
    margen = margen.quantize(Decimal("0.01"))
    if margen < 0 or margen > 1000:
        messages.error(request, "El margen tiene que estar entre 0 y 1000.")
        return redirect(destino)

    carga, filtros = _vista(destino)
    if carga is None:
        messages.error(request, "No hay inventario cargado.")
        return redirect(destino)

    codigos = [fila.codigo for fila in listar_referencias(carga, filtros, margen_actual())]
    if not codigos:
        messages.error(request, "La vista no tiene productos para aplicar el margen.")
        return redirect(destino)

    existentes = {
        fila.codigo: fila for fila in PrecioReferencia.objects.filter(codigo__in=codigos)
    }
    crear = []
    actualizar = []
    for codigo in codigos:
        fila = existentes.get(codigo)
        if fila is None:
            crear.append(PrecioReferencia(codigo=codigo, margen=margen))
        else:
            fila.margen = margen
            actualizar.append(fila)
    with transaction.atomic():
        if crear:
            PrecioReferencia.objects.bulk_create(crear)
        if actualizar:
            PrecioReferencia.objects.bulk_update(actualizar, ["margen"])
    messages.success(request, f"Margen {margen}% aplicado a {len(codigos)} productos de la vista.")
    return redirect(destino)


@require_POST
def marcar_fila(request):
    codigo = (request.POST.get("codigo") or "").strip()
    if not ItemInventario.objects.filter(codigo=codigo).exists():
        return JsonResponse({"error": "Ese código no está en el inventario."}, status=404)
    ajuste, _ = PrecioReferencia.objects.get_or_create(codigo=codigo)
    ajuste.marcado = not ajuste.marcado
    ajuste.save(update_fields=["marcado"])
    return JsonResponse({"marcado": ajuste.marcado})


@require_POST
def consultar_proveedores(request):
    destino = _destino(request.POST.get("siguiente"))
    carga = _carga_pedida(request.POST.get("carga"))
    if request.headers.get("X-Progreso") == "1":
        respuesta = StreamingHttpResponse(
            _flujo_proveedores(request, carga, destino),
            content_type="text/plain; charset=utf-8",
        )
        respuesta["Cache-Control"] = "no-cache, no-transform"
        respuesta["X-Accel-Buffering"] = "no"
        return respuesta
    for tipo, texto in _pasos_consulta(carga):
        if tipo == "error":
            messages.error(request, texto)
            return redirect(destino)
        if tipo == "ok":
            messages.success(request, texto)
            return redirect(destino)
    messages.error(request, "No se pudo consultar otros proveedores.")
    return redirect(destino)


def _carga_pedida(crudo):
    if crudo and str(crudo).isdigit():
        return CargaInventario.objects.filter(pk=int(crudo)).first()
    return CargaInventario.objects.first()


def _flujo_proveedores(request, carga, destino):
    for tipo, texto in _pasos_consulta(carga):
        if tipo == "paso":
            yield f"PASO {texto}\n"
        elif tipo == "error":
            yield f"ERROR\t{destino}\t{texto}\n"
        elif tipo == "ok":
            yield f"OK\t{destino}\t{texto}\n"


def _pasos_consulta(carga):
    try:
        yield from _pasos_consulta_de(carga)
    except Exception:
        logger.exception("Error al consultar proveedores")
        yield ("error", "No se pudo consultar otros proveedores.")


def _pasos_consulta_de(carga):
    """Cruza solo el corte elegido (el del filtro, o el último si no hay filtro)."""

    if carga is None:
        yield ("error", "No hay inventario cargado.")
        return
    fecha = timezone.localtime(carga.fecha_corte).strftime("%d/%m/%Y %H:%M")
    connection.close()
    filas = []
    error = ""
    for evento in descarga_con_pasos():
        if evento[0] == "paso":
            yield ("paso", evento[1])
        else:
            filas = evento[1]
            error = evento[2]
    if error or not filas:
        yield ("error", error or "No se pudo consultar Baratech.")
        return
    yield ("paso", f"Cruzando el corte {fecha}…")
    referencias = listar_referencias(carga, {}, margen_actual())
    nuevas = []
    con_cotizacion = 0
    for referencia in referencias:
        try:
            ofertas = cotizaciones(referencia, filas)
        except Exception:
            logger.exception("No se pudo cruzar %s", referencia.codigo)
            continue
        if not ofertas:
            continue
        con_cotizacion += 1
        for orden, oferta in enumerate(ofertas):
            nuevas.append(
                CotizacionProveedor(
                    codigo=referencia.codigo[:64],
                    proveedor=(oferta["proveedor"] or "")[:120],
                    condicion=(oferta["condicion"] or "")[:40],
                    precio=oferta["precio"],
                    orden=orden,
                )
            )
    yield ("paso", "Guardando proveedores…")
    try:
        with transaction.atomic():
            CotizacionProveedor.objects.all().delete()
            if nuevas:
                CotizacionProveedor.objects.bulk_create(nuevas, batch_size=500)
    except DatabaseError:
        logger.exception("No se pudieron guardar las cotizaciones")
        yield ("error", "No se pudieron guardar los proveedores.")
        return
    if con_cotizacion == 1:
        texto = f"Se cruzó 1 producto del corte {fecha}."
    else:
        texto = f"Se cruzaron {con_cotizacion} productos del corte {fecha}."
    yield ("ok", texto)


@require_POST
def desmarcar_todo(request):
    destino = _destino(request.POST.get("siguiente"))
    crudo = request.POST.get("carga") or ""
    if crudo.isdigit():
        carga = CargaInventario.objects.filter(pk=int(crudo)).first()
    else:
        carga = CargaInventario.objects.first()
    if carga is None:
        messages.error(request, "No hay inventario cargado.")
        return redirect(destino)
    codigos = carga.items.values_list("codigo", flat=True).distinct()
    cantidad = PrecioReferencia.objects.filter(codigo__in=codigos, marcado=True).update(marcado=False)
    messages.success(request, f"Se desmarcaron {cantidad} productos.")
    return redirect(destino)


@require_POST
def guardar_precio(request):
    codigo = (request.POST.get("codigo") or "").strip()
    campo = request.POST.get("campo") or ""
    if campo not in {"difusion", "renta", "margen"}:
        return JsonResponse({"error": "Ese dato no se puede editar."}, status=400)

    if request.POST.get("carga"):
        carga = get_object_or_404(CargaInventario, pk=request.POST.get("carga"))
    else:
        carga = CargaInventario.objects.first()
    if carga is None:
        return JsonResponse({"error": "No hay inventario cargado."}, status=404)

    items = list(carga.items.filter(codigo=codigo))
    if not items:
        return JsonResponse({"error": "Ese código no está en este corte."}, status=404)
    costo = promedio(item.costo for item in items)
    if costo <= 0:
        return JsonResponse({"error": "El costo de este producto es cero."}, status=400)

    try:
        valor = Decimal((request.POST.get("valor") or "").replace(",", ".").replace("%", ""))
    except InvalidOperation:
        return JsonResponse({"error": "Escribe un número."}, status=400)

    rango = margen_actual()
    ajuste, _ = PrecioReferencia.objects.get_or_create(codigo=codigo)
    operativo = ajuste.margen if ajuste.margen is not None else rango.porcentaje_minimo

    if campo == "margen":
        operativo = valor
    elif campo == "difusion":
        base = (valor * Decimal(1000) / FACTOR_DIFUSION).quantize(Decimal("0.01"))
        operativo = (base / costo - 1) * Decimal(100)
    else:
        operativo = valor * Decimal(1000) / costo * Decimal(100)

    operativo = operativo.quantize(Decimal("0.01"))
    if operativo < 0 or operativo > 1000:
        return JsonResponse({"error": "El porcentaje tiene que estar entre 0 y 1000."}, status=400)

    ajuste.margen = operativo
    ajuste.save()
    return _respuesta_precios(costo, operativo, rango.porcentaje_minimo, rango.porcentaje_maximo)


def historial(request, codigo):
    items = list(
        ItemInventario.objects.filter(codigo=codigo)
        .select_related("carga")
        .order_by("carga__fecha_corte", "carga_id", "bodega")
    )
    if not items:
        raise Http404("No hay historial para este código.")

    margen = margen_actual()
    grupos = []
    for _, filas in groupby(items, key=lambda item: item.carga_id):
        grupos.append(listar_referencias_de(list(filas), margen))
    maximo = max((grupo.costo for grupo in grupos), default=Decimal("1")) or Decimal("1")
    for grupo in grupos:
        grupo.altura = max(4, int((grupo.costo / maximo) * 100))

    return render(
        request,
        "inventario/historial.html",
        {
            "producto": grupos[-1],
            "grupos": grupos,
            "codigo": codigo,
        },
    )


def listar_referencias_de(filas, margen):
    from inventario.referencias import Referencia

    ajuste = PrecioReferencia.objects.filter(codigo=filas[0].codigo).first()
    return Referencia(filas, margen, ajuste)


def _vista(destino):
    params = QueryDict(urlsplit(destino).query)
    crudo = params.get("carga") or ""
    if crudo.isdigit():
        carga = CargaInventario.objects.filter(pk=int(crudo)).first()
    elif crudo:
        carga = None
    else:
        carga = CargaInventario.objects.first()
    return carga, _filtros_de(params)


def _filtros(request):
    return _filtros_de(request.GET)


def _filtros_de(params):
    def varios(nombre):
        return [valor for valor in params.getlist(nombre) if valor]

    return {
        "q": (params.get("q") or "").strip(),
        "bodega": varios("bodega"),
        "clase": varios("clase"),
        "color": varios("color"),
        "red": varios("red"),
        "tipo_sim": varios("tipo_sim"),
        "ram": varios("ram"),
        "almacenamiento": varios("almacenamiento"),
        "variacion": varios("variacion"),
        "marcado": varios("marcado"),
    }


def _opciones(carga):
    base = carga.items.all()
    bodegas = sorted(set(base.exclude(bodega="").values_list("bodega", flat=True)), key=orden_bodega)
    return {
        "bodegas": [{"valor": nombre, "etiqueta": etiqueta_bodega(nombre)} for nombre in bodegas],
        "clases": _valores(base, "clase"),
        "colores": _valores(base, "color"),
        "redes": _valores(base, "red"),
        "sims": _valores(base, "tipo_sim"),
        "rams": _medidas(_valores(base, "ram")),
        "memorias": _medidas(_valores(base, "almacenamiento")),
    }


def _valores(items, campo):
    return list(items.exclude(**{campo: ""}).values_list(campo, flat=True).distinct().order_by(campo))


def _medidas(valores):
    def clave(texto):
        partes = str(texto).split()
        try:
            numero = int(partes[0])
        except (IndexError, ValueError):
            numero = 0
        factor = 1024 if len(partes) > 1 and partes[1] == "TB" else 1
        return numero * factor

    return sorted(valores, key=clave)


def _destino(valor):
    destino = valor or "/"
    if not destino.startswith("/") or destino.startswith("//"):
        return "/"
    return destino


def _respuesta_precios(costo, margen_operativo, porcentaje_minimo, porcentaje_maximo):
    datos = precios_de(costo, margen_operativo, porcentaje_minimo, porcentaje_maximo)
    return JsonResponse(
        {
            "texto": {
                "difusion": peso(datos["difusion"]),
                "minimo": peso(datos["minimo"]),
                "maximo": peso(datos["maximo"]),
                "renta": peso(datos["renta"]),
                "margen": f"{datos['margen']}%",
            },
            "cop": {"difusion": str(datos["difusion"])},
            "valor": {
                "difusion": en_miles(datos["difusion"]),
                "minimo": en_miles(datos["minimo"]),
                "maximo": en_miles(datos["maximo"]),
                "renta": en_miles(datos["renta"]),
                "margen": f"{datos['margen']:.2f}",
            },
        }
    )


def _adjuntar_guardadas(referencias):
    codigos = [referencia.codigo for referencia in referencias]
    grupos = {}
    for fila in CotizacionProveedor.objects.filter(codigo__in=codigos).order_by("orden", "id"):
        grupos.setdefault(fila.codigo, []).append(fila)
    for referencia in referencias:
        referencia.proveedores = [
            con_flecha(referencia.difusion, fila.proveedor, fila.condicion, fila.precio)
            for fila in grupos.get(referencia.codigo, [])
        ]
        precios = [oferta["precio"] for oferta in referencia.proveedores]
        referencia.promedio_proveedores = promedio_diferencia(referencia.difusion, precios)
        referencia.sugerido = precio_sugerido(precios)


def _texto_proveedores(ofertas, difusion):
    precios = [oferta["precio"] for oferta in ofertas]
    lineas = [
        f"{oferta['proveedor']} · {oferta['condicion']} · {peso(oferta['precio'])} {oferta['simbolo']}"
        for oferta in ofertas
    ]
    promedio = promedio_diferencia(difusion, precios)
    if promedio is not None:
        lineas.append(f"Diferencia promedio {delta(promedio)}")
    sugerido = precio_sugerido(precios)
    if sugerido is not None:
        lineas.append(f"Sugerido {peso(sugerido)}")
    return "\n".join(lineas)


def _entero(valor):
    numero = Decimal(valor)
    if numero == numero.to_integral():
        return str(int(numero))
    return str(numero)


def _mensaje_carga(carga):
    texto = (
        f"Se cargaron {carga.filas} ubicaciones de {carga.productos} celulares "
        f"en Monterrey, Almacenamiento y Centro. "
        f"{carga.subieron} subieron de precio, {carga.bajaron} bajaron, "
        f"{carga.iguales} siguieron igual y {carga.sin_historial} no tenían historial."
    )
    descartadas = getattr(carga, "descartadas", 0)
    if descartadas:
        texto += f" Se dejaron fuera {descartadas} filas de otras familias o bodegas."
    if carga.omitidas:
        texto += f" Se omitieron {carga.omitidas} filas sin código o sin costo."
    return texto
