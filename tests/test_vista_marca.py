"""La vista previa de Marcar (PDF): se arrastra la marca, la rejilla y los deslizadores, y lo que se guarda."""
import pymupdf as fitz
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from deus_machina.servicios import pdf_editar as ed

from test_interfaz import _esperar, ui, ventana  # noqa: F401


@pytest.fixture
def pagina(ventana, tmp_path, qapp, monkeypatch):
    ruta = str(tmp_path / "doc.pdf")
    with fitz.open() as doc:
        for i in range(3):
            doc.new_page(width=420, height=595).insert_text((50, 80), f"hoja {i + 1}")
        doc.save(ruta)
    ventana.resize(1240, 800)
    ventana.ir_a("pdf")
    ventana.show()
    p = ventana.pagina("pdf")
    p.tabs.fijar("Marcar", emitir=True)
    p.recibir_archivos([ruta])
    p.c_marca.setCurrentText("Texto")
    _esperar(lambda: p.previa_marca._total == 3 and p.previa_marca.vista._marca is not None)
    return p


def _punto(vista, x, y):
    r = vista.hoja()
    return QPoint(round(r.x() + r.width() * x), round(r.y() + r.height() * y))


def test_se_arrastra_y_se_guarda_donde_quedo(pagina):
    v = pagina.previa_marca.vista
    assert pagina.opciones_marca().posicion_marca == "Al centro" and v._centro == pytest.approx((0.5, 0.5))
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=_punto(v, 0.52, 0.5))
    QTest.mouseMove(v, _punto(v, 0.4, 0.6))
    QTest.mouseMove(v, _punto(v, 0.32, 0.7))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=_punto(v, 0.32, 0.7))
    op = pagina.opciones_marca()
    assert op.posicion_marca == ed.LIBRE == pagina.lbl_marca_pos.text() and op.centro == pytest.approx((0.3, 0.7), abs=0.02)
    # Con las flechas se afina, y no se sale de la hoja
    QTest.keyClick(v, Qt.Key.Key_Right)
    assert pagina.opciones_marca().centro[0] == pytest.approx(op.centro[0] + 0.01)
    for _ in range(40):
        QTest.keyClick(v, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert pagina.opciones_marca().centro[1] == 1.0
    # La rejilla la devuelve a una de las nueve
    r = pagina.r_marca_pos
    QTest.mouseClick(r, Qt.MouseButton.LeftButton, pos=r._celda(0).center().toPoint())
    assert pagina.opciones_marca().posicion_marca == "Arriba a la izquierda" and v._centro[0] <= 0.5 and v._centro[1] < 0.5


def test_transparencia_libre_y_atajos(pagina):
    d = pagina.d_marca_opac
    assert pagina.opciones_marca().opacidad == 0.25
    d.numero.selectAll()
    QTest.keyClicks(d.numero, "73")
    assert pagina.opciones_marca().opacidad == 0.73 and pagina.previa_marca.vista._opacidad == 0.73 and d.barra.value() == 73
    d.numero.selectAll()
    QTest.keyClick(d.numero, Qt.Key.Key_Delete)
    QTest.keyClick(d.numero, Qt.Key.Key_Return)
    assert d.numero.text() == "73"                      # vacío no cuenta: vuelve el último valor
    d.fijar(1)
    assert pagina.opciones_marca().opacidad == 0.01 and d.numero.text() == "1"


def test_texto_e_imagen_recuerdan_su_tamano(pagina):
    assert (pagina.opciones_marca().escala_texto, pagina.opciones_marca().escala_imagen) == (0.7, 0.4)
    pagina.d_marca_tam.fijar(30)
    pagina.c_marca.setCurrentText("Imagen")
    assert pagina.d_marca_tam.valor() == 40
    pagina.d_marca_tam.fijar(15)
    pagina.c_marca.setCurrentText("Texto")
    op = pagina.opciones_marca()
    assert pagina.d_marca_tam.valor() == 30 and (op.escala_texto, op.escala_imagen) == (0.3, 0.15)


def test_pasar_de_pagina_y_paginas_sin_marca(pagina):
    previa = pagina.previa_marca
    assert previa.lbl_pagina.text() == "1 / 3" and not previa.b_antes.isEnabled()
    pagina.e_mar_pag.setText("1")
    _esperar(lambda: previa.vista._numero is not None and not previa._ocupado and not previa._reloj.isActive())
    previa.b_despues.click()
    _esperar(lambda: previa.vista._marca is None)
    assert previa.vista._marca is None and previa.vista._numero is None and "no le toca" in previa.lbl_nota.text()
    pagina.e_mar_pag.setText("")
    _esperar(lambda: previa.vista._marca is not None)
    assert previa.vista._numero is not None and previa.lbl_pagina.text() == "2 / 3"


def test_sin_pdf_o_con_uno_danado_hay_hoja_de_ejemplo(pagina, tmp_path):
    previa = pagina.previa_marca
    pagina.l_marcar.limpiar()
    _esperar(lambda: previa._total == 0)
    assert previa.vista._hoja is None and previa.vista._marca is not None and previa._medidas == (612.0, 792.0)
    malo = tmp_path / "malo.pdf"
    malo.write_bytes(b"nada que ver")
    pagina.recibir_archivos([str(malo)])
    _esperar(lambda: "malo.pdf" in previa.lbl_nota.text())
    assert "malo.pdf" in previa.lbl_nota.text() and previa.vista._marca is not None


def test_la_previa_no_trabaja_si_no_se_ve(pagina, monkeypatch):
    pagina.tabs.fijar("Unir", emitir=True)
    monkeypatch.setattr(pagina.previa_marca, "pedir", lambda *_a: pytest.fail("no está a la vista"))
    pagina.d_marca_opac.fijar(50)
    pagina.r_marca_pos._elegir(3)


def test_un_clic_fuera_de_la_marca_la_lleva_ahi(pagina):
    pagina.d_marca_tam.fijar(10)
    v = pagina.previa_marca.vista
    _esperar(lambda: v._caja[0] < 100)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=_punto(v, 0.8, 0.2))
    assert pagina.opciones_marca().centro == pytest.approx((0.8, 0.2), abs=0.02)
    antes = v._centro
    r = v.hoja()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=QPointF(r.x() - 4, r.center().y()).toPoint())     # fuera de la hoja: nada
    assert v._centro == antes
