# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Lo que se le hace al archivo después de bajarlo: conversión, metadatos, subtítulos y carátula."""
import base64
import os
import re
import shutil
import subprocess
import time
import urllib.request

from deus_machina.nucleo.carga import MP4, yt_dlp
from deus_machina.nucleo.ffmpeg import get_audio_bitrate, get_duration, get_startup_info
from deus_machina.servicios.descargas.idiomas import _idioma_iso3, _idioma_nombre
from deus_machina.servicios.descargas.letras import _letra_a_cues
from deus_machina.servicios.descargas.subtitulos import (_SUBS_EXTS, _subs_escribir, _yt_subtitulos_descargados)
from deus_machina.servicios.descargas.ytdlp import _yt_opts_robustos
from deus_machina.servicios.subs_tiempos import quitar_cortes, recortar_cues
from deus_machina.servicios.video import _vid_linea_error


def anio_de(info, es_musica):
    """Música: release_year → release_date (nunca upload_date). Video: también upload_date."""
    anio = str(info.get("release_year") or "")[:4] or (info.get("release_date") or "")[:4]
    if not anio and not es_musica:
        anio = (info.get("upload_date") or "")[:4]
    return anio


def mejor_miniatura(info, es_musica=False):
    """
    YouTube Music: la cuadrada (la carátula de álbum), que es la miniatura "oficial" correcta.
    Cualquier otra: la que el propio extractor de yt-dlp ya resolvió (info['thumbnail']).
    """
    miniaturas = info.get("thumbnails") or []
    if es_musica:
        def _puntaje(t):
            w, h = t.get("width"), t.get("height")
            if w and h:
                return (abs(w / h - 1.0), -w)
            # Sin medidas: una pista en la propia URL (googleusercontent.com: "=wN-hN"), cuadrada si coinciden
            m = re.search(r"[=-]w(\d+)-h(\d+)", t.get("url", ""))
            if m and m.group(1) == m.group(2):
                return (0.0, -int(m.group(1)))
            return (999.0, 0)
        candidatas = [t for t in miniaturas if t.get("url")]
        if candidatas:
            return min(candidatas, key=_puntaje)["url"]
    if info.get("thumbnail"):
        return info["thumbnail"]
    validas = [t for t in miniaturas if t.get("url")]
    if validas:
        return max(validas, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))["url"]
    return ""


def armar_metadatos(info, titulo_defecto="", url=""):
    """
    Música solo si es de YouTube/YouTube Music y yt-dlp encontró campos de música: TikTok también
    rellena 'track'/'artist' con el audio de fondo, y ahí el recorte cuadrado deformaría la miniatura.
    """
    extractor = (info.get("extractor_key") or info.get("extractor") or "").lower()
    urls = (url or "", info.get("webpage_url") or "", info.get("original_url") or "")
    es_musica = "youtube" in extractor and (bool(info.get("track") or info.get("artist"))
                                            or any("music.youtube.com" in u for u in urls))
    anio = anio_de(info, es_musica)
    miniatura = mejor_miniatura(info, es_musica)
    if es_musica:
        return {"title": info.get("track") or info.get("title", ""), "artist": info.get("artist") or info.get("uploader", ""),
                "album": info.get("album", ""), "track": str(info.get("track_number") or ""), "date": anio,
                "_thumbnail": miniatura, "_is_music": True}
    return {"title": titulo_defecto or info.get("title", ""), "artist": info.get("uploader") or info.get("channel", ""),
            "date": anio, "_thumbnail": miniatura, "_is_music": False}


def bajar_miniatura(url, destino, recorte_cuadrado=False):
    """
    La deja como JPEG real en 'destino'. La URL "oficial" casi nunca es un .jpg de verdad (WebP o algo
    genérico): sin normalizarla con FFmpeg, el muxer la rechaza aunque el archivo se llame .jpg.
    recorte_cuadrado (YouTube Music): YouTube suele entregar solo miniaturas 16:9, así que la carátula
    cuadrada se saca recortando al centro.
    """
    crudo = destino + ".raw"
    bajada = False
    try:
        opts = {"quiet": True, "no_warnings": True}
        opts.update(_yt_opts_robustos())
        with yt_dlp.YoutubeDL(opts) as ydl:
            datos = ydl.urlopen(url).read()
        with open(crudo, "wb") as f:
            f.write(datos)
        bajada = True
    except Exception as e:
        print(f"[Thumb] Error descargando (nativo yt-dlp): {e}")
        try:
            urllib.request.urlretrieve(url, crudo)
            bajada = True
        except Exception as e2:
            print(f"[Thumb] Error descargando (fallback urllib): {e2}")
    if not bajada:
        return False
    try:
        cmd = ["ffmpeg", "-y", "-i", crudo]
        if recorte_cuadrado:
            cmd.extend(["-vf", "crop='min(iw,ih)':'min(iw,ih)'"])
        cmd.extend(["-frames:v", "1", destino])
        subprocess.run(cmd, startupinfo=get_startup_info(), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        print(f"[Thumb] Error normalizando a JPEG: {e}")
        return False
    finally:
        try:
            os.remove(crudo)
        except OSError:
            pass


def etiquetar_letra(ruta, ext, texto):
    """Guarda la letra en la etiqueta del archivo (USLT en MP3, ©lyr en M4A/MP4, LYRICS en OPUS)."""
    try:
        if ext == "mp3":
            from mutagen.id3 import ID3, USLT, ID3NoHeaderError
            try:
                tags = ID3(ruta)
            except ID3NoHeaderError:
                tags = ID3()
            tags.delall("USLT")
            tags.add(USLT(encoding=3, lang="und", desc="", text=texto))
            tags.save(ruta, v2_version=3)
        elif ext in ("m4a", "mp4"):
            archivo = MP4(ruta)
            archivo["\xa9lyr"] = [texto]
            archivo.save()
        elif ext == "opus":
            from mutagen.oggopus import OggOpus
            archivo = OggOpus(ruta)
            archivo["LYRICS"] = [texto]
            archivo.save()
        else:
            return False
        return True
    except Exception as e:
        print(f"[Letra] No se pudo guardar la letra en el archivo (no fatal): {e}")
        return False


def _comando_audio(contenedor, modo_audio, codec, entrada):
    """El códec de salida en modo Audio: se copia lo que ya es compatible en vez de recodificar."""
    if contenedor == "MP3":
        return {"original": ["-acodec", "libmp3lame", "-q:a", "2"], "optimized": ["-acodec", "libmp3lame", "-q:a", "4"],
                "standard": ["-acodec", "libmp3lame", "-q:a", "5"]}.get(
            modo_audio, ["-acodec", "libmp3lame", "-b:a", "64k", "-ar", "22050", "-ac", "1"])
    if contenedor == "M4A":
        if modo_audio in ("original", "optimized") and "aac" in codec:
            return ["-acodec", "copy"]
        if modo_audio == "original":
            kbps = get_audio_bitrate(entrada)
            return ["-c:a", "aac", "-b:a", "192k" if kbps <= 192 else "256k" if kbps <= 256 else "320k"]
        return {"optimized": ["-c:a", "aac", "-b:a", "192k"], "standard": ["-c:a", "aac", "-b:a", "128k"]}.get(
            modo_audio, ["-c:a", "aac", "-b:a", "64k", "-ar", "22050", "-ac", "1"])
    if contenedor == "OPUS":
        if modo_audio in ("original", "optimized") and "opus" in codec:
            return ["-acodec", "copy"]
        if modo_audio in ("original", "optimized"):
            return ["-acodec", "libopus", "-b:a", "128k"]
        if modo_audio == "standard":
            return ["-acodec", "libopus", "-b:a", "96k"]
        return ["-acodec", "libopus", "-b:a", "32k", "-ac", "1"]
    if contenedor == "WAV":
        return ["-acodec", "pcm_s16le"]
    return ["-acodec", "libmp3lame", "-q:a", "2"]


def _incrustar_caratula(t, temp_dir, salida, ext, meta):
    """Paso aparte y no fatal: si falla, el archivo queda igual, sin carátula."""
    portada = os.path.join(temp_dir, "_cover.jpg")
    temporal = os.path.join(temp_dir, f"_dmt_cover.{ext}")
    if not bajar_miniatura(meta["_thumbnail"], portada, recorte_cuadrado=bool(meta.get("_is_music"))):
        raise ValueError("No se pudo descargar la thumbnail")
    if ext == "opus":
        # OGG/Opus no usa "attached_pic" (eso es de mp4/mov/m4a): su estándar es METADATA_BLOCK_PICTURE
        from mutagen.flac import Picture
        from mutagen.oggopus import OggOpus
        with open(portada, "rb") as f:
            imagen = f.read()
        pic = Picture()
        pic.type = 3
        pic.mime = "image/jpeg"
        pic.data = imagen
        tags = OggOpus(salida)
        tags["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        tags.save()
        return
    cmd = ["ffmpeg", "-y", "-i", salida, "-i", portada]
    if ext == "mp3":
        cmd.extend(["-map", "0:0", "-map", "1:0", "-c", "copy", "-id3v2_version", "3",
                    "-metadata:s:v", "title=Album cover", "-metadata:s:v", "comment=Cover (front)"])
    elif ext == "m4a":
        cmd.extend(["-map", "0:a", "-map", "1:v", "-c", "copy", "-disposition:v:0", "attached_pic"])
    elif ext == "mp4":
        cmd.extend(["-map", "0", "-map", "1", "-c", "copy", "-disposition:v:1", "attached_pic"])
    elif ext == "mkv":
        # MKV: como adjunto "cover.jpg" (así la muestran VLC, MPC, Kodi y las miniaturas del Explorador)
        cmd = ["ffmpeg", "-y", "-i", salida, "-map", "0", "-c", "copy", "-attach", portada,
               "-metadata:s:t", "mimetype=image/jpeg", "-metadata:s:t", "filename=cover.jpg"]
    else:
        raise ValueError(f"Carátula no soportada para .{ext}")
    cmd.append(temporal)
    # Con process_handle, "Cancelar" también detiene este paso
    proceso = subprocess.Popen(cmd, startupinfo=get_startup_info(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t.process_handle = proceso
    try:
        _salida, errores = proceso.communicate()
    finally:
        t.process_handle = None
    if proceso.returncode != 0:
        lineas = [l.strip() for l in (errores or b"").decode("utf-8", "replace").splitlines() if l.strip()]
        raise RuntimeError(f"FFmpeg código {proceso.returncode}: {_vid_linea_error(lineas) if lineas else 'sin detalle'}")
    os.replace(temporal, salida)


def convertir(*, t, temp_dir, final_path, ext_final, modo, contenedor, modo_audio, embed_meta, meta, debe_abortar,
              al_avance=None, al_caratula=None, letra=None, pistas_audio=None, tramo=None, cortes=None):
    """
    Paso compartido entre la descarga individual y cada elemento de una lista: localiza lo bajado, arma
    el comando de FFmpeg copiando lo que ya es compatible, lo corre avisando con al_avance(fraccion,
    solo_copia) e incrusta la carátula si corresponde. Devuelve True si el archivo final quedó listo,
    False si se abortó. Se arma DENTRO de temp_dir y solo se mueve al final cuando está completo: si se
    cancela a medias, en la carpeta de destino nunca queda un archivo corrupto.
    tramo=(desde, hasta): se bajó solo eso; cortes=[(inicio, fin)]: se le quitaron esos trozos (patrocinios). Los
    tiempos de la letra son los de la canción completa y se ajustan aquí.
    """
    archivos = [f for f in os.listdir(temp_dir)
                if os.path.isfile(os.path.join(temp_dir, f)) and not f.endswith((".part", ".ytdl", ".json"))
                and not f.lower().endswith(_SUBS_EXTS) and not f.startswith(("_dmt_", "_cover"))]
    if not archivos:
        raise Exception("Error interno: Archivo no encontrado.")
    archivos.sort(key=lambda f: os.path.getsize(os.path.join(temp_dir, f)), reverse=True)
    entrada = os.path.join(temp_dir, archivos[0])

    # Códec de cada pista de audio de la fuente (hay varias si se pidieron doblajes)
    codec = "unknown"
    codecs_audio = []
    try:
        codecs_audio = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name",
             "-of", "default=noprint_wrappers=1:nokey=1", entrada], startupinfo=get_startup_info()).decode().lower().split()
        codec = codecs_audio[0] if codecs_audio else "unknown"
    except Exception:
        pass
    varias_pistas = modo != "Audio" and len(codecs_audio) >= 2
    duracion = get_duration(entrada)
    if not duracion or duracion <= 0:
        duracion = 1

    cmd = ["ffmpeg", "-y", "-i", entrada]
    if modo == "Audio":
        cmd.append("-vn")
        cmd.extend(_comando_audio(contenedor, modo_audio, codec, entrada))
    elif contenedor == "MP4":
        if "aac" in codec and all("aac" in c for c in codecs_audio):
            cmd.extend(["-c:v", "copy", "-c:a", "copy", "-bsf:a", "aac_adtstoasc"])
        else:
            cmd.extend(["-c:v", "copy", "-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.extend(["-c", "copy"])

    if embed_meta and meta:
        for clave, valor in meta.items():
            if not clave.startswith("_") and valor:
                cmd.extend(["-metadata", f"{clave}={valor}"])

    # Pistas de audio (Configuración): sin -map, FFmpeg dejaría solo una
    mapas_audio = ["-map", "0:v:0", "-map", "0:a"] if varias_pistas else []
    if modo != "Audio" and pistas_audio and len(pistas_audio) == len(codecs_audio):
        for n, (idioma, original) in enumerate(pistas_audio):
            if not idioma:
                continue
            iso3 = _idioma_iso3(idioma)
            if iso3:
                cmd.extend([f"-metadata:s:a:{n}", f"language={iso3}"])
            nombre_pista = _idioma_nombre(idioma) + (" (original)" if original else "")
            cmd.extend([f"-metadata:s:a:{n}", f"title={nombre_pista}"])
            if ext_final in ("mp4", "m4a", "mov"):
                # En MP4 los reproductores muestran este nombre (el 'title' no se guarda)
                cmd.extend([f"-metadata:s:a:{n}", f"handler_name={nombre_pista}"])
        if varias_pistas:
            for n in range(len(codecs_audio)):
                cmd.extend([f"-disposition:a:{n}", "default" if n == 0 else "0"])
    cmd[4:4] = mapas_audio

    # Letra sola en la etiqueta del MKV (MP3/M4A/MP4/OPUS la reciben al final, con mutagen)
    if letra and letra[1] and ext_final == "mkv":
        cmd.extend(["-metadata", f"LYRICS={letra[1]}"])

    salida = os.path.join(temp_dir, f"_dmt_salida.{ext_final}")
    cmd.append(salida)
    solo_copia = "copy" in cmd

    # Subtítulos (Configuración): pistas seleccionables, no pegadas a la imagen
    cmd_subs = None
    subs = _yt_subtitulos_descargados(temp_dir) if modo != "Audio" else []
    # Letra con tiempos (YouTube Music): va como una pista más, "Letra"
    if letra and letra[0] and modo != "Audio":
        ruta_letra = os.path.join(temp_dir, "_dmt_letra.srt")
        try:
            cues = _letra_a_cues(letra[0])
            if tramo:
                cues = recortar_cues(cues, *tramo)
            elif cortes:
                cues = quitar_cortes(cues, cortes)
            if cues and _subs_escribir(cues, ".srt", ruta_letra):
                subs = list(subs) + [(ruta_letra, "und", "Letra")]
        except Exception as e:
            print(f"[Letra] No se pudo preparar la pista de letra (no fatal): {e}")
    if subs:
        entradas, mapas_subs, opciones = [], [], []
        for n, (ruta_sub, idioma3, titulo_sub) in enumerate(subs):
            entradas += ["-i", ruta_sub]
            mapas_subs += ["-map", f"{n + 1}:0"]
            opciones += [f"-metadata:s:s:{n}", f"language={idioma3}", f"-metadata:s:s:{n}", f"title={titulo_sub}",
                         f"-disposition:s:{n}", "0"]
            if ext_final == "mp4":
                opciones += [f"-metadata:s:s:{n}", f"handler_name={titulo_sub}"]
        opciones += ["-c:s", "mov_text" if ext_final == "mp4" else "srt"]
        # Primero el video y el audio; después los subtítulos
        mapas = [] if mapas_audio else ["-map", "0:v:0", "-map", "0:a:0?"]
        cmd_subs = cmd[:4] + entradas + mapas + cmd[4:-1] + mapas_subs + opciones + [cmd[-1]]

    def _borrar(*rutas):
        for r in rutas:
            try:
                if r and os.path.exists(r):
                    os.remove(r)
            except OSError:
                pass

    def _correr(comando):
        """Corre FFmpeg mostrando el avance. Devuelve (abortado, código, últimas líneas)."""
        proceso = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                   encoding="utf-8", errors="ignore", startupinfo=get_startup_info())
        t.process_handle = proceso
        abortado = False
        ultimas = []
        for linea in proceso.stdout:
            if debe_abortar():
                proceso.kill()
                abortado = True
                break
            if linea.strip():
                ultimas.append(linea.strip())
                del ultimas[:-12]
            m = re.search(r"time=(\d+):(\d+):(\d+\.\d+)", linea)
            if m and al_avance:
                h, mi, s = m.groups()
                al_avance(min(1.0, (int(h) * 3600 + int(mi) * 60 + float(s)) / duracion), solo_copia)
        proceso.wait()
        t.process_handle = None
        return abortado, proceso.returncode, ultimas

    abortado, codigo, ultimas = _correr(cmd_subs or cmd)
    # Si los subtítulos no se pudieron incrustar, el video se guarda igual sin ellos
    if cmd_subs and not abortado and not debe_abortar() and (codigo != 0 or not os.path.exists(salida)):
        print(f"[Subtítulos] No se pudieron incrustar ({_vid_linea_error(ultimas)[:80]}); se guarda sin subtítulos.")
        _borrar(salida)
        abortado, codigo, ultimas = _correr(cmd)

    if abortado or debe_abortar():
        _borrar(salida)
        return False
    if codigo != 0 or not os.path.exists(salida):
        _borrar(salida)
        raise Exception(f"FFmpeg falló: {_vid_linea_error(ultimas)[:60]}")

    if embed_meta and meta and meta.get("_thumbnail"):
        try:
            if al_caratula:
                al_caratula()
            _incrustar_caratula(t, temp_dir, salida, ext_final, meta)
        except Exception as e:
            if not debe_abortar():
                print(f"[Metadatos] Carátula omitida (no fatal): {str(e)[:200]}")
                t.nota(" · sin carátula")
            _borrar(os.path.join(temp_dir, "_cover.jpg"), os.path.join(temp_dir, f"_dmt_cover.{ext_final}"))

    # Cancelado mientras se incrustaba la carátula: no se entrega nada
    if debe_abortar():
        _borrar(salida)
        return False

    # Letra (YouTube Music, modo Video): en la etiqueta de letra del MP4
    if letra and letra[1] and modo != "Audio" and ext_final == "mp4":
        etiquetar_letra(salida, ext_final, letra[1])

    # Entrega: el archivo aparece en el destino ya completo
    ultimo = None
    for _ in range(10):
        try:
            os.replace(salida, final_path)      # misma unidad: instantáneo
            return True
        except OSError as e:
            ultimo = e
            time.sleep(0.5)                     # p. ej. destino abierto en un reproductor
    try:
        shutil.move(salida, final_path)         # respaldo (otra unidad)
        return True
    except Exception as e:
        ultimo = e
    _borrar(salida)
    raise Exception(f"No se pudo guardar el archivo final: {ultimo}")
