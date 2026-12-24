# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Antes y después de una imagen, una sobre la otra: a la izquierda de la línea se ve el original y a la
derecha el resultado. La línea se arrastra para comparar justo donde se quiera, y abajo va el peso real.
"""
import os

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from deus_machina.servicios.imagen.base import img_open_any
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import t
from deus_machina.ui.widgets.base import Ventanita, boton_primario, escalar_arbol, etiqueta, etiqueta_marca, fuente

LADO_MAXIMO = 1800      # para comparar basta con lo que cabe en pantalla: no hace falta la foto entera en memoria


def pixmap_de(ruta, lado=LADO_MAXIMO):
    """La imagen como la abre el resto de la app (HEIC, AVIF, ICO, orientación...), lista para dibujarse."""
    img = img_open_any(ruta)
    medidas = img.size
    img.thumbnail((lado, lado))
    datos = img.tobytes("raw", "RGBA")
    return QPixmap.fromImage(QImage(datos, img.width, img.height, img.width * 4, QImage.Format.Format_RGBA8888).copy()), medidas


def peso(n):
    return f"{n / (1024 * 1024):.2f} MB" if n >= 1024 * 1024 else f"{max(1, round(n / 1024))} KB"


class Lienzo(QWidget):
    def __init__(self, antes, despues, color):
        super().__init__()
        self._antes, self._despues, self._color = antes, despues, color
        self.corte = 0.5            # de 0 (todo "después") a 1 (todo "antes")
        self.setMinimumSize(px(520), px(340))
        self.setCursor(Qt.CursorShape.SplitHCursor)

    def _marco(self):
        """Dónde cae la imagen: lo más grande que cabe sin deformarse, centrada."""
        if self._antes.isNull() or not self._antes.height():
            return QRectF(self.rect())
        proporcion = self._antes.width() / self._antes.height()
        ancho, alto = self.width(), self.height()
        if ancho / max(1, alto) > proporcion:
            w, h = alto * proporcion, alto
        else:
            w, h = ancho, ancho / proporcion
        return QRectF((ancho - w) / 2, (alto - h) / 2, w, h)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(t().pozo))
        marco = self._marco()
        x = marco.left() + marco.width() * self.corte
        p.drawPixmap(marco, self._despues, QRectF(self._despues.rect()))
        p.save()
        p.setClipRect(QRectF(marco.left(), marco.top(), x - marco.left(), marco.height()))
        p.drawPixmap(marco, self._antes, QRectF(self._antes.rect()))
        p.restore()
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(QPointF(x, marco.top()), QPointF(x, marco.bottom()))
        p.setBrush(QColor(self._color))
        p.drawEllipse(QPointF(x, marco.center().y()), px(11), px(11))
        p.setFont(fuente(11, 700))
        for texto, alinear, visible in (("ANTES", Qt.AlignmentFlag.AlignLeft, self.corte > 0.12),
                                        ("DESPUÉS", Qt.AlignmentFlag.AlignRight, self.corte < 0.88)):
            if visible:
                caja = marco.adjusted(px(10), px(8), -px(10), -px(8))
                p.setPen(QColor(0, 0, 0, 170))
                p.drawText(caja.translated(1, 1), alinear | Qt.AlignmentFlag.AlignTop, texto)
                p.setPen(QColor("#ffffff"))
                p.drawText(caja, alinear | Qt.AlignmentFlag.AlignTop, texto)
        p.end()

    def _mover(self, ev):
        marco = self._marco()
        self.corte = min(1.0, max(0.0, (ev.position().x() - marco.left()) / max(1.0, marco.width())))
        self.update()

    def mousePressEvent(self, ev):
        self._mover(ev)

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.MouseButton.LeftButton:
            self._mover(ev)


class DialogoComparar(Ventanita):
    def __init__(self, parent, original, resultado, color, titulo="Antes y después"):
        super().__init__(parent)
        self.setWindowTitle(titulo)
        antes, medidas_antes = pixmap_de(original)
        despues, medidas_despues = pixmap_de(resultado)
        peso_antes, peso_despues = os.path.getsize(original), os.path.getsize(resultado)
        cambio = (1 - peso_despues / peso_antes) * 100 if peso_antes else 0
        self.lienzo = Lienzo(antes, despues, color)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        lay.addWidget(etiqueta_marca(titulo, 15))
        lay.addWidget(etiqueta("Arrastra la línea: a su izquierda está el original y a su derecha el resultado.",
                               12, rol="secundario"))
        lay.addWidget(self.lienzo, 1)
        self.lbl_antes = etiqueta(f"Original: {peso(peso_antes)} · {medidas_antes[0]}×{medidas_antes[1]}", 12, rol="secundario")
        self.lbl_despues = etiqueta(
            f"Resultado: {peso(peso_despues)} · {medidas_despues[0]}×{medidas_despues[1]} · "
            + (f"{cambio:.0f} % menos" if cambio >= 0 else f"{-cambio:.0f} % más"), 12, 700, color=color)
        pie = QHBoxLayout()
        pie.addWidget(self.lbl_antes)
        pie.addSpacing(18)
        pie.addWidget(self.lbl_despues)
        pie.addStretch(1)
        pie.addWidget(boton_primario("CERRAR", alto=36, al_pulsar=self.accept))
        lay.addLayout(pie)
        self.resize(px(980), px(700))
        escalar_arbol(self)


def mostrar_comparacion(parent, original, resultado, color, titulo="Antes y después"):
    """No es modal: se puede dejar abierta y seguir ajustando el nivel."""
    d = DialogoComparar(parent, original, resultado, color, titulo)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.show()
    return d
