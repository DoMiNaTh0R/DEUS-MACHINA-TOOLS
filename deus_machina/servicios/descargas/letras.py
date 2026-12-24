# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Letras de canciones (LRCLIB, YouTube Music y otros)."""
import json
import re

from deus_machina.nucleo.actualizador import _DMT_USER_AGENT


# --- Letras de canciones: LRCLIB, YouTube Music y otros proveedores (syncedlyrics) ---
_LRCLIB_API = "https://lrclib.net/api"


_RUIDO_TITULO = re.compile(
    r"\s*[\(\[【][^\)\]】]*\b(official|oficial|video|v[ií]deo|audio|lyrics?|letra|visuali[sz]er"
    r"|remaster(?:ed)?|hd|4k|live|en vivo|mv|clip|explicit|color coded)\b[^\)\]】]*[\)\]】]", re.I)


_FEAT_TITULO = re.compile(r"\s*[\(\[]?\s*\b(feat\.?|ft\.?|featuring)\s[^\)\]]*[\)\]]?", re.I)


_LRC_TIEMPO = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")


_LRC_CREDITOS = re.compile(r"^\s*(作词|作曲|编曲|制作人|制作|监制|混音|母带|和声|录音|出品|发行|词|曲)\s*[:：]")


def _lrc_ts(segundos):
    cs = int(round(max(segundos, 0) * 100))
    m, cs = divmod(cs, 6000)
    return f"{m:02}:{cs // 100:02}.{cs % 100:02}"


def _lrc_a_texto(lrc):
    """
    LRC -> letra sola (sin tiempos ni etiquetas [ar:]). Las líneas vacías y las
    de solo ♪ (partes instrumentales) quedan como separación entre estrofas.
    """
    salida = []
    for linea in (lrc or "").splitlines():
        if re.match(r"^\s*\[[a-zA-Z]+:.*\]\s*$", linea):
            continue
        texto = _LRC_TIEMPO.sub("", linea).strip()
        if texto.strip("♪♫ ") == "":
            texto = ""
        if texto or (salida and salida[-1]):
            salida.append(texto)
    return "\n".join(salida).strip()


def _letra_tiene_estrofas(texto):
    """True si la letra ya separa las estrofas con líneas en blanco (o es tan corta que da igual)."""
    lineas = (texto or "").strip().splitlines()
    return sum(1 for l in lineas if l.strip()) < 12 or any(not l.strip() for l in lineas)


def _letra_plana(resultado):
    """
    La letra sin tiempos. Si la versión plana viene toda junta y la sincronizada
    marca las pausas (♪ o líneas vacías), se arma desde la sincronizada.
    """
    plano = _letra_limpiar(resultado.get("plain") or "")
    synced = _letra_limpiar(resultado.get("synced") or "")
    if synced and not _letra_tiene_estrofas(plano):
        desde_synced = _lrc_a_texto(synced)
        if _letra_tiene_estrofas(desde_synced):
            return desde_synced
    return plano or _lrc_a_texto(synced)


def _letra_limpiar(texto):
    """Quita las líneas de créditos que agregan algunos proveedores (作词 : …)."""
    lineas = [l for l in (texto or "").splitlines() if not _LRC_CREDITOS.match(_LRC_TIEMPO.sub("", l))]
    return "\n".join(lineas).strip()


def _normalizar_nombre(texto):
    return re.sub(r"[^0-9a-záéíóúüñ]+", " ", str(texto or "").lower()).strip()


def _nombres_parecidos(a, b, minimo=0.6):
    import difflib
    a, b = _normalizar_nombre(a), _normalizar_nombre(b)
    if not a or not b:
        return False
    return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= minimo


def _http_json(url, timeout=15):
    """GET que devuelve el JSON (None si el servidor dice 404)."""
    import urllib.error
    import urllib.request
    peticion = urllib.request.Request(url, headers={"User-Agent": _DMT_USER_AGENT,
                                                    "Accept": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _cancion_desde_info(info):
    """Título, artista, álbum y duración de una canción a partir de lo que devuelve yt-dlp."""
    duracion = info.get("duration")
    extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    video_id = info.get("id") if "youtube" in extractor else None
    titulo = (info.get("track") or "").strip()
    artistas = info.get("artists") or ([info["artist"]] if info.get("artist") else [])
    artista = str(artistas[0] if artistas else "").strip()
    if not (titulo and artista):
        crudo = _RUIDO_TITULO.sub("", info.get("title") or "").strip()
        for sep in (" - ", " – ", " — ", " | "):
            if sep in crudo:
                artista, titulo = (x.strip() for x in crudo.split(sep, 1))
                break
        else:
            titulo = crudo
            artista = re.sub(r"\s*(-\s*topic|vevo|official)\s*$", "",
                             info.get("channel") or info.get("uploader") or "", flags=re.I).strip()
    titulo = _FEAT_TITULO.sub("", titulo).strip(" \"'“”")
    return {"titulo": titulo, "artista": artista, "album": info.get("album"),
            "duracion": duracion, "video_id": video_id}


def _letra_lrclib(cancion, con_tiempos=True):
    """LRCLIB (lrclib.net): API abierta y gratuita, con letras sincronizadas."""
    import urllib.parse
    titulo, artista = cancion.get("titulo"), cancion.get("artista")
    duracion = cancion.get("duracion")

    def _resultado(d):
        if d.get("instrumental"):
            return {"synced": None, "plain": "(Instrumental)", "fuente": "LRCLIB"}
        return {"synced": d.get("syncedLyrics"), "plain": d.get("plainLyrics"), "fuente": "LRCLIB"}

    # 1) Coincidencia exacta: canción + artista + álbum + duración (±2 s)
    if titulo and artista and cancion.get("album") and duracion:
        d = _http_json(f"{_LRCLIB_API}/get?" + urllib.parse.urlencode({
            "track_name": titulo, "artist_name": artista, "album_name": cancion["album"],
            "duration": int(round(duracion))}))
        if isinstance(d, dict) and (d.get("plainLyrics") or d.get("syncedLyrics") or d.get("instrumental")):
            return _resultado(d)
    # 2) Búsqueda: el resultado del mismo nombre y artista con la duración más parecida
    resultados = []
    if titulo and artista:
        resultados = _http_json(f"{_LRCLIB_API}/search?" + urllib.parse.urlencode(
            {"track_name": titulo, "artist_name": artista})) or []
    if not resultados and titulo:
        resultados = _http_json(f"{_LRCLIB_API}/search?" + urllib.parse.urlencode(
            {"q": f"{artista or ''} {titulo}".strip()})) or []
    candidatos = [r for r in resultados if isinstance(r, dict)
                  and (r.get("plainLyrics") or r.get("syncedLyrics") or r.get("instrumental"))
                  and _nombres_parecidos(r.get("trackName"), titulo)
                  and (not artista or _nombres_parecidos(r.get("artistName"), artista, 0.5))]
    if not candidatos:
        return None
    if duracion:
        # Los videos musicales suelen traer intro: tolerancia amplia
        candidatos.sort(key=lambda r: (abs((r.get("duration") or 0) - duracion) > 15,
                                       not r.get("syncedLyrics"),
                                       abs((r.get("duration") or 0) - duracion)))
    else:
        candidatos.sort(key=lambda r: not r.get("syncedLyrics"))
    return _resultado(candidatos[0])


def _letra_ytmusic(cancion, con_tiempos=True):
    """
    YouTube Music (vía ytmusicapi): letras con licencia, muchas veces con tiempos.
    Sin tiempos se pide la versión plana: es la que separa las estrofas (la
    sincronizada viene renglón por renglón, sin líneas en blanco).
    """
    from ytmusicapi import YTMusic
    yt = YTMusic()
    ids = [cancion["video_id"]] if cancion.get("video_id") else []
    # El video musical casi nunca trae letra; su versión de audio en YT Music sí
    try:
        encontrados = yt.search(f"{cancion.get('artista') or ''} {cancion.get('titulo') or ''}".strip(),
                                filter="songs", limit=3) or []
    except Exception:
        encontrados = []
    for r in encontrados[:3]:
        vid = r.get("videoId")
        if vid and vid not in ids and _nombres_parecidos(r.get("title"), cancion.get("titulo")):
            ids.append(vid)
    for vid in ids[:3]:
        browse_id = (yt.get_watch_playlist(videoId=vid, limit=1) or {}).get("lyrics")
        if not browse_id:
            continue
        letra = None
        if con_tiempos:
            try:
                letra = yt.get_lyrics(browse_id, timestamps=True)
            except Exception:
                letra = None
        if not (letra and letra.get("hasTimestamps")):
            letra = yt.get_lyrics(browse_id) or letra
        if not letra:
            continue
        fuente = "YouTube Music"
        if letra.get("source"):
            fuente += f" ({str(letra['source']).replace('Source: ', '')})"
        lineas = letra.get("lyrics")
        if letra.get("hasTimestamps") and isinstance(lineas, list):
            synced = "\n".join(f"[{_lrc_ts(l.start_time / 1000)}] {l.text}".rstrip() for l in lineas)
            return {"synced": synced, "plain": _lrc_a_texto(synced), "fuente": fuente}
        if isinstance(lineas, str) and lineas.strip():
            return {"synced": None, "plain": lineas.strip(), "fuente": fuente}
    return None


def _letra_otros(cancion, con_tiempos=True):
    """Otros proveedores a través de syncedlyrics (NetEase, Megalobiz, Musixmatch, Genius)."""
    import syncedlyrics
    texto = syncedlyrics.search(f"{cancion.get('titulo') or ''} {cancion.get('artista') or ''}".strip(),
                                providers=["NetEase", "Megalobiz", "Musixmatch", "Genius"])
    texto = _letra_limpiar(texto)
    if not texto:
        return None
    if re.search(r"^\s*\[\d{1,3}:\d{2}", texto, re.M):
        return {"synced": texto, "plain": _lrc_a_texto(texto), "fuente": "syncedlyrics"}
    return {"synced": None, "plain": texto, "fuente": "syncedlyrics"}


def _buscar_letra(cancion, con_tiempos, log=print):
    """
    Busca la letra en 1) LRCLIB, 2) YouTube Music y 3) otros proveedores. Nunca
    lanza: cada fuente que falla se anota en el log y se pasa a la siguiente.
      · Con tiempos (.lrc): sigue buscando si solo encontró la letra sin tiempos
        (y si nadie la tiene con tiempos, devuelve la mejor sin tiempos).
      · Solo letra (.txt): si la letra viene toda junta, sin separar las
        estrofas, prueba la siguiente fuente (YouTube Music casi siempre las
        separa); si ninguna las separa, se queda con la primera.
    Devuelve {'synced', 'plain', 'fuente'} o None.
    """
    reserva = None
    fuentes = [("LRCLIB", _letra_lrclib), ("YouTube Music", _letra_ytmusic),
               ("otros proveedores", _letra_otros)]
    if con_tiempos and cancion.get("video_id"):
        fuentes[0], fuentes[1] = fuentes[1], fuentes[0]
    for nombre, fn in fuentes:
        if reserva and not con_tiempos and fn is _letra_otros:
            break                   # ya hay letra: los demás proveedores tampoco suelen separar estrofas
        try:
            r = fn(cancion, con_tiempos)
        except Exception as e:
            log(f"   · {nombre}: no respondió ({type(e).__name__}: {str(e)[:90]})")
            continue
        if not r or not (r.get("synced") or r.get("plain")):
            log(f"   · {nombre}: sin resultados")
            continue
        if con_tiempos:
            if r.get("synced"):
                return r
            log(f"   · {nombre}: solo la letra sin tiempos; se sigue buscando…")
        else:
            if _letra_tiene_estrofas(_letra_plana(r)):
                return r
            log(f"   · {nombre}: la letra viene sin separar las estrofas; se prueba otra fuente…")
        reserva = reserva or r
    return reserva


def _yt_es_ytmusic(url):
    """True si el enlace es de YouTube Music (music.youtube.com)."""
    return "music.youtube.com" in str(url or "").lower()


def _letra_a_cues(lrc, maximo=8.0):
    """LRC -> [[inicio, fin, texto]] para una pista de subtítulos (cada línea dura hasta la siguiente)."""
    lineas = []
    for linea in (lrc or "").splitlines():
        tiempos = re.findall(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]", linea)
        texto = _LRC_TIEMPO.sub("", linea).strip()
        for mi, se, frac in tiempos:
            lineas.append((int(mi) * 60 + int(se) + (int(frac.ljust(3, "0")[:3]) / 1000 if frac else 0), texto))
    lineas.sort(key=lambda x: x[0])
    cues = []
    for i, (t, texto) in enumerate(lineas):
        if not texto or not texto.strip("♪♫ "):
            continue
        fin = lineas[i + 1][0] if i + 1 < len(lineas) else t + 5
        cues.append([t, max(min(fin, t + maximo), t + 0.5), texto])
    return cues


def _letra_para_incrustar(info, log=print):
    """(letra con tiempos, letra sola) de la canción de un video, o (None, None) si no aparece."""
    cancion = _cancion_desde_info(info or {})
    if not cancion.get("titulo"):
        return None, None
    try:
        r = _buscar_letra(cancion, True, log=log)
    except Exception as e:
        log(f"   · búsqueda de letra fallida: {e}")
        r = None
    if not r:
        return None, None
    synced = _letra_limpiar(r.get("synced") or "") or None
    return synced, (_letra_plana(r) or None)


def _letra_texto_final(resultado, cancion, con_tiempos):
    """(texto, extensión, con_tiempos_real) listo para guardar."""
    synced = _letra_limpiar(resultado.get("synced") or "")
    if con_tiempos and synced:
        cabecera = [f"[ar:{cancion.get('artista') or ''}]", f"[ti:{cancion.get('titulo') or ''}]"]
        if cancion.get("album"):
            cabecera.append(f"[al:{cancion['album']}]")
        if cancion.get("duracion"):
            cabecera.append(f"[length:{int(cancion['duracion']) // 60:02}:{int(cancion['duracion']) % 60:02}]")
        cabecera.append("[re:DEUS MACHINA | TOOLS]")
        cuerpo = [l for l in synced.splitlines() if not re.match(r"^\s*\[[a-zA-Z]+:.*\]\s*$", l)]
        return "\n".join(cabecera + cuerpo).strip() + "\n", ".lrc", True
    plano = _letra_plana(resultado)
    return plano.strip() + "\n", ".txt", False
