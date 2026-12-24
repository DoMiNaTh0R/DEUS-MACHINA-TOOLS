# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Deno (lo necesita yt-dlp para los retos de YouTube): se ubica, se baja y se mantiene al día."""
import os
import re
import shutil
import subprocess
import sys
import threading

from deus_machina.nucleo.actualizador import _dmt_github_json, _dmt_sha256_archivo, _dmt_sha256_de_digest, _dmt_version_tupla
from deus_machina.nucleo.rutas import _dmt_base_dir, _is_frozen_build, raiz_fuente


def configurar_deno_local():
    """
    Busca un binario de Deno (runtime de JavaScript que yt-dlp necesita para
    resolver los retos de YouTube) en, en este orden:
      1) tools/deno/ junto al ejecutable (por si se empaqueta a mano, igual que ffmpeg)
      2) %LOCALAPPDATA%/DEUS MACHINA/DeusMachinaTools/tools/deno/ (copia auto-descargada en una sesión previa)
      3) el PATH del sistema
    Si aparece en (1) o (2), agrega esa carpeta al PATH. NO descarga nada aquí
    (de eso se encarga asegurar_deno_disponible(), y solo si el módulo de
    descargas realmente lo necesita). Devuelve la ruta al ejecutable si lo
    encontró, o None si todavía no hay ninguno.
    """
    if _is_frozen_build():
        base_path = os.path.dirname(sys.executable)
    else:
        base_path = raiz_fuente()

    exe_name = "deno.exe" if os.name == "nt" else "deno"
    candidatos = [
        os.path.join(base_path, "tools", "deno"),
        os.path.join(_dmt_base_dir(), "tools", "deno"),
    ]

    for carpeta in candidatos:
        ruta = os.path.join(carpeta, exe_name)
        if os.path.isfile(ruta):
            if carpeta not in os.environ.get("PATH", "").split(os.pathsep):
                os.environ["PATH"] = carpeta + os.pathsep + os.environ.get("PATH", "")
            print(f"✅ [DENO SETUP] Encontrado localmente: {ruta}")
            return ruta

    ruta_sistema = shutil.which("deno")
    if ruta_sistema:
        print(f"✅ [DENO SETUP] Usando Deno del sistema: {ruta_sistema}")
        return ruta_sistema

    print("ℹ️ [DENO SETUP] No se encontró Deno todavía (se descarga solo si el módulo de descargas lo necesita).")
    return None


_DENO_DOWNLOAD_LOCK = threading.Lock()


def asegurar_deno_disponible(status_cb=None):
    """
    Se llama justo antes de una descarga que podría necesitar YouTube/Deno.
    Si Deno ya está disponible (PATH) no hace nada. Si no, lo descarga UNA
    sola vez desde el release oficial de GitHub (binario oficial, licencia
    MIT, el mismo que instala el script oficial de Deno) a
    %LOCALAPPDATA%/DEUS MACHINA/DeusMachinaTools/tools/deno/, comprueba su
    SHA-256 y lo agrega al PATH de este proceso. Si falla (sin internet, etc.)
    no rompe nada: yt-dlp sigue funcionando igual que hoy, solo sin el runtime
    de JS. Las versiones nuevas las instala _deno_actualizar_si_hace_falta().
    Devuelve True si Deno quedó disponible, False si no.
    """
    def _avisar(msg):
        if status_cb:
            try: status_cb(msg)
            except Exception: pass

    if shutil.which("deno"):
        return True

    if os.name != "nt":
        # Descarga automática cubierta por ahora solo para Windows.
        return False

    with _DENO_DOWNLOAD_LOCK:
        if shutil.which("deno"):
            return True  # otro hilo ya lo dejó listo mientras esperábamos el lock
        try:
            _avisar("Descargando Deno (una sola vez, ~40 MB)...")
            _deno_instalar(_deno_release_reciente())
            _avisar("Deno listo.")
            return True
        except Exception as e:
            print(f"⚠️ [DENO SETUP] No se pudo descargar Deno automáticamente: {e}")
            _avisar("No se pudo descargar Deno (se continúa sin él).")
            return False


_DENO_ASSET = "deno-x86_64-pc-windows-msvc.zip"


# --- Deno -----------------------------------------------------------------------
def _deno_dir_propio():
    """Copia de Deno que descarga y mantiene la app (la del sistema no se toca)."""
    return os.path.join(_dmt_base_dir(), "tools", "deno")


def _deno_version_de(exe):
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"deno\s+(\d+(?:\.\d+)+)", r.stdout or "")
        return m.group(1) if m else None
    except Exception:
        return None


def _deno_release_reciente():
    """Último Deno estable para Windows x64: {version, url, tamano, sha256}."""
    import urllib.request as _req
    datos = _dmt_github_json("https://api.github.com/repos/denoland/deno/releases/latest")
    activos = {a.get("name"): a for a in datos.get("assets") or []}
    zip_info = activos.get(_DENO_ASSET)
    if not zip_info:
        raise RuntimeError("El release de Deno no trae el zip de Windows")
    sha = _dmt_sha256_de_digest(zip_info.get("digest"))
    if not sha and activos.get(_DENO_ASSET + ".sha256sum"):
        # Releases sin 'digest' de GitHub: Deno publica además un .sha256sum
        url_sum = activos[_DENO_ASSET + ".sha256sum"]["browser_download_url"]
        with _req.urlopen(_req.Request(url_sum, headers={"User-Agent": "DeusMachinaTools"}), timeout=20) as r:
            m = re.search(r"\b([0-9a-fA-F]{64})\b", r.read().decode("utf-8", "replace"))
            sha = m.group(1).lower() if m else ""
    if not sha:
        raise RuntimeError("Deno no publicó la firma SHA-256 del zip; no se instala")
    return {"version": str(datos.get("tag_name") or "").lstrip("vV"),
            "url": zip_info["browser_download_url"],
            "tamano": int(zip_info.get("size") or 0), "sha256": sha}


def _deno_instalar(info):
    """
    Descarga el zip de Deno, comprueba tamaño y SHA-256, prueba el deno.exe
    nuevo y solo entonces reemplaza al anterior (que se conserva si algo falla).
    """
    import urllib.request as _req, zipfile as _zip
    carpeta = _deno_dir_propio()
    os.makedirs(carpeta, exist_ok=True)
    zip_path = os.path.join(carpeta, "_deno_descarga.zip")
    nueva = os.path.join(carpeta, "_deno_nuevo")
    exe = os.path.join(carpeta, "deno.exe")
    viejo = os.path.join(carpeta, "deno_anterior.exe")
    try:
        peticion = _req.Request(info["url"], headers={"User-Agent": "DeusMachinaTools"})
        with _req.urlopen(peticion, timeout=90) as resp, open(zip_path, "wb") as f:
            shutil.copyfileobj(resp, f, 1 << 20)
        if info.get("tamano") and os.path.getsize(zip_path) != info["tamano"]:
            raise RuntimeError("la descarga de Deno quedó incompleta")
        if _dmt_sha256_archivo(zip_path) != info["sha256"]:
            raise RuntimeError("la firma SHA-256 del zip de Deno no coincide")

        shutil.rmtree(nueva, ignore_errors=True)
        with _zip.ZipFile(zip_path, "r") as z:
            z.extract("deno.exe", nueva)
        exe_nuevo = os.path.join(nueva, "deno.exe")
        ver = _deno_version_de(exe_nuevo)
        if not ver:
            raise RuntimeError("el deno.exe descargado no arranca")

        # Un .exe en uso no se puede borrar pero sí renombrar
        if os.path.exists(viejo):
            os.remove(viejo)
        if os.path.exists(exe):
            os.replace(exe, viejo)
        try:
            os.replace(exe_nuevo, exe)
        except OSError:
            if os.path.exists(viejo) and not os.path.exists(exe):
                os.replace(viejo, exe)
            raise
        try:
            os.remove(viejo)
        except OSError:
            pass                            # en uso: se borra la próxima vez

        if carpeta not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = carpeta + os.pathsep + os.environ.get("PATH", "")
        print(f"✅ [DENO SETUP] Deno {ver} instalado en: {exe}")
        return ver
    finally:
        shutil.rmtree(nueva, ignore_errors=True)
        try:
            if os.path.exists(zip_path):
                os.remove(zip_path)
        except OSError:
            pass


def _deno_actualizar_si_hace_falta():
    """
    Pone al día la copia de Deno que descargó la app (como el actualizador de
    yt-dlp, pero solo y en segundo plano). Si no hay copia propia no hace nada:
    se descarga la primera vez que el módulo de descargas la necesite.
    Devuelve {"version", "actualizado"} o None si no hay copia propia.
    """
    carpeta = _deno_dir_propio()
    exe = os.path.join(carpeta, "deno.exe")
    try:
        os.remove(os.path.join(carpeta, "deno_anterior.exe"))
    except OSError:
        pass
    if not os.path.isfile(exe):
        return None
    with _DENO_DOWNLOAD_LOCK:
        local = _deno_version_de(exe)
        info = _deno_release_reciente()
        if local and _dmt_version_tupla(local) >= _dmt_version_tupla(info["version"]):
            return {"version": local, "actualizado": False}
        ver = _deno_instalar(info)
        print(f"[Deno] Actualizado {local or '?'} -> {ver}")
        return {"version": ver, "actualizado": True}
