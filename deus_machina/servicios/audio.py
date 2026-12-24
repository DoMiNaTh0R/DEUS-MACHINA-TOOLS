# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Convertidor de audio con FFmpeg: formatos, calidad y portada. Y la edición: recortar un tramo, quitar
silencios, partir un audio largo, unir varios, normalizar el volumen y cambiar canales o frecuencia.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.carga import Image
from deus_machina.nucleo.ffmpeg import (correr_con_avance, en_tandas, get_audio_bitrate, get_duration, get_startup_info, inicio_oculto,
                                        vid_info)
from deus_machina.nucleo.tiempo import ajustar_tramo, formato_tiempo, sello
from deus_machina.servicios.lotes import Destino

FORMATOS = ["mp3", "wav", "m4a (aac)", "m4a (alac)", "ac3", "aiff", "wma", "opus", "ogg", "flac"]
CALIDADES = [
    "Mantener Calidad Original",
    "Optimizado  (Alta Calidad / Menor Peso)",
    "Estándar  (Calidad Media / Peso Medio)",
    "Ligero  (Calidad Baja / Peso Bajo)",
]
# Formatos que caen bajo la Regla 1 (siempre Modo Original)
SIN_PERDIDA = {"wav", "aiff", "alac"}
# Contenedores que aceptan portada como una pista. WAV, AC3 y AIFF son audio puro: añadirles
# -map 0:v? o -c:v copy hace que ffmpeg aborte. OGG y OPUS la llevan en sus etiquetas (ver _portada_ogg).
SUPPORTS_COVER = {"mp3", "m4a", "flac", "wma"}
PORTADA_EN_ETIQUETA = {"ogg", "opus"}

# --- Edición: la primera de cada lista es "no hacer nada" ---
SILENCIOS = ["No quitar", "Al inicio y al final", "También las pausas largas"]
PARTIR = ["No partir", "Cada cierto tiempo", "En cada silencio largo"]
CANALES = ["Original", "Mono", "Estéreo"]
FRECUENCIAS = ["Original", "48000 Hz", "44100 Hz", "32000 Hz", "22050 Hz", "16000 Hz"]
UMBRAL_SILENCIO = "-45dB"       # por debajo de esto se considera silencio (voz y música quedan muy por encima)
PAUSA_LARGA = 1.5               # segundos: una pausa más larga que esto se acorta...
PAUSA_QUE_QUEDA = 0.5           # ...a esto, para que no suene cortado
MAX_FILTRO_EN_LINEA = 6000      # caracteres: un filtro más largo se le pasa a FFmpeg en un archivo
# Volumen de destino al normalizar (EBU R128): -16 LUFS es el de podcasts y Apple; el pico nunca pasa de -1.5 dB
NORMALIZAR = "I=-16:TP=-1.5:LRA=11"
# El códec que lleva dentro cada formato: si el origen ya es ese, un recorte se puede hacer copiando, sin pérdida
_CODEC_DE = {"mp3": {"mp3"}, "wav": {"pcm_s16le"}, "aac": {"aac"}, "alac": {"alac"}, "flac": {"flac"}, "ogg": {"vorbis"},
             "opus": {"opus"}, "wma": {"wmav2"}, "ac3": {"ac3"}, "aiff": {"pcm_s16be"}}


@dataclass
class OpcionesAudio:
    formato: str = "mp3"
    calidad: str = CALIDADES[0]
    destino: Destino = field(default_factory=Destino)
    # --- edición: tal como están no cambian nada ---
    desde: float = None                 # recorte, en segundos (None = desde el principio)
    hasta: float = None                 # None = hasta el final
    silencios: str = SILENCIOS[0]
    partir: str = PARTIR[0]
    partir_minutos: float = 10.0        # "Cada cierto tiempo"
    partir_pausa: float = 2.0           # "En cada silencio largo": segundos de silencio que separan dos partes
    normalizar: bool = False
    canales: str = CANALES[0]
    frecuencia: str = FRECUENCIAS[0]

    def con_filtros(self):
        """Lo que obliga a recodificar (un recorte o partir, por sí solos, no)."""
        return (self.normalizar or self.canales != CANALES[0] or self.frecuencia != FRECUENCIAS[0]
                or self.silencios == SILENCIOS[2])

    def con_edicion(self):
        return (self.desde is not None or self.hasta is not None or self.silencios != SILENCIOS[0]
                or self.partir != PARTIR[0] or self.con_filtros())


def frecuencia_posible(fmt, hz):
    """
    La frecuencia que de verdad puede llevar ese formato y, si no es la pedida, por qué: (hz, aviso).
    OPUS trabaja siempre a 48000 Hz por dentro y AC3 no baja de 32000 Hz.
    """
    if fmt == "opus" and hz != 48000:
        return 48000, "OPUS siempre se guarda a 48000 Hz"
    if fmt == "ac3" and hz < 32000:
        return 32000, "AC3 no baja de 32000 Hz"
    return hz, ""


def aviso_frecuencia(fmt, frecuencia):
    """El aviso bajo el selector de frecuencia ('' si ese formato la admite)."""
    m = re.match(r"\d+", frecuencia or "")
    return frecuencia_posible(fmt, int(m.group()))[1] if m else ""


def _args_canales(tgt_ext, canales, args):
    """Lo que hace falta para que un audio de más de dos canales (5.1, 7.1) quepa en el formato de salida."""
    if (canales or 2) <= 2 or "-ac" in args:
        return [], args
    if tgt_ext == "wma":
        return [], args + ["-ac", "2"]                  # WMA solo admite dos canales
    if tgt_ext == "opus":
        # OPUS no conoce el orden "5.1 (side)" de los AC3 y DTS: se pasa al suyo, y con el peso que piden seis canales
        args = list(args)
        i = args.index("-b:a") + 1
        args[i] = f"{int(args[i][:-1]) * 2}k"
        return ["aformat=channel_layouts=7.1|5.1|5.0|quad|3.0|stereo|mono"], args
    return [], args


def _portada_ogg(origen, salida):
    """Pasa la portada del original a un OGG u OPUS, dentro de sus etiquetas. No fatal: si falla, queda sin portada."""
    from deus_machina.nucleo.ffmpeg import _ff_run
    carpeta = tempfile.mkdtemp(prefix="dmt_portada_")
    try:
        jpg = os.path.join(carpeta, "portada.jpg")
        _ff_run(["ffmpeg", "-y", "-v", "error", "-nostdin", "-i", origen, "-map", "0:v:0", "-frames:v", "1", "-q:v", "2", jpg])
        if not os.path.isfile(jpg) or not os.path.getsize(jpg):
            return False
        import mutagen
        from mutagen.flac import Picture
        with open(jpg, "rb") as f:
            pic = Picture()
            pic.type, pic.mime, pic.data = 3, "image/jpeg", f.read()
        with Image.open(jpg) as im:
            pic.width, pic.height, pic.depth = im.width, im.height, 24
        etiquetas = mutagen.File(salida)
        etiquetas["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        etiquetas.save()
        return True
    except Exception as e:
        print(f"[Audio] La portada no se pudo guardar en {os.path.basename(salida)}: {e}")
        return False
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def aviso_calidad(fmt, quality):
    """(texto, tipo) del aviso bajo el selector de calidad; ('', None) si no hay nada que avisar."""
    fmt_key = "alac" if "alac" in fmt else fmt
    if fmt_key not in SIN_PERDIDA:
        return "", None
    if "Original" in quality:
        return "Formato sin pérdida · siempre se aplica la máxima calidad disponible", "info"
    return "Este formato no admite compresión con pérdida · el modo de calidad será ignorado", "aviso"


def _modo_de(quality):
    if "Optimizado" in quality:
        return "optimized"
    if "Estándar" in quality:
        return "standard"
    if "Ligero" in quality:
        return "light"
    return "original"


def plan_codec(selection, mode, source_path=None):
    """
    (extensión, argumentos de códec) según formato y modo.
    REGLA 1: los LOSSLESS (WAV, AIFF, ALAC) ignoran el modo: no se degrada nada.
    REGLA 2: MP3 Estándar usa VBR -q:a 5 (NO CBR 128k).
    REGLA 3: Ligero en formatos con pérdida añade -ac 1 (mono) para evitar artefactos
             metálicos a bitrates bajos.
    REGLA 4: FLAC: compression_level máximo = 8 (Modo 2 → 5 | Modo 3 → 7 | Modo 4 → 8).
    """
    tablas = {
        "mp3": ("mp3", {"original": ["-acodec", "libmp3lame", "-q:a", "2"],     # VBR ~190-250 kbps
                        "optimized": ["-acodec", "libmp3lame", "-q:a", "3"],    # VBR ~175-210 kbps
                        "standard": ["-acodec", "libmp3lame", "-q:a", "5"],     # VBR ~128-160 kbps
                        "light": ["-acodec", "libmp3lame", "-b:a", "64k", "-ar", "22050", "-ac", "1"]}),
        "flac": ("flac", {"original": ["-acodec", "flac"],
                          "optimized": ["-acodec", "flac", "-compression_level", "5"],
                          "standard": ["-acodec", "flac", "-compression_level", "7"],
                          "light": ["-acodec", "flac", "-compression_level", "8"]}),
        "ogg": ("ogg", {"original": ["-acodec", "libvorbis", "-q:a", "7"],      # VBR ~220 kbps
                        "optimized": ["-acodec", "libvorbis", "-q:a", "5"],     # VBR ~160 kbps
                        "standard": ["-acodec", "libvorbis", "-q:a", "4"],      # VBR ~128 kbps
                        "light": ["-acodec", "libvorbis", "-q:a", "1", "-ac", "1"]}),
        "opus": ("opus", {"original": ["-acodec", "libopus", "-b:a", "160k"],
                          "optimized": ["-acodec", "libopus", "-b:a", "128k"],
                          "standard": ["-acodec", "libopus", "-b:a", "96k"],
                          "light": ["-acodec", "libopus", "-b:a", "32k", "-ac", "1"]}),
        "wma": ("wma", {"original": ["-acodec", "wmav2", "-b:a", "192k"],
                        "optimized": ["-acodec", "wmav2", "-b:a", "160k"],
                        "standard": ["-acodec", "wmav2", "-b:a", "128k"],
                        "light": ["-acodec", "wmav2", "-b:a", "64k", "-ac", "1"]}),
        "ac3": ("ac3", {"original": ["-acodec", "ac3", "-b:a", "256k"],
                        "optimized": ["-acodec", "ac3", "-b:a", "192k"],
                        "standard": ["-acodec", "ac3", "-b:a", "128k"],
                        "light": ["-acodec", "ac3", "-b:a", "96k", "-ac", "1"]}),
    }
    if selection == "wav":
        return "wav", ["-acodec", "pcm_s16le"]
    if selection == "aiff":
        return "aiff", ["-acodec", "pcm_s16be"]
    if "alac" in selection:
        return "m4a", ["-acodec", "alac"]
    if "aac" in selection:
        if mode == "original":
            # Lógica dinámica AAC escalonada: ≤192k → 192k | 193-256k → 256k | >256k → 320k
            src_kbps = get_audio_bitrate(source_path)
            final_bitrate = "192k" if src_kbps <= 192 else ("256k" if src_kbps <= 256 else "320k")
            return "m4a", ["-acodec", "aac", "-b:a", final_bitrate]
        return "m4a", {"optimized": ["-acodec", "aac", "-b:a", "192k"],
                       "standard": ["-acodec", "aac", "-b:a", "128k"],
                       "light": ["-acodec", "aac", "-b:a", "64k", "-ar", "22050", "-ac", "1"]}[mode]
    ext, modos = tablas.get(selection, tablas["mp3"])
    return ext, modos[mode]


def convertir(source_path, op, ctx):
    """Convierte un archivo. Devuelve (ok, mensaje)."""
    out_path = ""
    if not os.path.exists(source_path):
        return False, "❌ ARCHIVO NO ENCONTRADO (¿Se movió?)"
    try:
        tgt_ext, codec_args = plan_codec(op.formato, _modo_de(op.calidad), source_path)

        # Con algo que editar (recortar, silencios, partir, normalizar...) el camino es otro, y el mismo
        # formato deja de ser motivo para omitir el archivo: recortar un MP3 a MP3 es justo lo que se pide.
        if op.con_edicion():
            return _editar(source_path, op, ctx, tgt_ext, codec_args)

        # Candado: evitar convertir un archivo al mismo formato. Para m4a se permite
        # cambio de codec interno (AAC ↔ ALAC), por eso la excepción.
        src_ext = os.path.splitext(source_path)[1].lower().replace('.', '')
        if src_ext == tgt_ext and tgt_ext != "m4a":
            msg = f"⚠️ Ya es {tgt_ext.upper()}"
            ctx.progreso(1)
            ctx.estado(msg, "#e6b800")
            time.sleep(1.0)
            return True, f"OMITIDO ({msg})"

        folder = op.destino.carpeta_para(source_path)
        ctx.salida(folder)

        # Nunca se escribe sobre un archivo existente: en M4A -> M4A con "Misma Carpeta"
        # la salida era el propio original y FFmpeg lo truncaba mientras lo leía.
        out_path = _ruta_unica(os.path.join(
            folder, f"{os.path.splitext(os.path.basename(source_path))[0]}.{tgt_ext}"))

        cmd = ["ffmpeg", "-y", "-i", source_path]
        cmd.extend(["-map", "0:a:0"])               # Audio principal (siempre)
        if tgt_ext in SUPPORTS_COVER:
            cmd.extend(["-map", "0:v?"])            # Portada (solo si el contenedor la soporta)
        cmd.extend(["-map_metadata", "0"])
        cmd.extend(["-map_metadata:s:a", "0:s:a"])
        cmd.extend(["-map_chapters", "0"])
        info = vid_info(source_path) if tgt_ext in ("wma", "opus", "ogg") else {}
        filtro, codec_args = _args_canales(tgt_ext, (info.get("audios") or [{}])[0].get("canales"), codec_args)
        if filtro:
            cmd.extend(["-af", ",".join(filtro)])
        cmd.extend(codec_args)
        if tgt_ext in SUPPORTS_COVER:
            cmd.extend(["-c:v", "copy", "-disposition:v:0", "attached_pic"])
        cmd.append(out_path)

        dur = get_duration(source_path)

        # UTF-8: FFmpeg imprime los metadatos (títulos en japonés, emojis...) en UTF-8;
        # leerlos como cp1252 lanzaba UnicodeDecodeError y dejaba a FFmpeg corriendo.
        proc = ctx.proceso = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True, encoding="utf-8", errors="replace",
            startupinfo=get_startup_info(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            ultimo_ui = 0.0
            for line in proc.stdout:
                if dur:
                    tm = re.search(r"time=(\d{2}):(\d{2}):(\d{2}\.\d{2})", line)
                    if tm and time.time() - ultimo_ui >= 0.25:
                        ultimo_ui = time.time()
                        h, m, s = tm.groups()
                        prog = min(1.0, (int(h) * 3600 + int(m) * 60 + float(s)) / dur)
                        ctx.progreso(prog)
                        ctx.estado(f"Convirtiendo: {int(prog * 100)}%")
            proc.wait()
        finally:
            if proc.poll() is None:     # nunca dejar un FFmpeg huérfano
                try:
                    proc.kill()
                    proc.wait(5)
                except Exception:
                    pass

        if ctx.saltar:
            if os.path.exists(out_path):
                try:
                    os.remove(out_path)
                except OSError:
                    pass
            return False, "CANCELADO"
        if proc.returncode == 0:
            if tgt_ext in PORTADA_EN_ETIQUETA:
                _portada_ogg(source_path, out_path)
            ctx.progreso(1)
            return True, " ✅ COMPLETADO "
        if os.path.exists(out_path):
            os.remove(out_path)         # lo que haya quedado a medias no sirve
        return False, "ERROR FFMPEG"

    except Exception as e:
        if out_path and os.path.exists(out_path):
            try:
                os.remove(out_path)
            except OSError:
                pass
        return False, str(e)


# ------------------------------------------------------------------------------
#   EDICIÓN: recortar, silencios, partir, normalizar, canales y frecuencia
# ------------------------------------------------------------------------------
def _quitar_opcion(args, nombre):
    """Los argumentos sin '-ac N' (o la opción que sea): lo que elige el usuario manda sobre lo que trae el nivel de calidad."""
    salida, saltar = [], False
    for a in args:
        if saltar:
            saltar = False
        elif a == nombre:
            saltar = True
        else:
            salida.append(a)
    return salida


def detectar_silencios(ruta, ctx, antes=(), despues=(), minimo=0.3):
    """
    [(inicio, fin)] de cada silencio de al menos 'minimo' segundos, contados desde donde empieza el tramo.
    fin = None si el silencio llega hasta el final. Devuelve None si FFmpeg no pudo leer el audio.
    """
    silencios, abierto = [], [None]

    def _linea(linea):
        m = re.search(r"silence_start:\s*(-?[\d.]+)", linea)
        if m:
            abierto[0] = max(0.0, float(m.group(1)))
            return
        m = re.search(r"silence_end:\s*(-?[\d.]+)", linea)
        if m and abierto[0] is not None:
            silencios.append((abierto[0], float(m.group(1))))
            abierto[0] = None

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", *antes, "-i", ruta, "-map", "0:a:0", "-vn",
           "-af", f"silencedetect=noise={UMBRAL_SILENCIO}:d={minimo}", *despues, "-f", "null", "-"]
    codigo, _ = correr_con_avance(ctx, cmd, al_linea=_linea)
    if codigo != 0:
        return None
    if abierto[0] is not None:
        silencios.append((abierto[0], None))
    return silencios


def _medir_volumen(ctx, cmd_hasta_filtro, args_filtro, mapas, dur, al_avance=None):
    """
    Primera pasada de la normalización: mide el volumen real del audio (ya recortado y filtrado).
    args_filtro(loudnorm) arma los argumentos del filtro con ese loudnorm al final. Devuelve el loudnorm
    con las medidas, o None si el audio es puro silencio (no hay nada que normalizar). Medir y luego
    aplicar da un volumen parejo sin el "bombeo" que deja normalizar a ciegas en una sola pasada.
    """
    lineas = []
    cmd = [*cmd_hasta_filtro, *args_filtro(f"loudnorm={NORMALIZAR}:print_format=json"), *mapas, "-f", "null", "-"]
    codigo, _ = correr_con_avance(ctx, cmd, dur, al_avance, al_linea=lineas.append)
    if codigo != 0:
        return None
    texto = "\n".join(lineas)
    try:
        datos = json.loads(texto[texto.rindex("{"):texto.rindex("}") + 1])
        medidas = {k: float(datos[k]) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
    except (ValueError, KeyError):
        return None
    if not all(-99 <= v <= 99 for v in medidas.values()):      # '-inf': silencio
        return None
    return (f"loudnorm={NORMALIZAR}:measured_I={medidas['input_i']}:measured_TP={medidas['input_tp']}:"
            f"measured_LRA={medidas['input_lra']}:measured_thresh={medidas['input_thresh']}:"
            f"offset={medidas['target_offset']}:linear=true")


def _base_de_partes(carpeta, base, ext):
    """'<base>_parte' (o '<base> (1)_parte'...) de modo que ninguna parte pise un archivo que ya esté ahí."""
    try:
        nombres = [n.casefold() for n in os.listdir(carpeta)]
    except OSError:
        nombres = []
    candidata, i = f"{base}_parte", 1
    while any(n.startswith(candidata.casefold()) and n.endswith("." + ext) for n in nombres):
        candidata = f"{base} ({i})_parte"
        i += 1
    return candidata


def _sufijo_edicion(op):
    if op.desde is not None or op.hasta is not None:
        return "_recorte"
    if op.silencios != SILENCIOS[0]:
        return "_sin_silencios"
    if op.normalizar:
        return "_normalizado"
    return "_ajustado"


def _tal_cual(formato):
    """
    (argumentos, nota) para dejar el sonido idéntico al del original. El FLAC no se copia: sus bloques van numerados y el
    archivo lleva escrito cuánto dura, así que un trozo o una unión seguiría diciendo lo que duraba el primero. Volver a
    codificarlo no pierde nada. Y en OGG y OPUS, FFmpeg copia también lo que hay entre el salto y el punto pedido: el
    recorte empezaba hasta un segundo antes.
    """
    if _clave_formato(formato) == "flac":
        return ["-c:a", "flac"], "sin pérdida"
    exacto = ["-copypriorss:a", "0"] if _clave_formato(formato) in ("ogg", "opus") else []
    return ["-c:a", "copy", *exacto], "sin recodificar"


def _clave_formato(formato):
    return "alac" if "alac" in formato else ("aac" if "aac" in formato else formato)


def _editar(source_path, op, ctx, tgt_ext, codec_args):
    """El archivo con lo que se pidió editar. Devuelve (ok, mensaje)."""
    salidas = []        # lo que se escribió: se borra si se cancela o falla
    tmp = None          # carpeta temporal, solo si el filtro no cabe en la línea de comandos

    def _borrar():
        for s in salidas:
            try:
                if os.path.exists(s):
                    os.remove(s)
            except OSError:
                pass

    try:
        info = vid_info(source_path)
        if info.get("ok") and not info.get("acodec"):
            return False, "❌ El archivo no tiene audio"
        audio = (info.get("audios") or [{}])[0]
        total = info.get("dur") or get_duration(source_path)
        try:
            ini, fin, dur = ajustar_tramo(op.desde, op.hasta, total)
        except ValueError as e:
            return False, f"⏭ Omitido ({e})"
        notas = []
        if ini or fin:
            notas.append(f"recorte {formato_tiempo(ini or 0)} – {formato_tiempo(fin) if fin else 'final'}")

        # Un M4A ya recortado sin recodificar trae un trozo escondido al principio, y el salto rápido de FFmpeg lo
        # descuenta mal (quita segundos de más): se le pide ignorar esa nota y se salta también lo escondido
        oculto = inicio_oculto(source_path, "a:0")

        def _marcas():
            # -t cuenta sobre lo que SALE: si se quitan pausas de en medio, el final llega antes
            salto = ["-ss", sello(ini)] if ini else []
            if ini and oculto > 0.1:
                salto = ["-ignore_editlist", "1", "-ss", sello(ini + oculto)]
            return salto, (["-t", sello(fin - (ini or 0) - sum(b - a for a, b in huecos))] if fin else [])

        # --- Silencios del inicio y del final: se vuelven un recorte (y así se puede seguir copiando sin pérdida).
        #     Los de en medio, si se va a partir por silencios, son los puntos de corte. ---
        por_silencio = op.partir == PARTIR[2]
        quitar = op.silencios
        if quitar == SILENCIOS[2] and por_silencio:
            quitar = SILENCIOS[1]
            notas.append("al partir por silencios solo se quitan los del inicio y el final")
        cortes, huecos = [], []     # dónde partir, y qué trozos de pausa se quitan (en tiempos del tramo final)
        if quitar != SILENCIOS[0] or por_silencio:
            ctx.estado("Buscando silencios…", "#888888")
            ctx.ocupado(True)
            try:
                silencios = detectar_silencios(source_path, ctx, *_marcas(), minimo=0.3)
            finally:
                ctx.ocupado(False)
            if ctx.saltar:
                return False, "CANCELADO"
            if silencios is None:
                return False, "ERROR: no se pudo analizar el audio"
            cabeza, cola = 0.0, None        # dónde acaba el silencio inicial y dónde empieza el final
            if silencios and silencios[0][0] <= 0.05:
                cabeza = silencios[0][1]
            if silencios and (silencios[-1][1] is None or (dur and silencios[-1][1] >= dur - 0.05)):
                cola = silencios[-1][0]
            if cabeza is None or (cola is not None and cola <= cabeza + 0.01):
                return False, "⏭ Omitido (todo el audio es silencio)"
            interiores = [(a, b) for a, b in silencios if a > 0.05 and b is not None and (cola is None or a < cola - 0.001)]
            origen_tramo = ini or 0
            if quitar != SILENCIOS[0]:
                quitado = 0.0
                if cabeza > 0.05:
                    ini = origen_tramo + max(0.0, cabeza - 0.05)        # un respiro antes del primer sonido
                    quitado += cabeza
                if cola is not None:
                    nuevo_fin = origen_tramo + cola + 0.15
                    quitado += max(0.0, (fin or total or nuevo_fin) - nuevo_fin)
                    fin = nuevo_fin
                dur = (fin if fin else total) - (ini or 0)
                if quitar == SILENCIOS[2]:
                    # De cada pausa larga se quita el centro y quedan sus orillas: el final de una frase y el
                    # arranque de la siguiente no se tocan, así que no suena cortado.
                    corrimiento = origen_tramo - (ini or 0)
                    for a, b in interiores:
                        if b - a > PAUSA_LARGA:
                            huecos.append((a + PAUSA_QUE_QUEDA / 2 + corrimiento, b - PAUSA_QUE_QUEDA / 2 + corrimiento))
                    quitado += sum(b - a for a, b in huecos)
                    dur -= sum(b - a for a, b in huecos)
                notas.append(f"{quitado:.1f} s de silencio quitados" if quitado > 0.1 else "sin silencios que quitar")
            if por_silencio:
                for a, b in interiores:
                    if b - a >= op.partir_pausa:
                        cortes.append(origen_tramo + (a + b) / 2 - (ini or 0))

        antes, despues = _marcas()

        # --- Filtros: los que obligan a recodificar ---
        filtros = []
        if huecos:
            filtros.append("aselect='not(" + "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in huecos)
                           + ")',asetpts=N/SR/TB")

        def _af(extra=None):
            """Los argumentos del filtro de audio. Un audio con cientos de pausas no cabe en la línea de comandos: va a un archivo."""
            nonlocal tmp
            cadena = ",".join([*filtros, *([extra] if extra else [])])
            if not cadena:
                return []
            if len(cadena) < MAX_FILTRO_EN_LINEA:
                return ["-af", cadena]
            tmp = tmp or tempfile.mkdtemp(prefix="dmt_audio_")
            ruta = os.path.join(tmp, "filtro.txt")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(cadena)
            return ["-/af", ruta]

        args = list(codec_args)
        frecuencia = re.match(r"\d+", op.frecuencia or "")
        base_cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", *antes, "-i", source_path, "-map", "0:a:0"]
        avance_final = lambda f: (ctx.progreso(f), ctx.estado(f"Procesando: {int(f * 100)}%"))
        if op.normalizar:
            ctx.estado("Midiendo el volumen…", "#888888")
            medido = _medir_volumen(ctx, [*base_cmd, "-vn"], _af, despues, dur,
                                    lambda f: (ctx.progreso(f * 0.4), ctx.estado(f"Midiendo el volumen: {int(f * 100)}%")))
            if ctx.saltar:
                return False, "CANCELADO"
            if medido:
                filtros.append(medido)
                if not frecuencia:      # loudnorm trabaja a 192 kHz: se vuelve a la frecuencia que traía
                    filtros.append(f"aresample={audio.get('frecuencia') or 44100}")
                notas.append("volumen normalizado")
                avance_final = lambda f: (ctx.progreso(0.4 + f * 0.6), ctx.estado(f"Normalizando: {int(f * 100)}%"))
            else:
                notas.append("sin normalizar (no se pudo medir el volumen)")
        if frecuencia:
            hz, por_que = frecuencia_posible(op.formato, int(frecuencia.group()))
            filtros.append(f"aresample={hz}")
            args = _quitar_opcion(args, "-ar")
            notas.append(por_que or f"{hz} Hz")
        if op.canales != CANALES[0]:
            args = _quitar_opcion(args, "-ac") + ["-ac", "1" if op.canales == CANALES[1] else "2"]
            notas.append(op.canales.lower())

        # Sin filtros, en calidad original y si el origen ya trae ese códec: se copia, sin recodificar ni perder nada
        if (not filtros and op.canales == CANALES[0] and "Original" in op.calidad
                and audio.get("codec") in _CODEC_DE.get(_clave_formato(op.formato), ())):
            args, nota = _tal_cual(op.formato)
            notas.append(nota)
        else:
            extra, args = _args_canales(tgt_ext, audio.get("canales"), args)
            filtros += extra

        folder = op.destino.carpeta_para(source_path)
        ctx.salida(folder)
        base = os.path.splitext(os.path.basename(source_path))[0]
        af = _af()

        # --- Partir en varios archivos ---
        tramo_s = max(1.0, op.partir_minutos * 60)
        if por_silencio and not cortes:
            notas.append(f"sin silencios de {op.partir_pausa:g} s: no se partió")
        if op.partir == PARTIR[1] and dur and dur <= tramo_s:
            notas.append(f"dura menos de {op.partir_minutos:g} min: no se partió")
        if cortes or (op.partir == PARTIR[1] and (not dur or dur > tramo_s)):
            partes = len(cortes) + 1 if cortes else int(-(-dur // tramo_s)) if dur else 2
            stem = _base_de_partes(folder, base, tgt_ext)
            # El nombre de salida es un patrón (%02d): un '%' en la carpeta hay que escribirlo doble
            patron = os.path.join(folder.replace("%", "%%"), f"{stem.replace('%', '%%')}%0{max(2, len(str(partes)))}d.{tgt_ext}")
            cmd = [*base_cmd, "-vn", "-map_metadata", "0", "-map_chapters", "-1", *af, *args, *despues,
                   "-f", "segment", "-segment_start_number", "1", "-reset_timestamps", "1",
                   *(["-segment_times", ",".join(sello(c) for c in cortes)] if cortes else ["-segment_time", sello(tramo_s)]),
                   patron]
            codigo, ultimas = correr_con_avance(ctx, cmd, dur, avance_final)
            salidas += [os.path.join(folder, n) for n in os.listdir(folder)
                        if n.startswith(stem) and n.lower().endswith("." + tgt_ext)]
            if ctx.saltar:
                _borrar()
                return False, "CANCELADO"
            if codigo != 0 or not salidas:
                _borrar()
                return False, f"ERROR FFMPEG: {(ultimas[-1] if ultimas else '')[:70]}"
            ctx.progreso(1)
            return True, " · ".join([f"{len(salidas)} partes", *notas])

        # --- Un solo archivo ---
        out_path = _ruta_unica(os.path.join(folder, f"{base}{_sufijo_edicion(op)}.{tgt_ext}"))
        salidas.append(out_path)
        portada = tgt_ext in SUPPORTS_COVER
        cmd = [*base_cmd, *(["-map", "0:v?"] if portada else ["-vn"]), "-map_metadata", "0",
               "-map_metadata:s:a", "0:s:a", "-map_chapters", "-1" if (ini or fin) else "0", *af, *args,
               *(["-c:v", "copy", "-disposition:v:0", "attached_pic"] if portada else []), *despues, out_path]
        codigo, ultimas = correr_con_avance(ctx, cmd, dur, avance_final)
        if ctx.saltar:
            _borrar()
            return False, "CANCELADO"
        if codigo != 0:
            _borrar()
            return False, f"ERROR FFMPEG: {(ultimas[-1] if ultimas else '')[:70]}"
        if tgt_ext in PORTADA_EN_ETIQUETA:
            _portada_ogg(source_path, out_path)
        ctx.progreso(1)
        return True, " · ".join(notas) or "editado"
    except Exception as e:
        _borrar()
        return False, str(e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def _igualar_audio(n, tasa, canales):
    return f"[{n}:a:0]aresample={tasa},aformat=sample_fmts=fltp:channel_layouts={canales}[a{n}]"


def _unir_por_tandas(grupos, tasa, canales, duraciones, tmp, ctx):
    """
    Muchos audios no caben en un solo comando: cada grupo se une primero en un FLAC temporal (sin pérdida).
    Devuelve las rutas de esos temporales; lanza RuntimeError si uno falla. Si se canceló, ctx.saltar queda en True.
    """
    total, hecho, salidas = sum(duraciones) or 1, 0.0, []
    duraciones = iter(duraciones)
    for k, grupo in enumerate(grupos):
        dur = sum(next(duraciones) for _ in grupo)
        entradas = [x for r in grupo for x in ("-i", r)]
        grafo = ";".join(_igualar_audio(n, tasa, canales) for n in range(len(grupo)))
        grafo += ";" + "".join(f"[a{n}]" for n in range(len(grupo))) + f"concat=n={len(grupo)}:v=0:a=1[a]"
        parte = os.path.join(tmp, f"tanda_{k:03}.flac")

        def _avance(f, hecho=hecho, dur=dur):
            f = (hecho + f * dur) / total
            ctx.progreso(f)
            ctx.estado(f"Preparando los audios: {int(f * 100)}%")
        codigo, ultimas = correr_con_avance(ctx, ["ffmpeg", "-y", "-hide_banner", "-nostdin", *entradas, "-filter_complex", grafo,
                                                  "-map", "[a]", "-c:a", "flac", "-sample_fmt", "s32", "-compression_level", "2",
                                                  "-map_metadata", "-1", parte], dur, _avance)
        if ctx.saltar:
            return salidas
        if codigo != 0:
            raise RuntimeError(f"ERROR FFMPEG: {(ultimas[-1] if ultimas else '')[:70]}")
        salidas.append(parte)
        hecho += dur
    return salidas


def unir(rutas, op, ctx):
    """
    Une varios audios en uno, en el orden recibido. Si todos traen el mismo códec, frecuencia y canales
    y eso mismo es lo que se pide, se pegan sin recodificar. Devuelve (ok, mensaje).
    """
    out_path, tmp = "", None

    def _borrar():
        try:
            if out_path and os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass

    try:
        if len(rutas) < 2:
            return False, "❌ Para unir hacen falta al menos dos audios"
        ctx.estado("Analizando los audios…", "#888888")
        audios = []
        for r in rutas:
            if not os.path.exists(r):
                return False, f"❌ No se encontró {os.path.basename(r)}"
            info = vid_info(r)
            if not info.get("ok") or not info.get("acodec"):
                return False, f"❌ {os.path.basename(r)} no tiene audio o no se pudo leer"
            audios.append({**info["audios"][0], "dur": info.get("dur") or 0})
        total = sum(a["dur"] for a in audios)
        tgt_ext, args = plan_codec(op.formato, _modo_de(op.calidad), rutas[0])
        folder = op.destino.carpeta_para(rutas[0])
        ctx.salida(folder)
        out_path = _ruta_unica(os.path.join(folder, f"{os.path.splitext(os.path.basename(rutas[0]))[0]}_unido.{tgt_ext}"))
        avance = lambda f: (ctx.progreso(f), ctx.estado(f"Uniendo: {int(f * 100)}%"))
        frecuencia = re.match(r"\d+", op.frecuencia or "")
        con_filtros = op.normalizar or op.canales != CANALES[0] or bool(frecuencia)

        # --- 1) Pegar tal cual ---
        iguales = (len({(a.get("codec"), a.get("frecuencia"), a.get("canales")) for a in audios}) == 1
                   and not any(inicio_oculto(r, "a:0") > 0.1 for r in rutas))       # lo recortado volvería a sonar
        if (iguales and not con_filtros and "Original" in op.calidad
                and audios[0].get("codec") in _CODEC_DE.get(_clave_formato(op.formato), ())):
            tmp = tempfile.mkdtemp(prefix="dmt_union_")
            lista = os.path.join(tmp, "lista.txt")
            with open(lista, "w", encoding="utf-8", newline="\n") as f:
                for r in rutas:
                    f.write("file '" + os.path.abspath(r).replace("\\", "/").replace("'", "'\\''") + "'\n")
            igual, nota = _tal_cual(op.formato)
            # El primero va otra vez como segunda entrada: de ahí salen el título, el artista y lo demás
            cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", "-f", "concat", "-safe", "0", "-i", lista, "-i", rutas[0],
                   "-map", "0:a:0", *igual, "-map_metadata", "1", "-map_metadata:s:a", "1:s:a:0",
                   "-map_chapters", "-1", out_path]
            codigo, ultimas = correr_con_avance(ctx, cmd, total, avance)
            if ctx.saltar:
                _borrar()
                return False, "CANCELADO"
            if codigo == 0:
                ctx.progreso(1)
                return True, f"{len(rutas)} audios unidos · {nota}"
            _borrar()
            print(f"[Audio] Unir sin recodificar falló ({(ultimas[-1] if ultimas else '')[:80]}): se recodifica.")

        # --- 2) Recodificar: todos a la frecuencia más alta que haya, en estéreo si alguno lo es ---
        tasa = max(a.get("frecuencia") or 0 for a in audios) or 44100
        canales = "mono" if all((a.get("canales") or 2) == 1 for a in audios) else "stereo"
        piezas, grupos = rutas, en_tandas(rutas)
        if len(grupos) > 1:
            tmp = tmp or tempfile.mkdtemp(prefix="dmt_union_")
            piezas = _unir_por_tandas(grupos, tasa, canales, [a["dur"] for a in audios], tmp, ctx)
            if ctx.saltar:
                return False, "CANCELADO"
        entradas, grafo, pares = [], [], ""
        for n, r in enumerate(piezas):
            entradas += ["-i", r]
            grafo.append(_igualar_audio(n, tasa, canales))
            pares += f"[a{n}]"
        union = ";".join(grafo) + f";{pares}concat=n={len(piezas)}:v=0:a=1"
        datos = 0
        if piezas is not rutas:             # los temporales no traen etiquetas: se toman del primer audio
            datos = len(piezas)
            entradas += ["-i", rutas[0]]
        cola = []
        if frecuencia:
            args = _quitar_opcion(args, "-ar")
        if op.canales != CANALES[0]:
            args = _quitar_opcion(args, "-ac") + ["-ac", "1" if op.canales == CANALES[1] else "2"]
        notas = []
        base_cmd = ["ffmpeg", "-y", "-hide_banner", "-nostdin", *entradas]
        if op.normalizar:
            ctx.estado("Midiendo el volumen…", "#888888")
            medido = _medir_volumen(ctx, base_cmd, lambda f: ["-filter_complex", f"{union}[u];[u]{f}[a]"], ["-map", "[a]"], total,
                                    lambda f: (ctx.progreso(f * 0.4), ctx.estado(f"Midiendo el volumen: {int(f * 100)}%")))
            if ctx.saltar:
                return False, "CANCELADO"
            if medido:
                cola += [medido] + ([] if frecuencia else [f"aresample={tasa}"])
                notas.append("volumen normalizado")
                avance = lambda f: (ctx.progreso(0.4 + f * 0.6), ctx.estado(f"Uniendo: {int(f * 100)}%"))
        if frecuencia:
            hz, por_que = frecuencia_posible(op.formato, int(frecuencia.group()))
            cola.append(f"aresample={hz}")
            if por_que:
                notas.append(por_que)
        cmd = [*base_cmd, "-filter_complex", union + (f"[u];[u]{','.join(cola)}[a]" if cola else "[a]"),
               "-map", "[a]", "-map_metadata", str(datos), "-map_metadata:s:a", f"{datos}:s:a:0", *args, out_path]
        codigo, ultimas = correr_con_avance(ctx, cmd, total, avance)
        if ctx.saltar:
            _borrar()
            return False, "CANCELADO"
        if codigo != 0:
            _borrar()
            return False, f"ERROR FFMPEG: {(ultimas[-1] if ultimas else '')[:70]}"
        ctx.progreso(1)
        return True, " · ".join([f"{len(rutas)} audios unidos", *notas])
    except Exception as e:
        _borrar()
        return False, str(e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
