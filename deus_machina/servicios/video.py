# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Video: convertir, reducir tamaño y extraer audio (rutas GPU / mixta / CPU con reintento). Y lo de las
opciones avanzadas: recortar un tramo, girar, voltear, cuadros por segundo, subtítulos de un archivo
aparte (como pista o quemados), GIF / WebP animado y unir varios videos en uno.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.ffmpeg import (NVDEC_CODECS, VID_CALIDAD_FIEL, VID_NIVELES, VID_RES_OPCIONES, _ff_run, _fps, en_tandas,
                                        ffmpeg_capacidades, get_duration, get_startup_info, inicio_oculto, vid_altura_objetivo, vid_dims_objetivo,
                                        vid_info)
from deus_machina.nucleo.registro import _DMT_DIAG
from deus_machina.nucleo.tiempo import ajustar_tramo, formato_tiempo, sello
from deus_machina.servicios.descargas.idiomas import _idioma_nombre
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.pistas import pistas_para, pistas_subs_para
from deus_machina.servicios.subs_tiempos import ajustar_archivo, recortar_cues


# Tabla de la pestaña Reducir Tamaño: el índice decide la calidad en VID_NIVELES
NIVELES_COMPRESION = [
    "1. Extrema (Calidad Baja - Mínimo Peso)",
    "2. Alta Compresión (Calidad Aceptable)",
    "3. Equilibrado (Recomendado)",
    "4. Alta Calidad (Poca reducción)",
    "5. Casi sin Pérdida (Máximo Peso)",
]
FORMATOS_VIDEO = ["mp4 (H.264)", "mp4 (H.265)", "mp4 (AV1)", "mkv (AV1)", "mov", "avi", "wmv", "webm (VP9)",
                  "gif (animado)", "webp (animado)"]
ANIMADOS = ("gif (animado)", "webp (animado)")
CODECS_COMPRESION = ["H.265 (HEVC)", "AV1 (Ultra Eficiente)"]
FORMATOS_AUDIO = ["mp3", "wav", "m4a (aac)", "m4a (alac)", "ac3", "aiff", "wma", "opus", "ogg", "flac"]

# --- Opciones avanzadas: la primera de cada lista es "no hacer nada" ---
GIROS = ["No girar", "90° a la derecha", "90° a la izquierda", "180°"]
VOLTEOS = ["No voltear", "Horizontal (espejo)", "Vertical"]
FPS_OPCIONES = ["Original", "60", "50", "30", "25", "24", "15"]
SUBS_MODOS = ["No agregar", "Como pista", "Quemados en la imagen"]
ANIM_FPS = ["10", "12", "15", "20", "25"]
ANIM_ANCHOS = ["Original", "800 px", "640 px", "480 px", "320 px"]
EXT_SUBS = (".srt", ".vtt", ".ass", ".ssa")
# OPUS no acepta el orden de canales "5.1 (side)" de los AC3 y DTS: se pasa al que sí conoce, con más peso
OPUS_ENVOLVENTE = ["-af", "aformat=channel_layouts=7.1|5.1|5.0|quad|3.0|stereo|mono", "-b:a", "256k"]

# Archivos que la GPU ya no pudo decodificar en esta sesión: se van directo a "CPU
# decodifica" en vez de fallar otra vez en NVDEC.
_vid_sin_nvdec = set()

# Un arranque escondido más corto que esto es el normal del códec de audio (unos 20-40 ms): no se nota
AUDIO_OCULTO_MIN = 0.1
# Audio de cada contenedor cuando no se puede copiar (los que no están: AAC)
_AUDIO_RECODIFICADO = {"webm": ["-c:a", "libopus", "-b:a", "160k"], "avi": ["-c:a", "libmp3lame", "-q:a", "2"],
                       "wmv": ["-c:a", "wmav2", "-b:a", "192k", "-ac", "2"]}


@dataclass
class OpcionesVideo:
    submodo: str = "convert"            # 'convert', 'compress' o 'extract'
    destino: Destino = field(default_factory=Destino)
    formato: str = FORMATOS_VIDEO[0]    # convert
    resolucion: str = VID_RES_OPCIONES[0]
    gpu: bool = False
    codec: str = CODECS_COMPRESION[0]   # compress
    nivel: str = NIVELES_COMPRESION[2]
    conservar_audio: bool = True
    formato_audio: str = "mp3"          # extract
    # --- avanzadas: tal como están no cambian nada ---
    desde: float = None                 # recorte, en segundos (None = desde el principio)
    hasta: float = None                 # None = hasta el final
    corte_exacto: bool = False          # recodifica para cortar en el cuadro justo (si no, en el cuadro clave anterior)
    girar: str = GIROS[0]
    voltear: str = VOLTEOS[0]
    fps: str = FPS_OPCIONES[0]
    subs_modo: str = SUBS_MODOS[0]
    subs_archivo: str = ""              # vacío: el archivo que se llama igual que el video
    anim_fps: str = "12"                # gif / webp animado
    anim_ancho: str = "480 px"
    unir_recodificar_todo: bool = False     # al unir: recodificar también los que ya tienen el formato de salida
    confirmar_ampliar: object = None        # al unir: f(texto) -> bool, si se pide más resolución de la que hay

    def con_filtros(self):
        return self.girar != GIROS[0] or self.voltear != VOLTEOS[0] or self.fps != FPS_OPCIONES[0]


# ------------------------------------------------------------------
#   VIDEO: armado de comandos (rutas GPU / mixta / CPU con reintento)
# ------------------------------------------------------------------
def _vid_audio_args(ext, info, modo, keep_audio=True, pistas=None):
    """
    Audio lo más fiel posible: se COPIA cuando el contenedor lo acepta.
    pistas: índices de las pistas de audio que van al archivo cuando tiene
    varias; solo se copia si TODAS se pueden copiar.
    """
    ac = info.get("acodec")
    if not ac:
        return []                                   # el archivo no trae audio
    audios = info.get("audios") or []
    if pistas and audios:
        elegidas = [audios[i] for i in pistas if 0 <= i < len(audios)] or audios[:1]
    else:
        elegidas = [{"codec": ac, "abr": info.get("abr")}]
    codecs = {a.get("codec") for a in elegidas}
    abr = elegidas[0].get("abr")
    if modo == "compress":
        if not keep_audio:
            return ["-an"]
        if codecs == {"aac"} and all(a.get("abr") is None or a.get("abr") <= 200_000
                                     for a in elegidas):
            return ["-c:a", "copy"]                 # ya es AAC ligero: no se recodifica
        return ["-c:a", "aac", "-b:a", "192k"]
    # Convertir (fiel)
    if ext == "mkv":
        return ["-c:a", "copy"]
    if ext in ("mp4", "mov"):
        copiables = {"aac", "mp3", "ac3", "eac3", "alac"}
        if ext == "mov":
            copiables |= {"pcm_s16le", "pcm_s24le"}
        if codecs <= copiables:
            return ["-c:a", "copy"]
        kbps = (abr or 320_000) / 1000
        br = "192k" if kbps <= 192 else ("256k" if kbps <= 256 else "320k")
        return ["-c:a", "aac", "-b:a", br]
    if ext == "avi":
        if codecs <= {"mp3", "ac3", "pcm_s16le"}:
            return ["-c:a", "copy"]
        return ["-c:a", "libmp3lame", "-q:a", "0"]
    if ext == "wmv":
        if codecs <= {"wmav2", "wmav1"}:
            return ["-c:a", "copy"]
        return ["-c:a", "wmav2", "-b:a", "192k", "-ac", "2"]       # WMA solo admite dos canales
    if ext == "webm":
        if codecs <= {"opus", "vorbis"}:
            return ["-c:a", "copy"]
        return ["-c:a", "libopus", "-b:a", "160k"]     # WebM solo admite Opus y Vorbis
    return ["-c:a", "aac", "-b:a", "192k"]


# Subtítulos de texto (sin -map, FFmpeg pasa el primero solo a MKV; a MP4/MOV ninguno)
_VID_SUBS_TEXTO = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}


# De imagen: solo caben en MKV
_VID_SUBS_IMAGEN = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}


def _vid_mapas(info, pistas, ext, subs=None):
    """
    -map para quedarse con las pistas de audio elegidas (sin -map, FFmpeg deja
    solo una) y con los subtítulos elegidos. subs=None: como FFmpeg lo elegiría
    solo (en MKV, el primer subtítulo de texto; a MP4/MOV ninguno).
    """
    mapas = ["-map", "0:V:0?"]
    for i in pistas or []:
        mapas += ["-map", f"0:a:{i}"]
    if subs is None:
        if ext == "mkv":
            k = next((j for j, c in enumerate(info.get("subs") or []) if c in _VID_SUBS_TEXTO), None)
            if k is not None:
                mapas += ["-map", f"0:s:{k}"]
    else:
        for k in subs:
            mapas += ["-map", f"0:s:{k}"]
        if subs and ext == "mkv":
            mapas += ["-map", "0:t?"]          # fuentes que usan los subtítulos ASS
    return mapas


def _vid_subs_compatibles(subs, ext):
    """Índices de los subtítulos que caben en ese formato de salida."""
    if ext == "mkv":
        validos = _VID_SUBS_TEXTO | _VID_SUBS_IMAGEN
    elif ext in ("mp4", "mov"):
        validos = _VID_SUBS_TEXTO
    else:
        return []                              # AVI / WMV no guardan subtítulos
    return [k for k, s in enumerate(subs or []) if s.get("codec") in validos]


def _vid_nombres_audio(info, pistas, ext):
    """Con varias pistas en MP4/MOV, el nombre que muestra el reproductor (ahí el título no se guarda)."""
    if ext not in ("mp4", "mov") or not pistas or len(pistas) < 2:
        return []
    audios = info.get("audios") or []
    args = []
    for n, i in enumerate(pistas):
        a = audios[i] if 0 <= i < len(audios) else {}
        nombre = a.get("titulo") or _idioma_nombre(a.get("idioma"))
        if nombre and nombre != "sin idioma":
            args += [f"-metadata:s:a:{n}", f"handler_name={nombre}"]
    return args


def _vid_subs_args(info, subs, ext):
    """
    Códec de los subtítulos elegidos: en MP4/MOV van como texto (mov_text) con
    su nombre visible en el reproductor; en MKV, tal cual (mov_text pasa a SRT).
    """
    if not subs:
        return []
    todos = info.get("subs_info") or []
    if ext in ("mp4", "mov"):
        args = ["-c:s", "mov_text"]
        for n, k in enumerate(subs):
            s = todos[k] if k < len(todos) else {}
            nombre = s.get("titulo") or _idioma_nombre(s.get("idioma"))
            if not nombre or nombre == "sin idioma":
                nombre = f"Subtítulo {n + 1}"
            args += [f"-metadata:s:s:{n}", f"handler_name={nombre}"]
        return args
    if ext == "mkv":
        args = ["-c:s", "copy"]
        for n, k in enumerate(subs):
            if k < len(todos) and todos[k].get("codec") == "mov_text":
                args += [f"-c:s:{n}", "srt"]        # mov_text no existe en MKV
        return args
    return []


def _vid_pix(encoder, diez):
    """Formato de píxel de salida (H.264 SIEMPRE 8 bits 4:2:0)."""
    if encoder.endswith("_nvenc"):
        return "p010le" if (diez and encoder != "h264_nvenc") else "yuv420p"
    if encoder in ("libx265", "libsvtav1", "libaom-av1") and diez:
        return "yuv420p10le"
    return "yuv420p"


def _vid_args_encoder(encoder, q, preset, caps):
    if encoder.endswith("_nvenc"):
        flags = caps["nvenc"].get(encoder) or ()
        return ["-c:v", encoder, "-preset", str(preset), "-rc", "vbr",
                "-cq", str(q), "-b:v", "0", *flags]
    if encoder == "libx264":
        return ["-c:v", "libx264", "-preset", str(preset), "-crf", str(q)]
    if encoder == "libx265":
        return ["-c:v", "libx265", "-preset", str(preset), "-crf", str(q),
                "-x265-params", "log-level=error"]
    if encoder == "libsvtav1":
        return ["-c:v", "libsvtav1", "-preset", str(preset), "-crf", str(q)]
    if encoder == "libaom-av1":
        return ["-c:v", "libaom-av1", "-crf", str(q), "-b:v", "0",
                "-cpu-used", "4", "-row-mt", "1"]
    if encoder == "libvpx-vp9":
        return ["-c:v", "libvpx-vp9", "-crf", str(q), "-b:v", "0", "-row-mt", "1",
                "-cpu-used", "3", "-deadline", "good"]
    if encoder == "mpeg4":
        return ["-c:v", "mpeg4", "-q:v", "2", "-tag:v", "XVID"]
    if encoder == "wmv2":
        return ["-c:v", "wmv2", "-q:v", "2"]
    return ["-c:v", encoder]


def _vid_gpu_total_posible(info):
    """¿Se puede NVDEC -> scale_cuda -> NVENC sin bajar cuadros a la RAM?"""
    vc = info.get("vcodec")
    if not info.get("ok") or vc not in NVDEC_CODECS:
        return False
    if info.get("rotado"):
        return False            # la rotación la aplica FFmpeg en la ruta mixta
    bits = info.get("bits") or 8
    if info.get("croma") != "420" or bits not in (8, 10):
        return False
    if vc == "h264" and bits != 8:
        return False            # H.264 de 10 bits: NVDEC solo desde la serie 50
    return True


def _vid_comando(decod, encoder, src, out, plan, info, caps):
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin"]
    if decod == "gpu_total":
        cmd += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
    elif decod == "gpu_dec":
        cmd += ["-hwaccel", "cuda"]
    cmd += plan.get("antes") or []                # recorte: -ss antes de la entrada (salto rápido)
    cmd += ["-i", src]
    cmd += plan.get("entrada_subs") or []         # subtítulos de un archivo aparte, como segunda entrada
    cmd += plan.get("mapas") or []                # varias pistas de audio (ver _vid_mapas)

    if decod == "copia":
        cmd += ["-c:v", "copy"]
    else:
        dims = plan["dims"]
        nvenc = encoder.endswith("_nvenc")
        diez = plan["diez"] and (not nvenc or caps["nvenc10"].get(encoder, False))
        if decod == "gpu_total":
            partes = []
            if dims:
                partes += [f"w={dims[0]}", f"h={dims[1]}", "interp_algo=lanczos"]
            if (info.get("bits") or 8) >= 10 and not diez:
                partes.append("format=nv12")      # 10 -> 8 bits dentro de la GPU
            # passthrough=0: el filtro entrega cuadros propios y NVENC no agota
            # el pool limitado del decodificador (lookahead / B-frames)
            partes.append("passthrough=0")
            cmd += ["-vf", "scale_cuda=" + ":".join(partes)]
        else:
            # Reescalar y, después, lo que pidan las opciones avanzadas (girar, cuadros/s, subtítulos quemados)
            cadena = ([f"scale={dims[0]}:{dims[1]}:flags=lanczos"] if dims else []) + (plan.get("filtros") or [])
            if cadena:
                cmd += ["-vf", ",".join(cadena)]
            cmd += ["-pix_fmt", _vid_pix(encoder, diez)]
        cmd += _vid_args_encoder(encoder, plan["q"].get(encoder),
                                      plan["preset"].get(encoder), caps)

    es_hevc = plan["codec"] == "hevc" or (decod == "copia" and info.get("vcodec") == "hevc")
    if es_hevc and plan["ext"] in ("mp4", "mov"):
        cmd += ["-tag:v", "hvc1"]                 # para que Apple/QuickTime lo reproduzca
    # Copiando también la imagen, los dos empiezan en el mismo cuadro clave: el audio se copia igual
    cmd += plan.get("audio_copiado", plan["audio"]) if decod == "copia" else plan["audio"]
    cmd += plan.get("subs") or []                 # subtítulos elegidos y nombres de las pistas
    cmd += plan.get("despues") or []              # recorte: -t (cuánto dura el tramo)
    if plan["ext"] in ("mp4", "mov"):
        cmd += ["-movflags", "+faststart"]
    cmd.append(out)
    return cmd


# Líneas de FFmpeg que indican que el DECODIFICADOR no pudo con el archivo
# (el código de salida 69 de FFmpeg 7 = "tasa de errores de decodificación excedida")
_VID_RE_ERR_DECOD = re.compile(
    r"decode error rate|\[vist#[^\]]*\].*(error submitting packet to decoder|decoding error)"
    r"|failed setup for format cuda|hwaccel initiali[sz]ation returned error"
    r"|no decoder surfaces left|hardware is lacking required capabilities"
    r"|(cuvid|nvdec).*(error|fail)", re.I)


def _vid_linea_error(ultimas):
    """La línea más útil del final del log de FFmpeg (no la de progreso ni 'Conversion failed!')."""
    for linea in reversed(ultimas or []):
        baja = linea.lower()
        if baja.startswith(("frame=", "size=", "video:", "[out#")) or "conversion failed" in baja \
                or "qavg:" in baja or baja.startswith("exiting with"):
            continue
        return linea[:140]
    return (ultimas[-1] if ultimas else "FFmpeg falló")[:140]


def _vid_ejecutar(ctx, cmd, dur, verbo, etiqueta, color, cwd=None):
    """Corre FFmpeg mostrando el % real. Devuelve (código, últimas líneas, ¿error de decodificación?)."""
    proc = ctx.proceso = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, encoding="utf-8", errors="replace",
        startupinfo=get_startup_info(), cwd=cwd,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ultimas = []
    err_decod = False
    ultimo_ui = 0.0
    for line in proc.stdout:
        linea = line.strip()
        if linea:
            ultimas.append(linea)
            del ultimas[:-12]
            if not err_decod and _VID_RE_ERR_DECOD.search(linea):
                err_decod = True
        if dur:
            tm = re.search(r"time=(\d{2}):(\d{2}):(\d{2}\.\d{2})", line)
            if tm and time.time() - ultimo_ui >= 0.25:
                ultimo_ui = time.time()
                h, m, s = tm.groups()
                progress = min(1.0, max(0.0, (int(h) * 3600 + int(m) * 60 + float(s)) / dur))
                perc = int(progress * 100)
                texto = f"{verbo} · {etiqueta} · {perc}%" if etiqueta else f"{verbo}... {perc}%"
                ctx.progreso(progress)
                ctx.estado(texto, color)
    proc.wait()
    codigo = proc.returncode
    return codigo, ultimas, (err_decod or codigo == 69)


# ------------------------------------------------------------------
#   OPCIONES AVANZADAS: filtros, subtítulos de un archivo aparte y animaciones
# ------------------------------------------------------------------
def _vid_filtros(op, info):
    """
    Lo que pide el usuario sobre la imagen, en orden: girar, voltear y cuadros por segundo.
    Devuelve (filtros, notas). Los cuadros por segundo solo bajan: subirlos repetiría cuadros.
    """
    filtros, notas = [], []
    giro = {GIROS[1]: "transpose=clock", GIROS[2]: "transpose=cclock", GIROS[3]: "hflip,vflip"}.get(op.girar)
    if giro:
        filtros.append(giro)
        notas.append(f"girado {op.girar}")
    volteo = {VOLTEOS[1]: "hflip", VOLTEOS[2]: "vflip"}.get(op.voltear)
    if volteo:
        filtros.append(volteo)
        notas.append("volteado")
    if op.fps != FPS_OPCIONES[0]:
        actual = info.get("fps")
        if actual and actual <= float(op.fps) + 0.5:
            notas.append(f"ya va a {actual:.3g} cuadros/s: no se cambian")
        else:
            filtros.append(f"fps={op.fps}")
            notas.append(f"{op.fps} cuadros/s")
    return filtros, notas


def buscar_subtitulos(video):
    """El .srt / .vtt / .ass que acompaña a un video: se llama igual, o igual + '.es', '.en'… None si no hay."""
    carpeta, nombre = os.path.split(video)
    base = os.path.splitext(nombre)[0]
    for ext in EXT_SUBS:
        ruta = os.path.join(carpeta, base + ext)
        if os.path.isfile(ruta):
            return ruta
    try:
        vecinos = sorted(os.listdir(carpeta or "."))
    except OSError:
        return None
    prefijo = base.casefold() + "."
    for n in vecinos:
        if n.casefold().startswith(prefijo) and os.path.splitext(n)[1].lower() in EXT_SUBS:
            return os.path.join(carpeta, n)
    return None


def _subs_a_utf8(origen, carpeta):
    """
    Deja en 'carpeta' una copia de los subtítulos en UTF-8 y con nombre simple (subs.srt); devuelve ese nombre.
    Muchos .srt en español vienen en la codificación de Windows y FFmpeg mostraría los acentos rotos; y con un
    nombre simple no hay que escapar nada dentro del filtro (rutas con ':' o comillas lo rompen).
    """
    with open(origen, "rb") as f:
        crudo = f.read()
    if crudo[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texto = crudo.decode("utf-16", errors="replace")
    else:
        try:
            texto = crudo.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = crudo.decode("cp1252", errors="replace")
    nombre = "subs" + os.path.splitext(origen)[1].lower()
    with open(os.path.join(carpeta, nombre), "w", encoding="utf-8", newline="\n") as f:
        f.write(texto)
    return nombre


def _vid_codec_subs_externos(nombre_subs, ext):
    """Cómo se guarda, en cada formato de salida, un subtítulo que viene de un archivo aparte."""
    if ext in ("mp4", "mov"):
        return "mov_text"
    if ext == "webm":
        return "webvtt"
    return "ass" if nombre_subs.endswith((".ass", ".ssa")) else "srt"     # MKV


def _vid_ancho_visible(info, op):
    """El ancho con el que se ve el video, ya con su rotación y con el giro que pida el usuario."""
    w, h = info.get("w") or 0, info.get("h") or 0
    if info.get("giro90"):
        w, h = h, w
    if op.girar in (GIROS[1], GIROS[2]):
        w, h = h, w
    return w


def _vid_animar(source_path, op, ctx, info, folder, base, antes, despues, dur):
    """GIF o WebP animado de un video (o de un tramo). Sin audio. Devuelve (ok, mensaje)."""
    ext = "gif" if op.formato.startswith("gif") else "webp"
    out_path = _ruta_unica(os.path.join(folder, f"{base}.{ext}"))
    cadena = [f for f in _vid_filtros(op, info)[0] if not f.startswith("fps=")]
    cadena.append(f"fps={op.anim_fps}")
    pedido = re.match(r"\d+", op.anim_ancho or "")
    visible = _vid_ancho_visible(info, op)
    if pedido and (not visible or int(pedido.group()) < visible):       # nunca amplía
        cadena.append(f"scale={pedido.group()}:-2:flags=lanczos")
    if ext == "gif":
        # La paleta se calcula del propio video (si no, el GIF sale con los 256 colores genéricos y bandas)
        vf = ",".join(cadena) + ",split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a"
        codec = ["-loop", "0"]
    else:
        vf = ",".join(cadena)
        codec = ["-c:v", "libwebp_anim", "-lossless", "0", "-q:v", "72", "-compression_level", "4", "-loop", "0"]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", *antes, "-i", source_path, "-vf", vf, "-an", "-sn",
           *codec, *despues, out_path]
    if _DMT_DIAG:
        print(f"[Video] Animación: {' '.join(cmd)}")
    ctx.estado(f"Creando {ext.upper()}…", "#1f6aa5")
    codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, dur, f"Creando {ext.upper()}", "", "#1f6aa5")
    if ctx.saltar or codigo != 0:
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        if ctx.saltar:
            return False, "CANCELADO"
        ctx.estado("❌ Error", "red")
        return False, f"ERROR: {_vid_linea_error(ultimas)[:70]}"
    ctx.estado("✅ Finalizado", "#2cc985")
    partes = [f"{ext.upper()} animado", f"{op.anim_fps} cuadros/s"]
    try:
        partes.append(f"{os.path.getsize(out_path) / (1024 * 1024):.1f} MB")
    except OSError:
        pass
    return True, " · ".join(partes)


def convertir(source_path, op, ctx):
    out_path = ""
    tmp_subs = None         # carpeta temporal con la copia de los subtítulos de un archivo aparte
    if not os.path.exists(source_path):
        return False, "❌ ARCHIVO NO ENCONTRADO"

    def _estado(texto, color):
        ctx.estado(texto, color)

    def _borrar_salida():
        if out_path and os.path.exists(out_path):
            try: os.remove(out_path)
            except Exception: pass

    try:
        # ============================================
        # LÓGICA DE CARPETAS (DINÁMICA)
        # ============================================
        folder = op.destino.carpeta_para(source_path)
        ctx.salida(folder)
        base = os.path.splitext(os.path.basename(source_path))[0]

        info = vid_info(source_path)
        dur = info.get("dur") or get_duration(source_path)

        # Recorte: -ss ANTES de la entrada (salta directo, sin leer lo anterior) y -t con lo que dura el tramo.
        # 'dur' pasa a ser la del tramo: el avance se mide contra lo que de verdad se va a procesar.
        try:
            ini, fin, dur = ajustar_tramo(op.desde, op.hasta, dur)
        except ValueError as e:
            return False, f"⏭ Omitido ({e})"
        antes = ["-ss", sello(ini)] if ini else []
        despues = ["-t", sello(fin - (ini or 0))] if fin else []
        nota_recorte = (f"recorte {formato_tiempo(ini or 0)} – {formato_tiempo(fin) if fin else 'final'}"
                        if (ini or fin) else "")

        # ============================================
        # MODO 3: EXTRAER AUDIO (copia directa si ya viene en ese formato)
        # ============================================
        if op.submodo == "extract":
            if info.get("ok") and not info.get("acodec"):
                return False, "❌ El video no tiene pista de audio"
            fmt = op.formato_audio
            tabla = [
                ("wav",  "wav",  ["-c:a", "pcm_s16le"],                 {"pcm_s16le"}),
                ("aac",  "m4a",  ["-c:a", "aac", "-b:a", "192k"],       {"aac"}),
                ("alac", "m4a",  ["-c:a", "alac"],                      {"alac"}),
                ("flac", "flac", ["-c:a", "flac"],                      {"flac"}),
                ("opus", "opus", ["-c:a", "libopus", "-b:a", "128k"],   {"opus"}),
                ("ogg",  "ogg",  ["-c:a", "libvorbis", "-q:a", "5"],    {"vorbis"}),
                ("wma",  "wma",  ["-c:a", "wmav2", "-b:a", "192k", "-ac", "2"], {"wmav2"}),
                ("ac3",  "ac3",  ["-c:a", "ac3", "-b:a", "192k"],       {"ac3"}),
                ("aiff", "aiff", ["-c:a", "pcm_s16be"],                 {"pcm_s16be"}),
            ]
            tgt_ext, a_codec, copiables = "mp3", ["-c:a", "libmp3lame", "-q:a", "2"], {"mp3"}
            for clave, ext_t, args, cop in tabla:
                if clave in fmt:
                    tgt_ext, a_codec, copiables = ext_t, args, cop
                    break
            # Varias pistas de audio: se eligen cuáles extraer (un archivo por pista)
            audios = info.get("audios") or []
            pistas = [None]                 # None: la que elige FFmpeg, como siempre
            if len(audios) >= 2:
                pistas = pistas_para(ctx, source_path, audios, "extract", multiple=True)
                if not pistas:
                    return False, "⏭ Omitido (no se eligió ninguna pista de audio)"
            varias = len(pistas) > 1
            idiomas = [str(audios[i].get("idioma") or "").lower() if i is not None else ""
                       for i in pistas]
            hechas, directas, ultimas = 0, 0, []
            for n, pista in enumerate(pistas, start=1):
                sufijo = ""
                if varias:
                    idioma = idiomas[n - 1]
                    sufijo = (f" [{idioma}]" if idioma and idioma != "und" and idiomas.count(idioma) == 1
                              else f" [pista {pista + 1}]")
                out_path = _ruta_unica(os.path.join(folder, f"{base}{sufijo}.{tgt_ext}"))
                codec_src = info.get("acodec") if pista is None else audios[pista].get("codec")
                mapa = [] if pista is None else ["-map", f"0:a:{pista}"]
                canales = next((a.get("canales") for k, a in enumerate(audios) if k == (pista or 0)), None) or 2
                intentos = []
                if codec_src in copiables:
                    intentos.append((["-c:a", "copy"], "copia directa"))
                intentos.append((a_codec + (OPUS_ENVOLVENTE if tgt_ext == "opus" and canales > 2 else []), ""))
                for args, etiqueta in intentos:
                    salto, resto = antes, []
                    if ini and etiqueta:
                        # Copiando, el salto rápido arranca en el cuadro clave del VIDEO y arrastraba segundos de más: se
                        # salta cerca y el tramo justo se corta a la salida (sin decodificar: igual de rápido)
                        cerca = max(0.0, ini - 30)
                        salto, resto = (["-ss", sello(cerca)] if cerca else []), ["-ss", sello(ini - cerca)]
                    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", *salto, "-i", source_path, *mapa,
                           "-vn", "-sn", "-dn", *args, *resto, *despues, out_path]
                    rotulo = " · ".join(x for x in ((f"pista {n}/{len(pistas)}" if varias else ""),
                                                    etiqueta) if x)
                    codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, dur, "Extrayendo", rotulo, "#e67e22")
                    if ctx.saltar:
                        _borrar_salida()
                        return False, "CANCELADO"
                    if codigo == 0:
                        hechas += 1
                        directas += bool(etiqueta)
                        break
                    _borrar_salida()
            if hechas == len(pistas):
                _estado("✅ Finalizado", "#2cc985")
                cola = f" · {nota_recorte}" if nota_recorte else ""
                if varias:
                    return True, (f"{hechas} pistas de audio extraídas"
                                  + (" (copia directa)" if directas == hechas else "") + cola)
                return True, ("Audio: copia directa" if directas else "Audio extraído") + cola
            if hechas:
                _estado("⚠️ Terminado con errores", "orange")
                return True, (f"{hechas}/{len(pistas)} pistas extraídas "
                              f"(error: {_vid_linea_error(ultimas)[:40]})")
            _estado("❌ Error", "red")
            return False, f"ERROR: {_vid_linea_error(ultimas)[:60]}"

        # ============================================
        # GIF / WEBP ANIMADO (sin audio; no pasa por las rutas de GPU)
        # ============================================
        if op.submodo == "convert" and op.formato in ANIMADOS:
            return _vid_animar(source_path, op, ctx, info, folder, base, antes, despues, dur)

        # ============================================
        # MODOS 1 y 2: plan (códec, resolución, calidad, audio)
        # ============================================
        _estado("Analizando video…", "#888888")
        caps = ffmpeg_capacidades()
        svt = "libsvtav1" in caps["encoders"]

        if op.submodo == "convert":
            fmt = op.formato
            quiere_gpu = op.gpu
            if "webm" in fmt:    codec, ext = "vp9", "webm"
            elif "H.265" in fmt: codec, ext = "hevc", "mp4"
            elif "AV1" in fmt:   codec, ext = "av1", ("mkv" if "mkv" in fmt else "mp4")
            elif "H.264" in fmt: codec, ext = "h264", "mp4"
            elif "mov" in fmt:   codec, ext = "h264", "mov"
            elif "avi" in fmt:   codec, ext = "mpeg4", "avi"
            elif "wmv" in fmt:   codec, ext = "wmv2", "wmv"
            else:                codec, ext = "h264", "mp4"
            corto = vid_altura_objetivo(op.resolucion)
            sufijo, verbo, color = "_conv", "Convirtiendo", "#1f6aa5"
        else:
            quiere_gpu = op.gpu
            codec = "av1" if "AV1" in op.codec else "hevc"
            ext = "mp4"
            corto = vid_altura_objetivo(op.resolucion)
            sufijo, verbo, color = "_mini", "Comprimiendo", "#2cc985"

        enc_gpu = {"h264": "h264_nvenc", "hevc": "hevc_nvenc", "av1": "av1_nvenc"}.get(codec)
        enc_cpu = {"h264": "libx264", "hevc": "libx265",
                   "av1": "libsvtav1" if svt else "libaom-av1",
                   "mpeg4": "mpeg4", "wmv2": "wmv2", "vp9": "libvpx-vp9"}[codec]

        if op.submodo == "convert":
            q = {enc_cpu: VID_CALIDAD_FIEL.get(enc_cpu)}
            preset = {enc_cpu: 6 if enc_cpu == "libsvtav1" else "medium"}
            if enc_gpu:
                q[enc_gpu] = VID_CALIDAD_FIEL[enc_gpu]
                preset[enc_gpu] = "p6"
        else:
            idx = NIVELES_COMPRESION.index(op.nivel)
            q = {enc_cpu: VID_NIVELES[enc_cpu][idx], enc_gpu: VID_NIVELES[enc_gpu][idx]}
            preset = {enc_gpu: "p7" if idx >= 3 else "p5",
                      enc_cpu: (5 if idx >= 3 else 7) if enc_cpu == "libsvtav1"
                               else ("slow" if idx >= 3 else "medium")}

        dims = vid_dims_objetivo(info, corto) if info.get("ok") else None
        # Pistas de audio y subtítulos: si hay algo que elegir (varias pistas de
        # audio o subtítulos que quepan en el formato de salida) se pregunta.
        # Convertir marca todo de entrada; reducir tamaño, solo el audio
        # principal y sin subtítulos (pesa menos), pero siempre deja marcar más.
        audios = info.get("audios") or []
        subs = info.get("subs_info") or []
        conservar_audio = (op.conservar_audio
                           if op.submodo == "compress" else True)
        principal = next((i for i, a in enumerate(audios) if a.get("defecto")), 0)
        compat = _vid_subs_compatibles(subs, ext)
        elegir_audio = audios if (len(audios) >= 2 and conservar_audio) else []
        pistas_audio, subs_elegidos = None, None
        if elegir_audio or compat:
            eleccion = pistas_subs_para(ctx, source_path, elegir_audio, subs, compat,
                                              op.submodo, ext, principal)
            if eleccion is None:
                return False, "⏭ Omitido (elegiste omitir este archivo)"
            pistas_audio, subs_elegidos = eleccion["audio"], eleccion["subs"]
            if pistas_audio is None and audios and conservar_audio:
                pistas_audio = [principal]      # con -map hay que decir cuál: la principal
        plan = {
            "codec": codec, "ext": ext, "dims": dims, "q": q, "preset": preset,
            "diez": codec in ("hevc", "av1") and (info.get("bits") or 8) >= 10,
            "audio": _vid_audio_args(ext, info, op.submodo,
                                          keep_audio=conservar_audio, pistas=pistas_audio),
            "mapas": (_vid_mapas(info, pistas_audio if conservar_audio else [], ext, subs_elegidos)
                      if (pistas_audio or subs_elegidos is not None) else []),
            "subs": (_vid_subs_args(info, subs_elegidos, ext)
                     + _vid_nombres_audio(info, pistas_audio if conservar_audio else [], ext)),
            "antes": antes, "despues": despues,
        }
        out_path = _ruta_unica(os.path.join(folder, f"{base}{sufijo}.{ext}"))

        notas = []
        # --- Opciones avanzadas: girar / voltear / cuadros por segundo y subtítulos de un archivo aparte ---
        filtros, notas_filtros = _vid_filtros(op, info)
        notas += notas_filtros
        quemar = False
        if op.subs_modo != SUBS_MODOS[0]:
            archivo = op.subs_archivo or buscar_subtitulos(source_path)
            if not archivo or not os.path.isfile(archivo):
                notas.append("sin subtítulos: no hay un .srt que se llame igual que el video")
            elif op.subs_modo == SUBS_MODOS[1] and ext in ("avi", "wmv"):
                notas.append(f"{ext.upper()} no guarda subtítulos como pista: elige «Quemados en la imagen»")
            else:
                tmp_subs = tempfile.mkdtemp(prefix="dmt_subs_")
                nombre_subs = _subs_a_utf8(archivo, tmp_subs)
                quemar = op.subs_modo == SUBS_MODOS[2]
                if quemar:
                    # Con el salto rápido (-ss antes de la entrada) el video empieza en 0 y los subtítulos
                    # quedarían adelantados: se le devuelve su hora real, se dibujan y se vuelve a poner en 0.
                    filtros += ([f"setpts=PTS+{sello(ini)}/TB", f"subtitles={nombre_subs}", "setpts=PTS-STARTPTS"]
                                if ini else [f"subtitles={nombre_subs}"])
                    notas.append("subtítulos quemados")
                elif (ini or fin) and not ajustar_archivo(os.path.join(tmp_subs, nombre_subs),
                                                          lambda cues: recortar_cues(cues, ini or 0, fin)):
                    notas.append("sin subtítulos: no dicen nada en ese tramo")
                else:
                    # Los tiempos del tramo se los pone ajustar_archivo: con -ss, FFmpeg desacomodaba todas las frases
                    # si una ya venía empezada en el corte
                    plan["entrada_subs"] = ["-i", os.path.join(tmp_subs, nombre_subs)]
                    # Con una segunda entrada hay que decir qué va al archivo: lo mismo que FFmpeg elegiría solo
                    if not plan["mapas"]:
                        plan["mapas"] = _vid_mapas(info, [principal] if (audios and conservar_audio) else [], ext, None)
                    if subs_elegidos is not None:
                        n = len(subs_elegidos)
                    else:
                        n = 1 if (ext == "mkv" and any(c in _VID_SUBS_TEXTO for c in info.get("subs") or [])) else 0
                    plan["mapas"] = plan["mapas"] + ["-map", "1:0"]
                    plan["subs"] = plan["subs"] + [f"-c:s:{n}", _vid_codec_subs_externos(nombre_subs, ext),
                                                   f"-metadata:s:s:{n}",
                                                   ("handler_name" if ext in ("mp4", "mov") else "title") + "=Subtítulos"]
                    notas.append("subtítulos como pista")
        plan["filtros"] = filtros
        if nota_recorte:
            notas.append(nota_recorte)
        oculto_v = False
        if ext not in ("mp4", "mov") and plan["audio"][:2] == ["-c:a", "copy"]:
            # MKV, AVI, WEBM y WMV no guardan la nota de "empieza aquí" de un recorte: copiando el audio saldría
            # también lo anterior al corte. Ahí se recodifica solo el audio.
            oculto_v = info.get("vcodec") == codec and inicio_oculto(source_path) > 0
            if ini or oculto_v or inicio_oculto(source_path, "a:0") > AUDIO_OCULTO_MIN:
                plan["audio_copiado"] = plan["audio"]
                plan["audio"] = _AUDIO_RECODIFICADO.get(ext, ["-c:a", "aac", "-b:a", "256k"])
        usar_nvenc = bool(quiere_gpu and enc_gpu and caps["nvenc"].get(enc_gpu) is not None)
        if quiere_gpu and enc_gpu and not usar_nvenc:
            nombre_codec = {"h264": "H.264", "hevc": "H.265", "av1": "AV1"}.get(codec, codec.upper())
            notas.append(f"{nombre_codec} por CPU (esta GPU no lo codifica)")
        if (usar_nvenc and plan["diez"] and not caps["nvenc10"].get(enc_gpu, False)):
            notas.append("GPU sin 10 bits: salida en 8 bits")

        # Remux: mismo códec y sin reescalar = copia idéntica en segundos. Si hay que tocar la imagen
        # (girar, cuadros/s, quemar subtítulos) o se pidió un corte exacto, hay que recodificar.
        vc = info.get("vcodec")
        remux = (op.submodo == "convert" and info.get("ok") and not dims and vc == codec
                 and (codec != "h264" or ((info.get("bits") or 8) == 8 and info.get("croma") == "420"))
                 and (ext not in ("mp4", "mov") or codec in ("h264", "hevc", "av1", "mpeg4"))
                 and not filtros and not (op.corte_exacto and nota_recorte) and not oculto_v)
        if remux and nota_recorte:
            notas.append("corte en el cuadro clave anterior")

        # Archivos que la GPU ya no pudo decodificar en esta sesión: se van
        # directo a "CPU decodifica" en vez de fallar otra vez en NVDEC.
        try:
            _st = os.stat(source_path)
            clave_src = (os.path.normcase(os.path.abspath(source_path)), _st.st_size, int(_st.st_mtime))
        except OSError:
            clave_src = None
        sin_nvdec = clave_src is not None and clave_src in _vid_sin_nvdec

        nvdec_ok = caps["nvdec"] and vc in NVDEC_CODECS and not sin_nvdec
        intentos = []
        if remux:
            intentos.append(("copia", None))
        if usar_nvenc:
            # Los filtros de las opciones avanzadas trabajan en la RAM: con ellos no hay ruta completa en GPU
            if caps["gpu_total"] and not sin_nvdec and _vid_gpu_total_posible(info) and not filtros:
                intentos.append(("gpu_total", enc_gpu))
            if nvdec_ok:
                intentos.append(("gpu_dec", enc_gpu))
            intentos.append(("cpu_dec", enc_gpu))
            intentos.append(("cpu", enc_cpu))            # último recurso: todo en CPU
        else:
            if nvdec_ok:
                intentos.append(("gpu_dec", enc_cpu))    # la GPU solo decodifica
            intentos.append(("cpu", enc_cpu))

        ETIQUETAS = {
            "copia": "copia directa (sin recodificar)",
            "gpu_total": "GPU completa",
            "cpu_dec": "CPU decodifica + GPU codifica",
            "cpu": "CPU",
        }
        nombre_src = os.path.basename(source_path)
        ultimas, fallidos = [], 0
        for decod, encoder in intentos:
            usa_nvdec = decod in ("gpu_total", "gpu_dec")
            if usa_nvdec and sin_nvdec:
                continue        # NVDEC ya falló con este archivo: no se repite el intento
            if decod == "gpu_dec":
                etiqueta = ("GPU decodifica + codifica" if encoder.endswith("_nvenc")
                            else "GPU decodifica + CPU codifica")
            else:
                etiqueta = ETIQUETAS[decod]
            corta = {"copia": "copia", "gpu_total": "GPU", "cpu": "CPU"}.get(
                decod, "GPU" if (encoder or "").endswith("_nvenc") and decod == "gpu_dec" else "GPU+CPU")
            cmd = _vid_comando(decod, encoder, source_path, out_path, plan, info, caps)
            if _DMT_DIAG:
                print(f"[Video] {etiqueta}: {' '.join(cmd)}")
            _estado(f"{verbo} · {corta}…", color)
            # Los subtítulos quemados se leen de la carpeta temporal por su nombre simple: FFmpeg corre ahí
            codigo, ultimas, err_decod = _vid_ejecutar(ctx, cmd, dur, verbo, corta, color,
                                                       cwd=tmp_subs if quemar else None)
            if ctx.saltar:
                _borrar_salida()
                return False, "CANCELADO"
            if codigo == 0:
                _estado("✅ Finalizado", "#2cc985")
                partes = [etiqueta]
                if pistas_audio and len(pistas_audio) > 1:
                    partes.append(f"{len(pistas_audio)} pistas de audio")
                if subs_elegidos:
                    partes.append(f"{len(subs_elegidos)} subtítulo{'s' if len(subs_elegidos) > 1 else ''}")
                if dims and decod != "copia":
                    girado = op.girar in (GIROS[1], GIROS[2])
                    partes.append(f"{dims[1]}x{dims[0]}" if girado else f"{dims[0]}x{dims[1]}")
                if sin_nvdec:
                    partes.append("la GPU no decodifica este archivo")
                elif fallidos:
                    partes.append("con reintento")
                partes += notas
                return True, " · ".join(partes)
            fallidos += 1
            if usa_nvdec and err_decod:
                # El decodificador de la GPU (NVDEC) no soporta este archivo:
                # se saltan las demás rutas que también decodifican en GPU.
                sin_nvdec = True
                if clave_src is not None:
                    _vid_sin_nvdec.add(clave_src)
                print(f"[Video] {nombre_src}: la GPU no puede decodificarlo → se decodifica en CPU")
            else:
                print(f"[Video] {nombre_src}: falló '{etiqueta}' ({codigo}): {_vid_linea_error(ultimas)}")
            if _DMT_DIAG:
                print(f"         {' | '.join(ultimas[-4:])}")
            _borrar_salida()

        _estado("❌ Error", "red")
        return False, f"ERROR: {_vid_linea_error(ultimas)[:70]}"

    except Exception as e:
        _borrar_salida()
        return False, str(e)
    finally:
        if tmp_subs:
            shutil.rmtree(tmp_subs, ignore_errors=True)


# ------------------------------------------------------------------
#   UNIR VARIOS VIDEOS EN UNO
# ------------------------------------------------------------------
def _vid_formato_destino(op):
    """(códec, extensión) que pide la pestaña: la de convertir o la de reducir tamaño."""
    if op.submodo == "compress":
        return ("av1" if "AV1" in op.codec else "hevc"), "mp4"
    fmt = op.formato
    if "webm" in fmt:
        return "vp9", "webm"
    if "H.265" in fmt:
        return "hevc", "mp4"
    if "AV1" in fmt:
        return "av1", ("mkv" if "mkv" in fmt else "mp4")
    if "mov" in fmt:
        return "h264", "mov"
    if "avi" in fmt:
        return "mpeg4", "avi"
    if "wmv" in fmt:
        return "wmv2", "wmv"
    return "h264", "mp4"


def _vid_huella(info):
    """Lo que tiene que coincidir entre dos videos para poder pegarlos sin recodificar."""
    audio = (info.get("audios") or [{}])[0]
    return (info.get("vcodec"), info.get("w"), info.get("h"), info.get("pix_fmt"), info.get("perfil"),
            info.get("nivel"), round(info.get("fps") or 0, 2), info.get("giro"),
            audio.get("codec"), audio.get("frecuencia"), audio.get("canales"))


def _vid_lista_concat(rutas, carpeta):
    """El archivo de lista que lee FFmpeg para pegar videos tal cual (rutas con comillas incluidas)."""
    ruta = os.path.join(carpeta, "lista.txt")
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        for r in rutas:
            f.write("file '" + os.path.abspath(r).replace("\\", "/").replace("'", "'\\''") + "'\n")
    return ruta


# --- Unir recodificando solo los distintos ----------------------------------------------------------------
# Códecs con los que se puede pegar sin recodificar lo que ya coincide: (filtro a "Annex B", perfiles)
_UNIR_MIXTO = {
    "h264": ("h264_mp4toannexb", {"High": "high", "Main": "main", "Constrained Baseline": "baseline", "Baseline": "baseline"}),
    "hevc": ("hevc_mp4toannexb", {"Main": "main"}),
}
# Repetir los parámetros del códec en cada cuadro clave: así cada parte se decodifica bien aunque se salte a la mitad
_UNIR_REPETIR = {"libx264": ["-x264-params", "repeat-headers=1"], "libx265": ["-x265-params", "repeat-headers=1:log-level=error"]}


def _vid_visible(info, sar="1:1"):
    """(ancho, alto) tal como se ve en pantalla: con el giro del celular y los píxeles no cuadrados en cuenta."""
    w, h = info.get("w") or 0, info.get("h") or 0
    a, b = (int(x) if x.isdigit() else 1 for x in (sar.split(":") + ["1"])[:2])
    if a and b and a != b:
        w = int(round(w * a / b / 2)) * 2
    return (h, w) if info.get("giro90") else (w, h)


def objetivo_union(infos, op, flujos=None):
    """
    A qué se llevan todos al unir: {"w", "h", "fps", "fps_txt", "mayor": (w, h), "amplia"}.
    El tamaño y la orientación son los del video MÁS GRANDE (con "Original", tal cual; con 1080p, 2K..., llevado a
    esa resolución aunque haya que ampliar: 'amplia' lo avisa) y los cuadros por segundo, los del más fluido.
    """
    flujos = flujos or [None] * len(infos)
    vistos = [_vid_visible(i, (f or {}).get("sar") or "1:1") for i, f in zip(infos, flujos)]
    mayor = max(vistos, key=lambda d: d[0] * d[1])
    w, h = mayor
    corto = vid_altura_objetivo(op.resolucion)
    if corto and min(w, h) > 0 and min(w, h) != corto:
        f = corto / min(w, h)
        w, h = (corto, int(round(h * f / 2)) * 2) if w <= h else (int(round(w * f / 2)) * 2, corto)
    w, h = max(2, w - w % 2), max(2, h - h % 2)
    fps, fps_txt = 0.0, ""
    for i, f in zip(infos, flujos):
        media, exacto = i.get("fps") or 0.0, (f or {}).get("fps")
        valor = _fps(exacto) or 0.0
        # El valor exacto (30000/1001) si cuadra con el promedio; un video de cuadros variables declara disparates (90000)
        propio = (valor, exacto) if valor and media and abs(valor - media) <= media * 0.06 else (media, f"{media:.6g}")
        if propio[0] > fps + 0.01:
            fps, fps_txt = propio
    if not fps:
        fps, fps_txt = 30.0, "30"
    if op.fps != FPS_OPCIONES[0] and float(op.fps) < fps - 0.01:
        fps, fps_txt = float(op.fps), op.fps
    return {"w": w, "h": h, "fps": fps, "fps_txt": fps_txt, "mayor": mayor,
            "amplia": bool(corto) and min(mayor) < corto}


def _vid_igualar(obj, sar="1:1"):
    """El filtro que lleva un video al tamaño y a los cuadros/s de la unión, con franjas si su forma es otra."""
    cuadrado = "" if sar == "1:1" else "scale=trunc(iw*sar/2)*2:ih,setsar=1,"
    w, h = obj["w"], obj["h"]
    return (f"{cuadrado}scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={obj['fps_txt']},format=yuv420p")


def _vid_flujo(ruta):
    """Lo que tiene que calzar EXACTO entre dos videos para pegarlos sin recodificar (del primer video del archivo)."""
    codigo, out, _ = _ff_run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=codec_name,profile,pix_fmt,width,height,r_frame_rate,sample_aspect_ratio,field_order"
                              ":stream_side_data=rotation", "-of", "json", ruta], timeout=40)
    if codigo != 0:
        return None
    try:
        s = (json.loads(out or "{}").get("streams") or [None])[0]
    except ValueError:
        return None
    if not s:
        return None
    giro = 0
    for sd in s.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                giro = int(round(float(sd["rotation"]))) % 360
            except (TypeError, ValueError):
                giro = 1
    sar = s.get("sample_aspect_ratio") or "1:1"
    return {"codec": s.get("codec_name"), "perfil": s.get("profile"), "pix_fmt": s.get("pix_fmt"),
            "w": s.get("width"), "h": s.get("height"), "fps": s.get("r_frame_rate"),
            "sar": "1:1" if sar in ("0:1", "N/A") else sar, "giro": giro,
            "entrelazado": (s.get("field_order") or "progressive") not in ("progressive", "unknown"),
            # Un recorte sin recodificar esconde cuadros antes de empezar: pegado tal cual, volverían a salir
            "oculto": inicio_oculto(ruta) > 0}


def _vid_cuadros_y_duracion(ruta, flujo="v:0"):
    """(paquetes, segundos) del video (o de 'flujo') de 'ruta', contando sus paquetes (sin decodificar: es rápido)."""
    codigo, out, _ = _ff_run(["ffprobe", "-v", "error", "-select_streams", flujo, "-show_entries",
                              "packet=pts_time,duration_time", "-of", "csv=p=0", ruta], timeout=300)
    if codigo != 0:
        return 0, 0.0
    ini, fin, n = None, 0.0, 0
    for linea in out.split():
        campos = linea.split(",")           # "1.466667,0.033333," (ffprobe deja una coma al final)
        pts, dur = campos[0], (campos[1] if len(campos) > 1 else "")
        try:
            p = float(pts)
        except ValueError:
            continue
        try:
            d = float(dur)
        except ValueError:
            d = 0.0
        n += 1
        ini = p if ini is None else min(ini, p)
        fin = max(fin, p + d)
    return n, (fin - ini) if ini is not None else 0.0


def _vid_unir_revisar(salida, cuadros, duraciones, partes_recodificadas, con_audio):
    """
    ¿Quedó bien lo pegado? Los cuadros y la duración tienen que dar la suma de las partes, el audio durar lo
    mismo que la imagen, y alrededor de cada unión (y a media parte recodificada) se tiene que poder ver sin
    errores. Devuelve el motivo si algo no cuadra, o None.
    """
    n, dur = _vid_cuadros_y_duracion(salida)
    if n != sum(cuadros):
        return f"{n} cuadros en vez de {sum(cuadros)}"
    total = sum(duraciones)
    if abs(dur - total) > 0.1 + 0.02 * len(duraciones):
        return f"dura {dur:.2f} s en vez de {total:.2f} s"
    if con_audio:
        # Contando sus paquetes: en MKV la pista de audio no dice su duración
        paquetes, audio = _vid_cuadros_y_duracion(salida, "a:0")
        if not paquetes or abs(audio - dur) > 0.1:
            return f"el audio dura {audio:.2f} s y la imagen {dur:.2f} s"
    momentos, acumulado = [], 0.0
    for i, d in enumerate(duraciones):
        if i in partes_recodificadas:
            momentos.append(acumulado + d / 2)
        acumulado += d
        if i < len(duraciones) - 1:
            momentos.append(acumulado)
    for m in momentos:
        codigo, _out, err = _ff_run(["ffmpeg", "-v", "error", "-nostdin", "-ss", sello(max(0.0, m - 1.5)), "-i", salida,
                                     "-t", "3", "-map", "0:v:0", "-f", "null", "-"], timeout=120)
        if codigo != 0 or err.strip():
            return f"error al reproducir cerca de {m:.1f} s: {err.strip()[:120]}"
    return None


def _vid_unir_audio(rutas, infos, duraciones, primera):
    """
    Las entradas y el filtro que juntan el audio de esos videos en [a], cada uno del largo exacto de su imagen (silencio
    si no tiene). primera: el número que le toca a la primera entrada en el comando.
    """
    entradas, grafo, pares = [], [], ""
    for n, (r, info, d) in enumerate(zip(rutas, infos, duraciones)):
        if info.get("acodec"):
            k = primera + len(entradas) // 2
            entradas += ["-i", r]
            grafo.append(f"[{k}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
                         f"atrim=0:{d:.6f},asetpts=N/SR/TB[a{n}]")
        else:
            grafo.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{d:.6f}[a{n}]")
        pares += f"[a{n}]"
    grafo.append(f"{pares}concat=n={len(rutas)}:v=0:a=1[a]")
    return entradas, ";".join(grafo)


def _vid_unir_mixto(rutas, infos, flujos, obj, op, ctx, codec, ext, out_path, tmp, total):
    """
    Une pegando tal cual los videos que ya tienen el formato de salida (mismo códec, tamaño, cuadros/s y perfil)
    y recodificando SOLO los distintos para que queden iguales. El audio se arma aparte, una sola vez, con cada
    parte del largo exacto de su imagen: así no se desfasa en las uniones. Al final se revisa el resultado.
    Devuelve (ok, mensaje), o None si no aplica o no quedó bien (entonces se recodifica todo).
    """
    if op.unir_recodificar_todo or op.submodo != "convert" or codec not in _UNIR_MIXTO or ext not in ("mp4", "mov", "mkv"):
        return None
    filtros, _notas = _vid_filtros(op, infos[0])
    if filtros:
        return None                 # girar / voltear / bajar cuadros: todo pasa por el codificador
    bsf, perfiles = _UNIR_MIXTO[codec]
    # Manda uno que ya esté como va a quedar la unión: mismo códec, tamaño y cuadros por segundo
    ref = next((f for f in flujos if f and f["codec"] == codec and not f["giro"] and not f["entrelazado"] and not f["oculto"]
                and f["pix_fmt"] == "yuv420p" and f["perfil"] in perfiles and f["sar"] == "1:1"
                and (f["w"], f["h"]) == (obj["w"], obj["h"]) and abs((_fps(f["fps"]) or 0) - obj["fps"]) < 0.01), None)
    if ref is None:
        return None
    clave = ("codec", "perfil", "pix_fmt", "w", "h", "fps", "sar")
    copiar = [bool(f) and all(f[k] == ref[k] for k in clave) and not f["giro"] and not f["entrelazado"] and not f["oculto"]
              for f in flujos]
    recodificar = [i for i, c in enumerate(copiar) if not c]

    caps = ffmpeg_capacidades()
    enc_gpu = {"h264": "h264_nvenc", "hevc": "hevc_nvenc"}[codec]
    enc_cpu = {"h264": "libx264", "hevc": "libx265"}[codec]
    codificadores = ([enc_gpu] if (op.gpu and caps["nvenc"].get(enc_gpu) is not None) else []) + [enc_cpu]
    w, h = ref["w"], ref["h"]
    partes, cuadros, duraciones = [], [], []
    hechas = 0
    for i, r in enumerate(rutas):
        parte = os.path.join(tmp, f"parte_{i:03d}.ts")
        nombre = os.path.basename(r)
        if copiar[i]:
            ctx.estado(f"Preparando {i + 1} de {len(rutas)} (sin recodificar)…", "#1f6aa5")
            codigo, ultimas, _ = _vid_ejecutar(ctx, ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-i", r, "-map", "0:v:0",
                                                     "-c", "copy", "-bsf:v", bsf, "-f", "mpegts", parte], 0, "Preparando", "", "#1f6aa5")
        else:
            hechas += 1
            codigo, ultimas = 1, []
            for encoder in codificadores:
                corta = "GPU" if encoder.endswith("_nvenc") else "CPU"
                ctx.estado(f"Igualando {nombre} ({hechas} de {len(recodificar)}) · {corta}…", "#1f6aa5")
                cmd = (["ffmpeg", "-y", "-hide_banner", "-nostdin", "-i", r, "-map", "0:v:0", "-an", "-sn", "-vf",
                        _vid_igualar({**obj, "fps_txt": ref["fps"]}, (flujos[i] or {}).get("sar") or "1:1")]
                       + _vid_args_encoder(encoder, VID_CALIDAD_FIEL.get(encoder), "p6" if corta == "GPU" else "medium", caps)
                       + ["-profile:v", perfiles[ref["perfil"]], *_UNIR_REPETIR.get(encoder, []), "-f", "mpegts", parte])
                if _DMT_DIAG:
                    print(f"[Video] Unir, igualar: {' '.join(cmd)}")
                codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, infos[i].get("dur") or 0, f"Igualando {hechas}/{len(recodificar)}",
                                                   corta, "#1f6aa5")
                if ctx.saltar or codigo == 0:
                    break
                print(f"[Video] Unir: igualar {nombre} con {encoder} falló: {_vid_linea_error(ultimas)}")
        if ctx.saltar:
            return False, "CANCELADO"
        if codigo != 0:
            print(f"[Video] Unir sin recodificar todo: {nombre} no se pudo preparar ({_vid_linea_error(ultimas)}).")
            return None
        n, d = _vid_cuadros_y_duracion(parte)
        if not n or d <= 0:
            return None
        partes.append(parte)
        cuadros.append(n)
        duraciones.append(d)

    # La imagen, pegada tal cual; el audio de cada video, del largo exacto de su imagen (silencio si no tiene)
    lista = os.path.join(tmp, "partes.txt")
    with open(lista, "w", encoding="utf-8", newline="\n") as f:
        for parte, d in zip(partes, duraciones):
            f.write(f"file '{os.path.basename(parte)}'\nduration {d:.6f}\n")
    con_audio = any(bool(i.get("acodec")) for i in infos)
    entradas, grafo = [], ""
    if con_audio:
        grupos = en_tandas(rutas, 170)
        if len(grupos) == 1:
            entradas, grafo = _vid_unir_audio(rutas, infos, duraciones, 1)
        else:       # no caben en un solo comando: el audio de cada grupo se junta antes (en FLAC, sin pérdida)
            desde = 0
            for k, grupo in enumerate(grupos):
                hasta = desde + len(grupo)
                suyas, filtro = _vid_unir_audio(grupo, infos[desde:hasta], duraciones[desde:hasta], 0)
                parte = os.path.join(tmp, f"audio_{k:03d}.flac")
                ctx.estado(f"Juntando el audio ({k + 1} de {len(grupos)})…", "#1f6aa5")
                codigo, ultimas, _ = _vid_ejecutar(ctx, ["ffmpeg", "-y", "-hide_banner", "-nostdin", *suyas, "-filter_complex", filtro,
                                                         "-map", "[a]", "-c:a", "flac", "-sample_fmt", "s32", "-compression_level", "2",
                                                         parte], sum(duraciones[desde:hasta]), "Juntando el audio", "", "#1f6aa5")
                if ctx.saltar:
                    return False, "CANCELADO"
                if codigo != 0:
                    print(f"[Video] Unir: no se pudo juntar el audio ({_vid_linea_error(ultimas)}).")
                    return None
                entradas += ["-i", parte]
                desde = hasta
            grafo = "".join(f"[{k + 1}:a:0]" for k in range(len(grupos))) + f"concat=n={len(grupos)}:v=0:a=1[a]"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-f", "concat", "-safe", "0", "-i", lista, *entradas]
    if con_audio:
        cmd += ["-filter_complex", grafo, "-map", "0:v:0", "-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-map", "0:v:0"]
    cmd += ["-c:v", "copy"]
    if codec == "hevc" and ext in ("mp4", "mov"):
        cmd += ["-tag:v", "hev1"]       # los parámetros van dentro del video: cada parte trae los suyos
    if ext in ("mp4", "mov"):
        cmd += ["-movflags", "+faststart"]
    cmd.append(out_path)
    if _DMT_DIAG:
        print(f"[Video] Unir, pegar: {' '.join(cmd)}")
    ctx.estado("Uniendo…", "#1f6aa5")
    codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, total, "Uniendo", "copia", "#1f6aa5", cwd=tmp)
    if ctx.saltar:
        return False, "CANCELADO"
    if codigo != 0:
        print(f"[Video] Unir sin recodificar todo falló al pegar: {_vid_linea_error(ultimas)}")
        return None
    ctx.estado("Revisando el video unido…", "#1f6aa5")
    problema = _vid_unir_revisar(out_path, cuadros, duraciones, set(recodificar), con_audio)
    if problema:
        print(f"[Video] Unir sin recodificar todo no quedó bien ({problema}): se recodifica todo.")
        return None
    ctx.estado("✅ Finalizado", "#2cc985")
    k, c = len(recodificar), len(rutas) - len(recodificar)
    detalle = (f"{k} recodificado{'s' if k != 1 else ''} y {c} sin recodificar" if k
               else "sin recodificar la imagen")
    return True, f"{len(rutas)} videos unidos · {detalle} · {w}x{h}"


def texto_ampliar(obj, resolucion):
    """La pregunta antes de unir en una resolución que ningún video tiene."""
    mw, mh = obj["mayor"]
    return (f"Ningún video tiene resolución {resolucion}: el más grande es de {mw}×{mh}.\n\nSi continúas, el video unido "
            f"se amplía a {obj['w']}×{obj['h']}. Pesará más, pero no ganará detalle.")


def unir(rutas, op, ctx):
    """
    Une varios videos en uno solo, en el orden recibido. Si todos son del mismo tipo (mismo códec,
    tamaño, cuadros/s y audio) y el formato elegido es ese mismo, se pegan tal cual, sin recodificar.
    Si solo algunos son distintos, se recodifican esos para igualarlos y los demás se pegan tal cual
    (_vid_unir_mixto). Si no se puede (o se pidió recodificar todo), se codifican todos una vez.
    El tamaño, la orientación y los cuadros/s los decide objetivo_union: los del más grande y el más fluido.
    Devuelve (ok, mensaje).
    """
    out_path, tmp = "", None

    def _borrar_salida():
        try:
            if out_path and os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass

    try:
        if len(rutas) < 2:
            return False, "❌ Para unir hacen falta al menos dos videos"
        if op.submodo == "convert" and op.formato in ANIMADOS:
            return False, "❌ Unir no aplica a GIF / WebP animado: elige un formato de video"
        ctx.estado("Analizando los videos…", "#888888")
        infos = []
        for r in rutas:
            if not os.path.exists(r):
                return False, f"❌ No se encontró {os.path.basename(r)}"
            info = vid_info(r)
            if not info.get("ok") or not info.get("vcodec"):
                return False, f"❌ {os.path.basename(r)} no tiene imagen o no se pudo leer"
            infos.append(info)
        total = sum(i.get("dur") or 0 for i in infos)
        flujos = [_vid_flujo(r) for r in rutas]
        obj = objetivo_union(infos, op, flujos)
        if obj["amplia"] and op.confirmar_ampliar:
            if not op.confirmar_ampliar(texto_ampliar(obj, op.resolucion)):
                return False, "CANCELADO"
        codec, ext = _vid_formato_destino(op)
        folder = op.destino.carpeta_para(rutas[0])
        ctx.salida(folder)
        base = os.path.splitext(os.path.basename(rutas[0]))[0]
        out_path = _ruta_unica(os.path.join(folder, f"{base}_unido.{ext}"))
        tmp = tempfile.mkdtemp(prefix="dmt_union_")
        w, h = obj["w"], obj["h"]
        cambia = (w, h) != _vid_visible(infos[0], (flujos[0] or {}).get("sar") or "1:1")
        filtros, _notas = _vid_filtros(op, infos[0])
        con_audio = [bool(i.get("acodec")) for i in infos]
        quiere_audio = any(con_audio) and (op.conservar_audio if op.submodo == "compress" else True)

        # --- 1) Pegar tal cual: instantáneo y sin pérdida ---
        iguales = len({_vid_huella(i) for i in infos}) == 1
        directo = (iguales and op.submodo == "convert" and not op.unir_recodificar_todo and infos[0].get("vcodec") == codec
                   and not cambia and not filtros and not any(f and f["oculto"] for f in flujos)
                   and (ext not in ("mp4", "mov") or codec in ("h264", "hevc", "av1", "mpeg4"))
                   and _vid_audio_args(ext, infos[0], "convert") in (["-c:a", "copy"], []))
        if directo:
            cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-f", "concat", "-safe", "0",
                   "-i", _vid_lista_concat(rutas, tmp), "-map", "0:V:0", "-map", "0:a:0?", "-c", "copy"]
            if codec == "hevc" and ext in ("mp4", "mov"):
                cmd += ["-tag:v", "hvc1"]
            if ext in ("mp4", "mov"):
                cmd += ["-movflags", "+faststart"]
            cmd.append(out_path)
            codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, total, "Uniendo", "copia", "#1f6aa5")
            if ctx.saltar:
                _borrar_salida()
                return False, "CANCELADO"
            if codigo == 0:
                ctx.estado("✅ Finalizado", "#2cc985")
                return True, f"{len(rutas)} videos unidos · copia directa (sin recodificar)"
            _borrar_salida()
            print(f"[Video] Unir sin recodificar falló ({_vid_linea_error(ultimas)}): se recodifica.")

        # --- 2) Recodificar solo los distintos y pegar los demás tal cual ---
        mixto = _vid_unir_mixto(rutas, infos, flujos, obj, op, ctx, codec, ext, out_path, tmp, total)
        if mixto is not None:
            if not mixto[0]:
                _borrar_salida()
            return mixto
        _borrar_salida()

        # --- 3) Recodificar todo ---
        entradas, grafo, pares = [], [], ""
        for n, (r, info) in enumerate(zip(rutas, infos)):
            entradas += ["-i", r]
            grafo.append(f"[{n}:v:0]{_vid_igualar(obj, (flujos[n] or {}).get('sar') or '1:1')}[v{n}]")
            pares += f"[v{n}]"
            if quiere_audio:
                if con_audio[n]:
                    grafo.append(f"[{n}:a:0]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{n}]")
                else:       # un video mudo entre otros con sonido: se rellena con silencio de su duración
                    grafo.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,"
                                 f"atrim=duration={sello(info.get('dur') or 0.1)}[a{n}]")
                pares += f"[a{n}]"
        cola = [f for f in filtros if not f.startswith("fps=")]     # girar / voltear, ya unido
        salida_v = "[vu]" if cola else "[v]"
        grafo.append(f"{pares}concat=n={len(rutas)}:v=1:a={1 if quiere_audio else 0}{salida_v}"
                     + ("[a]" if quiere_audio else ""))
        if cola:
            grafo.append(f"[vu]{','.join(cola)}[v]")
        mapas = ["-map", "[v]"] + (["-map", "[a]"] if quiere_audio else [])
        audio = _AUDIO_RECODIFICADO.get(ext, ["-c:a", "aac", "-b:a", "192k"]) if quiere_audio else []

        caps = ffmpeg_capacidades()
        enc_gpu = {"h264": "h264_nvenc", "hevc": "hevc_nvenc", "av1": "av1_nvenc"}.get(codec)
        enc_cpu = {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1" if "libsvtav1" in caps["encoders"] else "libaom-av1",
                   "mpeg4": "mpeg4", "wmv2": "wmv2", "vp9": "libvpx-vp9"}[codec]
        if op.submodo == "compress":
            idx = NIVELES_COMPRESION.index(op.nivel)
            q = {enc_cpu: VID_NIVELES[enc_cpu][idx], enc_gpu: VID_NIVELES[enc_gpu][idx]}
        else:
            q = {enc_cpu: VID_CALIDAD_FIEL.get(enc_cpu), enc_gpu: VID_CALIDAD_FIEL.get(enc_gpu)}
        preset = {enc_gpu: "p6", enc_cpu: 6 if enc_cpu == "libsvtav1" else "medium"}
        codificadores = ([enc_gpu] if (op.gpu and enc_gpu and caps["nvenc"].get(enc_gpu) is not None) else []) + [enc_cpu]
        ultimas = []
        for encoder in codificadores:
            cmd = (["ffmpeg", "-y", "-hide_banner", "-nostdin", *entradas, "-filter_complex", ";".join(grafo), *mapas]
                   + _vid_args_encoder(encoder, q.get(encoder), preset.get(encoder), caps))
            if codec == "hevc" and ext in ("mp4", "mov"):
                cmd += ["-tag:v", "hvc1"]
            cmd += audio
            if ext in ("mp4", "mov"):
                cmd += ["-movflags", "+faststart"]
            cmd.append(out_path)
            if len(subprocess.list2cmdline(cmd)) > 32000:
                caben = max(2, len(en_tandas(rutas, 420)[0]))
                ctx.estado("❌ Error", "red")
                return False, f"❌ Son demasiados videos para unirlos de una sola vez así: hazlo en grupos de {caben} y luego une esos"
            if _DMT_DIAG:
                print(f"[Video] Unir: {' '.join(cmd)}")
            corta = "GPU" if encoder.endswith("_nvenc") else "CPU"
            ctx.estado(f"Uniendo · {corta}…", "#1f6aa5")
            codigo, ultimas, _ = _vid_ejecutar(ctx, cmd, total, "Uniendo", corta, "#1f6aa5")
            if ctx.saltar:
                _borrar_salida()
                return False, "CANCELADO"
            if codigo == 0:
                ctx.estado("✅ Finalizado", "#2cc985")
                sale = f"{h}x{w}" if op.girar in (GIROS[1], GIROS[2]) else f"{w}x{h}"
                cuadros = "" if len({round(i.get("fps") or 0) for i in infos}) == 1 else f" · {obj['fps']:.4g} cuadros/s"
                return True, (f"{len(rutas)} videos unidos · {corta} · {'ampliado a ' if obj['amplia'] else ''}{sale}{cuadros}")
            _borrar_salida()
            print(f"[Video] Unir con {encoder} falló: {_vid_linea_error(ultimas)}")
        ctx.estado("❌ Error", "red")
        return False, f"ERROR: {_vid_linea_error(ultimas)[:70]}"
    except Exception as e:
        _borrar_salida()
        return False, str(e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
