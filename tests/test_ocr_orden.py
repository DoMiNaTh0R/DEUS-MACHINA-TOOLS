"""El extractor con hojas difíciles: escaneadas un poco chuecas, a dos columnas, con tablas, exponentes y títulos con número."""
import math
import zipfile
from types import SimpleNamespace

import pymupdf as fitz
import pytest

from deus_machina.servicios.ocr import buscable, documento, motor

FRASES = ("La envoltura del remanente se expande sin frenarse y", "conserva la forma que tenía en las primeras imágenes.",
          "Medimos su velocidad en cada punto y la comparamos con", "un modelo sencillo, que explica bien lo que se ve en",
          "las dos bandas y deja fuera las estrellas del campo,", "que no se mueven entre una noche y la siguiente.")


def caja(texto, x0, y0, x1, y1, grados=0.0):
    """Un renglón del motor; con la hoja girada 'grados' alrededor de su esquina."""
    c, s = math.cos(math.radians(grados)), math.sin(math.radians(grados))
    return texto, [[x * c - y * s, x * s + y * c] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], [], 0.98


def dos_columnas(grados=0.0, renglones=24):
    """Dos columnas de renglones a la misma altura, con el canal angosto de una revista (el motor entrega de arriba abajo)."""
    salida = []
    for i in range(renglones):
        y = 200 + i * 30
        salida.append(caja(f"izquierda {i} {FRASES[i % 6]}", 100, y, 790, y + 26, grados))
        salida.append(caja(f"derecha {i} {FRASES[i % 6]}", 825, y, 1510, y + 26, grados))
    return salida


@pytest.mark.parametrize("grados", [0.0, 0.35, -0.5, 1.5])
def test_dos_columnas_escaneadas_aunque_la_hoja_venga_chueca(grados):
    lineas = dos_columnas(grados)
    bloques = documento.bloques(documento.renglones_de_cajas(lineas), (1650, 2300))
    texto = " ".join(b[1] for b in bloques)
    lugares = [texto.index(f"izquierda {i} ") for i in range(24)] + [texto.index(f"derecha {i} ") for i in range(24)]
    assert lugares == sorted(lugares)
    # y también en el .txt, que va renglón por renglón
    salida = documento.a_texto(buscable.orden_de_lectura(lineas)).split("\n")
    assert [r.split()[0] for r in salida] == ["izquierda"] * 24 + ["derecha"] * 24


def test_una_hoja_derecha_no_se_mueve():
    lineas = [caja(f, 100, 100 + i * 30, 900, 126 + i * 30) for i, f in enumerate(FRASES)]
    assert documento.renglones_de_cajas(lineas)[2] == (FRASES[2], 100, 160, 900, 186)


def test_una_tabla_escaneada_sale_como_tabla():
    lineas = [caja("Se sugiere consultar los horarios límite por kilómetro:", 100, 100, 900, 126)]
    for i, (a, b) in enumerate([("KM", "RETAGUARDIA"), ("1", "07:19:00"), ("2", "07:28:00"), ("3", "07:37:00")]):
        y = 180 + i * 34
        lineas += [caja(a, 300, y, 300 + 14 * len(a), y + 26), caja(b, 560, y, 560 + 14 * len(b), y + 26)]
    bloques = documento.bloques(documento.renglones_de_cajas(lineas), (1200, 900))
    tabla = [b for b in bloques if b[0] == documento.TABLA]
    assert len(tabla) == 1 and tabla[0].filas == [["KM", "RETAGUARDIA"], ["1", "07:19:00"], ["2", "07:28:00"], ["3", "07:37:00"]]
    assert "| 2 | 07:28:00 |" in documento.a_markdown([(1, bloques)])
    assert "2\t07:28:00" in documento.a_texto(lineas)


def test_los_titulos_con_numero_de_un_escaneo_y_las_listas_no():
    def _hoja(textos):
        return documento.renglones_de_cajas([caja(t, 100, 100 + i * 30, 100 + 13 * len(t), 126 + i * 30) for i, t in enumerate(textos)])
    texto = [f"{a} {b}"[:62] for a, b in zip(FRASES, FRASES[1:])]
    bloques = documento.bloques(_hoja(["2. Observaciones", "2.1. Datos del telescopio", *texto]))
    assert [b[0] for b in bloques[:3]] == [documento.SUBTITULO, documento.APARTADO, documento.PARRAFO]
    lista = documento.bloques(_hoja(["1. Manzanas", "2. Peras", "3. Uvas"]))
    assert [b[0] for b in lista] == [documento.LISTA] * 3


def test_si_casi_nada_se_entiende_se_prueba_con_la_hoja_de_cabeza():
    pedidos = []

    def _motor(_img, use_cls=None, **_k):
        pedidos.append(use_cls)
        return SimpleNamespace(txts=["a", "b"], scores=[0.98, 0.97] if use_cls or notas == "bien" else [0.4, 0.3], quien=use_cls)
    notas = "mal"
    assert motor._leer_rapid(_motor, None).quien is True and pedidos == [False, True]
    pedidos.clear()
    notas = "bien"
    assert motor._leer_rapid(_motor, None).quien is False and pedidos == [False]        # lo normal: una sola lectura


def _articulo(ruta):
    """Dos hojas a dos columnas; el último párrafo de la primera sigue en la segunda."""
    prosa = "The shell expands freely and keeps the shape seen in the first images, so the model explains well what is seen. "
    with fitz.open() as doc:
        p = doc.new_page()
        p.insert_text((50, 90), "2. Observations", fontname="hebo", fontsize=10)
        p.insert_textbox(fitz.Rect(50, 100, 285, 700), prosa * 9, fontsize=10, fontname="tiro", align=fitz.TEXT_ALIGN_JUSTIFY)
        p.insert_textbox(fitz.Rect(310, 100, 545, 700), prosa * 5 + "This sentence is cut at the end of the page and it", fontsize=10,
                         fontname="tiro", align=fitz.TEXT_ALIGN_JUSTIFY)
        p = doc.new_page()
        p.insert_textbox(fitz.Rect(50, 100, 285, 700), "continues here without any break. " + prosa * 6, fontsize=10, fontname="tiro",
                         align=fitz.TEXT_ALIGN_JUSTIFY)
        x = 50
        for texto, tam, dy in (("The speed is 490 km s", 10, 0), ("-1", 6, -4), (" in the plane of the sky.", 10, 0)):
            p.insert_text((x, 730 + dy), texto, fontname="tiro", fontsize=tam)
            x += fitz.get_text_length(texto, "tiro", tam)
        doc.save(ruta)
    return str(ruta)


def test_un_parrafo_que_sigue_en_la_otra_hoja_sale_entero_y_los_exponentes_se_conservan(tmp_path):
    with fitz.open(_articulo(tmp_path / "a.pdf")) as doc:
        hojas = [documento.hoja_de_pagina(i + 1, doc[i], i) for i in range(2)]
        paginas = documento.ordenar(hojas, doc.load_page)
    assert paginas[0][1][0][0] in documento.TITULOS and paginas[0][1][0][1] == "2. Observations"
    assert any("at the end of the page and it continues here without any break." in b[1] for b in paginas[0][1])
    assert any("490 km s⁻¹ in the plane" in b[1] for b in paginas[1][1])
    documento.a_word(paginas, str(tmp_path / "a.docx"), titulo="a")
    from docx import Document
    letras = [r for p in Document(tmp_path / "a.docx").paragraphs for r in p.runs]
    assert any(r.font.superscript and r.text.strip() in ("-1", "−1") for r in letras)
    assert not any(r.text.startswith("  ") for r in letras)


def test_las_celdas_que_ocupan_varias_columnas_se_juntan_en_word(tmp_path):
    tabla = documento.Bloque(documento.TABLA, "", filas=[["Retaguardia", ""], ["1", "07:19"]], juntas=[(0, 0, 1, 2)])
    documento.a_word([(1, [tabla])], str(tmp_path / "t.docx"), titulo="t")
    xml = zipfile.ZipFile(tmp_path / "t.docx").read("word/document.xml").decode()
    assert 'w:gridSpan w:val="2"' in xml and xml.count("Retaguardia") == 1
