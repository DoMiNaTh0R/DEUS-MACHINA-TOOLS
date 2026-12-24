# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Registro de un trabajo: consola de solo lectura con color según el tipo de mensaje."""
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QVBoxLayout, QWidget

from deus_machina.ui.tema.motor import legible
from deus_machina.ui.tema.tokens import GRIS_ICONO
from deus_machina.ui.widgets.base import boton, etiqueta, fila, poner_fuente

_COLORES = (
    (("✅", "💾"), "#2ecc71"), (("❌",), "#e74c3c"), (("⚠️", "⚠", "⏹", "🚫", "⛔"), "#f39c12"),
    (("🏁",), "#58d68d"), (("📡", "🔍"), "#5dade2"), (("🎬", "🎵", "💬", "───", "📋"), "#f5b041"),
    (("·",), "#8c8c8c"), (("⚡", "🐢"), "#bb8fce"),
)


def color_de(mensaje):
    limpio = str(mensaje).strip()
    return next((c for prefijos, c in _COLORES if limpio.startswith(prefijos)), None)


class Registro(QWidget):
    def __init__(self, titulo="Registro"):
        super().__init__()
        self.caja = QPlainTextEdit()
        self.caja.setReadOnly(True)
        self.caja.setMaximumBlockCount(5000)
        self.caja.setAcceptDrops(False)
        poner_fuente(self.caja, 12, fam="Consolas")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addLayout(fila(etiqueta(titulo, 12, rol="secundario"), None,
                           boton("Copiar texto", "ghost", "copiar", GRIS_ICONO, alto=26, al_pulsar=self.copiar),
                           boton("Limpiar", "ghost", alto=26, al_pulsar=self.limpiar), espacio=6))
        lay.addWidget(self.caja, 1)

    def agregar(self, mensaje, color=None):
        """Si subiste a leer algo, no salta al final con cada línea nueva."""
        barra = self.caja.verticalScrollBar()
        al_final = barra.value() >= barra.maximum() - 2
        cursor = QTextCursor(self.caja.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        formato = QTextCharFormat()
        tono = color or color_de(mensaje)
        if tono:
            formato.setForeground(QColor(legible(tono)))
        if not self.caja.document().isEmpty():
            cursor.insertBlock()
        cursor.insertText(str(mensaje), formato)
        if al_final:
            barra.setValue(barra.maximum())

    def texto(self):
        return self.caja.toPlainText()

    def copiar(self):
        QApplication.clipboard().setText(self.texto().strip())

    def limpiar(self):
        self.caja.clear()
