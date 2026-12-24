# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Procesos externos: sin ventanas negras, cancelables, y el .exe relanzado para correr spotDL."""
import ctypes
import os
import subprocess
import sys
import time

from deus_machina.nucleo.red import _dmt_usar_certificados_del_sistema
from deus_machina.nucleo.sin_ventana import _dmt_subprocesos_sin_ventana, evitar_consolas
from deus_machina.nucleo.rutas import _is_frozen_build, raiz_fuente
from deus_machina.servicios.descargas.cola import _YtDetenido


# ------------------------------------------------------------------------------
#  SUBPROCESOS DE MÓDULOS PYTHON (spotDL) QUE FUNCIONAN TAMBIÉN COMPILADO
# ------------------------------------------------------------------------------
# Compilado (PyInstaller o Nuitka), sys.executable es DEUS_MACHINA_TOOLS.exe, así
# que "sys.executable -m spotdl" abriría OTRA instancia de la app. En ese caso el
# propio .exe se relanza con un argumento interno y corre el módulo sin interfaz.
_DMT_ARG_MODULO = "--dmt-run-module"


_DMT_MODULOS_PERMITIDOS = ("spotdl",)


def salir_ya(codigo=0):
    """
    Termina el proceso en el acto, sin esperar hilos ni descargar DLL: con ventanas de Qt creadas,
    os._exit provoca una violación de acceso al descargar sus DLL. Lo que haya que guardar, ya guardado.
    """
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.flush()
        except Exception:
            pass
    if os.name == "nt":
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.TerminateProcess(k32.GetCurrentProcess(), codigo)
    os._exit(codigo)


def _cmd_modulo_python(modulo):
    """
    Equivalente a [python, '-m', modulo], siempre por el lanzador de la app: así el módulo corre igual
    en .py y compilado, con los certificados de Windows (sin ellos, Avast rompe las conexiones HTTPS).
    """
    if _is_frozen_build():
        return [sys.executable, _DMT_ARG_MODULO, modulo]
    return [sys.executable, os.path.join(raiz_fuente(), "Deus_machina_tools.py"), _DMT_ARG_MODULO, modulo]


def _env_subproceso_utf8():
    """Entorno para subprocesos Python: salida en UTF-8 (títulos con acentos)."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _dmt_stdio_para_subproceso():
    """
    En builds sin consola, sys.stdout/stderr pueden ser None (o apuntar a NUL)
    aunque el proceso padre haya conectado tuberías. Se reconectan a los handles
    reales para que el padre pueda leer el avance.
    """
    if os.name != "nt":
        return
    try:
        import msvcrt
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        k32.GetFileType.argtypes = [ctypes.c_void_p]
        invalido = ctypes.c_void_p(-1).value
    except Exception:
        return
    for nombre, std_id in (("stdout", -11), ("stderr", -12)):
        try:
            h = k32.GetStdHandle(std_id)
            if not h or h == invalido or k32.GetFileType(h) == 0:
                raise OSError("sin handle")
            fd = msvcrt.open_osfhandle(h, os.O_WRONLY)
            flujo = open(fd, "w", encoding="utf-8", errors="replace", buffering=1, closefd=False)
            setattr(sys, nombre, flujo)
        except Exception:
            if getattr(sys, nombre, None) is None:
                setattr(sys, nombre, open(os.devnull, "w", encoding="utf-8"))


def _dmt_despachar_modulo_si_corresponde():
    """
    Si el .exe se lanzó como 'DEUS_MACHINA_TOOLS.exe --dmt-run-module <mod> ...',
    ejecuta ese módulo SIN crear ninguna ventana y termina el proceso.
    """
    if len(sys.argv) < 3 or sys.argv[1] != _DMT_ARG_MODULO:
        return
    modulo = sys.argv[2]
    if modulo not in _DMT_MODULOS_PERMITIDOS:
        os._exit(2)
    _dmt_stdio_para_subproceso()
    _dmt_subprocesos_sin_ventana()      # FFmpeg de spotDL sin ventanas negras que parpadean
    _dmt_usar_certificados_del_sistema()
    sys.argv = [modulo] + sys.argv[3:]
    codigo = 0
    try:
        if modulo == "spotdl":
            # Import directo (runpy no sirve con módulos compilados por Nuitka)
            from spotdl.console import console_entry_point
            console_entry_point()
    except SystemExit as e:
        if isinstance(e.code, int):
            codigo = e.code
        elif e.code is None:
            codigo = 0
        else:
            print(e.code)
            codigo = 1
    except BaseException:
        import traceback as _tb
        _tb.print_exc()
        codigo = 1
    finally:
        for flujo in (sys.stdout, sys.stderr):
            try:
                flujo.flush()
            except Exception:
                pass
    os._exit(codigo)


def _startup_info_modulo():
    """Igual que App.get_startup_info(), pero para funciones a nivel de módulo (sin self)."""
    if os.name == 'nt':
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return si
    return None


def _proc_matar_arbol(proc):
    """
    Mata un proceso Y sus hijos (spotDL lanza FFmpeg; con kill() solo, esa
    conversión seguía corriendo sola después de cancelar).
    """
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        pass
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def _correr_cancelable(cmd, debe_parar=None, timeout=None, on_proceso=None, **kwargs):
    """
    Como subprocess.run(cmd, capture_output=True, ...) pero se puede cortar: si
    debe_parar() se vuelve True, mata el proceso (y sus hijos) y lanza
    _YtDetenido; si pasa 'timeout', lanza subprocess.TimeoutExpired.
    on_proceso(proc) recibe el proceso al arrancar y None al terminar.
    """
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    if on_proceso:
        on_proceso(proc)
    inicio = time.time()
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                parar = bool(debe_parar and debe_parar())
                vencido = bool(timeout and time.time() - inicio > timeout)
                if not (parar or vencido):
                    continue
                _proc_matar_arbol(proc)
                try:
                    proc.communicate(timeout=5)
                except Exception:
                    pass
                if parar:
                    raise _YtDetenido("Detenido por usuario")
                raise subprocess.TimeoutExpired(cmd, timeout)
    finally:
        if on_proceso:
            on_proceso(None)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


# App compilada (sin consola) y sus procesos hijos: ningún programa de consola abre ventana
# (ver sin_ventana.py). El lanzador ya lo pidió; esto lo asegura si se llega aquí por otro camino.
evitar_consolas()
