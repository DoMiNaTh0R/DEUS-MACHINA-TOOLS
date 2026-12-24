# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Miniaturas para las listas de archivos: una imagen o la primera página de un PDF, en pequeño (PNG en bytes)."""
import io
import os

EXT_IMAGEN = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".gif", ".tif", ".tiff"}


def miniatura(ruta, lado=96):
    """
    PNG de como mucho lado×lado píxeles, o None si no se puede (otro tipo de archivo, un PDF con contraseña o
    dañado...). Corre en un hilo de fondo: no toca Qt.
    """
    ext = os.path.splitext(ruta)[1].lower()
    try:
        if ext in EXT_IMAGEN:
            return _de_imagen(ruta, lado)
        if ext == ".pdf":
            return _de_pdf(ruta, lado)
    except Exception as e:
        print(f"[Miniatura] {os.path.basename(ruta)}: {str(e)[:120]}")
    return None


def _de_imagen(ruta, lado):
    from PIL import Image, ImageOps
    with Image.open(ruta) as im:
        im.draft("RGB", (lado * 2, lado * 2))       # JPG grande: se decodifica ya reducido (mucho más rápido)
        im = ImageOps.exif_transpose(im)
        im.thumbnail((lado, lado))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.mode or "transparency" in im.info else "RGB")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()


def _de_pdf(ruta, lado):
    from deus_machina.nucleo.carga import candado_pdf, fitz
    with candado_pdf:
        with fitz.open(ruta) as doc:
            if doc.needs_pass or doc.page_count == 0:
                return None
            pagina = doc[0]
            escala = lado / max(1.0, pagina.rect.width, pagina.rect.height)
            return pagina.get_pixmap(matrix=fitz.Matrix(escala, escala), alpha=False).tobytes("png")
