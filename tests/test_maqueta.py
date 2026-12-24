"""Cómo se arma una hoja: columnas, párrafos, encabezados, figuras, tablas y lo que lee el OCR; y su paso a Word."""
import statistics
import zipfile

import pymupdf as fitz
import numpy as np
import pytest

from deus_machina.servicios import maqueta, maqueta_figuras, pdf_word
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.maqueta import Trozo

TEXTO = ("La envoltura del remanente se expande sin frenarse y conserva la forma que tenía en las primeras imágenes. "
         "Medimos su velocidad en cada punto y la comparamos con un modelo sencillo, que explica bien lo que se ve. ")


def trozo(texto, x0, x1, base, tam=10.0, negrita=False, invisible=False):
    e = (negrita, False, tam, 0, "Arial", "", False)
    return Trozo((x0, base - tam * 0.8, x1, base + tam * 0.22), base, tam, [(texto, e, x0, x1)], invisible=invisible)


def ruido(ancho=60, alto=40):
    datos = np.random.default_rng(3).integers(0, 255, (alto, ancho, 3), dtype=np.uint8)
    return fitz.Pixmap(fitz.csRGB, ancho, alto, datos.tobytes(), False)


def articulo(ruta, hojas=3):
    """Un artículo a dos columnas: encabezado que se repite, número de página abajo y una figura a todo lo ancho."""
    with fitz.open() as doc:
        for n in range(hojas):
            p = doc.new_page()
            p.insert_text((230, 40), "Revista de Pruebas, 694 (2025)", fontsize=9)
            for x in (50, 310):
                p.insert_textbox(fitz.Rect(x, 100, x + 235, 360), TEXTO * 4, fontsize=10, fontname="tiro", align=fitz.TEXT_ALIGN_JUSTIFY)
            p.draw_rect(fitz.Rect(60, 400, 540, 600), color=(0, 0, 0))
            for k in range(60):                                     # la curva de una gráfica
                p.draw_line((60 + k * 8, 500 + 80 * np.sin(k / 5)), (68 + k * 8, 500 + 80 * np.sin((k + 1) / 5)), color=(0, 0, 1))
            p.insert_text((280, 595), "Tiempo", fontsize=8)
            p.insert_textbox(fitz.Rect(60, 620, 540, 660), f"Fig. {n + 1}. Curva de luz de la nova en la banda azul, medida cada noche.", fontsize=9)
            p.insert_text((280, 810), f"página {n + 1}", fontsize=9)
        doc.save(ruta)
    return str(ruta)


# --- párrafos y columnas -----------------------------------------------------------------------
def test_las_columnas_se_leen_una_y_luego_la_otra(tmp_path):
    with fitz.open(articulo(tmp_path / "a.pdf", 1)) as doc:
        trozos = maqueta.trozos_de_pagina(doc[0])
    cuerpo = [t for t in trozos if 90 < t.base < 365]
    b, = maqueta.bandas(cuerpo)
    assert len(b.columnas) == 2
    for x0, x1, es in b.columnas:
        ps = maqueta.parrafos(maqueta.renglones(es), x0, x1)
        assert len(ps) == 1 and ps[0].alineacion == "justificado"
        assert ps[0].texto.split() == (TEXTO * 4).split()


def test_una_tabla_de_dos_columnas_no_son_columnas_de_texto():
    filas = [t for k in range(8) for t in (trozo(f"Concepto {k}", 60, 120, 100 + k * 14), trozo("$1,250.00", 400, 445, 100 + k * 14))]
    assert [len(b.columnas) for b in maqueta.bandas(filas)] == [1]


def test_la_vineta_y_su_texto_van_con_tabulador_y_sangria():
    t1, t2 = trozo("2.1.", 60, 78, 100), trozo("El organizador entrega el número a quien se presente con su", 96, 400, 100)
    t3 = trozo("identificación oficial.", 96, 200, 113)
    p, = maqueta.parrafos(maqueta.renglones([t1, t2, t3]), 60, 402)
    assert p.texto == "2.1.\tEl organizador entrega el número a quien se presente con su identificación oficial."
    assert p.cuerpo == pytest.approx(36) and p.sangria == pytest.approx(36) and p.primera == pytest.approx(-36)


def test_los_renglones_sin_fuente_conocida_no_se_enciman():
    """Pasaba con el OCR: sin nombre de fuente se tomaban por símbolos de fórmula y dos renglones quedaban en uno."""
    assert len(maqueta.renglones([trozo("Primer renglón", 60, 200, 100, 11), trozo("Segundo renglón", 60, 200, 114, 11)])) == 2


@pytest.mark.parametrize("a, b, junta", [("espacio-", "temporal", "espacio-temporal"), ("investi-", "gación", "investigación")])
def test_el_guion_al_final_del_renglon(a, b, junta):
    palabras = maqueta.vocabulario(["la evolución espacio-temporal", "otra investigación"])
    filas = maqueta.renglones([trozo("Aquí hablamos de la forma y de su " + a, 60, 300, 100), trozo(b + " completa.", 60, 150, 112)])
    p, = maqueta.parrafos(filas, 60, 300, palabras)
    assert junta in p.texto


def test_el_encabezado_que_se_repite_no_es_parte_del_texto(tmp_path):
    with fitz.open(articulo(tmp_path / "a.pdf", 3)) as doc:
        hojas = [(p.rect.height, maqueta.trozos_de_pagina(p)) for p in doc]
    for (cabeza, pie), (_alto, trozos) in zip(maqueta.encabezados(hojas), hojas):
        assert [t.texto for t in trozos if id(t) in cabeza] == ["Revista de Pruebas, 694 (2025)"]
        assert [t.texto[:6] for t in trozos if id(t) in pie] == ["página"]


def test_si_la_hoja_solo_dice_eso_no_es_encabezado():
    hojas = [(842, [trozo(f"Diploma {n}", 60, 200, 60)]) for n in range(4)]
    assert maqueta.encabezados(hojas) == [(set(), set())] * 4


def test_el_subrayado_es_del_texto_y_no_una_raya():
    t = trozo("Ver el reglamento completo", 60, 200, 100)
    quedan = maqueta.subrayar([t], [((78, 101.5, 200, 102), (0, 0, 0)), ((50, 300, 500, 300.5), (0, 0, 0))])
    assert len(quedan) == 1 and quedan[0][0][1] == 300
    assert [(texto, e[6]) for texto, e, _a, _b in t.tramos] == [("Ver ", False), ("el reglamento completo", True)]


# --- lo que lee el OCR -------------------------------------------------------------------------
def test_el_ocr_queda_parejo():
    """Cada caja del OCR sale de otro alto: con la letra igual, el tamaño y las orillas tienen que quedar iguales."""
    rng = np.random.default_rng(1)
    renglones = [(f"Renglón {k} del escaneo con bastante texto", 60 + rng.uniform(-1.5, 1.5), 100 + k * 15 + rng.uniform(-1, 1),
                  400 + rng.uniform(-1.5, 1.5), 112 + k * 15 + rng.uniform(-1, 1)) for k in range(10)]
    renglones.append(("TÍTULO", 60, 40, 200, 66))
    ts = maqueta.trozos_de_ocr(renglones)
    assert len({t.tam for t in ts}) == 2 and max(ts, key=lambda t: t.tam).texto == "TÍTULO"
    assert len({round(t.x0, 3) for t in ts}) == 1
    cuerpo = [t for t in ts if t.texto != "TÍTULO"]
    p, = maqueta.parrafos(maqueta.renglones(cuerpo), 60, 400)
    assert len(p.renglones) == 10


def test_el_ocr_palabra_por_palabra_se_junta_en_renglones_pero_no_brinca_de_columna():
    ts = [trozo(p, x, x + 30, 100 + d, 8 + d, invisible=True) for p, x, d in (("El ", 60, 0), ("cliente ", 98, 1), ("firma", 136, 0.5))]
    ts.append(trozo("Otra columna", 300, 360, 100.5, 8, invisible=True))
    assert [t.texto for t in maqueta.emparejar(ts)] == ["El cliente firma", "Otra columna"] or \
        [t.texto for t in maqueta.emparejar(ts)] == ["Otra columna", "El cliente firma"]


# --- figuras y tablas --------------------------------------------------------------------------
def test_la_grafica_sale_entera_con_sus_letreros_y_sin_su_pie(tmp_path):
    with fitz.open(articulo(tmp_path / "a.pdf", 1)) as doc:
        h = pdf_word.analizar(doc[0], maqueta.trozos_de_pagina(doc[0]))
    piezas = [e for b in h.bandas for _a, _b, es in b.columnas for e in es]
    fig, = [e for e in piezas if isinstance(e, maqueta_figuras.Zona)]
    assert fig.tipo == "figura" and fig.x0 == pytest.approx(60, abs=2) and fig.y1 == pytest.approx(600, abs=2)
    textos = [p.texto for p in piezas if isinstance(p, maqueta.Parrafo)]
    assert "Tiempo" not in textos and any(t.startswith("Fig. 1. Curva") for t in textos)


def test_la_tabla_de_un_solo_renglon_y_las_celdas_con_color(tmp_path):
    with fitz.open() as doc:
        p = doc.new_page()
        for c in range(4):
            p.draw_rect(fitz.Rect(60 + c * 100, 100, 160 + c * 100, 130), color=(0, 0, 0), fill=(1, 0.8, 0.6) if c == 0 else None)
            p.insert_text((70 + c * 100, 120), f"Dato {c}", fontsize=10)
        z, = maqueta_figuras.tablas(p, maqueta.trozos_de_pagina(p), maqueta_figuras.Dibujos(p), [])
    assert maqueta_figuras.filas_de_texto(z) == [["Dato 0", "Dato 1", "Dato 2", "Dato 3"]]
    assert [bool(c.color) for c in sorted(z.datos[2], key=lambda c: c.columna)] == [True, False, False, False]


# --- a Word --------------------------------------------------------------------------------------
def _xml(ruta, parte="word/document.xml"):
    with zipfile.ZipFile(ruta) as z:
        return z.read(parte).decode()


def test_el_word_del_articulo_lleva_columnas_encabezado_y_numero_de_pagina(tmp_path, ctx):
    from docx import Document
    assert pdf_word.pdf_a_word(articulo(tmp_path / "articulo.pdf"), Destino(), ctx) == "¡Listo! articulo.docx (3 págs.)"
    d = Document(str(tmp_path / "articulo.docx"))
    largos = [p for p in d.paragraphs if len(p.text) > 300]
    assert len(largos) == 6 and all(p.text.split() == (TEXTO * 4).split() for p in largos)      # dos por hoja, enteros
    assert len(d.inline_shapes) == 3
    assert not any("Revista de Pruebas" in p.text for p in d.paragraphs)
    assert "Revista de Pruebas" in d.sections[0].header.paragraphs[0].text
    assert "PAGE" in d.sections[0].footer._element.xml                      # el número lo pone Word
    assert _xml(tmp_path / "articulo.docx").count('w:type="column"') == 3


def test_la_hoja_girada_y_la_hoja_en_blanco(tmp_path, ctx):
    from docx import Document
    with fitz.open() as doc:
        p = doc.new_page()
        p.insert_text((100, 742), "Esta hoja va girada", fontsize=12, rotate=90)
        p.set_rotation(90)
        doc.new_page()
        doc.save(tmp_path / "girada.pdf")
    assert pdf_word.pdf_a_word(str(tmp_path / "girada.pdf"), Destino(), ctx) == "¡Listo! girada.docx (2 págs.)"
    d = Document(str(tmp_path / "girada.docx"))
    assert [p.text for p in d.paragraphs if p.text.strip()] == ["Esta hoja va girada"]
    assert (round(d.sections[0].page_width.pt), round(d.sections[0].page_height.pt)) == (842, 595)
    assert len(d.inline_shapes) == 0


def test_el_membrete_va_detras_del_texto_en_el_encabezado(tmp_path, ctx):
    from docx import Document
    fondo = ruido(120, 160)
    with fitz.open() as doc:
        for n in range(3):
            p = doc.new_page()
            p.insert_image(p.rect, pixmap=fondo, keep_proportion=False)
            p.insert_textbox(fitz.Rect(60, 150, 535, 500), f"Convocatoria, parte {n}. " + TEXTO * 3, fontsize=11)
        doc.save(tmp_path / "membrete.pdf")
    pdf_word.pdf_a_word(str(tmp_path / "membrete.pdf"), Destino(), ctx)
    d = Document(str(tmp_path / "membrete.docx"))
    assert [p.text[:20] for p in d.paragraphs if p.text.strip()] == [f"Convocatoria, parte {n}"[:20] for n in range(3)]
    assert 'behindDoc="1"' in d.sections[0].header._element.xml and len(d.inline_shapes) == 0


def test_los_margenes_espejo_de_un_libro():
    hojas = [(600, 800, 80 if n % 2 else 50, 550 if n % 2 else 520) for n in range(10)]
    hojas[4] = (600, 800, 200, 300)                                 # una hoja con poco texto toma los del documento
    m = maqueta.margenes(hojas)
    assert m[1] == (80, 550) and m[2] == (50, 520) and m[4][0] in (50, 80) and m[4][1] in (520, 550)
    assert statistics.mean(a for a, _b in m) < 80
