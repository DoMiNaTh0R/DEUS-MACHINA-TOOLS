# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Bloque de opciones que se abre y se cierra ("Opciones avanzadas"). Cerrado no estorba, pero
dice cuántas de sus opciones están cambiadas: lo que no se ve no debe sorprender en el siguiente trabajo.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from deus_machina.nucleo.tiempo import leer_tiempo
from deus_machina.ui.tema.tokens import GRIS_ICONO, ROJO_TEXTO
from deus_machina.ui.widgets.base import alto_fijo, campo, etiqueta, fijar_icono, fila, poner_fuente


class Plegable(QWidget):
    cambio = Signal(bool)

    def __init__(self, titulo, color, *piezas, abierta=False):
        super().__init__()
        self._titulo, self._color, self._activas = titulo, color, 0
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.boton = QPushButton()
        self.boton.setProperty("tipo", "plegable")
        self.boton.setCheckable(True)
        self.boton.setCursor(Qt.CursorShape.PointingHandCursor)
        alto_fijo(self.boton, 30)
        poner_fuente(self.boton, 12, 700)
        self.boton.toggled.connect(self._alternar)
        v.addWidget(self.boton)
        self.cuerpo = QWidget(self)         # con padre desde que nace: mostrarlo nunca abre una ventana suelta
        self._lay = QVBoxLayout(self.cuerpo)
        self._lay.setContentsMargins(2, 0, 0, 4)
        self._lay.setSpacing(10)
        v.addWidget(self.cuerpo)
        self.agregar(*piezas)
        self.cuerpo.setVisible(abierta)
        self.boton.setChecked(abierta)
        self._pintar()

    def agregar(self, *piezas):
        for p in piezas:
            if isinstance(p, int):
                self._lay.addSpacing(p)
            elif isinstance(p, QWidget):
                self._lay.addWidget(p)
            else:
                self._lay.addLayout(p)
        return self

    def abierta(self):
        return self.boton.isChecked()

    def abrir(self, si=True):
        self.boton.setChecked(si)

    def fijar_activas(self, n):
        """Cuántas opciones de dentro están cambiadas: se ve aunque esté cerrado."""
        if n != self._activas:
            self._activas = n
            self._pintar()

    def _alternar(self, abierta):
        self.cuerpo.setVisible(abierta)
        self._pintar()
        self.cambio.emit(abierta)

    def _pintar(self):
        n = self._activas
        cola = f"  ·  {n} activa{'s' if n != 1 else ''}" if n else ""
        self.boton.setText(f"  {self._titulo}{cola}")
        fijar_icono(self.boton, "abajo" if self.abierta() else "derecha", self._color if n else GRIS_ICONO, 14, 2.2)
        self.boton.setProperty("activo", bool(n))
        self.boton.style().unpolish(self.boton)
        self.boton.style().polish(self.boton)


def subtitulo(texto, nota=""):
    """El nombre de una subsección dentro de un bloque plegable."""
    piezas = [etiqueta(texto, 12, 700)]
    if nota:
        piezas.append(etiqueta(nota, 11, rol="terciario"))
    piezas.append(None)
    return fila(*piezas, espacio=6)


class CampoTiempo:
    """Dos campos, Desde y Hasta, para un tramo ('1:20' a '3:45'). Vacíos = todo."""

    def __init__(self, al_cambiar=None, ayuda_desde="inicio", ayuda_hasta="final"):
        self.desde = campo("", ayuda_desde, alto=30, al_cambiar=self._cambio)
        self.hasta = campo("", ayuda_hasta, alto=30, al_cambiar=self._cambio)
        for e in (self.desde, self.hasta):
            e.setToolTip("Minutos:segundos (1:20), horas:minutos:segundos (1:02:03) o solo segundos (90)")
        self._al_cambiar = al_cambiar
        self.error = etiqueta("", 11, color=ROJO_TEXTO, envolver=True)
        self.error.setVisible(False)
        self.layout = fila(etiqueta("Desde", 12, rol="secundario"), self.desde, etiqueta("hasta", 12, rol="secundario"),
                           self.hasta, espacio=6)

    def piezas(self):
        return [self.layout, self.error]

    def _cambio(self, *_):
        self.validar()
        if self._al_cambiar:
            self._al_cambiar()

    def validar(self):
        """El mensaje de lo que está mal escrito, o '' si se entiende (también lo pone debajo de los campos)."""
        mensaje = ""
        try:
            inicio, fin = leer_tiempo(self.desde.text()), leer_tiempo(self.hasta.text())
            if fin is not None and fin <= (inicio or 0):
                mensaje = "El final tiene que ir después del inicio"
        except ValueError as e:
            mensaje = str(e)
        self.error.setText(mensaje)
        self.error.setVisible(bool(mensaje))
        return mensaje

    def valores(self):
        """(inicio, fin) en segundos, o (None, None). Con algo mal escrito: ValueError."""
        from deus_machina.nucleo.tiempo import leer_tramo
        return leer_tramo(self.desde.text(), self.hasta.text())

    def activo(self):
        return bool(self.desde.text().strip() or self.hasta.text().strip())

    def limpiar(self):
        self.desde.clear()
        self.hasta.clear()

    def habilitar(self, si):
        self.desde.setEnabled(si)
        self.hasta.setEnabled(si)
