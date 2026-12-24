# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: leer, escribir, limpiar y verificar cualquier formato."""
import os
import shutil
import zipfile as _mlab_zipfile

from deus_machina.servicios.metadatos.audio import _AUDIO_CATALOG, _audio_read_fields, _audio_sanitize, _audio_write_fields
from deus_machina.servicios.metadatos.base import _mlab_discard, _mlab_media_signature, mlab_caps, mlab_target_path
from deus_machina.servicios.metadatos.documentos import _OOXML_CATALOG, _PDF_CATALOG, _mlab_fitz, _ooxml_read_fields, _ooxml_sanitize, _ooxml_write_fields, _pdf_read_fields, _pdf_sanitize, _pdf_write_fields
from deus_machina.servicios.metadatos.imagen import _PNG_TEXT_KEYS, _TIFF_CATALOG, _exif_read_fields, _exif_write_fields, _heif_read_fields, _jpeg_exif_catalog, _jpeg_sanitize, _png_read_fields, _png_rewrite, _png_write_fields, _raw_read_fields, _tiff_is_lossy, _tiff_read_fields, _tiff_save, _tiff_write_fields, _webp_read_fields, _webp_sanitize
from deus_machina.servicios.metadatos.video import _VIDEO_CATALOG, _video_read_fields, _video_sanitize, _video_write_fields


_READERS = {
    "jpeg": _exif_read_fields,
    "png": _png_read_fields,
    "webp": _webp_read_fields,
    "tiff": _tiff_read_fields,
    "audio": _audio_read_fields,
    "video": _video_read_fields,
    "pdf": _pdf_read_fields,
    "ooxml": _ooxml_read_fields,
    "raw": _raw_read_fields,
    "heif": _heif_read_fields,
}


def mlab_read(path):
    """Lee la metadata relevante. Devuelve solo campos CON datos."""
    caps = mlab_caps(path)
    res = {"ok": False, "caps": caps, "fields": [], "error": None}
    if not os.path.isfile(path):
        res["error"] = "El archivo ya no existe."
        return res
    if not caps["kind"]:
        res["error"] = f"El formato {caps['ext']} no está soportado."
        return res
    reader = _READERS.get(caps["kind"])
    try:
        res["fields"] = reader(path) or []
        res["ok"] = True
    except Exception as e:
        res["error"] = str(e)
    return res


def mlab_addable_fields(path):
    """Campos que el usuario puede AÑADIR a mano (los que aún no tienen datos)."""
    caps = mlab_caps(path)
    if not caps["edit"]:
        return []
    existing = {f["key"] for f in mlab_read(path).get("fields", [])}
    out = []
    kind = caps["kind"]
    if kind == "jpeg":
        for key, label, ifd, tag, ftype, group, sens in _jpeg_exif_catalog():
            out.append((key, label, ftype, group, sens))
        out.append(("exif:GPS", "Ubicación GPS", "gps", "Ubicación", True))
    elif kind == "png":
        for key, label, _pk, sens in _PNG_TEXT_KEYS:
            out.append((key, label, "text", "Información", sens))
    elif kind == "tiff":
        for key, label, _tag, group, sens in _TIFF_CATALOG:
            out.append((key, label, "text", group, sens))
    elif kind == "audio":
        for key, label, group, sens in _AUDIO_CATALOG:
            out.append((f"audio:{key}", label, "text", group, sens))
    elif kind == "video":
        for key, label, group, sens in _VIDEO_CATALOG:
            out.append((f"video:{key}", label, "text", group, sens))
    elif kind == "pdf":
        for key, label, group, sens in _PDF_CATALOG:
            out.append((f"pdf:{key}", label, "text", group, sens))
    elif kind == "ooxml":
        for key, _tag, label, group, sens in _OOXML_CATALOG:
            out.append((f"ooxml:{key}", label, "text", group, sens))
    return [o for o in out if o[0] not in existing]


def mlab_copia_editable(path):
    """
    "Guardar como copia": deja el original intacto y devuelve la copia «_editado» sobre la que se escribe.
    En video devuelve la misma ruta: su edición ya genera siempre una copia.
    """
    if mlab_caps(path).get("copy"):
        return path
    dst = mlab_target_path(path, "_editado")
    shutil.copy2(path, dst)
    return dst


def mlab_write(path, values):
    """Escribe los campos editados.
    Devuelve (ok, error, ruta_resultante). En video la ruta es *_editado."""
    caps = mlab_caps(path)
    if not caps["edit"]:
        return False, "Este formato no permite edición manual.", None
    writers = {
        "jpeg": _exif_write_fields,
        "png": _png_write_fields,
        "tiff": _tiff_write_fields,
        "audio": _audio_write_fields,
        "video": _video_write_fields,
        "pdf": _pdf_write_fields,
        "ooxml": _ooxml_write_fields,
    }
    fn = writers.get(caps["kind"])
    if not fn:
        return False, "Este formato no permite edición manual.", None
    try:
        out = fn(path, values)
        return True, None, out or path
    except Exception as e:
        return False, str(e), None


_SANITIZERS = {
    "jpeg": _jpeg_sanitize,
    "png": lambda s, d: _png_rewrite(s, d, strip_all=True),
    "webp": _webp_sanitize,
    "tiff": lambda s, d: _tiff_save(s, d, strip=True),
    "audio": _audio_sanitize,
    "video": _video_sanitize,
    "pdf": _pdf_sanitize,
    "ooxml": _ooxml_sanitize,
}


def _mlab_verify_content(src, dst, kind):
    """Comprueba que el contenido real sobrevivió intacto."""
    try:
        if not os.path.isfile(dst):
            return False, "no se generó el archivo"
        if os.path.getsize(dst) == 0:
            return False, "el archivo resultante está vacío"

        if kind in ("jpeg", "png", "webp", "tiff"):
            from PIL import Image as _I
            with _I.open(src) as a, _I.open(dst) as b:
                if a.size != b.size:
                    return False, f"cambiaron las dimensiones ({a.size} -> {b.size})"
                if a.mode != b.mode:
                    return False, f"cambió el modo de color ({a.mode} -> {b.mode})"
                b.load()
            return True, "imagen válida, dimensiones y modo intactos"

        if kind in ("audio", "video"):
            sa, sb = _mlab_media_signature(src), _mlab_media_signature(dst)
            if sa and sb:
                # Las carátulas incrustadas son metadata: que desaparezcan es
                # el resultado correcto, no una pérdida de contenido.
                key = "media" if kind == "audio" else "streams"
                na, nb = len(sa[key]), len(sb[key])
                if na != nb:
                    return False, f"cambió el número de pistas ({na} -> {nb})"
                if sa["duration"] and abs(sa["duration"] - sb["duration"]) > 1.0:
                    return False, (f"cambió la duración "
                                   f"({sa['duration']:.2f}s -> {sb['duration']:.2f}s)")
                if [s[1] for s in sa[key]] != [s[1] for s in sb[key]]:
                    return False, "cambiaron los códecs"
                return True, f"{nb} pista(s), duración y códecs intactos"
            import mutagen
            f = mutagen.File(dst)
            if f is None:
                return False, "el archivo resultante no se puede abrir"
            return True, "archivo válido"

        if kind == "pdf":
            f = _mlab_fitz()
            a, b = f.open(src), f.open(dst)
            try:
                if a.page_count != b.page_count:
                    return False, f"cambió el nº de páginas ({a.page_count} -> {b.page_count})"
                n = b.page_count
            finally:
                a.close()
                b.close()
            return True, f"{n} página(s) intactas"

        if kind == "ooxml":
            with _mlab_zipfile.ZipFile(src) as za, _mlab_zipfile.ZipFile(dst) as zb:
                bad = zb.testzip()
                if bad:
                    return False, f"entrada dañada: {bad}"
                a = {n for n in za.namelist() if not n.startswith("docProps/")}
                b = {n for n in zb.namelist() if not n.startswith("docProps/")}
                if a - b:
                    return False, f"faltan partes del documento: {sorted(a - b)[:3]}"
                n = len(b)
            return True, f"{n} partes del documento intactas"
    except Exception as e:
        return False, f"no se pudo verificar: {e}"
    return True, "archivo generado"


def mlab_residual(path):
    """Metadata que sigue presente tras sanitizar (debería ser ninguna)."""
    try:
        res = mlab_read(path)
        return [f["label"] for f in res.get("fields", [])]
    except Exception:
        return []


def mlab_sanitize(path, dst=None):
    """Crea la copia *_CLEAN, verifica el resultado y reporta.
    Devuelve dict(ok, dst, error, verify, residual, recoded)."""
    out = {"ok": False, "dst": None, "error": None, "verify": "", "residual": []}
    caps = mlab_caps(path)
    if not os.path.isfile(path):
        out["error"] = "El archivo ya no existe."
        return out
    if not caps["clean"]:
        out["error"] = (f"{caps['label']}: sanitización no disponible para este formato "
                        "(solo analizar).")
        return out
    if caps["kind"] == "tiff" and _tiff_is_lossy(path):
        out["error"] = ("TIFF con compresión JPEG interna: solo se permite analizar "
                        "(sanitizarlo obligaría a recomprimir).")
        return out

    dst = dst or mlab_target_path(path, "_CLEAN")
    fn = _SANITIZERS.get(caps["kind"])
    try:
        ok, err = fn(path, dst)
        if not ok:
            out["error"] = err or "Error desconocido."
            _mlab_discard(dst)
            return out
    except Exception as e:
        _mlab_discard(dst)
        out["error"] = str(e)
        return out

    ok, detail = _mlab_verify_content(path, dst, caps["kind"])
    out["verify"] = detail
    if not ok:
        _mlab_discard(dst)
        out["error"] = f"Verificación fallida: {detail}"
        return out

    out["residual"] = mlab_residual(dst)
    out["ok"] = True
    out["dst"] = dst
    return out


def mlab_analyze(path):
    """Informe de solo lectura. No modifica el archivo."""
    caps = mlab_caps(path)
    rep = {"name": os.path.basename(path), "label": caps["label"], "caps": caps,
           "size_mb": 0.0, "fields": [], "sensitive": [], "error": None}
    try:
        rep["size_mb"] = round(os.path.getsize(path) / (1024 * 1024), 2)
    except Exception:
        pass
    res = mlab_read(path)
    if res.get("error"):
        rep["error"] = res["error"]
    rep["fields"] = res.get("fields", [])
    rep["sensitive"] = [f for f in rep["fields"] if f["sensitive"]]
    return rep
