# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Aplica el tema elegido a toda la app y deja lista la tipografía."""
import ctypes
import os

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from deus_machina.nucleo import config
from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui.tema.qss import qss_acento, qss_global
from deus_machina.ui.tema.tokens import FUENTE_MARCA, MARCA, MARCA_RELLENO, TEMA_DEFECTO, TEMAS, oscurecer_hasta, tokens


class _Tema(QObject):
    cambio = Signal(object)     # Tokens del tema nuevo

    def __init__(self):
        super().__init__()
        self.nombre = TEMA_DEFECTO
        self.t = tokens(TEMAS[TEMA_DEFECTO])
        self.familia_ui = "Segoe UI"
        self._ventanas = []
        self.instalado = False
        self._principal = None          # la ventana principal, si ya existe: con ella el estilo va por partes

    def registrar_ventana(self, ventana):
        """La barra de título de Windows toma el color del tema (se ignora en Windows 10)."""
        if ventana not in self._ventanas:
            self._ventanas.append(ventana)
        _pintar_barra_titulo(ventana, self.t)


    def por_partes(self, ventana=None):
        """
        ¿El estilo lo lleva cada pantalla y cada diálogo, y no la app entera? Con la app entera, Qt vuelve a pintar uno
        por uno (y varias veces) todos los widgets de todas las pantallas aunque no se vean: cambiar de tema congelaba la
        ventana más de 3 segundos. ventana: la principal, al crearse, para pasar a hacerlo por partes.
        """
        if ventana is not None:
            self._principal = ventana
            QApplication.instance().setStyleSheet("")
        return self._principal is not None and isValid(self._principal)


tema = _Tema()


def t():
    """Los colores del tema actual."""
    return tema.t


def legible(color):
    """
    Los colores de los módulos están pensados para fondos oscuros. En un tema claro se oscurecen lo
    justo para leerse; el blanco se respeta porque solo se usa sobre rellenos de color.
    """
    if not color or not tema.t.claro or str(color).lower() == "#ffffff":
        return color
    return oscurecer_hasta(color, tema.t.sup1, 5.0)


def acento(relleno=MARCA_RELLENO, brillante=MARCA):
    """La hoja de estilo del color de un módulo, para el tema actual."""
    return qss_acento(relleno, legible(brillante), tema.t)


def hoja(relleno=MARCA_RELLENO, brillante=MARCA):
    """Todo el estilo que necesita una pantalla o un diálogo: el del tema y el del color de su módulo."""
    return qss_global(tema.t) + acento(relleno, brillante)


def _colorref(color):
    q = QColor(color)
    return ctypes.c_int(q.red() | (q.green() << 8) | (q.blue() << 16))


def _pintar_barra_titulo(ventana, tk):
    if os.name != "nt":
        return
    try:
        hwnd = int(ventana.winId())
        DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR = 35, 36
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(_colorref(tk.lateral)), 4)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR, ctypes.byref(_colorref(tk.txt)), 4)
    except Exception as e:
        print(f"[Tema] Barra de título sin color propio (no crítico): {e}")


def _esquema_nativo(tk):
    """Controles nativos y barra de título en claro u oscuro, sin ocultar ni mostrar nada."""
    try:
        QGuiApplication.styleHints().setColorScheme(Qt.ColorScheme.Light if tk.claro else Qt.ColorScheme.Dark)
    except Exception as e:
        print(f"[Tema] Sin esquema nativo (no crítico): {e}")


def instalar(app):
    """Una sola vez, al arrancar: estilo base, fuentes y el tema guardado."""
    app.setStyle("Fusion")
    for nombre in ("JetBrainsMono-Regular.ttf", "JetBrainsMono-Bold.ttf"):
        ruta = resource_path(os.path.join("imgtype", nombre))
        if os.path.exists(ruta):
            QFontDatabase.addApplicationFont(ruta)
    familias = set(QFontDatabase.families())
    tema.familia_ui = ("Segoe UI Variable Text" if "Segoe UI Variable Text" in familias
                       else ("Segoe UI" if "Segoe UI" in familias else QApplication.font().family()))
    if FUENTE_MARCA not in familias:
        print("[Tema] JetBrains Mono no disponible: se usa la fuente del sistema.")
    base = QFont(tema.familia_ui)
    base.setPixelSize(13)
    app.setFont(base)

    guardado = config.leer().get("theme")
    aplicar(guardado if guardado in TEMAS else TEMA_DEFECTO, guardar=False)


def cargar_simbolos():
    """
    La primera vez que sale un símbolo que la fuente de la app no trae (✅, ➜, ⟲), Windows busca otra que lo tenga y
    tarda más de medio segundo. Se hace una sola vez, durante el splash, para que no toque al abrir una pantalla.
    """
    f = QFont(tema.familia_ui)
    f.setPixelSize(13)
    QFontMetrics(f).horizontalAdvance("➜✅")


def aplicar(nombre, guardar=True):
    if nombre not in TEMAS:
        return
    claro_antes = tema.t.claro
    primera_vez = not tema.instalado
    tema.nombre = nombre
    tema.t = tokens(TEMAS[nombre])
    app = QApplication.instance()
    if app is not None:
        if primera_vez or claro_antes != tema.t.claro:
            _esquema_nativo(tema.t)
        tema.instalado = True
        if not tema.por_partes():
            app.setStyleSheet(hoja())
    tema._ventanas = [v for v in tema._ventanas if isValid(v)]     # las que ya se cerraron y borraron
    for v in tema._ventanas:
        _pintar_barra_titulo(v, tema.t)
    tema.cambio.emit(tema.t)
    if guardar:
        config.guardar(theme=nombre)
