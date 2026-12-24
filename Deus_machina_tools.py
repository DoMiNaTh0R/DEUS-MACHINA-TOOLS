# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Lanzador: esto es lo que se ejecuta y lo que compila PyInstaller. La app está en deus_machina/."""
import multiprocessing
import os
import subprocess
import sys

# En TODO proceso de la app (la ventana, el motor de OCR, spotDL) y antes que nada: ningún programa
# de consola que se lance abre una ventana negra
from deus_machina.nucleo.sin_ventana import evitar_consolas

evitar_consolas()

ENTORNO = "build_env_DMT"       # el que crea bats\crear_venv_dmt.bat: Python 3.13 con todas las librerías


def _usar_entorno_del_proyecto():
    """
    Desde el código, con otro Python (p. ej. el 3.14 del sistema, que no tiene Whisper ni PaddleOCR), la app se
    vuelve a abrir con el del entorno del proyecto, si existe. Devuelve el código de salida o None si no hace falta.
    """
    if getattr(sys, "frozen", False) or os.environ.get("DMT_SIN_RELANZAR"):
        return None
    carpeta = os.path.join(os.path.dirname(os.path.abspath(__file__)), ENTORNO)
    python = os.path.join(carpeta, "Scripts", "pythonw.exe" if os.path.basename(sys.executable).lower().startswith("pythonw")
                          else "python.exe")
    if not os.path.isfile(python) or os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(carpeta):
        return None
    print(f"[DMT] Python {sys.version.split()[0]} no es el del proyecto: se abre con {ENTORNO} "
          "(trae todas las librerías: Whisper, PaddleOCR…).")
    entorno = dict(os.environ, DMT_SIN_RELANZAR="1")
    return subprocess.call([python, os.path.abspath(__file__), *sys.argv[1:]], env=entorno)


if __name__ == "__main__":
    # Antes de importar nada más: un proceso hijo (motor de OCR) termina aquí dentro
    multiprocessing.freeze_support()
    codigo = _usar_entorno_del_proyecto()
    if codigo is not None:
        sys.exit(codigo)
    from deus_machina.__main__ import main
    main()
