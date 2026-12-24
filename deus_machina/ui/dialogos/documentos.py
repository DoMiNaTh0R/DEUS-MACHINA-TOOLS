# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Documentación y Legal: Léeme, licencia, terceros y términos."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPlainTextEdit, QVBoxLayout

from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui.tema.tokens import GRIS_ICONO
from deus_machina.ui.widgets.avisos import advertir, error
from deus_machina.ui.tema.escala import px
from deus_machina.ui.widgets.base import Ventanita, boton, escalar_arbol, fila, poner_fuente
from deus_machina.ui.widgets.segmentado import Segmentado

ARCHIVOS = {"Léeme": "README.txt", "Licencia (AGPL)": "LICENSE.txt", "Third Party": "THIRD_PARTY_NOTICES.txt", "Términos": "EULA.txt"}


def _ruta(pestana):
    return resource_path(os.path.join("imgtype", ARCHIVOS[pestana]))


def leer(pestana):
    ruta = _ruta(pestana)
    try:
        with open(ruta, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except FileNotFoundError:
        return f"Archivo no encontrado:\n{ruta}"
    except OSError as e:
        return f"Error leyendo archivo:\n{e}"


class _DialogoDocumentos(Ventanita):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Documentación y Legal")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(px(680), px(720))
        self.tabs = Segmentado(list(ARCHIVOS), alto=36, expandir=True, al_cambiar=self._mostrar)
        self.texto = QPlainTextEdit()
        self.texto.setReadOnly(True)
        self.texto.setAcceptDrops(False)
        poner_fuente(self.texto, 12, fam="Consolas")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.addWidget(self.tabs)
        lay.addWidget(self.texto, 1)
        lay.addLayout(fila(boton("Abrir en el editor", "normal", "externo", GRIS_ICONO, alto=34, al_pulsar=self.abrir_actual), None,
                           boton("Cerrar", "ghost", alto=34, ancho=100, al_pulsar=self.close)))
        escalar_arbol(self)
        self._mostrar(self.tabs.valor())

    def _mostrar(self, pestana):
        self.texto.setPlainText(leer(pestana))

    def abrir_actual(self):
        ruta = _ruta(self.tabs.valor())
        if not os.path.exists(ruta):
            advertir(self, "Archivo", "El archivo de esta sección no existe en disco.")
            return
        try:
            os.startfile(ruta)
        except OSError as e:
            error(self, "Error", f"No se pudo abrir: {ruta}\n\n{e}")


def abrir(parent):
    d = getattr(parent, "_dlg_documentos", None)
    if d is None:
        d = parent._dlg_documentos = _DialogoDocumentos(parent)
    d.show()
    d.raise_()
    d.activateWindow()
