# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: PDF y documentos de Office (OOXML)."""
import xml.etree.ElementTree as _mlab_ET
import zipfile as _mlab_zipfile

from deus_machina.servicios.metadatos.base import _mlab_commit, _mlab_dec, _mlab_discard, _mlab_tmp_for, mlab_field


_PDF_CATALOG = [
    ("title",        "Título",              "Información", False),
    ("author",       "Autor",               "Autoría",     True),
    ("subject",      "Asunto",              "Información", False),
    ("keywords",     "Palabras clave",      "Información", False),
    ("creator",      "Creado con",          "Software",    True),
    ("producer",     "Productor",           "Software",    True),
    ("creationDate", "Fecha de creación",   "Fechas",      True),
    ("modDate",      "Fecha de modificación", "Fechas",    True),
]


def _mlab_fitz():
    import pymupdf as _f
    return _f


def _pdf_open(path):
    f = _mlab_fitz()
    doc = f.open(path)
    if doc.needs_pass:
        doc.close()
        raise ValueError("El PDF está protegido con contraseña.")
    return doc


def _pdf_read_fields(path):
    fields = []
    doc = _pdf_open(path)
    try:
        meta = doc.metadata or {}
        for key, label, group, sens in _PDF_CATALOG:
            val = _mlab_dec(meta.get(key))
            if val:
                ftype = "date" if key.endswith("Date") else "text"
                fields.append(mlab_field(f"pdf:{key}", label, val, ftype, group, sens))
        try:
            xml = doc.get_xml_metadata()
            if xml and xml.strip():
                fields.append(mlab_field("pdf:xmp", "Bloque XMP",
                                         f"{len(xml)} caracteres", "readonly",
                                         "Información", True))
        except Exception:
            pass
    finally:
        doc.close()
    return fields


def _pdf_write_fields(path, values):
    doc = _pdf_open(path)
    tmp = None
    try:
        meta = dict(doc.metadata or {})
        for key, val in values.items():
            if key.startswith("pdf:"):
                name = key.split(":", 1)[1]
                if name in [c[0] for c in _PDF_CATALOG]:
                    meta[name] = str(val or "")
        doc.set_metadata(meta)
        try:
            doc.save(path, incremental=True, encryption=0)   # PDF_ENCRYPT_KEEP
            doc.close()
            return path
        except Exception:
            pass
        tmp = _mlab_tmp_for(path)
        doc.save(tmp, garbage=1, deflate=True)
        doc.close()
        _mlab_commit(tmp, path)
        tmp = None
    finally:
        _mlab_discard(tmp)
    return path


def _pdf_sanitize(src, dst):
    doc = _pdf_open(src)
    tmp = _mlab_tmp_for(dst)
    try:
        doc.set_metadata({})
        try:
            doc.del_xml_metadata()
        except Exception:
            pass
        # Metadata XMP a nivel de página (poco común pero existe)
        try:
            for page in doc:
                xref = page.xref
                if xref:
                    doc.xref_set_key(xref, "Metadata", "null")
        except Exception:
            pass
        doc.save(tmp, garbage=4, clean=True, deflate=True)
        doc.close()
        _mlab_commit(tmp, dst)
        tmp = None
    finally:
        _mlab_discard(tmp)
    return True, None


_NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"


_NS_DC = "http://purl.org/dc/elements/1.1/"


_NS_DCTERMS = "http://purl.org/dc/terms/"


_NS_DCMITYPE = "http://purl.org/dc/dcmitype/"


_NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"


_NS_EXT = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"


_NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"


_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"


_OOXML_CATALOG = [
    ("title",          f"{{{_NS_DC}}}title",            "Título",              "Información", False),
    ("subject",        f"{{{_NS_DC}}}subject",          "Asunto",              "Información", False),
    ("creator",        f"{{{_NS_DC}}}creator",          "Autor",               "Autoría",     True),
    ("description",    f"{{{_NS_DC}}}description",      "Descripción",         "Información", False),
    ("keywords",       f"{{{_NS_CP}}}keywords",         "Palabras clave",      "Información", False),
    ("lastModifiedBy", f"{{{_NS_CP}}}lastModifiedBy",   "Última modificación por", "Autoría", True),
    ("category",       f"{{{_NS_CP}}}category",         "Categoría",           "Información", False),
    ("contentStatus",  f"{{{_NS_CP}}}contentStatus",    "Estado",              "Información", False),
    ("revision",       f"{{{_NS_CP}}}revision",         "Revisión",            "Información", False),
    ("created",        f"{{{_NS_DCTERMS}}}created",     "Fecha de creación",   "Fechas",      True),
    ("modified",       f"{{{_NS_DCTERMS}}}modified",    "Fecha de modificación", "Fechas",    True),
]


_OOXML_CORE = "docProps/core.xml"


_OOXML_APP = "docProps/app.xml"


_OOXML_CUSTOM = "docProps/custom.xml"


_OOXML_EMPTY_CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
    '<cp:coreProperties xmlns:cp="%s" xmlns:dc="%s" xmlns:dcterms="%s" '
    'xmlns:dcmitype="%s" xmlns:xsi="%s"/>' % (_NS_CP, _NS_DC, _NS_DCTERMS, _NS_DCMITYPE, _NS_XSI)
).encode("utf-8")


def _ooxml_register_ns():
    for pfx, uri in (("cp", _NS_CP), ("dc", _NS_DC), ("dcterms", _NS_DCTERMS),
                     ("dcmitype", _NS_DCMITYPE), ("xsi", _NS_XSI)):
        try:
            _mlab_ET.register_namespace(pfx, uri)
        except Exception:
            pass


def _ooxml_rewrite(src, dst, replace=None, drop=None):
    """Copia el ZIP entrada por entrada respetando orden y compresión."""
    replace = replace or {}
    drop = drop or set()
    tmp = _mlab_tmp_for(dst)
    try:
        with _mlab_zipfile.ZipFile(src, "r") as zin:
            bad = zin.testzip()
            if bad:
                raise ValueError(f"El documento tiene una entrada corrupta: {bad}")
            with _mlab_zipfile.ZipFile(tmp, "w", _mlab_zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    if item.filename in drop:
                        continue
                    data = replace.get(item.filename)
                    if data is None:
                        data = zin.read(item.filename)
                    info = _mlab_zipfile.ZipInfo(item.filename, date_time=item.date_time)
                    info.compress_type = item.compress_type
                    info.external_attr = item.external_attr
                    info.internal_attr = item.internal_attr
                    info.create_system = item.create_system
                    zout.writestr(info, data)
        _mlab_commit(tmp, dst)
        tmp = None
    finally:
        _mlab_discard(tmp)
    return True, None


def _ooxml_read_core(path):
    with _mlab_zipfile.ZipFile(path, "r") as z:
        if _OOXML_CORE not in z.namelist():
            return {}
        root = _mlab_ET.fromstring(z.read(_OOXML_CORE))
    out = {}
    for key, tag, _lbl, _grp, _sens in _OOXML_CATALOG:
        el = root.find(tag)
        if el is not None and (el.text or "").strip():
            out[key] = el.text.strip()
    return out


def _ooxml_read_fields(path):
    fields = []
    data = _ooxml_read_core(path)
    for key, tag, label, group, sens in _OOXML_CATALOG:
        if data.get(key):
            ftype = "date" if key in ("created", "modified") else "text"
            fields.append(mlab_field(f"ooxml:{key}", label, data[key], ftype, group, sens))
    try:
        with _mlab_zipfile.ZipFile(path, "r") as z:
            names = z.namelist()
            if _OOXML_APP in names:
                root = _mlab_ET.fromstring(z.read(_OOXML_APP))
                for tag, label, sens in (("Application", "Aplicación", True),
                                         ("Company", "Empresa", True),
                                         ("Manager", "Responsable", True),
                                         ("Template", "Plantilla", False)):
                    el = root.find(f"{{{_NS_EXT}}}{tag}")
                    if el is not None and (el.text or "").strip():
                        fields.append(mlab_field(f"app:{tag}", label, el.text.strip(),
                                                 "readonly", "Software", sens))
            if _OOXML_CUSTOM in names:
                fields.append(mlab_field("ooxml:custom", "Propiedades personalizadas",
                                         "Presentes", "readonly", "Información", True))
            thumbs = [n for n in names if n.startswith("docProps/thumbnail")]
            if thumbs:
                fields.append(mlab_field("ooxml:thumb", "Miniatura incrustada",
                                         "Presente", "readonly", "Información", True))
    except Exception:
        pass
    return fields


def _ooxml_write_fields(path, values):
    _ooxml_register_ns()
    with _mlab_zipfile.ZipFile(path, "r") as z:
        if _OOXML_CORE in z.namelist():
            root = _mlab_ET.fromstring(z.read(_OOXML_CORE))
        else:
            root = _mlab_ET.fromstring(_OOXML_EMPTY_CORE)
    tagmap = {f"ooxml:{c[0]}": c[1] for c in _OOXML_CATALOG}
    for key, val in values.items():
        tag = tagmap.get(key)
        if not tag:
            continue
        el = root.find(tag)
        val = str(val or "").strip()
        if val:
            if el is None:
                el = _mlab_ET.SubElement(root, tag)
                if tag.endswith("}created") or tag.endswith("}modified"):
                    el.set(f"{{{_NS_XSI}}}type", "dcterms:W3CDTF")
            el.text = val
        elif el is not None:
            root.remove(el)
    body = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' +
            _mlab_ET.tostring(root, encoding="utf-8"))
    _ooxml_rewrite(path, path, replace={_OOXML_CORE: body})
    return path


def _ooxml_blank_app(data):
    try:
        root = _mlab_ET.fromstring(data)
        for tag in ("Application", "AppVersion", "Company", "Manager",
                    "Template", "HyperlinkBase"):
            el = root.find(f"{{{_NS_EXT}}}{tag}")
            if el is not None:
                el.text = ""
        _mlab_ET.register_namespace("", _NS_EXT)
        return (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' +
                _mlab_ET.tostring(root, encoding="utf-8"))
    except Exception:
        return data


def _ooxml_drop_refs(data, targets, kind):
    """Quita Overrides de [Content_Types].xml o Relationships de .rels."""
    try:
        root = _mlab_ET.fromstring(data)
        if kind == "ct":
            _mlab_ET.register_namespace("", _NS_CT)
            for el in list(root):
                part = (el.get("PartName") or "").lstrip("/")
                if part in targets:
                    root.remove(el)
        else:
            _mlab_ET.register_namespace("", _NS_REL)
            for el in list(root):
                tgt = (el.get("Target") or "").lstrip("/")
                if tgt in targets or ("docProps/" + tgt) in targets:
                    root.remove(el)
        return (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n' +
                _mlab_ET.tostring(root, encoding="utf-8"))
    except Exception:
        return data


def _ooxml_sanitize(src, dst):
    """Vacía core.xml y app.xml, elimina custom.xml y la miniatura.
    Texto, tablas, fórmulas, hojas, diapositivas, imágenes, estilos, macros y
    comentarios se copian sin tocar."""
    with _mlab_zipfile.ZipFile(src, "r") as z:
        names = z.namelist()
        app_data = z.read(_OOXML_APP) if _OOXML_APP in names else None
        ct_data = z.read("[Content_Types].xml") if "[Content_Types].xml" in names else None
        rels_data = z.read("_rels/.rels") if "_rels/.rels" in names else None

    drop = set()
    if _OOXML_CUSTOM in names:
        drop.add(_OOXML_CUSTOM)
    for n in names:
        if n.startswith("docProps/thumbnail"):
            drop.add(n)

    replace = {_OOXML_CORE: _OOXML_EMPTY_CORE} if _OOXML_CORE in names else {}
    if app_data is not None:
        replace[_OOXML_APP] = _ooxml_blank_app(app_data)
    if drop:
        if ct_data is not None:
            replace["[Content_Types].xml"] = _ooxml_drop_refs(ct_data, drop, "ct")
        if rels_data is not None:
            replace["_rels/.rels"] = _ooxml_drop_refs(rels_data, drop, "rels")
    return _ooxml_rewrite(src, dst, replace=replace, drop=drop)
