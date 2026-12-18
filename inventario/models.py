from decimal import Decimal

from django.db import models
from django.utils import timezone


class MargenVenta(models.Model):
    porcentaje_minimo = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("2"))
    porcentaje_maximo = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("4"))

    class Meta:
        verbose_name = "margen de venta"
        verbose_name_plural = "margen de venta"

    def __str__(self):
        return f"{self.porcentaje_minimo}% – {self.porcentaje_maximo}%"


def margen_actual():
    margen, _ = MargenVenta.objects.get_or_create(
        pk=1,
        defaults={
            "porcentaje_minimo": Decimal("2"),
            "porcentaje_maximo": Decimal("4"),
        },
    )
    return margen


class PrecioReferencia(models.Model):
    """Margen definitivo de un código. Vacío significa que sigue el rango global."""

    codigo = models.CharField(max_length=64, unique=True)
    margen = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    porcentaje_maximo = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    marcado = models.BooleanField(default=False)

    class Meta:
        verbose_name = "precio de referencia"
        verbose_name_plural = "precios de referencia"

    def __str__(self):
        return self.codigo


class CargaInventario(models.Model):
    archivo = models.CharField(max_length=255)
    fecha_corte = models.DateTimeField()
    creada_en = models.DateTimeField(auto_now_add=True)
    filas = models.PositiveIntegerField(default=0)
    productos = models.PositiveIntegerField(default=0)
    subieron = models.PositiveIntegerField(default=0)
    bajaron = models.PositiveIntegerField(default=0)
    iguales = models.PositiveIntegerField(default=0)
    sin_historial = models.PositiveIntegerField(default=0)
    omitidas = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-fecha_corte", "-id"]
        verbose_name = "carga de inventario"
        verbose_name_plural = "cargas de inventario"

    def __str__(self):
        return f"{self.fecha_corte:%Y-%m-%d %H:%M} · {self.archivo}"


class ItemInventario(models.Model):
    class Variacion(models.TextChoices):
        SUBIO = "subio", "Subió"
        BAJO = "bajo", "Bajó"
        IGUAL = "igual", "Igual"
        SIN_HISTORIAL = "sin_historial", "Primera vez"

    carga = models.ForeignKey(CargaInventario, on_delete=models.CASCADE, related_name="items")
    codigo = models.CharField(max_length=64, db_index=True)
    nombre = models.CharField(max_length=500)
    descripcion = models.TextField(blank=True)
    familia = models.CharField(max_length=120, blank=True, db_index=True)
    bodega = models.CharField(max_length=120, blank=True, db_index=True)
    costo = models.DecimalField(max_digits=14, decimal_places=2)
    existencia = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    clase = models.CharField(max_length=32, blank=True, db_index=True)
    color = models.CharField(max_length=80, blank=True, db_index=True)
    red = models.CharField(max_length=8, blank=True, db_index=True)
    tipo_sim = models.CharField(max_length=32, blank=True, db_index=True)
    ram = models.CharField(max_length=16, blank=True)
    almacenamiento = models.CharField(max_length=16, blank=True, db_index=True)
    costo_anterior = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    diferencia = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    variacion = models.CharField(max_length=20, choices=Variacion.choices, db_index=True)

    class Meta:
        ordering = ["nombre", "bodega", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["carga", "codigo", "bodega"],
                name="item_unico_por_carga",
            )
        ]
        verbose_name = "ítem de inventario"
        verbose_name_plural = "ítems de inventario"

    def __str__(self):
        return f"{self.codigo} · {self.bodega}"

    @property
    def porcentaje(self):
        if not self.costo_anterior or self.diferencia is None:
            return None
        return (self.diferencia / self.costo_anterior) * Decimal(100)


class OfertaBaratech(models.Model):
    """Oferta descargada de Baratech, antes de cruzarla con el inventario."""

    nombre = models.CharField(max_length=400, db_index=True)
    condicion = models.CharField(max_length=40, db_index=True)
    proveedor = models.CharField(max_length=120, db_index=True)
    precio = models.DecimalField(max_digits=14, decimal_places=2)
    colores = models.CharField(max_length=200, blank=True)
    descargada_en = models.DateTimeField()

    class Meta:
        ordering = ["nombre", "condicion", "proveedor", "id"]
        verbose_name = "oferta de Baratech"
        verbose_name_plural = "ofertas de Baratech"

    def __str__(self):
        return f"{self.nombre} · {self.proveedor}"

    @property
    def condicion_texto(self):
        return {
            "nuevo": "Nuevo",
            "activo": "Activo",
            "cpo": "CPO",
            "grado_a_plus": "Grado A+",
            "grado_a": "Grado A",
            "usado": "Usado",
        }.get(self.condicion, self.condicion)


class CotizacionProveedor(models.Model):
    """Cotización guardada al pulsar Consultar otros proveedores."""

    codigo = models.CharField(max_length=64, db_index=True)
    proveedor = models.CharField(max_length=120)
    condicion = models.CharField(max_length=40)
    precio = models.DecimalField(max_digits=14, decimal_places=2)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["codigo", "orden", "id"]
        verbose_name = "cotización de proveedor"
        verbose_name_plural = "cotizaciones de proveedores"

    def __str__(self):
        return f"{self.codigo} · {self.proveedor}"


class CuentaCobro(models.Model):
    """Constancia de lo entregado a un cliente. No es una factura legal."""

    SITUACIONES = {
        "vencido": "Vencido",
        "proximo": "Próximo a vencer",
        "alerta": "Alerta",
        "vigente": "Vigente",
        "pagada": "Pagada",
    }

    cliente = models.CharField(max_length=160)
    factura = models.CharField(max_length=40, blank=True)
    bodega = models.CharField(max_length=40, blank=True)
    observaciones = models.TextField(blank=True)
    plazo = models.CharField(max_length=40)
    vence_el = models.DateField()
    creada_en = models.DateTimeField(auto_now_add=True)
    envio = models.CharField(max_length=64, blank=True, null=True, unique=True)

    class Meta:
        ordering = ["vence_el", "-id"]
        verbose_name = "cuenta por cobrar"
        verbose_name_plural = "cuentas por cobrar"

    def __str__(self):
        numero = f" · {self.factura}" if self.factura else ""
        return f"{self.cliente}{numero} · {self.vence_el:%Y-%m-%d}"

    @property
    def total(self):
        return sum((linea.subtotal for linea in self.lineas.all()), Decimal("0"))

    @property
    def pagado(self):
        return sum((abono.valor for abono in self.abonos.all()), Decimal("0"))

    @property
    def devolucion(self):
        return sum(
            (linea.subtotal for linea in self.lineas.all() if linea.estado == "devolucion"),
            Decimal("0"),
        ).quantize(Decimal("0.01"))

    @property
    def saldo(self):
        return (self.total - self.pagado - self.devolucion).quantize(Decimal("0.01"))

    @property
    def situacion(self):
        """Semáforo según el saldo y los días que faltan para la fecha de pago."""
        guardada = getattr(self, "_situacion", None)
        if guardada:
            return guardada
        if self.saldo <= 0:
            clave = "pagada"
        else:
            dias = (self.vence_el - timezone.localdate()).days
            if dias < 0:
                clave = "vencido"
            elif dias <= 3:
                clave = "proximo"
            elif dias <= 7:
                clave = "alerta"
            else:
                clave = "vigente"
        self._situacion = clave
        return clave

    @property
    def estado(self):
        return self.SITUACIONES[self.situacion]

    def recordatorio(self):
        """Texto para recordar la compra, el acuerdo y lo que sigue pendiente."""
        from inventario.templatetags.inventario_extras import peso

        fecha = timezone.localtime(self.creada_en).strftime("%d/%m/%Y")
        equipos = [
            f"• {linea.cantidad} × {linea.nombre} — {peso(linea.precio)} — {peso(linea.subtotal)}"
            + (" — devolución" if linea.estado == "devolucion" else "")
            for linea in self.lineas.all()
        ]
        abonos = sorted(self.abonos.all(), key=lambda abono: (abono.fecha, abono.pk))
        if abonos:
            reporte = "\n".join(
                f"• {abono.fecha:%d/%m/%Y} — {peso(abono.valor)}" + (f" — {abono.nota}" if abono.nota else "")
                for abono in abonos
            )
        else:
            reporte = "No hay abonos reportados."
        return (
            f"Hola {self.cliente}, te recuerdo la compra.\n"
            f"\n"
            f"Factura: {self.factura or '—'}\n"
            f"{f'Bodega: {self.bodega}{chr(10)}' if self.bodega else ''}"
            f"Fecha: {fecha}\n"
            f"Vence: {self.vence_el:%d/%m/%Y}\n"
            f"Acuerdo de pago: {self.plazo}\n"
            f"Estado: {self.estado}\n"
            f"{f'Observaciones: {self.observaciones}{chr(10)}' if self.observaciones else ''}"
            f"\n"
            f"Equipos:\n"
            f"{chr(10).join(equipos) if equipos else '• Sin equipos'}\n"
            f"\n"
            f"Total: {peso(self.total)}\n"
            f"\n"
            f"Abonos:\n"
            f"{reporte}\n"
            f"{f'Devolución: {peso(self.devolucion)}{chr(10)}' if self.devolucion else ''}"
            f"Pagado: {peso(self.pagado)}\n"
            f"Saldo pendiente: {peso(self.saldo)}"
        )


class LineaCobro(models.Model):
    ESTADOS = (
        ("enviado", "Enviado"),
        ("devolucion", "Devolución"),
    )

    cuenta = models.ForeignKey(CuentaCobro, on_delete=models.CASCADE, related_name="lineas")
    codigo = models.CharField(max_length=64, blank=True)
    nombre = models.CharField(max_length=500)
    cantidad = models.PositiveIntegerField()
    precio = models.DecimalField(max_digits=14, decimal_places=2)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="enviado")

    class Meta:
        ordering = ["id"]
        verbose_name = "equipo entregado"
        verbose_name_plural = "equipos entregados"

    def __str__(self):
        return f"{self.cantidad} × {self.nombre}"

    @property
    def subtotal(self):
        return (self.precio * self.cantidad).quantize(Decimal("0.01"))


class PlantillaMensaje(models.Model):
    """Texto que se pone al armar el mensaje de difusión."""

    class Tipo(models.TextChoices):
        ENCABEZADO = "encabezado", "Encabezado"
        CIERRE = "cierre", "Cierre"

    nombre = models.CharField(max_length=120)
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    mensaje = models.TextField()
    activa = models.BooleanField(default=True)
    aplicada = models.BooleanField(default=False)

    class Meta:
        ordering = ["tipo", "nombre", "id"]
        verbose_name = "plantilla de mensaje"
        verbose_name_plural = "plantillas de mensaje"

    def __str__(self):
        return self.nombre


class Abono(models.Model):
    cuenta = models.ForeignKey(CuentaCobro, on_delete=models.CASCADE, related_name="abonos")
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    nota = models.CharField(max_length=200, blank=True)
    fecha = models.DateField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "abono"
        verbose_name_plural = "abonos"

    def __str__(self):
        return f"{self.fecha:%Y-%m-%d} · {self.valor}"
