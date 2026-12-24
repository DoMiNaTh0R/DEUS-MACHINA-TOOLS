# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
La rueda del ratón sobre un selector (lista desplegable, número, deslizador) que NO se está usando baja la
página, en vez de cambiarle el valor sin querer. El valor cambia con un clic o con el selector activo (con el
foco: después de hacerle clic o de llegar con Tab).

El filtro va en cada selector (lo ponen combo() y Deslizador al crearse), no en la app entera: así Python no
tiene que mirar uno por uno todos los eventos de todos los widgets, que hacía lento abrir pantallas y cambiar de tema.
"""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractScrollArea, QApplication

_filtro = None


def _activo(widget):
    """¿Se está usando? (tiene el foco él o una pieza suya, p. ej. el cuadro de texto de un número)."""
    foco = QApplication.focusWidget()
    return foco is not None and (foco is widget or widget.isAncestorOf(foco))


def _barra_que_baja(widget, vertical=True):
    """La barra de la página (el área con desplazamiento más cercana que de verdad se puede mover)."""
    padre = widget.parentWidget()
    while padre is not None:
        if isinstance(padre, QAbstractScrollArea):
            barra = padre.verticalScrollBar() if vertical else padre.horizontalScrollBar()
            if barra is not None and barra.maximum() > barra.minimum():
                return barra
        padre = padre.parentWidget()
    return None


class _RuedaSoloConFoco(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Type.Wheel or _activo(obj):
            return False
        delta = ev.angleDelta()
        barra = _barra_que_baja(obj, vertical=abs(delta.y()) >= abs(delta.x()))
        if barra is not None:
            QApplication.sendEvent(barra, ev)
        return True         # el selector no se entera: su valor no cambia


def vigilar(selector):
    """La rueda sobre este selector no le cambia el valor si no se está usando. Devuelve el mismo selector."""
    global _filtro
    if _filtro is None:
        _filtro = _RuedaSoloConFoco()
    if selector.focusPolicy() == Qt.FocusPolicy.WheelFocus:     # si no, la propia rueda le daba el foco y el siguiente giro ya cambiaba el valor
        selector.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    selector.installEventFilter(_filtro)
    return selector
