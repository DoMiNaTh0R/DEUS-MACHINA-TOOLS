# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Temporales: una carpeta por sesión dentro de %TEMP%\\DeusMachinaTools."""
import ctypes
import os
import re
import shutil
import tempfile
import time


# ------------------------------------------------------------------------------
#   TEMPORALES: una carpeta por sesión dentro de %TEMP%\DeusMachinaTools
# ------------------------------------------------------------------------------
#   Todo lo temporal de la app (y de sus librerías y procesos hijos: yt-dlp,
#   FFmpeg, Ghostscript, spotDL, motor OCR...) va a %TEMP%\DeusMachinaTools\
#   sesion_<pid>. Al cerrar la app se borra, y al arrancar se borran las
#   sesiones que quedaron de cierres forzados o cuelgues. Así nada se acumula.
_DMT_TEMP_BASE_SISTEMA = tempfile.gettempdir()


_DMT_TEMP_SESION = None


_DMT_TEMP_CANDADO = None


# Restos sueltos que dejaban versiones anteriores directamente en %TEMP%
_DMT_PATRON_RESTOS_VIEJOS = re.compile(
    r"^(yt_trans_[0-9a-f]{10}.*|trans_prep_[0-9a-f]{8}\.wav|temp_live_[0-9a-f]{6}\.wav|dmt_img_.*\.png)$")


def _dmt_pid_vivo(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            try:
                codigo = ctypes.c_ulong()
                ok = k32.GetExitCodeProcess(h, ctypes.byref(codigo))
                return bool(ok) and codigo.value == 259   # STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return True     # ante la duda, no se borra
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _dmt_limpiar_temporales_viejos(base):
    """Borra sesiones de ejecuciones que ya no existen y restos sueltos de versiones anteriores."""
    try:
        for nombre in os.listdir(base):
            ruta = os.path.join(base, nombre)
            m = re.match(r"^sesion_(\d+)$", nombre)
            if not m or not os.path.isdir(ruta):
                continue
            if _dmt_pid_vivo(m.group(1)):
                continue
            candado = os.path.join(ruta, ".en_uso")
            try:
                if os.path.exists(candado):
                    os.remove(candado)       # en Windows falla si la sesión sigue abierta
            except OSError:
                continue
            shutil.rmtree(ruta, ignore_errors=True)
    except Exception as e:
        print(f"[Temporales] Limpieza de sesiones: {e}")

    ahora = time.time()
    try:
        for nombre in os.listdir(_DMT_TEMP_BASE_SISTEMA):
            if not _DMT_PATRON_RESTOS_VIEJOS.match(nombre):
                continue
            ruta = os.path.join(_DMT_TEMP_BASE_SISTEMA, nombre)
            try:
                if os.path.isfile(ruta) and ahora - os.path.getmtime(ruta) > 3600:
                    os.remove(ruta)
            except OSError:
                pass
    except Exception as e:
        print(f"[Temporales] Limpieza de restos antiguos: {e}")


def _dmt_iniciar_temporales():
    """Crea la carpeta temporal de esta sesión y la usa para todo el proceso (y sus hijos)."""
    global _DMT_TEMP_SESION, _DMT_TEMP_CANDADO
    if _DMT_TEMP_SESION:
        return _DMT_TEMP_SESION
    try:
        base = os.path.join(_DMT_TEMP_BASE_SISTEMA, "DeusMachinaTools")
        os.makedirs(base, exist_ok=True)
        _dmt_limpiar_temporales_viejos(base)
        sesion = os.path.join(base, f"sesion_{os.getpid()}")
        os.makedirs(sesion, exist_ok=True)
        _DMT_TEMP_CANDADO = open(os.path.join(sesion, ".en_uso"), "w")
        for var in ("TMP", "TEMP", "TMPDIR"):
            os.environ[var] = sesion
        tempfile.tempdir = sesion
        _DMT_TEMP_SESION = sesion
    except Exception as e:
        print(f"[Temporales] Se usará la carpeta temporal del sistema: {e}")
    return _DMT_TEMP_SESION


def _dmt_carpeta_actual_segura():
    """
    Si la app arrancó con la carpeta actual en Windows (p. ej. C:\\Windows\\system32, al abrirla como
    administrador o desde algunos accesos directos) o en una carpeta donde no se puede escribir, se pasa a la
    carpeta temporal de la sesión. Hay librerías (yt-dlp, Whisper, PaddleOCR, spotDL) que dejan archivos en la
    carpeta actual y ahí fallaban con "Permission denied". Devuelve la carpeta nueva o None si no hizo falta.
    """
    try:
        actual = os.getcwd()
    except OSError:
        actual = ""
    sistema = os.environ.get("SystemRoot") or os.environ.get("windir") or ""
    en_sistema = False
    if actual and sistema:
        a, s = os.path.normcase(os.path.abspath(actual)), os.path.normcase(os.path.abspath(sistema))
        en_sistema = a == s or a.startswith(s.rstrip("\\/") + os.sep)
    if actual and not en_sistema and _dmt_se_puede_escribir(actual):
        return None
    destino = _DMT_TEMP_SESION or _DMT_TEMP_BASE_SISTEMA
    try:
        os.chdir(destino)
    except OSError as e:
        print(f"[Temporales] No se pudo cambiar la carpeta de trabajo: {e}")
        return None
    print(f"[Temporales] La app abrió en «{actual}»: se trabaja en {destino}.")
    return destino


def _dmt_se_puede_escribir(carpeta):
    """Prueba real (crear y borrar un archivo): en Windows os.access no mira los permisos de la carpeta."""
    try:
        fd, ruta = tempfile.mkstemp(prefix=".dmt_prueba_", dir=carpeta)
        os.close(fd)
        os.remove(ruta)
        return True
    except OSError:
        return False


def _dmt_borrar_temporales_sesion():
    """Al cerrar la app: borra la carpeta temporal de esta sesión."""
    global _DMT_TEMP_CANDADO
    try:
        if _DMT_TEMP_CANDADO is not None:
            _DMT_TEMP_CANDADO.close()
            _DMT_TEMP_CANDADO = None
    except Exception:
        pass
    if _DMT_TEMP_SESION and os.path.isdir(_DMT_TEMP_SESION):
        try:
            # Windows no borra la carpeta en la que se está trabajando (_dmt_carpeta_actual_segura)
            if os.path.normcase(os.getcwd()).startswith(os.path.normcase(_DMT_TEMP_SESION)):
                os.chdir(_DMT_TEMP_BASE_SISTEMA)
        except OSError:
            pass
        shutil.rmtree(_DMT_TEMP_SESION, ignore_errors=True)
