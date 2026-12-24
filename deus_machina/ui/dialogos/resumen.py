# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Resumen al terminar un lote. No es modal: si terminan dos a la vez, cada uno abre el suyo."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QTextBrowser, QVBoxLayout

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import FUENTE_MARCA, MARCA, NARANJA, ROJO_TEXTO
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.barra_destino import abrir_en_explorador
from deus_machina.ui.widgets.base import Ventanita, boton, boton_primario, escalar_arbol, etiqueta_marca, poner_fuente


def _color_de(linea):
    if "✅" in linea:
        return legible(MARCA)
    if "SALTADO" in linea or "OMITIDO" in linea or "CANCELADO" in linea or "⏭" in linea or "⚠" in linea:
        return legible(NARANJA)
    if "❌" in linea or "Error" in linea:
        return legible(ROJO_TEXTO)
    return t().txt2


class DialogoResumen(Ventanita):
    def __init__(self, parent, report, titulo=None, carpeta=None):
        super().__init__(parent)
        self.setWindowTitle(f"Resumen · {titulo}" if titulo else "Resumen de Procesos")
        self.setMinimumSize(px(560), min(px(360), 360))
        largo = max([40] + [len(x) for x in report])
        self.resize(px(max(560, min(950, largo * 7 + 100))), px(480))
        self._report = report
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(etiqueta_marca(f"Reporte · {titulo}" if titulo else "Reporte de Finalización", 16))
        caja = QTextBrowser()
        poner_fuente(caja, 13, fam=FUENTE_MARCA)
        caja.setOpenLinks(False)
        cuerpo = "".join(f'<p style="margin:0 0 8px 0; color:{_color_de(ln)};">{html.escape(ln)}</p>' for ln in report)
        caja.setHtml(cuerpo)
        lay.addWidget(caja, 1)
        pie = QHBoxLayout()
        pie.addWidget(boton("Copiar", "normal", "copiar", al_pulsar=self._copiar, alto=36))
        if carpeta:
            pie.addWidget(boton("Abrir carpeta", "normal", "carpeta", alto=36,
                                al_pulsar=lambda: abrir_en_explorador(carpeta, self)))
        pie.addStretch(1)
        pie.addWidget(boton_primario("CERRAR", alto=36, al_pulsar=self.accept))
        lay.addLayout(pie)
        escalar_arbol(self)

    def _copiar(self):
        QApplication.clipboard().setText("\n".join(self._report))
        aviso("Reporte copiado al portapapeles.", "ok", self)


def mostrar_resumen(parent, report, titulo=None, carpeta=None):
    d = DialogoResumen(parent, report, titulo, carpeta)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.show()
    return d
