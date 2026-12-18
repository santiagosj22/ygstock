from django.urls import path

from inventario import views

app_name = "inventario"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("descargar/", views.descargar, name="descargar"),
    path("margenes/", views.guardar_margenes, name="margenes"),
    path("margen-vista/", views.aplicar_margen_vista, name="margen_vista"),
    path("precios/", views.guardar_precio, name="precios"),
    path("marcar/", views.marcar_fila, name="marcar"),
    path("desmarcar/", views.desmarcar_todo, name="desmarcar"),
    path("proveedores/", views.consultar_proveedores, name="proveedores"),
    path("proveedores/tabla/", views.tabla_proveedores, name="tabla_proveedores"),
    path("cargar/", views.cargar, name="cargar"),
    path("cargas/", views.cargas, name="cargas"),
    path("cargas/<int:pk>/eliminar/", views.eliminar_carga, name="eliminar_carga"),
    path("producto/<str:codigo>/", views.historial, name="historial"),
    path("mensajes/", views.mensajes, name="mensajes"),
    path("mensajes/nueva/", views.editar_mensaje, name="mensaje_nuevo"),
    path("mensajes/<int:pk>/", views.editar_mensaje, name="mensaje_editar"),
    path("mensajes/<int:pk>/eliminar/", views.eliminar_mensaje, name="mensaje_eliminar"),
    path("mensajes/<int:pk>/aplicar/", views.aplicar_mensaje, name="mensaje_aplicar"),
    path("mensajes/<int:pk>/estado/", views.estado_mensaje, name="mensaje_estado"),
    path("facturar/", views.facturar, name="facturar"),
    path("cartera/", views.cartera, name="cartera"),
    path("cartera/guardar/", views.guardar_cuenta, name="guardar_cuenta"),
    path("cartera/<int:pk>/", views.cuenta, name="cuenta"),
    path("cartera/<int:pk>/abonar/", views.abonar, name="abonar"),
    path("cartera/<int:pk>/lineas/<int:linea_pk>/estado/", views.estado_linea, name="estado_linea"),
]
