# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Avisos: los que no bloquean (aparecen abajo a la derecha y se van solos) y los diálogos
que sí necesitan respuesta. Todos con el mismo estilo y siempre encima de su ventana.
"""
from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QVBoxLayout
from shiboken6 import isValid

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import MARCA, NARANJA, ROJO_TEXTO
from deus_machina.ui.widgets.base import (Ventanita, ancho_minimo, boton, boton_primario, escalar_arbol, etiqueta, etiqueta_logo,
                                          etiqueta_marca, icono, poner_tema)

_COLORES = {"info": "#62b0f0", "ok": MARCA, "aviso": NARANJA, "error": ROJO_TEXTO}
_ICONOS = {"info": "info", "ok": "check", "aviso": "alerta", "error": "alerta"}
_visibles = []


def _ventana_principal(widget=None):
    w = widget.window() if widget is not None else QApplication.activeWindow()
    if w is None:
        for cand in QApplication.topLevelWidgets():
            if cand.isVisible() and cand.objectName() == "ventana_principal":
                return cand
    return w


def aviso(texto, tipo="info", widget=None, ms=3800):
    """Mensaje que no interrumpe. Se acomoda con los demás abajo a la derecha."""
    ventana = _ventana_principal(widget)
    if ventana is None:
        print(f"[Aviso] {texto}")
        return
    caja = poner_tema(QFrame(ventana))
    caja.setProperty("clase", "aviso")
    caja.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    h = QHBoxLayout(caja)
    h.setContentsMargins(12, 10, 14, 10)
    h.setSpacing(10)
    h.addWidget(icono(_ICONOS.get(tipo, "info"), _COLORES.get(tipo, "#62b0f0"), 16))
    h.addWidget(etiqueta(texto, 12, envolver=True), 1)
    caja.setMaximumWidth(px(420))
    caja.adjustSize()
    efecto = QGraphicsOpacityEffect(caja)
    caja.setGraphicsEffect(efecto)
    _visibles.append(caja)
    _reacomodar(ventana)
    caja.show()
    caja.raise_()
    anim = QPropertyAnimation(efecto, b"opacity", caja)
    anim.setDuration(140)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.start()

    def _irse():
        salida = QPropertyAnimation(efecto, b"opacity", caja)
        salida.setDuration(220)
        salida.setStartValue(1.0)
        salida.setEndValue(0.0)
        salida.finished.connect(lambda: _quitar(caja, ventana))
        salida.start()
    QTimer.singleShot(ms, caja, _irse)


def _quitar(caja, ventana):
    if caja in _visibles:
        _visibles.remove(caja)
    if isValid(caja):
        caja.deleteLater()
    if isValid(ventana):
        _reacomodar(ventana)


def _reacomodar(ventana):
    # Un aviso puesto sobre una ventana que ya se cerró (y se borró) ya no existe: fuera de la lista
    _visibles[:] = [c for c in _visibles if isValid(c)]
    y = ventana.height() - px(92)
    for c in reversed(_visibles):
        if c.parent() is not ventana:
            continue
        c.adjustSize()
        y -= c.height()
        c.move(ventana.width() - c.width() - px(24), max(px(12), y))
        y -= 8


class Dialogo(Ventanita):
    """Pregunta o informa. Con padre: queda encima de la ventana sin robar nada más."""

    def __init__(self, parent, titulo, texto, botones, tipo="info", detalle=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)     # se lee la respuesta antes de que se borre
        self.setWindowTitle(titulo)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(px(420))
        self.setMaximumWidth(px(640))
        self.respuesta = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 16)
        lay.setSpacing(12)
        cab = QHBoxLayout()
        cab.setSpacing(12)
        cab.addWidget(etiqueta_logo(40))
        cab.addWidget(etiqueta_marca(titulo, 15, color=_COLORES.get(tipo)), 1)
        lay.addLayout(cab)
        cuerpo = etiqueta(texto, 13, envolver=True)
        cuerpo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(cuerpo)
        if detalle:
            d = etiqueta(detalle, 12, rol="secundario", envolver=True)
            lay.addWidget(d)
        pie = QHBoxLayout()
        pie.addStretch(1)
        self._por_defecto = None
        for i, (txt, valor, estilo_btn) in enumerate(botones):
            if estilo_btn == "primario":
                b = boton_primario(txt, alto=36)
                b.setProperty("tipo", "primario")
            else:
                b = boton(txt, estilo_btn, alto=36)
            ancho_minimo(b, 92)
            b.clicked.connect(lambda _=False, v=valor: self._responder(v))
            pie.addWidget(b)
            if estilo_btn == "primario":
                self._por_defecto = b
        lay.addLayout(pie)
        escalar_arbol(self)

    def _responder(self, valor):
        self.respuesta = valor
        self.accept()


def informar(parent, titulo, texto, tipo="info"):
    Dialogo(parent, titulo, texto, [("Aceptar", True, "primario")], tipo).exec()


def error(parent, titulo, texto):
    Dialogo(parent, titulo, texto, [("Aceptar", True, "primario")], "error").exec()


def advertir(parent, titulo, texto):
    Dialogo(parent, titulo, texto, [("Aceptar", True, "primario")], "aviso").exec()


def preguntar(parent, titulo, texto, si="Sí", no="No", tipo="aviso", no_por_defecto=False):
    """True si responde que sí. no_por_defecto: lo peligroso queda como botón secundario."""
    botones = ([(si, True, "normal"), (no, False, "primario")] if no_por_defecto
               else [(no, False, "normal"), (si, True, "primario")])
    d = Dialogo(parent, titulo, texto, botones, tipo)
    d.exec()
    return bool(d.respuesta)


def preguntar_tres(parent, titulo, texto, si, no, cancelar="Cancelar", tipo="aviso"):
    """True (si), False (no) o None (cancelar o cerrar la ventana)."""
    d = Dialogo(parent, titulo, texto, [(cancelar, None, "normal"), (no, False, "normal"), (si, True, "primario")], tipo)
    d.exec()
    return d.respuesta

