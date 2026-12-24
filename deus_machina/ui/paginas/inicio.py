# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Inicio: el Menú de Herramientas de siempre, y lo que está pasando ahora."""
import os

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from deus_machina.ui.actividad import actividad, hace_cuanto
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible, t as tokens_actuales
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA, MARCA_RELLENO, MODULOS, NARANJA, ORDEN_MENU, ROJO_TEXTO, Modulo, mezcla
from deus_machina.ui.widgets.barra_destino import abrir_en_explorador
from deus_machina.ui.widgets.base import (alto_minimo, ancho_fijo, barra, boton, columna, cuadro_icono, escalar_arbol, etiqueta, etiqueta_marca,
                                          fijar_barra, fila, icono, tarjeta)
from deus_machina.ui.widgets.liberar_ia import BotonLiberarIA

REFRESCO_MS = 250       # varios avisos seguidos se pintan una sola vez
RECORTE = Qt.TextElideMode.ElideRight
ANCHO_DETALLE = 170     # cabe "12.3 MB/s · faltan 00:32"; el título se queda con el resto
YO = Modulo("inicio", "Inicio", "Menú de Herramientas", MARCA_RELLENO, MARCA, "grid",
            "Elige una herramienta o suelta archivos en cualquier parte: te sugerimos dónde van.")


class _TarjetaModulo(QFrame):
    """Cada herramienta con su color: un degradado que se aviva al pasar el cursor."""

    def __init__(self, m, atajo, al_pulsar):
        super().__init__()
        self._m = m
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        alto_minimo(self, 78)
        self._al_pulsar = al_pulsar
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        lay.addWidget(cuadro_icono(m.icono, m.relleno, m.brillante, 46, 12, en_claro="puro"))
        tx = QVBoxLayout()
        tx.setSpacing(2)
        tx.addStretch(1)
        tx.addWidget(etiqueta(m.titulo, 14, 600, recortar=RECORTE))
        tx.addWidget(etiqueta(m.descripcion, 11, rol="secundario", envolver=True))
        tx.addStretch(1)
        lay.addLayout(tx, 1)
        lay.addWidget(etiqueta(atajo, 10, 600, rol="terciario"), alignment=Qt.AlignmentFlag.AlignTop)

    def enterEvent(self, ev):
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        self.update()
        super().leaveEvent(ev)

    def paintEvent(self, _ev):
        tk = tokens_actuales()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        ruta = QPainterPath()
        ruta.addRoundedRect(caja, px(12), px(12))
        encima = self.underMouse()
        p.fillPath(ruta, QColor(tk.sup1))
        degradado = QLinearGradient(0, 0, self.width(), 0)
        # En los claros, el color aclarado con blanco: translúcido se ensuciaba con el del tema (azul sobre durazno da gris)
        c = QColor(mezcla(self._m.relleno, "#ffffff", 0.45) if tk.claro else self._m.relleno)
        c.setAlphaF((0.85 if encima else 0.55) if tk.claro else (0.44 if encima else 0.26))
        degradado.setColorAt(0.0, c)
        c.setAlphaF(0.0)
        degradado.setColorAt(0.85, c)
        p.fillPath(ruta, degradado)
        borde = QColor(legible(self._m.brillante)) if encima else QColor(tk.borde)
        p.setPen(QPen(borde, 1))
        p.drawPath(ruta)
        p.end()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self._al_pulsar()


class Pagina(PaginaBase):
    clave = "inicio"

    def __init__(self, ventana):
        super().__init__(ventana)
        self.m = YO
        v = self.armar(extras=(BotonLiberarIA(), ), margenes=(28, 14, 28, 16))

        g = QGridLayout()
        g.setSpacing(12)
        for i, k in enumerate(ORDEN_MENU):
            g.addWidget(_TarjetaModulo(MODULOS[k], f"Ctrl+{i + 1}", lambda c=k: self.ventana.ir_a(c)), i // 3, i % 3)
        v.addLayout(g, 5)

        abajo = QHBoxLayout()
        abajo.setSpacing(12)
        self._en_curso = tarjeta()
        self._lay_curso = QVBoxLayout(self._en_curso)
        self._lay_curso.setContentsMargins(16, 12, 16, 12)
        self._lay_curso.setSpacing(8)
        self._terminado = tarjeta()
        self._lay_fin = QVBoxLayout(self._terminado)
        self._lay_fin.setContentsMargins(16, 12, 16, 12)
        self._lay_fin.setSpacing(6)
        abajo.addWidget(self._en_curso, 3)
        abajo.addWidget(self._terminado, 2)
        v.addLayout(abajo, 3)

        self._filas_curso = {}      # id -> (barra, detalle): si son los mismos trabajos, solo avanzan
        self._ids_fin = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESCO_MS)
        self._timer.timeout.connect(self._refrescar)
        actividad.cambio.connect(self._programar)
        self._armar_curso(self._activos())
        self._armar_fin()

    def al_entrar(self):
        self._refrescar()
        self._armar_fin()       # "hace 5 min" también envejece

    def _programar(self):
        """Sin gastar nada si la página no está a la vista: al entrar se pone al día."""
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()

    @staticmethod
    def _activos():
        return list(actividad.activos.values())[:4]

    def _limpiar(self, lay):
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif it.layout() is not None:
                self._limpiar(it.layout())

    def _refrescar(self):
        activos = self._activos()
        if [t["id"] for t in activos] == list(self._filas_curso):
            for t in activos:
                b, detalle = self._filas_curso[t["id"]]
                fijar_barra(b, t["fraccion"])
                detalle.setText(t["detalle"])
        else:
            self._armar_curso(activos)
        if self._ids_fin != [t["id"] for t in actividad.recientes[:4]]:
            self._armar_fin()

    def _armar_curso(self, activos):
        self._limpiar(self._lay_curso)
        self._filas_curso = {}
        self._lay_curso.addWidget(etiqueta_marca("En curso", 13))
        if not activos:
            self._lay_curso.addWidget(etiqueta("Nada trabajando ahora mismo.", 12, rol="terciario"))
        for t in activos:
            m = MODULOS.get(t["modulo"])
            color = m.brillante if m else MARCA
            b = barra(t["fraccion"], 5)
            b.setStyleSheet(f"QProgressBar::chunk{{background:{legible(color)}; border-radius:2px;}}")
            detalle = etiqueta(t["detalle"], 11, rol="secundario", recortar=RECORTE, alinear=Qt.AlignmentFlag.AlignRight)
            ancho_fijo(detalle, ANCHO_DETALLE)
            contenedor = QWidget()
            contenedor.setLayout(fila(
                icono(m.icono if m else "actividad", color, 16),
                columna(fila(etiqueta(t["titulo"], 12, 600, recortar=RECORTE), detalle), b, espacio=4),
                espacio=10))
            self._lay_curso.addWidget(contenedor)
            self._filas_curso[t["id"]] = (b, detalle)
        self._lay_curso.addStretch(1)
        escalar_arbol(self._en_curso)

    def _armar_fin(self):
        recientes = actividad.recientes[:4]
        self._ids_fin = [t["id"] for t in recientes]
        self._limpiar(self._lay_fin)
        self._lay_fin.addWidget(etiqueta_marca("Terminado hace poco", 13))
        if not recientes:
            self._lay_fin.addWidget(etiqueta("Aquí aparecerá lo que termines.", 12, rol="terciario"))
        for t in recientes:
            ico, col = {"ok": ("check", MARCA), "cancelado": ("x", NARANJA)}.get(t.get("estado"), ("alerta", ROJO_TEXTO))
            hijos = [icono(ico, col, 15, 2.4), etiqueta(t["titulo"], 12, 600, recortar=RECORTE), None,
                     etiqueta(hace_cuanto(t["fin"]), 11, rol="secundario")]
            carpeta = t.get("carpeta")
            if carpeta and os.path.isdir(carpeta):
                hijos.append(boton("", "ghost", "carpeta", GRIS_ICONO, 30, 26,
                                   al_pulsar=lambda c=carpeta: abrir_en_explorador(c, self)))
            contenedor = QWidget()
            contenedor.setLayout(fila(*hijos, espacio=8))
            self._lay_fin.addWidget(contenedor)
        self._lay_fin.addStretch(1)
        escalar_arbol(self._terminado)
