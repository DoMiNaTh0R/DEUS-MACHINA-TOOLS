# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Arranque. Lo que no necesita interfaz (spotDL, el motor de OCR) nunca llega a cargar Qt."""
import ctypes
import multiprocessing
import sys
import threading
# Cargados aquí, antes de abrir ningún hilo: si un hilo está a medio importar "typing" mientras otro define
# una dataclass, dataclasses ve el módulo a medias y falla ("partially initialized module 'typing'").
# Le pasaba al abrir el .py con Python 3.14.
import dataclasses  # noqa: F401
import typing  # noqa: F401


def main():
    multiprocessing.freeze_support()

    # Si el .exe se relanzó para correr spotDL, se ejecuta aquí y termina sin abrir interfaz
    from deus_machina.nucleo.procesos import _dmt_despachar_modulo_si_corresponde
    _dmt_despachar_modulo_si_corresponde()

    from deus_machina.nucleo.red import _dmt_usar_certificados_del_sistema
    from deus_machina.nucleo.registro import _dmt_activar_faulthandler, _dmt_preparar_stdio_app
    from deus_machina.nucleo.rutas import _dmt_migrar_datos_viejos, _is_frozen_build
    from deus_machina.nucleo.temporales import _dmt_carpeta_actual_segura, _dmt_iniciar_temporales

    # Datos de la v3.0 (%LOCALAPPDATA%\DeusMachinaTools) → DEUS MACHINA\DeusMachinaTools,
    # antes de abrir el log de la sesión (que vive en esa carpeta)
    msg_migracion = _dmt_migrar_datos_viejos()

    # Registro para builds sin consola y carpeta temporal propia de esta sesión
    _dmt_preparar_stdio_app()
    _dmt_activar_faulthandler()
    _dmt_iniciar_temporales()
    # Si abrió en C:\Windows\system32 (o donde no se puede escribir): a la carpeta temporal de la sesión
    _dmt_carpeta_actual_segura()
    print(f"[DMT] Python {sys.version.split()[0]} | compilado={_is_frozen_build()} | {sys.executable}")
    if msg_migracion:
        print(msg_migracion)

    # Certificados de Windows para HTTPS: en un hilo, para no retrasar la ventana
    threading.Thread(target=_dmt_usar_certificados_del_sistema, daemon=True).start()

    # El ícono de la barra de tareas es el de la app, no el de Python
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DEUSMACHINA_DOMINATH0R")
    except Exception:
        pass

    from deus_machina.ui.app import correr
    correr()


if __name__ == "__main__":
    main()
