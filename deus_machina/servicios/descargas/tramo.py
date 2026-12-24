# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Solo un tramo de un video (p. ej. de 4:00 a 8:00), rápido y exacto.

  · Video: si el sitio lo da en pedacitos (HLS, como casi todo YouTube), se bajan SOLO los que cubren el
    tramo, 4 a la vez. Si no, el video completo con el descargador normal (si pesa menos de 3 GB).
  · Audio: la pista completa con el descargador normal (es liviana) y se corta aquí.
  · Corte exacto: en VP9 y AV1 (lo que YouTube da casi siempre) se recodifica solo el borde (del inicio pedido
    al siguiente cuadro clave) y el resto se copia tal cual: misma calidad y peso, con imagen desde el primer
    cuadro. Se revisa al final; si algo no cuadra (o el video es H.264/H.265, cuyos cuadros B no dejan pegar
    las partes de forma fiable), se recodifica el tramo completo: igual de exacto, con la GPU si hay.

Antes FFmpeg bajaba el tramo con una sola conexión, que YouTube frena (4 minutos tardaban unos 2), y cortaba
copiando: el tramo empezaba en el cuadro clave anterior (sobraban segundos o faltaba la imagen al principio).
"""
import copy
import json
import os
import shutil
import subprocess
import urllib.parse
from fractions import Fraction

from deus_machina.nucleo.ffmpeg import ffmpeg_capacidades, get_startup_info
from deus_machina.nucleo.tiempo import sello
from deus_machina.servicios.descargas.formatos import _yt_extraer_crudo
from deus_machina.servicios.descargas.tarea import EN_CURSO, NARANJA

LIMITE_COMPLETO = 3 * 1024 ** 3     # sin pedacitos, el video completo se baja si pesa menos que esto
A_LA_VEZ = 4                        # pedacitos que se bajan a la vez


class NoSePuede(Exception):
    """El método rápido no aplica a este video: se baja como antes (FFmpeg con el tramo)."""


# --- bajar lo justo ---------------------------------------------------------------------------------
def bajar_tramo(t, ydl, url, crudo, carpeta, nombre, cfg, captura):
    """
    Baja el tramo de cfg (desde/hasta) y deja en 'carpeta' "<nombre>.mkv" (Video) o "<nombre>.flac" (Audio),
    ya cortado exacto, listo para el paso de siempre (convertir al formato pedido). Devuelve la nota para el
    estado final ("" o " · tramo recodificado (GPU)"), o None si no se pudo por este camino (entonces se baja
    como antes). La pausa y la cancelación se propagan.
    """
    trabajo = os.path.join(carpeta, "_dmt_tramo")
    try:
        os.makedirs(trabajo, exist_ok=True)
        info = _analizar(ydl, url, crudo, cfg.modo == "Audio")
        desde = float(cfg.desde or 0)
        hasta = float(cfg.hasta) if cfg.hasta is not None else float(info.get("duration") or 0)
        if hasta <= desde:
            raise NoSePuede("no se sabe dónde termina el video")
        formatos = _audio_en_pedacitos(info, info.get("requested_formats") or [info])
        piezas = []
        for i, f in enumerate(formatos):
            if _detenida(t):
                raise Exception("Detenido por usuario")
            piezas.append((f, *_bajar_pieza(t, ydl, f, info, desde, hasta, os.path.join(trabajo, f"pieza{i}"))))
        captura["info"] = info          # qué se bajó (pistas de audio, idiomas): lo usa el paso de convertir
        t.av.estado("Cortando el tramo exacto...", NARANJA)
        videos = [(r, s0) for f, r, s0 in piezas if f.get("vcodec") not in (None, "none")]
        audios = [(r, s0, f.get("acodec")) for f, r, s0 in piezas
                  if f.get("acodec") not in (None, "none") and (f.get("vcodec") in (None, "none") or len(piezas) == 1)]
        if cfg.modo == "Audio" or not videos:
            if not audios:
                raise NoSePuede("no llegó el audio")
            cortar_audio(t, audios[0], desde, hasta, os.path.join(carpeta, f"{nombre}.flac"))
            return ""
        return cortar_exacto(t, videos[0], audios, desde, hasta, os.path.join(carpeta, f"{nombre}.mkv"),
                             trabajo, cfg.contenedor, cfg.codec)
    except NoSePuede as e:
        print(f"[Tramo] Se baja como antes (con FFmpeg): {e}")
        return None
    except Exception as e:
        if _detenida(t) or "detenido por usuario" in str(e).lower():
            raise
        print(f"[Tramo] El método rápido falló ({str(e)[:160]}): se baja como antes (con FFmpeg).")
        return None
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)


def _detenida(t):
    return bool(t.cancel_flag) or t.status != EN_CURSO


def _analizar(ydl, url, crudo, solo_audio):
    """La info con los formatos ya elegidos (sin bajar nada). Reutiliza el análisis hecho, si lo hay."""
    if crudo is None:
        crudo = _yt_extraer_crudo(ydl, url, solo_audio)
    return ydl.process_ie_result(copy.deepcopy(crudo), download=False)


def _audio_en_pedacitos(info, formatos):
    """
    YouTube: si el audio elegido es un archivo entero, se cambia por la MISMA pista (mismo idioma) en pedacitos
    (HLS 234, AAC de calidad alta): así se baja solo lo del tramo y no lo frena YouTube, que limita las descargas
    de archivo entero cuando yt-dlp no logra resolver su reto ("n challenge"). La info queda con lo que se baja.
    """
    if "youtube" not in str(info.get("extractor_key") or info.get("extractor") or "").lower():
        return formatos
    salida, cambio = [], False
    for f in formatos:
        solo_audio = f.get("vcodec") in (None, "none") and f.get("acodec") not in ("none",)
        if solo_audio and (f.get("protocol") or "") in ("https", "http"):
            original = (f.get("language_preference") or 0) >= 10
            otro = next((h for h in info.get("formats") or [] if str(h.get("format_id", "")).split("-")[0] == "234"
                         and (h.get("protocol") or "").startswith("m3u8") and h.get("vcodec") in (None, "none")
                         and h.get("language") == f.get("language")
                         and ((h.get("language_preference") or 0) >= 10) == original), None)
            if otro is not None:
                f, cambio = dict(otro, acodec=otro.get("acodec") or "aac"), True
        salida.append(f)
    if cambio and info.get("requested_formats"):
        info["requested_formats"] = salida
    return salida


def _bajar_pieza(t, ydl, f, info, desde, hasta, base):
    """Un formato: los pedacitos del tramo (HLS) o el archivo completo. Devuelve (ruta, segundo en que empieza)."""
    protocolo = f.get("protocol") or ""
    if protocolo in ("m3u8_native", "m3u8"):
        return _bajar_fragmentos(t, ydl, f, info, desde, hasta, base)
    if protocolo not in ("https", "http"):
        raise NoSePuede(f"formato {f.get('format_id')} por {protocolo or '?'}")
    es_video = f.get("vcodec") not in (None, "none")
    if es_video:
        peso = _peso_estimado(f, info.get("duration"))
        if peso is None or peso > LIMITE_COMPLETO:
            raise NoSePuede("el video completo pesa demasiado (o no se sabe cuánto)" if peso else "no se sabe cuánto pesa")
    t.av.estado("Bajando el tramo (video completo)..." if es_video else "Bajando el audio...")
    ruta = f"{base}.{f.get('ext') or 'bin'}"
    ydl.dl(ruta, dict(f, id=info.get("id"), title=info.get("title")))
    if not os.path.isfile(ruta):
        raise NoSePuede("no quedó el archivo")
    return ruta, 0.0


def _peso_estimado(f, duracion):
    peso = f.get("filesize") or f.get("filesize_approx")
    if not peso and f.get("tbr") and duracion:
        peso = f["tbr"] * 1000 / 8 * duracion
    if not peso and duracion and duracion <= 3600:
        return 0            # sin dato, pero el video dura menos de una hora: se baja
    return peso


def segmentos_del_tramo(lista, url_lista, desde, hasta):
    """
    De una lista HLS (texto): (init, [(inicio, duración, url)], inicio del primero) con los pedacitos que cubren
    [desde, hasta) y uno más de cada lado (para que los bordes se puedan decodificar). NoSePuede si no es una
    lista simple (cifrada, por rangos de bytes o una lista de listas).
    """
    if "#EXT-X-STREAM-INF" in lista:
        raise NoSePuede("lista de listas")
    if "#EXT-X-BYTERANGE" in lista:
        raise NoSePuede("pedacitos por rangos de bytes")
    init, segs, inicio, dur = None, [], 0.0, None
    for linea in lista.splitlines():
        linea = linea.strip()
        if linea.startswith("#EXT-X-KEY") and "METHOD=NONE" not in linea:
            raise NoSePuede("pedacitos cifrados")
        if linea.startswith("#EXT-X-MAP"):
            if "BYTERANGE" in linea or 'URI="' not in linea:
                raise NoSePuede("inicio por rango de bytes")
            init = urllib.parse.urljoin(url_lista, linea.split('URI="', 1)[1].split('"', 1)[0])
        elif linea.startswith("#EXTINF:"):
            dur = float(linea[8:].split(",")[0])
        elif linea and not linea.startswith("#") and dur is not None:
            segs.append((inicio, dur, urllib.parse.urljoin(url_lista, linea)))
            inicio += dur
            dur = None
    if not segs:
        raise NoSePuede("lista vacía")
    dentro = [i for i, (s, d, _u) in enumerate(segs) if s + d > desde and s < hasta]
    if not dentro:
        raise NoSePuede("el tramo cae fuera del video")
    i0, i1 = max(0, dentro[0] - 1), min(len(segs) - 1, dentro[-1] + 1)
    return init, segs[i0:i1 + 1], segs[i0][0]


def _bajar_fragmentos(t, ydl, f, info, desde, hasta, base):
    """Solo los pedacitos HLS del tramo, varios a la vez, con el descargador de pedacitos de yt-dlp."""
    from yt_dlp.networking import Request
    t.av.estado("Bajando el tramo...")
    lista = ydl.urlopen(Request(f["url"], headers=f.get("http_headers") or {})).read().decode("utf-8", "replace")
    init, segs, s0 = segmentos_del_tramo(lista, f["url"], desde, hasta)
    ext = "mp4" if init else "ts"
    fragmentos = ([{"url": init}] if init else []) + [{"url": u, "duration": d} for _s, d, u in segs]
    fmt = {k: v for k, v in f.items() if k not in ("manifest_url", "fragment_base_url", "fragments", "is_dash_periods")}
    fmt.update(protocol="http_dash_segments", fragments=fragmentos, ext=ext, id=info.get("id"), title=info.get("title"))
    ruta = f"{base}.{ext}"
    antes = ydl.params.get("concurrent_fragment_downloads")
    ydl.params["concurrent_fragment_downloads"] = A_LA_VEZ
    try:
        ydl.dl(ruta, fmt)
    finally:
        if antes is None:
            ydl.params.pop("concurrent_fragment_downloads", None)
        else:
            ydl.params["concurrent_fragment_downloads"] = antes
    if not os.path.isfile(ruta):
        raise NoSePuede("no quedó el archivo de pedacitos")
    return ruta, s0


# --- FFmpeg ------------------------------------------------------------------------------------------
def _sondear(args, timeout=300):
    r = subprocess.run(["ffprobe", "-v", "error", *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, startupinfo=get_startup_info(),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stdout


def _correr(t, cmd, cwd=None):
    """FFmpeg que se corta si la descarga se pausa o cancela. Devuelve (código, últimas líneas)."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", cwd=cwd, startupinfo=get_startup_info(),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    t.process_handle = proc
    ultimas = []
    try:
        for linea in proc.stdout:
            if _detenida(t):
                proc.kill()
                proc.wait()
                raise Exception("Detenido por usuario")
            if linea.strip():
                ultimas.append(linea.strip())
                del ultimas[:-12]
        proc.wait()
    finally:
        t.process_handle = None
    return proc.returncode, ultimas


def _datos(ruta, flujo="v:0"):
    j = json.loads(_sondear(["-select_streams", flujo, "-show_entries",
                             "stream=codec_name,profile,pix_fmt,width,height,r_frame_rate,time_base,color_range,"
                             "color_space,color_transfer,color_primaries,field_order:format=start_time,duration",
                             "-of", "json", ruta]) or "{}")
    s = (j.get("streams") or [{}])[0]
    fmt = j.get("format") or {}
    try:
        fps = Fraction(s.get("r_frame_rate") or "0/1")
    except (ValueError, ZeroDivisionError):
        fps = Fraction(0)
    return {"codec": s.get("codec_name"), "perfil": s.get("profile"), "pix_fmt": s.get("pix_fmt") or "",
            "fps": fps, "tb": s.get("time_base") or "", "entrelazado": (s.get("field_order") or "progressive")
            not in ("progressive", "unknown"), "color": {k: s.get(k) for k in ("color_range", "color_space",
                                                                                   "color_transfer", "color_primaries")},
            "inicio": float(fmt.get("start_time") or 0), "dur": float(fmt.get("duration") or 0)}


def _paquetes(ruta):
    """[(segundo, ¿cuadro clave?)] del video, en orden de presentación."""
    salida = []
    for linea in _sondear(["-select_streams", "v:0", "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", ruta]).split():
        campos = linea.split(",")
        try:
            salida.append((float(campos[0]), "K" in (campos[1] if len(campos) > 1 else "")))
        except ValueError:
            continue
    salida.sort()
    return salida


def _colores(dv):
    args = []
    for clave, opcion in (("color_range", "-color_range"), ("color_space", "-colorspace"),
                          ("color_transfer", "-color_trc"), ("color_primaries", "-color_primaries")):
        valor = dv["color"].get(clave)
        if valor and valor not in ("unknown", "reserved"):
            args += [opcion, valor]
    return args


def _igual_al_original(dv, caps):
    """Cómo recodificar el borde para que quede igual al resto (mismo códec y bits) o None si no se puede."""
    diez = "10" in dv["pix_fmt"]
    if dv["pix_fmt"] not in ("yuv420p", "yuv420p10le") or dv["entrelazado"]:
        return None
    pix = ["-pix_fmt", dv["pix_fmt"]]
    # H.264 / H.265 no: con cuadros B y GOP abiertos, pegar un borde recodificado daba cuadros con el mismo
    # tiempo o referencias perdidas (lo detectaba la revisión). Esos van directo al tramo completo recodificado.
    if dv["codec"] == "vp9":
        return ["-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4", "-row-mt", "1", "-crf", "18", "-b:v", "0",
                "-profile:v", "2" if diez else "0", *pix]
    if dv["codec"] == "av1" and "libsvtav1" in caps.get("encoders", ()):
        return ["-c:v", "libsvtav1", "-preset", "8", "-crf", "22", *pix]
    return None


def _recodificar_todo(dv, caps, codec_pref):
    """Para el tramo completo (si el corte por bordes no se puede): GPU si hay, si no CPU. Conserva los 10 bits."""
    diez = "10" in dv["pix_fmt"]
    hevc = diez or codec_pref == "h265"
    nvenc = caps.get("nvenc") or {}
    if hevc:
        if nvenc.get("hevc_nvenc") is not None:
            return ["-c:v", "hevc_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "21", "-b:v", "0",
                    "-pix_fmt", "p010le" if diez else "yuv420p"], "GPU"
        return ["-c:v", "libx265", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p10le" if diez else "yuv420p",
                "-x265-params", "log-level=error"], "CPU"
    if nvenc.get("h264_nvenc") is not None:
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"], "GPU"
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"], "CPU"


def _args_audio(contenedor, codec):
    """(códec, kbps) del audio del tramo: AAC para MP4 (el paso de convertir lo copia tal cual); Opus si ya lo era."""
    if contenedor == "MP4" or "opus" not in str(codec or ""):
        return "aac", "192k"
    return "libopus", "160k"


def _en_archivo(ruta, s0, x):
    """Segundo 'x' del video original, en el tiempo del archivo (que empieza en s0)."""
    inicio = _datos(ruta)["inicio"]
    # El fMP4 de YouTube trae el tiempo del video original; un .ts o un archivo completo empiezan en s0
    return x if abs(inicio - s0) < 2.0 and s0 > 0 else inicio + (x - s0)


def cortar_audio(t, audio, desde, hasta, salida):
    """Modo Audio: el tramo exacto, en FLAC (sin pérdida): el paso de convertir lo pasa al formato pedido."""
    ruta, s0, _codec = audio
    ini = _en_archivo(ruta, s0, desde)
    inicio_archivo = _datos(ruta)["inicio"]
    codigo, ultimas = _correr(t, ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-ss", sello(max(0.0, ini - inicio_archivo)),
                                  "-i", ruta, "-t", sello(hasta - desde), "-map", "0:a:0", "-vn", "-c:a", "flac", salida])
    if codigo != 0 or not os.path.isfile(salida):
        raise NoSePuede(f"no se pudo cortar el audio: {' | '.join(ultimas[-2:])[:160]}")


def cortar_exacto(t, video, audios, desde, hasta, salida, trabajo, contenedor="MP4", codec_pref="h264"):
    """
    Deja en 'salida' (.mkv) el tramo [desde, hasta) con imagen desde el primer cuadro: recodifica solo los bordes
    y copia el resto; si al revisar algo no cuadra, recodifica el tramo completo. video: (ruta, s0); audios:
    [(ruta, s0, códec)]. Devuelve una nota para el estado final ("" si salió con el corte por bordes).
    """
    from deus_machina.servicios.video import _vid_cuadros_y_duracion, _vid_unir_revisar
    ruta_v, s0_v = video
    dv = _datos(ruta_v)
    if not dv["fps"]:
        raise NoSePuede("no se sabe a cuántos cuadros por segundo va")
    pk = _paquetes(ruta_v)
    if not pk:
        raise NoSePuede("el video bajado no tiene cuadros")
    cuadro = float(1 / dv["fps"])
    eps = cuadro / 2
    inicio = dv["inicio"]
    d = _en_archivo(ruta_v, s0_v, desde)
    fin_archivo = pk[-1][0] + cuadro
    e = min(_en_archivo(ruta_v, s0_v, hasta), fin_archivo)

    def _contar(a, b):
        return sum(1 for p, _k in pk if a - eps <= p < b - eps)

    def rel(x):
        return sello(max(0.0, x - inicio))

    esperados = _contar(d, e)
    claves = [p for p, k in pk if k]
    k1 = next((p for p in claves if p >= d - eps), None)
    caps = ffmpeg_capacidades()
    igualar = _igual_al_original(dv, caps)
    piezas = []         # (tipo, desde, hasta, cuadros): "recodificar" (el borde) o "copiar" (el resto)
    if igualar is not None and k1 is not None and k1 < e - eps:
        if k1 - d > eps:
            piezas.append(("recodificar", d, k1, _contar(d, k1)))
        # VP9 y AV1 no reordenan cuadros: el final se puede cortar copiando, en cualquier cuadro
        piezas.append(("copiar", k1, e, _contar(k1, e)))
    escala = dv["tb"].split("/")[-1] if "/" in dv["tb"] else ""

    if piezas and sum(p[3] for p in piezas) == esperados:
        partes, cuadros, duraciones, recodificadas = [], [], [], set()
        for i, (tipo, a, b, n) in enumerate(piezas):
            parte = os.path.join(trabajo, f"parte_{i}.mp4")
            if tipo == "recodificar":
                recodificadas.add(i)
                cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-ss", rel(a), "-i", ruta_v, "-map", "0:v:0", "-an", "-sn",
                       "-frames:v", str(n), *igualar, *_colores(dv)]
            else:
                # Copia desde el cuadro clave exacto (se descarta lo de antes sin decodificar)
                cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-i", ruta_v, "-map", "0:v:0", "-an", "-sn",
                       "-ss", rel(a - min(eps, 0.0005)), "-frames:v", str(n), "-c:v", "copy"]
            # Todas las partes con la misma escala de tiempo del original: así se pegan sin saltos
            cmd += (["-video_track_timescale", escala] if escala.isdigit() else []) + [parte]
            codigo, ultimas = _correr(t, cmd)
            n_real, dur = _vid_cuadros_y_duracion(parte) if codigo == 0 else (0, 0.0)
            if codigo != 0 or n_real != n:
                print(f"[Tramo] El borde {i + 1} no salió ({n_real} de {n} cuadros; {' | '.join(ultimas[-2:])[:160]}).")
                partes = None
                break
            partes.append(parte)
            cuadros.append(n)
            duraciones.append(dur)
        if partes:
            lista = os.path.join(trabajo, "partes.txt")
            with open(lista, "w", encoding="utf-8", newline="\n") as f:
                for parte, dur in zip(partes, duraciones):
                    f.write(f"file '{os.path.basename(parte)}'\nduration {dur:.6f}\n")
            cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-f", "concat", "-safe", "0", "-i", lista,
                   *_entradas_audio(audios, desde, sum(duraciones)), "-map", "0:v:0",
                   *_mapas_audio(audios, contenedor), "-c:v", "copy", "-t", sello(sum(duraciones)), salida]
            codigo, ultimas = _correr(t, cmd, cwd=trabajo)
            if codigo == 0:
                problema = _vid_unir_revisar(salida, cuadros, duraciones, recodificadas, bool(audios))
                if not problema:
                    return ""
                print(f"[Tramo] El corte por bordes no quedó bien ({problema}): se recodifica el tramo completo.")
            else:
                print(f"[Tramo] No se pudo juntar el tramo ({' | '.join(ultimas[-2:])[:160]}): se recodifica completo.")
    elif igualar is None:
        print(f"[Tramo] {dv['codec']} {dv['perfil']} {dv['pix_fmt']}: se recodifica el tramo completo (exacto).")

    # --- Plan B: el tramo completo recodificado (exacto igual, un poco más lento y pesado) ---
    args, donde = _recodificar_todo(dv, caps, codec_pref)
    t.av.estado(f"Recodificando el tramo exacto ({donde})...", NARANJA)
    largo = esperados * cuadro
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-ss", rel(d), "-i", ruta_v, *_entradas_audio(audios, desde, largo),
           "-map", "0:v:0", *_mapas_audio(audios, contenedor), "-frames:v", str(esperados), *args, *_colores(dv),
           "-t", sello(largo), salida]
    codigo, ultimas = _correr(t, cmd)
    if codigo != 0 or not os.path.isfile(salida):
        raise Exception(f"No se pudo cortar el tramo: {' | '.join(ultimas[-2:])[:120]}")
    return f" · tramo recodificado ({donde})"


def _entradas_audio(audios, desde, largo):
    """Cada pista de audio, desde el segundo pedido y del largo exacto de la imagen (se recodifica: corte justo)."""
    entradas = []
    for ruta, s0, _codec in audios:
        ini = _en_archivo(ruta, s0, desde)
        inicio_archivo = _datos(ruta)["inicio"]
        entradas += ["-ss", sello(max(0.0, ini - inicio_archivo)), "-t", sello(largo), "-i", ruta]
    return entradas


def _mapas_audio(audios, contenedor):
    mapas = []
    for n, (_ruta, _s0, codec) in enumerate(audios):
        nombre, kbps = _args_audio(contenedor, codec)
        mapas += ["-map", f"{n + 1}:a:0", f"-c:a:{n}", nombre, f"-b:a:{n}", kbps]
    return mapas
