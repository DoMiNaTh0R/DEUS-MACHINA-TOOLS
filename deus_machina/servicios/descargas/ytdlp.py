# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""yt-dlp: opciones robustas y clase con el orden de códecs elegido."""
import shutil
import tempfile
import threading

from deus_machina.nucleo.carga import yt_dlp


def _yt_opts_robustos():
    """
    Opciones extra para sumar a CUALQUIER yt_dlp.YoutubeDL(...) del módulo de
    descargas: runtime de JS (si Deno está disponible). Si no está
    disponible, devuelve {} y yt-dlp sigue funcionando exactamente igual que
    antes — nunca bloquea nada ni truena la app.

    OJO con impersonation/curl_cffi: NO se fuerza un 'impersonate' aquí a
    propósito. Con curl_cffi solo instalado (sin tocar ydl_opts), cada
    extractor (TikTok, Instagram, etc.) ya pide impersonation por su cuenta
    y yt-dlp elige un target válido y soportado automáticamente — forzar un
    string fijo como "chrome" aquí rompe TODAS las descargas si ese target
    exacto no está entre los que soporta la versión de curl_cffi instalada.
    """
    # Carpeta para lo temporal de yt-dlp. Sin esto usa la carpeta ACTUAL: en videos recién subidos prueba
    # cada formato con un archivo "tmpXXXX.tmp" ahí, y si la app arrancó en C:\Windows\system32 fallaba
    # con "[Errno 13] Permission denied" (sin título y, en modo Video, sin descarga)
    extra = {"paths": {"temp": tempfile.gettempdir()}}
    try:
        if shutil.which("deno"):
            extra["js_runtimes"] = {"deno": {}}
    except Exception:
        pass
    return extra


class _YtDlpDiagLogger:
    """
    Logger para yt-dlp que descarta el ruido del modo verbose (encodings,
    conteo de extractores, handlers de red, etc.) y deja pasar solo los
    warnings/errores reales, con el mismo formato "WARNING:"/"ERROR:" que
    yt-dlp usa por defecto — así no se pierde visibilidad de errores como el
    de TikTok, pero la consola queda limpia.
    """

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        # La carpeta temporal (_yt_opts_robustos) sí se usa para probar formatos: este aviso confunde
        if "--paths is ignored" in str(msg):
            return
        print(f"WARNING: {msg}")

    def error(self, msg):
        print(f"ERROR: {msg}")


def _yt_opts_diagnostico():
    """
    Opciones para sumar SOLO a la llamada principal de descarga (no a las de
    solo-extraer-info, para no repetir el mismo diagnóstico 3-4 veces por
    descarga): activa 'verbose' pero con un logger propio que filtra el
    ruido y deja ver si curl_cffi/Deno realmente están siendo usados.
    """
    return {"logger": _YtDlpDiagLogger()}


def _yt_es_tiktok(url_o_info):
    """True si la URL (o la info que devolvió yt-dlp) es de TikTok."""
    try:
        if isinstance(url_o_info, dict):
            texto = " ".join(str(url_o_info.get(k) or "") for k in
                             ("extractor_key", "extractor", "webpage_url", "original_url"))
        else:
            texto = str(url_o_info or "")
        return "tiktok" in texto.lower()
    except Exception:
        return False


# Códec preferido del modo Video (YouTube Downloader → ⚙️ Configuración).
# Solo cambia el orden ENTRE H.264 y H.265: VP9.2, AV1 y VP9 (mejor calidad por
# el mismo peso) siguen primero, como en yt-dlp. La resolución, los fps y el HDR
# mandan; el códec solo desempata entre formatos de la misma calidad.
YT_CODECS = {
    "h264": "H.264 · compatible",
    "h265": "H.265 · más liviano",
}


_YT_ORDEN_VCODEC = {
    "h264": [r"vp0?9\.0?2", "av0?1", "vp0?9", "[hx]264|avc", "[hx]265|he?vc?",
             "vp0?8", "mp4v|h263", "theora", "", None, "none"],
    "h265": [r"vp0?9\.0?2", "av0?1", "vp0?9", "[hx]265|he?vc?", "[hx]264|avc",
             "vp0?8", "mp4v|h263", "theora", "", None, "none"],
}


_yt_clases_ydl = {}


_yt_clases_lock = threading.Lock()


def _yt_codec_valido(codec):
    """'h264' o 'h265' ('auto', de versiones anteriores, pasa a H.264)."""
    return codec if codec in YT_CODECS else "h264"


def _yt_clase_ydl(codec):
    """
    YoutubeDL que ordena los formatos con el orden de códecs elegido. Se arma una
    sola vez por códec y no hace ninguna consulta extra (no retrasa la descarga).
    None si esta versión de yt-dlp cambió por dentro: se usa el orden normal.
    """
    clave = (codec, id(yt_dlp.YoutubeDL))       # si yt-dlp se actualiza, se arma de nuevo
    with _yt_clases_lock:
        if clave in _yt_clases_ydl:
            return _yt_clases_ydl[clave]
        clase = None
        try:
            import copy
            from yt_dlp.utils import FormatSorter
            ajustes = copy.deepcopy(FormatSorter.settings)
            ajustes["vcodec"] = dict(ajustes["vcodec"], order=list(_YT_ORDEN_VCODEC[codec]))
            ordenador = type(f"_OrdenCodec_{codec}", (FormatSorter,), {"settings": ajustes})

            class _YoutubeDLCodec(yt_dlp.YoutubeDL):
                def sort_formats(self, info_dict):
                    try:
                        formatos = self._get_formats(info_dict)
                        formatos.sort(key=ordenador(
                            self, info_dict.get("_format_sort_fields") or []).calculate_preference)
                    except Exception as e:
                        print(f"[YT] Orden de códecs no aplicado ({e}); se usa el de yt-dlp.")
                        super().sort_formats(info_dict)

            clase = _YoutubeDLCodec
        except Exception as e:
            print(f"[YT] No se pudo preparar el orden de códecs ({e}); se usa el de yt-dlp.")
        _yt_clases_ydl[clave] = clase
        return clase


def _yt_ydl(opts, codec=None):
    """yt_dlp.YoutubeDL(opts) con el orden de códecs de ⚙️ Configuración."""
    clase = _yt_clase_ydl(_yt_codec_valido(codec)) if codec else None
    return (clase or yt_dlp.YoutubeDL)(opts)
