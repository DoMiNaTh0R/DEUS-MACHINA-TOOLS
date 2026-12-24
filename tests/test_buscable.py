"""PDF buscable: que el texto invisible quede justo sobre lo que se ve, en hojas derechas, giradas, recortadas y torcidas."""
import math
import os
import types

import pytest

import io

from deus_machina.nucleo.carga import cv2, fitz, np
from deus_machina.servicios.ocr import buscable, capa_texto
from deus_machina.servicios.ocr import extraer as ocr
from deus_machina.servicios.ocr import motor as proceso

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

ESC = buscable.ESCALA
# Lo que "leyó" el motor: (texto, [x0, y0, x1, y1] en puntos de la hoja tal como se ve)
RENGLONES = [("Contrato de servicios", [60, 70, 300, 92], [("Contrato", [60, 70, 150, 92]), ("de", [160, 70, 185, 92]),
                                                         ("servicios", [195, 70, 300, 92])]),
             ("Año 2026: niño y cigüeña", [60, 400, 250, 412], [("Año", [60, 400, 85, 412]), ("2026:", [90, 400, 125, 412]),
                                                              ("niño", [130, 400, 160, 412]), ("y", [165, 400, 171, 412]),
                                                              ("cigüeña", [176, 400, 250, 412])])]


def _poli(caja, escala=ESC):
    x0, y0, x1, y1 = (v * escala for v in caja)
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def lineas_de(renglones=RENGLONES, escala=ESC):
    return [(t, _poli(c, escala), [(p, _poli(pc, escala)) for p, pc in palabras], 0.99) for t, c, palabras in renglones]


def hoja(caso):
    """Una página con un dibujo (hace de escaneo) y la rareza de cada caso."""
    doc = fitz.open()
    if caso == "recortada":
        page = doc.new_page(width=695, height=942)
        page.draw_rect(fitz.Rect(60, 70, 640, 890), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        page.set_cropbox(fitz.Rect(50, 60, 645, 902))
    elif caso == "media_desplazada":
        page = doc.new_page(width=595, height=842)
        page.draw_rect(fitz.Rect(10, 10, 585, 832), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        doc.xref_set_key(page.xref, "MediaBox", "[100 -50 695 792]")
    elif caso == "escala_abierta":
        page = doc.new_page(width=595, height=842)
        page.draw_rect(fitz.Rect(10, 10, 585, 832), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        # Como muchos escáneres: una escala que se queda puesta (sin q/Q) al final del contenido
        x = page.get_contents()[0]
        doc.update_stream(x, doc.xref_stream(x) + b"\n0.24 0 0 0.24 37 91 cm\n")
    else:
        grados = int(caso[4:]) if caso.startswith("giro") else 0
        ancho, alto = (842, 595) if grados in (90, 270) else (595, 842)
        page = doc.new_page(width=ancho, height=alto)
        page.draw_rect(fitz.Rect(10, 10, ancho - 10, alto - 10), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        page.set_rotation(grados)
    return fitz.open("pdf", doc.tobytes())


def como_se_ve(page, w):
    """Caja de una palabra leída (get_text la da sin giro) llevada a la hoja tal como se ve."""
    r = fitz.Rect(w[:4]) * page.rotation_matrix
    return r.x0, r.y0, r.x1, r.y1


# --- la capa: cada palabra en su caja -------------------------------------------------
@pytest.mark.parametrize("caso", ["normal", "giro90", "giro180", "giro270", "recortada", "media_desplazada", "escala_abierta"])
def test_cada_palabra_cae_en_su_caja(caso):
    doc = hoja(caso)
    page = doc[0]
    antes = page.get_pixmap(dpi=72).samples
    escritas = capa_texto.capa_de_texto(page, lineas_de(), ESC)
    assert len(escritas) == 8
    hecho = fitz.open("pdf", doc.tobytes(garbage=3, deflate=True))
    p2 = hecho[0]
    assert p2.get_pixmap(dpi=72).samples == antes                    # la hoja se ve exactamente igual
    assert capa_texto.comprobar_capa(p2, escritas)[:2] == (8, 0)
    leidas = {w[4]: como_se_ve(p2, w) for w in p2.get_text("words")}
    for _t, _c, palabras in RENGLONES:
        for palabra, (x0, y0, x1, y1) in palabras:
            lx0, ly0, lx1, ly1 = leidas[palabra]
            assert abs(lx0 - x0) < 0.6 and abs(lx1 - x1) < 0.6, (caso, palabra, leidas[palabra])      # mismo ancho
            assert ly0 >= y0 - 2.5 and ly1 <= y1 + 2.5 and (ly0 + ly1) / 2 == pytest.approx((y0 + y1) / 2, abs=1.5)
    assert "Contrato de servicios" in p2.get_text() and "niño y cigüeña" in p2.get_text()
    assert len(p2.search_for("cigüeña")) == 1


def test_un_renglon_torcido_sigue_su_inclinacion():
    doc = hoja("normal")
    grados = 3.0
    dx, dy = 200 * math.cos(math.radians(grados)), -200 * math.sin(math.radians(grados))     # sube hacia la derecha
    poli = [[100, 300], [100 + dx, 300 + dy], [100 + dx, 315 + dy], [100, 315]]
    escalado = [[x * ESC, y * ESC] for x, y in poli]
    capa_texto.capa_de_texto(doc[0], [("Texto inclinado", escalado, [], 0.9)], ESC)
    linea = doc[0].get_text("dict")["blocks"][0]["lines"][0]
    assert math.degrees(math.atan2(-linea["dir"][1], linea["dir"][0])) == pytest.approx(grados, abs=0.2)
    assert doc[0].get_text().strip() == "Texto inclinado"


def test_un_renglon_de_arriba_abajo_no_se_desparrama():
    doc = hoja("normal")
    caja = [500, 100, 515, 400]          # angosta y alta: una nota al margen que se lee hacia abajo
    capa_texto.capa_de_texto(doc[0], [("Nota al margen", _poli(caja), [], 0.9)], ESC)
    palabras = doc[0].get_text("words")
    assert [w[4] for w in palabras] == ["Nota", "al", "margen"]
    for w in palabras:
        assert 497 <= w[0] and w[2] <= 518 and 99 <= w[1] and w[3] <= 401, w
    assert palabras[0][1] < palabras[2][1]              # empieza arriba


def test_sin_cajas_por_palabra_o_si_no_cuadran_se_usa_el_renglon():
    doc = hoja("normal")
    malas = [("otra", _poli([60, 70, 100, 92]))]        # no dicen lo mismo que el renglón: no son de fiar
    capa_texto.capa_de_texto(doc[0], [("Contrato de servicios", _poli([60, 70, 300, 92]), malas, 0.9)], ESC)
    palabras = doc[0].get_text("words")
    assert [w[4] for w in palabras] == ["Contrato", "de", "servicios"]
    assert palabras[0][0] == pytest.approx(60, abs=0.6) and palabras[-1][2] == pytest.approx(300, abs=0.6)


def test_palabras_que_el_motor_junto_se_reparten():
    doc = hoja("normal")
    juntas = [("iguales. Cualquier", _poli([60, 70, 240, 92])), ("cambio", _poli([250, 70, 300, 92]))]
    capa_texto.capa_de_texto(doc[0], [("iguales. Cualquier cambio", _poli([60, 70, 300, 92]), juntas, 0.9)], ESC)
    palabras = doc[0].get_text("words")
    assert [w[4] for w in palabras] == ["iguales.", "Cualquier", "cambio"]
    assert palabras[0][0] == pytest.approx(60, abs=0.6) and palabras[1][2] == pytest.approx(240, abs=0.6)
    assert palabras[0][2] < palabras[1][0]


def test_renglones_vacios_o_sin_tamano_no_rompen():
    doc = hoja("normal")
    raros = [("", _poli([1, 1, 50, 10]), [], 0.9), ("   ", _poli([1, 1, 50, 10]), [], 0.9),
             ("x", [[5, 5], [5, 5], [5, 5], [5, 5]], [], 0.9), ("sin caja", [[1, 2]], [], 0.9)]
    assert capa_texto.capa_de_texto(doc[0], raros, ESC) == [] and doc[0].get_text().strip() == ""


# --- letras: que al buscar o copiar salgan las mismas, en cualquier idioma -------------
@pytest.mark.parametrize("texto", ["niño ¿cigüeña? ¡Ñandú!", "Precio: 5 € — “oferta”", "Привет мир", "中文 测试",
                                   "Ελληνικά ✓ → ½ °C"])
def test_las_letras_se_leen_igual(texto):
    doc = hoja("normal")
    capa_texto.capa_de_texto(doc[0], [(texto, _poli([60, 100, 400, 120]), [], 0.9)], ESC)
    hecho = fitz.open("pdf", doc.tobytes(garbage=3, deflate=True))
    assert " ".join(hecho[0].get_text().split()) == texto
    assert len(hecho.tobytes()) < 12_000                # una sola fuente, mínima, para todos los idiomas


def test_limpiar_quita_lo_que_no_se_puede_escribir():
    assert capa_texto.limpiar("costo\x00 5\x07 €") == "costo 5 €"
    assert capa_texto.limpiar("hola 😀 mundo") == "hola ? mundo"


def test_la_fuente_sin_letras_es_valida():
    import ctypes

    from PIL import ImageFont

    from deus_machina.servicios.ocr import fuente_invisible
    ttf = fuente_invisible.fuente_ttf()
    f = fitz.Font(fontbuffer=ttf)
    assert f.glyph_count == 2 and f.ascender == pytest.approx(0.8) and f.descender == pytest.approx(-0.2)
    assert ImageFont.truetype(io.BytesIO(ttf), 20).getname() == ("DMT GlyphLess", "Regular")
    # El glifo tiene caja: con uno vacío, Chrome y Edge tiraban las palabras de una letra y los espacios
    assert ImageFont.truetype(io.BytesIO(ttf), 100).getbbox("A")[2] == 50
    if os.name == "nt":                                 # el lector de fuentes de Windows, que es estricto
        cuantas = ctypes.c_uint32(0)
        h = ctypes.windll.gdi32.AddFontMemResourceEx(ttf, len(ttf), None, ctypes.byref(cuantas))
        assert h and cuantas.value == 1
        ctypes.windll.gdi32.RemoveFontMemResourceEx(h)


def test_el_contenido_es_pdf_valido_sin_cm_dentro_del_texto():
    """Antes cada palabra llevaba un 'cm' dentro de BT…ET: la norma no lo permite y Acrobat (y Edge) lo ignoran."""
    doc = hoja("normal")
    capa_texto.capa_de_texto(doc[0], lineas_de(), ESC)
    flujo = doc.xref_stream(doc[0].get_contents()[-1]).decode("ascii")
    dentro = flujo[flujo.index("BT"):flujo.index("ET")]
    assert " cm" not in dentro and flujo.count("BT") == 1 and flujo.strip().endswith("Q")
    assert "3 Tr" in dentro and dentro.count(" Tm") == 2 and " Tz " in dentro
    fuentes = doc[0].get_fonts()
    assert [f[3] for f in fuentes] == ["DMTGlyphLess"] and fuentes[0][4] == "DMTOCR"


def test_la_fuente_se_comparte_entre_paginas(tmp_path):
    doc = fitz.open()
    for _ in range(3):
        doc.new_page()
    for page in doc:
        capa_texto.capa_de_texto(page, lineas_de(), ESC)
    doc.save(tmp_path / "tres.pdf", garbage=3, deflate=True)
    with fitz.open(tmp_path / "tres.pdf") as d:
        assert len({f[0] for page in d for f in page.get_fonts()}) == 1
        assert all("Contrato de servicios" in page.get_text() for page in d)


def test_recursos_heredados_no_se_pierden(tmp_path):
    """Una página que hereda sus recursos (la imagen del escaneo) del árbol de páginas sigue viéndose igual."""
    doc = fitz.open()
    page = doc.new_page()
    page.draw_rect(fitz.Rect(10, 10, 300, 300), color=(0, 0, 0), fill=(0.5, 0.5, 0.5))
    recursos = doc.xref_get_key(page.xref, "Resources")[1]
    raiz_paginas = int(doc.xref_get_key(page.xref, "Parent")[1].split()[0])
    doc.xref_set_key(raiz_paginas, "Resources", recursos)
    doc.xref_set_key(page.xref, "Resources", "null")
    antes = page.get_pixmap(dpi=40).samples
    capa_texto.capa_de_texto(page, lineas_de(), ESC)
    doc.save(tmp_path / "heredado.pdf", garbage=3, deflate=True)
    with fitz.open(tmp_path / "heredado.pdf") as d:
        assert d[0].get_pixmap(dpi=40).samples == antes and "niño y cigüeña" in d[0].get_text()


# --- Edge y Chrome (PDFium): lo que de verdad se selecciona al arrastrar el ratón ---------
_pdfium_abiertos = []


@pytest.fixture(autouse=True)
def _cerrar_pdfium():
    """PDFium se cierra aquí, en orden y en este hilo: si lo libera el recolector desde otro hilo, tumba el proceso."""
    yield
    while _pdfium_abiertos:
        try:
            _pdfium_abiertos.pop().close()
        except Exception:
            pass


def _pdfium(doc, tmp_path, nombre="capa.pdf"):
    pdfium = pytest.importorskip("pypdfium2")
    doc.save(tmp_path / nombre, garbage=3, deflate=True)
    pdf = pdfium.PdfDocument(str(tmp_path / nombre))
    page = pdf[0]
    tp = page.get_textpage()
    _pdfium_abiertos.extend([pdf, page, tp])          # se cierran al revés: texto, página, documento
    return pdf, tp


def _arrastrar(tp, desde, hasta):
    """Del centro del primer carácter de 'desde' al del último de 'hasta': lo que queda seleccionado."""
    a = tp.search(desde, match_case=True).get_next()
    b = tp.search(hasta, match_case=True).get_next()
    assert a and b, (desde, hasta)

    def _centro(i):
        l, abajo, r, arriba = tp.get_charbox(i, loose=True)
        return (l + r) / 2, (abajo + arriba) / 2
    i = tp.get_index(*_centro(a[0]), 2, 2)
    j = tp.get_index(*_centro(b[0] + b[1] - 1), 2, 2)
    return " ".join(tp.get_text_range(min(i, j), abs(j - i) + 1).split())


def test_pdfium_lee_espacios_y_palabras_de_una_letra(tmp_path):
    """Con el glifo vacío PDFium tiraba "a", "y" y los espacios; con cajas que se tocan, pegaba las palabras."""
    doc = hoja("normal")
    pegadas = [("en", _poli([60, 200, 80, 212])), ("su", _poli([80, 200, 100, 212])), ("y", _poli([104, 200, 110, 212])),
               ("a", _poli([114, 200, 120, 212])), ("casa", _poli([124, 200, 160, 212]))]
    capa_texto.capa_de_texto(doc[0], lineas_de() + [("en su y a casa", _poli([60, 200, 160, 212]), pegadas, 0.9)], ESC)
    pdf, tp = _pdfium(doc, tmp_path)
    texto = " ".join(tp.get_text_range(0, tp.count_chars()).split())
    assert texto == "Contrato de servicios Año 2026: niño y cigüeña en su y a casa"


def test_pdfium_selecciona_cada_columna_de_corrido(tmp_path):
    """Dos columnas con renglones a la misma altura: al arrastrar dentro de una, la otra no se cuela."""
    doc = hoja("normal")
    izquierda = [f"izquierda renglon {i} con texto" for i in range(5)]
    derecha = [f"derecha renglon {i} con texto" for i in range(5)]
    lineas = [("Un titulo que cruza toda la hoja", _poli([60, 60, 540, 80]), [], 0.9)]
    for i in range(5):                                  # así las entrega el motor: un renglón de cada columna
        y = 100 + i * 16
        lineas.append((izquierda[i], _poli([60, y, 280, y + 12]), [], 0.9))
        lineas.append((derecha[i], _poli([320, y, 540, y + 12]), [], 0.9))
    capa_texto.capa_de_texto(doc[0], buscable.orden_de_lectura(lineas), ESC)
    _pdf, tp = _pdfium(doc, tmp_path)
    assert _arrastrar(tp, "izquierda renglon 0", "izquierda renglon 4 con texto") == " ".join(izquierda)
    assert _arrastrar(tp, "derecha renglon 0", "derecha renglon 4 con texto") == " ".join(derecha)


def test_pdfium_un_parrafo_no_se_mezcla_con_lo_que_tiene_al_lado(tmp_path):
    """Unas letras de una foto, abajo y un poco más a la izquierda que el último renglón, no se meten en el párrafo."""
    doc = hoja("normal")
    parrafo = ["Identificacion oficial vigente en caso", "de mayor de edad o en caso de menor", "vigente de su papa o tutor"]
    lineas = [(parrafo[0], _poli([300, 100, 560, 114]), [], 0.9), (parrafo[1], _poli([310, 118, 550, 132]), [], 0.9),
              (parrafo[2], _poli([340, 136, 520, 150]), [], 0.9),
              ("GOMEZ", _poli([300, 170, 330, 178]), [], 0.9), ("MARGARITA", _poli([300, 182, 336, 190]), [], 0.9)]
    capa_texto.capa_de_texto(doc[0], buscable.orden_de_lectura(lineas), ESC)
    _pdf, tp = _pdfium(doc, tmp_path)
    assert _arrastrar(tp, "Identificacion", "tutor") == " ".join(parrafo)


def test_pdfium_una_tabla_de_datos_se_copia_por_filas(tmp_path):
    doc = hoja("normal")
    datos = [("Folio tramite:", "419773"), ("Codigo:", "218561166"), ("Carrera:", "LIC EN FISICA"), ("Fecha:", "2021-09-13")]
    lineas = []
    for i, (etiqueta, valor) in enumerate(reversed(datos)):     # el motor las da en cualquier orden
        y = 100 + (len(datos) - 1 - i) * 16
        lineas.append((valor, _poli([150, y, 150 + 6 * len(valor), y + 10]), [], 0.9))
        lineas.append((etiqueta, _poli([60, y, 60 + 6 * len(etiqueta), y + 10]), [], 0.9))
    capa_texto.capa_de_texto(doc[0], buscable.orden_de_lectura(lineas), ESC)
    _pdf, tp = _pdfium(doc, tmp_path)
    assert _arrastrar(tp, "Folio", "2021-09-13") == " ".join(f"{e} {v}" for e, v in datos)
    assert _arrastrar(tp, "Codigo", "218561166") == "Codigo: 218561166"


# --- lo que entrega cada motor --------------------------------------------------------
def test_cajas_de_rapidocr():
    salida = types.SimpleNamespace(
        txts=("Hola mundo", "Fin"), scores=(0.9, 0.8),
        boxes=np.array([[[10, 10], [200, 10], [200, 40], [10, 40]], [[10, 60], [80, 60], [80, 90], [10, 90]]], dtype=np.float32),
        word_results=((("Hola", 0.9, [[10, 10], [90, 10], [90, 40], [10, 40]]), ("mundo", 0.9, [[100, 10], [200, 10], [200, 40], [100, 40]])),
                      (("Fin", 0.8, [[10, 60], [80, 60], [80, 90], [10, 90]]),)))
    lineas = proceso._cajas_rapid(salida)
    assert lineas[0] == ("Hola mundo", [[10.0, 10.0], [200.0, 10.0], [200.0, 40.0], [10.0, 40.0]],
                         [("Hola", [[10.0, 10.0], [90.0, 10.0], [90.0, 40.0], [10.0, 40.0]]),
                          ("mundo", [[100.0, 10.0], [200.0, 10.0], [200.0, 40.0], [100.0, 40.0]])], pytest.approx(0.9))
    assert lineas[1][0] == "Fin" and len(lineas[1][2]) == 1
    sin_palabras = types.SimpleNamespace(txts=("Solo",), scores=(0.5,), boxes=salida.boxes[:1], word_results=None)
    assert proceso._cajas_rapid(sin_palabras)[0][2] == []
    assert proceso._cajas_rapid(types.SimpleNamespace(txts=None, scores=None, boxes=None, word_results=None)) == []


def test_cajas_de_paddle_une_los_trozos_y_devuelve_media_letra_por_lado():
    r = {"rec_texts": ["número 42"], "rec_scores": [0.97],
         "rec_polys": [np.array([[100, 50], [400, 50], [400, 90], [100, 90]], dtype=np.int16)],
         "text_word": [["n", "ú", "mero", " ", "42"]],
         "text_word_boxes": [np.array([[110, 50, 130, 90], [135, 50, 150, 90], [155, 50, 260, 90], [265, 50, 275, 90],
                                       [300, 50, 380, 90]])]}
    texto, poli, palabras, nota = proceso._cajas_paddle(r)[0]
    assert texto == "número 42" and nota == pytest.approx(0.97) and [p[0] for p in palabras] == ["número", "42"]
    assert poli == [[100.0, 50.0], [400.0, 50.0], [400.0, 90.0], [100.0, 90.0]]
    numero, cuarenta = palabras[0][1], palabras[1][1]
    # "número" medía 110-260 (centro a centro de 6 letras): se le suman 15 por lado sin salirse del renglón
    assert numero[0] == [100.0, 50.0] and numero[1][0] == pytest.approx(275.0)
    # "42" (80 de ancho, 2 letras) pediría 40 por lado: se queda a medio camino de su vecina y dentro del renglón
    assert cuarenta[0][0] == pytest.approx(280.0) and cuarenta[1][0] == 400.0
    assert proceso._cajas_paddle({"rec_texts": ["x"], "dt_polys": [poli]})[0][2] == []


# --- orden de lectura -----------------------------------------------------------------
def _linea(texto, caja):
    return (texto, _poli(caja, 1), [], 0.9)


def test_dos_columnas_se_leen_una_despues_de_la_otra():
    lineas = [_linea("Título que cruza toda la hoja", [60, 40, 540, 60])]
    for i in range(4):          # así las entrega el motor: un renglón de cada columna
        lineas.append(_linea(f"izq {i}", [60, 100 + i * 15, 290, 112 + i * 15]))
        lineas.append(_linea(f"der {i}", [310, 100 + i * 15, 540, 112 + i * 15]))
    lineas.append(_linea("Pie de página que cruza toda la hoja", [60, 300, 540, 312]))
    orden = [l[0] for l in buscable.orden_de_lectura(lineas)]
    assert orden == ["Título que cruza toda la hoja", "izq 0", "izq 1", "izq 2", "izq 3", "der 0", "der 1", "der 2", "der 3",
                     "Pie de página que cruza toda la hoja"]
    # Una nota solo bajo la columna izquierda es parte de esa columna: va antes de pasar a la derecha
    lineas[-1] = _linea("Nota de la izquierda", [60, 300, 280, 312])
    orden = [l[0] for l in buscable.orden_de_lectura(lineas)]
    assert orden.index("Nota de la izquierda") == orden.index("izq 3") + 1 < orden.index("der 0")


def test_una_tabla_se_lee_por_filas():
    lineas = []
    for fila in range(4):
        for col, x in enumerate((60, 200, 340, 480)):
            lineas.append(_linea(f"f{fila}c{col}", [x, 100 + fila * 20, x + 40, 112 + fila * 20]))
    orden = [l[0] for l in buscable.orden_de_lectura(list(reversed(lineas)))]
    assert orden == [f"f{f}c{c}" for f in range(4) for c in range(4)]


# --- hojas acostadas --------------------------------------------------------------------
def test_una_hoja_acostada_se_lee_enderezada_y_las_cajas_vuelven_a_su_sitio():
    img = np.zeros((1000, 600, 3), dtype=np.uint8)              # alto 1000, ancho 600
    vistos = []

    def reconocer(imagen):
        vistos.append(imagen.shape[:2])
        if imagen.shape[:2] == (1000, 600):                     # la original: renglones de arriba abajo, mal leídos
            return [("txeT odasap rop le rotom", [[100, 50], [130, 50], [130, 900], [100, 900]], [], 0.40)]
        if len(vistos) == 2:                                    # girada contra el reloj: se lee bien
            return [("Texto girado", [[50, 100], [400, 100], [400, 130], [50, 130]],
                     [("Texto", [[50, 100], [200, 100], [200, 130], [50, 130]]),
                      ("girado", [[220, 100], [400, 100], [400, 130], [220, 130]])], 0.98)]
        return [("otxeT", [[50, 100], [900, 100], [900, 130], [50, 130]], [], 0.30)]    # hacia el otro lado: de cabeza

    lineas = buscable.leer_con_cajas(img, reconocer)
    assert vistos == [(1000, 600), (600, 1000), (600, 1000)]
    texto, poli, palabras, nota = lineas[0]
    assert texto == "Texto girado" and nota == 0.98
    # np.rot90(k=1): el punto (x', y') de la girada es (ancho - 1 - y', x') en la original
    assert poli == [[499, 50], [499, 400], [469, 400], [469, 50]]
    assert palabras[0] == ("Texto", [[499, 50], [499, 200], [469, 200], [469, 50]])
    # Y la capa la escribe de arriba abajo, dentro de esa franja
    doc = fitz.open()
    page = doc.new_page(width=600, height=1000)
    capa_texto.capa_de_texto(page, lineas, 1.0)
    w, g = page.get_text("words")
    assert w[4] == "Texto" and 468 <= w[0] and w[2] <= 500 and w[1] == pytest.approx(50, abs=1) and w[3] == pytest.approx(200, abs=1)
    assert g[4] == "girado" and g[1] == pytest.approx(220, abs=1) and g[3] == pytest.approx(400, abs=1)


def test_una_hoja_derecha_no_se_vuelve_a_leer():
    llamadas = []

    def reconocer(imagen):
        llamadas.append(1)
        return lineas_de()
    assert len(buscable.leer_con_cajas(np.zeros((100, 100, 3), dtype=np.uint8), reconocer)) == 2 and llamadas == [1]


# --- el trabajo completo, con un motor de mentira ----------------------------------------
class MotorDeCajas:
    """En lugar del proceso del motor: 'lee' siempre los mismos renglones, con sus cajas."""

    def __init__(self):
        self.modo = None
        self.gpu_fallida = False
        self.on_estado = None
        self.imagenes = 0
        self.al_predecir = None

    def esta_listo(self, modo):
        return self.modo == modo

    def asegurar(self, modo, **_):
        self.modo = modo

    def predecir(self, img, cajas=False, **_):
        self.imagenes += 1
        if self.al_predecir:
            self.al_predecir(self.imagenes)
        assert cajas
        return lineas_de()

    def vaciar_cache(self):
        pass

    def cerrar(self):
        pass


@pytest.fixture
def motor(monkeypatch):
    falso = MotorDeCajas()
    monkeypatch.setattr(ocr, "motor", falso)
    return falso


TEXTO_LARGO = "Esta pagina trae texto real, de sobra para no pasar por el motor de OCR. " * 4


def crear_pdf(tmp_path, paginas, nombre="escaneo.pdf", clave=None):
    """'t' = página con texto real; 'e' = página que solo trae un dibujo (hace de escaneo)."""
    ruta = tmp_path / nombre
    with fitz.open() as doc:
        for tipo in paginas:
            page = doc.new_page()
            if tipo == "t":
                page.insert_textbox(fitz.Rect(40, 40, 560, 400), TEXTO_LARGO)
            else:
                page.draw_rect(fitz.Rect(40, 40, 555, 800), color=(0, 0, 0), fill=(0.95, 0.95, 0.95))
        if clave:
            doc.save(ruta, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=clave, owner_pw=clave)
        else:
            doc.save(ruta)
    return str(ruta)


def test_solo_las_paginas_escaneadas_reciben_texto(motor, ctx, tmp_path):
    ruta = crear_pdf(tmp_path, "tet")
    ok, msg = buscable.hacer_buscable(ruta, ocr.OpcionesOCR(), ctx)
    assert ok and msg == " ✅ PDF buscable (Motor: RapidOCR CPU · 1 pág. con texto nuevo · 2 ya lo traían)", msg
    assert motor.imagenes == 1
    with fitz.open(str(tmp_path / "escaneo_buscable.pdf")) as hecho, fitz.open(ruta) as original:
        assert len(hecho) == 3
        assert hecho[0].get_text() == original[0].get_text() and hecho[2].get_text() == original[2].get_text()
        assert "Contrato de servicios" in hecho[1].get_text() and len(hecho[1].search_for("cigüeña")) == 1
        assert hecho[1].get_pixmap(dpi=50).samples == original[1].get_pixmap(dpi=50).samples
    with fitz.open(ruta) as original:
        assert original[1].get_text().strip() == ""         # el original no se toca


def test_un_pdf_que_ya_tiene_texto_no_crea_nada(motor, ctx, tmp_path):
    ok, msg = buscable.hacer_buscable(crear_pdf(tmp_path, "tt"), ocr.OpcionesOCR(), ctx)
    assert ok and "Ya tenía texto" in msg and motor.imagenes == 0
    assert os.listdir(tmp_path) == ["escaneo.pdf"]


def test_no_pisa_un_buscable_anterior(motor, ctx, tmp_path):
    ruta = crear_pdf(tmp_path, "e")
    (tmp_path / "escaneo_buscable.pdf").write_bytes(b"de antes")
    assert buscable.hacer_buscable(ruta, ocr.OpcionesOCR(), ctx)[0]
    assert (tmp_path / "escaneo_buscable.pdf").read_bytes() == b"de antes"
    assert len([f for f in os.listdir(tmp_path) if "buscable" in f]) == 2


def test_saltar_no_deja_archivo(motor, ctx, tmp_path):
    motor.al_predecir = lambda _n: setattr(ctx.lote, "saltar", True)
    ok, msg = buscable.hacer_buscable(crear_pdf(tmp_path, "ee"), ocr.OpcionesOCR(), ctx)
    assert not ok and msg.startswith("CANCELADO") and os.listdir(tmp_path) == ["escaneo.pdf"]


def test_con_contrasena_lo_dice_claro(motor, ctx, tmp_path):
    ok, msg = buscable.hacer_buscable(crear_pdf(tmp_path, "e", clave="1234"), ocr.OpcionesOCR(), ctx)
    assert not ok and msg.startswith("Tiene contraseña") and os.listdir(tmp_path) == ["escaneo.pdf"]


def test_archivo_que_no_existe_o_danado(motor, ctx, tmp_path):
    assert buscable.hacer_buscable(str(tmp_path / "no.pdf"), ocr.OpcionesOCR(), ctx) == (False, "Archivo movido o no existe")
    (tmp_path / "roto.pdf").write_bytes(b"no es un pdf")
    ok, msg = buscable.hacer_buscable(str(tmp_path / "roto.pdf"), ocr.OpcionesOCR(), ctx)
    assert not ok and msg.startswith("Error") and os.listdir(tmp_path) == ["roto.pdf"]


def test_sin_texto_detectado(motor, ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(motor, "predecir", lambda img, cajas=False, **_: [])
    assert buscable.hacer_buscable(crear_pdf(tmp_path, "e"), ocr.OpcionesOCR(), ctx) == (False, "No se detectó texto")
    assert os.listdir(tmp_path) == ["escaneo.pdf"]


def test_una_imagen_sale_como_pdf_de_una_hoja(motor, ctx, tmp_path):
    ruta = str(tmp_path / "foto.png")
    cv2.imwrite(ruta, np.full((1754, 1240, 3), 255, dtype=np.uint8))      # una hoja A4 a 150 px por pulgada, sin DPI declarado
    ok, msg = buscable.hacer_buscable(ruta, ocr.OpcionesOCR(), ctx)
    assert ok and "1 pág. con texto nuevo" in msg, msg
    with fitz.open(str(tmp_path / "foto_buscable.pdf")) as hecho:
        assert len(hecho) == 1 and hecho[0].rect.width == pytest.approx(1240 * 72 / 200, abs=0.5)
        assert len(hecho[0].get_images()) == 1 and "niño y cigüeña" in hecho[0].get_text()


def test_una_capa_fuera_de_sitio_se_avisa(motor, ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(buscable, "comprobar_capa", lambda _p, escritas: (len(escritas), len(escritas), 99.0))
    ok, msg = buscable.hacer_buscable(crear_pdf(tmp_path, "e"), ocr.OpcionesOCR(), ctx)
    assert ok and msg.endswith("⚠️ revisa la alineación en pág. 1")


# --- con RapidOCR de verdad: de un escaneo generado a un PDF donde se puede buscar ------
def test_rapidocr_de_verdad_deja_cada_palabra_sobre_la_suya(ctx, tmp_path):
    with fitz.open() as fuente:
        page = fuente.new_page()
        page.insert_text((60, 80), "Informe de resultados", fontsize=20, fontname="hebo")
        page.insert_textbox(fitz.Rect(60, 110, 540, 300),
                            "El veloz murciélago hindú comía feliz cardillo y kiwi. La cigüeña tocaba el saxofón "
                            "detrás del palenque de paja. Total del año 2026: $1,234.50 con impuestos.", fontsize=12, fontname="tiro")
        verdad = {w[4]: w[:4] for w in page.get_text("words")}
        pix = page.get_pixmap(dpi=200)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        ok_jpg, jpg = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
    ruta = tmp_path / "escaneado.pdf"
    with fitz.open() as doc:
        # Guardado girado y con /Rotate que lo endereza, como lo dejan muchos escáneres
        girada = cv2.imencode(".jpg", np.ascontiguousarray(np.rot90(cv2.imdecode(jpg, cv2.IMREAD_COLOR), k=1)))[1]
        page = doc.new_page(width=842, height=595)
        page.insert_image(page.rect, stream=girada.tobytes())
        page.set_rotation(90)
        doc.save(ruta)
    try:
        ok, msg = buscable.hacer_buscable(str(ruta), ocr.OpcionesOCR(), ctx)
        assert ok and "RapidOCR CPU" in msg and "⚠️" not in msg, msg
    finally:
        ocr.motor.descargar()
    with fitz.open(str(tmp_path / "escaneado_buscable.pdf")) as hecho:
        page = hecho[0]
        leidas = {w[4]: como_se_ve(page, w) for w in page.get_text("words")}
        comunes = [p for p in verdad if p in leidas]
        assert len(comunes) >= len(verdad) * 0.85, (sorted(verdad), sorted(leidas))
        for palabra in comunes:
            v, l = verdad[palabra], leidas[palabra]
            centro = abs((v[0] + v[2]) / 2 - (l[0] + l[2]) / 2), abs((v[1] + v[3]) / 2 - (l[1] + l[3]) / 2)
            assert centro[0] < 4 and centro[1] < 4, (palabra, v, l)
        encontrada = page.search_for("murciélago")
        assert len(encontrada) == 1


# --- la página ------------------------------------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch, motor):
    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base
    from deus_machina.ui.paginas import ocr as m
    from deus_machina.ui.tema import motor as tema
    guardado = {}
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.guardado = guardado
    p.reportes = []
    monkeypatch.setattr(base, "mostrar_resumen", lambda _v, report, *_a: p.reportes.append(report))
    yield p
    p.detener_todo()


def test_elegir_pdf_buscable_cambia_el_boton_y_quita_lo_de_unir(pagina):
    from deus_machina.ui.paginas import ocr as m
    assert pagina.s_formato.valor() == m.TXT and pagina.panel.btn_iniciar.text() == "EXTRAER TEXTO"
    assert not pagina.chk_unir.isHidden()
    pagina.s_formato.fijar(m.BUSCABLE, emitir=True)
    assert pagina.panel.btn_iniciar.text() == "HACER BUSCABLE" and pagina.chk_unir.isHidden() and pagina.lbl_orden.isHidden()
    assert pagina.guardado == {"ocr_formato": m.BUSCABLE} and "se ve igual" in pagina.lbl_formato.text()
    pagina.s_formato.fijar(m.TXT, emitir=True)
    pagina.chk_unir.setChecked(True)
    assert not pagina.chk_unir.isHidden() and not pagina.lbl_orden.isHidden()


def test_el_formato_elegido_se_recuerda(qtbot, qapp, monkeypatch, motor):
    from deus_machina.nucleo import config
    from deus_machina.ui.paginas import ocr as m
    monkeypatch.setattr(config, "leer", lambda: {"ocr_formato": m.BUSCABLE, "ocr_unir": True})
    monkeypatch.setattr(config, "guardar", lambda **_k: None)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    assert p.s_formato.valor() == m.BUSCABLE and p.panel.btn_iniciar.text() == "HACER BUSCABLE" and p.chk_unir.isHidden()
    p.detener_todo()


def test_el_lote_en_pdf_buscable(pagina, motor, qtbot, tmp_path):
    from deus_machina.ui.paginas import ocr as m
    a, b = crear_pdf(tmp_path, "e", "uno.pdf"), crear_pdf(tmp_path, "t", "dos.pdf")
    pagina.chk_unir.setChecked(True)                    # con PDF buscable no aplica: no debe salir ningún .txt
    pagina.s_formato.fijar(m.BUSCABLE, emitir=True)
    pagina.recibir_archivos([a, b])
    pagina.iniciar()
    assert not pagina.s_formato.isEnabled()
    qtbot.waitUntil(lambda: pagina.lote is None, timeout=30000)
    assert sorted(os.listdir(tmp_path)) == ["dos.pdf", "uno.pdf", "uno_buscable.pdf"]
    assert any("PDF buscable (Motor: RapidOCR CPU" in r for r in pagina.reportes[0])
    assert any("Ya tenía texto" in r for r in pagina.reportes[0]) and pagina.s_formato.isEnabled()
    assert pagina.panel.lbl_estado.text() == "COMPLETADO"
