"""Reparar: decir qué es de verdad lo que no es un PDF, notar las partes dañadas y rescatar las páginas de uno cortado."""
import io
import os
import re
import zipfile

import pymupdf as fitz
import pytest
from PIL import Image, ImageDraw

from deus_machina.servicios import pdf_extra, pdf_rescate as R
from deus_machina.servicios.lotes import Destino


def _imagen(formato):
    img = Image.new("RGB", (120, 80), (30, 120, 200))
    ImageDraw.Draw(img).ellipse((20, 10, 90, 70), fill=(250, 220, 40))
    b = io.BytesIO()
    img.save(b, format=formato)
    return b.getvalue()


def _zip(*nombres):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in nombres:
            z.writestr(n, "x")
    return b.getvalue()


def _doc(n=6, **guardar):
    with fitz.open() as d:
        for i in range(n):
            p = d.new_page(width=420 + i, height=595)
            for k in range(20):
                p.insert_text((40, 60 + k * 20), f"Pagina {i + 1}, renglon {k + 1} con texto de prueba")
        return d.tobytes(**guardar)


CASOS = {"jpg": (_imagen("JPEG"), "imagen JPG"), "png": (_imagen("PNG"), "imagen PNG"), "gif": (_imagen("GIF"), "imagen GIF"),
         "bmp": (_imagen("BMP"), "imagen BMP"), "tif": (_imagen("TIFF"), "imagen TIFF"), "webp": (_imagen("WEBP"), "imagen WEBP"),
         "svg": (b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="9" height="9"/></svg>',
                 "imagen SVG")}
OTROS = {"docx": (_zip("[Content_Types].xml", "word/document.xml"), "Word"), "xlsx": (_zip("xl/workbook.xml"), "Excel"),
         "pptx": (_zip("ppt/presentation.xml"), "PowerPoint"), "zip": (_zip("a.txt"), "ZIP"),
         "html": (b"<!DOCTYPE html><html><body>404</body></html>", "página web"), "txt": ("hola, qué tal: ñandú".encode(), "archivo de texto"),
         "txt_ansi": ("hola, qué tal: ñandú".encode("cp1252"), "archivo de texto"), "vacio": (b"", "vacío"), "ceros": (bytes(9000), "ceros"),
         "mp4": (b"\0\0\0\x18ftypisom" + bytes(range(200)), "video"), "exe": (b"MZ\x90\0" + bytes(300), "programa de Windows"),
         "mkv": (b"\x1aE\xdf\xa3" + bytes(99), "video"), "doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600), "Office antiguo")}


@pytest.mark.parametrize("nombre", list(OTROS))
def test_lo_que_no_es_un_pdf_se_dice_y_no_se_crea_nada(tmp_path, ctx, nombre):
    datos, que = OTROS[nombre]
    (tmp_path / "factura.pdf").write_bytes(datos)
    reporte = pdf_extra.reparar([str(tmp_path / "factura.pdf")], Destino(), ctx, lambda _f: pytest.fail("no es una imagen"))
    assert reporte[0].startswith("factura: ❌ No es un PDF: es ") and que in reporte[0], reporte
    assert os.listdir(tmp_path) == ["factura.pdf"]


@pytest.mark.parametrize("nombre", list(CASOS))
def test_una_imagen_llamada_pdf_se_ofrece_convertir(tmp_path, ctx, nombre, qapp):
    datos, que = CASOS[nombre]
    ruta = tmp_path / "foto.pdf"
    ruta.write_bytes(datos)
    preguntas = []
    reporte = pdf_extra.reparar([str(ruta)], Destino(), ctx, lambda f: preguntas.append(f))          # contesta que no
    assert preguntas == [[("foto.pdf", f"una {que}")]]
    assert que in reporte[0] and "No se creó ninguna copia" in reporte[0] and os.listdir(tmp_path) == ["foto.pdf"]
    reporte = pdf_extra.reparar([str(ruta)], Destino(), ctx, lambda _f: True)
    assert "se convirtió a PDF" in reporte[0], reporte
    with fitz.open(str(tmp_path / "foto_convertido.pdf")) as d:
        assert d.is_pdf and d.page_count == 1 and len(d[0].get_images()) == 1
    assert ruta.read_bytes() == datos


def test_varias_imagenes_se_preguntan_una_sola_vez(tmp_path, ctx):
    for i in range(3):
        (tmp_path / f"f{i}.pdf").write_bytes(CASOS["jpg"][0])
    (tmp_path / "bueno.pdf").write_bytes(_doc(2))
    veces = []
    rutas = [str(tmp_path / n) for n in ("f0.pdf", "bueno.pdf", "f1.pdf", "f2.pdf")]
    reporte = pdf_extra.reparar(rutas, Destino(), ctx, lambda f: veces.append(len(f)) or True)
    assert veces == [3] and "No tenía daños" in reporte[1] and sum("se convirtió" in r for r in reporte) == 3


@pytest.mark.parametrize("guardar", [{}, {"garbage": 4, "deflate": True}, {"use_objstms": True, "deflate": True}])
@pytest.mark.parametrize("parte", [0.4, 0.75])
def test_un_pdf_cortado_recupera_las_paginas_que_quedaron(tmp_path, ctx, guardar, parte):
    datos = _doc(12, **guardar)
    if guardar.get("use_objstms") and parte < 0.7:
        pytest.skip("la lista de páginas va al final: con tan poco no queda ninguna")
    ruta = tmp_path / "cortado.pdf"
    ruta.write_bytes(datos[:int(len(datos) * parte)])
    reporte = pdf_extra.reparar([str(ruta)], Destino(), ctx)
    if "No se pudo recuperar" in reporte[0]:
        assert guardar.get("use_objstms"), reporte
        return
    n = int(re.search(r"(\d+) págs?\.", reporte[0])[1])
    assert "le falta una parte" in reporte[0] and n >= int(12 * parte) - 2, reporte
    with fitz.open(str(tmp_path / "cortado_reparado.pdf")) as d:
        assert d.page_count == n and not d.is_repaired
        for i, p in enumerate(d):
            assert f"Pagina {i + 1}, renglon 1 " in p.get_text() and p.rect.width == 420 + i       # en orden y a su tamaño
            assert i == n - 1 or f"Pagina {i + 1}, renglon 20" in p.get_text()                     # solo a la última le falta algo


def test_rearmar_uno_entero_deja_lo_mismo(tmp_path):
    ruta = tmp_path / "doc.pdf"
    ruta.write_bytes(_doc(5, use_objstms=True, deflate=True))
    datos, tenia = R.rearmar(str(ruta))
    with fitz.open(stream=datos, filetype="pdf") as d, fitz.open(str(ruta)) as o:
        assert tenia == 5 and [p.get_text() for p in d] == [p.get_text() for p in o] and not d.is_repaired


def test_las_paginas_heredan_el_tamano_y_el_orden_del_arbol(tmp_path):
    """Las medidas pueden venir de la lista de páginas (y el orden no ser el del archivo)."""
    datos = (b"%PDF-1.4\n1 0 obj\n<</Type/Pages/Count 2/Kids[4 0 R 3 0 R]/MediaBox[0 0 300 200]>>\nendobj\n"
             b"3 0 obj\n<</Type/Page/Parent 1 0 R/Contents 5 0 R/Resources<</Font<</F 6 0 R>>>>>>\nendobj\n"
             b"4 0 obj\n<</Type /Page /Parent 1 0 R /Contents [7 0 R] /Resources <</Font<</F 6 0 R>>>> >>\nendobj\n"
             b"5 0 obj\n<</Length 35>>\nstream\nBT /F 12 Tf 20 100 Td (segunda) Tj ET\nendstream\nendobj\n"
             b"6 0 obj\n<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>\nendobj\n"
             b"7 0 obj\n<</Length 35>>\nstream\nBT /F 12 Tf 20 100 Td (primera) Tj ET\nendstream\nendobj\n"
             b"8 0 obj\n<</Type/Page/Parent 1 0 R/Contents 9 0 R>>\nendobj\n9 0 obj\n<</Length 99>>\nstream\nBT /F 12")
    ruta = tmp_path / "x.pdf"
    ruta.write_bytes(datos)
    nuevo, tenia = R.rearmar(str(ruta))
    with fitz.open(stream=nuevo, filetype="pdf") as d:
        assert [p.get_text().strip() for p in d] == ["primera", "segunda"] and tenia == 2
        assert all((p.rect.width, p.rect.height) == (300, 200) for p in d)


def test_los_bytes_danados_de_una_pagina_se_notan(tmp_path, ctx):
    datos = bytearray(_doc(4, deflate=True))
    flujos = [m.start() for m in re.finditer(rb"stream\r?\n", datos) if datos[m.start() - 3:m.start()] != b"end"]
    datos[flujos[1] + 40:flujos[1] + 70] = b"\x00" * 30
    ruta = tmp_path / "golpeado.pdf"
    ruta.write_bytes(datos)
    reporte = pdf_extra.reparar([str(ruta)], Destino(), ctx)
    assert "⚠️" in reporte[0] and re.search(r"en la pág\. \d", reporte[0]) and "4 págs." in reporte[0], reporte


def test_los_pdf_sanos_no_dan_falsas_alarmas(tmp_path, ctx, muestra):
    ruta = tmp_path / "sano.pdf"
    ruta.write_bytes(_doc(3))
    assert "No tenía daños" in pdf_extra.reparar([str(ruta)], Destino(), ctx)[0]


def test_cifrado_y_cortado_no_se_inventa(tmp_path, ctx):
    with fitz.open(stream=_doc(6), filetype="pdf") as d:
        datos = d.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    ruta = tmp_path / "c.pdf"
    ruta.write_bytes(datos)
    assert R.rearmar(str(ruta)) == (None, 0)
    assert "contraseña" in pdf_extra.reparar([str(ruta)], Destino(), ctx)[0]
