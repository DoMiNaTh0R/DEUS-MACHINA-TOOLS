# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""La aplicación Qt: splash, preparación del entorno en segundo plano y ventana principal."""
import os
import sys
import time
import traceback

from PySide6.QtCore import QLibraryInfo, QTimer, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from deus_machina.nucleo.deno import configurar_deno_local
from deus_machina.nucleo.ffmpeg import configurar_ffmpeg_local
from deus_machina.nucleo.rutas import resource_path
from deus_machina.servicios import renombrar
from deus_machina.servicios.descargas.cola import limpiar_temporales_viejos
from deus_machina.ui import puente
from deus_machina.ui.tema import motor
from deus_machina.ui.tema.escala import escala, piso_de_pantalla

SPLASH_MINIMO_MS = 700      # para que no sea un parpadeo: se alcanza a ver la marca


def qt_en_espanol(app):
    """Lo que Qt dibuja por su cuenta (el menú de clic derecho de un campo de texto) en español."""
    traductor = QTranslator(app)
    if not traductor.load("qtbase_es", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        print("[Arranque] Sin traducción de Qt: sus menús quedan en inglés.")
        return None
    app.installTranslator(traductor)
    return traductor


def correr():
    t0 = time.monotonic()
    app = QApplication(sys.argv)
    app.setApplicationName("DEUS MACHINA | TOOLS")
    app.setOrganizationName("DEUS MACHINA")
    app.setWindowIcon(QIcon(resource_path(os.path.join("imgtype", "1.ico"))))
    qt_en_espanol(app)
    puente.instalar()
    motor.instalar(app)

    # Cualquier error sin atrapar va al registro de la sesión; la ventana sigue viva
    def _sin_atrapar(tipo, valor, tb):
        print("[Error sin atrapar]\n" + "".join(traceback.format_exception(tipo, valor, tb)))
    sys.excepthook = _sin_atrapar

    from deus_machina.ui.splash import Splash
    pantalla = app.primaryScreen()
    escala.fijar(piso_de_pantalla(pantalla.geometry().height()), pantalla.devicePixelRatio())
    splash = Splash()
    splash.show()
    app.processEvents()
    print(f"[Arranque] Splash visible en {time.monotonic() - t0:.2f} s (desde la QApplication)")

    QTimer.singleShot(120, motor.cargar_simbolos)
    estado = {}

    def _mostrar_ventana():
        from deus_machina.ui.ventana import VentanaPrincipal
        ventana = VentanaPrincipal()
        estado["ventana"] = ventana
        ventana.show()
        ventana.raise_()
        ventana.activateWindow()
        splash.close()
        from deus_machina.ui.preparador import Preparador
        Preparador(ventana).empezar()
        recuperados, renombrados = estado.get("renombrado", (0, 0))
        if recuperados or renombrados:
            from deus_machina.ui.widgets.avisos import aviso
            partes = []
            if recuperados:
                partes.append(f"{recuperados} archivo{'s' if recuperados != 1 else ''} recuperó su nombre original")
            if renombrados:
                partes.append(f"{renombrados} ya renombrado{'s' if renombrados != 1 else ''} se puede{'n' if renombrados != 1 else ''} "
                              "deshacer en el Renombrador")
            aviso("El último renombrado se interrumpió: " + " y ".join(partes) + ".", "aviso", ventana, ms=12000)
        print(f"[Arranque] Ventana principal visible en {time.monotonic() - t0:.2f} s")

    def _preparar():
        # Ubicar FFmpeg y Deno toca el disco: que no frene el dibujo del splash
        for fn in (configurar_ffmpeg_local, configurar_deno_local, limpiar_temporales_viejos):
            try:
                fn()
            except Exception as e:
                print(f"Error en la preparación ({fn.__name__}): {e}")
        try:
            estado["renombrado"] = renombrar.recuperar_pendiente()
        except Exception as e:
            print(f"Error recuperando el renombrado interrumpido: {e}")
        puente.en_ui(_preparado)

    def _preparado():
        splash.listo()
        restante = SPLASH_MINIMO_MS - int((time.monotonic() - t0) * 1000)
        QTimer.singleShot(max(60, restante), _mostrar_ventana)

    puente.en_hilo(_preparar, nombre="dmt_preparar")
    sys.exit(app.exec())
