# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Acerca de: quién la hizo, versión, actualizaciones y documentación."""
import datetime
import os
import platform

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from deus_machina import __version__
from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui import actualizaciones
from deus_machina.ui.dialogos import documentos
from deus_machina.ui.puente import en_hilo
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import AMARILLO, MARCA
from deus_machina.ui.widgets.base import (Ventanita, ajustar_alto, boton, color_etiqueta, escalar_arbol, etiqueta, etiqueta_logo,
                                          etiqueta_marca, separador, tarjeta)


def _avatar(lado):
    """El avatar recortado en círculo."""
    lado = px(lado)
    l = QLabel()
    l.setFixedSize(lado, lado)
    origen = QPixmap(resource_path(os.path.join("imgtype", "avatar.jpg")))
    if origen.isNull():
        return l
    origen = origen.scaled(lado, lado, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    final = QPixmap(lado, lado)
    final.fill(Qt.GlobalColor.transparent)
    p = QPainter(final)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    ruta = QPainterPath()
    ruta.addEllipse(QRectF(0, 0, lado, lado))
    p.setClipPath(ruta)
    p.drawPixmap(0, 0, origen)
    p.end()
    l.setPixmap(final)
    return l


class _DialogoAcerca(Ventanita):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Acerca de...")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(4)
        lay.addWidget(etiqueta_logo(96), alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(etiqueta_marca("DEUS MACHINA", 22, color=MARCA), alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(etiqueta("| TOOLS |", 13, rol="secundario"), alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addSpacing(10)

        c = tarjeta()
        v = QVBoxLayout(c)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(6)
        perfil = QHBoxLayout()
        datos = QVBoxLayout()
        datos.setSpacing(2)
        datos.addWidget(etiqueta("Desarrollador", 11, 600, rol="secundario"))
        datos.addWidget(etiqueta_marca("Kevin González", 18))
        datos.addWidget(etiqueta_marca("< DoMiNaTh0R >", 13, color=AMARILLO))
        perfil.addLayout(datos, 1)
        perfil.addWidget(_avatar(80))
        v.addLayout(perfil)
        v.addSpacing(4)
        v.addWidget(separador())
        v.addSpacing(4)
        v.addWidget(etiqueta(f"Versión: {__version__}   •   Python {platform.python_version()}", 12, 600, rol="secundario"),
                    alignment=Qt.AlignmentFlag.AlignCenter)
        self.lbl_estado = etiqueta("", 12, rol="secundario", envolver=True, alinear=Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.lbl_estado)
        self.b_actualizar = boton("Buscar actualizaciones", "normal", alto=30, al_pulsar=actualizaciones.boton_pulsado)
        v.addWidget(self.b_actualizar)
        self.lbl_extra = etiqueta("", 11, rol="terciario", envolver=True, alinear=Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.lbl_extra)
        v.addSpacing(4)
        v.addWidget(boton("Ver Documentación y Legal", "normal", "lista", alto=32, al_pulsar=lambda: documentos.abrir(self)))
        lay.addWidget(c)
        lay.addSpacing(6)
        lay.addWidget(boton("Cerrar", "ghost", alto=32, al_pulsar=self.close))
        lay.addSpacing(6)
        lay.addWidget(etiqueta(f"© {datetime.datetime.now().year} Kevin González (DoMiNaTh0R)\n"
                               "Software libre bajo licencia GNU AGPL v3 — sin garantía.\n"
                               "Código fuente: github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS",
                               11, rol="terciario", alinear=Qt.AlignmentFlag.AlignCenter))
        escalar_arbol(self)
        actualizaciones.estado.cambio.connect(self._refrescar)
        self._refrescar()
        if actualizaciones.estado.firma == "pendiente":
            en_hilo(actualizaciones.medir_firma, nombre="dmt_firma")

    def _refrescar(self):
        e = actualizaciones.estado
        texto, color = e.texto()
        self.lbl_estado.setText(texto)
        color_etiqueta(self.lbl_estado, color)
        self.b_actualizar.setText(e.texto_boton())
        self.b_actualizar.setEnabled(not e.ocupado())
        self.lbl_extra.setText(e.extra())
        self.lbl_extra.setVisible(bool(e.extra()))
        ajustar_alto(self, 400)     # el estado y la firma pueden ocupar más líneas

    def reescalar(self):
        ajustar_alto(self, 400)


def abrir(ventana):
    """Una sola ventana: si ya está abierta, se trae al frente."""
    d = getattr(ventana, "_dlg_acerca", None)
    if d is None:
        d = ventana._dlg_acerca = _DialogoAcerca(ventana)
    d.show()
    d.raise_()
    d.activateWindow()
