# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Créditos y Licencias: cada librería que usa la app, con su función y su licencia."""
import os
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from deus_machina.nucleo.datos_licencias import libs_by_group
from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible
from deus_machina.ui.tema.tokens import GRIS_ICONO, alfa, mezcla
from deus_machina.ui.widgets.base import (Ventanita, ancho_fijo, boton, escalar_arbol, estilo, etiqueta, etiqueta_logo, etiqueta_marca,
                                          fila, fuente, separador, tarjeta)

ORO = "#c9a24a"
AZUL_GRUPO = "#87ceeb"


def _imagen(nombre, lado):
    l = QLabel()
    l.setPixmap(QPixmap(resource_path(os.path.join("imgtype", nombre))).scaled(
        px(lado), px(lado), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    return l


def _insignia(color, peso=400):
    """Una insignia de ese color, sobre un fondo teñido con él: se lee igual en temas claros y oscuros."""
    l = etiqueta("", 12, peso, envolver=True, alinear=Qt.AlignmentFlag.AlignCenter)
    estilo(l, lambda: (f"background:{alfa(color, 0.14)}; border:1px solid {alfa(legible(color), 0.45)}; border-radius:{px(8)}px; "
                       f"color:{legible(color)}; padding:5px 12px;"))
    return l


class _DialogoLicencias(Ventanita):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Créditos y Licencias")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(px(860), px(640))
        self.setMinimumSize(px(760), min(px(560), 560))
        self._url = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)
        lay.addLayout(fila(None, etiqueta_logo(56), etiqueta_marca("Créditos y Licencias", 26, color=ORO),
                           _imagen("licen_img.png", 50), None, espacio=12))

        self.lista = QListWidget()
        ancho_fijo(self.lista, 300)
        self.lista.setProperty("clase", "marco_lista")
        self.lista.setStyleSheet("QListWidget { padding: 6px; }")
        self.lista.setMouseTracking(True)
        self.lista.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lista.setFrameShape(QListWidget.Shape.NoFrame)
        primero = None
        self._cabeceras = []
        for grupo, libs in libs_by_group.items():
            cabecera = QListWidgetItem(grupo)
            cabecera.setFlags(Qt.ItemFlag.NoItemFlags)
            self._cabeceras.append(cabecera)
            self.lista.addItem(cabecera)
            for lib in libs:
                it = QListWidgetItem("  " + lib["name"])
                it.setData(Qt.ItemDataRole.UserRole, lib)
                self.lista.addItem(it)
                primero = primero or it
        # Basta pasar el cursor por encima para ver la ficha
        self.lista.itemEntered.connect(self._entro)
        self.lista.currentItemChanged.connect(self._cambio)

        panel = tarjeta()
        v = QVBoxLayout(panel)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(6)
        self.lbl_nombre = etiqueta_marca("Selecciona una librería", 21)
        self.lbl_nombre.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_nombre.setWordWrap(True)
        self.lbl_version = etiqueta("", 11, rol="terciario", alinear=Qt.AlignmentFlag.AlignCenter)
        self.ins_funcion = _insignia("#62b0f0")
        self.ins_licencia = _insignia("#6ecc6e", 700)
        v.addWidget(self.lbl_nombre)
        v.addWidget(self.lbl_version)
        v.addSpacing(2)
        v.addLayout(fila(None, self.ins_funcion, None))
        v.addLayout(fila(None, self.ins_licencia, None))
        v.addSpacing(6)
        v.addWidget(separador())
        v.addSpacing(6)
        self.lbl_descripcion = etiqueta("", 14, envolver=True)
        self.lbl_notas = etiqueta("", 12, rol="secundario", envolver=True)
        self.lbl_legal = etiqueta("", 11, rol="terciario", envolver=True)
        v.addWidget(self.lbl_descripcion)
        v.addWidget(self.lbl_notas)
        v.addWidget(self.lbl_legal)
        v.addStretch(1)
        self.b_web = boton("Ver Página Oficial", "normal", "externo", GRIS_ICONO, alto=32, al_pulsar=self._abrir_web)
        v.addLayout(fila(None, self.b_web, None))

        cuerpo = QHBoxLayout()
        cuerpo.setSpacing(14)
        cuerpo.addWidget(self.lista)
        cuerpo.addWidget(panel, 1)
        lay.addLayout(cuerpo, 1)
        lay.addLayout(fila(None, boton("Cerrar", "ghost", alto=34, ancho=200, al_pulsar=self.close), None))
        escalar_arbol(self)
        self.reescalar()
        if primero is not None:
            self.lista.setCurrentItem(primero)

    def reescalar(self):
        """Los títulos de grupo van dentro de la lista: su letra y su color se ponen a mano."""
        for cabecera in self._cabeceras:
            cabecera.setFont(fuente(12, 700))
            cabecera.setForeground(QColor(legible(mezcla(AZUL_GRUPO, "#ffffff", 0.1))))

    def _entro(self, it):
        if it.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.lista.setCurrentItem(it)

    def _cambio(self, it, _anterior):
        lib = it.data(Qt.ItemDataRole.UserRole) if it else None
        if lib:
            self._mostrar(lib)

    def _mostrar(self, lib):
        self.lbl_nombre.setText(lib["name"])
        self.lbl_version.setText(f"Versión: {lib.get('version', 'Desconocida')}")
        self.ins_funcion.setText(lib.get("role", "—"))
        self.ins_licencia.setText(f"Licencia: {lib.get('license', '—')}")
        self.lbl_descripcion.setText(lib.get("desc", "Sin descripción."))
        notas = []
        if lib.get("notes"):
            notas.append(f"• {lib['notes']}")
        if lib.get("gpu"):
            notas.append(f"• GPU: {lib['gpu']}")
        self.lbl_notas.setText("\n".join(notas))
        self.lbl_notas.setVisible(bool(notas))
        self.lbl_legal.setText(lib.get("legal", ""))
        self._url = lib.get("url", "")
        self.b_web.setVisible(bool(self._url))

    def _abrir_web(self):
        if self._url:
            webbrowser.open(self._url)


def abrir(ventana):
    d = getattr(ventana, "_dlg_licencias", None)
    if d is None:
        d = ventana._dlg_licencias = _DialogoLicencias(ventana)
    d.show()
    d.raise_()
    d.activateWindow()
