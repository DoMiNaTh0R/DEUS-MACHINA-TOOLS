# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Tarjeta para elegir una opción, con su descripción y una línea de estado."""
from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import GRIS_ICONO, mezcla
from deus_machina.ui.widgets.base import alto_fijo, fuente


class TarjetaOpcion(QAbstractButton):
    """
    Se dibuja entera a mano y su tamaño es fijo: elegirla, desactivarla o cambiar el estado solo
    la repinta, nada se mueve de lugar. Un texto que no cabe se recorta con '…'.
    """
    elegida = Signal(str)
    ALTO = 68

    def __init__(self, clave, titulo, descripcion, relleno, brillante, nombre_icono=None):
        super().__init__()
        self.clave = clave
        self._titulo, self._descripcion = titulo, descripcion
        self._r, self._b = relleno, brillante
        self._icono = nombre_icono
        self._sel = False
        self._habilitada = True
        self._atenuada = False
        self._estado, self._color_estado = "", None
        alto_fijo(self, self.ALTO)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(titulo)
        self.setAccessibleDescription(descripcion)
        self.clicked.connect(lambda *_: self.elegida.emit(self.clave))

    def sizeHint(self):
        return QSize(px(220), px(self.ALTO))

    def fijar(self, seleccionada=None, habilitada=None, atenuada=None):
        """atenuada: hay un trabajo en marcha y por ahora no se puede cambiar de opción."""
        if seleccionada is not None:
            self._sel = bool(seleccionada)
        if habilitada is not None:
            self._habilitada = bool(habilitada)
        if atenuada is not None:
            self._atenuada = bool(atenuada)
        self.setEnabled(self._habilitada and not self._atenuada)
        self.setCursor(Qt.CursorShape.PointingHandCursor if self.isEnabled() and not self._sel
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def fijar_estado(self, texto, color=None):
        if (texto or "", color) != (self._estado, self._color_estado):
            self._estado, self._color_estado = texto or "", color
            self.setToolTip(self._estado)
            self.update()

    def seleccionada(self):
        return self._sel

    def estado(self):
        return self._estado

    def _colores(self):
        """(fondo, borde, título, descripción, icono)."""
        tk = t()
        b = legible(self._b)
        if not self._habilitada:
            return mezcla(tk.fondo, tk.sup1, 0.4), tk.borde, tk.txt3, tk.txt3, tk.txt3
        if self._sel:
            return mezcla(tk.sup1, self._r, 0.2 if tk.claro else 0.26), b, tk.txt, mezcla(b, tk.txt, 0.5), b
        if self._atenuada:
            return tk.sup1, tk.borde, tk.txt3, tk.txt3, tk.txt3
        activa = self.underMouse() or self.hasFocus()
        return tk.sup2 if activa else tk.sup1, tk.borde2 if activa else tk.borde, tk.txt, tk.txt2, GRIS_ICONO

    def paintEvent(self, _ev):
        fondo, borde, c_titulo, c_descripcion, c_icono = self._colores()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(borde), 1.5 if self._sel else 1))
        p.setBrush(QColor(fondo))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), px(10), px(10))

        alto = self.height()
        if self._icono:
            p.drawPixmap(px(14), (alto - px(20)) // 2, pix(self._icono, c_icono, 20))
        izq = px(46) if self._icono else px(14)
        ancho = self.width() - izq - (px(36) if self._sel else px(12))
        if self._sel:
            p.drawPixmap(self.width() - px(28), (alto - px(16)) // 2, pix("check", self._b, 16))

        # Sin estado, las dos líneas quedan centradas
        y = px(8) if self._estado else (alto - px(36)) // 2
        for texto, f, color, h in ((self._titulo, fuente(13, 600), c_titulo, px(19)),
                                   (self._descripcion, fuente(11), c_descripcion, px(17)),
                                   (self._estado, fuente(11, 600), legible(self._color_estado) or c_descripcion, px(17))):
            if texto:
                p.setFont(f)
                p.setPen(QColor(color))
                recortado = QFontMetrics(f).elidedText(texto, Qt.TextElideMode.ElideRight, ancho)
                p.drawText(QRect(izq, y, ancho, h), Qt.AlignmentFlag.AlignVCenter, recortado)
            y += h
        p.end()
