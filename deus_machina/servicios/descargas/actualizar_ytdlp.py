# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Actualizador de yt-dlp. Desde el código: pip. Compilado: baja el wheel de PyPI, comprueba su SHA-256
contra el que publica PyPI, lo extrae en la carpeta de datos y la copia nueva queda al frente de sys.path.
"""
import glob
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

from deus_machina.nucleo.rutas import _is_frozen_build
from deus_machina.nucleo.ytdlp_live import _instalar_buscador_ytdlp_live, _ytdlp_live_dir, _ytdlp_purgar_modulos

VERDE, NARANJA, GRIS, ROJO, AMARILLO = "#2ecc71", "#f39c12", "#888888", "#e74c3c", "#f1c40f"
PYPI_YTDLP = "https://pypi.org/pypi/yt-dlp/json"
PYPI_EJS = "https://pypi.org/pypi/yt-dlp-ejs/json"


def _normalizar(v):
    """'2025.01.15' y '2025.1.15' al mismo valor comparable."""
    try:
        return tuple(int(x) for x in str(v).strip().split("."))
    except Exception:
        return (0,)


def version_local():
    try:
        modulo = importlib.import_module("yt_dlp")
    except Exception:
        return None
    try:
        return modulo.version.__version__
    except Exception:
        return getattr(modulo, "__version__", None)


def _bajar_verificado(info, destino, nombre):
    """
    Baja un wheel de PyPI y comprueba su SHA-256. Si no coincide (descarga dañada o alterada) se borra
    y NO se instala: la versión que ya funcionaba queda intacta.
    """
    esperado = str((info.get("digests") or {}).get("sha256") or "").lower()
    if not esperado:
        raise Exception(f"PyPI no publicó la firma de {nombre}; no se instaló.")
    urllib.request.urlretrieve(info["url"], destino)
    h = hashlib.sha256()
    with open(destino, "rb") as fh:
        for bloque in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloque)
    if h.hexdigest().lower() != esperado:
        try:
            os.remove(destino)
        except OSError:
            pass
        print(f"[yt-updater] SHA-256 de {nombre} no coincide: {h.hexdigest()} != {esperado}")
        raise Exception(f"Firma SHA-256 de {nombre} no coincide; no se instaló.")


def _wheel_universal(pypi, version):
    return next((r for r in pypi["releases"].get(version, [])
                 if r["packagetype"] == "bdist_wheel" and "none-any" in r["filename"]), None)


class ActualizadorYtdlp:
    """al_estado(texto, color) para la etiqueta; al_ocupado(bool) y al_disponible(bool: hay algo que instalar) para el botón."""

    def __init__(self, al_estado=None, al_ocupado=None, al_disponible=None):
        self.al_estado = al_estado or (lambda *_: None)
        self.al_ocupado = al_ocupado or (lambda *_: None)
        self.al_disponible = al_disponible or (lambda *_: None)
        self.ocupado = False
        self._candado = threading.Lock()

    def verificar(self):
        """Chequeo silencioso de versión al abrir el módulo."""
        actual = version_local()
        try:
            with urllib.request.urlopen(PYPI_YTDLP, timeout=8) as r:
                ultima = json.loads(r.read())["info"]["version"]
            self.al_disponible(actual is None or _normalizar(actual) < _normalizar(ultima))
            if actual is None:
                self.al_estado("yt-dlp no detectado. Pulsa para instalar.", NARANJA)
            elif _normalizar(actual) >= _normalizar(ultima):
                self.al_estado(f"yt-dlp {actual} (última versión)", VERDE)
            else:
                self.al_estado(f"yt-dlp {actual}  →  {ultima} disponible", NARANJA)
        except Exception:
            if actual:
                self.al_estado(f"yt-dlp {actual}  (sin red para verificar updates)", GRIS)
            else:
                self.al_estado("Sin conexión — no se pudo verificar versión", GRIS)

    def actualizar_y_esperar(self):
        """Lo que usa una descarga que falló por yt-dlp viejo: si otra ya lo actualiza, espera a que termine."""
        if self.ocupado:
            while self.ocupado:
                time.sleep(0.5)
        else:
            self.actualizar(False)

    def actualizar(self, forzar=False):
        """Llamar en un hilo. forzar=False: si ya es la última versión, no reinstala."""
        with self._candado:
            if self.ocupado:
                return
            self.ocupado = True
        self.al_ocupado(True)
        try:
            self.al_estado("Consultando PyPI...", GRIS)
            with urllib.request.urlopen(PYPI_YTDLP, timeout=10) as r:
                pypi = json.loads(r.read())
            ultima = pypi["info"]["version"]
            actual = version_local()
            self.al_disponible(actual is None or _normalizar(actual) < _normalizar(ultima))     # si la instalación falla, así queda
            if actual and _normalizar(actual) >= _normalizar(ultima) and not forzar:
                self.al_estado(f"yt-dlp {actual} ya es la versión más reciente.", VERDE)
                return
            if _is_frozen_build():
                self._desde_wheel(pypi, ultima)
            else:
                self._desde_pip(ultima)
        except Exception as e:
            self.al_estado(str(e)[:65], ROJO)
            print(f"[yt-updater] Error: {e}")
        finally:
            self.ocupado = False
            self.al_ocupado(False)

    def _recargar(self, ultima, sesion, reiniciar):
        """Para que la sesión actual use la versión nueva."""
        self.al_disponible(False)
        try:
            _ytdlp_purgar_modulos()
            importlib.import_module("yt_dlp")
            self.al_estado(f"yt-dlp {ultima} {sesion}", VERDE)
        except Exception as e:
            self.al_estado(f"yt-dlp {ultima} instalado. {reiniciar}", VERDE)
            print(f"Reload no crítico: {e}")

    def _desde_pip(self, ultima):
        self.al_estado(f"Ejecutando pip install yt-dlp {ultima}...", AMARILLO)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise Exception(r.stderr.strip()[:120] or "pip falló sin mensaje")
        # yt-dlp-ejs resuelve los retos de JS de YouTube. No crítico: sin él, menos robustez frente a YouTube
        try:
            self.al_estado("Actualizando yt-dlp-ejs...", AMARILLO)
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp-ejs"], capture_output=True, text=True, timeout=180)
            if r.returncode != 0:
                print(f"[yt-updater] yt-dlp-ejs no crítico, falló: {r.stderr.strip()[:200]}")
        except Exception as e:
            print(f"[yt-updater] yt-dlp-ejs no crítico, excepción: {e}")
        self._recargar(ultima, "activo ahora mismo.", "Reinicia para activar.")

    def _desde_wheel(self, pypi, ultima):
        wheel = _wheel_universal(pypi, ultima)
        if not wheel:
            raise Exception("No se encontró wheel universal en PyPI para esta versión.")
        # En la carpeta de datos: la escritura funciona desde el .exe sin permisos de administrador
        carpeta = _ytdlp_live_dir()
        os.makedirs(carpeta, exist_ok=True)
        tmp = os.path.join(carpeta, "_yt_dlp_new.whl")
        # Se comprueba la firma ANTES de tocar la versión instalada: si falla, la anterior sigue intacta
        self.al_estado(f"Descargando yt-dlp {ultima}...", AMARILLO)
        _bajar_verificado(wheel, tmp, "yt-dlp")

        self.al_estado("Limpiando metadatos anteriores...", GRIS)
        for resto in (glob.glob(os.path.join(carpeta, "yt_dlp-*.data")) + glob.glob(os.path.join(carpeta, "yt_dlp-*.dist-info"))):
            try:
                if os.path.isdir(resto):
                    shutil.rmtree(resto, ignore_errors=True)
                elif os.path.isfile(resto):
                    os.remove(resto)
            except OSError as e:
                print(f"[yt-updater] No se pudo eliminar '{os.path.basename(resto)}': {e}")

        self.al_estado("Firma verificada. Extrayendo paquete...", AMARILLO)
        viejo = os.path.join(carpeta, "yt_dlp")
        if os.path.isdir(viejo):
            shutil.rmtree(viejo, ignore_errors=True)
        with zipfile.ZipFile(tmp, "r") as z:
            z.extractall(carpeta)
        os.remove(tmp)

        # yt-dlp-ejs: el mismo mecanismo y la misma verificación. No crítico
        try:
            self.al_estado("Buscando yt-dlp-ejs...", GRIS)
            with urllib.request.urlopen(PYPI_EJS, timeout=10) as r:
                pypi_ejs = json.loads(r.read())
            version = pypi_ejs["info"]["version"]
            wheel_ejs = _wheel_universal(pypi_ejs, version)
            if wheel_ejs:
                self.al_estado(f"Descargando yt-dlp-ejs {version}...", AMARILLO)
                tmp_ejs = os.path.join(carpeta, "_yt_dlp_ejs_new.whl")
                _bajar_verificado(wheel_ejs, tmp_ejs, "yt-dlp-ejs")
                with zipfile.ZipFile(tmp_ejs, "r") as z:
                    z.extractall(carpeta)
                os.remove(tmp_ejs)
                print(f"[yt-updater] yt-dlp-ejs {version} instalado en {carpeta}")
            else:
                print("[yt-updater] yt-dlp-ejs: no se encontró wheel universal, se omite (no crítico).")
        except Exception as e:
            print(f"[yt-updater] yt-dlp-ejs no crítico, excepción: {e}")

        _instalar_buscador_ytdlp_live(carpeta)          # por si al abrir la app se usaba la incluida
        if carpeta not in sys.path:
            sys.path.insert(0, carpeta)
        self._recargar(ultima, "activo en esta sesión.", "Reinicia la app.")
