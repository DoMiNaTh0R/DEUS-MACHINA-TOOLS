"""Marca de agua en Imágenes (opción avanzada de Convertir, Comprimir y Redimensionar)."""
import os

import numpy as np
import pytest
from PIL import Image

from deus_machina.servicios.imagen import convertir as imagen
from deus_machina.servicios.imagen import marca as sm
from deus_machina.servicios.imagen import redimensionar as red
from deus_machina.servicios.lotes import Destino

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


def _gris(tmp_path, nombre="foto.jpg", tam=(1200, 800)):
    ruta = tmp_path / nombre
    Image.new("RGB", tam, (60, 90, 120)).save(ruta, quality=95)
    return str(ruta)


def _cambio(img, caja):
    """Cuánto cambió una zona respecto del color de fondo (60, 90, 120)."""
    zona = np.asarray(img.convert("RGB").crop(caja), dtype=float)
    return float(np.abs(zona - np.array([60, 90, 120])).mean())


def test_apagada_o_incompleta_no_cambia_nada():
    img = Image.new("RGB", (100, 100), "red")
    assert sm.aplicar(img, None) is img and sm.aplicar(img, sm.OpcionesMarca()) is img
    assert not sm.OpcionesMarca(activa=True, texto="  ").lista()
    assert not sm.OpcionesMarca(activa=True, tipo="Imagen", imagen=r"C:\no\esta.png").lista()


def _donde(img):
    """La caja de lo que cambió respecto del fondo (x0, y0, x1, y1), o None."""
    diff = np.abs(np.asarray(img.convert("RGB"), dtype=float) - [60, 90, 120]).sum(axis=2) > 30
    ys, xs = np.nonzero(diff)
    return (xs.min(), ys.min(), xs.max(), ys.max()) if xs.size else None


@pytest.mark.parametrize("posicion,dentro", [
    ("Abajo a la derecha", lambda c: c[0] > 600 and c[1] > 600 and c[2] < 1200),
    ("Arriba a la izquierda", lambda c: c[0] < 100 and c[1] < 100 and c[2] < 600 and c[3] < 200),
    ("Al centro", lambda c: 300 < c[0] < 600 < c[2] < 900 and c[1] > 300 and c[3] < 500),
])
def test_texto_en_su_lugar(posicion, dentro):
    img = Image.new("RGB", (1200, 800), (60, 90, 120))
    marcada = sm.aplicar(img, sm.OpcionesMarca(activa=True, texto="© Kevin González 2026", posicion=posicion, opacidad=0.8))
    assert marcada.size == img.size and marcada.mode == "RGBA"
    caja = _donde(marcada)
    assert caja is not None and dentro(caja), caja


def test_mosaico_cubre_toda_la_foto_y_el_tamano_es_relativo():
    img = Image.new("RGB", (1200, 800), (60, 90, 120))
    marcada = sm.aplicar(img, sm.OpcionesMarca(activa=True, texto="MUESTRA", posicion="En mosaico", opacidad=0.6))
    for caja in ((0, 0, 600, 400), (600, 400, 1200, 800), (600, 0, 1200, 400), (0, 400, 600, 800)):
        assert _donde(marcada.crop(caja)) is not None, caja
    # En una foto chica, la marca queda igual de grande a la vista (misma parte del ancho)
    chica = sm.aplicar(Image.new("RGB", (300, 200), (60, 90, 120)), sm.OpcionesMarca(activa=True, texto="MUESTRA", posicion="Al centro"))
    grande = sm.aplicar(img, sm.OpcionesMarca(activa=True, texto="MUESTRA", posicion="Al centro"))

    def _ancho(m):
        cols = np.nonzero(np.abs(np.asarray(m.convert("RGB"), dtype=float) - [60, 90, 120]).sum(axis=2).max(axis=0) > 30)[0]
        return (cols.max() - cols.min()) / m.width
    assert abs(_ancho(chica) - _ancho(grande)) < 0.05


def test_logo_con_transparencia(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(logo)
    img = Image.new("RGB", (1000, 1000), (60, 90, 120))
    marcada = sm.aplicar(img, sm.OpcionesMarca(activa=True, tipo="Imagen", imagen=str(logo), posicion="Al centro", opacidad=0.4))
    r, g, b, _a = marcada.getpixel((500, 500))
    assert 60 < r < 200 and g < 90                         # rojo mezclado con el fondo: se ve, pero transparente


def test_convertir_y_comprimir_con_marca(tmp_path, ctx):
    origen = _gris(tmp_path)
    op = imagen.OpcionesImagen(formato="png", marca=sm.OpcionesMarca(activa=True, texto="COPIA", posicion="Al centro"))
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok and "con marca de agua" in msg
    with Image.open(tmp_path / "foto.png") as img:
        assert img.size == (1200, 800) and _cambio(img, (450, 350, 750, 450)) > 3
    vistos = []
    ctx.extra["al_resultado"] = lambda o, s: vistos.append(o)
    op = imagen.OpcionesImagen(submodo="compress", nivel=imagen.SOLO_RESOLUCION, marca=sm.OpcionesMarca(activa=True, texto="COPIA"))
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok and os.path.exists(tmp_path / "foto_mini50.jpg")        # el nombre y el formato son los del original
    assert vistos == [origen] and sorted(os.listdir(tmp_path)) == ["foto.jpg", "foto.png", "foto_mini50.jpg"]


def test_una_animacion_no_se_marca(tmp_path, ctx):
    cuadros = [Image.new("RGB", (80, 60), c) for c in ((255, 0, 0), (0, 255, 0))]
    origen = tmp_path / "anim.gif"
    cuadros[0].save(origen, save_all=True, append_images=cuadros[1:], duration=100, loop=0)
    ok, msg = imagen.convertir(str(origen), imagen.OpcionesImagen(formato="webp", marca=sm.OpcionesMarca(activa=True, texto="X")), ctx)
    assert ok and "sin marca de agua" in msg


def test_redimensionar_con_marca(tmp_path, ctx):
    origen = _gris(tmp_path, tam=(2400, 1600))
    op = red.OpcionesRedimension(modo="Lado mayor", lado=1200, marca=sm.OpcionesMarca(activa=True, texto="COPIA", posicion="Al centro"))
    ok, msg = red.redimensionar(origen, op, ctx)
    assert ok and msg.endswith("con marca de agua")
    with Image.open(tmp_path / "foto_1200x800.jpg") as img:
        assert _cambio(img, (450, 350, 750, 450)) > 3


def test_bloque_en_la_pantalla(qtbot, qapp, monkeypatch, tmp_path):
    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import imagen as m
    from deus_machina.ui.tema import motor as tema
    monkeypatch.setattr(config, "guardar", lambda **_k: None)
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    avisos = []
    monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: avisos.append(texto))
    assert set(p.marcas) == {"convert", "compress", "resize"}
    b = p.marcas["convert"]
    assert b.opciones() is None and not b.cuerpo.isEnabled() and "activa" not in b.plegable.boton.text()
    b.sw.setChecked(True)
    assert b.cuerpo.isEnabled() and "1 activa" in b.plegable.boton.text()
    with pytest.raises(ValueError):
        b.opciones()
    p.recibir_archivos([_gris(tmp_path)])
    p.iniciar()
    assert p.lote is None and "texto de la marca" in avisos[-1] and b.plegable.abierta()
    b.texto.setText("© Kevin")
    b.posicion.setCurrentText("En mosaico")
    op = b.opciones()
    assert (op.texto, op.posicion, op.opacidad) == ("© Kevin", "En mosaico", 0.6)
    b.tipo.fijar("Imagen", emitir=True)
    assert b.texto.isHidden() and not b.caja_img.isHidden() and b.caja_color.isHidden()
    assert p.marcas["compress"].opciones() is None          # cada pestaña tiene la suya
