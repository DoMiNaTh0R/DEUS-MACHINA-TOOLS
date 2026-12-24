# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Botón segmentado: las pestañas de cada módulo y las opciones de "uno de varios"."""
from PySide6.QtCore import Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import t
from deus_machina.ui.tema.tokens import MARCA, mezcla
from deus_machina.ui.widgets.base import alto_fijo, fuente, poner_fuente


class Segmentado(QFrame):
    cambio = Signal(str)

    def __init__(self, opciones, actual=None, alto=34, expandir=False, compacto=False, al_cambiar=None):
        super().__init__()
        self.setProperty("clase", "seg")
        self._alto = alto
        self._expandir = expandir
        self._compacto = compacto
        self._grupo = QButtonGroup(self)
        self._grupo.setExclusive(True)
        self._botones = {}
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(3, 3, 3, 3)
        self._lay.setSpacing(2)
        self.fijar_opciones(opciones, actual)
        if al_cambiar:
            self.cambio.connect(al_cambiar)

    def _medir(self, b, texto):
        # La opción elegida va en negrita: se reserva ese ancho para que no se corte
        ancho = QFontMetrics(fuente(12 if self._compacto else 13, 600)).horizontalAdvance(texto)
        if self._expandir:
            self._lay.setStretch(self._lay.indexOf(b), ancho)     # al repartir, a cada opción según su texto
        else:
            b.setMinimumWidth(ancho + px(30))

    def reescalar(self):
        for texto, b in self._botones.items():
            self._medir(b, texto)

    def fijar_opciones(self, opciones, actual=None):
        for b in self._botones.values():
            self._grupo.removeButton(b)
            self._lay.removeWidget(b)
            b.hide()
            b.deleteLater()
        self._botones = {}
        for o in opciones:
            b = QPushButton(o)
            b.setProperty("clase", "seg_item")
            b.setCheckable(True)
            alto_fijo(b, self._alto - 8)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if self._expandir:
                b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                b.setMinimumWidth(0)
            if self._compacto:
                poner_fuente(b, 12)
                b.setStyleSheet("padding:0 4px;")
            b.clicked.connect(lambda _=False, v=o: self._pulsado(v))
            self._grupo.addButton(b)
            self._lay.addWidget(b)
            self._botones[o] = b
            self._medir(b, o)
        self._valor = None
        elegida = actual if actual in self._botones else (opciones[0] if opciones else None)
        if elegida is not None:
            self.fijar(elegida)

    def _pulsado(self, valor):
        if valor != self._valor:
            self._valor = valor
            self.cambio.emit(valor)

    def valor(self):
        return self._valor

    def fijar(self, valor, emitir=False):
        b = self._botones.get(valor)
        if b is None:
            return
        b.setChecked(True)
        cambio = valor != self._valor
        self._valor = valor
        if emitir and cambio:
            self.cambio.emit(valor)

    def habilitar_opcion(self, valor, habilitada):
        b = self._botones.get(valor)
        if b is not None:
            b.setEnabled(habilitada)


class Interruptor(QAbstractButton):
    """Interruptor con su animación corta."""
    ANCHO, ALTO = 36, 20

    def __init__(self, marcado=False, color=MARCA, al_cambiar=None):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(marcado)
        self._color = color
        self._pos = 1.0 if marcado else 0.0
        self.reescalar()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(110)
        self._anim.valueChanged.connect(self._mover)
        self.toggled.connect(self._animar)
        if al_cambiar:
            self.toggled.connect(al_cambiar)

    def reescalar(self):
        self.setFixedSize(px(self.ANCHO), px(self.ALTO))

    def fijar_color(self, color):
        self._color = color
        self.update()

    def fijar(self, marcado):
        """Sin avisar ni animar: para poner un valor guardado."""
        self.blockSignals(True)
        self.setChecked(marcado)
        self.blockSignals(False)
        self._anim.stop()
        self._pos = 1.0 if marcado else 0.0
        self.update()

    def _animar(self, marcado):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if marcado else 0.0)
        self._anim.start()

    def _mover(self, v):
        self._pos = float(v)
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        tk = t()
        ancho, alto = self.width(), self.height()
        fondo = QColor(self._color if self.isChecked() else mezcla(tk.fondo, tk.txt, 0.3))
        if not self.isEnabled():
            fondo.setAlphaF(0.45)
        p.setBrush(fondo)
        p.drawRoundedRect(0, 0, ancho, alto, alto / 2, alto / 2)
        perilla = QColor("#ffffff")
        if not self.isEnabled():
            perilla.setAlphaF(0.6)
        p.setBrush(perilla)
        margen = alto * 0.15
        lado = alto - 2 * margen
        p.drawEllipse(margen + (ancho - alto) * self._pos, margen, lado, lado)
        p.end()
