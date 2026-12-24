# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: audio (ID3, Vorbis, MP4, WAV)."""
import os
import re
import shutil
import struct as _mlab_struct

from deus_machina.servicios.metadatos.base import _mlab_dec, _mlab_escribir_atomico, mlab_field
from deus_machina.servicios.metadatos.video import _video_sanitize


_AUDIO_CATALOG = [
    ("title",       "Título",            "Información", False),
    ("artist",      "Artista",           "Autoría",     True),
    ("album",       "Álbum",             "Información", False),
    ("albumartist", "Artista del álbum", "Información", False),
    ("composer",    "Compositor",        "Autoría",     False),
    ("genre",       "Género",            "Información", False),
    ("date",        "Fecha / Año",       "Fechas",      True),
    ("tracknumber", "Pista",             "Información", False),
    ("discnumber",  "Disco",             "Información", False),
    ("comment",     "Comentario",        "Información", False),
    ("copyright",   "Copyright",         "Autoría",     False),
    ("grouping",    "Agrupación",        "Información", False),
    ("lyrics",      "Letra",             "Información", False),
    ("encodedby",   "Codificado por",    "Software",    True),
]


_ID3_FRAMES = {
    "title": "TIT2", "artist": "TPE1", "album": "TALB", "albumartist": "TPE2",
    "composer": "TCOM", "genre": "TCON", "date": "TDRC", "tracknumber": "TRCK",
    "discnumber": "TPOS", "copyright": "TCOP", "grouping": "TIT1", "encodedby": "TENC",
}


_VORBIS_KEYS = {
    "title": "TITLE", "artist": "ARTIST", "album": "ALBUM", "albumartist": "ALBUMARTIST",
    "composer": "COMPOSER", "genre": "GENRE", "date": "DATE", "tracknumber": "TRACKNUMBER",
    "discnumber": "DISCNUMBER", "comment": "COMMENT", "copyright": "COPYRIGHT",
    "grouping": "GROUPING", "lyrics": "LYRICS", "encodedby": "ENCODEDBY",
}


_MP4_KEYS = {
    "title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART",
    "composer": "\xa9wrt", "genre": "\xa9gen", "date": "\xa9day", "comment": "\xa9cmt",
    "copyright": "cprt", "grouping": "\xa9grp", "lyrics": "\xa9lyr", "encodedby": "\xa9too",
}


def _audio_open(path, for_write=False):
    """Devuelve (objeto_mutagen, familia). familia: id3 | vorbis | mp4."""
    import mutagen
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        from mutagen.mp3 import MP3
        obj = MP3(path)
        if for_write and obj.tags is None:
            obj.add_tags()
        return obj, "id3"
    if ext == ".wav":
        from mutagen.wave import WAVE
        obj = WAVE(path)
        if for_write and obj.tags is None:
            obj.add_tags()
        return obj, "id3"
    if ext == ".aac":
        from mutagen.aac import AAC
        return AAC(path), "id3"
    if ext in (".m4a", ".mp4", ".m4v"):
        from mutagen.mp4 import MP4
        obj = MP4(path)
        if for_write and obj.tags is None:
            obj.add_tags()
        return obj, "mp4"
    if ext == ".flac":
        from mutagen.flac import FLAC
        return FLAC(path), "vorbis"
    if ext in (".ogg", ".opus", ".oga"):
        obj = mutagen.File(path)
        if obj is None:
            raise ValueError("No se pudo leer el contenedor Ogg.")
        return obj, "vorbis"
    obj = mutagen.File(path)
    if obj is None:
        raise ValueError("Formato de audio no reconocido.")
    fam = "mp4" if obj.__class__.__name__ == "MP4" else "vorbis"
    return obj, fam


def _audio_get(obj, fam, key):
    try:
        if fam == "id3":
            tags = obj.tags
            if not tags:
                return ""
            if key == "comment":
                frames = tags.getall("COMM")
                return _mlab_dec(frames[0].text) if frames else ""
            if key == "lyrics":
                frames = tags.getall("USLT")
                return _mlab_dec(frames[0].text) if frames else ""
            fid = _ID3_FRAMES.get(key)
            if not fid:
                return ""
            frames = tags.getall(fid)
            return _mlab_dec(frames[0].text) if frames else ""
        if fam == "vorbis":
            vk = _VORBIS_KEYS.get(key)
            if not vk:
                return ""
            val = obj.get(vk) or obj.get(vk.lower())
            if not val and key == "comment":
                val = obj.get("DESCRIPTION") or obj.get("description")
            return _mlab_dec(val)
        if fam == "mp4":
            if key in ("tracknumber", "discnumber"):
                atom = "trkn" if key == "tracknumber" else "disk"
                val = obj.get(atom)
                if val:
                    a, b = (list(val[0]) + [0, 0])[:2]
                    return f"{a}/{b}" if b else str(a)
                return ""
            mk = _MP4_KEYS.get(key)
            return _mlab_dec(obj.get(mk)) if mk else ""
    except Exception:
        return ""
    return ""


def _audio_set(obj, fam, key, val):
    val = "" if val is None else str(val).strip()
    if fam == "id3":
        import mutagen.id3 as _id3
        tags = obj.tags
        if key == "comment":
            tags.delall("COMM")
            if val:
                tags.add(_id3.COMM(encoding=3, lang="spa", desc="", text=[val]))
            return
        if key == "lyrics":
            tags.delall("USLT")
            if val:
                tags.add(_id3.USLT(encoding=3, lang="spa", desc="", text=val))
            return
        fid = _ID3_FRAMES.get(key)
        if not fid:
            return
        tags.delall(fid)
        if val:
            tags.add(getattr(_id3, fid)(encoding=3, text=[val]))
        return
    if fam == "vorbis":
        vk = _VORBIS_KEYS.get(key)
        if not vk:
            return
        for cand in (vk, vk.lower(), "DESCRIPTION", "description"):
            if cand in obj:
                try:
                    del obj[cand]
                except Exception:
                    pass
        if val:
            obj[vk] = [val]
        return
    if fam == "mp4":
        if key in ("tracknumber", "discnumber"):
            atom = "trkn" if key == "tracknumber" else "disk"
            obj.pop(atom, None)
            if val:
                nums = [int(x) for x in re.findall(r"\d+", val)[:2]] or [0]
                while len(nums) < 2:
                    nums.append(0)
                obj[atom] = [tuple(nums)]
            return
        mk = _MP4_KEYS.get(key)
        if not mk:
            return
        obj.pop(mk, None)
        if val:
            obj[mk] = [val]


def _audio_cover(path):
    """Devuelve (mime, bytes) de la carátula o None."""
    try:
        obj, fam = _audio_open(path)
        if fam == "id3" and obj.tags:
            pics = obj.tags.getall("APIC")
            if pics:
                return (pics[0].mime or "image/jpeg", pics[0].data)
        elif fam == "vorbis":
            pics = getattr(obj, "pictures", None)
            if pics:
                return (pics[0].mime or "image/jpeg", pics[0].data)
            blob = obj.get("metadata_block_picture") or obj.get("METADATA_BLOCK_PICTURE")
            if blob:
                import base64
                from mutagen.flac import Picture
                pic = Picture(base64.b64decode(blob[0]))
                return (pic.mime or "image/jpeg", pic.data)
        elif fam == "mp4":
            covr = obj.get("covr")
            if covr:
                from mutagen.mp4 import MP4Cover
                fmt = getattr(covr[0], "imageformat", MP4Cover.FORMAT_JPEG)
                mime = "image/png" if fmt == MP4Cover.FORMAT_PNG else "image/jpeg"
                return (mime, bytes(covr[0]))
    except Exception:
        return None
    return None


def _audio_set_cover(path, img_path):
    """img_path=None elimina la carátula. No toca el stream de audio."""
    data, mime = None, "image/jpeg"
    if img_path:
        with open(img_path, "rb") as fh:
            data = fh.read()
        if os.path.splitext(img_path)[1].lower() == ".png":
            mime = "image/png"
    obj, fam = _audio_open(path, for_write=True)
    if fam == "id3":
        import mutagen.id3 as _id3
        obj.tags.delall("APIC")
        if data:
            obj.tags.add(_id3.APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        obj.save()
    elif fam == "vorbis":
        import base64
        from mutagen.flac import Picture, FLAC
        if hasattr(obj, "clear_pictures"):
            obj.clear_pictures()
        for k in ("metadata_block_picture", "METADATA_BLOCK_PICTURE"):
            if k in obj:
                del obj[k]
        if data:
            pic = Picture()
            pic.data = data
            pic.type = 3
            pic.mime = mime
            if isinstance(obj, FLAC):
                obj.add_picture(pic)
            else:
                obj["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        obj.save()
    elif fam == "mp4":
        from mutagen.mp4 import MP4Cover
        obj.pop("covr", None)
        if data:
            fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            obj["covr"] = [MP4Cover(data, imageformat=fmt)]
        obj.save()
    return True


def _audio_read_fields(path):
    fields = []
    try:
        obj, fam = _audio_open(path)
    except Exception:
        return fields
    for key, label, group, sens in _AUDIO_CATALOG:
        val = _audio_get(obj, fam, key)
        if val:
            fields.append(mlab_field(f"audio:{key}", label, val, "text", group, sens))
    cover = _audio_cover(path)
    if cover:
        kb = max(1, len(cover[1]) // 1024)
        fields.append(mlab_field("audio:cover", "Carátula", f"{cover[0]} ({kb} KB)",
                                 "cover", "Información", False))
    return fields


def _audio_write_fields(path, values):
    obj, fam = _audio_open(path, for_write=True)
    for key, val in values.items():
        if not key.startswith("audio:"):
            continue
        name = key.split(":", 1)[1]
        if name == "cover":
            continue
        _audio_set(obj, fam, name, val)
    obj.save()
    return path


def _wav_sanitize(src, dst):
    """Elimina chunks RIFF de metadata conservando fmt/data intactos."""
    _DROP = {b"LIST", b"ID3 ", b"id3 ", b"bext", b"iXML", b"IXML", b"_PMX",
             b"CSET", b"DISP", b"umid", b"SMED", b"cart", b"afsp"}
    with open(src, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("No es un WAV válido.")
    body = bytearray()
    i, n = 12, len(data)
    while i + 8 <= n:
        cid = data[i:i + 4]
        size = _mlab_struct.unpack("<I", data[i + 4:i + 8])[0]
        chunk = data[i:i + 8 + size + (size & 1)]
        if cid not in _DROP:
            body += chunk
        i += 8 + size + (size & 1)
    out = b"RIFF" + _mlab_struct.pack("<I", len(body) + 4) + b"WAVE" + bytes(body)
    _mlab_escribir_atomico(dst, out)
    return True, None


def _audio_sanitize(src, dst):
    ext = os.path.splitext(src)[1].lower()
    if ext == ".wav":
        return _wav_sanitize(src, dst)
    if ext in (".m4a", ".aac"):
        # El contenedor MP4 guarda la fecha de creación en las cabeceras
        # (mvhd/tkhd); solo un remux con -bitexact la deja en cero.
        # Se mapean solo las pistas de audio: la carátula es metadata y debe caer.
        ok, err = _video_sanitize(src, dst, audio_only=True)
        if ok:
            return True, None
        # Si FFmpeg no está disponible se hace por tags, avisando del límite.
    shutil.copy2(src, dst)
    try:
        import mutagen
        from mutagen.flac import FLAC
        obj = mutagen.File(dst)
        if obj is not None:
            if isinstance(obj, FLAC):
                obj.delete()
                obj.clear_pictures()
                obj.metadata_blocks = [b for b in obj.metadata_blocks
                                       if b.code not in (2, 6)]   # APPLICATION, PICTURE
                obj.save(deleteid3=True)
            else:
                if obj.tags is not None:
                    obj.delete()
                    obj.save()
        try:
            from mutagen.apev2 import delete as _ape_delete
            _ape_delete(dst)
        except Exception:
            pass
    except Exception as e:
        raise RuntimeError(f"No se pudieron borrar los tags: {e}")
    return True, None
