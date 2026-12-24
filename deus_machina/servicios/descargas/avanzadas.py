# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Opciones avanzadas de las descargas, todas apagadas de fábrica:
  · Solo un tramo: baja de 1:20 a 3:45 sin descargar el video entero (se elige en cada descarga).
  · SponsorBlock (solo YouTube): una base de datos hecha por usuarios que marca dónde están los patrocinios,
    las intros o los "suscríbete" de cada video. Se pueden quitar del archivo o solo dejarlos marcados.
    Si nadie ha marcado ese video, no se quita nada. Es la única opción que consulta un servicio aparte
    (sponsor.ajay.app), y solo cuando está encendida.
  · Capítulos: los del video, guardados dentro del archivo para saltar entre ellos en el reproductor.
"""
from deus_machina.nucleo.tiempo import formato_tiempo

# clave guardada en la configuración -> texto de la pantalla
SPONSORBLOCK = {
    "no": "No usar",
    "quitar": "Quitar patrocinios",
    "quitar_todo": "Quitar todo lo que no es contenido",
    "marcar": "Solo marcarlos",
}
_PATROCINIOS = ["sponsor", "selfpromo", "interaction"]      # patrocinio, autopromoción y "suscríbete / dale like"
_RELLENO = ["intro", "outro", "preview"]                    # cortinilla de entrada, pantalla final y adelantos
CATEGORIAS = {"quitar": _PATROCINIOS, "quitar_todo": _PATROCINIOS + _RELLENO, "marcar": _PATROCINIOS + _RELLENO}


def con_tramo(cfg):
    return cfg.desde is not None or cfg.hasta is not None


def _tiempo_exacto(segundos, coma="."):
    """'1:20', o '1:20.55' si se escribieron decimales: dos tramos que solo cambian en eso no son el mismo."""
    enteros, milesimas = divmod(int(round(segundos * 1000)), 1000)
    return formato_tiempo(enteros) + (f"{coma}{milesimas:03}".rstrip("0") if milesimas else "")


def sufijo_tramo(cfg):
    """' [1.20-3.45]' para el nombre del archivo: el tramo no debe pisar (ni pasar por) el video completo."""
    if not con_tramo(cfg):
        return ""
    lado = lambda s: _tiempo_exacto(s, ",").replace(":", ".")     # ':' no puede ir en un nombre de archivo
    return f" [{lado(cfg.desde or 0)}-{lado(cfg.hasta) if cfg.hasta is not None else 'fin'}]"


def nota_tramo(cfg):
    if not con_tramo(cfg):
        return ""
    return f" · tramo {_tiempo_exacto(cfg.desde or 0)} – {_tiempo_exacto(cfg.hasta) if cfg.hasta is not None else 'final'}"


def opciones_ytdlp(cfg, con_el_tramo=True):
    """
    Lo que estas opciones agregan a las de yt-dlp. con_el_tramo=False para los videos de una lista: un
    tramo es de UN video. Con tramo no se usan SponsorBlock ni capítulos (sus tiempos ya no coincidirían).
    """
    opts = {}
    if con_el_tramo and con_tramo(cfg):
        from yt_dlp.utils import download_range_func
        fin = cfg.hasta if cfg.hasta is not None else float("inf")
        opts["download_ranges"] = download_range_func(None, [(cfg.desde or 0, fin)])
        return opts
    pasos = []
    categorias = CATEGORIAS.get(cfg.sponsorblock)
    if categorias:
        pasos.append({"key": "SponsorBlock", "categories": categorias, "when": "after_filter"})
        pasos.append({"key": "ModifyChapters",
                      "remove_sponsor_segments": categorias if cfg.sponsorblock != "marcar" else [],
                      "sponsorblock_chapter_title": "[SponsorBlock] %(category_names)l"})
    if cfg.capitulos or cfg.sponsorblock == "marcar":
        # Solo los capítulos: los demás datos del archivo los pone la app (casilla "Incluir Metadatos")
        pasos.append({"key": "FFmpegMetadata", "add_chapters": True, "add_metadata": False, "add_infojson": False})
    if pasos:
        opts["postprocessors"] = pasos
    return opts


def cambia_la_duracion(cfg):
    """El archivo va a durar menos que el video: no es "otra edición", es lo que se pidió."""
    return con_tramo(cfg) or cfg.sponsorblock in ("quitar", "quitar_todo")


def nota_sponsorblock(cfg, info):
    """Qué hizo SponsorBlock con este video, para el estado final de la descarga."""
    if cfg.sponsorblock not in CATEGORIAS or con_tramo(cfg):
        return ""
    marcados = [c for c in (info or {}).get("sponsorblock_chapters") or [] if c.get("category") in CATEGORIAS[cfg.sponsorblock]]
    if not marcados:
        return " · SponsorBlock: nada marcado en este video"
    segundos = sum(max(0.0, (c.get("end_time") or 0) - (c.get("start_time") or 0)) for c in marcados)
    n = len(marcados)
    verbo = "marcado" if cfg.sponsorblock == "marcar" else "quitado"
    return f" · SponsorBlock: {n} tramo{'s' if n != 1 else ''} {verbo}{'s' if n != 1 else ''} ({formato_tiempo(segundos)})"
