"""Extractor de texto: Word y Markdown con títulos y párrafos, elegir páginas y leer una captura. Sin el motor real."""
import os

import numpy as np
import pytest

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios.archivo_unico import ArchivoUnico
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.ocr import documento
from deus_machina.servicios.ocr import extraer as ocr

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

# Lo que "lee" el motor falso en una hoja escaneada: un título grande y dos párrafos (alto de renglón 20 px)
HOJA = [("Informe anual", 40, 50, 600, 110),
        ("Este es el primer renglón del primer párrafo y sigue hasta", 40, 150, 760, 170),
        ("el margen derecho de la hoja.", 40, 175, 400, 195),
        ("El segundo párrafo empieza después de un hueco y llega al", 40, 240, 760, 260),
        ("final de su renglón también para probar los guio-", 40, 265, 760, 285),
        ("nes al final.", 40, 290, 230, 310)]


def _caja(t, x0, y0, x1, y1):
    return (t, [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], [], 0.98)


class MotorConCajas:
    def __init__(self):
        self.modo = None
        self.gpu_fallida = False
        self.on_estado = None
        self.lecturas = 0

    def esta_listo(self, modo):
        return self.modo == modo

    def asegurar(self, modo, **_):
        self.modo = modo

    def predecir(self, img, cajas=False, **_):
        self.lecturas += 1
        return [_caja(*r) for r in HOJA] if cajas else [r[0] for r in HOJA]

    def vaciar_cache(self):
        pass

    def cerrar(self):
        pass


@pytest.fixture
def motor(monkeypatch):
    falso = MotorConCajas()
    monkeypatch.setattr(ocr, "motor", falso)
    return falso


def _pdf(tmp_path, tipos, nombre="doc.pdf"):
    """'t': página con texto propio (un título de 24 pt y un párrafo); 'e': escaneada (solo imagen)."""
    ruta = tmp_path / nombre
    with fitz.open() as doc:
        for n, tipo in enumerate(tipos, 1):
            p = doc.new_page()
            if tipo == "t":
                p.insert_text((50, 80), f"Capitulo {n}", fontsize=24)
                p.insert_textbox(fitz.Rect(50, 110, 550, 400), "Texto normal de la pagina con suficientes palabras " * 6, fontsize=11)
            else:
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 200, 200), False)
                pix.set_rect(pix.irect, (255, 255, 255))
                p.insert_image(p.rect, pixmap=pix)
        doc.save(ruta)
    return str(ruta)


# --- de renglones a títulos y párrafos -------------------------------------------------------------------
def test_bloques_titulo_parrafos_y_guiones():
    bloques = documento.bloques(HOJA)
    assert bloques[0] == (documento.TITULO, "Informe anual")
    assert [t for t, _ in bloques[1:]] == [documento.PARRAFO, documento.PARRAFO]
    assert bloques[1][1] == "Este es el primer renglón del primer párrafo y sigue hasta el margen derecho de la hoja."
    assert bloques[2][1].endswith("probar los guiones al final.")         # "guio-" + "nes" se junta
    assert documento.bloques([]) == []


def test_numeros_de_lista_leidos_aparte_se_juntan_con_su_texto():
    lineas = [_caja("1.", 40, 100, 60, 120), _caja("Introduce yourself", 80, 100, 300, 120),
              _caja("2.", 40, 130, 60, 150), _caja("Talk about the rules", 80, 131, 320, 151),
              _caja("Lejos a la derecha", 700, 160, 900, 180)]
    assert documento.a_texto(lineas).split("\n") == ["1. Introduce yourself", "2. Talk about the rules", "Lejos a la derecha"]
    assert [t for t, _ in documento.bloques(documento.renglones_de_cajas(lineas))][:2] == [documento.LISTA, documento.LISTA]


def test_bloques_listas_y_subtitulos():
    renglones = [("Requisitos", 40, 50, 300, 78),
                 ("- Traer identificación oficial vigente", 40, 100, 500, 120),
                 ("- Llegar quince minutos antes", 40, 125, 420, 145),
                 ("1) Firmar la hoja de registro", 40, 150, 420, 170)]
    tipos = [t for t, _ in documento.bloques(renglones)]
    assert tipos == [documento.SUBTITULO, documento.LISTA, documento.LISTA, documento.LISTA]


def test_markdown_y_word(tmp_path):
    paginas = [(1, documento.bloques(HOJA)), (2, [(documento.LISTA, "• Un punto"), (documento.PARRAFO, "Fin.")])]
    md = documento.a_markdown(paginas)
    assert "## Informe anual" in md and "- Un punto" in md and "<!-- Página 2 -->" in md
    ruta = documento.a_word(paginas, str(tmp_path / "a.docx"), titulo="Prueba\x07")
    from docx import Document
    doc = Document(ruta)
    estilos = [(p.style.name, p.text) for p in doc.paragraphs if p.text]
    assert estilos[0] == ("Heading 1", "Informe anual") and ("List Bullet", "Un punto") in estilos


# --- extraer a Word / Markdown ---------------------------------------------------------------------------
@pytest.mark.parametrize("formato,ext", [("md", ".md"), ("docx", ".docx")])
def test_pdf_mixto_a_documento(tmp_path, motor, ctx, formato, ext):
    ruta = _pdf(tmp_path, "te")
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(Destino(), formato=formato), ctx)
    assert ok, msg
    salida = tmp_path / f"doc_OCR{ext}"
    if ext == ".md":
        texto = salida.read_text(encoding="utf-8")
        assert "## Capitulo 1" in texto and "## Informe anual" in texto and "Texto normal de la pagina" in texto
    else:
        from docx import Document
        titulos = [p.text for p in Document(str(salida)).paragraphs if p.style.name.startswith("Heading")]
        assert titulos == ["Capitulo 1", "Informe anual"]
    assert motor.lecturas == 1                       # solo la página escaneada pasa por el motor


def test_imagen_a_markdown(tmp_path, motor, ctx):
    from PIL import Image
    ruta = tmp_path / "foto.png"
    Image.new("RGB", (800, 400), "white").save(ruta)
    ok, msg = ocr.extraer(str(ruta), ocr.OpcionesOCR(Destino(), formato="md"), ctx)
    assert ok and "Markdown" in msg
    assert (tmp_path / "foto_OCR.md").read_text(encoding="utf-8").startswith("## Informe anual")


def test_markdown_unido(tmp_path, motor, ctx):
    unir = ArchivoUnico("Texto unido OCR", ".md")
    a, b = _pdf(tmp_path, "t", "a.pdf"), _pdf(tmp_path, "t", "b.pdf")
    for r in (a, b):
        assert ocr.extraer(r, ocr.OpcionesOCR(Destino(), formato="md", unir=unir), ctx)[0]
    assert unir.ruta.endswith(".md") and unir.partes == 2
    texto = open(unir.ruta, encoding="utf-8").read()
    assert texto.index("a.pdf") < texto.index("b.pdf") and texto.count("## Capitulo 1") == 2


# --- solo algunas páginas --------------------------------------------------------------------------------
def test_solo_las_paginas_pedidas(tmp_path, motor, ctx):
    ruta = _pdf(tmp_path, "tetet")
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(Destino(), paginas="1, 3-4"), ctx)
    assert ok, msg
    texto = (tmp_path / "doc_OCR_IA.txt").read_text(encoding="utf-8")
    assert "--- Página 1 ---" in texto and "--- Página 3 ---" in texto and "--- Página 4 ---" in texto
    assert "--- Página 2 ---" not in texto and "--- Página 5 ---" not in texto
    assert motor.lecturas == 1                       # de las pedidas, solo la 4 es escaneada


def test_paginas_imposibles_se_omiten_sin_crear_nada(tmp_path, motor, ctx):
    ruta = _pdf(tmp_path, "tt")
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(Destino(), paginas="5"), ctx)
    assert not ok and msg.startswith("⏭") and "2" in msg
    assert sorted(os.listdir(tmp_path)) == ["doc.pdf"]


# --- una captura -----------------------------------------------------------------------------------------
def test_leer_una_captura(motor, ctx):
    texto = ocr.leer_imagen(np.zeros((400, 800, 3), dtype=np.uint8), ocr.OpcionesOCR(), ctx)
    partes = texto.split("\n\n")
    assert partes[0] == "Informe anual" and len(partes) == 3 and "guiones" in partes[2]


def test_imagen_a_bgr_amplia_las_capturas_chicas(qapp):
    from PySide6.QtGui import QColor, QImage
    from deus_machina.ui.dialogos.captura import imagen_a_bgr
    chica = QImage(300, 100, QImage.Format.Format_ARGB32)
    chica.fill(QColor(255, 0, 0))
    bgr = imagen_a_bgr(chica)
    assert bgr.shape == (200, 600, 3) and tuple(bgr[10, 10]) == (0, 0, 255)
    grande = QImage(1200, 500, QImage.Format.Format_RGB32)
    grande.fill(QColor(0, 0, 255))
    assert imagen_a_bgr(grande).shape == (500, 1200, 3) and imagen_a_bgr(QImage()) is None


# --- la pantalla -----------------------------------------------------------------------------------------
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
    monkeypatch.setattr(base, "mostrar_resumen", lambda *_a, **_k: None)
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos = []
    monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: p.avisos.append(texto))
    yield p
    ocr.motor.on_estado = None


def test_pantalla_formatos_y_paginas(pagina):
    from deus_machina.ui.paginas import ocr as m
    assert list(m.FORMATOS) == [m.TXT, m.WORD, m.MD, m.BUSCABLE]
    pagina.s_formato.fijar(m.WORD, emitir=True)
    assert pagina.panel.btn_iniciar.text() == "PASAR A WORD" and pagina.chk_unir.isHidden() and not pagina.e_paginas.isHidden()
    pagina.s_formato.fijar(m.MD, emitir=True)
    assert not pagina.chk_unir.isHidden() and pagina.chk_unir.text().endswith(".md")
    pagina.s_formato.fijar(m.BUSCABLE, emitir=True)
    assert pagina.e_paginas.isHidden() and pagina.lbl_paginas.isHidden()


def test_pantalla_de_punta_a_punta_con_paginas(pagina, qtbot, tmp_path):
    from deus_machina.ui.paginas import ocr as m
    ruta = _pdf(tmp_path, "ttt")
    pagina.recibir_archivos([ruta])
    pagina.s_formato.fijar(m.MD, emitir=True)
    pagina.e_paginas.setText("2")
    pagina.iniciar()
    qtbot.waitUntil(lambda: pagina.lote is None, timeout=30000)
    texto = (tmp_path / "doc_OCR.md").read_text(encoding="utf-8")
    assert "<!-- Página 2 -->" in texto and "<!-- Página 1 -->" not in texto


def test_pegar_imagen(pagina, qtbot, monkeypatch, qapp):
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    from deus_machina.ui.dialogos import captura
    mostrados = []
    monkeypatch.setattr(captura, "mostrar_texto", lambda _v, texto, motor="": mostrados.append(texto))
    QApplication.clipboard().clear()
    pagina.pegar_imagen()
    assert "No hay ninguna imagen" in pagina.avisos[-1]
    img = QImage(400, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    QApplication.clipboard().setImage(img)
    pagina.pegar_imagen()
    qtbot.waitUntil(lambda: bool(mostrados), timeout=15000)
    assert mostrados[0].startswith("Informe anual") and pagina.b_pegar.isEnabled() and pagina.avisos[-1] == "Texto copiado."
