"""PDF: organizar, números de página y marca de agua, contraseña y Office a PDF."""
import pytest
from PIL import Image

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios import pdf_editar as ed
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.pdf import ErrorPDF

CLAVE = "prueba-1234"       # una clave de prueba: solo vive en estos PDF temporales


def _pdf(tmp_path, n=4, nombre="doc.pdf", giros=None):
    ruta = tmp_path / nombre
    with fitz.open() as doc:
        for i in range(n):
            p = doc.new_page(width=595, height=842)
            p.insert_text((72, 100), f"Hoja numero {i + 1}", fontsize=20)
            if giros and i in giros:
                p.set_rotation(giros[i])
        doc.save(ruta)
    return str(ruta)


def _textos(ruta):
    with fitz.open(ruta) as doc:
        return [p.get_text().strip() for p in doc]


def _tinta(pagina, caja):
    """Cuánto se oscureció una zona de la hoja TAL COMO SE VE (0 = blanca). caja: en coordenadas de la hoja vista."""
    import numpy as np
    pix = pagina.get_pixmap(dpi=72)                  # la imagen sale ya girada, como se ve
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., :3]
    fx, fy = pix.width / pagina.rect.width, pix.height / pagina.rect.height
    zona = img[int(caja.y0 * fy):int(caja.y1 * fy), int(caja.x0 * fx):int(caja.x1 * fx)]
    return float((255 - zona.astype(float)).mean()) if zona.size else 0.0


# --- organizar ---------------------------------------------------------------------------------------------
def test_organizar_reordena_gira_y_quita(tmp_path, ctx):
    ruta = _pdf(tmp_path)
    msg = ed.organizar(ruta, [3, 0, 1], {0: 90, 3: 270}, Destino(), ctx)
    assert "3 págs." in msg and "1 quitada" in msg and "giradas" in msg
    salida = str(tmp_path / "doc_organizado.pdf")
    assert [t.split()[-1] for t in _textos(salida)] == ["4", "1", "2"]
    with fitz.open(salida) as doc:
        assert [p.rotation for p in doc] == [270, 90, 0]
    assert len(_textos(ruta)) == 4                   # el original, intacto


def test_organizar_sin_paginas_o_pdf_que_cambio(tmp_path, ctx):
    ruta = _pdf(tmp_path, 2)
    with pytest.raises(ErrorPDF):
        ed.organizar(ruta, [], {}, Destino(), ctx)
    with pytest.raises(ErrorPDF):
        ed.organizar(ruta, [0, 5], {}, Destino(), ctx)


def test_miniaturas(tmp_path):
    ruta = _pdf(tmp_path, 3, giros={1: 90})
    vistas = []
    ed.miniaturas(ruta, 100, al_una=lambda i, png, giro: vistas.append((i, png[:8], giro)))
    assert [(i, g) for i, _p, g in vistas] == [(0, 0), (1, 90), (2, 0)] and all(p == b"\x89PNG\r\n\x1a\n" for _i, p, _g in vistas)


# --- números de página y marca de agua -----------------------------------------------------------------
def test_numeros_de_pagina(tmp_path, ctx):
    ruta = _pdf(tmp_path, 4)
    op = ed.OpcionesMarca(formato="Página 1 de 10", saltar_primera=True)
    reporte = ed.marcar([ruta], op, ctx)
    assert reporte == ["doc.pdf: ✅ 3 págs. numeradas"]
    textos = _textos(str(tmp_path / "doc_marcado.pdf"))
    assert "Página" not in textos[0] and "Página 1 de 3" in textos[1] and "Página 3 de 3" in textos[3]


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
def test_el_numero_queda_abajo_y_derecho_aunque_la_hoja_este_girada(tmp_path, ctx, giro):
    ruta = _pdf(tmp_path, 1, giros={0: giro})
    ed.marcar([ruta], ed.OpcionesMarca(formato="- 1 -", tamano_numero=24), ctx)
    with fitz.open(str(tmp_path / "doc_marcado.pdf")) as doc:
        p = doc[0]
        r = p.rect                                    # como se ve
        abajo = fitz.Rect(r.width * 0.35, r.height - 50, r.width * 0.65, r.height - 10)
        arriba = fitz.Rect(r.width * 0.35, 0, r.width * 0.65, 50)
        assert _tinta(p, abajo) > 3 * max(0.3, _tinta(p, arriba)), giro
        # Y se lee derecho: en la imagen tal como se ve, el número es más ancho que alto
        import numpy as np
        pix = p.get_pixmap(dpi=72)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., 0]
        filas, columnas = np.nonzero(img[int(pix.height - 50):, :] < 128)
        assert columnas.max() - columnas.min() > 1.5 * (filas.max() - filas.min()), giro


def test_numeros_solo_en_algunas_paginas_y_empezando_en_otro(tmp_path, ctx):
    ruta = _pdf(tmp_path, 5)
    ed.marcar([ruta], ed.OpcionesMarca(paginas="2-4", empezar_en=10, posicion="Arriba a la derecha"), ctx)
    textos = _textos(str(tmp_path / "doc_marcado.pdf"))
    assert textos[0].split()[-1] == "1" and "10" in textos[1] and "12" in textos[3] and "13" not in textos[4]


def test_marca_de_agua_de_texto_transparente(tmp_path, ctx):
    ruta = _pdf(tmp_path, 2)
    reporte = ed.marcar([ruta], ed.OpcionesMarca(numerar=False, marca="Texto", texto="BORRADOR", opacidad=0.2), ctx)
    assert reporte == ["doc.pdf: ✅ con marca de agua"]
    with fitz.open(str(tmp_path / "doc_marcado.pdf")) as doc:
        p = doc[0]
        assert "BORRADOR" in p.get_text()
        centro = fitz.Rect(200, 350, 400, 500)
        assert 0.5 < _tinta(p, centro) < 60           # se ve, pero apenas (transparente)


def test_marca_de_agua_de_imagen(tmp_path, ctx):
    ruta = _pdf(tmp_path, 1, giros={0: 90})
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (200, 0, 0, 255)).save(logo)
    ed.marcar([ruta], ed.OpcionesMarca(numerar=False, marca="Imagen", imagen=str(logo), opacidad=0.5), ctx)
    with fitz.open(str(tmp_path / "doc_marcado.pdf")) as doc:
        p = doc[0]
        r = p.rect
        assert len(p.get_images()) == 1
        assert _tinta(p, fitz.Rect(r.x0 + r.width * 0.45, r.y0 + r.height * 0.45, r.x0 + r.width * 0.55, r.y0 + r.height * 0.55)) > 20


def test_marcar_sin_nada_que_hacer_o_sin_texto(tmp_path, ctx):
    ruta = _pdf(tmp_path, 1)
    with pytest.raises(ErrorPDF):
        ed.marcar([ruta], ed.OpcionesMarca(numerar=False), ctx)
    with pytest.raises(ErrorPDF):
        ed.marcar([ruta], ed.OpcionesMarca(numerar=False, marca="Texto", texto="  "), ctx)
    with pytest.raises(ErrorPDF):
        ed.marcar([ruta], ed.OpcionesMarca(numerar=False, marca="Imagen", imagen=""), ctx)
    assert "❌" in ed.marcar([ruta], ed.OpcionesMarca(paginas="9"), ctx)[0]
    assert ed.texto_numero("1 / 10", 3, 7) == "3 / 7" and ed.texto_numero("1", 3, 7) == "3"


# --- contraseña ----------------------------------------------------------------------------------------
def test_proteger_y_quitar_la_clave(tmp_path, ctx):
    ruta = _pdf(tmp_path, 2)
    assert ed.proteger([ruta], CLAVE, Destino(), ctx, permitir_imprimir=True, permitir_copiar=False) == ["doc.pdf: ✅ protegido con contraseña"]
    protegido = str(tmp_path / "doc_protegido.pdf")
    with fitz.open(protegido) as doc:
        assert doc.needs_pass and not doc.authenticate("otra") and doc.authenticate(CLAVE)
        assert doc.permissions & fitz.PDF_PERM_PRINT and not doc.permissions & fitz.PDF_PERM_COPY
    assert ed.quitar_clave([protegido], "otra", Destino(), ctx) == ["doc_protegido.pdf: ❌ la contraseña no es correcta"]
    assert ed.quitar_clave([protegido], CLAVE, Destino(), ctx) == ["doc_protegido.pdf: ✅ sin contraseña"]
    with fitz.open(str(tmp_path / "doc_protegido_sin_clave.pdf")) as doc:
        assert not doc.needs_pass and not doc.is_encrypted and len(doc) == 2
    assert "no tiene contraseña" in ed.quitar_clave([ruta], CLAVE, Destino(), ctx)[0]
    with pytest.raises(ErrorPDF):
        ed.proteger([ruta], "123", Destino(), ctx)


# --- Office a PDF --------------------------------------------------------------------------------------
def test_office_elige_el_programa_y_avisa_si_no_hay(tmp_path, ctx, monkeypatch):
    assert ed._programa_de(".xlsx") == "excel" and ed._programa_de(".pptx") == "powerpoint" and ed._programa_de(".docx") == "word"
    monkeypatch.setattr(ed, "office_instalado", lambda: set())
    monkeypatch.setattr(ed, "buscar_libreoffice", lambda: None)
    with pytest.raises(ErrorPDF, match="LibreOffice"):
        ed.office_a_pdf([str(tmp_path / "a.docx")], Destino(), ctx)


@pytest.mark.skipif("word" not in ed.office_instalado(), reason="Sin Microsoft Word en esta PC")
def test_word_a_pdf_de_verdad(tmp_path, ctx):
    from docx import Document
    doc = Document()
    doc.add_heading("Informe de prueba", 1)
    doc.add_paragraph("Un párrafo con acentos: canción, año, pingüino.")
    ruta = tmp_path / "informe's.docx"
    doc.save(ruta)
    reporte = ed.office_a_pdf([str(ruta)], Destino(), ctx)
    assert reporte[0].startswith("informe's.docx: ✅ 1 pág.") and "Microsoft Office" in reporte[0]
    texto = _textos(str(tmp_path / "informe's.pdf"))[0]
    assert "Informe de prueba" in texto and "pingüino" in texto


# --- marca de agua: posición, tamaño, transparencia y vista previa ---------------------------------------
def _caja_tinta(p):
    """(x0, y0, x1, y1) de lo pintado, en partes de la hoja tal como se ve."""
    import numpy as np
    pix = p.get_pixmap(dpi=72)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., :3].min(axis=2)
    ys, xs = np.nonzero(img < 235)
    return xs.min() / pix.width, ys.min() / pix.height, xs.max() / pix.width, ys.max() / pix.height


def _hoja_limpia(tmp_path, giro=0):
    ruta = str(tmp_path / "limpia.pdf")
    with fitz.open() as doc:
        doc.new_page(width=420, height=595).set_rotation(giro)
        doc.save(ruta)
    return ruta


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
@pytest.mark.parametrize("marca", ["Texto", "Imagen"])
def test_las_nueve_posiciones(tmp_path, ctx, marca, giro):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (200, 0, 0, 255)).save(logo)
    ruta = _hoja_limpia(tmp_path, giro)
    for k, posicion in enumerate(ed.POSICIONES_MARCA):
        op = ed.OpcionesMarca(numerar=False, marca=marca, texto="MARCA", imagen=str(logo), opacidad=1.0, posicion_marca=posicion,
                              direccion="Horizontal", escala_texto=0.25, escala_imagen=0.25)
        assert "✅" in ed.marcar([ruta], op, ctx)[0]
        salida = tmp_path / "limpia_marcado.pdf"
        with fitz.open(str(salida)) as doc:
            x0, y0, x1, y1 = _caja_tinta(doc[0])
        salida.unlink()
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        assert (cx < 0.4, 0.45 < cx < 0.55, cx > 0.6)[k % 3] and (cy < 0.35, 0.44 < cy < 0.56, cy > 0.65)[k // 3], (posicion, cx, cy)
        assert x0 > 0.03 and x1 < 0.97 and y0 > 0.02 and y1 < 0.98, posicion


def test_marca_donde_se_arrastro_y_de_su_tamano(tmp_path, ctx):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (200, 0, 0, 255)).save(logo)
    op = ed.OpcionesMarca(numerar=False, marca="Imagen", imagen=str(logo), opacidad=1.0, posicion_marca=ed.LIBRE, centro=(0.3, 0.7),
                          escala_imagen=0.5)
    ed.marcar([_hoja_limpia(tmp_path)], op, ctx)
    with fitz.open(str(tmp_path / "limpia_marcado.pdf")) as doc:
        x0, y0, x1, y1 = _caja_tinta(doc[0])
    assert (x0, x1) == pytest.approx((0.05, 0.55), abs=0.01) and (y0 + y1) / 2 == pytest.approx(0.7, abs=0.01)


@pytest.mark.parametrize("marca", ["Texto", "Imagen"])
def test_la_transparencia_va_del_1_al_100(tmp_path, ctx, marca):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (0, 0, 0, 255)).save(logo)
    ruta = _hoja_limpia(tmp_path)
    oscuros = []
    for opacidad in (0.01, 0.33, 1.0):
        op = ed.OpcionesMarca(numerar=False, marca=marca, texto="MARCA", color="Negro", imagen=str(logo), opacidad=opacidad)
        ed.marcar([ruta], op, ctx)
        with fitz.open(str(tmp_path / "limpia_marcado.pdf")) as doc:
            oscuros.append(255 - min(doc[0].get_pixmap(dpi=72).samples))
        (tmp_path / "limpia_marcado.pdf").unlink()
    assert oscuros == [pytest.approx(255 * v, abs=4) for v in (0.01, 0.33, 1.0)]


def test_la_diagonal_sube_o_baja(tmp_path, ctx):
    import numpy as np
    for direccion, sube in ((ed.DIRECCIONES[0], True), (ed.DIRECCIONES[1], False)):
        ed.marcar([_hoja_limpia(tmp_path)], ed.OpcionesMarca(numerar=False, marca="Texto", opacidad=1.0, direccion=direccion), ctx)
        with fitz.open(str(tmp_path / "limpia_marcado.pdf")) as doc:
            pix = doc[0].get_pixmap(dpi=72)
        (tmp_path / "limpia_marcado.pdf").unlink()
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[..., 0]
        ys, xs = np.nonzero(img < 200)
        assert (np.corrcoef(xs, ys)[0, 1] < 0) == sube


def test_la_vista_previa_es_lo_que_sale(tmp_path, ctx):
    """Hoja + número + marca puestos uno encima de otro = la página que se guarda."""
    import io

    import numpy as np
    ruta = _pdf(tmp_path, 3, giros={1: 90})
    op = ed.OpcionesMarca(marca="Texto", texto="COPIA", opacidad=0.4, color="Rojo", posicion_marca="Abajo a la derecha",
                          escala_texto=0.4, saltar_primera=True)
    ed.marcar([ruta], op, ctx)
    png, w, h, total = ed.vista_hoja(ruta, 1, 600, 600)
    k = min(600 / w, 600 / h)
    hoja = Image.open(io.BytesIO(png)).convert("RGBA")
    assert total == 3 and w > h and ed.vista_numero(op, 0, total, w, h, k) is None
    numero = Image.open(io.BytesIO(ed.vista_numero(op, 1, total, w, h, k))).convert("RGBA").resize(hoja.size)
    marca, mw, mh = ed.vista_marca(op, w, h, k)
    marca = Image.open(io.BytesIO(marca)).convert("RGBA")
    marca.putalpha(marca.getchannel("A").point(lambda v: int(v * op.opacidad)))
    c = ed.centro_marca(fitz.Rect(0, 0, w, h), op, mw, mh)
    hoja.alpha_composite(numero)
    capa = Image.new("RGBA", hoja.size, (0, 0, 0, 0))
    capa.paste(marca, (round((c.x - mw / 2) * k), round((c.y - mh / 2) * k)))
    hoja.alpha_composite(capa)
    with fitz.open(str(tmp_path / "doc_marcado.pdf")) as doc:
        pix = doc[1].get_pixmap(matrix=fitz.Matrix(k, k), alpha=False)
        real = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(float)
    vista = np.asarray(hoja.convert("RGB")).astype(float)
    assert vista.shape == real.shape and np.abs(vista - real).mean() < 1.0
