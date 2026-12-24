"""
Imágenes: AVIF y JPEG XL, redimensionar (luz lineal, sin halos, sin ampliar si no se pide) y las opciones
de Quitar fondo (otro fondo, recortar al sujeto, elegir modelo). Con imágenes hechas al momento.
"""
import os
import shutil
import sys
import types

import numpy as np
import pytest
from conftest import ffprobe
from PIL import Image, ImageDraw

from deus_machina.servicios.imagen import convertir as imagen
from deus_machina.servicios.imagen import quitar_fondo
from deus_machina.servicios.imagen import redimensionar as red
from deus_machina.servicios.imagen.base import guardar_imagen, img_open_any, tiene_transparencia
from deus_machina.servicios.imagen.redimensionar import AJUSTES, OpcionesRedimension
from deus_machina.servicios.lotes import Destino

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg") and not os.path.isdir(
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "tools", "ffmpeg")), reason="Falta FFmpeg")


@pytest.fixture
def foto(tmp_path):
    """Una 'foto' de 800×600 con degradado y figuras (para que comprimir tenga algo que hacer)."""
    def _crear(nombre="foto.jpg", tam=(800, 600), **guardar):
        x, y = np.meshgrid(np.linspace(0, 255, tam[0]), np.linspace(0, 255, tam[1]))
        ruido = np.random.default_rng(7).integers(0, 40, (tam[1], tam[0]))
        img = Image.fromarray(np.stack([x, y, (x + y) / 2 + ruido], axis=-1).clip(0, 255).astype(np.uint8))
        d = ImageDraw.Draw(img)
        d.ellipse((tam[0] * 0.2, tam[1] * 0.2, tam[0] * 0.6, tam[1] * 0.7), fill=(240, 60, 60))
        d.rectangle((tam[0] * 0.55, tam[1] * 0.5, tam[0] * 0.9, tam[1] * 0.9), fill=(30, 60, 220))
        ruta = tmp_path / nombre
        img.save(ruta, **({"quality": 95} if nombre.lower().endswith((".jpg", ".jpeg")) else {}), **guardar)
        return str(ruta)
    return _crear


@pytest.fixture
def recorte(tmp_path):
    """PNG con transparencia: un círculo rojo sobre nada."""
    def _crear(nombre="recorte.png", tam=(400, 300)):
        img = Image.new("RGBA", tam, (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((120, 80, 280, 220), fill=(255, 0, 0, 255))
        ruta = tmp_path / nombre
        img.save(ruta)
        return str(ruta)
    return _crear


def _medidas(ruta):
    return tuple(int(v) for v in ffprobe(ruta, "-select_streams", "v:0", "-show_entries", "stream=width,height").split())


# --- AVIF y JPEG XL --------------------------------------------------------------------------------------
def test_los_formatos_nuevos_estan_en_las_listas():
    from deus_machina.nucleo.archivos import VALID_IMAGE_EXT
    assert {"avif", "jxl"} <= set(imagen.FORMATOS) and "Convertir a AVIF" in imagen.FORMATOS_COMPRESION
    assert {".avif", ".jxl"} <= VALID_IMAGE_EXT
    assert all(len(v) == 3 for v in imagen._FACTORES.values())


@pytest.mark.parametrize("formato", ["avif", "jxl"])
def test_convertir_a_los_formatos_nuevos(foto, ctx, formato):
    origen = foto()
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato=formato), ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + f".{formato}"
    assert _medidas(salida) == (800, 600)
    assert os.path.getsize(salida) < os.path.getsize(origen)
    # Y de vuelta: los dos se pueden abrir y convertir a PNG
    ok, msg = imagen.convertir(salida, imagen.OpcionesImagen(formato="png"), ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + ".png") as img:
        assert img.size == (800, 600)


@pytest.mark.parametrize("formato", ["avif", "jxl"])
def test_la_transparencia_se_conserva(recorte, ctx, formato):
    origen = recorte()
    ok, msg = imagen.convertir(origen, imagen.OpcionesImagen(formato=formato), ctx)
    assert ok, msg
    img = img_open_any(os.path.splitext(origen)[0] + f".{formato}")
    assert img.getpixel((5, 5))[3] == 0 and img.getpixel((200, 150))[3] == 255
    assert img.getpixel((200, 150))[0] > 200


@pytest.mark.parametrize("nivel", imagen.NIVELES[:4])
def test_comprimir_a_avif(foto, ctx, nivel):
    origen = foto()
    vistos = []
    ctx.extra["al_resultado"] = lambda o, s: vistos.append((o, s))
    op = imagen.OpcionesImagen(submodo="compress", nivel=nivel, formato_comp="Convertir a AVIF")
    ok, msg = imagen.convertir(origen, op, ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + "_mini.avif"
    assert os.path.getsize(salida) < os.path.getsize(origen) * 0.7
    with Image.open(salida) as img:
        assert img.size == ((400, 300) if nivel == imagen.NIVELES[3] else (800, 600))
    assert vistos == [(origen, salida)]             # la pantalla recibe qué salió, para sumar el peso real


def test_el_peso_real_se_avisa_tambien_con_jpg(foto, ctx):
    origen = foto("foto.png")
    vistos = []
    ctx.extra["al_resultado"] = lambda o, s: vistos.append(os.path.basename(s))
    ok, _ = imagen.convertir(origen, imagen.OpcionesImagen(submodo="compress", nivel="Equilibrado"), ctx)
    assert ok and vistos == ["foto_mini.jpg"]
    assert imagen.peso_real(10 * 1024 * 1024, 2.5 * 1024 * 1024) == "Origen: 10.0 MB  ➜  Real: 2.5 MB  (75% menos)"
    assert "más" in imagen.peso_real(1024 * 1024, 2 * 1024 * 1024) and imagen.peso_real(0, 5) == "Real: --"
    assert "AVIF" not in imagen.estimar_compresion([origen], "Equilibrado", "Convertir a AVIF") and \
        "menos" in imagen.estimar_compresion([origen], "Equilibrado", "Convertir a AVIF")


def test_guardar_imagen_quita_el_alfa_vacio_y_compone_en_jpg(tmp_path):
    opaca = Image.new("RGBA", (40, 30), (10, 200, 30, 255))
    assert not tiene_transparencia(opaca)
    guardar_imagen(opaca, str(tmp_path / "a.png"))
    with Image.open(tmp_path / "a.png") as img:
        assert img.mode == "RGB"
    hueca = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
    guardar_imagen(hueca, str(tmp_path / "b.jpg"))
    with Image.open(tmp_path / "b.jpg") as img:
        assert img.getpixel((5, 5))[0] > 250           # sobre blanco, no sobre negro
    with pytest.raises(ValueError):
        guardar_imagen(opaca, str(tmp_path / "c.xyz"))


# --- redimensionar: las cuentas --------------------------------------------------------------------------
@pytest.mark.parametrize("op,esperado", [
    (OpcionesRedimension(modo="Lado mayor", lado=1920), (1920, 1440, None)),
    (OpcionesRedimension(modo="Porcentaje", porcentaje=25), (1000, 750, None)),
    (OpcionesRedimension(modo="Ancho", ancho=800), (800, 600, None)),
    (OpcionesRedimension(modo="Alto", alto=300), (400, 300, None)),
    (OpcionesRedimension(modo="Ancho × alto", ancho=1000, alto=1000), (1000, 750, None)),
    (OpcionesRedimension(modo="Ancho × alto", ancho=1000, alto=1000, ajuste=AJUSTES[2]), (1000, 1000, None)),
    (OpcionesRedimension(modo="Lado mayor", lado=8000), None),                      # habría que ampliar
    (OpcionesRedimension(modo="Lado mayor", lado=4000), None),                      # ya mide eso
    (OpcionesRedimension(modo="Lado mayor", lado=8000, no_ampliar=False), (8000, 6000, None)),
    (OpcionesRedimension(modo="Ancho × alto", ancho=5000, alto=5000, ajuste=AJUSTES[1]), None),
])
def test_calcular(op, esperado):
    assert red.calcular(4000, 3000, op) == esperado


def test_calcular_rellenar_recorta_por_igual_lo_que_sobra():
    nw, nh, caja = red.calcular(4000, 3000, OpcionesRedimension(modo="Ancho × alto", ancho=1000, alto=1000, ajuste=AJUSTES[1]))
    assert (nw, nh) == (1000, 1000) and caja == (500, 0, 3500, 3000)
    assert red.calcular(0, 10, OpcionesRedimension()) is None


# --- redimensionar: la calidad ---------------------------------------------------------------------------
def test_reescalar_en_luz_lineal():
    """
    Un tablero de píxeles blancos y negros, visto de lejos, refleja la mitad de la luz: eso es un gris 188,
    no 128. Promediar los números tal cual (lo habitual) lo deja más oscuro de lo que el ojo ve.
    """
    tablero = np.indices((64, 64)).sum(axis=0) % 2 * 255
    img = Image.fromarray(np.stack([tablero] * 3, axis=-1).astype(np.uint8))
    centro = red.reescalar(img, (16, 16)).getpixel((8, 8))
    assert all(183 <= v <= 193 for v in centro), centro
    assert img.resize((16, 16), Image.Resampling.LANCZOS).getpixel((8, 8))[0] < 140     # el reescalado habitual


def test_reescalar_no_deja_halo_en_los_bordes_transparentes():
    """Lo transparente, aunque por dentro sea negro, no debe ensuciar el borde del rojo."""
    img = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((100, 0, 199, 199), fill=(255, 0, 0, 255))
    chica = red.reescalar(img, (50, 50))
    assert chica.mode == "RGBA" and chica.getpixel((5, 25))[3] == 0 and chica.getpixel((45, 25)) == (255, 0, 0, 255)
    borde = [chica.getpixel((x, 25)) for x in range(22, 28)]
    assert all(p[0] >= 250 and p[1] <= 5 for p in borde if p[3] > 20), borde


def test_imagenes_enormes_no_agotan_la_memoria(monkeypatch):
    monkeypatch.setattr(red, "MAX_LINEAL_MP", 0.001)
    assert red.reescalar(Image.new("RGB", (400, 300), (10, 20, 30)), (40, 30)).size == (40, 30)


# --- redimensionar: de punta a punta ---------------------------------------------------------------------
def test_redimensionar_una_foto(foto, ctx):
    origen = foto()
    ok, msg = red.redimensionar(origen, OpcionesRedimension(modo="Lado mayor", lado=400), ctx)
    assert ok, msg
    assert msg == "800×600 → 400×300"
    with Image.open(os.path.splitext(origen)[0] + "_400x300.jpg") as img:
        assert img.size == (400, 300) and img.format == "JPEG"
    assert os.path.getsize(origen) > 0


def test_no_se_amplia_si_no_se_pide(foto, ctx):
    origen = foto()
    ok, msg = red.redimensionar(origen, OpcionesRedimension(modo="Lado mayor", lado=3000), ctx)
    assert not ok and msg.startswith("⏭") and "800×600" in msg
    ok, msg = red.redimensionar(origen, OpcionesRedimension(modo="Lado mayor", lado=1600, no_ampliar=False), ctx)
    assert ok and msg.endswith("ampliada")


def test_rellenar_y_recortar_da_la_medida_exacta(foto, ctx):
    origen = foto()
    op = OpcionesRedimension(modo="Ancho × alto", ancho=300, alto=300, ajuste=AJUSTES[1], formato="webp")
    ok, msg = red.redimensionar(origen, op, ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + "_300x300.webp") as img:
        assert img.size == (300, 300) and img.format == "WEBP"


def test_se_conservan_la_orientacion_y_los_datos_de_la_foto(foto, ctx):
    """Una foto de celular 'acostada' (orientación 6): sale derecha y sin la marca que la giraría otra vez."""
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "Camara de prueba"
    origen = foto("celular.jpg", exif=exif.tobytes())
    ok, msg = red.redimensionar(origen, OpcionesRedimension(modo="Lado mayor", lado=300), ctx)
    assert ok, msg
    assert msg == "600×800 → 225×300"
    with Image.open(os.path.splitext(origen)[0] + "_225x300.jpg") as img:
        datos = img.getexif()
        assert img.size == (225, 300) and 0x0112 not in datos and datos[0x010F] == "Camara de prueba"


def test_transparencia_y_formatos_que_no_se_reescriben(recorte, ctx, tmp_path):
    origen = recorte()
    ok, msg = red.redimensionar(origen, OpcionesRedimension(modo="Porcentaje", porcentaje=50), ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + "_200x150.png") as img:
        assert img.mode == "RGBA" and img.getpixel((2, 2))[3] == 0 and img.getpixel((100, 75))[3] == 255
    ico = tmp_path / "icono.ico"
    Image.new("RGBA", (256, 256), (0, 120, 255, 255)).save(ico, sizes=[(256, 256), (32, 32)])
    ok, msg = red.redimensionar(str(ico), OpcionesRedimension(modo="Lado mayor", lado=64), ctx)
    assert ok, msg
    assert os.path.exists(tmp_path / "icono_64x64.png")        # un .ico reescalado se guarda como PNG


def test_un_gif_animado_conserva_sus_cuadros(tmp_path, ctx):
    cuadros = [Image.new("RGB", (120, 80), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    origen = tmp_path / "anim.gif"
    cuadros[0].save(origen, save_all=True, append_images=cuadros[1:], duration=[100, 200, 300], loop=0)
    ok, msg = red.redimensionar(str(origen), OpcionesRedimension(modo="Ancho", ancho=60), ctx)
    assert ok and "animación completa" in msg
    with Image.open(tmp_path / "anim_60x40.gif") as img:
        assert img.n_frames == 3 and img.size == (60, 40)


def test_redimensionar_en_subcarpeta_y_sin_pisar(foto, ctx):
    origen = foto()
    op = OpcionesRedimension(modo="Lado mayor", lado=400, destino=Destino("sub", "IMG_TAM"))
    assert red.redimensionar(origen, op, ctx)[0] and red.redimensionar(origen, op, ctx)[0]
    carpeta = os.path.join(os.path.dirname(origen), "IMG_TAM")
    assert sorted(os.listdir(carpeta)) == ["foto_400x300 (1).jpg", "foto_400x300.jpg"]
    assert not red.redimensionar(r"C:\no\existe.jpg", op, ctx)[0]


# --- quitar fondo: lo que se hace después del recorte ----------------------------------------------------
def _sujeto():
    """Lo que devuelve el modelo: un cuadro azul opaco en medio de transparencia."""
    img = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle((150, 100, 249, 199), fill=(0, 0, 255, 255))
    return img


def test_caja_del_sujeto_y_colores():
    assert quitar_fondo.caja_del_sujeto(_sujeto()) == (142, 92, 258, 208)          # 2 % de margen
    assert quitar_fondo.caja_del_sujeto(Image.new("RGBA", (10, 10), (0, 0, 0, 0))) is None
    assert quitar_fondo.color_rgb("#ff8800") == (255, 136, 0) and quitar_fondo.color_rgb("0f0") == (0, 255, 0)
    assert quitar_fondo.color_rgb("no es un color") == (255, 255, 255)


def test_componer(tmp_path):
    op = quitar_fondo.OpcionesFondo
    assert quitar_fondo.componer(_sujeto(), op()).mode == "RGBA"
    recortada = quitar_fondo.componer(_sujeto(), op(al_sujeto=True))
    assert recortada.size == (116, 116) and recortada.getpixel((58, 58)) == (0, 0, 255, 255)
    verde = quitar_fondo.componer(_sujeto(), op(fondo="Color", color="#00ff00"))
    assert verde.mode == "RGB" and verde.getpixel((5, 5)) == (0, 255, 0) and verde.getpixel((200, 150)) == (0, 0, 255)
    fondo = tmp_path / "playa.png"
    Image.new("RGB", (1000, 300), (200, 180, 20)).save(fondo)                     # otra proporción: se ajusta y recorta
    con_imagen = quitar_fondo.componer(_sujeto(), op(fondo="Imagen", imagen=str(fondo)))
    assert con_imagen.size == (400, 300) and con_imagen.getpixel((5, 5)) == (200, 180, 20)
    assert con_imagen.getpixel((200, 150)) == (0, 0, 255)
    with pytest.raises(ValueError):
        quitar_fondo.componer(_sujeto(), op(fondo="Imagen", imagen=str(tmp_path / "no_esta.png")))


@pytest.fixture
def modelo_falso(monkeypatch):
    """Sin IA: 'quitar el fondo' devuelve siempre el mismo recorte."""
    monkeypatch.setattr(quitar_fondo, "_preparar_sesion", lambda ctx, modelo=None: None)
    monkeypatch.setattr(quitar_fondo, "_remove", lambda img, session=None: _sujeto().resize(img.size))
    monkeypatch.setattr(quitar_fondo, "_sesion", object())


def test_recortar_guarda_en_el_formato_pedido(foto, ctx, modelo_falso):
    origen = foto("retrato.jpg", tam=(400, 300))
    base = os.path.splitext(origen)[0]
    assert quitar_fondo.recortar(origen, Destino(), ctx)[0]                        # como siempre: PNG transparente
    with Image.open(base + "_sin_fondo.png") as img:
        assert img.mode == "RGBA" and img.getpixel((5, 5))[3] == 0
    op = quitar_fondo.OpcionesFondo(fondo="Color", color="#ffffff", formato="jpg", al_sujeto=True)
    assert quitar_fondo.recortar(origen, op, ctx)[0]
    with Image.open(base + "_sin_fondo.jpg") as img:
        assert img.format == "JPEG" and img.size == (116, 116)
    # JPG sin fondo no tiene sentido (no guarda transparencia): se queda en PNG
    assert quitar_fondo.recortar(origen, quitar_fondo.OpcionesFondo(formato="jpg"), ctx)[0]
    assert os.path.exists(base + "_sin_fondo (1).png")
    assert quitar_fondo.recortar(origen, quitar_fondo.OpcionesFondo(formato="webp"), ctx)[0]
    assert img_open_any(base + "_sin_fondo.webp").getpixel((5, 5))[3] == 0


def test_cambiar_de_modelo_carga_el_otro(monkeypatch, ctx, tmp_path):
    """Cada modelo se pide a rembg por su nombre y, si no está, se descarga el suyo; no quedan dos en memoria."""
    cargados, bajados = [], []
    falso = types.ModuleType("rembg")
    falso.new_session = lambda nombre: cargados.append(nombre) or f"sesion de {nombre}"
    falso.remove = lambda img, session=None: img
    monkeypatch.setitem(sys.modules, "rembg", falso)
    monkeypatch.setattr(quitar_fondo, "_rembg_dir_modelos", lambda: str(tmp_path))
    monkeypatch.setattr(quitar_fondo, "_asegurar_numba_o_sustituto", lambda: None)
    monkeypatch.setattr(quitar_fondo, "_rembg_ubicar_modelo", lambda *a: None)
    monkeypatch.setattr(quitar_fondo, "_sesion", None)
    monkeypatch.setattr(quitar_fondo, "_sesion_de", None)

    def _bajar(spec, on_progreso=None):
        bajados.append(spec["nombre"])
        destino = quitar_fondo.ruta_modelo(spec["nombre"], existente=False)
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "wb") as f:
            f.write(b"0" * (2 * 1024 * 1024))
        return destino
    monkeypatch.setattr(quitar_fondo, "_descargar_modelo", _bajar)

    assert not quitar_fondo.modelo_descargado(quitar_fondo.MODELO_FINO)
    quitar_fondo._preparar_sesion(ctx, quitar_fondo.MODELO_RAPIDO)
    quitar_fondo._preparar_sesion(ctx, quitar_fondo.MODELO_RAPIDO)                # ya está: no se vuelve a cargar
    quitar_fondo._preparar_sesion(ctx, quitar_fondo.MODELO_FINO)
    assert cargados == ["u2net", "birefnet-general-lite"] and bajados == ["u2net", "birefnet-general-lite"]
    assert quitar_fondo._sesion == "sesion de birefnet-general-lite" and quitar_fondo.modelo_descargado(quitar_fondo.MODELO_FINO)
    quitar_fondo._preparar_sesion(ctx, quitar_fondo.MODELO_RAPIDO)
    assert cargados[-1] == "u2net" and bajados == ["u2net", "birefnet-general-lite"]   # ya estaba en disco
    quitar_fondo.liberar()
    assert quitar_fondo._sesion is None
    assert {m["md5"] for m in quitar_fondo.MODELOS.values()} == {"60024c5c889badc19c04ad937298a77b", "4fab47adc4ff364be1713e97b7e66334"}
