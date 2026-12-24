# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Pantalla de inicio: la de siempre (logo, arte, frases), en una ventana que no parpadea."""
import os
import random

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from deus_machina import __version__
from deus_machina.nucleo.frases import phrasesgod
from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui.tema.escala import escala, px
from deus_machina.ui.tema.tokens import FUENTE_MARCA, MARCA
from deus_machina.ui.widgets.base import barra, escalar_arbol, etiqueta, etiqueta_logo, fijar_barra, tam_fijo

FONDO = "#1a1a2e"
BORDE = "#34345a"


def _fija(l, color):
    l.setStyleSheet(f"color:{color};")
    return l


class Splash(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(px(780), px(430))
        pantalla = self.screen().availableGeometry()
        self.move(pantalla.center() - self.rect().center())

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 14, 28, 22)
        lay.setSpacing(0)

        arriba = QHBoxLayout()
        # El splash es siempre oscuro, sea cual sea el tema: sus colores son fijos
        arriba.addWidget(_fija(etiqueta("[ Dev: Kevin González ]", 11, fam="Consolas"), "#5c6b7f"))
        arriba.addStretch(1)
        arriba.addWidget(_fija(etiqueta(f"[ Sys.Ver: {__version__} ]", 11, 700, fam="Consolas"), "#5c6b7f"))
        lay.addLayout(arriba)
        lay.addSpacing(6)
        titulo = _fija(etiqueta("DEUS MACHINA | TOOLS", 32, 700, fam=FUENTE_MARCA), "#ffffff")
        titulo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(titulo)
        sub = _fija(etiqueta("SYSTEM INITIALIZATION", 13, 700, fam="Consolas"), "#4c88b7")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(sub)
        lay.addSpacing(10)

        centro = QHBoxLayout()
        centro.addStretch(1)
        centro.addWidget(etiqueta_logo(175))
        centro.addSpacing(26)
        sep = QFrame()
        tam_fijo(sep, 1, 100)
        sep.setStyleSheet("background:#444;")
        centro.addWidget(sep)
        centro.addSpacing(26)
        centro.addWidget(self._imagen("splash_img.jpg", 256, 169))
        centro.addStretch(1)
        lay.addLayout(centro, 1)
        lay.addSpacing(12)

        self.lbl = _fija(etiqueta("Iniciando...", 13, fam="Consolas"), "#e0e0e0")
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl)
        lay.addSpacing(10)
        self.barra = barra(0, 8)
        self.barra.setStyleSheet(f"QProgressBar{{background:#111122; border-radius:4px;}}"
                                 f"QProgressBar::chunk{{background:{MARCA}; border-radius:4px;}}")
        lay.addWidget(self.barra)

        self._valor = 0.0
        self._listo = False
        escalar_arbol(self)
        self._t_barra = QTimer(self)
        self._t_barra.setInterval(30)
        self._t_barra.timeout.connect(self._avanzar)
        self._t_barra.start()
        self._t_frase = QTimer(self)
        self._t_frase.setInterval(2200)
        self._t_frase.timeout.connect(self._frase)
        self._t_frase.start()
        self._frase()

    @staticmethod
    def _imagen(nombre, ancho, alto):
        l = QLabel()
        ruta = resource_path(os.path.join("imgtype", nombre))
        if os.path.exists(ruta):
            pm = QPixmap(ruta).scaled(int(px(ancho) * escala.dpr), int(px(alto) * escala.dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation)
            pm.setDevicePixelRatio(escala.dpr)
            l.setPixmap(pm)
        return l

    def _frase(self):
        frase = random.choice(phrasesgod)
        color = "#e0e0e0"
        if any(x in frase for x in ("ERROR", "glitch")):
            color = "#e67e22"
        elif any(x in frase for x in ("Schrödinger", "Hilbert")):
            color = "#4c88b7"
        elif any(x in frase for x in ("量子", "Инициализация")):
            color = MARCA
        self.lbl.setText(frase)
        self.lbl.setStyleSheet(f"color:{color};")

    def _avanzar(self):
        # Avanza sola hasta el 90 %; el 100 % lo marca el arranque terminado
        tope = 1.0 if self._listo else 0.9
        self._valor = min(tope, self._valor + (0.08 if self._listo else 0.02))
        fijar_barra(self.barra, self._valor)

    def listo(self):
        self._listo = True
        self._t_frase.stop()
        self.lbl.setText("SISTEMA LISTO. EJECUTANDO...")
        self.lbl.setStyleSheet(f"color:{MARCA};")

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        ruta = QPainterPath()
        ruta.addRoundedRect(r, px(14), px(14))
        p.fillPath(ruta, QColor(FONDO))
        p.setPen(QPen(QColor(BORDE), 1))
        p.drawPath(ruta)
        p.end()

