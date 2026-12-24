# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Subtítulos: elegir, leer, convertir y escribir."""
import os
import re
import subprocess

from deus_machina.nucleo.procesos import _startup_info_modulo
from deus_machina.servicios.descargas.idiomas import _idioma_iso3, _idioma_nombre
from deus_machina.servicios.descargas.ytdlp import _yt_es_tiktok
from deus_machina.servicios.subs_tiempos import ajustar_archivo, quitar_cortes, recortar_cues, subs_segundos, subs_ts


# Subtítulos dentro del video (YouTube Downloader → ⚙️ Configuración)
YT_SUBS_IDIOMAS = {"no": "No", "es": "Español", "en": "Inglés", "ambos": "Ambos",
                   "preguntar": "Preguntarme"}


_SUBS_EXTS = (".vtt", ".srt", ".ass", ".ssa", ".ttml", ".srv1", ".srv2", ".srv3", ".json3")


_SUBS_ISO3 = {"es": ("spa", "Español"), "en": ("eng", "Inglés")}


_SUBS_PREFERIDOS = {"es": ("es", "es-419", "es-mx", "es-us", "es-es"),
                    "en": ("en", "en-us", "en-gb", "en-ca", "en-au")}


def _subs_idioma_base(clave):
    """'es-419' / 'spa-ES' -> 'es'; 'en-US' / 'eng' -> 'en'; el resto -> None."""
    raiz = re.split(r"[-_]", str(clave or "").lower(), maxsplit=1)[0]
    return {"es": "es", "spa": "es", "en": "en", "eng": "en"}.get(raiz)


def _subs_idiomas_pedidos(idiomas):
    return {"es": {"es"}, "en": {"en"}, "ambos": {"es", "en"}}.get(idiomas, set())


def _yt_opts_subtitulos(idiomas):
    """
    Opciones de yt-dlp para los subtítulos que se incrustan en el video: SOLO los
    subidos por el autor (writeautomaticsub=False: los automáticos nunca).
    """
    if isinstance(idiomas, (list, tuple)):  # elegidos a mano ("Preguntarme")
        if not idiomas:
            return {}
        return {"writesubtitles": True, "writeautomaticsub": False,
                "subtitleslangs": [re.escape(l) for l in idiomas], "subtitlesformat": "srt/vtt/ass/best"}
    langs = []
    if "es" in _subs_idiomas_pedidos(idiomas):
        langs += [r"es(?:[-_].+)?", r"spa(?:[-_].+)?"]
    if "en" in _subs_idiomas_pedidos(idiomas):
        langs += [r"en(?:[-_].+)?", r"eng(?:[-_].+)?"]
    if not langs:
        return {}
    return {"writesubtitles": True, "writeautomaticsub": False, "subtitleslangs": langs,
            "subtitlesformat": "srt/vtt/ass/best"}


def _yt_subtitulos_descargados(carpeta):
    """
    Subtítulos que quedaron junto al video (nombre.<idioma>.srt/vtt/ass), uno por
    idioma: español e inglés primero y después los demás elegidos con
    "Preguntarme". [(ruta, código ISO 639-2, título)].
    """
    elegidos = {}
    try:
        nombres = sorted(os.listdir(carpeta))
    except OSError:
        return []
    for f in nombres:
        base, ext = os.path.splitext(f)
        if ext.lower() not in (".srt", ".vtt", ".ass", ".ssa") or "." not in base:
            continue
        lang = base.rsplit(".", 1)[-1]
        clave = _subs_idioma_base(lang) or lang.lower()
        preferidos = _SUBS_PREFERIDOS.get(clave, ())
        orden = preferidos.index(lang.lower()) if lang.lower() in preferidos else len(preferidos)
        if clave not in elegidos or orden < elegidos[clave][0]:
            elegidos[clave] = (orden, os.path.join(carpeta, f), lang)
    salida = []
    for clave in sorted(elegidos, key=lambda c: (0 if c == "es" else 1 if c == "en" else 2, c)):
        _, ruta, lang = elegidos[clave]
        if clave in _SUBS_ISO3:
            salida.append((ruta,) + _SUBS_ISO3[clave])
        else:
            salida.append((ruta, _idioma_iso3(lang) or "und", _idioma_nombre(lang)))
    return salida


# ------------------------------------------------------------------------------
#  CUANDO EL ARCHIVO NO ES EL VIDEO COMPLETO (solo un tramo, o sin patrocinios):
#  los tiempos del video completo pasan a los del archivo
# ------------------------------------------------------------------------------
def recortar_subtitulos(carpeta, desde, hasta=None):
    """Los subtítulos bajados junto a un tramo, a los tiempos del tramo. Devuelve cuántas pistas quedaron."""
    return _ajustar_subtitulos(carpeta, lambda cues: recortar_cues(cues, desde, hasta))


def subtitulos_sin_cortes(carpeta, cortes):
    """Los subtítulos de un video al que se le quitaron trozos (patrocinios). Devuelve cuántas pistas quedaron."""
    return _ajustar_subtitulos(carpeta, lambda cues: quitar_cortes(cues, cortes))


def _ajustar_subtitulos(carpeta, ajustar):
    """
    Los subtítulos se bajan aparte y traen los tiempos del video completo: ajustar(cues) los pasa a los del archivo.
    Al que no le queda nada que decir se le quita.
    """
    pistas = 0
    for nombre in sorted(os.listdir(carpeta)):
        base, ext = os.path.splitext(os.path.join(carpeta, nombre))
        ext = ext.lower()
        if ext not in (".srt", ".vtt", ".ass", ".ssa"):
            continue
        ruta = base + os.path.splitext(nombre)[1]
        try:
            if ext in (".ass", ".ssa"):     # al incrustarlos pasan a SRT de todos modos
                nueva = base + ".srt"
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", ruta, nueva], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=120, startupinfo=_startup_info_modulo(),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                os.remove(ruta)
                ruta = nueva
            if not ajustar_archivo(ruta, ajustar):
                os.remove(ruta)
                continue
            pistas += 1
        except Exception as e:
            # Mejor sin subtítulos que con unos que salen a destiempo
            print(f"[Subtítulos] No se pudieron ajustar los tiempos de {nombre}; se quita: {e}")
            for sobra in {ruta, base + ".srt"}:
                try:
                    os.remove(sobra)
                except OSError:
                    pass
    return pistas


# ------------------------------------------------------------------------------
#  SUBTÍTULOS SUELTOS Y LETRAS (Transcripción → pestaña "Subtítulos y Letras")
# ------------------------------------------------------------------------------
_SUBS_ETIQUETA = re.compile(r"<[^>]+>")


def _subs_leer_srv1(datos):
    """srv1 de YouTube: <text start="1.2" dur="3.4">…</text> (el texto viene escapado dos veces)."""
    import html
    import xml.etree.ElementTree as ET
    cues = []
    for el in ET.fromstring(datos.encode("utf-8")).iter("text"):
        try:
            inicio = float(el.get("start") or 0)
            dur = float(el.get("dur") or 0)
        except ValueError:
            continue
        texto = html.unescape(el.text or "").strip()
        if texto:
            cues.append([inicio, inicio + max(dur, 0.01), texto])
    return cues


def _subs_leer_bloques(datos):
    """VTT o SRT: bloques 'inicio --> fin' + texto (sin etiquetas de estilo)."""
    import html
    cues = []
    for bloque in re.split(r"\n\s*\n", datos.replace("\r\n", "\n").replace("\r", "\n")):
        lineas = bloque.split("\n")
        idx = next((i for i, l in enumerate(lineas) if "-->" in l), None)
        if idx is None:
            continue
        izq, der = lineas[idx].split("-->", 1)
        inicio, fin = subs_segundos(izq), subs_segundos(der)
        if inicio is None or fin is None:
            continue
        texto = [html.unescape(_SUBS_ETIQUETA.sub("", l)).strip() for l in lineas[idx + 1:]]
        texto = "\n".join(l for l in texto if l)
        if texto:
            cues.append([inicio, fin, texto])
    return cues


def _subs_leer(ruta):
    """[[inicio, fin, texto]] desde srv1 (YouTube), VTT o SRT; otros formatos pasan por FFmpeg."""
    with open(ruta, "r", encoding="utf-8", errors="replace") as fh:
        datos = fh.read().lstrip("﻿")
    ext = os.path.splitext(ruta)[1].lower()
    if ext == ".srv1" or (datos.lstrip().startswith("<?xml") and "<transcript" in datos[:500]):
        return _subs_leer_srv1(datos)
    if ext in (".vtt", ".srt") or "-->" in datos[:5000]:
        return _subs_leer_bloques(datos)
    convertido = ruta + ".convertido.srt"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", ruta, convertido],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
                   startupinfo=_startup_info_modulo(),
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with open(convertido, "r", encoding="utf-8", errors="replace") as fh:
        return _subs_leer_bloques(fh.read().lstrip("﻿"))


def _subs_escribir(cues, formato, ruta, automaticos=False):
    """
    Guarda los subtítulos en .srt, .vtt o .txt. Une líneas repetidas seguidas y
    recorta los que se enciman (los automáticos de YouTube vienen así). En .txt
    los automáticos (frases sueltas, sin puntuación) se juntan en párrafos.
    Devuelve cuántas líneas quedaron.
    """
    limpias = []
    for inicio, fin, texto in sorted((c for c in cues if c[2].strip()), key=lambda c: c[0]):
        if limpias and texto == limpias[-1][2] and inicio <= limpias[-1][1] + 0.5:
            limpias[-1][1] = max(limpias[-1][1], fin)
            continue
        limpias.append([inicio, max(fin, inicio + 0.01), texto])
    for actual, siguiente in zip(limpias, limpias[1:]):
        if actual[0] < siguiente[0] < actual[1]:
            actual[1] = siguiente[0]

    if formato == ".txt":
        if automaticos:
            parrafos, actual, fin_previo = [], [], None
            for inicio, fin, texto in limpias:
                if actual and (inicio - fin_previo > 1.5 or len(" ".join(actual).split()) > 80):
                    parrafos.append(" ".join(actual))
                    actual = []
                actual.append(texto.replace("\n", " "))
                fin_previo = fin
            if actual:
                parrafos.append(" ".join(actual))
            contenido = "\n\n".join(parrafos) + "\n"
        else:
            contenido = "\n".join(t for _, _, t in limpias) + "\n"
    elif formato == ".vtt":
        contenido = "WEBVTT\n\n" + "".join(
            f"{subs_ts(a, '.')} --> {subs_ts(b, '.')}\n{t}\n\n" for a, b, t in limpias)
    else:
        contenido = "".join(f"{n}\n{subs_ts(a, ',')} --> {subs_ts(b, ',')}\n{t}\n\n"
                            for n, (a, b, t) in enumerate(limpias, start=1))
    with open(ruta, "w", encoding="utf-8") as fh:
        fh.write(contenido)
    return len(limpias)


def _subs_orden_idioma(clave):
    base = _subs_idioma_base(clave)
    return (0 if base == "es" else 1 if base == "en" else 2, str(clave).lower())


def _subs_opciones_de(info):
    """
    Subtítulos que ofrece un video: [(etiqueta, idioma, 'subtitles'|'automatic_captions', automáticos)].
    Primero los subidos por el autor; después el automático en el idioma original.
    (Las "traducciones automáticas" de YouTube no se ofrecen: suelen dar HTTP 429.)
    """
    opciones = []
    es_tiktok = _yt_es_tiktok(info)
    subidos = {k: v for k, v in (info.get("subtitles") or {}).items() if v and k != "live_chat"}
    for lang in sorted(subidos, key=_subs_orden_idioma):
        nombre = next((f.get("name") for f in subidos[lang] if f.get("name")), None) or lang
        # TikTok los guarda como "subtítulos", pero todos son automáticos
        tipo = "automáticos de TikTok" if es_tiktok else "subidos por el autor"
        opciones.append((f"{nombre} ({lang}) · {tipo}", lang, "subtitles", es_tiktok))
    for lang, formatos in (info.get("automatic_captions") or {}).items():
        if lang.endswith("-orig") and formatos:
            nombre = next((f.get("name") for f in formatos if f.get("name")), None) or lang
            nombre = nombre.replace(" (Original)", "")
            opciones.append((f"{nombre} ({lang[:-5]}) · automáticos", lang, "automatic_captions", True))
    return opciones


# Algunos subtítulos de YouTube pintan a cada persona de un color: <font color="#00BCE7">
_SUBS_COLOR = re.compile(r"""<font\b[^>]*?\bcolor\s*=\s*["']?\s*#?([0-9a-zA-Z]+)""", re.I)


# Espacios invisibles (de ancho cero) que YouTube mete en sus subtítulos
_SUBS_INVISIBLES = re.compile("[​‌‍⁠﻿]")


def _subs_colores(cues, modo, continuo=False):
    """
    Qué hacer con los colores por persona (<font color="…">) de los subtítulos:
      · 'original': tal cual vienen.
      · 'texto': solo el texto (con sus tiempos).
      · 'persona': cada color pasa a "Persona 1:", "Persona 2:"… (en el orden en
        que aparecen) cuando esa persona empieza a hablar. Si todo el archivo
        tiene un solo color, no hay a quién distinguir y queda solo el texto.
    continuo=True (.txt): la etiqueta se repite solo cuando cambia quién habla;
    en .srt/.vtt cada subtítulo se ve solo, así que empieza con la suya.
    """
    import html
    if modo not in ("texto", "persona"):
        return cues
    colores = {}
    if modo == "persona":
        for _, _, texto in cues:
            for c in _SUBS_COLOR.findall(texto):
                colores.setdefault(c.lower(), len(colores) + 1)
        if len(colores) < 2:
            colores = {}
    salida, previa = [], None
    for inicio, fin, texto in cues:
        if not continuo:
            previa = None
        lineas = []
        for linea in texto.split("\n"):
            m = _SUBS_COLOR.search(linea)
            limpia = _SUBS_INVISIBLES.sub("", html.unescape(_SUBS_ETIQUETA.sub("", linea)))
            limpia = re.sub(r"\s{2,}", " ", limpia).strip()
            if not limpia:
                continue
            persona = colores.get(m.group(1).lower()) if (colores and m) else None
            if persona and persona != previa:
                limpia = f"Persona {persona}: {limpia}"
            previa = persona or previa
            lineas.append(limpia)
        if lineas:
            salida.append([inicio, fin, "\n".join(lineas)])
    return salida
