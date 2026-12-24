# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Ningún programa de consola abre ventana. Sin dependencias: lo carga el lanzador antes que nada, en TODO
proceso de la app (la ventana, el motor de OCR, spotDL).

En la app compilada no hay consola, y cada programa de consola que se lanza sin pedirlo expresamente
abre su propia ventana negra que aparece y se cierra: FFmpeg, el Deno de yt-dlp, el "where ccache" que
corre PaddlePaddle al cargarse dentro del motor de OCR… Pedir la ventana "oculta" no alcanza en Windows 11
con Terminal como consola: hay que lanzarlos sin consola (CREATE_NO_WINDOW).
"""
import ctypes
import os
import subprocess

_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
# Quien pide una consola propia o ninguna, sabe lo que hace: se le respeta
_CON_CONSOLA = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10) | getattr(subprocess, "DETACHED_PROCESS", 0x08)


def _dmt_sin_consola():
    """True si este proceso no tiene consola visible (app compilada, pythonw, procesos hijos)."""
    if os.name != "nt":
        return False
    try:
        return not ctypes.windll.kernel32.GetConsoleWindow()
    except Exception:
        return False


def _dmt_subprocesos_sin_ventana():
    """Desde aquí, todo subprocess.Popen (y por eso run, call, check_output y os.popen) se lanza sin consola."""
    if os.name != "nt":
        return
    original = subprocess.Popen.__init__
    if getattr(original, "_dmt_sin_ventana", False):
        return

    def __init__(self, *args, **kwargs):
        if len(args) < 14:          # creationflags no vino como argumento posicional
            flags = kwargs.get("creationflags") or 0
            if not flags & _CON_CONSOLA:
                kwargs["creationflags"] = flags | _SIN_VENTANA
        original(self, *args, **kwargs)

    __init__._dmt_sin_ventana = True
    subprocess.Popen.__init__ = __init__

    # os.system va directo al cmd.exe de C, sin pasar por Popen: también abriría su ventana
    def _system(comando):
        try:
            return subprocess.call(comando, shell=True)
        except OSError:
            return 1

    os.system = _system


def evitar_consolas():
    """Si este proceso no tiene consola, que ningún programa que lance abra una."""
    if _dmt_sin_consola():
        _dmt_subprocesos_sin_ventana()
