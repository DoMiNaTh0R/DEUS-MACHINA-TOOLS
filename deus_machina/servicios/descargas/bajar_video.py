# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""La descarga con yt-dlp: un video suelto o cada elemento de una lista. Corre en el hilo de la tarea."""
import copy
import json
import os
import random
import shutil
import subprocess
import threading
import time
import urllib.parse

from deus_machina.nucleo.carga import yt_dlp
from deus_machina.nucleo.deno import asegurar_deno_disponible
from deus_machina.nucleo.ffmpeg import get_duration, get_startup_info
from deus_machina.servicios.descargas import avanzadas, tramo
from deus_machina.servicios.descargas.caratula import armar_metadatos, convertir
from deus_machina.servicios.descargas.cola import _esperar_entre_items, _YtDetenido
from deus_machina.servicios.descargas.formatos import (_YT_INTENTOS_EDICION, _yt_capturar_info, _yt_equivalentes, _yt_es_youtube,
                                                       _yt_extraer_bajar, _yt_extraer_crudo, _yt_formato_audio, _yt_formato_video,
                                                       _yt_idiomas_audio, _yt_pistas_bajadas, _yt_plan_pistas)
from deus_machina.servicios.descargas.idiomas import _idioma_nombre
from deus_machina.servicios.descargas.letras import _letra_para_incrustar, _yt_es_ytmusic
from deus_machina.servicios.descargas.subtitulos import (_SUBS_EXTS, _subs_idioma_base, _subs_idiomas_pedidos, _subs_orden_idioma,
                                                         _yt_opts_subtitulos, _yt_subtitulos_descargados, recortar_subtitulos,
                                                         subtitulos_sin_cortes)
from deus_machina.servicios.descargas.tarea import (AMARILLO, CANCELADA, CON_ERROR, EN_CURSO, LILA, NARANJA, OMITIDA, PAUSADA, ROJO,
                                                    VERDE, carpeta_temporal, nombre_seguro)
from deus_machina.servicios.descargas.ytdlp import _yt_codec_valido, _yt_es_tiktok, _yt_opts_diagnostico, _yt_opts_robustos, _yt_ydl

COMPLETAR_CADA = 50     # en listas largas, cada cuántos videos se pregunta si se sigue
_KBPS_MODO = {"original": 256, "optimized": 192, "standard": 128, "light": 64}
_NOMBRE_MODO = {"light": "Ligero", "standard": "Estándar", "optimized": "Optimizado", "original": "Original"}
# Bloqueos de YouTube: ninguna actualización los resuelve
_PISTAS_BOT = ("sign in to confirm", "confirm you're not a bot")
# Señales de que yt-dlp está de verdad desactualizado
_PISTAS_ACTUALIZAR = ("nsig extraction failed", "please update", "is outdated")


def modo_audio_de(calidad):
    """El texto de calidad al modo interno (homologado con el Convertidor de Audio)."""
    if "Optimizado" in calidad:
        return "optimized"
    if "Estándar" in calidad:
        return "standard"
    if "Ligero" in calidad:
        return "light"
    return "original"


def alto_de(calidad):
    for clave, alto in (("4K", 2160), ("2K", 1440), ("720p", 720), ("480p", 480)):
        if clave in calidad:
            return alto
    return 1080


def es_lista_real(url):
    """(id de lista a tratar como playlist o '', ¿es un mix?). Los mixes de YouTube son infinitos."""
    lista = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("list", [""])[0]
    es_mix = bool(lista.startswith("RD") or "start_radio=1" in url)
    return ("" if es_mix else lista), es_mix


def titulo_respaldo(url):
    """Nombre si no se pudo leer el título: con el id del video ("Video_a47NUNHhivM"), no un genérico."""
    try:
        partes = urllib.parse.urlparse(str(url or ""))
        vid = urllib.parse.parse_qs(partes.query).get("v", [""])[0]
        if not vid:
            trozos = [p for p in partes.path.split("/") if p]
            if trozos and (partes.netloc.endswith("youtu.be") or trozos[0] in ("shorts", "live", "embed")):
                vid = trozos[-1]
        vid = "".join(c for c in vid if c.isalnum() or c in "-_")[:20]
    except Exception:
        vid = ""
    return f"Video_{vid}" if vid else "Video_Sin_Nombre"


def _ruta_libre(ruta):
    """'nombre (2).mp4' si 'nombre.mp4' ya existe."""
    base, ext = os.path.splitext(ruta)
    n = 2
    while os.path.exists(ruta):
        ruta = f"{base} ({n}){ext}"
        n += 1
    return ruta


def extraer_info(opts, url, debe_parar, crudo_out=None, solo_audio=False, aviso=None):
    """
    extract_info(download=False) que se puede cancelar: el análisis corre en un hilo aparte y, si la
    descarga se cancela o pausa mientras tanto, se deja de esperarlo (termina solo, sin bajar nada).
    crudo_out (lista): si es un video de YouTube, recibe una copia del resultado ANTES de procesarlo,
    para bajarlo después sin volver a pedir la página ni resolver los retos otra vez.
    """
    caja = {}

    def _analizar():
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                if crudo_out is None:
                    caja["info"] = ydl.extract_info(url, download=False)
                else:
                    crudo = _yt_extraer_crudo(ydl, url, solo_audio, aviso, debe_parar)
                    if _yt_es_youtube(crudo) and crudo.get("_type", "video") == "video":
                        try:
                            caja["crudo"] = copy.deepcopy(crudo)
                        except Exception:
                            pass
                    caja["info"] = ydl.process_ie_result(crudo, download=False)
        except BaseException as e:
            caja["error"] = e

    hilo = threading.Thread(target=_analizar, name="dmt_yt_analisis", daemon=True)
    hilo.start()
    while hilo.is_alive():
        hilo.join(0.25)
        if debe_parar():
            raise _YtDetenido("Detenido por usuario")
    if "error" in caja:
        raise caja["error"]
    if crudo_out is not None and "crudo" in caja:
        crudo_out.append(caja["crudo"])
    return caja.get("info")


def _archivo_bajado(carpeta):
    """El archivo de video/audio que dejó yt-dlp en la carpeta temporal (el más grande)."""
    try:
        archivos = [os.path.join(carpeta, f) for f in os.listdir(carpeta)
                    if os.path.isfile(os.path.join(carpeta, f))
                    and not f.endswith((".part", ".ytdl", ".json", ".jpg", ".webp", ".png"))
                    and not f.lower().endswith(_SUBS_EXTS) and not f.startswith(("_dmt_", "_cover"))]
    except OSError:
        return None
    return max(archivos, key=os.path.getsize) if archivos else None


def duracion_real(ruta):
    """
    Cuánto dura lo bajado. El audio HLS (los doblajes) queda como AAC "crudo" y ahí FFmpeg solo ESTIMA
    la duración por el bitrate (un audio de 964 s daba 941 s): en ese caso se toma el último paquete.
    """
    try:
        salida = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=format_name,duration", "-of", "json", ruta],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                                startupinfo=get_startup_info()).stdout
        fmt = json.loads(salida or "{}").get("format") or {}
        if fmt.get("format_name") in ("aac", "mp3"):
            paquetes = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                       "packet=pts_time,duration_time", "-of", "csv=p=0", ruta],
                                      capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                                      startupinfo=get_startup_info()).stdout.split()
            if paquetes:
                pts, _, dur = paquetes[-1].partition(",")
                return float(pts) + float(dur or 0)
        return float(fmt.get("duration") or 0)
    except Exception:
        return get_duration(ruta) or 0


def _donde_empieza(cfg, carpeta, total=None):
    """
    En qué segundo del video empieza el tramo que se bajó. El camino rápido corta exacto; el de respaldo (FFmpeg
    copiando) puede empezar en el cuadro clave anterior: lo que sobra de duración es lo que trae antes.
    """
    desde = float(cfg.desde or 0)
    hasta = cfg.hasta if cfg.hasta is not None else total
    ruta = _archivo_bajado(carpeta)
    if not desde or not hasta or not ruta:
        return desde
    sobra = duracion_real(ruta) - (min(float(hasta), float(total or hasta)) - desde)
    return max(0.0, desde - sobra) if sobra > 0.1 else desde


def _revisar_duracion(t, carpeta, duracion):
    """Avisa si lo bajado dura claramente distinto que el video en YouTube (otra edición)."""
    try:
        duracion = float(duracion or 0)
    except (TypeError, ValueError):
        duracion = 0
    if not carpeta or duracion <= 0:
        return
    archivo = _archivo_bajado(carpeta)
    real = duracion_real(archivo) if archivo else 0
    if real > 0 and abs(real - duracion) > max(3.0, duracion * 0.01):
        print(f"[YT] ⚠️ {os.path.basename(archivo)} dura {real:.0f} s y YouTube anuncia {duracion:.0f} s: "
              f"YouTube entrega otra edición del video (los subtítulos pueden no coincidir).")
        t.nota(f" · dura {real:.0f} s (YouTube dice {duracion:.0f} s)")


def _vaciar_carpeta(carpeta):
    """Borra lo bajado (completo o a medias) de la carpeta temporal de UNA descarga."""
    if not carpeta or not os.path.isdir(carpeta):
        return
    for f in os.listdir(carpeta):
        ruta = os.path.join(carpeta, f)
        try:
            if os.path.isfile(ruta):
                os.remove(ruta)
        except OSError:
            pass


def _bajar(t, ydl, url, crudo, carpeta=None, duracion=None):
    """
    En YouTube reutiliza lo que ya se analizó ('crudo'): se ahorra volver a pedir la página y resolver
    los retos (1-2 s por video). Si esos enlaces ya no sirven (un 403 a mitad de camino), se analiza de
    nuevo y se baja DESDE CERO: retomar lo a medio bajar con enlaces nuevos podía salir roto.
    """
    if crudo is not None:
        try:
            ydl.process_ie_result(copy.deepcopy(crudo), download=True)
            _revisar_duracion(t, carpeta, duracion)
            return
        except Exception as e:
            if t.cancel_flag or t.status != EN_CURSO:
                raise                   # pausa / cancelación: no se reintenta
            print(f"[YT] No se pudo reutilizar el análisis ({str(e)[:120]}); se analiza de nuevo.")
        _vaciar_carpeta(carpeta)
    _yt_extraer_bajar(ydl, url, solo_audio=t.cfg.modo == "Audio")
    _revisar_duracion(t, carpeta, duracion)


def bajar_subtitulos(url, carpeta, nombre_base, idiomas, info=None, crudo=None):
    """
    Subtítulos para incrustar: SOLO los que subió el autor, en una llamada aparte para que, si fallan
    (p. ej. HTTP 429), el video se guarde igual. TikTok no: todos los suyos son automáticos.
    Devuelve cuántas pistas quedaron listas.
    """
    if not idiomas or _yt_es_tiktok(info or url):
        return 0
    if isinstance(idiomas, (list, tuple)):
        def _pedido(k):
            return k in idiomas
    else:
        pedidos = _subs_idiomas_pedidos(idiomas)

        def _pedido(k):
            return _subs_idioma_base(k) in pedidos
    if info and isinstance(info.get("subtitles"), dict) and not any(_pedido(k) for k in info["subtitles"]):
        print("[Subtítulos] El video no tiene subtítulos subidos en esos idiomas.")
        return 0
    opts = _yt_opts_subtitulos(idiomas)
    opts.update({"skip_download": True, "quiet": True, "no_warnings": True, "noplaylist": True, "ignoreerrors": True,
                 "socket_timeout": 20, "outtmpl": os.path.join(carpeta, f"{nombre_base}.%(ext)s")})
    opts.update(_yt_opts_robustos())
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            if crudo is not None:           # YouTube: sin volver a analizar
                ydl.process_ie_result(copy.deepcopy(crudo), download=True)
            else:
                ydl.download([url])
    except Exception as e:
        print(f"[Subtítulos] No se pudieron bajar (el video se guarda sin ellos): {e}")
    n = len(_yt_subtitulos_descargados(carpeta))
    print(f"[Subtítulos] {n} pista(s) lista(s) para incrustar.")
    return n


def preguntar_pistas_subs(t, info, modo, pistas_cfg, subs_cfg, lista=False):
    """
    "Preguntarme" de la configuración: muestra las pistas de audio y los subtítulos que ofrece ESTE
    video. En una lista se pregunta una vez y se aplica al resto. Cancelar no corta la descarga: queda
    el audio original / sin subtítulos.
    """
    titulo = str((info or {}).get("title") or t.cfg.url or "")[:100]
    elegir = t.gestor.elegir_opciones
    if pistas_cfg == "preguntar":
        idiomas = _yt_idiomas_audio(info)
        if len(idiomas) < 2:
            pistas_cfg = "original"
        elif t.eleccion_audio is not None:
            pistas_cfg = _yt_equivalentes(t.eleccion_audio, [l for l, _ in idiomas]) or "original"
        else:
            opciones = [(f"{_idioma_nombre(l)}{' · original' if o else ''}  ({l})", l, o) for l, o in idiomas]
            if not any(o for _, _, o in opciones):
                opciones[0] = (opciones[0][0], opciones[0][1], True)
            texto = ("Este video trae el audio en varios idiomas. Marca los que quieras: quedan todos en el archivo "
                     "y se eligen en el reproductor." if modo != "Audio"
                     else "Este video trae el audio en varios idiomas. En modo Audio se guarda uno.")
            original = next((v for _, v, o in opciones if o), opciones[0][1])
            # Hay que bajar una como mínimo: en vez de "Ninguna", "Original"
            rapidos = ([("Todas", lambda v: True)] if modo != "Audio" else []) + [("Original", lambda v: v == original)]
            t.av.estado("Elige las pistas de audio…", LILA)
            elegidas, recordar = elegir("Pistas de audio", "¿Qué pistas de audio bajar?", titulo, texto, opciones,
                                        modo != "Audio", "Solo la original", lista, 1, rapidos)
            pistas_cfg = elegidas or "original"
            if recordar and elegidas:
                t.eleccion_audio = elegidas
    if subs_cfg == "preguntar":
        subidos = {k: v for k, v in ((info or {}).get("subtitles") or {}).items() if v and k != "live_chat"}
        if _yt_es_tiktok(info) or not subidos:
            subs_cfg = None
            print("[Subtítulos] El video no tiene subtítulos subidos por el autor.")
        elif t.hay_eleccion_subs:
            subs_cfg = _yt_equivalentes(t.eleccion_subs, list(subidos)) or None
        else:
            previos = t.gestor.subs_ultimos
            opciones = []
            for lang in sorted(subidos, key=_subs_orden_idioma):
                nombre = next((f.get("name") for f in subidos[lang] if f.get("name")), None) or _idioma_nombre(lang)
                opciones.append((f"{nombre} ({lang})", lang, lang in previos))
            if not any(m for _, _, m in opciones):
                for base in ("es", "en"):
                    i = next((i for i, (_, l, _) in enumerate(opciones) if _subs_idioma_base(l) == base), None)
                    if i is not None:
                        opciones[i] = (opciones[i][0], opciones[i][1], True)
                        break
            t.av.estado("Elige los subtítulos…", LILA)
            elegidos, recordar = elegir("Subtítulos", "¿Qué subtítulos incluir?", titulo,
                                        "Los que subió el autor del video. Quedan como pistas que se activan en el "
                                        "reproductor (no pegados a la imagen). Ninguno = sin subtítulos.", opciones, True,
                                        "Sin subtítulos", lista, 0, None)
            subs_cfg = elegidos or None
            if elegidos:
                t.gestor.subs_ultimos = set(elegidos)
            if recordar and elegidos is not None:
                t.eleccion_subs = elegidos       # también "ninguno" vale para el resto
                t.hay_eleccion_subs = True
    return pistas_cfg, subs_cfg


def medir_existente(ruta, tipo):
    """Alto (video) o bitrate (audio) de un archivo que ya está en la carpeta."""
    def _salida(*campos):
        return subprocess.check_output(["ffprobe", "-v", "error", *campos, "-of", "csv=p=0", ruta],
                                       startupinfo=get_startup_info()).decode().strip()
    try:
        if tipo == "video":
            alto = _salida("-select_streams", "v:0", "-show_entries", "stream=height")
            return int(alto) if alto.isdigit() else 0
        for campos in (("-select_streams", "a:0", "-show_entries", "stream=bit_rate"), ("-show_entries", "format=bit_rate")):
            valor = _salida(*campos)
            if valor.isdigit() and int(valor) > 0:
                return int(valor)
        return 0
    except Exception as e:
        print(f"Error Media Info: {e}")
        return 0


def _hook_progreso(t, d, hilo=None):
    """Los hooks de yt-dlp: cortar si se pausó o canceló, y mostrar el avance."""
    if t.cancel_flag or t.status in (PAUSADA, CANCELADA) or (hilo is not None and not t.vigente(hilo)):
        raise Exception("Detenido por usuario")
    if d["status"] == "downloading":
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if total:
            p = min(1.0, d.get("downloaded_bytes", 0) / total)
            pct = int(p * 100)
            if pct != t.ult_pct:        # la interfaz solo se actualiza cuando cambia el porcentaje
                t.ult_pct = pct
                t.av.progreso(p)
                t.av.estado(f"Bajando: {pct}%")
    elif d["status"] == "finished":
        t.ult_pct = None
        t.av.estado("Procesando...", NARANJA)
        t.av.progreso(0.99)


def _esperar_decision(t, temp_dir):
    """¿Reemplazar el archivo que ya está? La respuesta llega por t.responder()."""
    while t.user_response is None:
        if t.cancel_flag:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return False
        time.sleep(0.2)
    t.av.preguntar(None)
    if t.user_response == "no":
        t.av.estado("Saltado por usuario.", NARANJA)
        t.terminar()
        shutil.rmtree(temp_dir, ignore_errors=True)
        return False
    return True


def _mensaje_de_error(t, err, hilo):
    """Devuelve el texto para el usuario; None si se relanzó tras actualizar yt-dlp."""
    bajo = err.lower()
    if any(h in bajo for h in _PISTAS_BOT):
        return "YouTube bloqueó — se requieren cookies"
    if any(h in bajo for h in _PISTAS_ACTUALIZAR):
        if t.reintentos:
            corto = err[:40] + "..." if len(err) > 40 else err
            return f"Error tras actualizar: {corto}"
        # Solo se intenta UNA vez: si el reintento también falla, cae como error normal
        t.reintentos = 1
        t.av.estado("Actualizando yt-dlp...", "gray")
        actualizador = t.gestor.actualizador
        if actualizador is not None:
            actualizador.actualizar_y_esperar()
        t.av.estado("Reintentando...", AMARILLO)
        t.status = EN_CURSO
        t.arrancar()
        return None
    if "getaddrinfo failed" in err or "11001" in err:
        return "Sin Internet (DNS)"
    if "timed out" in bajo or "transport error" in bajo:
        return "Conexión inestable"
    if "is not a valid URL" in err or "Unsupported URL" in err:
        return "URL no válida"
    corto = err[:30] + "..." if len(err) > 30 else err
    return f"Error: {corto}"


def correr_video(t):
    cola = t.gestor.cola
    cfg = t.cfg
    url = cfg.url
    modo, contenedor, carpeta = cfg.modo, cfg.contenedor, cfg.carpeta
    embed_meta = cfg.metadatos
    codec = _yt_codec_valido(cfg.codec)
    subs_idiomas = cfg.subs if modo != "Audio" else None
    pistas_cfg = cfg.pistas
    os.makedirs(carpeta, exist_ok=True)
    temp_dir = carpeta_temporal(t)
    os.makedirs(temp_dir, exist_ok=True)
    if temp_dir not in t.gestor.temporales:
        t.gestor.temporales.append(temp_dir)

    # Si se pausa, este hilo deja los archivos: la reanudación (otro hilo) los retoma
    conservar_archivos = False
    turno = None
    hilo = threading.current_thread()
    alto = 0
    modo_audio = modo_audio_de(cfg.calidad)

    def _detenido():
        return t.detenida(hilo)

    opts = {"noplaylist": True, "quiet": True, "no_warnings": True, "overwrites": True,
            "progress_hooks": [lambda d: _hook_progreso(t, d, hilo)]}
    try:
        asegurar_deno_disponible(status_cb=lambda m: t.av.estado(m, LILA))
    except Exception as e:
        print(f"[YT] asegurar_deno_disponible no crítico: {e}")
    opts.update(_yt_opts_robustos())
    opts.update(_yt_opts_diagnostico())
    # Avanzadas: SponsorBlock y capítulos valen también para cada video de una lista; el tramo, solo para uno
    opts.update(avanzadas.opciones_ytdlp(cfg, con_el_tramo=False))

    if modo == "Audio":
        # TikTok: el audio REAL del video, no su pista de música (se afina al analizar)
        opts["format"] = _yt_formato_audio(url)
    else:
        alto = alto_de(cfg.calidad)
        opts["merge_output_format"] = contenedor.lower()     # remuxear directo al contenedor pedido
        opts["format"] = _yt_formato_video(alto, {"webpage_url": url})      # provisorio: se afina al analizar

    try:
        turno = cola.tomar(t)
        t.av.estado("Analizando...", AMARILLO)

        id_lista, _es_mix = es_lista_real(url)
        entradas_lista = None
        crudo_yt = []           # YouTube: resultado sin procesar, para no analizar dos veces
        crudo_t = time.time()
        titulo_original = titulo_respaldo(url)
        sin_titulo = True               # el análisis no dio el título: se toma de la descarga
        info = {}

        if id_lista:
            opts_lista = {"quiet": True, "no_warnings": True, "extract_flat": True, "socket_timeout": 15}
            opts_lista.update(_yt_opts_robustos())
            try:
                info_lista = extraer_info(opts_lista, f"https://www.youtube.com/playlist?list={id_lista}", _detenido)
                entradas_lista = [e for e in info_lista.get("entries", []) if e]
                titulo_original = info_lista.get("title", "Lista_Reproduccion")
            except _YtDetenido:
                raise
            except Exception as e:
                print(f"[YT] Error extrayendo playlist: {e}")
                id_lista = ""       # si falla la lista, se trata como video individual
                entradas_lista = None

        if not id_lista:
            # Video individual (incluye mixes): sin extract_flat, para el título y metadatos completos
            opts_video = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 15}
            opts_video.update(_yt_opts_robustos())
            try:
                info = extraer_info(opts_video, url, _detenido, crudo_out=crudo_yt, solo_audio=modo == "Audio",
                                    aviso=lambda n: t.av.estado(f"Analizando... (YouTube dio otra edición del video: "
                                                                f"intento {n} de {_YT_INTENTOS_EDICION})", AMARILLO)) or {}
                crudo_t = time.time()
                if info.get("title"):
                    titulo_original, sin_titulo = info["title"], False
            except _YtDetenido:
                raise
            except Exception as e:
                print(f"[YT] Error extrayendo info individual: {e}")
                info = {}
            # "Preguntarme": mientras la ventana espera, esta descarga no ocupa lugar en la cola
            if "preguntar" in (pistas_cfg, subs_idiomas):
                cola.soltar(turno)
                turno = None
                pistas_cfg, subs_idiomas = preguntar_pistas_subs(t, info, modo, pistas_cfg, subs_idiomas)
                turno = cola.tomar(t, "Analizando...")
            if cfg.pistas != "original" and _yt_es_youtube(info) and len(_yt_idiomas_audio(info)) < 2:
                if info.get("_dmt_doblajes_fuera"):
                    t.nota(" · sin doblajes (eran de otra edición)")
                    print("[YT] Los doblajes eran de otra edición del video: se baja el audio original.")
                else:
                    t.nota(" · solo había audio original")
                    print("[YT] Este video no tiene otras pistas de audio (sin doblajes): se baja la original.")
            # Formato según lo que el sitio ofrece de verdad e idiomas de audio de ESTE video
            pistas = _yt_plan_pistas(info, pistas_cfg, modo_audio=modo == "Audio")
            if modo != "Audio":
                opts["format"] = _yt_formato_video(alto, info or {"webpage_url": url}, pistas)
                if pistas and len(pistas) > 1:
                    opts["allow_multiple_audio_streams"] = True
            else:
                opts["format"] = _yt_formato_audio(info or url, pistas)
            if pistas:
                print(f"[YT] Pistas de audio: {', '.join(pistas)}")

        if _detenido():
            raise _YtDetenido("Detenido por usuario")

        seguro = nombre_seguro(titulo_original, f"Video_{t.id[:8]}")
        t.av.nombre(seguro + "..." if len(titulo_original) > 100 else seguro)

        meta = armar_metadatos(info, titulo_original, url) if embed_meta and not id_lista else {}

        if id_lista and entradas_lista is not None:
            # Cada video de la lista pide su propio turno en la cola
            cola.soltar(turno)
            _correr_lista(t, entradas_lista, titulo_original, modo_audio, alto, dict(opts))
            return

        # Solo un tramo: se baja nada más ese trozo y el archivo lleva el tramo en el nombre (no es el video
        # completo ni debe pisarlo). Con tramo no van SponsorBlock ni capítulos: sus tiempos ya no coincidirían.
        # Primero el camino rápido y exacto (tramo.py); el de antes (FFmpeg baja el tramo) queda de respaldo.
        con_tramo = avanzadas.con_tramo(cfg)
        if con_tramo:
            opts.pop("postprocessors", None)
            seguro += avanzadas.sufijo_tramo(cfg)

        # ¿Ya existe?
        ext = contenedor.lower()
        nombre_final = f"{seguro}.{ext}"
        final_path = os.path.join(carpeta, nombre_final)
        opts["outtmpl"] = os.path.join(temp_dir, f"{seguro}.%(ext)s")
        if os.path.exists(final_path):
            mensaje = ""
            if modo == "Audio":
                kbps = int(medir_existente(final_path, "audio") / 1000)
                if modo_audio == "light":
                    ya_esta = kbps <= 80
                elif modo_audio == "standard":
                    ya_esta = 96 <= kbps <= 160
                else:
                    ya_esta = kbps >= 165
                if ya_esta:
                    t.omitir(f"Ya existe ({kbps} kbps).")
                    return
                mensaje = f"Existe ({kbps}kbps). ¿Reemplazar con modo {_NOMBRE_MODO.get(modo_audio, modo_audio.capitalize())}?"
            else:
                h = medir_existente(final_path, "video")
                if abs(h - alto) < 20:
                    t.omitir(f"Ya existe ({h}p).")
                    return
                mensaje = f"Existe ({h}p). ¿Reemplazar con {alto}p?"
            # Mientras espera tu respuesta no ocupa lugar en la cola
            cola.soltar(turno)
            t.user_response = None      # una respuesta vieja (antes de pausar) no vale
            t.av.preguntar(mensaje)
            if not _esperar_decision(t, temp_dir):
                return
            try:
                os.remove(final_path)
            except OSError:
                pass
            t.av.estado("Descargando...")
            turno = cola.tomar(t, "Descargando...")

        if t.status == EN_CURSO:
            t.av.estado("Bajando el tramo..." if con_tramo else "Bajando fuentes...")
            with _yt_ydl(opts, codec) as ydl:
                captura = _yt_capturar_info(ydl)      # qué formatos (e idiomas) se bajaron
                # YouTube: con lo que ya se analizó (si no pasó demasiado tiempo)
                reusar = crudo_yt[0] if crudo_yt and time.time() - crudo_t < 1800 else None
                nota_corte = trozo = None
                if con_tramo:
                    # Solo los pedacitos del tramo y corte exacto; si no se puede, como antes
                    nota_corte = tramo.bajar_tramo(t, ydl, url, reusar, temp_dir, seguro, cfg, captura)
                    if nota_corte is None:
                        _vaciar_carpeta(temp_dir)
                        ydl.params.update(avanzadas.opciones_ytdlp(cfg))
                if nota_corte is None:
                    # Con un tramo o con patrocinios quitados el archivo dura menos a propósito: no se compara con YouTube
                    _bajar(t, ydl, url, reusar, carpeta=temp_dir,
                           duracion=None if avanzadas.cambia_la_duracion(cfg) else (info or {}).get("duration"))
                if con_tramo:       # los subtítulos y la letra llegan con los tiempos del video completo
                    trozo = (float(cfg.desde or 0) if nota_corte is not None else
                             _donde_empieza(cfg, temp_dir, (info or {}).get("duration")), cfg.hasta)
                t.nota(avanzadas.nota_tramo(cfg) + (nota_corte or "")
                       + avanzadas.nota_sponsorblock(cfg, captura.get("info")))

                # Ya bajó: el turno queda libre mientras esta convierte / empaqueta
                cola.soltar(turno)

                # El análisis falló pero la descarga sí trajo el título: el archivo lleva el nombre de verdad
                bajado = captura.get("info") or {}
                if sin_titulo and bajado.get("title"):
                    titulo_original = bajado["title"]
                    seguro = nombre_seguro(titulo_original, f"Video_{t.id[:8]}") + avanzadas.sufijo_tramo(cfg)
                    final_path = _ruta_libre(os.path.join(carpeta, f"{seguro}.{ext}"))
                    t.av.nombre(seguro)
                    if embed_meta:
                        meta = armar_metadatos(bajado, titulo_original, url)
                    info = info or bajado

                # Letra: SOLO enlaces de YouTube Music (nunca Spotify) y solo en modo Video
                letra = None
                if cfg.letras and modo != "Audio" and _yt_es_ytmusic(url) and info and t.status == EN_CURSO:
                    t.av.estado("Buscando la letra...", LILA)
                    letra = _letra_para_incrustar(info, log=lambda m: print(f"[Letra] {m.strip()}"))
                    encontrada = bool(letra[0] or letra[1])
                    t.nota(" · con letra" if encontrada else " · sin letra (no se encontró)")
                    print(f"[Letra] {'Encontrada' if encontrada else 'No se encontró'}: {titulo_original}")

                # Subtítulos: aparte, si fallan el video sale igual
                if subs_idiomas and t.status == EN_CURSO:
                    t.av.estado("Bajando subtítulos...", LILA)
                    if bajar_subtitulos(url, temp_dir, seguro, subs_idiomas, info, crudo=reusar):
                        if trozo:
                            recortar_subtitulos(temp_dir, *trozo)
                        elif captura.get("cortes"):
                            subtitulos_sin_cortes(temp_dir, captura["cortes"])

                if t.status == EN_CURSO:
                    # Pausar aquí reiniciaría el proceso por error: el botón se bloquea
                    t.av.pausa(False)
                    t.av.naranja(True)
                    t.av.progreso(0)
                    t.av.estado("Analizando codecs...", NARANJA)

                    def _al_avance(frac, solo_copia):
                        t.av.progreso(frac)
                        t.av.estado(f"{'Empaquetando' if solo_copia else 'Convirtiendo'}... {int(frac * 100)}%", NARANJA)

                    convertir(t=t, temp_dir=temp_dir, final_path=final_path, ext_final=ext, modo=modo, contenedor=contenedor,
                              modo_audio=modo_audio, embed_meta=embed_meta, meta=meta, letra=letra,
                              tramo=trozo, cortes=captura.get("cortes"),
                              pistas_audio=_yt_pistas_bajadas(captura.get("info")),
                              debe_abortar=lambda: t.status != EN_CURSO, al_avance=_al_avance,
                              al_caratula=lambda: t.av.estado("Incrustando carátula...", LILA))

        if t.status == EN_CURSO:
            t.av.progreso(1)
            t.av.estado("Completado" + t.nota_final, VERDE)
            restantes = os.listdir(temp_dir)
            if restantes:
                origen = os.path.join(temp_dir, restantes[0])
                movido = False
                for _ in range(5):
                    try:
                        if not (os.path.exists(final_path) and os.path.getsize(final_path) > 0):
                            shutil.move(origen, final_path)
                        movido = True
                        break
                    except OSError:
                        time.sleep(1)
                if not movido:
                    raise Exception("No se pudo verificar el archivo final.")
            elif not os.path.exists(final_path):
                raise Exception("Error: Archivo no generado.")
            t.av.naranja(False)
            t.av.progreso(1.0)
            t.av.estado("Terminado" + t.nota_final, VERDE)
            t.terminar()

    except Exception as e:
        # Ya no está bajando: el turno se libera cuanto antes
        cola.soltar(turno)
        # Se pausó y se reanudó mientras este hilo seguía: la tarea y su carpeta ya son de otro hilo
        if not t.vigente(hilo):
            conservar_archivos = True
            return
        if t.status in (PAUSADA, CANCELADA, OMITIDA):
            conservar_archivos = t.status == PAUSADA
            return
        texto = str(e)
        print(f"DEBUG ERROR: {texto}")
        mensaje = _mensaje_de_error(t, texto, hilo)
        if mensaje is None:
            conservar_archivos = True       # el reintento ya arrancó y usa la misma carpeta
            return
        t.av.estado(mensaje, ROJO)
        t.terminar(CON_ERROR)
    finally:
        cola.soltar(turno)
        # Si fue pausado, este hilo respeta los archivos aunque ya le hayan dado a "Reanudar"
        if not conservar_archivos:
            shutil.rmtree(temp_dir, ignore_errors=True)
            if temp_dir in t.gestor.temporales:
                t.gestor.temporales.remove(temp_dir)
        t.av.avisar_cambio()


def _tamano_legible(n):
    mb = n / (1024 * 1024)
    return f"{mb:.1f} MB" if mb < 1024 else f"{mb / 1024:.2f} GB"


def _correr_lista(t, entradas, titulo, modo_audio, alto, opts_base):
    """La lista completa. Cada video pide su turno en la cola (_un_item)."""
    total = len(entradas)
    hilo = threading.current_thread()
    seguro = nombre_seguro(titulo, f"Playlist_{t.id[:8]}", limite=80)
    if not t.gestor.preguntar("Playlist detectada",
                              f"Se detectó una playlist de {total} video(s):\n\n\"{titulo[:80]}\"\n\n"
                              "Los archivos se guardarán en una subcarpeta.\n¿Deseas continuar con la descarga?"):
        t.av.estado("Cancelado por usuario.", NARANJA)
        t.terminar()
        return
    carpeta = os.path.join(t.cfg.carpeta, seguro)
    os.makedirs(carpeta, exist_ok=True)
    t.av.nombre(f"{seguro}  (0/{total})")
    t.av.progreso(0)
    t.av.naranja(False)

    hechos = 0
    bytes_total = 0
    for i, entrada in enumerate(entradas):
        if not t.vigente(hilo):             # reanudada en otro hilo: ese sigue la lista
            return
        if t.status in (CANCELADA, PAUSADA) or t.cancel_flag:
            t.av.estado(f"Detenido en {hechos}/{total}", NARANJA)
            break
        url = entrada.get("webpage_url") or entrada.get("url") or (
            f"https://www.youtube.com/watch?v={entrada['id']}" if entrada.get("id") else None)
        if not url:
            print(f"[Playlist] Item {i + 1} sin URL, omitiendo.")
            continue
        nombre = entrada.get("title") or f"Video_{i + 1}"
        corto = nombre[:45] + "..." if len(nombre) > 45 else nombre
        texto = f"({i + 1}/{total}) {corto}"
        t.av.estado(texto)
        t.av.nombre(f"{seguro}  ({i + 1}/{total})")
        ruta = _un_item(t, url, nombre, i + 1, carpeta, modo_audio, alto, opts_base, texto)
        if not t.vigente(hilo):
            return
        if ruta and os.path.exists(ruta):
            bytes_total += os.path.getsize(ruta)
            hechos += 1
        t.av.progreso((i + 1) / total)
        t.av.avisar_cambio()
        if hechos > 0 and hechos % COMPLETAR_CADA == 0 and (i + 1) < total:
            if not t.gestor.preguntar("Continuar playlist",
                                      f"Van {hechos} videos descargados\nOcupando aproximadamente {_tamano_legible(bytes_total)}\n"
                                      f"Quedan {total - (i + 1)} video(s).\n\n¿Deseas continuar con la descarga?"):
                t.av.estado(f"Detenido por usuario ({hechos}/{total})", NARANJA)
                t.terminar()
                return
        # Espera entre elementos: menos probabilidad de bloqueos anti-bot
        if (i + 1) < total:
            _esperar_entre_items(random.uniform(2, 5), lambda: t.detenida(hilo),
                                 on_tick=lambda s: t.av.estado(f"Esperando {s}s antes del siguiente...", "#888888"))

    if t.status not in (CANCELADA, PAUSADA) and t.vigente(hilo):
        t.av.progreso(1.0)
        t.av.estado(f"{hechos}/{total} videos  ({_tamano_legible(bytes_total)})", VERDE)
        t.av.nombre(f"{seguro}  ({hechos}/{total})")
        t.terminar()


def _un_item(t, url, titulo, indice, carpeta, modo_audio, alto, opts_base, texto_estado=None):
    """
    Baja, convierte e incrusta metadatos de un elemento. Devuelve la ruta final o None si falló o se
    canceló. Espera su turno en la cola y lo suelta al terminar de bajar: convertir no frena a las demás.
    """
    cola = t.gestor.cola
    cfg = t.cfg
    modo, contenedor = cfg.modo, cfg.contenedor
    ext = contenedor.lower()
    seguro = nombre_seguro(titulo, f"Item_{indice}")
    final_path = os.path.join(carpeta, f"{seguro}.{ext}")
    temp_dir = os.path.join(carpeta, f"_tmp_{t.id[:8]}_{indice}")
    os.makedirs(temp_dir, exist_ok=True)
    turno = None
    try:
        turno = cola.tomar(t, texto_estado)
        meta = {}
        info = None
        crudo = []              # si se analiza (metadatos o subtítulos), la descarga lo reutiliza
        con_letra = bool(cfg.letras and modo != "Audio" and _yt_es_ytmusic(cfg.url))
        pistas_cfg = cfg.pistas
        if cfg.metadatos or cfg.subs == "preguntar" or con_letra or pistas_cfg != "original":
            try:
                opts_meta = {"quiet": True, "no_warnings": True, "socket_timeout": 15}
                opts_meta.update(_yt_opts_robustos())
                info = extraer_info(opts_meta, url, lambda: t.cancel_flag or t.status in (CANCELADA, PAUSADA),
                                    crudo_out=crudo, solo_audio=modo == "Audio")
                if cfg.metadatos:
                    meta = armar_metadatos(info, titulo, url)
            except _YtDetenido:
                return None
            except Exception as e:
                print(f"[Playlist] Metadatos no obtenidos (item {indice}): {e}")

        if os.path.exists(final_path) and os.path.getsize(final_path) > 0:
            print(f"[Playlist] Ya existe, saltando: {os.path.basename(final_path)}")
            return final_path

        opts = dict(opts_base)
        opts["outtmpl"] = os.path.join(temp_dir, f"{seguro}.%(ext)s")
        opts["noplaylist"] = True
        opts.update(_yt_opts_robustos())
        opts.update(_yt_opts_diagnostico())

        # "Preguntarme": la primera vez se abre la ventana; el resto usa lo mismo
        subs = cfg.subs if modo != "Audio" else None
        if info and "preguntar" in (pistas_cfg, subs):
            cola.soltar(turno)
            turno = None
            pistas_cfg, subs = preguntar_pistas_subs(t, info, modo, pistas_cfg, subs, lista=True)
            turno = cola.tomar(t, texto_estado)
        if subs == "preguntar":
            subs = None
        if info:
            pistas = _yt_plan_pistas(info, pistas_cfg, modo_audio=modo == "Audio")
            if pistas and modo != "Audio":
                opts["format"] = _yt_formato_video(alto, info, pistas)
                if len(pistas) > 1:
                    opts["allow_multiple_audio_streams"] = True
            elif pistas:
                opts["format"] = _yt_formato_audio(info, pistas)

        with _yt_ydl(opts, cfg.codec) as ydl:
            captura = _yt_capturar_info(ydl)
            _bajar(t, ydl, url, crudo[0] if crudo else None, carpeta=temp_dir,
                   duracion=None if cfg.sponsorblock in ("quitar", "quitar_todo") else (info or {}).get("duration"))
        cola.soltar(turno)

        if t.status == CANCELADA or t.cancel_flag:
            return None
        if subs and bajar_subtitulos(url, temp_dir, seguro, subs, crudo=crudo[0] if crudo else None) and captura.get("cortes"):
            subtitulos_sin_cortes(temp_dir, captura["cortes"])
        letra = _letra_para_incrustar(info, log=lambda m: print(f"[Letra] {m.strip()}")) if con_letra and info else None

        convertir(t=t, temp_dir=temp_dir, final_path=final_path, ext_final=ext, modo=modo, contenedor=contenedor,
                  modo_audio=modo_audio, embed_meta=cfg.metadatos, meta=meta, letra=letra, cortes=captura.get("cortes"),
                  pistas_audio=_yt_pistas_bajadas(captura.get("info")),
                  debe_abortar=lambda: t.status == CANCELADA or t.cancel_flag,
                  al_avance=lambda frac, _copia: t.av.progreso(frac))
        return final_path if os.path.exists(final_path) else None
    except Exception as e:
        print(f"[Playlist] Error en item {indice} ({titulo[:40]}): {e}")
        return None
    finally:
        cola.soltar(turno)
        shutil.rmtree(temp_dir, ignore_errors=True)
