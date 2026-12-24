# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Deja listas las pantallas que todavía no se han abierto, para que la primera visita no dé el tirón.

Se hace con pinzas, porque en la 3.x preparar por adelantado le quitaba el primer plano a lo que estuvieras usando:
  - Solo con esta ventana al frente. Si estás en otro programa no se hace nada, así que no hay primer plano que quitar.
  - Solo cuando llevas un momento sin tocar ratón ni teclado, sin menús ni diálogos abiertos y sin trabajos en marcha.
  - Un paso corto a la vez, y antes de cada uno se vuelve a mirar todo lo anterior. En cuanto te mueves, se detiene.
  - La pantalla solo se arma, escondida dentro de la ventana. Lo que hace al entrar (buscar micrófonos, revisar la
    tarjeta o la versión de yt-dlp) sigue pasando al entrar de verdad.
"""
import ctypes
import sys

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from deus_machina.ui.actividad import actividad

ESPERA_INICIAL_MS = 1500    # la ventana recién apareció: primero que se dibuje y responda
QUIETO_MS = 900             # sin ratón ni teclado durante este rato
ENTRE_PASOS_MS = 90         # para que lo que haya llegado mientras tanto se atienda
REVISAR_MS = 700            # cada cuánto se mira si ya se puede
ORDEN = ("pdf", "video", "imagen", "descargas", "transcripcion", "audio", "ocr", "renombrar", "metadatos", "ajustes", "actividad")


class _UltimaEntrada(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def ms_sin_tocar_nada():
    """Milisegundos desde la última tecla o movimiento de ratón. Se lo pregunta a Windows: no hay que vigilar eventos."""
    if sys.platform != "win32":
        return 0
    dato = _UltimaEntrada()
    dato.cbSize = ctypes.sizeof(dato)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(dato)):
        return 0
    return (ctypes.windll.kernel32.GetTickCount() - dato.dwTime) & 0xFFFFFFFF


class Preparador(QObject):
    def __init__(self, ventana):
        super().__init__(ventana)
        self._ventana = ventana
        self._faltan = list(ORDEN)
        self._reloj = QTimer(self)
        self._reloj.setSingleShot(True)
        self._reloj.timeout.connect(self._paso)

    def empezar(self):
        self._reloj.start(ESPERA_INICIAL_MS)

    def se_puede(self):
        v = self._ventana
        return (v.isVisible() and v.isActiveWindow() and not v.isMinimized() and not actividad.activos
                and QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None
                and QApplication.mouseButtons() == Qt.MouseButton.NoButton and ms_sin_tocar_nada() >= QUIETO_MS)

    def _paso(self):
        if not self._faltan:
            return
        if not self.se_puede():
            self._reloj.start(REVISAR_MS)
            return
        clave = self._faltan[0]
        try:
            lista = self._ventana.adelantar(clave)
        except Exception as e:
            # Si de verdad está mal, saldrá al entrar, como siempre: aquí no se molesta a nadie
            print(f"[Preparar] {clave}: {type(e).__name__}: {e}")
            lista = True
        if lista:
            self._faltan.pop(0)
        if self._faltan:
            self._reloj.start(ENTRE_PASOS_MS)
