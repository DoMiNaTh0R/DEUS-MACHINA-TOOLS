# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Donde se pega un enlace: campo, Pegar y borrar. Con Enter se envía."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

from deus_machina.ui.tema.tokens import GRIS_ICONO
from deus_machina.ui.widgets.base import boton, campo


class CampoEnlace(QWidget):
    enviar = Signal()

    def __init__(self, ayuda="Pega el link aquí...", alto=40):
        super().__init__()
        self.campo = campo("", ayuda, alto=alto)
        self.campo.returnPressed.connect(self.enviar)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.campo, 1)
        lay.addWidget(boton("Pegar", "normal", "pegar", GRIS_ICONO, alto=alto, al_pulsar=self.pegar))
        lay.addWidget(boton("", "ghost", "x", GRIS_ICONO, ancho=alto, alto=alto, al_pulsar=self.limpiar, ayuda="Borrar"))

    def texto(self):
        return self.campo.text().strip()

    def pegar(self):
        self.campo.setText(QApplication.clipboard().text().strip())

    def limpiar(self):
        self.campo.clear()
