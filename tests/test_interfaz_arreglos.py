"""Interfaz: rueda del ratón, Organizar PDF, previsualizaciones, valores por defecto y Unir videos."""
import os

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QWheelEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


@pytest.fixture(autouse=True)
def _tema(qapp):
    from deus_machina.ui.tema import motor
    motor.instalar(qapp)


# --- rueda del ratón ----------------------------------------------------------------------
def _rueda(widget, pasos=-1):
    """Un giro de rueda (negativo = hacia abajo) encima del widget."""
    centro = QPointF(widget.rect().center())
    ev = QWheelEvent(centro, QPointF(widget.mapToGlobal(centro.toPoint())), QPoint(0, 0), QPoint(0, 120 * pasos),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)


@pytest.fixture
def pagina_larga(qtbot):
    from deus_machina.ui.rueda import vigilar
    from deus_machina.ui.widgets.base import combo
    area = QScrollArea()
    area.setWidgetResizable(True)
    contenido = QWidget()
    lay = QVBoxLayout(contenido)
    c = combo([f"Opción {i}" for i in range(10)], "Opción 3")
    s = vigilar(QSpinBox())
    s.setRange(0, 100)
    s.setValue(50)
    otro = QLineEdit()          # lo que se está usando: los selectores no tienen el foco
    lay.addWidget(otro)
    lay.addWidget(c)
    lay.addWidget(s)
    lay.addSpacing(3000)
    area.setWidget(contenido)
    area.resize(300, 300)
    qtbot.addWidget(area)
    area.show()
    qtbot.waitExposed(area)
    area.activateWindow()
    otro.setFocus()
    qtbot.waitUntil(otro.hasFocus)
    return area, c, s


def test_rueda_sobre_selector_sin_usar_baja_la_pagina(pagina_larga):
    area, c, s = pagina_larga
    barra = area.verticalScrollBar()
    assert barra.value() == 0
    _rueda(c)
    assert c.currentText() == "Opción 3" and barra.value() > 0
    antes = barra.value()
    _rueda(s)
    assert s.value() == 50 and barra.value() > antes


def test_selectores_no_toman_el_foco_con_la_rueda(pagina_larga):
    _area, c, s = pagina_larga
    assert c.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert s.focusPolicy() == Qt.FocusPolicy.StrongFocus


def test_rueda_sobre_selector_activo_cambia_el_valor(pagina_larga, qtbot):
    area, c, _s = pagina_larga
    area.activateWindow()
    c.setFocus()
    qtbot.waitUntil(c.hasFocus)
    _rueda(c)
    assert c.currentText() == "Opción 4" and area.verticalScrollBar().value() == 0


def test_rueda_fuera_de_una_pagina_con_desplazamiento_no_cambia_nada(qtbot):
    from deus_machina.ui.widgets.base import combo
    c = combo(["a", "b", "c"], "b")
    qtbot.addWidget(c)
    c.show()
    _rueda(c)
    assert c.currentText() == "b"


# --- Organizar PDF: arrastrar para reordenar ------------------------------------------------
def _png(color, ancho=60, alto=80):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (ancho, alto), color).save(buf, "PNG")
    return buf.getvalue()


class _Arrastre:
    """Lo que trae un evento de arrastre (Qt solo da el origen en un arrastre de verdad)."""

    def __init__(self, origen, punto):
        from PySide6.QtCore import QMimeData
        self._origen, self._punto = origen, QPointF(punto)
        self.datos = QMimeData()
        self.datos.setData("application/x-dmt-hojas", b"hojas")
        self.aceptado = None

    def source(self):
        return self._origen

    def position(self):
        return self._punto

    def mimeData(self):
        return self.datos

    def setDropAction(self, _accion):
        pass

    def accept(self):
        self.aceptado = True

    def ignore(self):
        self.aceptado = False


@pytest.fixture
def hojas(qtbot):
    from deus_machina.ui.widgets.hojas import Hojas
    h = Hojas()
    qtbot.addWidget(h)
    h.resize(760, 600)
    colores = ["#c0392b", "#2980b9", "#27ae60", "#8e44ad", "#f39c12", "#16a085", "#d35400", "#7f8c8d"]
    for i, c in enumerate(colores):
        h.agregar_hoja(i, _png(c))
    h.show()
    qtbot.waitExposed(h)
    return h


def _rect(h, n):
    return h.visualItemRect(h.item(n))


def test_soltar_en_la_mitad_izquierda_o_derecha_de_una_hoja(hojas):
    h = hojas
    r = _rect(h, 2)
    assert h.lugar_para(QPoint(r.left() + 4, r.center().y()))[0] == 2      # antes de la 3
    assert h.lugar_para(QPoint(r.right() - 4, r.center().y()))[0] == 3     # después de la 3
    r3 = _rect(h, 3)
    entre = (r.right() + r3.left()) // 2
    assert h.lugar_para(QPoint(entre, r.top() + 2))[0] == 3                # en el hueco: también vale
    ultima = _rect(h, 7)
    assert h.lugar_para(QPoint(h.viewport().width() - 3, ultima.center().y()))[0] == 8     # al final
    assert h.lugar_para(QPoint(ultima.center().x(), h.viewport().height() - 3))[0] in (7, 8)


def test_arrastrar_varias_hojas_las_lleva_juntas_con_barra_de_donde_caen(hojas):
    from deus_machina.ui.tema.motor import legible
    from deus_machina.ui.tema.tokens import MARCA
    h = hojas
    h.item(0).setSelected(True)
    h.item(1).setSelected(True)
    r5 = _rect(h, 5)
    punto = QPoint(r5.right() - 6, r5.center().y())
    ev = _Arrastre(h, punto)
    h.dragEnterEvent(ev)
    h.dragMoveEvent(ev)
    assert ev.aceptado and h._lugar[0] == 6
    # La barra de color se ve a la derecha de la hoja 6
    imagen = h.viewport().grab().toImage()
    x = min(h.viewport().width() - 3, r5.right() + 5)
    dpr = imagen.devicePixelRatio()
    color = imagen.pixelColor(int(x * dpr), int(r5.center().y() * dpr))
    esperado = QColor(legible(MARCA))
    assert abs(color.green() - esperado.green()) < 40 and abs(color.red() - esperado.red()) < 40
    h.dropEvent(ev)
    assert h.orden() == [2, 3, 4, 5, 0, 1, 6, 7] and h._lugar is None
    assert [h.item(n).text() for n in (0, 4, 5, 6)] == ["1 · antes 3", "5 · antes 1", "6 · antes 2", "7"]
    assert {h.row(i) for i in h.selectedItems()} == {4, 5}       # siguen elegidas


def test_soltar_algo_que_no_es_una_hoja_no_mueve_nada(hojas):
    h = hojas
    h.item(0).setSelected(True)
    ev = _Arrastre(None, _rect(h, 4).center())
    h.dragEnterEvent(ev)
    assert ev.aceptado is False
    h.dropEvent(ev)
    assert h.orden() == list(range(8))


def test_quitada_dice_antes_en_gris(hojas):
    from deus_machina.ui.widgets.hojas import texto_hoja
    h = hojas
    h.item(2).setSelected(True)
    h.quitar()
    assert h.item(2).text() == "Quitada · antes 3" and h.item(3).text() == "3 · antes 4"
    assert texto_hoja(1, 1, False) == ("1", "") and texto_hoja(2, 5, False) == ("2", "antes 5")
    h.grab()                                     # se dibuja sin errores


# --- previsualizaciones -------------------------------------------------------------------
def test_la_lista_muestra_la_imagen_y_la_primera_pagina(qtbot, tmp_path):
    from PIL import Image
    from deus_machina.nucleo.carga import fitz
    from deus_machina.ui import puente
    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    puente.instalar()                       # las miniaturas llegan a la lista por el puente con la interfaz
    foto = tmp_path / "foto.jpg"
    Image.new("RGB", (400, 300), "#3366cc").save(foto)
    doc_pdf = tmp_path / "doc.pdf"
    with fitz.open() as d:
        d.new_page().insert_text((72, 72), "Hola")
        d.save(doc_pdf)
    otro = tmp_path / "carta.docx"
    otro.write_bytes(b"no es una imagen")
    lista = ListaArchivos("pdf", "#1c7a55", "#2cc985", miniaturas=True)
    qtbot.addWidget(lista)
    lista.resize(500, 400)
    lista.agregar([str(foto), str(doc_pdf), str(otro)])
    lista.show()
    qtbot.waitExposed(lista)
    rutas = [str(foto), str(doc_pdf), str(otro)]
    qtbot.waitUntil(lambda: all(r in lista._minis for r in rutas), timeout=10000)
    assert not lista._minis[str(foto)].isNull() and not lista._minis[str(doc_pdf)].isNull()
    assert lista._minis[str(otro)] is None          # sin previsualización: queda el icono
    lista.grab()


def test_sin_miniaturas_la_lista_no_lee_nada(qtbot, tmp_path):
    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    lista = ListaArchivos("pdf", "#1c7a55", "#2cc985")
    qtbot.addWidget(lista)
    assert lista.delegado.miniatura_de is None


# --- página de PDF: valores de fábrica y previsualizaciones en todas sus listas -------------
from test_pdf_nuevo import esperar, pagina  # noqa: E402,F401


def test_pdf_valores_de_fabrica(pagina):
    assert not pagina.i_img_a4.isChecked() and pagina.s_dpi.valor() == "300 DPI" and pagina.s_dpi.isEnabled()
    assert not pagina.fila_margen.isEnabled() and "todos sus píxeles" in pagina.lbl_dpi.text()
    pagina.i_img_a4.setChecked(True)
    assert pagina.fila_margen.isEnabled() and "se reducen" in pagina.lbl_dpi.text()
    assert pagina.c_dpi.currentText() == "300 DPI"
    for lista in (pagina.l_unir, pagina.l_div, pagina.l_img, pagina.l_p2i, pagina.l_office, pagina.l_comp,
                  pagina.l_marcar, pagina.l_prot, pagina.l_rep):
        assert lista.delegado.miniatura_de is not None


def test_imagenes_a_pdf_desde_la_pagina_sale_del_tamano_real(pagina, qtbot, tmp_path):
    from PIL import Image
    from deus_machina.nucleo.carga import fitz
    m = pagina.m_
    foto = tmp_path / "foto.jpg"
    Image.new("RGB", (2480, 3508), "white").save(foto)
    pagina.tabs.fijar("Convertir", emitir=True)
    pagina.modo_conv.setCurrentText(m.IMG_A_PDF)
    pagina.recibir_archivos([str(foto)])
    pagina.iniciar_conversion()
    esperar(pagina, qtbot, m.CON)
    with fitz.open(tmp_path / "Imagenes_Unidas.pdf") as d:
        assert (round(d[0].rect.width), round(d[0].rect.height)) == (595, 842)
