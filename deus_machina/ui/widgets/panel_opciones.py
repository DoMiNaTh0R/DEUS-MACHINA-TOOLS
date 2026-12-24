# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
El panel de opciones de cada módulo: título, opciones (con desplazamiento si la ventana es baja: en 1080p
al 150 % hay poco alto) y abajo, siempre a la vista, lo que no cambia de lugar, como "Guardar en".
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

from deus_machina.ui.widgets.base import ancho_fijo, etiqueta, etiqueta_marca, fila, icono, separador

ANCHO_PANEL = 324


def grupo(titulo, nombre_icono, color, *piezas, extra=None):
    """Un bloque de opciones con su encabezado: icono, nombre y, a la derecha, un interruptor si lo tiene."""
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(6)
    v.addLayout(fila(icono(nombre_icono, color, 15), etiqueta(titulo, 12, 700, color=color), None, *([extra] if extra else []), espacio=7))
    for p in piezas:
        if isinstance(p, QWidget):
            v.addWidget(p)
        else:
            v.addLayout(p)
    return w


class PanelOpciones(QFrame):
    def __init__(self, titulo, nombre_icono, color, ancho=ANCHO_PANEL):
        super().__init__()
        self.setProperty("clase", "tarjeta")
        ancho_fijo(self, ancho)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        self.lbl_titulo = etiqueta_marca(titulo, 14)
        v.addLayout(fila(icono(nombre_icono, color, 17), self.lbl_titulo, None, espacio=8))

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        interno = QWidget()
        self._cuerpo = QVBoxLayout(interno)
        self._cuerpo.setContentsMargins(0, 0, 0, 0)
        self._cuerpo.setSpacing(10)
        self._cuerpo.addStretch(1)
        self.area.setWidget(interno)
        v.addWidget(self.area, 1)

        self._lay = v
        self._con_pie = False

    def agregar(self, *piezas):
        """Las opciones, de arriba abajo. Un número es un espacio."""
        for p in piezas:
            i = self._cuerpo.count() - 1
            if isinstance(p, int):
                self._cuerpo.insertSpacing(i, p)
            elif isinstance(p, QWidget):
                self._cuerpo.insertWidget(i, p)
            else:
                self._cuerpo.insertLayout(i, p)
        return self

    def al_pie(self, *piezas):
        """Lo que se queda abajo, fuera del desplazamiento."""
        if not self._con_pie:
            self._lay.addWidget(separador())
            self._con_pie = True
        for p in piezas:
            if isinstance(p, QWidget):
                self._lay.addWidget(p)
            else:
                self._lay.addLayout(p)
        return self
