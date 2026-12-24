# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Ventana modal con una o varias listas para marcar. La usan pistas, subtítulos y descargas."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import NARANJA, mezcla
from deus_machina.ui.widgets.base import (Ventanita, boton, boton_primario, casilla, color_etiqueta, escalar_arbol, etiqueta,
                                          etiqueta_marca, poner_acento)
from deus_machina.ui.widgets.lista_marcable import ListaMarcable


def dialogo_listas(parent, *, titulo_ventana, titulo, subtitulo, texto, secciones, texto_aceptar="ACEPTAR",
                   color="#1f6aa5", color_titulo=None, texto_cancelar="Cancelar", texto_recordar=None,
                   recordar_inicial=False, ancho=560):
    """
    (Hilo de la interfaz) secciones: [{"filas": [...], "multiple": bool, "minimo": int (cuántas
    hay que marcar para aceptar), "rapidos": [(texto, criterio(valor))], "titulo": str, "nota":
    str, "aviso_minimo": str, "extra": (texto, valor que devuelve)}].
    Devuelve (resultado, ¿recordar?): resultado = [lo marcado en cada sección], None si se
    canceló o el valor del botón "extra".
    """
    d = Ventanita(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle(titulo_ventana)
    d.setFixedWidth(px(ancho))
    poner_acento(d, color, mezcla(color, "#ffffff", 0.3))
    lay = QVBoxLayout(d)
    lay.setContentsMargins(20, 16, 20, 14)
    lay.setSpacing(6)
    lay.addWidget(etiqueta_marca(titulo, 17, color=color_titulo))
    if subtitulo:
        lay.addWidget(etiqueta(subtitulo, 12, envolver=True))
    if texto:
        lay.addWidget(etiqueta(texto, 11, rol="secundario", envolver=True))

    resultado = {"v": None, "recordar": False}
    lbl_aviso = etiqueta("", 11, color=NARANJA)
    chk = casilla(texto_recordar or "", bool(recordar_inicial))

    def _cerrar(valor):
        resultado["v"] = valor
        resultado["recordar"] = chk.isChecked() and bool(texto_recordar)
        d.accept()

    listas = []
    visibles = 9 if len(secciones) == 1 else 5
    for sec in secciones:
        if sec.get("titulo"):
            lay.addSpacing(6)
            lay.addWidget(etiqueta(sec["titulo"], 12, 700))
        lista = ListaMarcable(sec["filas"], multiple=sec.get("multiple", True),
                              filas_visibles=sec.get("filas_visibles", visibles))
        lista.cambio.connect(lambda: lbl_aviso.setText(""))
        lay.addWidget(lista)
        if sec.get("rapidos") or sec.get("extra"):
            fila = QHBoxLayout()
            fila.setSpacing(6)
            for txt, criterio in sec.get("rapidos") or []:
                fila.addWidget(boton(txt, "normal", alto=26, al_pulsar=lambda c=criterio, l=lista: l.marcar(c)))
            fila.addStretch(1)
            if sec.get("extra"):
                txt, valor = sec["extra"]
                fila.addWidget(boton(txt, "ghost", alto=26, al_pulsar=lambda v=valor: _cerrar(v)))
            lay.addLayout(fila)
        if sec.get("nota"):
            lay.addWidget(etiqueta(sec["nota"], 11, rol="secundario", envolver=True))
        listas.append((lista, sec))

    if texto_recordar:
        lay.addSpacing(6)
        lay.addWidget(chk)

    def _aceptar():
        valores = []
        for lista, sec in listas:
            marcadas = lista.valores()
            if len(marcadas) < sec.get("minimo", 1):
                color_etiqueta(lbl_aviso, NARANJA)
                lbl_aviso.setText(sec.get("aviso_minimo") or "Marca al menos una opción.")
                return
            valores.append(marcadas)
        _cerrar(valores)

    lay.addSpacing(8)
    pie = QHBoxLayout()
    pie.addWidget(lbl_aviso, 1)
    pie.addWidget(boton(texto_cancelar, "normal", alto=36, al_pulsar=lambda: _cerrar(None)))
    aceptar = boton_primario(texto_aceptar, alto=36, al_pulsar=_aceptar)
    aceptar.setDefault(True)
    pie.addWidget(aceptar)
    lay.addLayout(pie)
    escalar_arbol(d)
    d.exec()
    return resultado["v"], resultado["recordar"]


def elegir_opciones(parent, titulo_ventana, titulo, subtitulo, texto, opciones, multiple, texto_cancelar,
                    con_recordar=False, minimo=1, rapidos=None, color="#c0392b", color_titulo="#ff4d4d"):
    """
    (Hilo de la interfaz) Ventana para marcar opciones: [(etiqueta, valor, marcada)].
    rapidos: botones para marcar de un clic, [(texto, criterio(valor))]; si no se indican,
    Todos / Ninguno. minimo: cuántas hay que marcar para aceptar (0 = se puede aceptar sin
    ninguna: devuelve []).
    Devuelve (valores elegidos o None si se cancela, ¿usar lo mismo en el resto?).
    """
    if rapidos is None:
        rapidos = [("Todos", lambda v: True), ("Ninguno", lambda v: False)] if multiple else []
    res, recordar = dialogo_listas(
        parent, titulo_ventana=titulo_ventana, titulo=titulo, subtitulo=subtitulo, texto=texto,
        secciones=[{"filas": opciones, "multiple": multiple, "minimo": minimo, "rapidos": rapidos}],
        color=color, color_titulo=color_titulo, texto_cancelar=texto_cancelar,
        texto_recordar="Usar la misma elección para el resto de la lista" if con_recordar else None,
        recordar_inicial=True)
    return (res[0] if isinstance(res, list) else None), recordar

