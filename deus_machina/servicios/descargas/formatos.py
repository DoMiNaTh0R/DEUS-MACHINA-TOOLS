# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Elegir formatos y pistas de audio de cada video."""
import re

from deus_machina.servicios.descargas.ytdlp import _yt_es_tiktok


# Pista de audio (⚙️ Configuración): muchos videos de YouTube traen el audio
# doblado a otros idiomas (formatos HLS 233/234 con idioma) además del original.
YT_PISTAS_AUDIO = {"original": "Original", "en": "Inglés", "es": "Español",
                   "ambas": "Ambas", "preguntar": "Preguntarme"}


# Variante preferida de cada idioma si hay varias (y ninguna es la original)
_YT_VARIANTES = {"es": ("es-419", "es-us", "es-mx", "es", "es-es"),
                 "en": ("en-us", "en", "en-gb")}


def _yt_es_pista_audio(f):
    """Formato de solo audio (los doblajes HLS no traen el códec: acodec vacío)."""
    return isinstance(f, dict) and f.get("vcodec") == "none" and f.get("acodec") != "none"


def _yt_idiomas_audio(info):
    """
    Idiomas de las pistas de audio de un video: [(idioma, es_original)], la
    original primero. Vacío si el sitio no marca idiomas. La audiodescripción no
    cuenta como idioma.
    """
    idiomas, original = [], None
    for f in (info or {}).get("formats") or []:
        if not _yt_es_pista_audio(f):
            continue
        lang = str(f.get("language") or "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", lang) or lang.lower().endswith("-desc"):
            continue
        if lang not in idiomas:
            idiomas.append(lang)
        if original is None and (f.get("language_preference") or 0) >= 10:
            original = lang
    if original:
        idiomas.remove(original)
        idiomas.insert(0, original)
    return [(l, l == original) for l in idiomas]


def _yt_plan_pistas(info, eleccion, modo_audio=False):
    """
    Idiomas de audio a bajar según ⚙️ Configuración, en el orden en que quedan
    en el archivo (la original primero). None = como siempre: la original.
      · Inglés / Español: esa pista; si el video no la tiene, la original.
      · Ambas: español e inglés; si falta uno, en su lugar va la original.
      · Lista (elegidas con "Preguntarme"): esas.
    En modo Audio se guarda UNA pista: la del idioma elegido o la original.
    """
    idiomas = _yt_idiomas_audio(info)
    if len(idiomas) < 2:
        return None                         # una sola pista: nada que elegir
    original = next((l for l, o in idiomas if o), None)
    if isinstance(eleccion, (list, tuple)):
        plan = [l for l in eleccion if l in [x for x, _ in idiomas]]
        if modo_audio:
            plan = plan[:1]
        plan.sort(key=lambda l: l != original)
        return plan if plan and plan != [original] else None
    if eleccion not in ("en", "es", "ambas"):
        return None

    def _de(base):
        candidatos = [l for l, _ in idiomas if l.lower().split("-")[0] == base]
        if not candidatos:
            return None
        if original in candidatos:
            return original
        pref = _YT_VARIANTES.get(base, ())
        return min(candidatos, key=lambda l: pref.index(l.lower()) if l.lower() in pref else len(pref))

    if eleccion in ("en", "es"):
        plan = [_de(eleccion)]
    elif modo_audio:
        return None
    else:
        plan = [_de("es") or original, _de("en") or original]
    plan = [l for i, l in enumerate(plan) if l and l not in plan[:i]]
    plan.sort(key=lambda l: l != original)          # la original primero (orden estable)
    if not plan or plan == [original]:
        return None
    return plan


def _yt_es_hls(f):
    return str((f or {}).get("protocol") or "").startswith("m3u8")


def _yt_duracion_formato(f):
    """
    Duración que declara el enlace de un formato de YouTube, o None. En los DASH
    es el parámetro dur=. En los HLS solo se cree la del VIDEO (tramo sgovp,
    "clen=…;dur=…;"): la del audio HLS (sgoap) no es la de su lista de fragmentos
    (con la edición anterior dice 964 s y los fragmentos suman 947).
    """
    url = str((f or {}).get("url") or "")
    if "%3" in url:
        from urllib.parse import unquote
        url = unquote(url)
    if "/hls_playlist/" in url or "/sgoap/" in url or "/sgovp/" in url:
        m = re.search(r"/sgovp/(?:[^/;]*;)*dur=(\d+(?:\.\d+)?)", url)
    else:
        m = re.search(r"[?&/]dur[=/](\d+(?:\.\d+)?)", url)
    return float(m.group(1)) if m else None


def _yt_duraciones_formatos(info):
    """
    (duración del video, tolerancia, [(formato, duración)]) o None si no hay datos.
    Cada lista HLS es toda de UNA edición: su audio (doblajes incluidos) va con la
    duración de los videos de esa misma lista, que sí la dicen bien.
    """
    try:
        duracion = float((info or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return None
    if duracion <= 0:
        return None
    formatos = [f for f in (info or {}).get("formats") or [] if isinstance(f, dict)]
    lista_hls = {}
    for f in formatos:
        if _yt_es_hls(f) and f.get("vcodec") not in (None, "none"):
            d = _yt_duracion_formato(f)
            if d is not None:
                lista_hls.setdefault(f.get("manifest_url") or "", d)
    con_dur = []
    for f in formatos:
        d = _yt_duracion_formato(f)
        if d is None and _yt_es_hls(f) and _yt_es_pista_audio(f):
            d = lista_hls.get(f.get("manifest_url") or "")
        if d is not None:
            con_dur.append((f, d))
    if not con_dur:
        return None
    return duracion, max(3.0, duracion * 0.01), con_dur


def _yt_duraciones_clave(con_dur):
    """Las duraciones que dicen de qué edición es cada parte: las de video (si no hay, las de audio)."""
    videos = [d for f, d in con_dur if f.get("vcodec") not in (None, "none")]
    return videos or [d for f, d in con_dur if _yt_es_pista_audio(f)]


def _yt_otra_edicion(info):
    """
    True si YouTube entregó el video, todo o en parte, de OTRA edición: algún
    formato de video no dura lo que el video en la página. Pasa en unas sesiones
    y en otras no (ver _yt_extraer_crudo): a veces todo es de la anterior y a
    veces solo los DASH o solo los HLS (con sus doblajes).
    """
    datos = _yt_duraciones_formatos(info)
    if not datos:
        return False
    duracion, tolerancia, con_dur = datos
    return any(abs(d - duracion) > tolerancia for d in _yt_duraciones_clave(con_dur))


def _yt_quitar_otra_edicion(info, solo_audio=False):
    """
    Algunos videos editados después de subirse tienen DOS ediciones (p. ej. una
    anterior, con segundos de menos). Si en una misma respuesta llegan formatos de
    las dos, unidos no coinciden (ni con los subtítulos). Cada formato dice de qué
    edición es (_yt_duraciones_formatos), así que se deja UNA:
      · la que se ve en YouTube (dura lo que dice la página y con ella van los
        subtítulos), si llegaron formatos de video de ella;
      · si no, la de los formatos de video que sí llegaron (todo de la misma
        edición antes que mezclado).
    Solo se quita algo si quedan video y audio para elegir (solo audio: audio).
    Si con eso se van idiomas de audio (doblajes), queda anotado en
    info["_dmt_doblajes_fuera"]. Devuelve cuántos formatos se quitaron.
    """
    datos = _yt_duraciones_formatos(info)
    if not datos:
        return 0
    duracion, tolerancia, con_dur = datos
    clave = _yt_duraciones_clave(con_dur)
    if not clave:
        return 0
    if any(abs(d - duracion) <= tolerancia for d in clave):
        buena = duracion
    else:
        from collections import Counter
        buena = float(Counter(round(d) for d in clave).most_common(1)[0][0])
    malos = {id(f) for f, d in con_dur if abs(d - buena) > tolerancia}
    if not malos:
        return 0
    formatos = [f for f in info.get("formats") or [] if isinstance(f, dict)]
    buenos = [f for f in formatos if id(f) not in malos]
    hay_video = any(f.get("vcodec") not in (None, "none") for f in buenos)
    hay_audio = any(_yt_es_pista_audio(f) or (f.get("vcodec") not in (None, "none")
                                               and f.get("acodec") not in (None, "none")) for f in buenos)
    if not hay_audio or not (hay_video or solo_audio):
        return 0                            # mejor la mezcla que nada
    otra = sorted({round(d) for f, d in con_dur if id(f) in malos})
    print(f"[YT] {len(malos)} formato(s) son de otra edición del video ({otra} s en vez de "
          f"{buena:.0f} s): se descartan.")
    antes = {l for l, _ in _yt_idiomas_audio(info)}
    info["formats"] = buenos
    fuera = antes - {l for l, _ in _yt_idiomas_audio(info)}
    if fuera:
        info["_dmt_doblajes_fuera"] = sorted(fuera)
    return len(malos)


# En videos con dos ediciones, cuántas veces se pide de nuevo si YouTube entrega la vieja
_YT_INTENTOS_EDICION = 8


def _yt_sesion_nueva(ydl):
    """
    Olvida la sesión de YouTube de 'ydl' (sus cookies de visitante): con la misma
    sesión YouTube responde siempre lo mismo. Nunca con cookies del usuario
    (archivo o navegador): esas no se tocan.
    """
    try:
        if ydl.params.get("cookiefile") or ydl.params.get("cookiesfrombrowser"):
            return False
        jar = ydl.cookiejar
        for c in list(jar):
            if c.name not in ("SOCS", "CONSENT"):   # las del aviso de cookies se quedan
                jar.clear(c.domain, c.path, c.name)
        return True
    except Exception:
        return False


def _yt_extraer_crudo(ydl, url, solo_audio=False, aviso=None, debe_parar=None):
    """
    extract_info(url, process=False) sin los formatos de otra edición del video.
    En videos editados después de subirse, en muchas sesiones YouTube entrega de
    la edición ANTERIOR todo (video, audio y doblajes) o una parte (solo los DASH
    o solo los HLS), aunque la página y los subtítulos sean de la actual. Si pasa,
    se pide de nuevo con una sesión nueva (~1 s cada vez), hasta
    _YT_INTENTOS_EDICION veces; si nunca llega completa, se deja una sola edición
    (_yt_quitar_otra_edicion) y la descarga lo avisa.
    aviso(n): opcional, se llama antes del intento n (2, 3, …).
    """
    crudo = None
    for n in range(1, _YT_INTENTOS_EDICION + 1):
        crudo = ydl.extract_info(url, download=False, process=False)
        if not (isinstance(crudo, dict) and crudo.get("_type", "video") == "video"):
            return crudo
        if not _yt_otra_edicion(crudo):
            break
        if n == _YT_INTENTOS_EDICION or (debe_parar and debe_parar()) or not _yt_sesion_nueva(ydl):
            print(f"[YT] YouTube no entregó el video completo de la edición actual ({n} intento(s)): "
                  f"se baja una sola edición (si no es la actual, los subtítulos pueden no coincidir).")
            break
        print(f"[YT] YouTube entregó el video de otra edición (intento {n} de "
              f"{_YT_INTENTOS_EDICION}): se pide de nuevo.")
        if aviso:
            try:
                aviso(n + 1)
            except Exception:
                pass
    _yt_quitar_otra_edicion(crudo, solo_audio)
    return crudo


def _yt_extraer_bajar(ydl, url, solo_audio=False):
    """extract_info(url, download=True), pero sin los formatos de otra edición del video."""
    return ydl.process_ie_result(_yt_extraer_crudo(ydl, url, solo_audio), download=True)


def _yt_equivalentes(elegidos, disponibles):
    """
    En una playlist, lo elegido para el primer video aplicado a otro: el mismo
    código de idioma o, si no está, otra variante del mismo idioma (es-419 / es).
    """
    salida = []
    for codigo in elegidos or []:
        if codigo in disponibles:
            igual = codigo
        else:
            base = str(codigo).lower().split("-")[0]
            igual = next((d for d in disponibles if str(d).lower().split("-")[0] == base), None)
        if igual and igual not in salida:
            salida.append(igual)
    return salida


def _yt_pistas_bajadas(info):
    """[(idioma, es_original)] de cada pista de audio que se bajó, en el orden del archivo."""
    if not isinstance(info, dict):
        return []
    formatos = info.get("requested_formats") or [info]
    return [(f.get("language"), (f.get("language_preference") or 0) >= 10)
            for f in formatos if isinstance(f, dict) and f.get("acodec") != "none"
            and (f.get("vcodec") == "none" or len(formatos) == 1)]


def _anotar_cortes(pp, caja):
    """pp: el paso de yt-dlp que quita los patrocinios. Deja en caja['cortes'] los [(inicio, fin)] que cortó."""
    cortar = pp.remove_chapters

    def _cortar(archivo, trozos, *resto, **opciones):
        salida = cortar(archivo, trozos, *resto, **opciones)
        caja["cortes"] = [(float(c["start_time"]), float(c["end_time"])) for c in trozos]
        return salida

    pp.remove_chapters = _cortar


def _yt_capturar_info(ydl):
    """
    Agrega a 'ydl' un último paso que anota lo que se bajó de verdad (qué
    formatos y de qué idioma). Devuelve el dict donde queda (clave 'info') y, si
    se quitan patrocinios, los trozos que se cortaron de verdad ('cortes').
    """
    caja = {}
    try:
        from yt_dlp.postprocessor.common import PostProcessor

        class _CapturaInfo(PostProcessor):
            def run(self, info):
                # Copia: al terminar, yt-dlp vacía el suyo (título, marcas de SponsorBlock…)
                caja["info"] = dict(info)
                return [], info

        ydl.add_post_processor(_CapturaInfo(), when="post_process")
        for pp in ydl._pps["post_process"]:
            if pp.pp_key() == "ModifyChapters":
                _anotar_cortes(pp, caja)
    except Exception as e:
        print(f"[YT] No se pudo anotar la info de la descarga (no crítico): {e}")
    return caja


def _yt_formato_video(limit_height, info=None, pistas=None):
    """
    Selector de formato del modo Video (alto máximo 'limit_height').
      · Normal (YouTube y casi todo): mejor video + mejor audio, que se unen.
      · Si el sitio ya da el video CON su audio a la misma calidad que el mejor
        "solo video", se baja ese directo (no hay nada que unir).
      · TikTok siempre así: su único "solo audio" es la pista de MÚSICA del
        video (no su audio real) y sus H.265 "solo video" a veces ni descargan
        (formatos 'Untested'). Por eso algunos TikTok fallaban en el descargador
        y en Transcripción (que baja solo audio) no.
    El códec lo decide el orden de _yt_ydl (⚙️ Configuración) sin bajar nunca la
    resolución. pistas: idiomas de audio a juntar en el archivo (_yt_plan_pistas);
    None = la pista de siempre (la original).
    El '?' deja pasar formatos sin alto conocido y el último tramo sin filtro
    evita el "Requested format is not available" si nada entra en el límite.
    """
    h = int(limit_height or 0) or 2160
    normal = f"bv[height<=?{h}]+ba/b[height<=?{h}]/bv*+ba/b"
    directo = f"b[height<=?{h}]/bv[height<=?{h}]+ba/b/bv*+ba"
    es_tiktok = _yt_es_tiktok(info)
    try:
        formatos = [f for f in ((info or {}).get("formats") or []) if isinstance(f, dict)]

        def _cabe(f):
            alto = f.get("height")
            return not alto or alto <= h

        con_audio = [f for f in formatos if f.get("vcodec") != "none"
                     and f.get("acodec") != "none" and _cabe(f)]
        solo_video = [f for f in formatos if f.get("vcodec") != "none"
                      and f.get("acodec") == "none" and _cabe(f)]
        mejor_con_audio = max(((f.get("height") or 0) for f in con_audio), default=0)
        mejor_solo_video = max(((f.get("height") or 0) for f in solo_video), default=0)
        if es_tiktok or (con_audio and mejor_con_audio >= mejor_solo_video):
            return directo
        if pistas:
            audios = "".join(f"+ba[language={l}]" for l in pistas)
            return f"bv[height<=?{h}]{audios}/{normal}"
        return normal
    except Exception:
        return directo if es_tiktok else normal


def _yt_es_youtube(info):
    """True si la info de yt-dlp es de un video de YouTube (no playlist ni canal)."""
    try:
        return str((info or {}).get("extractor_key") or "").lower() == "youtube"
    except Exception:
        return False


def _yt_formato_audio(url_o_info, pistas=None):
    """
    Formato para bajar SOLO el audio (modo Audio del descargador y Transcripción).
    En TikTok el único "solo audio" es la pista de MÚSICA, no el audio real del
    video: se baja el video liviano con su audio y de ahí se saca el sonido (si
    es un TikTok de fotos, sin video, queda la pista de música). En el resto, el
    mejor audio tal cual.
    """
    if _yt_es_tiktok(url_o_info):
        return "b[height<=?1024]/b/bestaudio/best"
    if pistas:                              # idioma elegido en ⚙️ (si no está, la original)
        return f"ba[language={pistas[0]}]/bestaudio/best"
    return "bestaudio/best"
