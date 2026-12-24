# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Dónde está cada cosa: recursos empaquetados y carpeta de datos del usuario."""
import os
import sys
import time


def raiz_fuente():
    """Raíz del proyecto cuando se ejecuta desde el código (donde están imgtype y tools)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def carpeta_app():
    """Carpeta del programa: la del .exe compilado o la raíz del proyecto en desarrollo."""
    if _is_frozen_build():
        return os.path.dirname(sys.executable)
    return raiz_fuente()


def _is_frozen_build():
    """
    True si el programa corre "compilado", ya sea con PyInstaller/cx_Freeze
    (ponen sys.frozen=True) o con Nuitka (que NO usa sys.frozen y en cambio
    expone el atributo de módulo __compiled__). Usar esta función en vez de
    'getattr(sys, "frozen", False)' a secas para que la detección de rutas
    funcione igual compilando con PyInstaller o con Nuitka.
    """
    return bool(getattr(sys, 'frozen', False)) or ('__compiled__' in globals())


# ------------------------------------------------------------------------------
# ------------------------------------------------------------------------------
# ------------------------------------------------------------------------------
# ------------------------------------------------------------------------------
def resource_path(relative_path):
    """
    Ruta absoluta de un recurso empaquetado (p. ej. 'imgtype/logo.png').
    Funciona igual en:
      · .py            -> carpeta del script
      · PyInstaller    -> sys._MEIPASS (en onedir es la carpeta _internal)
      · Nuitka         -> carpeta del .exe (__file__ apunta ahí en standalone)
    Nunca depende del directorio de trabajo: un acceso directo con otro
    "Iniciar en" ya no rompe logos, íconos ni fuentes. Se usa la primera
    base donde el recurso exista.
    """
    bases = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bases.append(meipass)
    try:
        bases.append(raiz_fuente())
    except NameError:
        pass
    if getattr(sys, "frozen", False) or ("__compiled__" in globals()):
        bases.append(os.path.dirname(os.path.abspath(sys.executable)))
    bases.append(os.path.abspath("."))

    for base in bases:
        candidato = os.path.join(base, relative_path)
        if os.path.exists(candidato):
            return candidato
    return os.path.join(bases[0], relative_path)


def _dmt_localappdata():
    return os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")


def _dmt_base_dir():
    """
    Carpeta persistente y escribible de la app (config, logs, yt_dlp_live,
    rembg_models, tools\\deno...): %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools.
    Hasta la v3.0 era %LOCALAPPDATA%\\DeusMachinaTools (ver _dmt_migrar_datos_viejos).
    """
    _base = os.path.join(_dmt_localappdata(), "DEUS MACHINA", "DeusMachinaTools")
    try:
        os.makedirs(_base, exist_ok=True)
    except Exception:
        pass
    return _base


def _dmt_fusionar_carpeta(origen, destino):
    """
    Mueve el contenido de 'origen' a 'destino' sin pisar nada. Devuelve
    (en_uso, repetidos): lo que no se pudo mover porque estaba en uso, y lo que
    no se movió porque el destino ya tenía un elemento con ese nombre.
    """
    en_uso = repetidos = 0
    os.makedirs(destino, exist_ok=True)
    for entrada in list(os.scandir(origen)):
        nuevo = os.path.join(destino, entrada.name)
        if not os.path.lexists(nuevo):
            try:
                os.rename(entrada.path, nuevo)        # misma unidad: instantáneo
            except OSError:
                en_uso += 1
        elif entrada.is_dir(follow_symlinks=False) and os.path.isdir(nuevo):
            u, r = _dmt_fusionar_carpeta(entrada.path, nuevo)
            en_uso, repetidos = en_uso + u, repetidos + r
            if u == r == 0:
                try:
                    os.rmdir(entrada.path)
                except OSError:
                    en_uso += 1
        else:
            repetidos += 1
    return en_uso, repetidos


def _dmt_migrar_datos_viejos():
    """
    Desde la v3.1 los datos van en %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools.
    Si existe la carpeta de antes (%LOCALAPPDATA%\\DeusMachinaTools), se mueve
    entera la primera vez (un solo rename). Si ya existían las dos (se volvió a
    abrir una versión vieja), se fusionan sin pisar lo de la carpeta nueva, y
    lo repetido de la vieja se guarda en "_carpeta_vieja_<fecha>" dentro de la
    nueva (no se borra nada). Lo que estaba en uso se reintenta al siguiente
    arranque. Lo que ya haya en "DEUS MACHINA" (otras apps) no se toca.
    Cuando ya no hay carpeta vieja, cuesta una sola comprobación.
    Corre antes de abrir el log de la sesión: devuelve el mensaje para escribirlo
    después (o None si no había nada que mover).
    """
    vieja = os.path.join(_dmt_localappdata(), "DeusMachinaTools")
    if not os.path.isdir(vieja):
        return None
    padre = os.path.join(_dmt_localappdata(), "DEUS MACHINA")
    nueva = os.path.join(padre, "DeusMachinaTools")
    try:
        os.makedirs(padre, exist_ok=True)
        if not os.path.lexists(nueva):
            try:
                os.rename(vieja, nueva)
                return f"[Datos] Carpeta movida a {nueva}"
            except OSError:
                pass        # algo en uso: se mueve elemento por elemento
        en_uso, repetidos = _dmt_fusionar_carpeta(vieja, nueva)
        if en_uso:
            return f"[Datos] {en_uso} elementos de {vieja} siguen en uso; se reintenta en el próximo arranque"
        if repetidos:
            restos = os.path.join(nueva, "_carpeta_vieja_" + time.strftime("%Y%m%d_%H%M%S"))
            os.rename(vieja, restos)
            return f"[Datos] Lo repetido de la carpeta vieja quedó en {restos}"
        os.rmdir(vieja)
        return f"[Datos] Carpeta vieja fusionada en {nueva}"
    except Exception as e:
        return f"[Datos] No se pudo mover la carpeta de datos vieja: {e}"


def _dir_escribible(carpeta):
    try:
        os.makedirs(carpeta, exist_ok=True)
        prueba = os.path.join(carpeta, f".dmt_prueba_{os.getpid()}")
        with open(prueba, "w") as fh:
            fh.write("ok")
        os.remove(prueba)
        return True
    except OSError:
        return False
