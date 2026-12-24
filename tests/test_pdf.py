"""PDF: unir, dividir, convertir y comprimir con las mismas salidas que la 3.1."""
import os

import pytest

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios import pdf
from deus_machina.servicios.lotes import Destino

A = "documento.pdf"
B = "documento con acentuación.pdf"
JPG = "imagen.jpg"


def paginas(ruta):
    with fitz.open(ruta) as d:
        return d.page_count


def test_unir(copia, ctx):
    a, b = copia(A), copia(B)
    msg = pdf.unir([a, b], False, False, Destino(), ctx)
    assert "Unido_Completo.pdf" in msg
    assert paginas(os.path.join(os.path.dirname(a), "Unido_Completo.pdf")) == paginas(a) + paginas(b)


def test_unir_a4(copia, ctx):
    a = copia(A)
    pdf.unir([a], True, True, Destino("sub", "PDF_UNIDOS"), ctx)
    with fitz.open(os.path.join(os.path.dirname(a), "PDF_UNIDOS", "Unido_Completo.pdf")) as d:
        assert round(d[0].rect.width) == 842


def test_falta_archivo(ctx):
    with pytest.raises(pdf.ErrorPDF):
        pdf.unir([r"C:\no\existe.pdf"], False, False, Destino(), ctx)


def test_dividir(copia, ctx):
    a = copia(A)
    pdf.dividir("1", a, Destino(), ctx)
    assert paginas(os.path.splitext(a)[0] + "_extracto.pdf") == 1


@pytest.mark.parametrize("texto,total,esperado", [("1-3, 5", 9, [0, 1, 2, 4]), ("5, 1-2", 9, [0, 1, 4]), (" 2 ", 3, [1])])
def test_paginas(texto, total, esperado):
    assert pdf.interpretar_paginas(texto, total) == esperado


@pytest.mark.parametrize("texto", ["9", "0", "3-1", "1-99", "abc", "a-b", " , "])
def test_paginas_invalidas(texto):
    with pytest.raises(pdf.ErrorPDF):
        pdf.interpretar_paginas(texto, 5)


def test_imagenes_a_pdf(copia, ctx):
    j = copia(JPG)
    msg = pdf.imagenes_a_pdf([j], {"a4": True, "margen": True, "dpi": 150}, Destino(), ctx)
    assert "PDF creado" in msg
    with fitz.open(os.path.join(os.path.dirname(j), "Imagenes_Unidas.pdf")) as d:
        assert round(d[0].rect.width) == 595


def test_pdf_a_imagenes(copia, ctx):
    a = copia(A)
    msg = pdf.pdf_a_imagenes(a, "jpg", Destino(), ctx)
    assert "300 DPI" in msg
    base = os.path.splitext(a)[0]
    assert os.path.exists(f"{base}_pag001.jpg")


def test_comprimir(copia, ctx):
    a = copia("documento con imágenes.pdf")
    reporte = pdf.comprimir([a], pdf.NIVELES_COMPRESION[3], Destino(), ctx)
    assert len(reporte) == 1
    assert "✅" in reporte[0] or "OMITIDO" in reporte[0], reporte[0]


def test_estimacion(copia):
    assert "Estimado" in pdf.estimar_compresion([copia(A)], pdf.NIVELES_COMPRESION[1])
