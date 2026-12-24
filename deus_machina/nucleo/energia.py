# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Apagar o suspender la PC (lo pide el usuario para cuando termine un trabajo largo)."""
import ctypes
import os
import subprocess

APAGAR, SUSPENDER = "apagar", "suspender"


def apagar():
    """Apaga Windows como el menú Inicio: los programas abiertos se cierran solos."""
    subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def suspender():
    """Suspende (no hiberna): la PC se despierta como se dejó."""
    if os.name == "nt":
        ctypes.windll.powrprof.SetSuspendState(False, False, False)


def ejecutar(accion):
    {APAGAR: apagar, SUSPENDER: suspender}[accion]()
