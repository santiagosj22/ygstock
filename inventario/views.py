import json
import logging
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from itertools import groupby
from urllib.parse import urlsplit

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.db.utils import DatabaseError
from django.http import Http404, HttpResponse, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from openpyxl import Workbook

from inventario.baratech import con_flecha, cotizaciones, descarga_con_pasos, precio_sugerido, promedio_diferencia

logger = logging.getLogger(__name__)
from inventario.carga import ErrorCarga, carga_siguiente, importar_excel, recalcular_variacion
from inventario.models import (
    Abono,
    CargaInventario,
    CotizacionProveedor,
    CuentaCobro,
    ItemInventario,
    LineaCobro,
    OfertaBaratech,
    PlantillaMensaje,
    PrecioReferencia,
    margen_actual,
)
from inventario.referencias import FACTOR_DIFUSION, equipos_disponibles, listar_referencias, precios_de, promedio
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

    if carga:
        _adjuntar_guardadas(referencias)
    parametros = request.GET.copy()
    parametros.pop("page", None)

    return render(
        request,
        "inventario/lista.html",
        {
            "cargas": cargas,
            "carga": carga,
            "referencias": referencias,
            "filtros": filtros,
            "opciones": opciones,
            "consulta": parametros.urlencode(),
            "hay_filtros": any(filtros.values()),
            "filtrados": len(referencias),
            "variaciones": ItemInventario.Variacion.choices,
            "margen": margen,
            "plantillas": _datos_plantillas(),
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
    if minimo < Decimal("-1000") or maximo > Decimal("1000") or maximo < Decimal("-1000"):
        messages.error(request, "Los porcentajes tienen que estar entre -1000 y 1000.")
        return redirect(destino)
    if maximo < minimo:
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
    if margen < Decimal("-1000") or margen > Decimal("1000"):
        messages.error(request, "El margen tiene que estar entre -1000 y 1000.")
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


LOTE_CRUCE = 20


COLUMNAS_PROVEEDOR = (
    ("nombre", "Producto"),
    ("condicion", "Condición"),
    ("proveedor", "Proveedor"),
    ("precio", "Precio"),
    ("colores", "Colores"),
)


def tabla_proveedores(request):
    consulta = (request.GET.get("q") or "").strip()
    elegidos = [nombre for nombre in request.GET.getlist("proveedor") if nombre]
    desde = _miles(request.GET.get("desde"))
    hasta = _miles(request.GET.get("hasta"))
    orden = request.GET.get("orden") or "nombre"
    if orden not in {clave for clave, _ in COLUMNAS_PROVEEDOR} | {f"-{clave}" for clave, _ in COLUMNAS_PROVEEDOR}:
        orden = "nombre"
    ofertas = OfertaBaratech.objects.all()
    if consulta:
        ofertas = ofertas.filter(
            Q(nombre__icontains=consulta)
            | Q(proveedor__icontains=consulta)
            | Q(condicion__icontains=consulta)
            | Q(colores__icontains=consulta)
        )
    if elegidos:
        ofertas = ofertas.filter(proveedor__in=elegidos)
    if desde is not None:
        ofertas = ofertas.filter(precio__gte=desde * 1000)
    if hasta is not None:
        ofertas = ofertas.filter(precio__lte=hasta * 1000)
    ofertas = ofertas.order_by(orden, "id")
    nombres = list(OfertaBaratech.objects.values_list("proveedor", flat=True).distinct())
    for nombre in elegidos:
        if nombre not in nombres:
            nombres.append(nombre)
    cuando = OfertaBaratech.objects.order_by("-descargada_en").values_list("descargada_en", flat=True).first()
    return render(
        request,
        "inventario/proveedores.html",
        {
            "pagina": Paginator(ofertas, 40).get_page(request.GET.get("page")),
            "consulta": consulta,
            "parametros": _consulta_tabla(request.GET),
            "elegidos": elegidos,
            "desde": request.GET.get("desde") or "",
            "hasta": request.GET.get("hasta") or "",
            "orden": orden,
            "columnas": [
                {
                    "clave": clave,
                    "etiqueta": etiqueta,
                    "numerica": clave == "precio",
                    "consulta": _consulta_tabla(request.GET, orden=f"-{clave}" if orden == clave else clave),
                    "flecha": "↑" if orden == clave else "↓" if orden == f"-{clave}" else "",
                }
                for clave, etiqueta in COLUMNAS_PROVEEDOR
            ],
            "proveedores": sorted(nombres),
            "total": OfertaBaratech.objects.count(),
            "productos": OfertaBaratech.objects.values("nombre").distinct().count(),
            "cuando": cuando,
            "hay_filtros": bool(consulta or elegidos or desde is not None or hasta is not None),
        },
    )


def _consulta_tabla(params, **cambios):
    datos = params.copy()
    datos.pop("page", None)
    for clave, valor in cambios.items():
        datos[clave] = valor
    return datos.urlencode()


def _miles(valor):
    texto = (valor or "").strip().replace(".", "").replace(" ", "")
    if not texto.isdigit():
        return None
    return Decimal(texto)


@require_POST
def consultar_proveedores(request):
    destino = _destino(request.POST.get("siguiente"))
    carga = _carga_pedida(request.POST.get("carga"))
    accion = (request.POST.get("accion") or "").strip()
    if accion == "descargar":
        return JsonResponse(_descargar_catalogo())
    if accion == "cruzar":
        inicio = request.POST.get("inicio") or "0"
        inicio = int(inicio) if inicio.isdigit() else 0
        return JsonResponse(_cruzar_lote(carga, inicio))

    descarga = _descargar_catalogo()
    if not descarga["ok"]:
        messages.error(request, descarga["error"])
        return redirect(destino)
    inicio = 0
    while True:
        paso = _cruzar_lote(carga, inicio)
        if not paso["ok"]:
            messages.error(request, paso["error"])
            return redirect(destino)
        if paso["terminado"]:
            messages.success(request, paso["mensaje"])
            return redirect(destino)
        inicio = paso["siguiente"]


def _carga_pedida(crudo):
    if crudo and str(crudo).isdigit():
        return CargaInventario.objects.filter(pk=int(crudo)).first()
    return CargaInventario.objects.first()


def _descargar_catalogo():
    """Entra a Baratech, baja el listado y lo deja guardado antes de cruzar."""

    connection.close()
    filas = []
    error = ""
    try:
        for evento in descarga_con_pasos():
            if evento[0] != "paso":
                filas = evento[1]
                error = evento[2]
    except Exception:
        logger.exception("No se pudo descargar Baratech")
        return {"ok": False, "error": "No se pudo consultar Baratech."}
    if error or not filas:
        return {"ok": False, "error": error or "No se pudo consultar Baratech."}
    try:
        guardadas = _guardar_catalogo(filas)
    except DatabaseError:
        logger.exception("No se pudo guardar el catálogo de Baratech")
        return {"ok": False, "error": "No se pudieron guardar los proveedores de Baratech."}
    if not guardadas:
        return {"ok": False, "error": "Baratech no trajo proveedores para guardar."}
    return {"ok": True, "ofertas": guardadas}


def _guardar_catalogo(filas):
    ahora = timezone.now()
    nuevas = []
    for fila in filas:
        nombre = (fila.get("nombre") or "").strip()[:400]
        condicion = (fila.get("condicion") or "").strip()[:40]
        if not nombre:
            continue
        for oferta in fila.get("ofertas") or []:
            precio = _precio(oferta.get("precio"))
            proveedor = (oferta.get("proveedor") or "").strip()[:120]
            if precio is None or not proveedor:
                continue
            nuevas.append(
                OfertaBaratech(
                    nombre=nombre,
                    condicion=condicion,
                    proveedor=proveedor,
                    precio=precio,
                    colores=_colores_texto(oferta)[:200],
                    descargada_en=ahora,
                )
            )
    with transaction.atomic():
        OfertaBaratech.objects.all().delete()
        if nuevas:
            OfertaBaratech.objects.bulk_create(nuevas, batch_size=400)
    return len(nuevas)


def _cruzar_lote(carga, inicio):
    """Cruza un grupo corto del corte contra los proveedores ya guardados."""

    if carga is None:
        return {"ok": False, "error": "No hay inventario cargado."}
    if not OfertaBaratech.objects.exists():
        return {"ok": False, "error": "Primero hay que descargar los proveedores."}
    fecha = timezone.localtime(carga.fecha_corte).strftime("%d/%m/%Y %H:%M")
    referencias = listar_referencias(carga, {}, margen_actual())
    total = len(referencias)
    inicio = max(0, inicio)
    lote = referencias[inicio : inicio + LOTE_CRUCE]
    filas = _filas_guardadas()
    nuevas = []
    for referencia in lote:
        try:
            ofertas = cotizaciones(referencia, filas)
        except Exception:
            logger.exception("No se pudo cruzar %s", referencia.codigo)
            continue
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
    try:
        with transaction.atomic():
            if inicio == 0:
                CotizacionProveedor.objects.all().delete()
            elif lote:
                CotizacionProveedor.objects.filter(codigo__in=[fila.codigo for fila in lote]).delete()
            if nuevas:
                CotizacionProveedor.objects.bulk_create(nuevas, batch_size=400)
    except DatabaseError:
        logger.exception("No se pudo guardar el cruce")
        return {"ok": False, "error": "No se pudo guardar el cruce con los proveedores."}
    siguiente = inicio + len(lote)
    terminado = siguiente >= total
    mensaje = ""
    if terminado:
        codigos = [fila.codigo for fila in referencias]
        con_cotizacion = CotizacionProveedor.objects.filter(codigo__in=codigos).values("codigo").distinct().count()
        if con_cotizacion == 1:
            mensaje = f"Se cruzó 1 producto del corte {fecha}."
        else:
            mensaje = f"Se cruzaron {con_cotizacion} productos del corte {fecha}."
    return {
        "ok": True,
        "inicio": inicio,
        "siguiente": siguiente,
        "total": total,
        "terminado": terminado,
        "mensaje": mensaje,
    }


def _filas_guardadas():
    grupos = {}
    for oferta in OfertaBaratech.objects.all().iterator():
        clave = (oferta.nombre, oferta.condicion)
        fila = grupos.get(clave)
        if fila is None:
            fila = {"nombre": oferta.nombre, "condicion": oferta.condicion, "ofertas": []}
            grupos[clave] = fila
        fila["ofertas"].append(
            {
                "proveedor": oferta.proveedor,
                "precio": str(oferta.precio),
                "etiquetas": {"colores": [color.strip() for color in oferta.colores.split(",") if color.strip()]},
            }
        )
    return list(grupos.values())


def _colores_texto(oferta):
    etiquetas = oferta.get("etiquetas") or {}
    colores = etiquetas.get("colores") or []
    if isinstance(colores, str):
        colores = [colores]
    return ", ".join(str(color).strip() for color in colores if str(color).strip())


def _precio(valor):
    if valor is None or valor == "":
        return None
    try:
        return Decimal(str(valor))
    except InvalidOperation:
        return None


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
    if operativo < Decimal("-1000") or operativo > Decimal("1000"):
        return JsonResponse({"error": "El porcentaje tiene que estar entre -1000 y 1000."}, status=400)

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


PLAZOS = {
    "contado": (0, "Contado"),
    "8": (8, "8 días"),
    "15": (15, "15 días"),
    "30": (30, "30 días"),
}
BODEGAS = ("Monterrey", "Almacenamiento", "Centro", "Mayorista")


def facturar(request):
    crudo = (request.GET.get("carga") or "").strip()
    return render(
        request,
        "inventario/facturar.html",
        {"carga": crudo if crudo.isdigit() else "", "envio": uuid.uuid4().hex, "bodegas": BODEGAS},
    )


def _redirect_facturar(request):
    crudo = (request.POST.get("carga") or "").strip()
    if crudo.isdigit():
        return redirect(f"/facturar/?carga={crudo}")
    return redirect("inventario:facturar")


def cartera(request):
    clientes_sel = [nombre.strip() for nombre in request.GET.getlist("cliente") if nombre.strip()]
    estados = [clave for clave in request.GET.getlist("estado") if clave in CuentaCobro.SITUACIONES]
    desde = parse_date(request.GET.get("desde") or "")
    hasta = parse_date(request.GET.get("hasta") or "")
    clientes = list(CuentaCobro.objects.order_by("cliente").values_list("cliente", flat=True).distinct())
    cuentas = CuentaCobro.objects.prefetch_related("lineas", "abonos")
    if clientes_sel:
        cuentas = cuentas.filter(cliente__in=clientes_sel)
    if desde:
        cuentas = cuentas.filter(vence_el__gte=desde)
    if hasta:
        cuentas = cuentas.filter(vence_el__lte=hasta)
    cuentas = list(cuentas)
    if estados:
        cuentas = [cuenta for cuenta in cuentas if cuenta.situacion in estados]
    pendientes = sorted((cuenta for cuenta in cuentas if cuenta.saldo > 0), key=lambda cuenta: (cuenta.vence_el, cuenta.pk))
    pagadas = sorted((cuenta for cuenta in cuentas if cuenta.saldo <= 0), key=lambda cuenta: cuenta.pk, reverse=True)
    visibles = sorted(cuentas, key=lambda cuenta: (cuenta.vence_el, cuenta.pk)) if estados else []
    return render(
        request,
        "inventario/cartera.html",
        {
            "pendientes": pendientes,
            "pagadas": pagadas,
            "visibles": visibles,
            "clientes": clientes,
            "clientes_sel": clientes_sel,
            "estados": estados,
            "desde": desde.isoformat() if desde else "",
            "hasta": hasta.isoformat() if hasta else "",
            "hay_filtro": bool(clientes_sel or estados or desde or hasta),
        },
    )


def cuenta(request, pk):
    registro = get_object_or_404(CuentaCobro.objects.prefetch_related("lineas", "abonos"), pk=pk)
    return render(
        request,
        "inventario/cuenta.html",
        {
            "cuenta": registro,
            "guardada": request.GET.get("guardada") == "1",
            "hoy": timezone.localdate().isoformat(),
        },
    )


@require_POST
def guardar_cuenta(request):
    cliente = (request.POST.get("cliente") or "").strip()
    factura = (request.POST.get("factura") or "").strip()
    bodega = (request.POST.get("bodega") or "").strip()
    observaciones = (request.POST.get("observaciones") or "").strip()[:1000]
    plazo = request.POST.get("plazo") or ""
    envio = (request.POST.get("envio") or "").strip()[:64]
    if not cliente:
        messages.error(request, "Escribe el nombre del cliente.")
        return _redirect_facturar(request)
    if not factura:
        messages.error(request, "Escribe el número de factura.")
        return _redirect_facturar(request)
    if bodega not in BODEGAS:
        messages.error(request, "Elige la bodega.")
        return _redirect_facturar(request)
    if envio:
        previa = CuentaCobro.objects.filter(envio=envio).first()
        if previa:
            return redirect(f"/cartera/{previa.pk}/?guardada=1")
    if plazo == "fecha":
        vence = parse_date(request.POST.get("fecha") or "")
        plazo_texto = "Otra fecha"
        if vence is None:
            messages.error(request, "Elige la fecha de pago.")
            return _redirect_facturar(request)
    elif plazo in PLAZOS:
        dias, plazo_texto = PLAZOS[plazo]
        vence = timezone.localdate() + timedelta(days=dias)
    else:
        messages.error(request, "Elige el tiempo de pago.")
        return _redirect_facturar(request)
    try:
        crudas = json.loads(request.POST.get("lineas") or "[]")
    except json.JSONDecodeError:
        crudas = []
    limpias = []
    if isinstance(crudas, list):
        for linea in crudas:
            if not isinstance(linea, dict):
                continue
            nombre = str(linea.get("nombre") or "").strip()[:500]
            codigo = str(linea.get("codigo") or "").strip()[:64]
            try:
                cantidad = int(linea.get("cantidad"))
                precio = _miles_a_pesos(linea.get("precio"))
            except (TypeError, ValueError, InvalidOperation):
                continue
            if not nombre or cantidad < 1 or cantidad > 100000:
                continue
            if abs(precio) > Decimal("999999999999.99"):
                continue
            limpias.append((codigo, nombre, cantidad, precio))
    if not limpias:
        messages.error(request, "Agrega al menos un equipo al carrito.")
        return _redirect_facturar(request)
    try:
        with transaction.atomic():
            registro = CuentaCobro.objects.create(
                cliente=cliente[:160],
                factura=factura[:40],
                bodega=bodega,
                observaciones=observaciones,
                plazo=plazo_texto,
                vence_el=vence,
                envio=envio or None,
            )
            LineaCobro.objects.bulk_create(
                [
                    LineaCobro(cuenta=registro, codigo=codigo, nombre=nombre, cantidad=cantidad, precio=precio)
                    for codigo, nombre, cantidad, precio in limpias
                ]
            )
    except IntegrityError:
        previa = CuentaCobro.objects.filter(envio=envio).first() if envio else None
        if previa:
            return redirect(f"/cartera/{previa.pk}/?guardada=1")
        raise
    messages.success(request, f"Quedó registrada la entrega de {registro.cliente}.")
    return redirect(f"/cartera/{registro.pk}/?guardada=1")


@require_POST
def abonar(request, pk):
    registro = get_object_or_404(CuentaCobro.objects.prefetch_related("lineas", "abonos"), pk=pk)
    try:
        valor = _miles_a_pesos(request.POST.get("valor"))
    except (InvalidOperation, TypeError, AttributeError):
        messages.error(request, "Escribe el valor del abono.")
        return redirect("inventario:cuenta", pk=pk)
    if valor <= 0:
        messages.error(request, "El abono tiene que ser mayor que cero.")
        return redirect("inventario:cuenta", pk=pk)
    if valor > registro.saldo:
        messages.error(request, "El abono no puede ser mayor que el saldo.")
        return redirect("inventario:cuenta", pk=pk)
    fecha = parse_date(request.POST.get("fecha") or "") or timezone.localdate()
    Abono.objects.create(
        cuenta=registro,
        valor=valor,
        nota=(request.POST.get("nota") or "").strip()[:200],
        fecha=fecha,
    )
    messages.success(request, "Abono registrado.")
    return redirect("inventario:cuenta", pk=pk)


@require_POST
def estado_linea(request, pk, linea_pk):
    registro = get_object_or_404(CuentaCobro, pk=pk)
    linea = get_object_or_404(registro.lineas, pk=linea_pk)
    if linea.estado == "devolucion":
        linea.estado = "enviado"
        aviso = f"{linea.nombre} volvió a enviado."
    else:
        linea.estado = "devolucion"
        aviso = f"{linea.nombre} quedó como devolución."
    linea.save(update_fields=["estado"])
    messages.success(request, aviso)
    return redirect("inventario:cuenta", pk=pk)


def mensajes(request):
    return render(request, "inventario/mensajes.html", {"plantillas": PlantillaMensaje.objects.all()})


def editar_mensaje(request, pk=None):
    plantilla = get_object_or_404(PlantillaMensaje, pk=pk) if pk else PlantillaMensaje(tipo=PlantillaMensaje.Tipo.ENCABEZADO)
    error = ""
    if request.method == "POST":
        plantilla, error = _guardar_plantilla(request, plantilla)
        if not error:
            messages.success(request, "Plantilla guardada.")
            return redirect("inventario:mensajes")
    return render(
        request,
        "inventario/mensaje_form.html",
        {"plantilla": plantilla, "tipos": PlantillaMensaje.Tipo.choices, "error": error},
    )


@require_POST
def eliminar_mensaje(request, pk):
    plantilla = get_object_or_404(PlantillaMensaje, pk=pk)
    nombre = plantilla.nombre
    plantilla.delete()
    messages.success(request, f"Se eliminó {nombre}.")
    return redirect("inventario:mensajes")


@require_POST
def estado_mensaje(request, pk):
    plantilla = get_object_or_404(PlantillaMensaje, pk=pk)
    plantilla.activa = request.POST.get("activa") == "1"
    if not plantilla.activa:
        plantilla.aplicada = False
    plantilla.save(update_fields=["activa", "aplicada"])
    return redirect("inventario:mensajes")


@require_POST
def aplicar_mensaje(request, pk):
    plantilla = get_object_or_404(PlantillaMensaje, pk=pk)
    if not plantilla.activa:
        if request.headers.get("x-requested-with") == "fetch":
            return JsonResponse({"ok": False, "error": "Ese mensaje está inactivo."}, status=400)
        messages.error(request, "Ese mensaje está inactivo.")
        return redirect("inventario:mensajes")
    with transaction.atomic():
        PlantillaMensaje.objects.filter(tipo=plantilla.tipo).update(aplicada=False)
        plantilla.aplicada = True
        plantilla.save(update_fields=["aplicada"])
    if request.headers.get("x-requested-with") == "fetch":
        return JsonResponse({"ok": True, "id": plantilla.pk, "tipo": plantilla.tipo})
    messages.success(request, f"Se aplica {plantilla.nombre}.")
    return redirect(request.POST.get("siguiente") or "inventario:mensajes")


def _guardar_plantilla(request, plantilla):
    nombre = (request.POST.get("nombre") or "").strip()[:120]
    tipo = request.POST.get("tipo") or ""
    mensaje = (request.POST.get("mensaje") or "").replace("\r\n", "\n").strip()
    if tipo not in PlantillaMensaje.Tipo.values or not nombre or not mensaje:
        plantilla.nombre = nombre
        plantilla.tipo = tipo or plantilla.tipo
        plantilla.mensaje = mensaje
        return plantilla, "Escribe el nombre, el tipo y el mensaje."
    plantilla.nombre = nombre
    plantilla.tipo = tipo
    plantilla.mensaje = mensaje
    plantilla.save()
    if request.POST.get("aplicar") == "1" and plantilla.activa:
        PlantillaMensaje.objects.filter(tipo=tipo).exclude(pk=plantilla.pk).update(aplicada=False)
        plantilla.aplicada = True
        plantilla.save(update_fields=["aplicada"])
    elif plantilla.aplicada:
        plantilla.aplicada = False
        plantilla.save(update_fields=["aplicada"])
    return plantilla, ""


def _datos_plantillas():
    return [
        {
            "id": plantilla.pk,
            "nombre": plantilla.nombre,
            "tipo": plantilla.tipo,
            "tipo_texto": plantilla.get_tipo_display(),
            "mensaje": plantilla.mensaje,
            "aplicada": plantilla.aplicada,
        }
        for plantilla in PlantillaMensaje.objects.filter(activa=True)
    ]


def _miles_a_pesos(texto):
    valor = Decimal(str(texto).replace(",", ".").strip())
    return (valor * Decimal("1000")).quantize(Decimal("0.01"))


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
        "equipo": varios("equipo"),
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
        "equipos": equipos_disponibles(base),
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
