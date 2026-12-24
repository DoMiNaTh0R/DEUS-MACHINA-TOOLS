# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Texto de una captura: se elige una zona de la pantalla (o se pega una imagen con Ctrl+V), se lee con el
motor de OCR y el texto queda copiado. Nada se guarda en disco.
"""
from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from deus_machina.ui.tema.escala import px
from deus_machina.ui.widgets.base import Ventanita, boton, boton_primario, escalar_arbol, etiqueta, etiqueta_marca, fuente

LADO_MINIMO = 900           # una captura chica se amplía al doble: el OCR lee mejor la letra de pantalla así


def imagen_a_bgr(qimagen):
    """QImage -> arreglo BGR (como lo pide el motor). None si está vacía."""
    from deus_machina.nucleo.carga import cv2, np
    if qimagen is None or qimagen.isNull():
        return None
    img = qimagen.convertToFormat(QImage.Format.Format_RGB888)
    ancho, alto, fila = img.width(), img.height(), img.bytesPerLine()
    datos = np.frombuffer(img.constBits(), dtype=np.uint8, count=fila * alto).reshape(alto, fila)
    rgb = datos[:, :ancho * 3].reshape(alto, ancho, 3).copy()
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    if max(ancho, alto) < LADO_MINIMO:
        bgr = cv2.resize(bgr, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    return bgr


class SelectorZona(QWidget):
    """La pantalla congelada y oscurecida; al arrastrar, la zona elegida se ve clara. Esc cancela."""
    elegida = Signal(QImage)
    cancelada = Signal()

    def __init__(self, pantalla, foto, color):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._foto, self._color = foto, color
        self._ini = self._fin = None
        self.setGeometry(pantalla.geometry())
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _zona(self):
        if self._ini is None or self._fin is None:
            return QRect()
        return QRect(self._ini, self._fin).normalized()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.drawPixmap(self.rect(), self._foto)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))
        zona = self._zona()
        if not zona.isEmpty():
            escala = self._foto.width() / max(1, self.width())
            p.drawPixmap(zona, self._foto, QRect(*(round(v * escala) for v in (zona.x(), zona.y(), zona.width(), zona.height()))))
            p.setPen(QPen(QColor(self._color), 2))
            p.drawRect(zona.adjusted(0, 0, -1, -1))
        p.setPen(QColor("#ffffff"))
        p.setFont(fuente(14, 600))
        p.drawText(self.rect().adjusted(0, px(24), 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                   "Arrastra para elegir la zona con texto  ·  Esc para cancelar")
        p.end()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton:
            self._cancelar()
            return
        self._ini = self._fin = ev.position().toPoint()
        self.update()

    def mouseMoveEvent(self, ev):
        if self._ini is not None:
            self._fin = ev.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, ev):
        if self._ini is None:
            return
        self._fin = ev.position().toPoint()
        zona = self._zona()
        if zona.width() < 8 or zona.height() < 8:
            self._ini = self._fin = None
            self.update()
            return
        escala = self._foto.width() / max(1, self.width())
        recorte = self._foto.copy(QRect(*(round(v * escala) for v in (zona.x(), zona.y(), zona.width(), zona.height()))))
        self.close()
        self.elegida.emit(recorte.toImage())

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self._cancelar()

    def _cancelar(self):
        self.close()
        self.cancelada.emit()


def capturar_zona(ventana, color, al_elegir, al_cancelar=None):
    """
    Minimiza la app un instante para que no tape lo que se quiere leer, congela la pantalla donde está el
    ratón y deja elegir la zona. al_elegir(QImage) recibe el recorte; la ventana vuelve a su lugar.
    """
    def _volver():
        if ventana is not None:
            ventana.showNormal() if ventana.isMinimized() else None
            ventana.raise_()
            ventana.activateWindow()

    def _tomar():
        pantalla = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        foto = pantalla.grabWindow(0)
        selector = SelectorZona(pantalla, foto, color)
        selector.elegida.connect(lambda img: (_volver(), al_elegir(img)))
        selector.cancelada.connect(lambda: (_volver(), al_cancelar() if al_cancelar else None))
        selector.showFullScreen()
        selector.activateWindow()
        selector.setFocus()

    if ventana is not None:
        ventana.showMinimized()
        QTimer.singleShot(350, _tomar)      # lo que tarda Windows en esconder la ventana con su animación
    else:
        _tomar()


class DialogoTexto(Ventanita):
    """Lo que se leyó, ya copiado y editable por si hay que corregir algo."""

    def __init__(self, parent, texto, motor=""):
        super().__init__(parent)
        self.setWindowTitle("Texto de la captura")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(10)
        lay.addWidget(etiqueta_marca("Texto de la captura", 15))
        nota = "Ya está copiado: pégalo donde quieras con Ctrl+V. Puedes corregirlo aquí y volver a copiarlo."
        lay.addWidget(etiqueta(nota + (f"  ·  Motor: {motor}" if motor else ""), 12, rol="secundario", envolver=True))
        self.caja = QPlainTextEdit(texto)
        self.caja.setAcceptDrops(False)
        lay.addWidget(self.caja, 1)
        pie = QHBoxLayout()
        pie.addWidget(boton("Copiar", "normal", "copiar", al_pulsar=self.copiar, alto=36))
        pie.addStretch(1)
        pie.addWidget(boton_primario("CERRAR", alto=36, al_pulsar=self.accept))
        lay.addLayout(pie)
        self.resize(px(640), px(460))
        escalar_arbol(self)

    def copiar(self):
        QApplication.clipboard().setText(self.caja.toPlainText())


def mostrar_texto(parent, texto, motor=""):
    QApplication.clipboard().setText(texto)
    d = DialogoTexto(parent, texto, motor)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.show()
    return d
