"""SVG (lo dibuja Qt), transparencia y animación al convertir entre formatos, y GIF a JPEG XL."""
import os

import pytest
from PIL import Image, ImageDraw

from deus_machina.servicios.imagen import convertir as C, redimensionar as R
from deus_machina.servicios.imagen.base import img_open_any

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"{medidas}><circle cx="50" cy="25" r="20" fill="#ff0000"/></svg>')


@pytest.fixture(autouse=True)
def _qt(qapp):
    """El SVG lo dibuja Qt."""


@pytest.fixture
def svg(tmp_path):
    ruta = tmp_path / "dibujo ñ.svg"
    ruta.write_text(SVG.format(medidas=""), encoding="utf-8")
    return str(ruta)


@pytest.fixture
def transparente(tmp_path):
    img = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((40, 20, 160, 100), fill=(220, 60, 40, 255))
    ruta = str(tmp_path / "circulo.png")
    img.save(ruta)
    return ruta


@pytest.fixture
def gif(tmp_path):
    cuadros = []
    for k in range(5):
        c = Image.new("RGB", (80, 60), (20, 40, 90))
        ImageDraw.Draw(c).rectangle((k * 15, 20, k * 15 + 12, 40), fill=(255, 200, 0))
        cuadros.append(c)
    ruta = str(tmp_path / "anima.gif")
    cuadros[0].save(ruta, save_all=True, append_images=cuadros[1:], duration=[50, 60, 70, 80, 90], loop=0)
    return ruta


def _parecido(pixel, color, tol=30):
    return all(abs(a - b) <= tol for a, b in zip(pixel, color))


@pytest.mark.parametrize("formato", C.FORMATOS)
def test_svg_a_todos_los_formatos(ctx, svg, formato):
    ok, msg = C.convertir(svg, C.OpcionesImagen(formato=formato), ctx)
    assert ok, msg
    img = img_open_any(os.path.splitext(svg)[0] + "." + formato)
    assert img.size == ((256, 256) if formato == "ico" else (1024, 512))
    assert _parecido(img.getpixel((img.width // 2, img.height // 2))[:3], (255, 0, 0))
    esquina = img.getpixel((2, 2))
    assert _parecido(esquina[:3], (255, 255, 255)) if formato == "jpg" else esquina[3] == 0


def test_svg_con_medidas_propias_comprimir_y_redimensionar(ctx, tmp_path):
    ruta = tmp_path / "medido.svg"
    ruta.write_text(SVG.format(medidas=' width="300" height="150"'), encoding="utf-8")
    assert img_open_any(str(ruta)).size == (300, 150)
    assert img_open_any(str(ruta), svg_lado=2048).size == (2048, 1024)
    for nivel in C.NIVELES:
        for formato in C.FORMATOS_COMPRESION:
            ok, msg = C.convertir(str(ruta), C.OpcionesImagen("compress", nivel=nivel, formato_comp=formato), ctx)
            assert ok, msg
    ok, msg = R.redimensionar(str(ruta), R.OpcionesRedimension(modo="Ancho", ancho=640), ctx)
    assert ok, msg
    assert Image.open(tmp_path / "medido_640x320.png").size == (640, 320)


def test_svg_danado_se_dice(ctx, tmp_path):
    ruta = tmp_path / "roto.svg"
    ruta.write_text("esto no es un svg", encoding="utf-8")
    ok, msg = C.convertir(str(ruta), C.OpcionesImagen(formato="png"), ctx)
    assert not ok and "SVG" in msg
    assert not (tmp_path / "roto.png").exists()


def test_la_transparencia_se_conserva_en_gif(ctx, transparente):
    ok, msg = C.convertir(transparente, C.OpcionesImagen(formato="gif"), ctx)
    assert ok, msg
    img = Image.open(os.path.splitext(transparente)[0] + ".gif").convert("RGBA")
    assert img.getpixel((2, 2))[3] == 0
    centro = img.getpixel((100, 60))
    assert centro[3] == 255 and _parecido(centro[:3], (220, 60, 40), 12)


def test_gif_animado_a_webp_con_todos_sus_cuadros(ctx, gif):
    ok, msg = C.convertir(gif, C.OpcionesImagen(formato="webp"), ctx)
    assert ok and "5 cuadros" in msg, msg
    with Image.open(os.path.splitext(gif)[0] + ".webp") as im:
        assert im.n_frames == 5
        im.seek(4)
        im.load()
        assert im.info["duration"] == 90


@pytest.mark.parametrize("formato", ["jxl", "png", "jpg", "avif", "tiff"])
def test_gif_a_formatos_de_una_imagen(ctx, gif, formato):
    ok, msg = C.convertir(gif, C.OpcionesImagen(formato=formato), ctx)
    assert ok, msg
    assert img_open_any(os.path.splitext(gif)[0] + "." + formato).size == (80, 60)
