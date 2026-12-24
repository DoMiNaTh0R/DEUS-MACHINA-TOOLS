# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Configuración persistente: config.json en la carpeta de datos (mismas claves que la 3.x)."""
import json
import os
import threading

from deus_machina.nucleo.rutas import _dmt_base_dir
from deus_machina.nucleo.temporales import _DMT_TEMP_BASE_SISTEMA

_candado = threading.RLock()


def ruta():
    """%LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\config.json"""
    carpeta = _dmt_base_dir()
    if not os.path.isdir(carpeta):
        # Por si falla (permisos raros), carpeta temporal
        carpeta = os.path.join(_DMT_TEMP_BASE_SISTEMA, "DeusMachinaTools")
        os.makedirs(carpeta, exist_ok=True)
    return os.path.join(carpeta, "config.json")


def leer():
    """config.json completo (dict vacío si no existe o está dañado)."""
    try:
        with open(ruta(), "r", encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except Exception:
        return {}


def guardar(**cambios):
    """Actualiza SOLO las claves indicadas y conserva el resto."""
    destino = ruta()
    with _candado:
        datos = leer()
        datos.update(cambios)
        tmp = destino + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
            os.replace(tmp, destino)
            return True
        except Exception as e:
            print(f"Error guardando config: {e}")
            return False
