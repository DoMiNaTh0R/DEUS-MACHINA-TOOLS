"""PDF: mensajes claros, marcadores al unir, formas de dividir, imágenes, grises, reparar, PDF a Word y su página."""
import os
import threading

import pytest

from deus_machina.nucleo.carga import candado_pdf, fitz, np
from deus_machina.servicios import pdf, pdf_extra, pdf_word
from deus_machina.servicios.lotes import Destino

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

con_gs = pytest.mark.skipif(not pdf.find_ghostscript(), reason="Falta Ghostscript")


def crear(tmp_path, nombre="doc.pdf", paginas=3, clave=None, indice=None, permisos=False):
    ruta = tmp_path / nombre
    with fitz.open() as doc:
        for i in range(paginas):
            doc.new_page().insert_text((72, 72), f"Pagina {i + 1} de {nombre}", fontsize=14)
        if indice:
            doc.set_toc(indice)
        if clave is not None:
            doc.save(ruta, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="" if permisos else clave, owner_pw=clave)
        else:
            doc.save(ruta)
    return str(ruta)


def danado(tmp_path, nombre="roto.pdf"):
    """Dice ser un PDF pero no trae nada que se pueda leer."""
    ruta = tmp_path / nombre
    ruta.write_bytes(b"%PDF-1.7\n" + b"basura que no es nada " * 200)
    return str(ruta)


def cortado(tmp_path, nombre="cortado.pdf"):
    """Una descarga que se quedó a la mitad."""
    bueno = crear(tmp_path, "bueno_para_cortar.pdf", 6)
    datos = open(bueno, "rb").read()
    os.remove(bueno)
    ruta = tmp_path / nombre
    ruta.write_bytes(datos[: len(datos) // 2])
    return str(ruta)


def n_paginas(ruta):
    with fitz.open(ruta) as d:
        return d.page_count


def textos(ruta):
    with fitz.open(ruta) as d:
        return [d[i].get_text().strip() for i in range(len(d))]


# --- mensajes claros ---------------------------------------------------------------------
def test_revisar_dice_que_pasa_en_espanol(tmp_path):
    assert pdf.revisar_pdf(crear(tmp_path)) == 3
    with pytest.raises(pdf.ErrorPDF, match="«con clave.pdf» tiene contraseña"):
        pdf.revisar_pdf(crear(tmp_path, "con clave.pdf", clave="1234"))
    with pytest.raises(pdf.ErrorPDF, match="«roto.pdf» está dañado o no es un PDF válido. Prueba con la pestaña Reparar"):
        pdf.revisar_pdf(danado(tmp_path))
    with pytest.raises(pdf.ErrorPDF, match="ya no existe"):
        pdf.revisar_pdf(str(tmp_path / "nada.pdf"))
    assert pdf.revisar_pdf(crear(tmp_path, "permisos.pdf", clave="dueno", permisos=True)) == 3    # solo de permisos: se abre


@pytest.mark.parametrize("operacion", ["unir", "dividir", "imagenes", "dentro", "word"])
def test_con_contrasena_o_danado_ninguna_operacion_da_el_error_en_ingles(operacion, tmp_path, ctx):
    for malo, esperado in ((crear(tmp_path, "clave.pdf", clave="1234"), "tiene contraseña"), (danado(tmp_path), "está dañado")):
        with pytest.raises(pdf.ErrorPDF, match=esperado):
            if operacion == "unir":
                pdf.unir([crear(tmp_path, "ok.pdf"), malo], False, False, Destino(), ctx)
            elif operacion == "dividir":
                pdf.dividir("1", malo, Destino(), ctx)
            elif operacion == "imagenes":
                pdf.pdf_a_imagenes(malo, "png", Destino(), ctx)
            elif operacion == "dentro":
                pdf_extra.extraer_imagenes(malo, Destino(), ctx)
            else:
                pdf_word.pdf_a_word(malo, Destino(), ctx)
    assert not [f for f in os.listdir(tmp_path) if f.startswith("Unido") or "_extracto" in f or f.endswith((".png", ".docx"))]


# --- unir -----------------------------------------------------------------------------------
def test_unir_conserva_los_marcadores_y_agrega_el_de_cada_archivo(tmp_path, ctx):
    a = crear(tmp_path, "Manual.pdf", 3, indice=[[1, "Capítulo 1", 1], [2, "Sección 1.1", 2], [1, "Capítulo 2", 3]])
    b = crear(tmp_path, "Anexo.pdf", 2, indice=[[1, "Tabla", 2]])
    c = crear(tmp_path, "Sin índice.pdf", 1)
    msg = pdf.unir([a, b, c], False, False, Destino(), ctx)
    assert msg == "¡Éxito! Archivo creado: Unido_Completo.pdf (6 págs.)"
    with fitz.open(str(tmp_path / "Unido_Completo.pdf")) as d:
        assert d.get_toc() == [[1, "Manual", 1], [2, "Capítulo 1", 1], [3, "Sección 1.1", 2], [2, "Capítulo 2", 3],
                               [1, "Anexo", 4], [2, "Tabla", 5], [1, "Sin índice", 6]]
        assert d[3].get_text().strip() == "Pagina 1 de Anexo.pdf"


def test_unir_un_solo_pdf_deja_sus_marcadores_como_estaban(tmp_path, ctx):
    a = crear(tmp_path, "Manual.pdf", 2, indice=[[1, "Uno", 1], [1, "Dos", 2]])
    pdf.unir([a], True, False, Destino(), ctx)
    with fitz.open(str(tmp_path / "Unido_Completo.pdf")) as d:
        assert d.get_toc() == [[1, "Uno", 1], [1, "Dos", 2]]


@pytest.mark.parametrize("escrito,archivo", [("Expediente 2026", "Expediente 2026.pdf"), ("  informe.pdf ", "informe.pdf"),
                                              ('raro: <a/b>?', "raro ab.pdf"), ("", "Unido_Completo.pdf"), (" . ", "Unido_Completo.pdf")])
def test_unir_con_el_nombre_que_se_pida(escrito, archivo, tmp_path, ctx):
    msg = pdf.unir([crear(tmp_path, "a.pdf", 1), crear(tmp_path, "b.pdf", 1)], False, False, Destino(), ctx, escrito)
    assert archivo in msg and os.path.isfile(tmp_path / archivo)


def test_unir_no_pisa_uno_con_el_mismo_nombre(tmp_path, ctx):
    a = crear(tmp_path, "a.pdf", 1)
    pdf.unir([a], False, False, Destino(), ctx, "Junto")
    pdf.unir([a, a], False, False, Destino(), ctx, "Junto")
    assert n_paginas(str(tmp_path / "Junto.pdf")) == 1 and len([f for f in os.listdir(tmp_path) if f.startswith("Junto")]) == 2


# --- dividir --------------------------------------------------------------------------------
def test_dividir_un_pdf_por_cada_rango(tmp_path, ctx):
    a = crear(tmp_path, "libro.pdf", 10)
    msg = pdf.dividir("1-3, 5, 8-10", a, Destino(), ctx, "rangos")
    assert msg == "¡Listo! 3 archivos creados, del libro_p1-3.pdf al libro_p8-10.pdf"
    assert [n_paginas(str(tmp_path / f)) for f in ("libro_p1-3.pdf", "libro_p5.pdf", "libro_p8-10.pdf")] == [3, 1, 3]
    assert textos(str(tmp_path / "libro_p8-10.pdf"))[0] == "Pagina 8 de libro.pdf"


def test_dividir_cada_n_paginas(tmp_path, ctx):
    a = crear(tmp_path, "libro.pdf", 10)
    msg = pdf.dividir("4", a, Destino(), ctx, "cada", "4")
    assert msg.startswith("¡Listo! 3 archivos creados")
    assert [n_paginas(str(tmp_path / f)) for f in ("libro_p01-04.pdf", "libro_p05-08.pdf", "libro_p09-10.pdf")] == [4, 4, 2]
    for malo in ("0", "", "dos", "-3"):
        with pytest.raises(pdf.ErrorPDF, match="cada cuántas páginas"):
            pdf.dividir(malo, a, Destino(), ctx, "cada", malo)


def test_dividir_una_pagina_por_pdf(tmp_path, ctx):
    a = crear(tmp_path, "libro.pdf", 3)
    pdf.dividir("", a, Destino("sub", "PDF_SPLIT"), ctx, "paginas")
    carpeta = tmp_path / "PDF_SPLIT"
    assert sorted(os.listdir(carpeta)) == ["libro_pag001.pdf", "libro_pag002.pdf", "libro_pag003.pdf"]
    assert textos(str(carpeta / "libro_pag002.pdf")) == ["Pagina 2 de libro.pdf"]


def test_dividir_extraer_sigue_igual(tmp_path, ctx):
    a = crear(tmp_path, "libro.pdf", 5)
    assert pdf.dividir("2, 4-5", a, Destino(), ctx) == "¡Listo! Archivo creado: libro_extracto.pdf"
    assert n_paginas(str(tmp_path / "libro_extracto.pdf")) == 3


# --- PDF a imágenes ---------------------------------------------------------------------------
def test_pdf_a_imagenes_con_resolucion_y_paginas(tmp_path, ctx):
    a = crear(tmp_path, "hojas.pdf", 4)
    msg = pdf.pdf_a_imagenes(a, "png", Destino(), ctx, 300, "2, 4")
    assert msg == "¡Listo! 2 imágenes extraídas a 300 DPI."
    assert sorted(f for f in os.listdir(tmp_path) if f.endswith(".png")) == ["hojas_pag002.png", "hojas_pag004.png"]
    pix = fitz.Pixmap(str(tmp_path / "hojas_pag002.png"))
    assert abs(pix.width - 595 * 300 / 72) <= 1 and abs(pix.height - 842 * 300 / 72) <= 1
    assert pdf.pdf_a_imagenes(a, "jpg", Destino(), ctx).endswith("4 imágenes extraídas a 300 DPI.")   # el de fábrica
    with pytest.raises(pdf.ErrorPDF):
        pdf.pdf_a_imagenes(a, "jpg", Destino(), ctx, 144, "9")


def _con_imagenes(tmp_path):
    """PDF con un JPG (repetido en dos páginas), un PNG con transparencia y una página solo de texto."""
    import cv2
    ruido = np.random.default_rng(7).integers(0, 255, (60, 90, 3), dtype=np.uint8)
    jpg = cv2.imencode(".jpg", ruido)[1].tobytes()
    rgba = np.zeros((40, 40, 4), dtype=np.uint8)
    rgba[10:30, 10:30] = (0, 0, 255, 255)
    png = cv2.imencode(".png", rgba)[1].tobytes()
    ruta = tmp_path / "con imagenes.pdf"
    with fitz.open() as doc:
        p1 = doc.new_page()
        p1.insert_image(fitz.Rect(50, 50, 250, 180), stream=jpg)
        p2 = doc.new_page()
        p2.insert_image(fitz.Rect(50, 50, 250, 180), stream=jpg)       # la misma otra vez (un logo)
        p2.insert_image(fitz.Rect(300, 50, 400, 150), stream=png)
        doc.new_page().insert_text((72, 72), "Solo texto")
        doc.save(ruta)
    return str(ruta), jpg


def test_extraer_las_imagenes_de_dentro_tal_cual(tmp_path, ctx):
    ruta, jpg = _con_imagenes(tmp_path)
    msg = pdf_extra.extraer_imagenes(ruta, Destino(), ctx)
    assert msg == "¡Listo! 2 imágenes sacadas en su calidad original."
    salidas = sorted(f for f in os.listdir(tmp_path) if "_img" in f)
    assert salidas == ["con imagenes_pag001_img001.jpg", "con imagenes_pag002_img002.png"]
    assert (tmp_path / salidas[0]).read_bytes() == jpg                  # el mismo JPG, byte por byte
    transparente = fitz.Pixmap(str(tmp_path / salidas[1]))
    assert transparente.alpha and (transparente.width, transparente.height) == (40, 40)


def test_extraer_imagenes_de_unas_paginas_o_de_un_pdf_sin_imagenes(tmp_path, ctx):
    ruta, _jpg = _con_imagenes(tmp_path)
    assert pdf_extra.extraer_imagenes(ruta, Destino(), ctx, "1").startswith("¡Listo! 1 imagen sacada")
    with pytest.raises(pdf.ErrorPDF, match="no trae imágenes dentro"):
        pdf_extra.extraer_imagenes(ruta, Destino(), ctx, "3")


# --- comprimir: contraseña, páginas y grises -----------------------------------------------
def _pesado(tmp_path, nombre="pesado.pdf", clave=None, color=True):
    ruta = tmp_path / nombre
    ruido = np.random.default_rng(1).integers(0, 255, (700, 500, 3), dtype=np.uint8)
    if color:
        ruido[:, :, 0] = 255
    with fitz.open() as doc:
        for i in range(2):
            p = doc.new_page()
            p.insert_image(fitz.Rect(40, 100, 555, 760), pixmap=fitz.Pixmap(fitz.csRGB, 500, 700, ruido.tobytes(), False))
            p.insert_text((60, 60), f"Texto {i + 1}", fontsize=18, color=(1, 0, 0))
        if clave:
            doc.save(ruta, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=clave, owner_pw=clave)
        else:
            doc.save(ruta)
    return str(ruta)


@con_gs
def test_comprimir_un_pdf_con_contrasena_no_entrega_una_hoja_en_blanco(tmp_path, ctx):
    """Ghostscript, con un PDF que pide clave, dice que todo salió bien y deja UNA hoja vacía: no debe pasar por éxito."""
    ruta = _pesado(tmp_path, clave="1234")
    reporte = pdf.comprimir([ruta], pdf.NIVELES_COMPRESION[1], Destino(), ctx)
    assert reporte == ["pesado: ❌ tiene contraseña: ábrelo y guárdalo sin ella para poder trabajarlo."]
    assert os.listdir(tmp_path) == ["pesado.pdf"]


def test_si_ghostscript_entrega_menos_paginas_no_se_da_por_bueno(tmp_path, ctx, monkeypatch):
    ruta = _pesado(tmp_path)

    def _gs_falso(_exe, _ent, salida, *_a, **_k):
        with fitz.open() as d:
            d.new_page()
            d.save(salida)
        return True, ""
    monkeypatch.setattr(pdf, "find_ghostscript", lambda: "gs")
    monkeypatch.setattr(pdf, "_gs_comprimir", _gs_falso)
    reporte = pdf.comprimir([ruta], pdf.NIVELES_COMPRESION[1], Destino(), ctx)
    assert reporte == ["pesado: ❌ Ghostscript no pudo leerlo completo (entregó 1 de 2 págs.); se conservó el original."]
    assert os.listdir(tmp_path) == ["pesado.pdf"]


@con_gs
def test_escala_de_grises(tmp_path, ctx):
    ruta = _pesado(tmp_path)
    reporte = pdf.comprimir([ruta], pdf.NIVELES_COMPRESION[0], Destino(), ctx, grises=True)
    assert reporte[0].startswith("pesado: ✅  En escala de grises (2 págs.), de "), reporte
    with fitz.open(str(tmp_path / "pesado_gris.pdf")) as d:
        assert d.page_count == 2 and d[0].get_text().strip() == "Texto 1"
        pix = d[0].get_pixmap(dpi=40)
        datos = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).astype(int)
        assert np.abs(datos[:, :, 0] - datos[:, :, 1]).max() <= 2 and np.abs(datos[:, :, 1] - datos[:, :, 2]).max() <= 2
    with fitz.open(ruta) as d:      # y el original sigue a color
        pix = d[0].get_pixmap(dpi=40)
        datos = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n).astype(int)
        assert np.abs(datos[:, :, 0] - datos[:, :, 1]).max() > 50


# --- reparar ---------------------------------------------------------------------------------
def _tabla_rota(tmp_path, nombre="tabla rota.pdf"):
    """PDF completo pero con la tabla de objetos estropeada: lo típico de una descarga o copia mal hecha."""
    bueno = crear(tmp_path, "para_estropear.pdf", 4)
    datos = open(bueno, "rb").read()
    os.remove(bueno)
    corte = datos.rindex(b"xref")
    ruta = tmp_path / nombre
    ruta.write_bytes(datos[:corte] + b"xref\n0 1\n0000000000 65535 f \ntrailer\n<<>>\nstartxref\n12\n%%EOF\n")
    return str(ruta)


def test_reparar_recupera_un_pdf_con_la_estructura_rota(tmp_path, ctx):
    ruta = _tabla_rota(tmp_path)
    reporte = pdf_extra.reparar([ruta], Destino(), ctx)
    assert reporte == ["tabla rota: ✅  Reparado con PyMuPDF: 4 págs. recuperadas"], reporte
    reparado = str(tmp_path / "tabla rota_reparado.pdf")
    assert textos(reparado) == [f"Pagina {i} de para_estropear.pdf" for i in range(1, 5)]
    with fitz.open(reparado) as d:
        assert not d.is_repaired                        # el nuevo ya abre limpio


def test_reparar_un_pdf_sano_con_clave_o_irrecuperable(tmp_path, ctx, monkeypatch):
    sano, clave = crear(tmp_path, "sano.pdf", 2), crear(tmp_path, "clave.pdf", clave="1234")
    basura = tmp_path / "basura.pdf"
    basura.write_bytes(b"%PDF-1.7\n" + b"\x07\xa1 ni un objeto \x02" * 50)
    monkeypatch.setattr(pdf_extra, "find_ghostscript", lambda: None)
    reporte = pdf_extra.reparar([sano, clave, str(basura), str(tmp_path / "no esta.pdf")], Destino(), ctx)
    assert reporte[0] == "sano: ✅  No tenía daños en su estructura; se guardó una copia limpia (2 págs.)"
    assert reporte[1] == "clave: ❌ Tiene contraseña: no está dañado, pide la clave para abrirse"
    assert reporte[2].startswith("basura: ❌ No se pudo recuperar ninguna página") and "sin Ghostscript" in reporte[2]
    assert reporte[3] == "no esta: ❌ El archivo ya no existe"
    assert sorted(f for f in os.listdir(tmp_path) if "reparado" in f) == ["sano_reparado.pdf"]


@con_gs
def test_reparar_un_archivo_cortado_a_la_mitad_no_inventa_nada(tmp_path, ctx):
    reporte = pdf_extra.reparar([cortado(tmp_path), danado(tmp_path)], Destino(), ctx)
    # Medio archivo puede no traer ninguna página completa: o se rescata algo legible, o se dice que no se pudo
    assert reporte[0].startswith(("cortado: ✅  Reparado con", "cortado: ❌ No se pudo recuperar")), reporte
    quedo = os.path.isfile(tmp_path / "cortado_reparado.pdf")
    assert quedo == reporte[0].startswith("cortado: ✅") and (not quedo or n_paginas(str(tmp_path / "cortado_reparado.pdf")) >= 1)
    assert reporte[1] == "roto: ❌ No se pudo recuperar ninguna página" and not os.path.exists(tmp_path / "roto_reparado.pdf")


def test_reparar_se_puede_cortar_al_cerrar(tmp_path, ctx):
    ctx.lote.cortar = True
    assert pdf_extra.reparar([crear(tmp_path)], Destino(), ctx) == ["doc: CANCELADO"]
    assert os.listdir(tmp_path) == ["doc.pdf"]


# --- PDF a Word --------------------------------------------------------------------------------
PARRAFO = ("El prestador se obliga a entregar los trabajos descritos en el anexo único, dentro del plazo pactado y con la "
           "calidad acordada. La contraprestación será pagadera en dos exhibiciones iguales y constará por escrito.")


def _contrato(tmp_path):
    ruta = tmp_path / "contrato.pdf"
    with fitz.open() as doc:
        p = doc.new_page()
        p.insert_textbox(fitz.Rect(60, 40, 535, 80), "Contrato de Servicios", fontsize=20, fontname="hebo", align=fitz.TEXT_ALIGN_CENTER)
        p.insert_textbox(fitz.Rect(60, 82, 535, 100), "Ciudad de México, 2026", fontsize=10, fontname="helv", align=fitz.TEXT_ALIGN_RIGHT)
        p.insert_textbox(fitz.Rect(60, 120, 290, 330), PARRAFO, fontsize=11, fontname="tiro", align=fitz.TEXT_ALIGN_JUSTIFY)
        p.insert_textbox(fitz.Rect(310, 120, 535, 330), PARRAFO.replace("prestador", "cliente"), fontsize=11, fontname="tiro",
                         align=fitz.TEXT_ALIGN_JUSTIFY)
        p.insert_text((60, 360), "CLÁUSULAS", fontsize=14, fontname="hebo", color=(0.7, 0, 0))
        for i, t in enumerate(("Primera. Objeto.", "Segunda. Vigencia."), 1):
            p.insert_text((80, 367 + i * 18), f"{i}. {t}", fontsize=11, fontname="tiit")
        filas = [["Concepto", "Importe"], ["Diseño", "$10,000.00"], ["Desarrollo", "$8,450.00"]]
        for r, fila in enumerate(filas):
            for c, texto in enumerate(fila):
                rect = fitz.Rect(60 + c * 150, 460 + r * 22, 210 + c * 150, 482 + r * 22)
                p.draw_rect(rect, color=(0, 0, 0), width=0.7)
                p.insert_text((rect.x0 + 5, rect.y0 + 15), texto, fontsize=10)
        ruido = np.random.default_rng(3).integers(0, 255, (120, 200, 3), dtype=np.uint8)
        p.insert_image(fitz.Rect(60, 560, 260, 680), pixmap=fitz.Pixmap(fitz.csRGB, 200, 120, ruido.tobytes(), False))
        p2 = doc.new_page(width=842, height=595)            # apaisada y solo imagen: un escaneo sin texto
        p2.insert_image(p2.rect, pixmap=fitz.Pixmap(fitz.csRGB, 200, 120, ruido.tobytes(), False))
        doc.new_page().insert_textbox(fitz.Rect(60, 60, 535, 300), "Anexo único. " + PARRAFO, fontsize=11)
        doc.save(ruta)
    return str(ruta)


def test_pdf_a_word_conserva_texto_formato_tabla_e_imagenes(tmp_path, ctx):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A
    from docx.oxml.ns import qn
    msg = pdf_word.pdf_a_word(_contrato(tmp_path), Destino(), ctx)
    assert msg == ("¡Listo! contrato.docx (3 págs.) · 1 escaneada sin texto entró como imagen: hazlo buscable antes en "
                   "Extractor de texto")
    d = Document(str(tmp_path / "contrato.docx"))
    pars = [p for p in d.paragraphs if p.text.strip()]
    por_texto = {p.text.strip(): p for p in pars}
    titulo = por_texto["Contrato de Servicios"]
    assert titulo.alignment == A.CENTER and titulo.runs[0].bold and titulo.runs[0].font.size.pt == 20
    assert por_texto["Ciudad de México, 2026"].alignment == A.RIGHT
    # Las dos columnas: cada una es UN párrafo justificado, primero la izquierda y luego la derecha
    cuerpos = [p for p in pars if p.text.startswith(("El prestador", "El cliente"))]
    assert [p.text.split()[1] for p in cuerpos] == ["prestador", "cliente"]
    assert all(p.alignment == A.JUSTIFY and p.text.strip() == PARRAFO.replace("prestador", p.text.split()[1]) for p in cuerpos)
    clausulas = por_texto["CLÁUSULAS"].runs[0]
    assert clausulas.bold and str(clausulas.font.color.rgb) == "B30000"
    # Las cláusulas van debajo de las dos columnas, no entre ellas
    assert [t for t in por_texto].index("CLÁUSULAS") > [t[:10] for t in por_texto].index("El cliente")
    primera = por_texto["1. Primera. Objeto."]
    assert primera.runs[0].italic and primera.paragraph_format.left_indent.pt == pytest.approx(20, abs=1)
    assert por_texto["2. Segunda. Vigencia."] is not primera                   # cada punto de la lista, su párrafo
    assert [[c.text for c in f.cells] for f in d.tables[0].rows] == [["Concepto", "Importe"], ["Diseño", "$10,000.00"],
                                                                      ["Desarrollo", "$8,450.00"]]
    assert not any("Diseño" in p.text for p in pars)                           # lo de la tabla no se repite como párrafo
    assert len(d.inline_shapes) == 2
    # Las columnas son columnas de Word, y cada tamaño de hoja queda como estaba: vertical, apaisada (la escaneada) y vertical
    columnas = [s._sectPr.find(qn("w:cols")).get(qn("w:num")) for s in d.sections]
    assert columnas.count("2") == 1 and d.sections[columnas.index("2")].start_type == WD_SECTION.CONTINUOUS
    tamanos = [(round(s.page_width.pt), round(s.page_height.pt)) for s in d.sections]
    assert [t for k, t in enumerate(tamanos) if k == 0 or t != tamanos[k - 1]] == [(595, 842), (842, 595), (595, 842)]
    assert d.inline_shapes[1].width.pt <= 842 - 36 and d.inline_shapes[1].height.pt <= 595 - 36
    assert por_texto["Anexo único. " + PARRAFO].alignment in (None, A.LEFT)


def test_pdf_a_word_solo_unas_paginas_y_salto_entre_ellas(tmp_path, ctx):
    from docx import Document
    ruta = crear(tmp_path, "tres.pdf", 3)
    assert pdf_word.pdf_a_word(ruta, Destino(), ctx, "1, 3") == "¡Listo! tres.docx (2 págs.)"
    pars = [p for p in Document(str(tmp_path / "tres.docx")).paragraphs if p.text.strip()]
    assert [p.text for p in pars] == ["Pagina 1 de tres.pdf", "Pagina 3 de tres.pdf"]
    assert not pars[0].paragraph_format.page_break_before and pars[1].paragraph_format.page_break_before
    assert pdf_word.pdf_a_word(ruta, Destino(), ctx).startswith("¡Listo! tres_1.docx") or os.path.isfile(tmp_path / "tres (1).docx") \
        or len([f for f in os.listdir(tmp_path) if f.endswith(".docx")]) == 2       # nunca pisa el anterior


def test_pdf_a_word_de_un_escaneo_ya_buscable_saca_su_texto(tmp_path, ctx):
    from docx import Document
    from deus_machina.servicios.ocr import capa_texto
    ruta = tmp_path / "buscable.pdf"
    with fitz.open() as doc:
        p = doc.new_page()
        p.draw_rect(fitz.Rect(20, 20, 575, 822), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
        capa_texto.capa_de_texto(p, [("Texto leído por OCR", [[60, 70], [300, 70], [300, 92], [60, 92]], [], 0.9),
                                     ("Segundo renglón del escaneo", [[60, 100], [340, 100], [340, 122], [60, 122]], [], 0.9)], 1.0)
        doc.save(ruta)
    msg = pdf_word.pdf_a_word(str(ruta), Destino(), ctx)
    assert msg == "¡Listo! buscable.docx (1 pág.) · 1 con texto de OCR"
    d = Document(str(tmp_path / "buscable.docx"))
    assert [p.text for p in d.paragraphs if p.text.strip()] == ["Texto leído por OCR", "Segundo renglón del escaneo"]
    assert len(d.inline_shapes) == 0


def test_pdf_a_word_quita_lo_que_word_no_admite_y_une_palabras_cortadas():
    from deus_machina.servicios import maqueta
    assert maqueta.limpio("Una pala\x0b\x00bra") == "Una palabra"
    assert maqueta.familia("ABCDEF+Calibri-Bold", 0) == "Calibri" and maqueta.familia("Raro", 4) == "Times New Roman"
    filas = maqueta.renglones([_trozo("Una palabra que se parte aquí, al fin del renglón cor-", 60, 300, 110),
                               _trozo("tada al final.", 60, 130, 124), _trozo("• Una viñeta", 60, 120, 138)])
    pars = maqueta.parrafos(filas, 60, 300)
    assert ["".join(t for t, _e in p.tramos) for p in pars] == ["Una palabra que se parte aquí, al fin del renglón cortada al final.", "• Una viñeta"]


def _trozo(texto, x0, x1, base, tam=11.0, **estilo):
    from deus_machina.servicios.maqueta import Trozo
    e = (estilo.get("negrita", False), False, tam, 0, "Arial", "", False)
    return Trozo((x0, base - tam * 0.8, x1, base + tam * 0.22), base, tam, [(texto, e, x0, x1)])


# --- el candado: PyMuPDF no admite dos hilos a la vez --------------------------------------
def test_muchos_hilos_leyendo_pdf_a_la_vez_no_tumban_nada(tmp_path, ctx):
    """Lo que pasa en la app: la lista lee las páginas de cada PDF en segundo plano mientras un trabajo abre otros."""
    from deus_machina.servicios.ocr import extraer
    from deus_machina.ui.paginas.pdf import _paginas_de
    buenos = [crear(tmp_path, f"d{i}.pdf", 3) for i in range(6)]
    malo = danado(tmp_path)
    errores = []

    def _detalles():
        try:
            for _ in range(25):
                for r in buenos:
                    assert _paginas_de(r) == "3 págs." and extraer._leer_info_pdf(r)[0] == 3
                assert extraer._leer_info_pdf(malo) == (0, False)
        except Exception as e:
            errores.append(e)

    hilos = [threading.Thread(target=_detalles) for _ in range(4)]
    for h in hilos:
        h.start()
    for i in range(12):
        pdf.unir(buenos, False, False, Destino("sub", f"u{i}"), ctx)
        with pytest.raises(pdf.ErrorPDF):
            pdf.revisar_pdf(malo)
    for h in hilos:
        h.join(120)
    assert not errores and not any(h.is_alive() for h in hilos)
    assert isinstance(candado_pdf, type(threading.RLock()))


# --- la página ---------------------------------------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch):
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import pdf as m
    from deus_machina.ui.tema import motor as tema
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos, p.resumenes = [], []
    monkeypatch.setattr(m, "aviso", lambda t, *_a, **_k: p.avisos.append(t))
    monkeypatch.setattr(m, "error", lambda _v, _t, texto: p.avisos.append(texto))
    monkeypatch.setattr(m, "advertir", lambda _v, _t, texto: p.avisos.append(texto))
    monkeypatch.setattr(m, "mostrar_resumen", lambda _v, reporte, *_a: p.resumenes.append(reporte))
    p.m_ = m
    return p


def esperar(pagina, qtbot, i):
    qtbot.waitUntil(lambda: not pagina.trabajos[i].ocupado, timeout=30000)
    return pagina.trabajos[i].panel.lbl_estado.text()


def test_la_pagina_une_con_nombre(pagina, qtbot, tmp_path):
    pagina.recibir_archivos([crear(tmp_path, "a.pdf", 1), crear(tmp_path, "b.pdf", 2)])
    pagina.e_nombre.setText("Expediente")
    pagina.iniciar_union()
    assert esperar(pagina, qtbot, 0) == "¡Éxito! Archivo creado: Expediente.pdf (3 págs.)"
    assert pagina.e_nombre.placeholderText() == "Unido_Completo"


def test_la_pagina_dice_claro_si_un_pdf_tiene_contrasena(pagina, qtbot, tmp_path):
    pagina.recibir_archivos([crear(tmp_path, "a.pdf", 1), crear(tmp_path, "secreto.pdf", clave="1234")])
    pagina.iniciar_union()
    assert esperar(pagina, qtbot, 0) == "«secreto.pdf» tiene contraseña: ábrelo y guárdalo sin ella para poder trabajarlo."


def test_la_pagina_divide_segun_el_modo(pagina, qtbot, tmp_path):
    m = pagina.m_
    pagina.tabs.fijar("Dividir", emitir=True)
    pagina.recibir_archivos([crear(tmp_path, "libro.pdf", 5)])
    assert pagina.trabajos[1].panel.btn_iniciar.text() == "EXTRAER PÁGINAS" and not pagina.e_paginas.isHidden()
    pagina.c_modo_div.setCurrentIndex(3)                # un PDF por página: no pide nada
    assert pagina.e_paginas.isHidden() and pagina.lbl_paginas.isHidden()
    assert pagina.trabajos[1].panel.btn_iniciar.text() == "DIVIDIR PDF"
    pagina.iniciar_division()
    assert esperar(pagina, qtbot, 1).startswith("¡Listo! 5 archivos creados")
    pagina.c_modo_div.setCurrentIndex(2)                # cada N páginas
    assert pagina.lbl_paginas.text() == m.PIDE_DIVIDIR["cada"][0] and not pagina.e_paginas.isHidden()
    pagina.e_paginas.setText("")
    pagina.iniciar_division()
    assert pagina.avisos[-1] == "Escribe cada cuántas páginas cortar (ej: 2)" and not pagina.trabajos[1].ocupado
    pagina.e_paginas.setText("2")
    pagina.iniciar_division()
    assert esperar(pagina, qtbot, 1).startswith("¡Listo! 3 archivos creados")
    assert os.path.isfile(tmp_path / "libro_p05-05.pdf")


def test_la_pagina_convierte_a_imagenes_de_dentro_y_a_word(pagina, qtbot, tmp_path):
    m = pagina.m_
    ruta, _jpg = _con_imagenes(tmp_path)
    pagina.tabs.fijar("Convertir", emitir=True)
    assert pagina.extensiones == frozenset(pdf.EXT_IMAGENES_PDF)
    pagina.modo_conv.setCurrentText(m.PDF_A_IMG)
    assert pagina.extensiones == frozenset({".pdf"}) and not pagina.caja_p2i.isHidden() and pagina.caja_i2p.isHidden()
    assert not pagina.caja_hojas.isHidden() and pagina.c_dpi.currentText() == "300 DPI"
    pagina.recibir_archivos([ruta])
    pagina.c_dpi.setCurrentText("72 DPI")
    pagina.e_pag_conv.setText("3")
    pagina.iniciar_conversion()
    assert esperar(pagina, qtbot, 3) == "¡Listo! 1 imagen extraída a 72 DPI."
    pagina.s_que.fijar(m.DE_DENTRO, emitir=True)
    assert pagina.caja_hojas.isHidden() and "calidad original" in pagina.lbl_que.text()
    pagina.e_pag_conv.setText("")
    pagina.iniciar_conversion()
    assert esperar(pagina, qtbot, 3) == "¡Listo! 2 imágenes sacadas en su calidad original."
    pagina.modo_conv.setCurrentText(m.PDF_A_WORD)
    assert pagina.caja_p2i.isHidden() and not pagina.lbl_word.isHidden() and not pagina.caja_pag_conv.isHidden()
    pagina.iniciar_conversion()
    assert esperar(pagina, qtbot, 3).startswith("¡Listo! con imagenes.docx (3 págs.)")


def test_la_pagina_repara_y_muestra_el_resumen(pagina, qtbot, tmp_path):
    pagina.tabs.fijar("Reparar", emitir=True)
    assert pagina.pila.currentIndex() == 7 and pagina.pila_paneles.currentIndex() == 7
    pagina.iniciar_reparacion()
    assert pagina.avisos == ["Agrega un PDF primero."]
    pagina.recibir_archivos([_tabla_rota(tmp_path), crear(tmp_path, "sano.pdf", 1)])
    assert len(pagina.l_rep.rutas()) == 2
    pagina.iniciar_reparacion()
    assert esperar(pagina, qtbot, 7) == "Terminado"
    assert pagina.resumenes[0][0].startswith("tabla rota: ✅  Reparado con PyMuPDF") and "copia limpia" in pagina.resumenes[0][1]


def test_la_pagina_pasa_escala_de_grises_a_comprimir(pagina, qtbot, tmp_path, monkeypatch):
    pedidos = []
    monkeypatch.setattr(pdf, "comprimir", lambda rutas, nivel, dest, ctx, grises=False: pedidos.append((nivel, grises)) or ["x: ✅"])
    pagina.tabs.fijar("Comprimir", emitir=True)
    pagina.recibir_archivos([crear(tmp_path)])
    pagina.iniciar_compresion()
    esperar(pagina, qtbot, 4)
    pagina.i_gris.setChecked(True)
    pagina.iniciar_compresion()
    esperar(pagina, qtbot, 4)
    assert pedidos == [(pdf.NIVELES_COMPRESION[1], False), (pdf.NIVELES_COMPRESION[1], True)]


# --- las pestañas nuevas: Organizar, Marcar, Proteger y Office a PDF ----------------------------
def test_ocho_pestanas_en_orden(pagina):
    m = pagina.m_
    assert m.PESTANAS == ["Unir", "Dividir", "Organizar", "Convertir", "Comprimir", "Marcar", "Proteger", "Reparar"]
    for i, nombre in enumerate(m.PESTANAS):
        pagina.tabs.fijar(nombre, emitir=True)
        assert pagina.pila.currentIndex() == i and pagina.pila_paneles.currentIndex() == i
        assert pagina.trabajos[i].panel.btn_iniciar.text() == m.TEXTO_INICIAR[i] or nombre in ("Dividir", "Proteger")


def test_organizar_de_punta_a_punta(pagina, qtbot, tmp_path):
    pagina.tabs.fijar("Organizar", emitir=True)
    pagina.iniciar_organizar()
    assert pagina.avisos[-1] == "Elige un PDF primero."
    ruta = crear(tmp_path, "libro.pdf", 4)
    pagina.recibir_archivos([ruta])
    qtbot.waitUntil(lambda: pagina.hojas.count() == 4, timeout=15000)
    pagina.iniciar_organizar()
    assert "No cambiaste nada" in pagina.avisos[-1]
    h = pagina.hojas
    h.item(0).setSelected(True)
    h.girar(90)                                       # la 1 girada
    h.clearSelection()
    pagina.e_org_sel.setText("3")
    pagina._elegir_rango()
    h.quitar()                                        # la 3 fuera
    h.insertItem(0, h.takeItem(3))                    # la 4 al principio (como al arrastrarla)
    h._renumerar()
    assert h.orden() == [3, 0, 1] and h.giros() == {0: 90} and "quedan 3 de 4" in pagina.lbl_org.text()
    assert "Quitada · antes 3" in [h.item(n).text() for n in range(4)]
    pagina.iniciar_organizar()
    assert esperar(pagina, qtbot, 2).startswith("Guardado: libro_organizado.pdf (3 págs., 1 quitada, con páginas giradas)")
    with fitz.open(tmp_path / "libro_organizado.pdf") as doc:
        assert [p.get_text().split()[1] for p in doc] == ["4", "1", "2"] and doc[1].rotation == 90
    h.recuperar_todo()
    assert h.orden() == [0, 1, 2, 3] and not h.hay_cambios()


def test_marcar_desde_la_pagina(pagina, qtbot, tmp_path):
    m = pagina.m_
    pagina.tabs.fijar("Marcar", emitir=True)
    assert pagina.caja_marca_txt.isHidden() and pagina.caja_marca_comun.isHidden()
    pagina.c_marca.setCurrentText("Texto")
    assert not pagina.caja_marca_txt.isHidden() and pagina.caja_marca_img.isHidden()
    pagina.recibir_archivos([crear(tmp_path, "informe.pdf", 3)])
    pagina.e_num_ini.setText("x")
    pagina.iniciar_marcar()
    assert "tiene que ser un número" in pagina.avisos[-1]
    pagina.e_num_ini.setText("5")
    pagina.c_num_fmt.setCurrentText("Página 1 de 10")
    pagina.e_marca_txt.setText("COPIA")
    pagina.iniciar_marcar()
    esperar(pagina, qtbot, m.MAR)
    assert pagina.resumenes[-1] == ["informe.pdf: ✅ 3 págs. numeradas, con marca de agua"]
    with fitz.open(tmp_path / "informe_marcado.pdf") as doc:
        assert "Página 7 de 7" in doc[2].get_text() and "COPIA" in doc[0].get_text()


def test_proteger_y_quitar_desde_la_pagina(pagina, qtbot, tmp_path):
    m = pagina.m_
    pagina.tabs.fijar("Proteger", emitir=True)
    assert pagina.trabajos[m.PRO].panel.btn_iniciar.text() == "PONER CONTRASEÑA" and not pagina.caja_permisos.isHidden()
    ruta = crear(tmp_path, "secreto.pdf", 1)
    pagina.recibir_archivos([ruta])
    pagina.e_clave.setText("prueba-1234")
    pagina.e_clave2.setText("otra")
    pagina.iniciar_proteger()
    assert pagina.avisos[-1] == "Las dos contraseñas no coinciden."
    assert pagina.e_clave.echoMode() == pagina.e_clave.EchoMode.Password
    pagina.chk_ver_clave.setChecked(True)
    assert pagina.e_clave.echoMode() == pagina.e_clave.EchoMode.Normal
    pagina.e_clave2.setText("prueba-1234")
    pagina.iniciar_proteger()
    esperar(pagina, qtbot, m.PRO)
    protegido = str(tmp_path / "secreto_protegido.pdf")
    with fitz.open(protegido) as doc:
        assert doc.needs_pass
    pagina.s_prot.fijar("Quitar contraseña", emitir=True)
    assert pagina.caja_permisos.isHidden() and pagina.trabajos[m.PRO].panel.btn_iniciar.text() == "QUITAR CONTRASEÑA"
    pagina.l_prot.fijar([protegido])
    pagina.iniciar_proteger()
    esperar(pagina, qtbot, m.PRO)
    with fitz.open(tmp_path / "secreto_protegido_sin_clave.pdf") as doc:
        assert not doc.needs_pass


def test_office_a_pdf_en_convertir(pagina, qtbot, tmp_path, monkeypatch):
    m = pagina.m_
    pedidos = []
    monkeypatch.setattr(m.pdf_editar, "office_a_pdf", lambda lista, dest, ctx: pedidos.append(lista) or ["a.docx: ✅"])
    pagina.tabs.fijar("Convertir", emitir=True)
    pagina.modo_conv.setCurrentText(m.OFFICE_A_PDF)
    assert ".docx" in pagina.extensiones and pagina.pila_conv.currentWidget() is pagina.l_office
    assert not pagina.lbl_office.isHidden() and pagina.caja_pag_conv.isHidden()
    pagina.iniciar_conversion()
    assert "Word, Excel o PowerPoint" in pagina.avisos[-1]
    doc = tmp_path / "a.docx"
    doc.write_bytes(b"0")
    pagina.recibir_archivos([str(doc)])
    pagina.iniciar_conversion()
    esperar(pagina, qtbot, m.CON)
    assert pedidos == [[str(doc)]]
