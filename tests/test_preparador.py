# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Preparar pantallas por adelantado no debe estorbar: ni foco, ni pantalla actual, ni trabajos, ni medidas."""
import pytest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget

from deus_machina.ui import preparador as mod
from deus_machina.ui.tema import motor
from deus_machina.ui.tema.escala import escala


@pytest.fixture
def ventana(qtbot, qapp, monkeypatch):
    from deus_machina.servicios.ocr import extraer
    from deus_machina.ui import actualizaciones, puente
    from deus_machina.ui import ventana as modulo
    puente.instalar()
    motor.instalar(qapp)
    escala.fijar(1.0)
    motor.aplicar("Cyberpunk City", guardar=False)
    monkeypatch.setattr(modulo.QTimer, "singleShot", lambda *_a: None)      # sin preguntar por actualizaciones
    monkeypatch.setattr(modulo, "salir_ya", lambda _c=0: None)              # al cerrarla, la app termina el proceso
    monkeypatch.setattr(modulo.VentanaPrincipal, "_alto_pantalla", lambda _s: 1080)
    v = modulo.VentanaPrincipal()
    v._cierre_forzado = True
    v.resize(1240, 800)
    v.show()
    qtbot.waitExposed(v)
    v.activateWindow()
    qtbot.waitUntil(v.isActiveWindow)
    yield v
    actualizaciones.estado.ventana = None
    extraer.motor.on_estado = None
    v.close()
    v.deleteLater()
    escala.fijar(1.0)
    motor.aplicar("Cyberpunk City", guardar=False)


@pytest.fixture
def quieto(monkeypatch):
    monkeypatch.setattr(mod, "ms_sin_tocar_nada", lambda: 5000)
    monkeypatch.setattr(mod, "ESPERA_INICIAL_MS", 0)
    monkeypatch.setattr(mod, "ENTRE_PASOS_MS", 0)


def test_prepara_todo_sin_moverte_de_donde_estas(ventana, qtbot, quieto, monkeypatch):
    """Escribiendo en una pantalla mientras se arman las demás: el foco y la pantalla no cambian, y nada «entra»."""
    from deus_machina.ui.paginas.base import Pagina
    entradas = []
    ventana.ir_a("ocr")
    monkeypatch.setattr(Pagina, "al_entrar", lambda self: entradas.append(self.clave))
    ventana.pagina("ocr").e_paginas.setFocus()
    antes = ventana.focusWidget()
    ventanas = {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()}
    p = mod.Preparador(ventana)
    p.empezar()
    qtbot.waitUntil(lambda: not p._faltan, timeout=20000)
    assert ventana.pila.currentWidget() is ventana.pagina("ocr") and ventana._actual == "ocr"
    assert ventana.focusWidget() is antes and antes is not None
    assert not entradas and not ventana._armadas
    assert {id(w) for w in QApplication.topLevelWidgets() if w.isVisible()} == ventanas
    from deus_machina.ui.ventana import PAGINAS
    assert set(ventana._paginas) == set(PAGINAS)
    assert not any(ventana.pagina(k).isVisible() for k in PAGINAS if k != "ocr")


def test_no_hace_nada_si_estorbaria(ventana, qtbot, quieto, monkeypatch):
    from deus_machina.ui.actividad import actividad
    p = mod.Preparador(ventana)
    assert p.se_puede()
    with monkeypatch.context() as m:
        m.setattr(mod, "ms_sin_tocar_nada", lambda: 200)
        assert not p.se_puede(), "acabas de mover el ratón"
    with monkeypatch.context() as m:
        m.setattr(ventana, "isActiveWindow", lambda: False)
        assert not p.se_puede(), "estás en otro programa"
    i = actividad.iniciar("video", "algo")
    assert not p.se_puede(), "hay un trabajo en marcha"
    actividad.terminar(i)
    menu = QMenu(ventana)
    menu.addAction("x")
    menu.popup(ventana.pos())
    assert not p.se_puede(), "hay un menú abierto"
    menu.close()
    d = QDialog(ventana)
    d.setModal(True)
    d.show()
    assert not p.se_puede(), "hay un diálogo abierto"
    d.close()
    ventana.showMinimized()
    assert not p.se_puede()


def test_entrar_a_una_pantalla_a_medio_preparar_no_la_duplica(ventana):
    while "audio" not in ventana._armadas:
        assert not ventana.adelantar("audio")
    a_medias = ventana._armadas["audio"]
    ventana.ir_a("audio")
    assert ventana.pagina("audio") is a_medias and ventana.pila.currentWidget() is a_medias
    assert ventana.adelantar("audio") and ventana.pila.indexOf(a_medias) >= 0 and "audio" not in ventana._armadas


def test_si_una_falla_sigue_con_las_demas(ventana, qtbot, quieto, monkeypatch):
    original = ventana.adelantar

    def _adelantar(clave):
        if clave == "pdf":
            raise RuntimeError("no se pudo")
        return original(clave)
    monkeypatch.setattr(ventana, "adelantar", _adelantar)
    monkeypatch.setattr(mod, "ORDEN", ("pdf", "audio"))
    p = mod.Preparador(ventana)
    p.empezar()
    qtbot.waitUntil(lambda: not p._faltan, timeout=10000)
    assert "audio" in ventana._paginas and "pdf" not in ventana._paginas


def _medidas(p):
    r = []
    for w in p.findChildren(QWidget):
        lay = w.layout()
        m = lay.contentsMargins() if lay else None
        r.append((type(w).__name__, w.font().pixelSize(), w.minimumHeight(), w.maximumHeight(), w.minimumWidth(),
                  (m.left(), m.top(), lay.spacing()) if m else None))
    return r


def test_preparada_y_luego_agrandada_mide_lo_mismo_que_abierta_en_grande(ventana, qtbot, qapp):
    """Las medidas de las que no se ven se ponen al día al entrar: tiene que quedar igual que si se abriera ahora."""
    from deus_machina.ui.ventana import VentanaPrincipal
    while not ventana.adelantar("pdf"):
        pass
    escala.fijar(1.3)
    ventana.ir_a("pdf")
    qapp.processEvents()
    otra = VentanaPrincipal()
    qtbot.addWidget(otra)
    escala.fijar(1.3)
    otra.ir_a("pdf")
    qapp.processEvents()
    assert _medidas(ventana.pagina("pdf")) == _medidas(otra.pagina("pdf"))


def test_la_pantalla_escondida_no_empuja_a_la_que_se_ve(ventana, qapp):
    ventana.ir_a("ajustes")
    ventana.ir_a("inicio")
    ventana.pagina("ajustes").setMinimumSize(3000, 3000)
    assert ventana.pila.minimumSizeHint().width() < 2000
