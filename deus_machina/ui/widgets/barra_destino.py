# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""'Guardar en': Misma carpeta / Carpeta X / Elegir otra, con su botón para abrir la salida."""
import os
import subprocess

from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from deus_machina.servicios.lotes import Destino
from deus_machina.ui.widgets.avisos import error
from deus_machina.ui.widgets.base import boton, etiqueta, recortar_medio
from deus_machina.ui.widgets.segmentado import Segmentado

MISMA = "Misma carpeta"
OTRA = "Elegir otra…"


def abrir_en_explorador(carpeta, parent=None):
    try:
        if os.name == "nt":
            os.startfile(carpeta)
        else:
            subprocess.Popen(["xdg-open", carpeta])
    except Exception as e:
        error(parent, "Error", f"No se pudo abrir la carpeta:\n{carpeta}\n\n{e}")


class BarraDestino(QWidget):
    def __init__(self, subcarpeta, archivos_fn=None, titulo="Guardar en", con_abrir=True):
        super().__init__()
        self._subcarpeta = subcarpeta
        self._archivos_fn = archivos_fn or (lambda: [])
        self._ruta = ""
        self._reciente = None
        self._sub = subcarpeta if subcarpeta else None
        opciones = [MISMA] + ([self._sub] if self._sub else []) + [OTRA]
        self._anterior = MISMA
        self.seg = Segmentado(opciones, MISMA, alto=34, expandir=True, compacto=True, al_cambiar=self._cambio)
        self._etiqueta_ruta = etiqueta("", 11, rol="terciario")
        self._etiqueta_ruta.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(etiqueta(titulo, 12, rol="secundario"))
        lay.addWidget(self.seg)
        lay.addWidget(self._etiqueta_ruta)
        if con_abrir:
            self.abrir_btn = boton("Abrir carpeta de salida", "normal", "carpeta", al_pulsar=self.abrir)
            lay.addWidget(self.abrir_btn)

    def _cambio(self, valor):
        if valor == OTRA:
            ruta = QFileDialog.getExistingDirectory(self.window(), "Elegir carpeta de destino", self._ruta)
            if ruta:
                self._ruta = os.path.normpath(ruta)
                self._mostrar_ruta()
                self._anterior = OTRA
            else:
                # Canceló: se regresa a lo que estaba seleccionado antes
                self.seg.fijar(self._anterior)
                if self._anterior != OTRA:
                    self._mostrar_ruta(False)
        else:
            self._anterior = valor
            self._ruta = ""
            self._mostrar_ruta(False)

    def _mostrar_ruta(self, visible=True):
        self._etiqueta_ruta.setText(f"Ruta: {recortar_medio(self._ruta, 46)}" if visible else "")
        self._etiqueta_ruta.setToolTip(self._ruta if visible else "")
        self._etiqueta_ruta.setVisible(visible)

    def destino(self):
        """Foto de la elección actual: el trabajo no vuelve a mirar la pantalla."""
        v = self.seg.valor()
        if v == OTRA and self._ruta:
            return Destino("otra", self._subcarpeta, self._ruta)
        if self._sub and v == self._sub:
            return Destino("sub", self._subcarpeta)
        return Destino("misma", self._subcarpeta)

    def registrar_salida(self, carpeta):
        if carpeta:
            self._reciente = carpeta

    def resolver(self):
        """Carpeta que corresponde a la opción actual (o None si todavía no hay ninguna)."""
        v = self.seg.valor()
        try:
            archivos = [f for f in (self._archivos_fn() or []) if f]
        except Exception:
            archivos = []
        carpeta = None
        if v == OTRA:
            carpeta = self._ruta or None
        elif archivos:
            base = os.path.dirname(os.path.abspath(archivos[0]))
            if self._sub and v == self._sub:
                sub = os.path.join(base, self._subcarpeta)
                # Si aún no existe (se crea al procesar) se abre la carpeta de origen
                carpeta = sub if os.path.isdir(sub) else base
            else:
                carpeta = base
        if not carpeta or not os.path.isdir(carpeta):
            carpeta = self._reciente if self._reciente and os.path.isdir(self._reciente) else None
        return carpeta

    def abrir(self):
        carpeta = self.resolver()
        if carpeta:
            abrir_en_explorador(carpeta, self.window())
            return
        from deus_machina.ui.widgets.avisos import informar
        informar(self.window(), "Abrir carpeta",
                 "Todavía no hay una carpeta de destino.\n\n"
                 "Agrega archivos (o elige una carpeta con \"Elegir otra…\") y vuelve a intentarlo.")

    def bloquear(self, bloqueada):
        self.seg.setEnabled(not bloqueada)


class BarraCarpeta(QWidget):
    """'Guardar en' para lo que no parte de un archivo (enlaces): una carpeta de siempre o elegir otra."""

    def __init__(self, nombre, ruta_defecto, titulo="Guardar en"):
        super().__init__()
        self._nombre = nombre
        self._defecto = ruta_defecto
        self._ruta = ""
        self._reciente = None
        self.seg = Segmentado([nombre, OTRA], nombre, alto=34, expandir=True, compacto=True, al_cambiar=self._cambio)
        self._etiqueta_ruta = etiqueta("", 11, rol="terciario")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(etiqueta(titulo, 12, rol="secundario"))
        lay.addWidget(self.seg)
        lay.addWidget(self._etiqueta_ruta)
        self.abrir_btn = boton("Abrir carpeta de salida", "normal", "carpeta", al_pulsar=self.abrir)
        lay.addWidget(self.abrir_btn)
        self._mostrar_ruta()

    def _cambio(self, valor):
        if valor == OTRA:
            ruta = QFileDialog.getExistingDirectory(self.window(), "Elegir carpeta de destino", self._ruta)
            if ruta:
                self._ruta = os.path.normpath(ruta)
            elif not self._ruta:
                self.seg.fijar(self._nombre)    # canceló: se regresa a la de siempre
        else:
            self._ruta = ""
        self._mostrar_ruta()

    def _mostrar_ruta(self):
        ruta = self.carpeta()
        self._etiqueta_ruta.setText(recortar_medio(ruta, 46))
        self._etiqueta_ruta.setToolTip(ruta)

    def carpeta(self):
        """A dónde va lo que se guarde ahora."""
        return self._ruta if self.seg.valor() == OTRA and self._ruta else self._defecto

    def registrar_salida(self, carpeta):
        if carpeta:
            self._reciente = carpeta

    def abrir(self):
        carpeta = self._reciente if self._reciente and os.path.isdir(self._reciente) else self.carpeta()
        try:
            os.makedirs(carpeta, exist_ok=True)
        except OSError as e:
            error(self.window(), "Error", f"No se pudo crear la carpeta:\n{carpeta}\n\n{e}")
            return
        abrir_en_explorador(carpeta, self.window())

    def bloquear(self, bloqueada):
        self.seg.setEnabled(not bloqueada)
