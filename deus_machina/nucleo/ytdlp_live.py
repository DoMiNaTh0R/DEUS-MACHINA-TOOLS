# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Copia actualizada de yt-dlp en la carpeta de datos (persiste entre sesiones en el .exe)."""
import os
import re
import sys

from deus_machina.nucleo.rutas import _dmt_base_dir, _is_frozen_build


class _DMTBuscadorYtDlpLive:
    """
    Da prioridad a la copia actualizada de yt-dlp / yt-dlp-ejs que el
    actualizador deja en %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\yt_dlp_live.
    Con Nuitka los módulos compilados se resuelven ANTES que sys.path, así que
    sin este buscador la actualización "se instalaba" pero se seguía usando la
    versión compilada. Con PyInstaller no estorba (resuelve igual).
    """
    PAQUETES = ("yt_dlp", "yt_dlp_ejs")

    def __init__(self, carpeta):
        self.carpeta = carpeta
        self.activo = True

    def _usa_copia_live(self, raiz):
        return os.path.isfile(os.path.join(self.carpeta, raiz, "__init__.py"))

    def find_spec(self, fullname, path=None, target=None):
        if not self.activo:
            return None
        raiz = fullname.partition(".")[0]
        if raiz not in self.PAQUETES or not self._usa_copia_live(raiz):
            return None
        from importlib.machinery import PathFinder
        if fullname == raiz:
            return PathFinder.find_spec(fullname, [self.carpeta])
        padre = sys.modules.get(raiz)
        archivo_padre = os.path.normcase(os.path.abspath(getattr(padre, "__file__", "") or ""))
        if padre is not None and archivo_padre.startswith(os.path.normcase(os.path.abspath(self.carpeta))):
            return PathFinder.find_spec(fullname, path)
        return None


_YTDLP_LIVE_FINDER = None


def _ytdlp_live_dir():
    """Copia actualizada de yt-dlp / yt-dlp-ejs (escribible aunque el .exe esté en Archivos de programa)."""
    return os.path.join(_dmt_base_dir(), "yt_dlp_live")


def _numeros(version):
    """'2026.12.12' -> (2026, 12, 12), para comparar; (0,) si no se entiende."""
    try:
        return tuple(int(x) for x in str(version).strip().split(".")[:4])
    except ValueError:
        return (0,)


def version_live(carpeta):
    """La versión de la copia que bajó el actualizador (sin importarla), o None."""
    try:
        with open(os.path.join(carpeta, "yt_dlp", "version.py"), encoding="utf-8") as f:
            m = re.search(r"__version__\s*=\s*['\"]([\d.]+)", f.read())
        return m.group(1) if m else None
    except OSError:
        return None


def version_incluida():
    """La versión que trae la app (o el entorno), o None. Se llama antes de poner la copia al frente de sys.path."""
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("yt-dlp")
    except PackageNotFoundError:
        return None


def conviene_live(carpeta):
    """
    Si toca usar la copia bajada: solo en el .exe y solo si es más nueva que la incluida. Desde el código manda la del
    entorno (la que actualiza pip): con la copia vieja al frente, el aviso de "hay una versión nueva" volvía cada vez.
    """
    if not _is_frozen_build():
        return False
    bajada, incluida = version_live(carpeta), version_incluida()
    return bajada is not None and (incluida is None or _numeros(bajada) > _numeros(incluida))


def _instalar_buscador_ytdlp_live(carpeta):
    """Registra (una sola vez) el buscador prioritario de yt-dlp en builds compilados."""
    global _YTDLP_LIVE_FINDER
    if not _is_frozen_build() or _YTDLP_LIVE_FINDER is not None:
        return
    try:
        _YTDLP_LIVE_FINDER = _DMTBuscadorYtDlpLive(carpeta)
        sys.meta_path.insert(0, _YTDLP_LIVE_FINDER)
    except Exception as e:
        print(f"[YT-DLP SETUP] No se pudo registrar el buscador de actualizaciones: {e}")


def _ytdlp_deshacer_parches_urllib3():
    """
    Al importarse, yt-dlp envuelve urllib3.util.url._PERCENT_RE. Si yt-dlp se
    vuelve a importar en la misma sesión (actualización en caliente), lo envuelve
    DOS veces y todas las descargas fallan con:
      "'Urllib3PercentREOverride' object has no attribute 'sub'"
    Se quita cualquier envoltura previa antes de recargar yt-dlp.
    """
    try:
        import urllib3.util.url as _u
    except Exception:
        return
    for nombre in ("_PERCENT_RE", "PERCENT_RE"):
        obj = getattr(_u, nombre, None)
        original = obj
        while (obj is not None and type(obj).__name__ == "Urllib3PercentREOverride"
               and "re" in getattr(obj, "__dict__", {})):
            obj = obj.__dict__["re"]
        if obj is not original:
            setattr(_u, nombre, obj)


def _ytdlp_purgar_modulos():
    """Saca yt-dlp de sys.modules para volver a importarlo (sin dejar parches duplicados)."""
    for k in [k for k in list(sys.modules) if k.split(".")[0] in _DMTBuscadorYtDlpLive.PAQUETES]:
        sys.modules.pop(k, None)
    _ytdlp_deshacer_parches_urllib3()


def _desactivar_ytdlp_live():
    """Si la copia actualizada está rota, se vuelve a la versión incluida en el build."""
    if _YTDLP_LIVE_FINDER is not None:
        _YTDLP_LIVE_FINDER.activo = False
    _ytdlp_purgar_modulos()
