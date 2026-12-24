# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: catálogo de formatos y utilidades comunes."""
import json
import os
import shutil
import subprocess
import uuid

from deus_machina.nucleo.procesos import _startup_info_modulo


MLAB_SENSITIVE_GROUPS = ("Ubicación", "Dispositivo", "Autoría", "Software", "Fechas")


# kind  : familia de procesamiento
# edit  : permite edición manual de campos
# clean : permite sanitización (crear *_CLEAN)
# copy  : la edición NO sobrescribe el original, genera *_editado
MLAB_FORMATS = {
    ".jpg":  {"kind": "jpeg",  "edit": True,  "clean": True,  "label": "JPEG"},
    ".jpeg": {"kind": "jpeg",  "edit": True,  "clean": True,  "label": "JPEG"},
    ".jpe":  {"kind": "jpeg",  "edit": True,  "clean": True,  "label": "JPEG"},
    ".png":  {"kind": "png",   "edit": True,  "clean": True,  "label": "PNG"},
    ".webp": {"kind": "webp",  "edit": False, "clean": True,  "label": "WebP"},
    ".tif":  {"kind": "tiff",  "edit": True,  "clean": True,  "label": "TIFF"},
    ".tiff": {"kind": "tiff",  "edit": True,  "clean": True,  "label": "TIFF"},

    ".mp3":  {"kind": "audio", "edit": True,  "clean": True,  "label": "MP3"},
    ".flac": {"kind": "audio", "edit": True,  "clean": True,  "label": "FLAC"},
    ".m4a":  {"kind": "audio", "edit": True,  "clean": True,  "label": "M4A"},
    ".ogg":  {"kind": "audio", "edit": True,  "clean": True,  "label": "OGG"},
    ".opus": {"kind": "audio", "edit": True,  "clean": True,  "label": "Opus"},
    ".wav":  {"kind": "audio", "edit": True,  "clean": True,  "label": "WAV"},
    ".aac":  {"kind": "audio", "edit": False, "clean": True,  "label": "AAC"},

    ".mp4":  {"kind": "video", "edit": True,  "clean": True,  "copy": True, "label": "MP4"},
    ".m4v":  {"kind": "video", "edit": True,  "clean": True,  "copy": True, "label": "M4V"},
    ".mov":  {"kind": "video", "edit": True,  "clean": True,  "copy": True, "label": "MOV"},
    ".mkv":  {"kind": "video", "edit": True,  "clean": True,  "copy": True, "label": "MKV"},
    ".webm": {"kind": "video", "edit": True,  "clean": True,  "copy": True, "label": "WebM"},
    ".avi":  {"kind": "video", "edit": False, "clean": True,  "label": "AVI"},
    ".wmv":  {"kind": "video", "edit": False, "clean": True,  "label": "WMV"},
    ".flv":  {"kind": "video", "edit": False, "clean": True,  "label": "FLV"},

    ".pdf":  {"kind": "pdf",   "edit": True,  "clean": True,  "label": "PDF"},

    ".docx": {"kind": "ooxml", "edit": True,  "clean": True,  "label": "Word"},
    ".xlsx": {"kind": "ooxml", "edit": True,  "clean": True,  "label": "Excel"},
    ".xlsm": {"kind": "ooxml", "edit": True,  "clean": True,  "label": "Excel (macros)"},
    ".pptx": {"kind": "ooxml", "edit": True,  "clean": True,  "label": "PowerPoint"},
    ".ppsx": {"kind": "ooxml", "edit": True,  "clean": True,  "label": "PowerPoint"},

    # Solo lectura: sanitizarlos puede romper el archivo (los datos de imagen
    # se referencian desde los propios IFD) o no hay forma fiable de hacerlo.
    ".cr2":  {"kind": "raw",   "edit": False, "clean": False, "label": "RAW Canon"},
    ".cr3":  {"kind": "raw",   "edit": False, "clean": False, "label": "RAW Canon"},
    ".nef":  {"kind": "raw",   "edit": False, "clean": False, "label": "RAW Nikon"},
    ".arw":  {"kind": "raw",   "edit": False, "clean": False, "label": "RAW Sony"},
    ".dng":  {"kind": "raw",   "edit": False, "clean": False, "label": "DNG"},
    ".heic": {"kind": "heif",  "edit": False, "clean": False, "label": "HEIC"},
    ".heif": {"kind": "heif",  "edit": False, "clean": False, "label": "HEIF"},
}


MLAB_VALID_EXT = set(MLAB_FORMATS.keys())


def mlab_caps(path):
    """Devuelve las capacidades del formato. Nunca lanza excepción."""
    try:
        ext = os.path.splitext(path)[1].lower()
    except Exception:
        ext = ""
    info = MLAB_FORMATS.get(ext)
    if not info:
        return {"ext": ext, "kind": None, "edit": False, "clean": False,
                "copy": False, "analyze": False, "label": "No soportado"}
    return {"ext": ext, "kind": info["kind"], "edit": info["edit"],
            "clean": info["clean"], "copy": info.get("copy", False),
            "analyze": True, "label": info["label"]}


def mlab_field(key, label, value, ftype="text", group="Información", sensitive=False):
    return {"key": key, "label": label, "value": "" if value is None else str(value),
            "type": ftype, "group": group, "sensitive": bool(sensitive)}


def mlab_unique_path(path):
    """Evita sobrescribir: archivo.ext -> archivo (1).ext si ya existe."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while True:
        cand = f"{base} ({i}){ext}"
        if not os.path.exists(cand):
            return cand
        i += 1


def mlab_target_path(path, suffix="_CLEAN"):
    folder, filename = os.path.split(path)
    name, ext = os.path.splitext(filename)
    return mlab_unique_path(os.path.join(folder, f"{name}{suffix}{ext}"))


def _mlab_tmp_for(path):
    folder, filename = os.path.split(path)
    return os.path.join(folder, f".~mlab_{uuid.uuid4().hex[:8]}_{filename}")


def _mlab_commit(tmp, dst):
    """Movimiento atómico del temporal al destino final (si falla, se borra el temporal)."""
    try:
        os.replace(tmp, dst)
    except Exception:
        _mlab_discard(tmp)
        raise


def _mlab_escribir_atomico(dst, datos):
    """Escribe en un temporal junto al destino y lo reemplaza; sin restos si algo falla."""
    tmp = _mlab_tmp_for(dst)
    try:
        with open(tmp, "wb") as fh:
            fh.write(datos)
    except Exception:
        _mlab_discard(tmp)
        raise
    _mlab_commit(tmp, dst)


def _mlab_discard(tmp):
    try:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    except Exception:
        pass


def _mlab_run(cmd, timeout=600):
    """Ejecuta un proceso capturando stderr (nunca lo tira a DEVNULL)."""
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="ignore",
                          timeout=timeout, startupinfo=_startup_info_modulo())
    return proc.returncode, (proc.stdout or ""), (proc.stderr or "")


def _mlab_ffprobe(path):
    """Datos objetivos del archivo multimedia (para verificar que no se dañó)."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    try:
        rc, out, _ = _mlab_run([exe, "-v", "quiet", "-print_format", "json",
                                "-show_format", "-show_streams", path], timeout=120)
        if rc != 0:
            return None
        return json.loads(out)
    except Exception:
        return None


def _mlab_media_signature(path):
    """Firma de contenido: duración, nº de streams y códecs. Para comparar."""
    data = _mlab_ffprobe(path)
    if not data:
        return None
    try:
        dur = float(data.get("format", {}).get("duration", 0) or 0)
    except Exception:
        dur = 0.0
    streams, media = [], []
    for s in data.get("streams", []):
        attached = bool((s.get("disposition") or {}).get("attached_pic"))
        item = (s.get("codec_type"), s.get("codec_name"),
                s.get("width"), s.get("height"))
        streams.append(item)
        if not attached:
            media.append(item)
    return {"duration": dur, "streams": streams, "n": len(streams),
            "media": media, "n_media": len(media)}


def _mlab_dec(val):
    """Convierte cualquier valor crudo de metadata a texto legible."""
    if val is None:
        return ""
    if isinstance(val, bytes):
        # UTF-16 solo si trae BOM: sin él, un texto cp1252/Latin-1 de longitud par
        # ("José", "González") se "decodificaba" como UTF-16 y salían ideogramas.
        encs = ("utf-8", "cp1252", "latin-1")
        if val[:2] in (b"\xff\xfe", b"\xfe\xff"):
            encs = ("utf-16",) + encs
        for enc in encs:
            try:
                return val.decode(enc).replace("\x00", "").strip()
            except Exception:
                continue
        return ""
    if isinstance(val, (list, tuple)):
        return ", ".join(_mlab_dec(v) for v in val if v not in (None, ""))
    return str(val).strip()


def _mlab_ascii_tag_bytes(text):
    """Texto -> bytes para un tag EXIF/TIFF de tipo ASCII (Artist, Copyright, Software...).
    La norma solo define ASCII de 7 bits, pero en la práctica el texto con acentos o
    símbolos (©, ñ, é...) se guarda en cp1252, que es lo que leen el Explorador de
    Windows, Adobe y Pillow. Si algún carácter no cabe en cp1252 (ł, kanji, emoji...)
    se guarda todo en UTF-8 en vez de perderlo con '?'. _mlab_dec distingue ambos casos."""
    text = "" if text is None else str(text)
    try:
        raw = text.encode("cp1252")
    except UnicodeEncodeError:
        return text.encode("utf-8")
    if not raw.isascii():
        try:
            raw.decode("utf-8")           # ambiguo: esos bytes cp1252 también son UTF-8 válido
            return text.encode("utf-8")
        except UnicodeDecodeError:
            pass
    return raw
