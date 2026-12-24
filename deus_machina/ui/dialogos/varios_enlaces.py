# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Ventana para pegar muchos enlaces de una vez: uno por línea, o separados por espacios."""
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout

from deus_machina.servicios.descargas.spotify import normalizar_enlace
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import NARANJA, mezcla
from deus_machina.ui.widgets.base import (Ventanita, boton, boton_primario, color_etiqueta, escalar_arbol, etiqueta, etiqueta_marca,
                                          poner_acento)

MAXIMO = 500        # más que esto en una sola vez casi seguro es un pegado equivocado


def separar_enlaces(texto):
    """
    (enlaces válidos sin repetir y en orden, cuántas líneas no traían ningún enlace).
    Una línea puede traer varios enlaces separados por espacios, comas o punto y coma.
    """
    vistos, enlaces, malas = set(), [], 0
    for linea in (texto or "").splitlines():
        trozos = [t for t in re.split(r"[\s,;]+", linea) if t]
        if not trozos:
            continue
        validos = [u for u in (normalizar_enlace(t) for t in trozos) if u]
        if not validos:
            malas += 1
        for url in validos:
            if url not in vistos:
                vistos.add(url)
                enlaces.append(url)
    return enlaces, malas


def pedir_enlaces(parent, *, titulo, detalle, texto_aceptar="AGREGAR", color="#2cc985"):
    """(Hilo de la interfaz) Lista de enlaces válidos o None si se cancela."""
    d = Ventanita(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle("Varios enlaces")
    d.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    d.setMinimumSize(px(620), px(440))
    poner_acento(d, color, mezcla(color, "#ffffff", 0.3))
    lay = QVBoxLayout(d)
    lay.setContentsMargins(20, 16, 20, 14)
    lay.setSpacing(8)
    lay.addWidget(etiqueta_marca(titulo, 17))
    lay.addWidget(etiqueta(detalle, 12, rol="secundario", envolver=True))

    caja = QPlainTextEdit()
    caja.setPlaceholderText("https://www.youtube.com/watch?v=…\nhttps://www.tiktok.com/@…\nhttps://open.spotify.com/track/…")
    caja.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    lay.addWidget(caja, 1)

    lbl = etiqueta("Pega un enlace por línea.", 11, rol="secundario")
    resultado = {"v": None}
    aceptar = boton_primario(texto_aceptar, alto=36)

    def _contar():
        enlaces, malos = separar_enlaces(caja.toPlainText())
        partes = []
        if enlaces:
            partes.append(f"{len(enlaces)} enlace{'s' if len(enlaces) != 1 else ''}")
        if malos:
            partes.append(f"{malos} línea{'s' if malos != 1 else ''} no {'son enlaces' if malos != 1 else 'es enlace'} y se ignora{'n' if malos != 1 else ''}")
        if len(enlaces) > MAXIMO:
            partes.append(f"el máximo es {MAXIMO}")
        lbl.setText(" · ".join(partes) or "Pega un enlace por línea.")
        color_etiqueta(lbl, NARANJA if malos or len(enlaces) > MAXIMO else None)
        aceptar.setEnabled(0 < len(enlaces) <= MAXIMO)
        aceptar.setText(f"{texto_aceptar} {len(enlaces)}" if enlaces else texto_aceptar)

    def _pegar():
        texto = QGuiApplication.clipboard().text()
        if texto:
            actual = caja.toPlainText()
            caja.setPlainText(f"{actual.rstrip()}\n{texto}" if actual.strip() else texto)

    def _aceptar():
        enlaces, _malos = separar_enlaces(caja.toPlainText())
        if 0 < len(enlaces) <= MAXIMO:
            resultado["v"] = enlaces        # se lee antes de cerrar: el diálogo se borra al volver de exec()
            d.accept()

    caja.textChanged.connect(_contar)
    aceptar.clicked.connect(_aceptar)
    herramientas = QHBoxLayout()
    herramientas.setSpacing(6)
    herramientas.addWidget(boton("Pegar", "normal", "pegar", alto=28, al_pulsar=_pegar))
    herramientas.addWidget(boton("Vaciar", "ghost", alto=28, al_pulsar=caja.clear))
    herramientas.addStretch(1)
    herramientas.addWidget(lbl)
    lay.addLayout(herramientas)

    pie = QHBoxLayout()
    pie.addStretch(1)
    pie.addWidget(boton("Cancelar", "normal", alto=36, al_pulsar=d.reject))
    pie.addWidget(aceptar)
    lay.addLayout(pie)
    _contar()
    escalar_arbol(d)
    caja.setFocus()
    d.exec()
    return resultado["v"]
