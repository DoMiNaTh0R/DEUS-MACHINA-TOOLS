# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: JPEG, PNG, WebP, TIFF, RAW y HEIF."""
import re
import shutil
import struct as _mlab_struct
import zlib as _mlab_zlib

from deus_machina.servicios.metadatos.base import _mlab_ascii_tag_bytes, _mlab_commit, _mlab_dec, _mlab_discard, _mlab_escribir_atomico, _mlab_tmp_for, mlab_field


# Segmentos que SÍ se conservan porque afectan a cómo se decodifica o se ve la
# imagen: JFIF (densidad), ICC_PROFILE (color) y Adobe APP14 (transformación de
# color en CMYK/YCCK). Todo lo demás (EXIF, XMP, IPTC, Photoshop, comentarios,
# miniaturas) es metadata y se elimina.
def _jpeg_keep_segment(marker, payload):
    if marker == 0xFE:                      # COM
        return False
    if 0xE0 <= marker <= 0xEF:              # APPn
        if marker == 0xE0 and payload[:5] == b"JFIF\x00":
            return True
        if marker == 0xE2 and payload[:11] == b"ICC_PROFILE":
            return True
        if marker == 0xEE and payload[:5] == b"Adobe":
            return True
        return False
    return True


def _jpeg_iter_segments(data):
    """Genera (marker, offset_segmento, longitud_total, payload)."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("No es un JPEG válido (falta SOI).")
    i, n = 2, len(data)
    while i < n:
        if data[i] != 0xFF:
            raise ValueError("Estructura JPEG inesperada.")
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            break
        marker = data[i]
        i += 1
        if marker in (0xD9,):                       # EOI
            yield (marker, i - 2, 2, b"")
            return
        if marker == 0xDA:                          # SOS: a partir de aquí, datos
            yield (marker, i - 2, n - (i - 2), data[i:])
            return
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:
            yield (marker, i - 2, 2, b"")
            continue
        if i + 2 > n:
            break
        seglen = _mlab_struct.unpack(">H", data[i:i + 2])[0]
        payload = data[i + 2:i + seglen]
        yield (marker, i - 2, seglen + 2, payload)
        i += seglen


def _jpeg_strip_bytes(data):
    out = bytearray(b"\xff\xd8")
    for marker, off, length, payload in _jpeg_iter_segments(data):
        if marker == 0xDA:
            out += data[off:]
            break
        if marker == 0xD9:
            out += b"\xff\xd9"
            break
        if _jpeg_keep_segment(marker, payload):
            out += data[off:off + length]
    return bytes(out)


def _jpeg_sanitize(src, dst):
    with open(src, "rb") as fh:
        data = fh.read()
    clean = _jpeg_strip_bytes(data)
    _mlab_escribir_atomico(dst, clean)
    return True, None


# --- EXIF: catálogo de campos expuestos al usuario -----------------------------
def _jpeg_exif_catalog():
    import piexif
    return [
        # (key, label, ifd, tag, type, group, sensible)
        ("exif:Artist",       "Autor / Artista",   "0th",  piexif.ImageIFD.Artist,           "text", "Autoría",    True),
        ("exif:Copyright",    "Copyright",         "0th",  piexif.ImageIFD.Copyright,        "text", "Autoría",    False),
        ("exif:ImageDescription", "Descripción",   "0th",  piexif.ImageIFD.ImageDescription, "text", "Información", False),
        ("exif:Software",     "Software",          "0th",  piexif.ImageIFD.Software,         "text", "Software",   True),
        ("exif:Make",         "Marca del equipo",  "0th",  piexif.ImageIFD.Make,             "text", "Dispositivo", True),
        ("exif:Model",        "Modelo del equipo", "0th",  piexif.ImageIFD.Model,            "text", "Dispositivo", True),
        ("exif:DateTime",     "Fecha de archivo",  "0th",  piexif.ImageIFD.DateTime,         "date", "Fechas",     True),
        ("exif:DateTimeOriginal", "Fecha de captura", "Exif", piexif.ExifIFD.DateTimeOriginal, "date", "Fechas",  True),
        ("exif:BodySerialNumber", "Nº de serie",   "Exif", piexif.ExifIFD.BodySerialNumber,  "text", "Dispositivo", True),
        ("exif:LensModel",    "Objetivo",          "Exif", piexif.ExifIFD.LensModel,         "text", "Dispositivo", False),
        ("exif:UserComment",  "Comentario",        "Exif", piexif.ExifIFD.UserComment,       "comment", "Información", False),
    ]


def _exif_gps_to_text(gps):
    """Convierte el IFD GPS a 'lat, lon' decimal legible."""
    import piexif
    try:
        def _deg(v, ref):
            d = v[0][0] / v[0][1]
            m = v[1][0] / v[1][1]
            s = v[2][0] / v[2][1]
            val = d + m / 60.0 + s / 3600.0
            if ref in (b"S", b"W", "S", "W"):
                val = -val
            return val
        lat = gps.get(piexif.GPSIFD.GPSLatitude)
        lon = gps.get(piexif.GPSIFD.GPSLongitude)
        if not lat or not lon:
            return ""
        la = _deg(lat, gps.get(piexif.GPSIFD.GPSLatitudeRef, b"N"))
        lo = _deg(lon, gps.get(piexif.GPSIFD.GPSLongitudeRef, b"E"))
        return f"{la:.6f}, {lo:.6f}"
    except Exception:
        return ""


def _exif_text_to_gps(text):
    """'20.6597, -103.3496' -> diccionario GPS IFD de piexif."""
    import piexif
    parts = [p.strip() for p in str(text).replace(";", ",").split(",") if p.strip()]
    if len(parts) < 2:
        raise ValueError("Formato GPS inválido. Usa: latitud, longitud")
    la, lo = float(parts[0]), float(parts[1])
    if not (-90 <= la <= 90) or not (-180 <= lo <= 180):
        raise ValueError("Coordenadas fuera de rango.")

    def _rat(val):
        val = abs(val)
        d = int(val)
        m = int((val - d) * 60)
        s = (val - d - m / 60.0) * 3600.0
        return ((d, 1), (m, 1), (int(round(s * 10000)), 10000))

    return {
        piexif.GPSIFD.GPSLatitudeRef: b"N" if la >= 0 else b"S",
        piexif.GPSIFD.GPSLatitude: _rat(la),
        piexif.GPSIFD.GPSLongitudeRef: b"E" if lo >= 0 else b"W",
        piexif.GPSIFD.GPSLongitude: _rat(lo),
    }


def _exif_load(path):
    import piexif
    try:
        return piexif.load(path)
    except Exception:
        return {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}


def _exif_read_fields(path):
    import piexif
    fields = []
    exif = _exif_load(path)
    for key, label, ifd, tag, ftype, group, sens in _jpeg_exif_catalog():
        raw = exif.get(ifd, {}).get(tag)
        if raw in (None, b"", ""):
            continue
        if ftype == "comment":
            try:
                import piexif.helper
                val = piexif.helper.UserComment.load(raw)
            except Exception:
                val = _mlab_dec(raw)
        else:
            val = _mlab_dec(raw)
        if val:
            fields.append(mlab_field(key, label, val, ftype, group, sens))
    gps_txt = _exif_gps_to_text(exif.get("GPS", {}) or {})
    if gps_txt:
        fields.append(mlab_field("exif:GPS", "Ubicación GPS", gps_txt, "gps", "Ubicación", True))
    return fields


def _exif_write_fields(path, values):
    """Escribe EXIF respetando el tipo de cada tag. No recodifica el JPEG."""
    import piexif
    exif = _exif_load(path)
    for ifd in ("0th", "Exif", "GPS", "1st"):
        exif.setdefault(ifd, {})

    catalog = {c[0]: c for c in _jpeg_exif_catalog()}
    for key, val in values.items():
        val = "" if val is None else str(val).strip()
        if key == "exif:GPS":
            if val:
                exif["GPS"] = _exif_text_to_gps(val)
            else:
                exif["GPS"] = {}
            continue
        if key not in catalog:
            continue
        _, _, ifd, tag, ftype, _, _ = catalog[key]
        if not val:
            exif[ifd].pop(tag, None)
            continue
        if ftype == "comment":
            import piexif.helper
            try:
                val.encode("ascii")
                enc = "ascii"
            except Exception:
                enc = "unicode"
            exif[ifd][tag] = piexif.helper.UserComment.dump(val, encoding=enc)
        elif ftype == "date":
            txt = val.replace("-", ":").replace("/", ":")
            if len(txt) == 10:
                txt += " 00:00:00"
            if not re.match(r"^\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}$", txt):
                raise ValueError(f"'{catalog[key][1]}' debe tener formato AAAA:MM:DD HH:MM:SS")
            exif[ifd][tag] = txt.encode("ascii")
        else:
            # Tags ASCII: acentos y símbolos (©, ñ, é...) ya no se sustituyen por '?'
            exif[ifd][tag] = _mlab_ascii_tag_bytes(val)

    if exif.get("thumbnail") is None:
        exif["1st"] = {}
    exif_bytes = piexif.dump(exif)
    tmp = _mlab_tmp_for(path)
    shutil.copy2(path, tmp)
    try:
        piexif.insert(exif_bytes, tmp)   # sustituye solo el segmento APP1
        _mlab_commit(tmp, path)
    except Exception:
        _mlab_discard(tmp)
        raise
    return path


_PNG_SIG = b"\x89PNG\r\n\x1a\n"


# Chunks auxiliares que afectan a cómo se ve la imagen: se conservan.
_PNG_KEEP_ANCILLARY = {
    b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD",
    b"pHYs", b"hIST", b"sPLT", b"acTL", b"fcTL", b"fdAT", b"cICP",
    b"mDCv", b"cLLi", b"cLLI",
}


_PNG_TEXT_KEYS = [
    ("png:Title",         "Título",      "Title",         False),
    ("png:Author",        "Autor",       "Author",        True),
    ("png:Description",   "Descripción", "Description",   False),
    ("png:Copyright",     "Copyright",   "Copyright",     False),
    ("png:Creation Time", "Fecha",       "Creation Time", True),
    ("png:Software",      "Software",    "Software",      True),
    ("png:Comment",       "Comentario",  "Comment",       False),
]


def _png_iter_chunks(data):
    if data[:8] != _PNG_SIG:
        raise ValueError("No es un PNG válido.")
    i = 8
    n = len(data)
    while i + 8 <= n:
        length = _mlab_struct.unpack(">I", data[i:i + 4])[0]
        ctype = data[i + 4:i + 8]
        payload = data[i + 8:i + 8 + length]
        yield ctype, payload
        i += 12 + length
        if ctype == b"IEND":
            break


def _png_chunk(ctype, payload):
    return (_mlab_struct.pack(">I", len(payload)) + ctype + payload +
            _mlab_struct.pack(">I", _mlab_zlib.crc32(ctype + payload) & 0xFFFFFFFF))


def _png_decode_text(ctype, payload):
    try:
        if ctype == b"tEXt":
            k, _, v = payload.partition(b"\x00")
            return k.decode("latin-1"), v.decode("latin-1")
        if ctype == b"zTXt":
            k, _, rest = payload.partition(b"\x00")
            return k.decode("latin-1"), _mlab_zlib.decompress(rest[1:]).decode("latin-1")
        if ctype == b"iTXt":
            k, _, rest = payload.partition(b"\x00")
            comp_flag = rest[0:1]
            rest = rest[2:]
            _, _, rest = rest.partition(b"\x00")   # language tag
            _, _, txt = rest.partition(b"\x00")    # translated keyword
            if comp_flag == b"\x01":
                txt = _mlab_zlib.decompress(txt)
            return k.decode("latin-1"), txt.decode("utf-8", "replace")
    except Exception:
        pass
    return None, None


def _png_read_fields(path):
    with open(path, "rb") as fh:
        data = fh.read()
    found = {}
    for ctype, payload in _png_iter_chunks(data):
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            k, v = _png_decode_text(ctype, payload)
            if k and v and k not in found:
                found[k] = v
        elif ctype == b"tIME" and len(payload) == 7:
            y, mo, d, h, mi, s = _mlab_struct.unpack(">HBBBBB", payload)
            found.setdefault("Creation Time", f"{y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}:{s:02d}")
    fields = []
    for key, label, pngkey, sens in _PNG_TEXT_KEYS:
        if found.get(pngkey):
            group = "Autoría" if sens and pngkey == "Author" else (
                "Software" if pngkey == "Software" else
                "Fechas" if pngkey == "Creation Time" else "Información")
            fields.append(mlab_field(key, label, found[pngkey], "text", group, sens))
    for k, v in found.items():
        if k not in [p[2] for p in _PNG_TEXT_KEYS]:
            fields.append(mlab_field(f"png:{k}", k, v, "text", "Información", False))
    return fields


def _png_rewrite(src, dst, text_map=None, strip_all=False):
    """Reescribe el PNG conservando IDAT byte a byte."""
    with open(src, "rb") as fh:
        data = fh.read()
    text_map = dict(text_map or {})
    out = bytearray(_PNG_SIG)
    inserted = False
    for ctype, payload in _png_iter_chunks(data):
        if ctype in (b"tEXt", b"zTXt", b"iTXt", b"tIME", b"eXIf", b"dSIG"):
            continue
        is_critical = bytes(ctype)[0:1].isupper()
        if not is_critical and ctype not in _PNG_KEEP_ANCILLARY:
            continue  # auxiliar desconocido: por spec es descartable
        if ctype == b"IDAT" and not inserted:
            if not strip_all and text_map:
                for k, v in text_map.items():
                    if not v:
                        continue
                    try:
                        payload_txt = k.encode("latin-1") + b"\x00" + v.encode("latin-1")
                        out += _png_chunk(b"tEXt", payload_txt)
                    except UnicodeEncodeError:
                        payload_txt = (k.encode("latin-1") + b"\x00\x00\x00" +
                                       b"\x00" + b"\x00" + v.encode("utf-8"))
                        out += _png_chunk(b"iTXt", payload_txt)
            inserted = True
        out += _png_chunk(ctype, payload)
    _mlab_escribir_atomico(dst, bytes(out))
    return True, None


def _png_write_fields(path, values):
    current = {}
    for f in _png_read_fields(path):
        current[f["key"].split(":", 1)[1]] = f["value"]
    for key, val in values.items():
        if not key.startswith("png:"):
            continue
        name = key.split(":", 1)[1]
        if val:
            current[name] = str(val)
        else:
            current.pop(name, None)
    _png_rewrite(path, path, text_map=current)
    return path


def _webp_chunks(data):
    i = 12
    n = len(data)
    while i + 8 <= n:
        cid = data[i:i + 4]
        size = _mlab_struct.unpack("<I", data[i + 4:i + 8])[0]
        payload = data[i + 8:i + 8 + size]
        yield cid, payload
        i += 8 + size + (size & 1)


def _webp_sanitize(src, dst):
    with open(src, "rb") as fh:
        data = fh.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("No es un WebP válido.")
    body = bytearray()
    for cid, payload in _webp_chunks(data):
        # El perfil de color (ICCP) NO es metadata personal: se conserva, igual
        # que el ICC_PROFILE en JPEG. Sin él los colores se ven distintos.
        if cid in (b"EXIF", b"XMP "):
            continue
        if cid == b"VP8X" and len(payload) >= 1:
            flags = payload[0] & ~0x0C   # limpia EXIF(0x08) y XMP(0x04); ICC(0x20) queda
            payload = bytes([flags]) + payload[1:]
        body += cid + _mlab_struct.pack("<I", len(payload)) + payload
        if len(payload) & 1:
            body += b"\x00"
    out = b"RIFF" + _mlab_struct.pack("<I", len(body) + 4) + b"WEBP" + bytes(body)
    _mlab_escribir_atomico(dst, out)
    return True, None


def _webp_read_fields(path):
    """Solo lectura: el editor no ofrece edición manual para WebP."""
    fields = []
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        for cid, payload in _webp_chunks(data):
            if cid == b"EXIF":
                tmp_fields = _exif_read_from_bytes(payload)
                fields.extend(tmp_fields)
            elif cid == b"XMP ":
                fields.append(mlab_field("webp:XMP", "Bloque XMP",
                                         f"{len(payload)} bytes", "text", "Información", True))
    except Exception:
        pass
    return fields


def _exif_read_from_bytes(blob):
    import piexif
    out = []
    try:
        if blob[:6] == b"Exif\x00\x00":
            blob = blob[6:]
        exif = piexif.load(b"Exif\x00\x00" + blob)
    except Exception:
        return out
    for key, label, ifd, tag, ftype, group, sens in _jpeg_exif_catalog():
        raw = exif.get(ifd, {}).get(tag)
        val = _mlab_dec(raw)
        if val:
            out.append(mlab_field(key, label, val, ftype, group, sens))
    gps = _exif_gps_to_text(exif.get("GPS", {}) or {})
    if gps:
        out.append(mlab_field("exif:GPS", "Ubicación GPS", gps, "gps", "Ubicación", True))
    return out


_TIFF_CATALOG = [
    ("tiff:Artist",           "Autor / Artista", 315, "Autoría",     True),
    ("tiff:Copyright",        "Copyright",       33432, "Autoría",   False),
    ("tiff:ImageDescription", "Descripción",     270, "Información", False),
    ("tiff:Software",         "Software",        305, "Software",    True),
    ("tiff:Make",             "Marca del equipo", 271, "Dispositivo", True),
    ("tiff:Model",            "Modelo del equipo", 272, "Dispositivo", True),
    ("tiff:DateTime",         "Fecha",           306, "Fechas",      True),
]


# Tags que describen la estructura de la imagen: jamás se tocan.
_TIFF_STRUCTURAL = {
    256, 257, 258, 259, 262, 263, 264, 265, 266, 273, 274, 277, 278, 279,
    280, 281, 282, 283, 284, 286, 287, 296, 317, 320, 322, 323, 324, 325,
    338, 339, 32997, 32998, 33421, 33422, 34665, 34675,
}


def _tiff_compression(img):
    comp = img.info.get("compression")
    return comp if comp else "raw"


def _tiff_is_lossy(path):
    try:
        from PIL import Image as _I
        with _I.open(path) as im:
            return str(_tiff_compression(im)).lower() in ("jpeg", "tiff_jpeg")
    except Exception:
        return False


def _tiff_text(val):
    """Pillow entrega los tags ASCII ya decodificados como Latin-1 (un '©' o una 'á'
    guardados en UTF-8 salían como 'Â©' / 'Ã¡'). Se recuperan los bytes originales
    y se decodifican bien."""
    if isinstance(val, str):
        try:
            return _mlab_dec(val.encode("latin-1"))
        except UnicodeEncodeError:
            pass
    return _mlab_dec(val)


def _tiff_read_fields(path):
    from PIL import Image as _I
    fields = []
    with _I.open(path) as im:
        tags = getattr(im, "tag_v2", {}) or {}
        for key, label, tag, group, sens in _TIFF_CATALOG:
            val = _tiff_text(tags.get(tag))
            if val:
                fields.append(mlab_field(key, label, val, "text", group, sens))
        if 34853 in tags:
            fields.append(mlab_field("tiff:GPS", "Ubicación GPS", "Presente (IFD GPS)",
                                     "readonly", "Ubicación", True))
    return fields


def _tiff_save(path, dst, new_tags=None, strip=False):
    """Reescritura sin pérdida: se conserva la compresión original y las páginas."""
    from PIL import Image as _I
    from PIL.TiffImagePlugin import ImageFileDirectory_v2
    with _I.open(path) as im:
        if str(_tiff_compression(im)).lower() in ("jpeg", "tiff_jpeg"):
            raise ValueError("TIFF con compresión JPEG interna: solo se permite analizar "
                             "(reescribirlo obligaría a recomprimir y perder calidad).")
        comp = _tiff_compression(im)
        frames = []
        try:
            while True:
                frames.append(im.copy())
                im.seek(im.tell() + 1)
        except EOFError:
            pass
        ifd = ImageFileDirectory_v2()
        src_tags = getattr(im, "tag_v2", {}) or {}
        for tag in list(src_tags.keys()):
            if tag in _TIFF_STRUCTURAL:
                continue
            if strip:
                continue
            if tag in [c[2] for c in _TIFF_CATALOG]:
                continue          # los del catálogo se reponen abajo
            if tag in (34853, 700, 33723, 37724):   # GPS, XMP, IPTC, Photoshop
                continue
            try:
                val = src_tags[tag]
                # Pillow entrega los tags ASCII decodificados como Latin-1: se devuelven
                # a sus bytes originales para no degradar los acentos de campos que no
                # se editaron (DocumentName, HostComputer...).
                if isinstance(val, str) and src_tags.tagtype.get(tag) == 2:   # 2 = ASCII
                    ifd.tagtype[tag] = 2       # evita que Pillow infiera BYTE en tags desconocidos
                    val = val.encode("latin-1")
                ifd[tag] = val
            except Exception:
                pass
        if not strip:
            for tag, val in (new_tags or {}).items():
                if val:
                    ifd[tag] = _mlab_ascii_tag_bytes(val)
    tmp = _mlab_tmp_for(dst)
    try:
        head = frames[0]
        kwargs = {"compression": comp, "tiffinfo": ifd}
        if len(frames) > 1:
            kwargs["save_all"] = True
            kwargs["append_images"] = frames[1:]
        head.save(tmp, format="TIFF", **kwargs)
        _mlab_commit(tmp, dst)
    except Exception:
        _mlab_discard(tmp)
        raise
    return True, None


def _tiff_write_fields(path, values):
    tagmap = {c[0]: c[2] for c in _TIFF_CATALOG}
    current = {}
    for f in _tiff_read_fields(path):
        if f["key"] in tagmap:
            current[tagmap[f["key"]]] = f["value"]
    for key, val in values.items():
        if key in tagmap:
            if val:
                current[tagmap[key]] = str(val)
            else:
                current.pop(tagmap[key], None)
    _tiff_save(path, path, new_tags=current)
    return path


_TIFF_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


_RAW_TAGS = {
    271: ("Marca del equipo", "Dispositivo", True),
    272: ("Modelo del equipo", "Dispositivo", True),
    305: ("Software", "Software", True),
    306: ("Fecha", "Fechas", True),
    315: ("Autor / Artista", "Autoría", True),
    33432: ("Copyright", "Autoría", False),
    36867: ("Fecha de captura", "Fechas", True),
    42033: ("Nº de serie", "Dispositivo", True),
    42036: ("Objetivo", "Dispositivo", False),
}


def _raw_read_fields(path):
    """Parser mínimo de IFD TIFF. Solo lectura, sin tocar el archivo."""
    fields = []
    try:
        with open(path, "rb") as fh:
            data = fh.read(4 * 1024 * 1024)
        if data[:2] == b"II":
            end = "<"
        elif data[:2] == b"MM":
            end = ">"
        else:
            return fields
        off = _mlab_struct.unpack(end + "I", data[4:8])[0]
        seen = set()
        pending = [off]
        found = {}
        while pending:
            pos = pending.pop(0)
            if pos in seen or pos <= 0 or pos + 2 > len(data):
                continue
            seen.add(pos)
            count = _mlab_struct.unpack(end + "H", data[pos:pos + 2])[0]
            if count > 512:
                continue
            for i in range(count):
                e = pos + 2 + i * 12
                if e + 12 > len(data):
                    break
                tag, ttype, cnt = _mlab_struct.unpack(end + "HHI", data[e:e + 8])
                raw = data[e + 8:e + 12]
                size = _TIFF_TYPE_SIZE.get(ttype, 0) * cnt
                if tag in (34665, 34853) and ttype == 4:
                    pending.append(_mlab_struct.unpack(end + "I", raw)[0])
                    if tag == 34853:
                        found["__gps__"] = True
                    continue
                if tag not in _RAW_TAGS or ttype != 2:
                    continue
                if size > 4:
                    voff = _mlab_struct.unpack(end + "I", raw)[0]
                    val = data[voff:voff + size]
                else:
                    val = raw[:size]
                txt = _mlab_dec(val)
                if txt and tag not in found:
                    found[tag] = txt
        for tag, txt in found.items():
            if tag == "__gps__":
                fields.append(mlab_field("raw:GPS", "Ubicación GPS", "Presente (IFD GPS)",
                                         "readonly", "Ubicación", True))
                continue
            label, group, sens = _RAW_TAGS[tag]
            fields.append(mlab_field(f"raw:{tag}", label, txt, "readonly", group, sens))
    except Exception:
        pass
    return fields


def _heif_read_fields(path):
    """Busca el bloque Exif dentro del contenedor ISOBMFF (HEIC/CR3)."""
    fields = []
    try:
        with open(path, "rb") as fh:
            data = fh.read(8 * 1024 * 1024)
        idx = data.find(b"Exif\x00\x00")
        if idx < 0:
            return fields
        blob = data[idx:idx + 262144]
        fields = _exif_read_from_bytes(blob[6:])
        for f in fields:
            f["type"] = "readonly"
    except Exception:
        pass
    return fields
