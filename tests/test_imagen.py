"""Imágenes: mismas salidas que la 3.1 para convertir y comprimir, sin pisar el original."""
import os
import struct

import pytest
from PIL import Image

from deus_machina.servicios.imagen import convertir as imagen
from deus_machina.servicios.lotes import Destino

JPG = "imagen.jpg"
PNG = "imagen_con_texto.png"
ICO = "icono con acentuación.ico"


@pytest.mark.parametrize("formato", ["png", "webp", "tiff", "gif"])
def test_convertir_desde_jpg(copia, ctx, formato):
    origen = copia(JPG)
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato=formato), ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + f".{formato}"
    with Image.open(salida) as img, Image.open(origen) as o:
        assert img.size == o.size


def test_mismo_formato_no_pisa_el_original(copia, ctx):
    origen = copia(JPG)
    tam = os.path.getsize(origen)
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato="jpg"), ctx)
    assert ok, msg
    assert os.path.getsize(origen) == tam
    assert os.path.exists(os.path.splitext(origen)[0] + " (1).jpg")


def test_ico_varios_tamanos_con_el_mayor_primero(copia, ctx):
    origen = copia(PNG)
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato="ico", ico_tam="64", ico_subtamanos=True), ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + ".ico"
    with Image.open(salida) as ico:
        assert (64, 64) in ico.info["sizes"] and (16, 16) in ico.info["sizes"]
    with open(salida, "rb") as f:
        datos = f.read(32)
    assert struct.unpack_from("<H", datos, 4)[0] == 5    # 64, 48, 32, 24 y 16
    assert datos[6] == 64                                 # Windows debe ver primero el mayor


def test_desde_ico_usa_la_capa_mayor(copia, ctx):
    origen = copia(ICO)
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato="png"), ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + ".png") as img:
        assert img.width > 32


@pytest.mark.parametrize("nivel", imagen.NIVELES[:4])
def test_comprimir_niveles(copia, ctx, nivel):
    origen = copia(JPG)
    op = imagen.OpcionesImagen(submodo="compress", nivel=nivel)
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + "_mini.jpg"
    assert os.path.exists(salida)
    if nivel != imagen.NIVELES[0]:
        assert os.path.getsize(salida) < os.path.getsize(origen)


def test_solo_resolucion_conserva_formato(copia, ctx):
    origen = copia(PNG)
    op = imagen.OpcionesImagen(submodo="compress", nivel=imagen.SOLO_RESOLUCION)
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + "_mini50.png"
    with Image.open(salida) as img, Image.open(origen) as o:
        assert img.width == o.width // 2


def test_ico_no_se_escala(copia, ctx):
    origen = copia(ICO)
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(submodo="compress", nivel=imagen.SOLO_RESOLUCION), ctx)
    assert not ok and "OMITIDO" in msg


def test_subcarpeta(copia, ctx):
    origen = copia(JPG)
    op = imagen.OpcionesImagen(formato="png", destino=Destino("sub", "IMG_CONV"))
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok, msg
    assert os.path.exists(os.path.join(os.path.dirname(origen), "IMG_CONV", "imagen.png"))


def test_estimacion(copia):
    origen = copia(JPG)
    assert "menos" in imagen.estimar_compresion([origen], "Equilibrado", imagen.FORMATOS_COMPRESION[0])
    assert imagen.estimar_compresion([r"C:\no\existe.jpg"], "Equilibrado", imagen.FORMATOS_COMPRESION[0]) == "Estimación: --"
