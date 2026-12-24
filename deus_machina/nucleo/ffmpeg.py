# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""FFmpeg: ubicación, capacidades reales de la GPU (medidas una vez) y datos de cada video."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from deus_machina.nucleo.rutas import _dmt_base_dir, _is_frozen_build, raiz_fuente
from deus_machina.nucleo.ytdlp_live import _instalar_buscador_ytdlp_live, _ytdlp_live_dir, conviene_live


def configurar_ffmpeg_local():
    """
    Busca FFmpeg en la carpeta local 'tools/ffmpeg/bin' y la agrega al PATH
    para que subprocess.run(["ffmpeg", ...]) funcione sin cambiar todo el código.
    También pone al frente la copia actualizada de yt-dlp (la que baja el .exe)
    cuando es más nueva que la incluida.
    """
    # 1. Detectar ruta base (ya sea .py o .exe)
    # (_is_frozen_build detecta igual con PyInstaller y con Nuitka, que no usa sys.frozen)
    if _is_frozen_build():
        base_path = os.path.dirname(sys.executable)
    else:
        base_path = raiz_fuente()

    # ── yt-dlp live (actualizaciones persistentes en .exe) ───────────────
    # Ruta en AppData/Local para que siempre sea escribible desde el .exe,
    # sin importar dónde esté instalado el ejecutable.
    yt_live = _ytdlp_live_dir()

    # Solo si es más nueva que la incluida: una copia vieja al frente tapaba a la nueva
    # (y el aviso de actualización volvía en cada sesión)
    if conviene_live(yt_live) and yt_live not in sys.path:
        _instalar_buscador_ytdlp_live(yt_live)
        sys.path.insert(0, yt_live)
        print("")
        print("--- [YT-DLP SETUP] ---")
        print(f"✅ Ruta de actualización inyectada: {yt_live}")
    # ─────────────────────────────────────────────────────────────────────

    # 2. Construir la ruta objetivo
    ffmpeg_local_bin = os.path.join(base_path, "tools", "ffmpeg", "bin")

    # 3. Verificar y vincular
    if os.path.exists(ffmpeg_local_bin):
        print("\n--- [FFMPEG SETUP] Encontrado localmente ---")
        # Agregar al principio del PATH para que tenga prioridad sobre cualquier otro ffmpeg instalado
        os.environ["PATH"] = ffmpeg_local_bin + os.pathsep + os.environ["PATH"]
        print(f"✅ Ruta vinculada al sistema: {ffmpeg_local_bin}")
        
        print("✅ Ruta vinculada y lista.\n")
    else:
        print("ℹ️ No se encontró 'tools/ffmpeg/bin'. Se usará FFmpeg del sistema si existe.")


# ==============================================================================
#  VIDEO: CAPACIDADES DE FFMPEG / GPU (se detectan UNA vez, con pruebas reales)
# ------------------------------------------------------------------------------
#  No se adivina por el nombre de la tarjeta: se codifica/decodifica un clip de
#  prueba de medio segundo con cada cosa que se va a usar. Lo que pasa, se usa;
#  lo que falla, se evita. Funciona igual con cualquier GPU, driver o build.
# ==============================================================================
_FF_CAPS = None


_FF_CAPS_LOCK = threading.Lock()


# Opciones de calidad NVENC, de la más completa a la mínima: se queda la
# primera combinación que el equipo acepte en la prueba real.
NVENC_FLAGS_CANDIDATOS = (
    ("-spatial-aq", "1", "-temporal-aq", "1", "-rc-lookahead", "20",
     "-bf", "3", "-b_ref_mode", "middle", "-multipass", "qres"),
    ("-spatial-aq", "1", "-rc-lookahead", "20",
     "-bf", "3", "-b_ref_mode", "middle", "-multipass", "qres"),
    ("-spatial-aq", "1", "-rc-lookahead", "20", "-multipass", "qres"),
    ("-spatial-aq", "1", "-rc-lookahead", "20"),
    (),
)


# Opciones genéricas de FFmpeg (no salen en -h encoder=, siempre existen)
_FF_OPC_GENERICAS = {"bf"}


# Códecs que NVDEC puede decodificar (según generación; si no puede, la ruta
# falla al primer cuadro y se reintenta sola por la siguiente)
NVDEC_CODECS = {"h264", "hevc", "vp9", "av1", "mpeg2video", "mpeg1video", "vc1", "vp8"}


# Selector de resolución (lado corto; nunca amplía)
VID_RES_OPCIONES = ["Original", "1440p (2K)", "1080p (Full HD)", "720p (HD)", "480p (SD)"]


# Convertir = lo más fiel posible ("visualmente idéntico") por encoder
VID_CALIDAD_FIEL = {
    "h264_nvenc": 19, "hevc_nvenc": 21, "av1_nvenc": 26,
    "libx264": 18, "libx265": 20, "libsvtav1": 25, "libaom-av1": 25, "libvpx-vp9": 24,
}


# Reducir Tamaño: niveles 1 (extrema) .. 5 (casi sin pérdida) por encoder.
# AV1 (NVENC y CPU) usa escala 0-63: sus valores se calibran aparte (≈ ×1.25).
VID_NIVELES = {
    "hevc_nvenc": (38, 33, 28, 24, 20),
    "av1_nvenc":  (48, 41, 35, 30, 25),
    "libx265":    (35, 30, 26, 22, 18),
    "libsvtav1":  (44, 38, 33, 28, 23),
    "libaom-av1": (44, 38, 33, 28, 23),
}


def _ff_run(cmd, timeout=25):
    """Ejecuta ffmpeg/ffprobe sin ventana. Devuelve (código, stdout, stderr)."""
    si = None
    if os.name == 'nt':
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, startupinfo=si,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (r.returncode,
                r.stdout.decode("utf-8", "ignore"),
                r.stderr.decode("utf-8", "ignore"))
    except Exception as e:
        return -1, "", str(e)


def _ff_nombres_lista(texto):
    """Nombres de la 2a columna de 'ffmpeg -encoders' / '-filters'."""
    nombres = set()
    for linea in texto.splitlines():
        partes = linea.split()
        if len(partes) >= 2 and not linea.startswith(("---", "Encoders", "Filters")):
            nombres.add(partes[1])
    return nombres


def _ff_opciones_encoder(encoder):
    """Opciones privadas que acepta un encoder según 'ffmpeg -h encoder=X'."""
    _, out, err = _ff_run(["ffmpeg", "-hide_banner", "-h", f"encoder={encoder}"])
    return set(re.findall(r"^\s+-([\w-]+)\s+<", out + err, flags=re.M))


def _ff_filtrar_flags(flags, opciones):
    """Quita de una combinación las opciones que la build no conoce."""
    salida = []
    for i in range(0, len(flags), 2):
        nombre = flags[i].lstrip("-")
        if nombre in _FF_OPC_GENERICAS or nombre in opciones:
            salida.extend(flags[i:i + 2])
    return tuple(salida)


def _ff_prueba_nvenc(encoder, flags, pix_fmt):
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
           "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-frames:v", "45",
           "-pix_fmt", pix_fmt, "-c:v", encoder, "-preset", "p5",
           "-rc", "vbr", "-cq", "28", "-b:v", "0", *flags, "-f", "null", "-"]
    codigo, _, err = _ff_run(cmd)
    return codigo == 0, err.strip()[-200:]


def _ff_firma_entorno():
    """
    Identifica la build de FFmpeg y la GPU/driver. Si algo de esto cambia, las
    capacidades guardadas dejan de valer y se vuelven a medir.
    """
    partes = []
    exe = shutil.which("ffmpeg") or "ffmpeg"
    try:
        st = os.stat(exe)
        partes.append(f"{os.path.basename(exe)}|{st.st_size}|{int(st.st_mtime)}")
    except OSError:
        partes.append(exe)
    codigo, out, _ = _ff_run(["ffmpeg", "-hide_banner", "-version"], timeout=15)
    partes.append((out.splitlines() or [""])[0][:100] if codigo == 0 else "sin-ffmpeg")
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        gpu = r.stdout.decode("utf-8", "ignore").strip().splitlines()
        partes.append(gpu[0].strip() if r.returncode == 0 and gpu else "sin-nvidia")
    except Exception:
        partes.append("sin-nvidia")
    return " || ".join(partes)


def _ff_caps_archivo():
    return os.path.join(_dmt_base_dir(), "ffmpeg_caps.json")


def _ff_caps_leer_cache(firma):
    """Capacidades medidas en un arranque anterior (si el equipo no cambió)."""
    try:
        with open(_ff_caps_archivo(), "r", encoding="utf-8") as fh:
            datos = json.load(fh)
        if datos.get("firma") != firma or datos.get("version") != 1:
            return None
        caps = datos["caps"]
        caps["encoders"] = set(caps.get("encoders") or [])
        caps["filters"] = set(caps.get("filters") or [])
        caps["nvenc"] = {k: (tuple(v) if v is not None else None)
                         for k, v in (caps.get("nvenc") or {}).items()}
        caps["nvenc10"] = dict(caps.get("nvenc10") or {})
        caps["detalle"] = dict(caps.get("detalle") or {})
        caps["de_cache"] = True
        return caps
    except Exception:
        return None


def _ff_caps_guardar_cache(firma, caps):
    try:
        plano = dict(caps)
        plano["encoders"] = sorted(caps.get("encoders") or ())
        plano["filters"] = sorted(caps.get("filters") or ())
        plano["nvenc"] = {k: (list(v) if v is not None else None)
                          for k, v in (caps.get("nvenc") or {}).items()}
        plano.pop("de_cache", None)
        ruta = _ff_caps_archivo()
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "firma": firma, "caps": plano}, fh, ensure_ascii=False)
        os.replace(tmp, ruta)
    except Exception as e:
        print(f"[FFmpeg] No se pudo guardar la detección de GPU: {e}")


def ffmpeg_capacidades(forzar=False):
    """
    Capacidades reales de la build de FFmpeg + GPU (con caché, segura entre hilos).
    La medición real (unos segundos de pruebas NVENC/NVDEC) se hace UNA sola vez
    por equipo: el resultado queda guardado en %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\
    ffmpeg_caps.json y solo se repite si cambia FFmpeg, la GPU o el driver.
    """
    global _FF_CAPS
    with _FF_CAPS_LOCK:
        if _FF_CAPS is not None and not forzar:
            return _FF_CAPS

        firma = _ff_firma_entorno()
        if not forzar:
            guardadas = _ff_caps_leer_cache(firma)
            if guardadas is not None:
                _FF_CAPS = guardadas
                print("[FFmpeg] Capacidades de GPU leídas de la detección anterior "
                      "(no se repiten las pruebas).")
                return _FF_CAPS

        t_inicio = time.time()
        caps = {"ok": False, "encoders": set(), "filters": set(), "cuda": False,
                "nvenc": {}, "nvenc10": {}, "nvdec": False, "gpu_total": False,
                "detalle": {}, "segundos": 0.0}
        codigo, out, _ = _ff_run(["ffmpeg", "-hide_banner", "-encoders"])
        if codigo != 0:
            _FF_CAPS = caps
            return caps            # sin FFmpeg no se guarda nada: se reintenta luego
        caps["ok"] = True
        caps["encoders"] = _ff_nombres_lista(out)
        _, out, _ = _ff_run(["ffmpeg", "-hide_banner", "-filters"])
        caps["filters"] = _ff_nombres_lista(out)
        _, out, _ = _ff_run(["ffmpeg", "-hide_banner", "-hwaccels"])
        caps["cuda"] = "cuda" in out.split()

        # --- NVENC: primero una prueba mínima (si falla, no hay NVENC usable) ---
        if "h264_nvenc" in caps["encoders"]:
            base_ok, err = _ff_prueba_nvenc("h264_nvenc", (), "nv12")
            caps["detalle"]["h264_nvenc_base"] = "ok" if base_ok else err
            if base_ok:
                for enc in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
                    if enc not in caps["encoders"]:
                        continue
                    opciones = _ff_opciones_encoder(enc)
                    elegido = None
                    for candidato in NVENC_FLAGS_CANDIDATOS:
                        flags = _ff_filtrar_flags(candidato, opciones)
                        ok, err = _ff_prueba_nvenc(enc, flags, "nv12")
                        if ok:
                            elegido = flags
                            break
                        caps["detalle"][f"{enc}{flags}"] = err
                    caps["nvenc"][enc] = elegido
                    # H.264 se entrega SIEMPRE en 8 bits: solo HEVC/AV1 prueban 10 bits
                    if elegido is not None and enc != "h264_nvenc":
                        ok10, _ = _ff_prueba_nvenc(enc, elegido, "p010le")
                        caps["nvenc10"][enc] = ok10

        # --- NVDEC (GPU decodifica) y ruta completa en GPU ---
        if caps["cuda"] and caps["nvenc"].get("h264_nvenc") is not None:
            prueba = os.path.join(tempfile.gettempdir(), f"dmt_nvdec_{os.getpid()}.mp4")
            try:
                codigo, _, _ = _ff_run(["ffmpeg", "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
                                        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
                                        "-frames:v", "30", "-c:v", "h264_nvenc", "-preset", "p1", prueba])
                if codigo == 0 and os.path.isfile(prueba):
                    codigo, _, err = _ff_run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
                                              "-hwaccel", "cuda", "-i", prueba,
                                              "-vf", "scale=320:180", "-c:v", "h264_nvenc", "-preset", "p1",
                                              "-f", "null", "-"])
                    caps["nvdec"] = codigo == 0
                    caps["detalle"]["nvdec"] = "ok" if codigo == 0 else err.strip()[-200:]
                    if "scale_cuda" in caps["filters"]:
                        codigo, _, err = _ff_run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
                                                  "-hwaccel", "cuda", "-hwaccel_output_format", "cuda",
                                                  "-i", prueba,
                                                  "-vf", "scale_cuda=w=320:h=180:interp_algo=lanczos"
                                                         ":format=nv12:passthrough=0",
                                                  "-c:v", "h264_nvenc", "-preset", "p1",
                                                  "-f", "null", "-"])
                        caps["gpu_total"] = codigo == 0
                        caps["detalle"]["gpu_total"] = "ok" if codigo == 0 else err.strip()[-200:]
            finally:
                try:
                    os.remove(prueba)
                except OSError:
                    pass

        caps["segundos"] = time.time() - t_inicio
        _si = lambda v: "✓" if v else "✗"
        _cods = [n for n, e in (("H.264", "h264_nvenc"), ("H.265", "hevc_nvenc"), ("AV1", "av1_nvenc"))
                 if caps["nvenc"].get(e) is not None]
        _diez = [n for n, e in (("H.265", "hevc_nvenc"), ("AV1", "av1_nvenc")) if caps["nvenc10"].get(e)]
        print(f"[FFmpeg] NVENC {'/'.join(_cods) or '✗'} (10 bits: {'/'.join(_diez) or '✗'}) · "
              f"NVDEC {_si(caps['nvdec'])} · GPU completa {_si(caps['gpu_total'])} · "
              f"SVT-AV1 {_si('libsvtav1' in caps['encoders'])} · {caps['segundos']:.1f} s")
        _ff_caps_guardar_cache(firma, caps)      # la próxima vez ya no se mide
        _FF_CAPS = caps
        return caps


# ------------------------------------------------------------------------------
#  Análisis de un archivo (un solo ffprobe en JSON)
# ------------------------------------------------------------------------------
def _pix_bits(pix_fmt):
    pf = (pix_fmt or "").lower()
    m = re.match(r"^p[02](\d\d)", pf)              # p010 / p016 / p210 ...
    if m:
        return int(m.group(1))
    m = re.search(r"p(\d{1,2})(le|be)$", pf)       # yuv420p10le
    if m:
        return int(m.group(1))
    m = re.search(r"(\d{2})(le|be)$", pf)          # gray10le, x2rgb10le
    if m:
        return int(m.group(1))
    return 8


def _pix_croma(pix_fmt):
    pf = (pix_fmt or "").lower()
    if "420" in pf or pf.startswith(("nv12", "nv21", "p010", "p012", "p016")):
        return "420"
    if "422" in pf or pf.startswith(("nv16", "p210", "p212", "p216", "yuyv", "uyvy")):
        return "422"
    if "444" in pf or pf.startswith(("gbr", "rgb", "bgr")):
        return "444"
    return "otro"


def _fps(texto):
    """'30000/1001' -> 29.97 ; None si no se entiende."""
    try:
        num, _, den = str(texto or "").partition("/")
        valor = float(num) / float(den or 1)
        return valor if 0 < valor < 1000 else None
    except (ValueError, ZeroDivisionError):
        return None


def vid_info(ruta):
    """Datos del video/audio de un archivo. {'ok': False} si ffprobe falla."""
    codigo, out, _ = _ff_run(["ffprobe", "-v", "error", "-print_format", "json",
                              "-show_format", "-show_streams", ruta], timeout=40)
    info = {"ok": False, "vcodec": None, "acodec": None}
    if codigo != 0:
        return info
    try:
        data = json.loads(out or "{}")
    except Exception:
        return info
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}

    def _num(x, tipo=float):
        try:
            return tipo(x)
        except (TypeError, ValueError):
            return None

    info["ok"] = True
    info["dur"] = _num(fmt.get("duration"))
    if v:
        info["vcodec"] = v.get("codec_name")
        info["pix_fmt"] = v.get("pix_fmt") or ""
        info["w"] = _num(v.get("width"), int) or 0
        info["h"] = _num(v.get("height"), int) or 0
        bits = _num(v.get("bits_per_raw_sample"), int)
        info["bits"] = bits if bits and bits >= 8 else _pix_bits(info["pix_fmt"])
        info["croma"] = _pix_croma(info["pix_fmt"])
        info["vbr"] = _num(v.get("bit_rate"), int)
        info["fps"] = _fps(v.get("avg_frame_rate")) or _fps(v.get("r_frame_rate"))
        info["perfil"] = v.get("profile")
        info["nivel"] = v.get("level")
        # Rotación (celulares): matriz de visualización o etiqueta 'rotate'
        rot = 0.0
        volteo = False
        for sd in v.get("side_data_list") or []:
            if "rotation" in sd:
                rot = _num(sd.get("rotation")) or 0.0
            matriz = sd.get("displaymatrix")
            if isinstance(matriz, str):
                filas = re.findall(r":\s*(-?\d+)\s+(-?\d+)\s+(-?\d+)", matriz)
                if len(filas) >= 2:
                    a0, b0 = int(filas[0][0]), int(filas[0][1])
                    c0, d0 = int(filas[1][0]), int(filas[1][1])
                    volteo = (a0 * d0 - b0 * c0) < 0
        if not rot:
            rot = _num((v.get("tags") or {}).get("rotate")) or 0.0
        giro = int(round((-rot) % 360)) % 360          # igual que el autorotate de FFmpeg
        info["giro"] = giro
        info["rotado"] = bool(giro) or volteo
        info["giro90"] = giro in (90, 270)
    if a:
        info["acodec"] = a.get("codec_name")
        info["abr"] = _num(a.get("bit_rate"), int)
    # Todas las pistas de audio (películas y videos doblados traen varias)
    info["audios"] = [{"codec": s.get("codec_name"), "canales": _num(s.get("channels"), int),
                       "idioma": (s.get("tags") or {}).get("language"),
                       "titulo": (s.get("tags") or {}).get("title"),
                       "abr": _num(s.get("bit_rate"), int),
                       "frecuencia": _num(s.get("sample_rate"), int),
                       "defecto": bool((s.get("disposition") or {}).get("default"))}
                      for s in streams if s.get("codec_type") == "audio"]
    info["subs"] = [s.get("codec_name") for s in streams if s.get("codec_type") == "subtitle"]
    info["subs_info"] = [{"codec": s.get("codec_name"), "idioma": (s.get("tags") or {}).get("language"),
                          "titulo": (s.get("tags") or {}).get("title"),
                          "defecto": bool((s.get("disposition") or {}).get("default")),
                          "forzado": bool((s.get("disposition") or {}).get("forced"))}
                         for s in streams if s.get("codec_type") == "subtitle"]
    return info


def inicio_oculto(ruta, flujo="v:0"):
    """
    Segundos que un archivo trae escondidos antes de empezar: los deja un recorte hecho sin recodificar (se guarda
    desde el cuadro clave anterior y una nota del archivo dice "no muestres esto"). Al copiar esa pista a otro
    contenedor la nota se pierde y lo escondido vuelve a salir. 0.0 si no trae nada (o no se pudo leer).
    """
    codigo, out, _ = _ff_run(["ffprobe", "-v", "error", "-select_streams", flujo, "-read_intervals", "%+#1",
                              "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", ruta], timeout=40)
    campos = (out.split() or [""])[0].split(",") if codigo == 0 else []
    if len(campos) < 2 or "D" not in campos[1]:
        return 0.0
    try:
        return max(0.0, -float(campos[0]))
    except ValueError:
        return 0.0


def vid_altura_objetivo(opcion):
    """'1080p (Full HD)' -> 1080 ; 'Original' -> None"""
    m = re.match(r"\s*(\d{3,4})p", str(opcion or ""))
    return int(m.group(1)) if m else None


def vid_dims_objetivo(info, corto_obj):
    """
    (ancho, alto) finales en orientación de pantalla, reduciendo el LADO CORTO
    a 'corto_obj' (un vertical 1080x1920 a 720p queda 720x1280). Nunca amplía:
    devuelve None si no hace falta reescalar.
    """
    w, h = info.get("w") or 0, info.get("h") or 0
    if not corto_obj or w <= 0 or h <= 0:
        return None
    dw, dh = (h, w) if info.get("giro90") else (w, h)
    corto = min(dw, dh)
    if corto <= corto_obj:
        return None
    f = corto_obj / corto
    if dw <= dh:
        nw, nh = corto_obj, int(round(dh * f / 2)) * 2
    else:
        nw, nh = int(round(dw * f / 2)) * 2, corto_obj
    return max(2, nw - nw % 2), max(2, nh - nh % 2)


LARGO_COMANDO = 24000       # Windows no deja pasar de 32,767 letras; el resto es para los filtros y las demás opciones


def en_tandas(rutas, por_archivo=130):
    """Los archivos repartidos en grupos que caben en un solo comando (por_archivo: lo que ocupa además su filtro)."""
    grupos, largo = [[]], 0
    for r in rutas:
        ocupa = len(r) + por_archivo
        if grupos[-1] and largo + ocupa > LARGO_COMANDO:
            grupos.append([])
            largo = 0
        grupos[-1].append(r)
        largo += ocupa
    return grupos


def correr_con_avance(ctx, cmd, duracion=0, al_avance=None, cwd=None, al_linea=None):
    """
    Corre FFmpeg dejando su proceso en ctx.proceso (para poder saltarlo) y avisando el avance real,
    0..1, según lo que lleva de 'duracion'. Devuelve (código, últimas líneas). Nunca deja un FFmpeg huérfano.
    """
    proc = ctx.proceso = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8",
        errors="replace", startupinfo=get_startup_info(), cwd=cwd,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ultimas, ultimo_ui = [], 0.0
    try:
        for line in proc.stdout:
            linea = line.strip()
            if linea:
                ultimas.append(linea)
                del ultimas[:-12]
                if al_linea:
                    al_linea(linea)
            if duracion and al_avance:
                tm = re.search(r"time=(\d{2,}):(\d{2}):(\d{2}\.\d+)", line)
                if tm and time.time() - ultimo_ui >= 0.25:
                    ultimo_ui = time.time()
                    h, m, s = tm.groups()
                    al_avance(min(1.0, max(0.0, (int(h) * 3600 + int(m) * 60 + float(s)) / duracion)))
        proc.wait()
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
                proc.wait(5)
            except Exception:
                pass
    return proc.returncode, ultimas


def get_startup_info():
    if os.name == 'nt':
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return si
    return None


def get_duration(path):
    """Duración en segundos según FFmpeg (0 si no se puede leer)."""
    try:
        r = subprocess.run(["ffmpeg", "-i", path], stderr=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                           encoding='utf-8', errors='ignore', startupinfo=get_startup_info(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"Duration: (\d{2}):(\d{2}):(\d{2}\.\d{2})", r.stderr)
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        return 0
    except Exception as e:
        print(f"Error Get Duration: {e}")
        return 0


def get_audio_bitrate(path):
    # UTF-8: con metadatos en japonés o emojis, cp1252 fallaba y siempre devolvía 320
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", path], stderr=subprocess.PIPE,
                           stdout=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                           startupinfo=get_startup_info(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"Audio:.*?, (\d+) kb/s", r.stderr)
        return int(m.group(1)) if m else 320
    except Exception:
        return 320
