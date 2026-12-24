"""Servicios: imágenes a PDF sin A4 (el DPI decide la hoja), PDF a imágenes a 300 DPI y el «Listo» de cada imagen."""
import os
import threading
import time

from PIL import Image

from deus_machina.nucleo.carga import fitz
from deus_machina.nucleo.trabajos import LoteTrabajo
from deus_machina.servicios import lotes, pdf
from deus_machina.servicios.lotes import Contexto, Destino


def _imagen(tmp_path, nombre, tam, formato="JPEG"):
    ruta = tmp_path / nombre
    Image.new("RGB", tam, (200, 30, 30)).save(ruta, formato)
    return str(ruta)


def _hoja(tmp_path, op, tam=(2480, 3508)):
    j = _imagen(tmp_path, "foto.jpg", tam)
    pdf.imagenes_a_pdf([j], op, Destino(), Contexto(lote=LoteTrabajo("prueba")))
    with fitz.open(os.path.join(tmp_path, "Imagenes_Unidas.pdf")) as d:
        pagina = d[0]
        xref = pagina.get_images()[0][0]
        info = d.extract_image(xref)
        return round(pagina.rect.width), round(pagina.rect.height), (info["width"], info["height"])


def test_sin_a4_a_300_dpi_la_hoja_es_del_tamano_real_y_conserva_los_pixeles(tmp_path):
    ancho, alto, pixeles = _hoja(tmp_path, {"a4": False, "dpi": 300})
    assert (ancho, alto) == (595, 842)          # 2480×3508 a 300 DPI = A4
    assert pixeles == (2480, 3508)


def test_sin_a4_a_150_dpi_la_hoja_es_el_doble(tmp_path):
    ancho, alto, pixeles = _hoja(tmp_path, {"a4": False, "dpi": 150})
    assert (ancho, alto) == (1190, 1684) and pixeles == (2480, 3508)


def test_con_a4_el_dpi_sigue_siendo_el_maximo(tmp_path):
    ancho, _alto, pixeles = _hoja(tmp_path, {"a4": True, "dpi": 150}, tam=(4960, 7016))
    assert ancho == 595 and pixeles[0] < 4960      # se redujo a 150 DPI sobre la hoja


def test_pdf_a_imagenes_sale_a_300_dpi_por_defecto(tmp_path):
    origen = tmp_path / "una.pdf"
    with fitz.open() as d:
        d.new_page(width=595, height=842)
        d.save(origen)
    msg = pdf.pdf_a_imagenes(str(origen), "png", Destino(), Contexto(lote=LoteTrabajo("prueba")))
    assert "300 DPI" in msg
    with Image.open(tmp_path / "una_pag001.png") as im:
        ancho, alto = im.size           # A4 a 300 DPI: 2480×3508 (±1 por el redondeo de PyMuPDF)
        assert abs(ancho - 2480) <= 1 and abs(alto - 3508) <= 1


# --- imágenes en paralelo: cada una avisa «Listo» al terminar -------------------------------
def test_cada_imagen_queda_lista_apenas_termina(tmp_path, monkeypatch):
    monkeypatch.setattr(lotes.os, "cpu_count", lambda: 8)       # 3 a la vez
    rutas = [str(tmp_path / n) for n in ("rapida.jpg", "lenta.jpg", "otra.jpg", "omitida.jpg", "mala.jpg")]
    rapida_lista = threading.Event()
    estados = []

    def _estado(ruta, texto, _color=None, _fraccion=None):
        estados.append((os.path.basename(ruta), texto))
        if texto == "Listo" and ruta.endswith("rapida.jpg"):
            rapida_lista.set()

    def trabajar(ruta, _ctx):
        nombre = os.path.basename(ruta)
        if nombre == "lenta.jpg":
            # Sigue trabajando hasta que la rápida ya se marcó como lista (antes eso pasaba al final de TODAS)
            assert rapida_lista.wait(10)
            return True, "ok"
        if nombre == "omitida.jpg":
            return False, "⏭ ya estaba convertida"
        if nombre == "mala.jpg":
            return False, "archivo dañado"
        time.sleep(0.05)
        return True, "ok"

    lote = LoteTrabajo("image")
    lote.cola = list(rutas)
    reporte = lotes.correr_lote(lote, trabajar, Contexto(lote=lote, al_estado_archivo=_estado), en_paralelo=True)
    finales = {n: t for n, t in estados if t != "Procesando…"}
    assert finales == {"rapida.jpg": "Listo", "lenta.jpg": "Listo", "otra.jpg": "Listo",
                       "omitida.jpg": "Omitido", "mala.jpg": "Error"}
    # El «Listo» de la rápida llegó antes que el de la lenta
    orden = [n for n, t in estados if t == "Listo"]
    assert orden.index("rapida.jpg") < orden.index("lenta.jpg")
    # El resumen sigue en el orden de la lista
    assert [r.split(":")[0] for r in reporte] == [os.path.basename(r) for r in rutas]
    assert reporte[3] == "omitida.jpg: ⏭ ya estaba convertida" and reporte[4] == "mala.jpg: ❌ archivo dañado"
