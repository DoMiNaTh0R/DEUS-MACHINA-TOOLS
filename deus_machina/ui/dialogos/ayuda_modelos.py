# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""¿Cuál modelo elegir? Requisitos de cada modelo de Whisper."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import AMARILLO, MARCA, alfa
from deus_machina.ui.widgets.base import Ventanita, boton, escalar_arbol, estilo, etiqueta, etiqueta_marca, separador, tarjeta

MODELOS = (("TINY (Muy Rápido)", "#27ae60", "Cualquier CPU moderna.", "Mínimo 2GB - 4GB VRAM (GTX 1650).",
            "Úsalo si tu PC es básica."),
           ("SMALL (Equilibrado)", "#f1c40f", "Mínimo Intel i5 / Ryzen 5.", "Mínimo 2GB - 4GB VRAM (GTX 1650).",
            "Recomendado para la mayoría."),
           ("MEDIUM (Preciso)", "#e67e22", "NO recomendado en CPU.", "Mínimo 6GB VRAM (RTX 2060, 3060).",
            "Solo si tienes GPU decente."),
           ("TURBO (Muy preciso y rápido)", "#9b59b6", "NO recomendado en CPU.", "Mínimo 6GB VRAM (RTX 2060, 3060).",
            "Casi como LARGE y varias veces más rápido. No traduce al inglés."),
           ("LARGE (Pro)", "#c0392b", "NO recomendado en CPU.", "Mínimo 8GB VRAM (RTX 3080, 4060+).",
            "Muy pesado. Solo gama alta."))


def _tarjeta(titulo, color, cpu, gpu, consejo):
    t = tarjeta()
    estilo(t, f"border:1px solid {alfa(color, 0.75)}; border-radius:12px;")
    v = QVBoxLayout(t)
    v.setContentsMargins(14, 12, 14, 12)
    v.setSpacing(3)
    v.addWidget(etiqueta(titulo, 13, 700, color=color))
    v.addSpacing(4)
    v.addWidget(etiqueta("PROCESADOR", 10, 700, rol="secundario"))
    v.addWidget(etiqueta(cpu, 12, envolver=True))
    v.addSpacing(3)
    v.addWidget(etiqueta("GRÁFICA (GPU)", 10, 700, color=MARCA))
    v.addWidget(etiqueta(gpu, 12, envolver=True))
    v.addSpacing(5)
    v.addWidget(separador())
    v.addSpacing(5)
    v.addWidget(etiqueta(consejo, 12, color=AMARILLO, envolver=True))
    v.addStretch(1)
    return t


def abrir(parent):
    d = Ventanita(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle("¿Cuál modelo elegir?")
    d.setMinimumWidth(px(560))
    lay = QVBoxLayout(d)
    lay.setContentsMargins(20, 18, 20, 16)
    lay.setSpacing(4)
    lay.addWidget(etiqueta_marca("Requisitos de Modelos IA", 17))
    lay.addWidget(etiqueta("Elige según tu tarjeta gráfica (GPU NVIDIA).", 12, rol="secundario"))
    lay.addSpacing(8)
    rejilla = QGridLayout()
    rejilla.setSpacing(10)
    for i, m in enumerate(MODELOS):
        rejilla.addWidget(_tarjeta(*m), i // 2, i % 2)
    lay.addLayout(rejilla)
    lay.addSpacing(8)
    pie = QHBoxLayout()
    pie.addStretch(1)
    pie.addWidget(boton("Entendido", "normal", alto=34, al_pulsar=d.accept))
    pie.addStretch(1)
    lay.addLayout(pie)
    escalar_arbol(d)
    d.exec()
