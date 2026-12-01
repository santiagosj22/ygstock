"""Cruza un producto de YG con las cotizaciones de Baratech."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from http.cookiejar import CookieJar

from inventario.parser import COLORES, RUIDO

logger = logging.getLogger(__name__)

BASE = "https://www.baratechcolombia.com"
NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"
)
CACHE_SEGUNDOS = 10 * 60
FALLO_SEGUNDOS = 60

# Exhibición se cotiza como Grado A. Nuevo y usado se comparan con su misma condición.
CONDICIONES_CLASE = {
    "Exhibición": {"grado_a"},
    "Nuevo": {"nuevo"},
    "Usado": {"usado"},
}
ETIQUETA_CONDICION = {
    "nuevo": "Nuevo",
    "activo": "Activo",
    "cpo": "CPO",
    "grado_a_plus": "Grado A+",
    "grado_a": "Grado A",
    "usado": "Usado",
}

_RAM = re.compile(r"\b(\d+)\s*[+/]\s*(\d+)\s*(GB|TB)?\b", re.IGNORECASE)
_CAPACIDAD = re.compile(r"\b(\d+)\s*(GB|TB)\b", re.IGNORECASE)
_ESIM = re.compile(r"\bE\s*-?\s*SIM\b", re.IGNORECASE)
_DOS_SIM = re.compile(r"\b2\s*SIMS?\b", re.IGNORECASE)
_SIM = re.compile(
    r"\b(?:S\s*-?\s*FIS(?:ICA)?|SIM\s*-?\s*FIS(?:ICA)?|SIM\s*-?\s*F\b|1\s*SIM)\b",
    re.IGNORECASE,
)
_PRO_PLUS = re.compile(r"\bPRO\s*\+", re.IGNORECASE)

_SOBRA = {
    "CELULAR",
    "APPLE",
    "SAMSUNG",
    "XIAOMI",
    "GALAXY",
    "NUEVO",
    "NUEVA",
    "USADO",
    "EXH",
    "EXHIBICION",
    "OUTLET",
    "CPO",
    "OPEN",
    "BOX",
    "GB",
    "TB",
    *RUIDO,
}
_COLORES_ORDEN = tuple(
    sorted(
        {
            *COLORES,
            "TITANIUM",
            "TITANIO",
            "STARLIGHT",
            "MIDNIGHT",
            "DESERT TITANIUM",
            "DESERT TITANIO",
            "DESERT",
        },
        key=len,
        reverse=True,
    )
)

_candado = threading.Lock()
_cache = {"vence": 0.0, "filas": None, "error": ""}
_forzado = None


def usar_catalogo(filas):
    """En pruebas, fija el catálogo y evita la red. None vuelve al modo normal."""

    global _forzado
    _forzado = filas


def catalogo(forzar=False):
    if _forzado is not None:
        return list(_forzado), ""
    ahora = time.monotonic()
    with _candado:
        if not forzar and _cache["filas"] is not None and ahora < _cache["vence"]:
            return list(_cache["filas"]), _cache["error"]
        try:
            filas = _descargar()
        except Exception:
            logger.warning("No se pudo descargar el listado de Baratech.", exc_info=True)
            _cache["filas"] = []
            _cache["error"] = "No se pudo consultar Baratech."
            _cache["vence"] = ahora + FALLO_SEGUNDOS
            return [], _cache["error"]
        _cache["filas"] = filas
        _cache["error"] = ""
        _cache["vence"] = ahora + CACHE_SEGUNDOS
        return list(filas), ""


def descarga_con_pasos():
    """Avisa cada etapa y al final entrega el catálogo: ('datos', filas, error)."""

    if _forzado is not None:
        yield ("paso", "Descargando el catálogo…")
        yield ("datos", list(_forzado), "")
        return
    yield ("paso", "Iniciando sesión en Baratech…")
    try:
        opener, device_id = _iniciar_sesion()
    except Exception:
        logger.warning("No se pudo iniciar sesión en Baratech.", exc_info=True)
        yield ("datos", [], "No se pudo consultar Baratech.")
        return
    yield ("paso", "Descargando el catálogo…")
    try:
        filas = _bajar_listado(opener, device_id)
    except Exception:
        logger.warning("No se pudo descargar el listado de Baratech.", exc_info=True)
        yield ("datos", [], "No se pudo consultar Baratech.")
        return
    with _candado:
        _cache["filas"] = filas
        _cache["error"] = ""
        _cache["vence"] = time.monotonic() + CACHE_SEGUNDOS
    yield ("datos", filas, "")


def cotizaciones(referencia, filas):
    propia = clave(texto_referencia(referencia))
    condiciones = CONDICIONES_CLASE.get(getattr(referencia, "clase", "") or "")
    if not propia.modelo or not propia.almacenamiento or not condiciones:
        return []
    color = _norm(getattr(referencia, "color", "") or "")
    difusion = _decimal(getattr(referencia, "difusion", None))
    candidatos = []
    for fila in filas:
        if not _compatibles(propia, clave(fila.get("nombre") or "")):
            continue
        condicion = (fila.get("condicion") or "").casefold()
        if condicion not in condiciones:
            continue
        for oferta in fila.get("ofertas") or []:
            precio = _decimal(oferta.get("precio"))
            if precio is None:
                continue
            candidatos.append(
                {
                    "proveedor": (oferta.get("proveedor") or "").strip(),
                    "precio": precio,
                    "condicion": condicion,
                    "colores": _colores_oferta(oferta),
                }
            )
    return _presentar(_por_color(candidatos, color), difusion)


def texto_referencia(referencia):
    base = (getattr(referencia, "descripcion", "") or getattr(referencia, "nombre", "") or "").strip()
    extra = []
    if not re.search(r"\d+\s*(GB|TB)", base, re.IGNORECASE):
        almacenamiento = (getattr(referencia, "almacenamiento", "") or "").strip()
        if almacenamiento:
            extra.append(almacenamiento)
    if "SIM" not in base.upper():
        sim = (getattr(referencia, "tipo_sim", "") or "").strip()
        if sim:
            extra.append(sim)
    return " ".join([base, *extra])


class Clave:
    def __init__(self, modelo, almacenamiento, ram, sim):
        self.modelo = modelo
        self.almacenamiento = almacenamiento
        self.ram = ram
        self.sim = sim


def clave(texto):
    limpio = _norm(texto)
    limpio = _PRO_PLUS.sub("PRO PLUS", limpio)
    ram = ""
    almacenamiento = ""
    ram_match = _RAM.search(limpio)
    if ram_match:
        unidad = (ram_match.group(3) or "GB").upper()
        ram = f"{int(ram_match.group(1))}GB"
        almacenamiento = f"{int(ram_match.group(2))}{unidad}"
        limpio = f"{limpio[: ram_match.start()]} {limpio[ram_match.end() :]}"
    else:
        capacidades = list(_CAPACIDAD.finditer(limpio))
        if capacidades:
            ultima = capacidades[-1]
            almacenamiento = f"{int(ultima.group(1))}{ultima.group(2).upper()}"
            limpio = _CAPACIDAD.sub(" ", limpio)

    sim = ""
    if _ESIM.search(limpio):
        sim = "ESIM"
    elif _DOS_SIM.search(limpio):
        sim = "2SIM"
    elif _SIM.search(limpio):
        sim = "SIM"
    limpio = _ESIM.sub(" ", limpio)
    limpio = _DOS_SIM.sub(" ", limpio)
    limpio = _SIM.sub(" ", limpio)
    for color in _COLORES_ORDEN:
        limpio = re.sub(rf"\b{re.escape(color)}\b", " ", limpio)

    tokens = []
    es_iphone = "IPHONE" in limpio
    for token in re.split(r"[^A-Z0-9]+", limpio):
        if not token or token in _SOBRA:
            continue
        if es_iphone and token in {"4G", "5G"}:
            continue
        tokens.append(token)
    return Clave(tuple(tokens), almacenamiento, ram, sim)


def _compatibles(propia, otra):
    if not propia.modelo or propia.modelo != otra.modelo:
        return False
    if not propia.almacenamiento or propia.almacenamiento != otra.almacenamiento:
        return False
    if propia.ram and otra.ram and propia.ram != otra.ram:
        return False
    if propia.sim and otra.sim and propia.sim != otra.sim:
        return False
    return True


def _por_color(candidatos, color):
    if not color:
        return candidatos
    palabras = set(re.findall(r"[A-Z0-9]+", color))
    coinciden = [item for item in candidatos if palabras & item["colores"]]
    return coinciden or candidatos


def _montos(precios):
    return [precio for precio in (_decimal(valor) for valor in precios) if precio is not None]


def promedio_diferencia(difusion, precios):
    """Promedio de difusión menos el precio de cada proveedor."""

    base = _decimal(difusion)
    montos = _montos(precios)
    if base is None or not montos:
        return None
    total = sum((base - precio for precio in montos), Decimal("0"))
    return (total / Decimal(len(montos))).quantize(Decimal("0.01"))


def precio_sugerido(precios):
    """Precio alineado con la competencia: el promedio de sus cotizaciones."""

    montos = _montos(precios)
    if not montos:
        return None
    return (sum(montos, Decimal("0")) / Decimal(len(montos))).quantize(Decimal("0.01"))


def con_flecha(difusion, proveedor, condicion, precio):
    """Arma una línea ya guardada con la flecha contra la difusión actual."""

    return _presentar(
        [
            {
                "proveedor": proveedor,
                "precio": _decimal(precio),
                "condicion": condicion if condicion in ETIQUETA_CONDICION.values() else ETIQUETA_CONDICION.get(condicion, condicion),
                "colores": set(),
            }
        ],
        _decimal(difusion),
    )[0]


def _presentar(candidatos, difusion):
    vistos = set()
    filas = []
    for item in candidatos:
        marca = (item["proveedor"], item["precio"], item["condicion"])
        if not item["proveedor"] or marca in vistos:
            continue
        vistos.add(marca)
        filas.append(item)
    filas.sort(key=lambda item: (item["precio"], item["proveedor"]))
    resultado = []
    for item in filas:
        if difusion is None:
            sentido, simbolo = "igual", "="
        elif difusion > item["precio"]:
            sentido, simbolo = "sube", "↑"
        elif difusion < item["precio"]:
            sentido, simbolo = "baja", "↓"
        else:
            sentido, simbolo = "igual", "="
        resultado.append(
            {
                "proveedor": item["proveedor"],
                "precio": item["precio"],
                "condicion": ETIQUETA_CONDICION.get(item["condicion"], item["condicion"]),
                "sentido": sentido,
                "simbolo": simbolo,
            }
        )
    return resultado


def _colores_oferta(oferta):
    etiquetas = oferta.get("etiquetas") or {}
    colores = etiquetas.get("colores") or []
    if isinstance(colores, str):
        colores = [colores]
    palabras = set()
    for color in colores:
        palabras.update(re.findall(r"[A-Z0-9]+", _norm(str(color))))
    return palabras


def _norm(texto):
    base = unicodedata.normalize("NFKD", texto or "")
    sin_tildes = "".join(letra for letra in base if not unicodedata.combining(letra))
    return re.sub(r"\s+", " ", sin_tildes.upper()).strip()


def _decimal(valor):
    if valor is None or valor == "":
        return None
    try:
        return Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return None


def _credenciales():
    email = os.environ.get("BARATECH_EMAIL", "").strip()
    password = os.environ.get("BARATECH_PASSWORD", "").strip()
    device_id = os.environ.get("BARATECH_DEVICE_ID", "").strip()
    if not email or not password or not device_id:
        raise RuntimeError("Faltan las credenciales de Baratech.")
    return email, password, device_id


def _iniciar_sesion():
    email, password, device_id = _credenciales()
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    _abrir(
        opener,
        "/api/auth/login",
        device_id,
        metodo="POST",
        cuerpo={
            "email": email,
            "password": password,
            "device_id": device_id,
            "tipo": "pc",
            "nombre_dispositivo": "Windows - Chrome",
            "origen_id": "guardado",
            "standalone": False,
            "motivo_login": None,
            "pantalla": "1920x1080@1",
            "zona_horaria": "America/Bogota",
            "idioma": "es-ES",
            "nucleos": os.cpu_count(),
        },
        referer="/login/",
    )
    return opener, device_id


def _bajar_listado(opener, device_id):
    cuerpo = _abrir(
        opener,
        "/api/tienda/listado-tabla",
        device_id,
        referer="/tienda/listado/",
    )
    datos = json.loads(cuerpo).get("datos")
    if not isinstance(datos, list):
        raise RuntimeError("Baratech no devolvió el listado.")
    return datos


def _descargar():
    opener, device_id = _iniciar_sesion()
    return _bajar_listado(opener, device_id)


def _abrir(opener, ruta, device_id, metodo="GET", cuerpo=None, referer="/"):
    data = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
    peticion = urllib.request.Request(
        BASE + ruta,
        data=data,
        method=metodo,
        headers={
            "User-Agent": NAVEGADOR,
            "Accept": "*/*",
            "Accept-Language": "es-ES,es;q=0.9",
            "Accept-Encoding": "identity",
            "X-Device-Id": device_id,
            "Origin": BASE,
            "Referer": BASE + referer,
            **({"Content-Type": "application/json"} if data else {}),
        },
    )
    try:
        with opener.open(peticion, timeout=45) as respuesta:
            return respuesta.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Baratech respondió {exc.code}: {detalle}") from exc
