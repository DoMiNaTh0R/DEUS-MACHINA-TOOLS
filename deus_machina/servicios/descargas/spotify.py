# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Spotify con spotDL."""
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse

from deus_machina.nucleo.procesos import _cmd_modulo_python, _correr_cancelable, _env_subproceso_utf8, _startup_info_modulo
from deus_machina.nucleo.rutas import _is_frozen_build


_SPOTDL_LOCK = threading.Lock()


def es_url_spotify(url):
    """True si la URL es de open.spotify.com (canción, álbum o playlist)."""
    try:
        url = (url or "").strip()
        # Por el servidor del enlace, no por si el texto lo menciona en cualquier parte
        return urllib.parse.urlparse(url if "://" in url else "https://" + url).netloc.lower() == "open.spotify.com"
    except Exception:
        return False


def normalizar_enlace(texto):
    """El enlace http(s) que escribió el usuario ('youtube.com/…' también vale), o None si no es un enlace."""
    t = (texto or "").strip()
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", t) and re.match(r"^[\w-]+(\.[\w-]+)+(/|\?|$)", t):
        t = "https://" + t
    try:
        p = urllib.parse.urlparse(t)
    except ValueError:
        return None
    return t if p.scheme in ("http", "https") and p.netloc and " " not in t else None


def _spotdl_extraer_json(texto):
    """
    spotDL mezcla líneas de log con el JSON en la misma salida, y esas líneas de
    log también traen '[' (ej. '[download] ...'), así que agarrar el primer '['
    rompe el parseo. Se prueba cada posición candidata hasta que una decodifique.
    """
    texto = (texto or "").strip()
    if not texto:
        return []
    dec = json.JSONDecoder()
    posiciones = [i for i, ch in enumerate(texto) if ch in '[{'][:300]
    for i in posiciones:
        try:
            datos, _ = dec.raw_decode(texto[i:])
        except Exception:
            continue
        if isinstance(datos, list) and datos:
            return datos
        if isinstance(datos, dict):
            posibles = datos.get("songs") or []
            if posibles:
                return posibles
    return []


def _spotdl_listar(url, base_args, debe_parar=None, carpeta_tmp=None, extra=(), on_proceso=None):
    """
    Canciones de un enlace de Spotify con `spotdl save` (no baja audio, solo la
    metadata). Se puede cortar con debe_parar() (lanza _YtDetenido). Sin buscar
    letras (--lyrics sin proveedores): aquí no sirven y buscarlas canción por
    canción era lo que más tardaba el paso "Analizando".
    extra: argumentos adicionales (ej. --preload para traer el enlace de YouTube).
    Devuelve la lista de canciones (dicts); [] si no se pudo.
    """
    args = list(base_args) + list(extra) + ["--lyrics"]
    kw = dict(text=True, encoding="utf-8", errors="ignore",
              startupinfo=_startup_info_modulo(), env=_env_subproceso_utf8())
    cmd = _cmd_modulo_python("spotdl") + ["save", url]

    # spotDL admite "--save-file -" para imprimir el JSON por stdout en vez de
    # escribirlo a disco (más confiable que depender de la ruta del archivo).
    r = _correr_cancelable(cmd + ["--save-file", "-"] + args, debe_parar,
                           timeout=300, on_proceso=on_proceso, **kw)
    canciones = [c for c in _spotdl_extraer_json(r.stdout) if isinstance(c, dict)]
    if canciones or not carpeta_tmp:
        return canciones

    # Respaldo: con archivo, si stdout no sirvió
    save_file = os.path.join(carpeta_tmp, "lista.spotdl")
    r2 = _correr_cancelable(cmd + ["--save-file", save_file] + args, debe_parar,
                            timeout=300, on_proceso=on_proceso, **kw)
    if os.path.exists(save_file):
        try:
            with open(save_file, "r", encoding="utf-8") as f:
                canciones = [c for c in _spotdl_extraer_json(f.read()) if isinstance(c, dict)]
        except Exception as fe:
            print(f"[Spotify] No se pudo leer el archivo de lista: {fe}")
    if not canciones:
        print("[Spotify] 'save' no devolvió canciones.")
        print(f"[Spotify]   stdout: {(r2.stdout or '')[:300]}")
        print(f"[Spotify]   stderr: {(r2.stderr or '')[:300]}")
    return canciones


def asegurar_spotdl_disponible(status_cb=None):
    """
    Verifica que el paquete 'spotdl' esté disponible (es un paquete de
    Python normal, se instala con pip). Si no está, intenta instalarlo una
    vez. No crítico: si falla, se avisa y ese task en particular termina en
    error, sin afectar al resto de la app.
    Devuelve True si spotdl quedó disponible, False si no.
    """
    def _avisar(msg):
        if status_cb:
            try: status_cb(msg)
            except Exception: pass

    with _SPOTDL_LOCK:
        if _is_frozen_build():
            # Compilado: spotDL tiene que venir DENTRO del build (no se puede
            # instalar con pip en un .exe). Se revisa sin lanzar procesos.
            try:
                import importlib.util as _ilu
                if _ilu.find_spec("spotdl") is not None:
                    return True
            except Exception:
                pass
            print("[spotDL setup] spotDL no está incluido en esta compilación.")
            _avisar("spotDL no está incluido en esta compilación.")
            return False

        try:
            r = subprocess.run(
                _cmd_modulo_python("spotdl") + ["--version"],
                capture_output=True, text=True, timeout=20,
                startupinfo=_startup_info_modulo(), env=_env_subproceso_utf8()
            )
            if r.returncode == 0:
                return True
        except Exception:
            pass

        try:
            _avisar("Instalando spotDL (una sola vez)...")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "spotdl"],
                capture_output=True, text=True, timeout=180,
                startupinfo=_startup_info_modulo()
            )
            if r.returncode != 0:
                print(f"[spotDL setup] No se pudo instalar: {r.stderr.strip()[:300]}")
                _avisar("No se pudo instalar spotDL.")
                return False
            _avisar("spotDL listo.")
            return True
        except Exception as e:
            print(f"[spotDL setup] Excepción instalando: {e}")
            _avisar("No se pudo instalar spotDL.")
            return False
