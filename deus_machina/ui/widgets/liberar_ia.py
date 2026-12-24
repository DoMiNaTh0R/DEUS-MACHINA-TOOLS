# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Botón "Liberar modelo IA" (Inicio, Transcripción, OCR y Quitar fondo): saca de memoria el
modelo cargado, sea cual sea. Todos los botones muestran siempre lo mismo.
"""
from PySide6.QtCore import QObject, QTimer, Signal

from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.tokens import GRIS_ICONO
from deus_machina.ui.widgets.base import boton

TEXTO_NORMAL = "Liberar modelo IA"


class _Estado(QObject):
    cambio = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self.texto, self.activo = TEXTO_NORMAL, True
        self._hilo = None
        self._gen = 0
        self._vigilando = False

    def mostrar(self, texto, restaurar_ms=None, activo=False):
        """Mientras muestra un aviso el botón queda desactivado: sin clics repetidos."""
        self.texto, self.activo = texto, activo
        self.cambio.emit(texto, activo)
        self._gen += 1
        gen = self._gen
        if restaurar_ms:
            QTimer.singleShot(restaurar_ms, lambda: gen == self._gen and self.mostrar(TEXTO_NORMAL, activo=True))

    def liberar(self):
        """Si alguno está trabajando (o hay otro esperando turno) se libera cuando termine el último."""
        if self._hilo is not None and self._hilo.is_alive() or not self.activo:
            return

        def _trabajo():
            try:
                res = gestor_ia.liberar_todo_al_terminar(carril_ia.hay_en_espera)
            except Exception as e:
                print(f"[Modelos IA] No se pudo liberar: {e}")
                res = "error"
            en_ui(self._resultado, res)

        self.mostrar("Liberando…")
        self._hilo = en_hilo(_trabajo, nombre="dmt_liberar_ia")

    def _resultado(self, res):
        if res == "al_terminar":
            self.mostrar("Se libera al terminar")
            if not self._vigilando:
                self._vigilando = True
                QTimer.singleShot(1000, self._vigilar)
        elif res == "ahora":
            self.mostrar("Modelo liberado", 2200)
        elif res == "nada":
            self.mostrar("No hay modelo cargado", 2200)
        else:
            self.mostrar("No se pudo liberar", 2200)

    def _vigilar(self):
        if gestor_ia.liberacion_pendiente():
            QTimer.singleShot(1000, self._vigilar)
            return
        self._vigilando = False
        self.mostrar("Modelo liberado", 2200)


_estado = _Estado()


def BotonLiberarIA(alto=32, ancho=190):
    b = boton(_estado.texto, "ghost", "brillo", GRIS_ICONO, ancho=ancho, alto=alto, al_pulsar=_estado.liberar)
    b.setEnabled(_estado.activo)

    def _reflejar(texto, activo):
        b.setText("  " + texto)
        b.setEnabled(activo)
    _estado.cambio.connect(_reflejar)
    return b
