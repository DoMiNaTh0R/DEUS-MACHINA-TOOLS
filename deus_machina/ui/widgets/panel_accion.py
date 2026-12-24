# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Barra de acción fija abajo: estado, cronómetro, progreso y los botones del trabajo."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from deus_machina.ui.tema.tokens import AMARILLO, FUENTE_MARCA, MARCA
from deus_machina.ui.widgets.base import (alto_fijo, ancho_minimo, barra, boton, boton_primario, color_etiqueta, etiqueta, fijar_barra,
                                          icono, tarjeta)

ALTO_PANEL = 72


class PanelAccion:
    """No es un widget: arma la tarjeta 'accion' y expone sus piezas."""

    def __init__(self, texto_primario, al_iniciar, al_saltar=None, texto_saltar="Saltar", con_reloj=False, extra=()):
        self.widget = tarjeta("accion")
        alto_fijo(self.widget, ALTO_PANEL)
        h = QHBoxLayout(self.widget)
        h.setContentsMargins(28, 12, 28, 12)
        h.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(6)
        lin = QHBoxLayout()
        lin.setSpacing(8)
        self.lbl_contador = etiqueta("", 12, 600, recortar=Qt.TextElideMode.ElideMiddle)
        self.lbl_contador.setVisible(False)
        self.lbl_estado = etiqueta("Listo", 12, rol="secundario", recortar=Qt.TextElideMode.ElideRight)
        lin.addWidget(self.lbl_contador)
        lin.addWidget(self.lbl_estado)
        lin.addStretch(1)
        self._reloj_inicio = None
        self._timer = None
        self.lbl_reloj = None
        if con_reloj:
            self.ico_reloj = icono("reloj", AMARILLO, 14)
            self.lbl_reloj = etiqueta("--:--:--", 12, 700, color=AMARILLO, fam=FUENTE_MARCA)
            lin.addWidget(self.ico_reloj)
            lin.addWidget(self.lbl_reloj)
            self._timer = QTimer(self.widget)
            self._timer.setInterval(1000)
            self._timer.timeout.connect(self._tic)
        col.addLayout(lin)
        self.barra = barra(0, 7)
        col.addWidget(self.barra)
        h.addLayout(col, 1)
        for e in extra:
            h.addWidget(e)
        self.btn_saltar = None
        if al_saltar:
            self.btn_saltar = boton(texto_saltar, "corte", "saltar", "#ffffff", alto=44, al_pulsar=al_saltar)
            ancho_minimo(self.btn_saltar, 108)
            self.btn_saltar.setEnabled(False)
            h.addWidget(self.btn_saltar)
        self.btn_iniciar = boton_primario(texto_primario, al_pulsar=al_iniciar)
        h.addWidget(self.btn_iniciar)

    # --- avisos (siempre en el hilo de la interfaz) ------------------------------
    def estado(self, texto, color=None):
        self.lbl_estado.setText(texto)
        if color:
            color_etiqueta(self.lbl_estado, color)
            self.lbl_estado.setProperty("rol", None)
        else:
            color_etiqueta(self.lbl_estado, None)
            self.lbl_estado.setProperty("rol", "secundario")
            self.lbl_estado.style().unpolish(self.lbl_estado)
            self.lbl_estado.style().polish(self.lbl_estado)

    def contador(self, texto):
        self.lbl_contador.setText(texto)
        self.lbl_contador.setVisible(bool(texto))

    def progreso(self, fraccion):
        fijar_barra(self.barra, fraccion)

    def trabajando(self, si):
        self.btn_iniciar.setEnabled(not si)
        if self.btn_saltar:
            self.btn_saltar.setEnabled(si)

    def ocupado(self, si):
        """Barra en movimiento cuando no se sabe cuánto falta (cargar un modelo de IA)."""
        self.barra.setRange(0, 0 if si else 1000)

    # --- cronómetro -------------------------------------------------------------
    def reloj_iniciar(self):
        if self._timer:
            self._reloj_inicio = time.time()
            color_etiqueta(self.lbl_reloj, AMARILLO)
            self.lbl_reloj.setText("00:00:00")
            self._timer.start()

    def _tic(self):
        if self._reloj_inicio is not None:
            self.lbl_reloj.setText(self._formato(time.time() - self._reloj_inicio))

    def reloj_parar(self, total=True):
        if not self._timer:
            return
        self._timer.stop()
        if self._reloj_inicio is not None and total:
            self.lbl_reloj.setText("Total: " + self._formato(time.time() - self._reloj_inicio))
            color_etiqueta(self.lbl_reloj, MARCA)
        self._reloj_inicio = None

    def reloj_texto(self, texto, color=AMARILLO):
        if self.lbl_reloj:
            self.lbl_reloj.setText(texto)
            color_etiqueta(self.lbl_reloj, color)

    @staticmethod
    def _formato(segundos):
        s = int(segundos)
        return f"{s // 3600:02}:{(s % 3600) // 60:02}:{s % 60:02}"
