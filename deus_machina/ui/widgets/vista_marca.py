# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Vista previa de cómo queda marcada una hoja: la marca de agua se arrastra con el ratón (o con las flechas) hasta donde
se quiera. Y sus controles: la rejilla de nueve posiciones y el deslizador con su número.

La hoja, el número de página y la marca llegan ya dibujados (los hace servicios/pdf_editar.py con lo mismo que usa al
marcar de verdad); aquí solo se ponen uno encima de otro, así que mover la marca no vuelve a leer el PDF.
"""
from PySide6.QtCore import QPointF, QRectF, QRegularExpression, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRegularExpressionValidator
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QSlider, QToolTip, QWidget

from deus_machina.ui.rueda import vigilar
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.widgets.base import alto_minimo, ancho_fijo, ancho_minimo, campo, etiqueta


class VistaMarca(QWidget):
    movida = Signal(float, float)       # el centro de la marca, en partes de la hoja (de 0 a 1)
    cambio_medidas = Signal()

    def __init__(self, color):
        super().__init__()
        self._color = color
        self._hoja = self._numero = self._marca = None      # QPixmap
        self._ancho, self._alto = 612.0, 792.0              # la hoja, en puntos
        self._caja = (0.0, 0.0)                             # la marca, en puntos
        self._centro = (0.5, 0.5)
        self._opacidad = 0.25
        self._agarre = None
        alto_minimo(ancho_minimo(self, 160), 160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Vista previa de la marca de agua")

    # --- lo que se le pone ---------------------------------------------------------------
    def fijar_hoja(self, pixmap, ancho, alto):
        self._hoja, self._ancho, self._alto = pixmap, max(1.0, ancho), max(1.0, alto)
        self.update()

    def fijar_numero(self, pixmap):
        self._numero = pixmap
        self.update()

    def fijar_marca(self, pixmap, ancho=0.0, alto=0.0):
        self._marca, self._caja = pixmap, (ancho, alto)
        self.setCursor(Qt.CursorShape.OpenHandCursor if pixmap is not None else Qt.CursorShape.ArrowCursor)
        self.update()

    def colocar(self, x, y):
        """El centro de la marca, sin avisar (lo pide la rejilla de posiciones)."""
        self._centro = (x, y)
        self.update()

    def fijar_opacidad(self, valor):
        self._opacidad = valor
        self.update()

    # --- medidas ---------------------------------------------------------------------------
    def hoja(self):
        """El rectángulo donde se dibuja la hoja dentro del widget."""
        m = px(6)
        ancho, alto = max(1, self.width() - 2 * m), max(1, self.height() - 2 * m)
        k = min(ancho / self._ancho, alto / self._alto)
        w, h = self._ancho * k, self._alto * k
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def escala(self):
        """Píxeles de pantalla por punto de la hoja."""
        return self.hoja().width() / self._ancho * self.devicePixelRatioF()

    def _rect_marca(self):
        r = self.hoja()
        k = r.width() / self._ancho
        w, h = self._caja[0] * k, self._caja[1] * k
        return QRectF(r.x() + r.width() * self._centro[0] - w / 2, r.y() + r.height() * self._centro[1] - h / 2, w, h)

    def sizeHint(self):
        return QSize(px(280), px(360))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.cambio_medidas.emit()

    # --- arrastrar -------------------------------------------------------------------------
    def _mover_a(self, x, y):
        nuevo = (max(0.0, min(1.0, x)), max(0.0, min(1.0, y)))
        if nuevo != self._centro:
            self._centro = nuevo
            self.update()
            self.movida.emit(*nuevo)

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton or self._marca is None:
            return
        r = self.hoja()
        if not r.contains(ev.position()) and not self._rect_marca().contains(ev.position()):
            return
        centro = QPointF(r.x() + r.width() * self._centro[0], r.y() + r.height() * self._centro[1])
        # Tomada de donde está se mueve sin saltar; un clic en otra parte de la hoja la lleva ahí
        self._agarre = ev.position() - centro if self._rect_marca().contains(ev.position()) else QPointF(0, 0)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.mouseMoveEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._agarre is None:
            return
        r, p = self.hoja(), ev.position() - self._agarre
        self._mover_a((p.x() - r.x()) / r.width(), (p.y() - r.y()) / r.height())

    def mouseReleaseEvent(self, _ev):
        if self._agarre is not None:
            self._agarre = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.update()

    def keyPressEvent(self, ev):
        paso = 0.05 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.01
        dx, dy = {Qt.Key.Key_Left: (-paso, 0), Qt.Key.Key_Right: (paso, 0), Qt.Key.Key_Up: (0, -paso),
                  Qt.Key.Key_Down: (0, paso)}.get(ev.key(), (0, 0))
        if self._marca is None or not (dx or dy):
            super().keyPressEvent(ev)
            return
        self._mover_a(self._centro[0] + dx, self._centro[1] + dy)

    # --- dibujo ----------------------------------------------------------------------------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = self.hoja()
        p.fillRect(r, QColor("#ffffff"))
        if self._hoja is not None:
            p.drawPixmap(r, self._hoja, QRectF(self._hoja.rect()))
        if self._numero is not None:
            p.drawPixmap(r, self._numero, QRectF(self._numero.rect()))
        if self._marca is not None:
            caja = self._rect_marca()
            p.save()
            p.setClipRect(r)
            p.setOpacity(self._opacidad)
            p.drawPixmap(caja, self._marca, QRectF(self._marca.rect()))
            p.restore()
            p.setPen(QPen(QColor(self._color), px(2) if self._agarre is not None or self.hasFocus() else 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(caja)
        p.setPen(QPen(QColor(t().borde2), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)
        p.end()


class RejillaPosicion(QWidget):
    """Nueve casillas, una por posición de la hoja. Ninguna encendida = la marca está donde se arrastró."""
    cambio = Signal(str)

    def __init__(self, nombres, actual, relleno, brillante, lado=26):
        super().__init__()
        self._nombres, self._actual = list(nombres), actual
        self._relleno, self._brillante, self._lado = relleno, brillante, lado
        self._encima = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.reescalar()

    def reescalar(self):
        self.setFixedSize(px(self._lado) * 3 + px(4) * 2, px(self._lado) * 3 + px(4) * 2)

    def valor(self):
        return self._actual

    def fijar(self, nombre):
        """Sin avisar. Un nombre que no es de las nueve las apaga todas."""
        self._actual = nombre
        self.setAccessibleName(f"Posición: {nombre}")
        self.update()

    def _celda(self, i):
        paso = px(self._lado) + px(4)
        return QRectF((i % 3) * paso + 0.5, (i // 3) * paso + 0.5, px(self._lado) - 1, px(self._lado) - 1)

    def _en(self, punto):
        return next((i for i in range(9) if self._celda(i).adjusted(-2, -2, 2, 2).contains(punto)), -1)

    def _elegir(self, i):
        if 0 <= i < 9 and self._nombres[i] != self._actual:
            self.fijar(self._nombres[i])
            self.cambio.emit(self._actual)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._elegir(self._en(ev.position()))

    def mouseMoveEvent(self, ev):
        i = self._en(ev.position())
        if i != self._encima:
            self._encima = i
            if i >= 0:
                QToolTip.showText(ev.globalPosition().toPoint(), self._nombres[i], self)
            self.update()

    def leaveEvent(self, ev):
        self._encima = -1
        self.update()
        super().leaveEvent(ev)

    def keyPressEvent(self, ev):
        i = self._nombres.index(self._actual) if self._actual in self._nombres else 4
        f, c = divmod(i, 3)
        df, dc = {Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1), Qt.Key.Key_Up: (-1, 0),
                  Qt.Key.Key_Down: (1, 0)}.get(ev.key(), (0, 0))
        if not (df or dc):
            super().keyPressEvent(ev)
            return
        self._elegir(max(0, min(2, f + df)) * 3 + max(0, min(2, c + dc)))

    def paintEvent(self, _ev):
        tk = t()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i in range(9):
            r = self._celda(i)
            elegida = self._nombres[i] == self._actual
            borde = legible(self._brillante) if elegida or (self.hasFocus() and i == self._encima) else tk.borde2
            p.setPen(QPen(QColor(borde), 1))
            p.setBrush(QColor(self._relleno if elegida else (tk.sup3 if i == self._encima else tk.sup2)))
            p.drawRoundedRect(r, px(5), px(5))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff" if elegida else tk.txt3))
            p.drawEllipse(r.center(), px(3), px(3))
        p.end()


class Deslizador(QWidget):
    """Un valor de 1 a 100: se arrastra o se escribe."""
    cambio = Signal(int)

    def __init__(self, valor, minimo=1, maximo=100):
        super().__init__()
        self.barra = vigilar(QSlider(Qt.Orientation.Horizontal))
        self.barra.setRange(minimo, maximo)
        self.barra.setPageStep(5)
        self.barra.setValue(valor)
        self.numero = campo(str(valor), "", alto=28)
        self.numero.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,3}"), self))
        self.numero.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(self.barra, 1)
        h.addWidget(ancho_fijo(self.numero, 46))
        h.addWidget(etiqueta("%", 12, rol="secundario"))
        self.barra.valueChanged.connect(self._de_la_barra)
        self.numero.textEdited.connect(self._escrito)
        self.numero.editingFinished.connect(lambda: self.numero.setText(str(self.valor())))

    def valor(self):
        return self.barra.value()

    def fijar(self, valor):
        self.barra.setValue(int(valor))

    def _de_la_barra(self, v):
        if self.numero.text() != str(v):
            self.numero.setText(str(v))
        self.cambio.emit(v)

    def _escrito(self, texto):
        if texto.isdigit() and self.barra.minimum() <= int(texto) <= self.barra.maximum():
            self.barra.setValue(int(texto))
