# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Dividir, organizar y unir en A4 sin perder lo escrito en formularios, las notas ni los enlaces, y sin hojas escondidas."""
import os

import numpy as np
import pymupdf as fitz
import pytest

from deus_machina.servicios import pdf, pdf_editar
from deus_machina.servicios.lotes import Destino


@pytest.fixture
def lleno(tmp_path):
    """4 hojas (las dos últimas giradas) con un campo escrito, notas, enlaces a las demás hojas y a internet, e índice."""
    ruta = str(tmp_path / "lleno.pdf")
    with fitz.open() as d:
        for k in range(4):
            d.new_page(width=1000, height=1400 if k % 2 == 0 else 700).insert_text((60, 60), f"Hoja {k + 1}", fontsize=30)
        for k, p in enumerate(d):
            w = fitz.Widget()
            w.field_name, w.field_type, w.field_value = f"campo{k}", fitz.PDF_WIDGET_TYPE_TEXT, f"Escrito {k}"
            w.rect, w.text_fontsize = fitz.Rect(60, 100, 400, 140), 20
            p.add_widget(w)
            p.add_freetext_annot(fitz.Rect(60, 160, 400, 200), "Nota encima", fontsize=20)
            p.add_text_annot((500, 100), "comentario")
            p.add_ink_annot([[(450, 200), (600, 300), (700, 220)]])
            for j in range(4):
                p.insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(60, 300 + 40 * j, 200, 330 + 40 * j), "page": j, "to": fitz.Point(0, 50)})
            p.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(300, 300, 400, 330), "uri": "https://example.com/"})
            if k > 1:
                p.set_rotation(90)
        d.set_toc([[1, f"Capítulo {k + 1}", k + 1] for k in range(4)])
        d.save(ruta)
    return ruta


def _hojas_guardadas(ruta):
    with fitz.open(ruta) as d:
        return sum(d.xref_get_key(x, "Type")[1] == "/Page" for x in range(1, d.xref_length()))


def _tinta(ruta, hoja, zona):
    """Cuánto hay dibujado en esa zona como lo ven Chrome y Edge (PDFium), que piden el formulario completo."""
    pdfium = pytest.importorskip("pypdfium2")
    d = pdfium.PdfDocument(ruta)
    try:
        d.init_forms()
        img = np.asarray(d[hoja].render(scale=1).to_pil().convert("L"))
    finally:
        d.close()
    x0, y0, x1, y1 = (int(v) for v in zona)
    return int((img[y0:y1, x0:x1] < 200).sum())


def _campo(ruta, hoja):
    with fitz.open(ruta) as d:
        w, = d[hoja].widgets()
        return w.field_value, tuple(w.rect * d[hoja].rotation_matrix)


def _salida(tmp_path, nombre):
    return str(tmp_path / nombre)


def test_dividir_no_esconde_las_demas_hojas(lleno, tmp_path, ctx):
    pdf.dividir("1", lleno, Destino(), ctx)
    ruta = _salida(tmp_path, "lleno_extracto.pdf")
    assert _hojas_guardadas(ruta) == 1          # antes: 1 a la vista y las 4 adentro
    with fitz.open(ruta) as d:
        assert not any(b"Hoja 2" in (d.xref_stream(x) or b"") for x in range(1, d.xref_length()) if d.xref_is_stream(x))
        enlaces = d[0].get_links()
        assert [e["page"] for e in enlaces if e["kind"] == fitz.LINK_GOTO] == [0]
        assert [e["uri"] for e in enlaces if e["kind"] == fitz.LINK_URI] == ["https://example.com/"]
        assert d.get_toc() == [[1, "Capítulo 1", 1]]
        assert {a.type[1] for a in d[0].annots()} == {"FreeText", "Text", "Ink"}


def test_dividir_deja_ver_lo_escrito_en_el_formulario(lleno, tmp_path, ctx):
    pdf.dividir("1-2, 4", lleno, Destino(), ctx)
    ruta = _salida(tmp_path, "lleno_extracto.pdf")
    assert _hojas_guardadas(ruta) == 3
    for hoja, k in enumerate((0, 1, 3)):
        valor, zona = _campo(ruta, hoja)
        assert valor == f"Escrito {k}" and _tinta(ruta, hoja, zona) > 60


def test_organizar_deja_ver_lo_escrito_en_el_formulario(lleno, tmp_path, ctx):
    pdf_editar.organizar(lleno, [2, 0], {0: 90}, Destino(), ctx)
    ruta = _salida(tmp_path, "lleno_organizado.pdf")
    assert _hojas_guardadas(ruta) == 2
    for hoja, k in enumerate((2, 0)):
        valor, zona = _campo(ruta, hoja)
        assert valor == f"Escrito {k}" and _tinta(ruta, hoja, zona) > 60
    with fitz.open(ruta) as d:
        assert d.xref_get_key(d.pdf_catalog(), "AcroForm")[0] != "null"


@pytest.mark.parametrize("horizontal", [False, True])
def test_unir_en_a4_conserva_formularios_notas_y_enlaces(lleno, tmp_path, ctx, horizontal):
    pdf.unir([lleno, lleno], True, horizontal, Destino(), ctx)
    ruta = _salida(tmp_path, "Unido_Completo.pdf")
    ancho, alto = (842, 595) if horizontal else (595, 842)
    assert _hojas_guardadas(ruta) == 8
    with fitz.open(ruta) as d, fitz.open(lleno) as o:
        for n, p in enumerate(d):
            origen = o[n % 4]
            assert (round(p.rect.width), round(p.rect.height)) == (ancho, alto)
            escala = min(ancho / origen.rect.width, alto / origen.rect.height)
            x, y = (ancho - origen.rect.width * escala) / 2, (alto - origen.rect.height * escala) / 2
            lugar = lambda r: fitz.Rect(*(v * escala + (y if i % 2 else x) for i, v in enumerate(fitz.Rect(r))))
            # Cada cosa sigue donde estaba, a la nueva medida: el texto, los campos, las notas y los enlaces
            assert abs(p.search_for("Hoja")[0] - lugar(origen.search_for("Hoja")[0])) < 1.5
            for nuevo, viejo in zip(p.widgets(), origen.widgets()):
                assert nuevo.field_value == viejo.field_value and abs(nuevo.rect - lugar(viejo.rect)) < 1.5
            notas, antes = list(p.annots()), list(origen.annots())
            assert [a.type for a in notas] == [a.type for a in antes]
            for nueva, vieja in zip(notas, antes):
                if vieja.type[1] != "Text":         # el icono de un comentario se ve siempre del mismo tamaño
                    assert abs(nueva.rect - lugar(vieja.rect)) < 1.5, vieja.type
            assert "comentario" in [a.info["content"] for a in notas]
            enlaces = p.get_links()
            assert [e["page"] for e in enlaces if e["kind"] == fitz.LINK_GOTO] == [n // 4 * 4 + j for j in range(4)]
            assert all(0 <= e["to"].x <= ancho and 0 <= e["to"].y <= alto for e in enlaces if e["kind"] == fitz.LINK_GOTO)
            assert [e["uri"] for e in enlaces if e["kind"] == fitz.LINK_URI] == ["https://example.com/"]
    for hoja in range(8):
        assert _tinta(ruta, hoja, _campo(ruta, hoja)[1]) > 20


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
def test_unir_en_a4_no_corta_las_hojas_giradas_ni_las_recortadas(tmp_path, ctx, giro):
    """Antes, una hoja girada salía derecha pero con parte del contenido cortado."""
    ruta = str(tmp_path / "g.pdf")
    with fitz.open() as d:
        p = d.new_page(width=900, height=500)
        p.draw_rect(fitz.Rect(110, 110, 190, 160), color=(1, 0, 0), fill=(1, 0, 0))         # una esquina de lo visible
        p.draw_rect(fitz.Rect(610, 340, 690, 390), color=(0, 0, 1), fill=(0, 0, 1))         # la esquina contraria
        p.draw_rect(fitz.Rect(10, 10, 60, 60), color=(0, 1, 0), fill=(0, 1, 0))             # fuera del recorte
        p.set_cropbox(fitz.Rect(100, 100, 700, 400))
        p.set_rotation(giro)
        d.save(ruta)
    pdf.unir([ruta], True, False, Destino(), ctx)
    with fitz.open(ruta) as o, fitz.open(str(tmp_path / "Unido_Completo.pdf")) as d:
        escala = min(595 / o[0].rect.width, 842 / o[0].rect.height)
        antes = o[0].get_pixmap(matrix=fitz.Matrix(escala, escala))
        ahora = d[0].get_pixmap()
        a = np.frombuffer(antes.samples, np.uint8).reshape(antes.height, antes.width, 3)
        b = np.frombuffer(ahora.samples, np.uint8).reshape(ahora.height, ahora.width, 3)
        y, x = (b.shape[0] - a.shape[0]) // 2, (b.shape[1] - a.shape[1]) // 2
        trozo = b[y:y + a.shape[0], x:x + a.shape[1]]
        assert np.abs(trozo.astype(int) - a.astype(int)).mean() < 2.5
        verde = (b[..., 1] > 200) & (b[..., 0] < 80) & (b[..., 2] < 80)
        assert not verde.any()
