# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Registro de la sesión: salida a archivo en builds sin consola, faulthandler y diagnóstico de DLL."""
import ctypes
import os
import sys
import time

from deus_machina.nucleo.red import _dmt_usar_certificados_del_sistema
from deus_machina.nucleo.rutas import _dmt_base_dir


def _dmt_version_archivo(ruta):
    """Versión de archivo de una DLL de Windows ('14.44.35211.0'), o '' si no se puede leer."""
    if os.name != "nt":
        return ""
    try:
        from ctypes import wintypes
        ver = ctypes.WinDLL("version")
        ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        ver.GetFileVersionInfoW.restype = wintypes.BOOL
        ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)]
        ver.VerQueryValueW.restype = wintypes.BOOL
        tam = ver.GetFileVersionInfoSizeW(ruta, None)
        if not tam:
            return ""
        buf = ctypes.create_string_buffer(tam)
        if not ver.GetFileVersionInfoW(ruta, 0, tam, buf):
            return ""
        ptr, largo = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(largo)) or not ptr.value:
            return ""
        campos = ctypes.cast(ptr, ctypes.POINTER(wintypes.DWORD * 4)).contents
        ms, ls = campos[2], campos[3]
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return ""


# Diagnóstico detallado en la terminal (inventario de DLL, comandos FFmpeg completos).
# Apagado por defecto. Para activarlo: abrir la app con la variable DMT_DIAG=1
#   PowerShell:  $env:DMT_DIAG=1; python Deus_machina_tools.py
_DMT_DIAG = os.environ.get("DMT_DIAG", "").strip().lower() not in ("", "0", "no", "false")


_DMT_DLLS_VIGILADAS = ("msvcp140", "vcruntime140", "concrt140", "cudnn", "cublas", "cudart",
                       "onnxruntime", "libiomp5", "ctranslate2", "libpaddle", "mklml", "zlibwapi")


_DMT_ULTIMO_INVENTARIO = None


def _dmt_dlls_cargadas():
    """Rutas (y versión) de las DLL sensibles ya cargadas en este proceso (solo Windows)."""
    if os.name != "nt":
        return []
    try:
        from ctypes import wintypes
        psapi = ctypes.WinDLL("psapi")
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE),
                                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        k32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
        proceso = k32.GetCurrentProcess()
        modulos = (wintypes.HMODULE * 4096)()
        necesario = wintypes.DWORD()
        if not psapi.EnumProcessModules(proceso, modulos, ctypes.sizeof(modulos), ctypes.byref(necesario)):
            return []
        cuantos = min(4096, necesario.value // ctypes.sizeof(wintypes.HMODULE))
        buf = ctypes.create_unicode_buffer(1024)
        salida = []
        for i in range(cuantos):
            if not k32.GetModuleFileNameW(modulos[i], buf, 1024):
                continue
            ruta = buf.value
            nombre = os.path.basename(ruta).lower()
            if nombre.startswith(_DMT_DLLS_VIGILADAS):
                mostrar = ruta
                try:
                    base = os.path.dirname(os.path.abspath(sys.executable))
                    if os.path.normcase(ruta).startswith(os.path.normcase(base) + os.sep):
                        mostrar = os.path.relpath(ruta, base)
                except Exception:
                    pass
                salida.append(f"{mostrar}  [{_dmt_version_archivo(ruta) or '?'}]")
        return sorted(salida)
    except Exception as e:
        return [f"(no se pudo listar DLLs: {e})"]


def _dmt_registrar_dlls(etiqueta):
    """Escribe en el log las DLL sensibles cargadas (solo si cambiaron desde la última vez).
    Solo con DMT_DIAG=1: el conflicto de DLL ya está resuelto y en uso normal ensucia la terminal."""
    global _DMT_ULTIMO_INVENTARIO
    if not _DMT_DIAG:
        return
    lista = _dmt_dlls_cargadas()
    if not lista or lista == _DMT_ULTIMO_INVENTARIO:
        return
    _DMT_ULTIMO_INVENTARIO = lista
    print(f"[DLLs] {etiqueta}:")
    for linea in lista:
        print(f"   {linea}")
    try:
        sys.stdout.flush()
    except Exception:
        pass


def _dmt_flujo_sin_salida(flujo):
    if flujo is None:
        return True
    nombre = str(getattr(flujo, "name", "")).lower()
    return nombre in ("nul", "nul:", os.devnull.lower())


def _dmt_activar_faulthandler(flujo=None):
    """Si el proceso se cae por un error nativo (DLL), deja la pila de Python en el log."""
    try:
        import faulthandler
        destino = flujo if flujo is not None else sys.stderr
        if destino is not None and not _dmt_flujo_sin_salida(destino):
            faulthandler.enable(file=destino, all_threads=True)
    except Exception:
        pass


def _dmt_preparar_stdio_hijo():
    """
    Proceso hijo del motor OCR: en builds sin consola su salida (y cualquier caída
    nativa) va a %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\logs\\motor_ocr.log.
    Se ejecuta al importar el script, ANTES de que multiprocessing arranque el hijo.
    """
    es_hijo = ("--multiprocessing-fork" in sys.argv) or (__name__ == "__parents_main__")
    if not es_hijo:
        return
    _dmt_usar_certificados_del_sistema()
    if not (_dmt_flujo_sin_salida(sys.stdout) or _dmt_flujo_sin_salida(sys.stderr)):
        _dmt_activar_faulthandler()       # desarrollo: hay consola
        return
    try:
        carpeta = os.path.join(_dmt_base_dir(), "logs")
        os.makedirs(carpeta, exist_ok=True)
        ruta = os.path.join(carpeta, "motor_ocr.log")
        modo = "a" if os.path.exists(ruta) and os.path.getsize(ruta) < 2 * 1024 * 1024 else "w"
        flujo = open(ruta, modo, encoding="utf-8", errors="replace", buffering=1)
    except Exception:
        flujo = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = flujo
    sys.stderr = flujo
    _dmt_activar_faulthandler(flujo)
    print(f"\n===== Motor OCR  {time.strftime('%Y-%m-%d %H:%M:%S')}  pid={os.getpid()} =====")


def _dmt_preparar_stdio_app():
    """
    Builds sin consola: PyInstaller (--windowed) deja sys.stdout/stderr en None y
    Nuitka (--windows-console-mode=disable) los manda a NUL. Algunas librerías
    (barras de progreso de descargas, logs de Paddle...) fallan con None, y sin
    salida no hay forma de diagnosticar. Aquí se mandan a
    %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\logs\\ultima_sesion.log (se guardan solo
    las dos últimas sesiones).
    """
    def _sin_salida(flujo):
        if flujo is None:
            return True
        nombre = str(getattr(flujo, "name", "")).lower()
        return nombre in ("nul", "nul:", os.devnull.lower())

    if not (_sin_salida(sys.stdout) or _sin_salida(sys.stderr)):
        return
    try:
        carpeta = os.path.join(_dmt_base_dir(), "logs")
        os.makedirs(carpeta, exist_ok=True)
        actual = os.path.join(carpeta, "ultima_sesion.log")
        if os.path.exists(actual):
            try:
                os.replace(actual, os.path.join(carpeta, "sesion_anterior.log"))
            except OSError:
                pass
        flujo = open(actual, "w", encoding="utf-8", errors="replace", buffering=1)
    except Exception:
        flujo = open(os.devnull, "w", encoding="utf-8")
    if _sin_salida(sys.stdout):
        sys.stdout = flujo
    if _sin_salida(sys.stderr):
        sys.stderr = flujo
    _dmt_activar_faulthandler(flujo)
