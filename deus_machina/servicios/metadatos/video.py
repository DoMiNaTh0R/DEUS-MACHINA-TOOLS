# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: video."""
import os
import re
import shutil
import subprocess

from deus_machina.nucleo.carga import MP4
from deus_machina.servicios.metadatos.base import _mlab_dec, _mlab_discard, _mlab_ffprobe, _mlab_media_signature, _mlab_run, mlab_field, mlab_target_path


_VIDEO_CATALOG = [
    ("title",         "Título",             "Información", False),
    ("artist",        "Artista / Autor",    "Autoría",     True),
    ("album",         "Álbum",              "Información", False),
    ("genre",         "Género",             "Información", False),
    ("date",          "Fecha",              "Fechas",      True),
    ("comment",       "Comentario",         "Información", False),
    ("description",   "Descripción",        "Información", False),
    ("copyright",     "Copyright",          "Autoría",     False),
    ("creation_time", "Fecha de creación",  "Fechas",      True),
]


# Tags que escribe el propio muxer y no identifican a nadie: no se reportan
# como metadata pendiente (major_brand, handler genérico, duración de pista...).
_VIDEO_BENIGN_STREAM = {"language", "handler_name", "vendor_id", "duration",
                        "encoder", "_statistics_tags", "_statistics_writing_app"}


_VIDEO_BENIGN_FORMAT = {"major_brand", "minor_version", "compatible_brands"}


_VIDEO_READONLY = [
    ("encoder",       "Codificado con",     "Software",    True),
    ("location",      "Ubicación GPS",      "Ubicación",   True),
    ("com.apple.quicktime.location.ISO6709", "Ubicación GPS (Apple)", "Ubicación", True),
    ("com.apple.quicktime.make", "Marca del equipo", "Dispositivo", True),
    ("com.apple.quicktime.model", "Modelo del equipo", "Dispositivo", True),
    ("com.apple.quicktime.software", "Software del equipo", "Software", True),
]


def _video_tag_benigno(key, val):
    k = (key or "").lower()
    if k in _VIDEO_BENIGN_STREAM or k in _VIDEO_BENIGN_FORMAT:
        if k == "encoder":
            return bool(re.match(r"^lavf[\d.]*$", str(val or "").strip().lower()))
        return True
    return False


def _ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("FFmpeg no está disponible (no se encontró en el PATH).")
    return exe


def _video_read_fields(path):
    fields = []
    data = _mlab_ffprobe(path)
    if not data:
        return fields
    tags = {k.lower(): v for k, v in (data.get("format", {}).get("tags", {}) or {}).items()}
    for key, label, group, sens in _VIDEO_CATALOG:
        val = _mlab_dec(tags.get(key))
        if val:
            fields.append(mlab_field(f"video:{key}", label, val, "text", group, sens))
    for key, label, group, sens in _VIDEO_READONLY:
        val = _mlab_dec(tags.get(key.lower()))
        if val and not _video_tag_benigno(key, val):
            fields.append(mlab_field(f"videoro:{key}", label, val, "readonly", group, sens))
    # Metadata a nivel de stream (handler_name, title de pistas, etc.)
    extra = 0
    for s in data.get("streams", []):
        for k, v in (s.get("tags", {}) or {}).items():
            if _video_tag_benigno(k, v):
                continue
            if _mlab_dec(v):
                extra += 1
    if extra:
        fields.append(mlab_field("videoro:streams", "Metadata en pistas",
                                 f"{extra} campo(s)", "readonly", "Información", False))
    return fields


def _video_sanitize(src, dst, audio_only=False):
    exe = _ffmpeg_exe()
    sig = _mlab_media_signature(src)
    nstreams = sig["n"] if sig else 0
    mapa = ["-map", "0:a"] if audio_only else ["-map", "0"]
    if audio_only:
        nstreams = 1
    base = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", src] + mapa + [
            "-c", "copy", "-map_metadata", "-1", "-map_chapters", "-1"]
    for i in range(nstreams):
        base += [f"-map_metadata:s:{i}", "-1", f"-metadata:s:{i}", "handler_name="]
    intentos = [base + ["-fflags", "+bitexact", dst], base + [dst]]
    last_err = ""
    for cmd in intentos:
        try:
            rc, _out, err = _mlab_run(cmd, timeout=1800)
        except subprocess.TimeoutExpired:
            _mlab_discard(dst)
            return False, "FFmpeg superó el tiempo máximo de proceso."
        if rc == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
            return True, None
        last_err = "\n".join((err or "").splitlines()[-8:])
        _mlab_discard(dst)
    return False, f"FFmpeg no pudo remuxear sin recodificar.\n{last_err}"


def _descripcion_mov(origen, dst, values):
    """FFmpeg no guarda la descripción en los .mov (ni la nueva ni la que ya traían): se escribe aparte."""
    if "video:description" in values:
        texto = str(values["video:description"] or "")
    else:
        etiquetas = ((_mlab_ffprobe(origen) or {}).get("format", {}).get("tags", {}) or {})
        texto = _mlab_dec(next((v for k, v in etiquetas.items() if k.lower() == "description"), "")) or ""
    if not texto.strip():
        return
    archivo = MP4(dst)
    if archivo.tags is None:
        archivo.add_tags()
    archivo.tags["desc"] = [texto]
    archivo.save()


def _video_write_fields(path, values):
    """La edición de video NO sobrescribe el original: genera *_editado."""
    exe = _ffmpeg_exe()
    dst = mlab_target_path(path, "_editado")
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", path,
           "-map", "0", "-c", "copy", "-map_metadata", "0"]
    for key, val in values.items():
        if not key.startswith("video:"):
            continue
        name = key.split(":", 1)[1]
        cmd += ["-metadata", f"{name}={str(val or '')}"]
    cmd.append(dst)
    rc, _out, err = _mlab_run(cmd, timeout=1800)
    if rc != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
        _mlab_discard(dst)
        raise RuntimeError("FFmpeg no pudo escribir la metadata.\n" +
                           "\n".join((err or "").splitlines()[-8:]))
    if dst.lower().endswith(".mov"):
        try:
            _descripcion_mov(path, dst, values)
        except Exception as e:
            _mlab_discard(dst)
            raise RuntimeError(f"No se pudo guardar la descripción: {e}") from e
    from deus_machina.servicios.metadatos.api import _mlab_verify_content   # api importa este módulo
    ok, detail = _mlab_verify_content(path, dst, "video")
    if not ok:
        _mlab_discard(dst)
        raise RuntimeError(f"El archivo generado no superó la verificación: {detail}")
    return dst
