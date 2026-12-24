# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Helpers centralizados de imagen: apertura, ICO, SVG y entrada para FFmpeg."""
import os
import re
import subprocess
import tempfile

from deus_machina.nucleo.carga import Image, ImageOps, candado_pdf, fitz
from deus_machina.nucleo.procesos import _startup_info_modulo


# Resoluciones estándar de un ICO, de mayor a menor.
ICO_STANDARD_SIZES = [256, 128, 64, 48, 32, 24, 16]


def _ico_pick_best_layer(img, target_px=None):
    """
    Selecciona la mejor capa disponible dentro de un ICO ya abierto con Pillow.

    Criterio (igual al de Iconizadora):
      1. preferir la menor resolución que sea >= target_px  (evita upscale)
      2. si ninguna llega, usar la mayor disponible
      3. si no se pide target_px, usar directamente la mayor

    Devuelve el mismo objeto `img` con la capa ya cargada.
    """
    try:
        if getattr(img, "format", None) != "ICO":
            return img
        sizes = list(img.info.get("sizes", []) or [])
        if not sizes:
            return img

        if target_px:
            validas = [s for s in sizes if s[0] >= target_px]
            best = min(validas, key=lambda s: s[0]) if validas else max(sizes, key=lambda s: s[0])
        else:
            best = max(sizes, key=lambda s: s[0])

        img.size = best
        img.load()
    except Exception:
        pass
    return img


def img_open_smart(path, target_px=None, exif=True):
    """
    Apertura única y coherente de imágenes para TODO el pipeline.

      · si es ICO  -> elige la mejor capa disponible para `target_px`
      · si no      -> abre normal
      · aplica orientación EXIF cuando corresponde
      · devuelve siempre RGBA

    NO redimensiona. El escalado es responsabilidad de quien llama.
    """
    img = Image.open(path)

    if getattr(img, "format", None) == "ICO":
        img = _ico_pick_best_layer(img, target_px)
    elif exif:
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass

    if img.mode in ("I;16", "I;16B", "I;16L", "I;16N", "I", "F"):
        img = _img_a_8bits(img)

    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return img


def _img_a_8bits(img):
    """
    Pillow RECORTA a 255 al convertir imágenes de 16/32 bits (un TIFF de 16 bits
    quedaba casi blanco). Aquí se reescalan de verdad a 8 bits en escala de grises.
    """
    try:
        import numpy as _np
        arr = _np.asarray(img)
        if img.mode == "F":
            lo, hi = float(arr.min()), float(arr.max())
            if hi <= 1.0 and lo >= 0.0:
                arr8 = arr * 255.0
            else:
                arr8 = (arr - lo) * (255.0 / (hi - lo)) if hi > lo else arr * 0
        elif img.mode.startswith("I;16") or int(arr.max()) > 255:
            arr8 = arr.astype(_np.float32) / 257.0
        else:
            arr8 = arr
        return Image.fromarray(_np.clip(_np.asarray(arr8, dtype=_np.float32) + 0.5, 0, 255).astype(_np.uint8), "L")
    except Exception:
        return img


def img_contain(pil, box, pad=True, bg=(0, 0, 0, 0)):
    """
    Ajusta `pil` dentro de `box` = (w, h) SIN deformar (comportamiento "contain").

      · calcula el mayor tamaño proporcional que cabe en la caja
      · redimensiona con LANCZOS **solo si hace falta** cambiar la resolución
      · si pad=True devuelve un canvas exacto del tamaño de la caja, centrado
        y relleno con `bg` (transparente por defecto)

    Ejemplo: 1920x1080 en caja 40x40  ->  40x22 centrado en canvas 40x40.
    """
    box_w, box_h = int(box[0]), int(box[1])
    if box_w <= 0 or box_h <= 0:
        return pil

    src_w, src_h = pil.size
    if src_w <= 0 or src_h <= 0:
        return pil

    escala = min(box_w / src_w, box_h / src_h)
    new_w = max(1, int(round(src_w * escala)))
    new_h = max(1, int(round(src_h * escala)))

    # Solo redimensionar si realmente cambia la resolución.
    if (new_w, new_h) != (src_w, src_h):
        pil = pil.resize((new_w, new_h), Image.Resampling.LANCZOS)

    if not pad:
        return pil

    if (new_w, new_h) == (box_w, box_h):
        return pil

    canvas = Image.new("RGBA", (box_w, box_h), bg)
    if pil.mode != "RGBA":
        pil = pil.convert("RGBA")
    canvas.paste(pil, ((box_w - new_w) // 2, (box_h - new_h) // 2), pil)
    return canvas


def img_square_canvas(pil, bg=(0, 0, 0, 0)):
    """
    Devuelve una versión cuadrada de `pil` a su resolución NATIVA, rellenando
    con transparencia. No escala: solo cuadra. Si ya es cuadrada la devuelve tal cual.
    """
    if pil.mode != "RGBA":
        pil = pil.convert("RGBA")
    w, h = pil.size
    if w == h:
        return pil
    lado = max(w, h)
    canvas = Image.new("RGBA", (lado, lado), bg)
    canvas.paste(pil, ((lado - w) // 2, (lado - h) // 2), pil)
    return canvas


def ico_build_frames(pil, sizes):
    """
    Genera los frames de un ICO a partir de una imagen origen.

      · cuadra UNA sola vez a resolución nativa (sin deformar)
      · genera CADA tamaño pedido directamente desde ese cuadrado nativo
        -> un único escalado por frame, nunca cascada original->base->subtamaño
      · LANCZOS en cada resize real

    Devuelve lista de imágenes RGBA ordenadas de mayor a menor.
    """
    base = img_square_canvas(pil)
    lado_nativo = base.size[0]

    frames = []
    for s in sorted({int(x) for x in sizes}, reverse=True):
        if s <= 0:
            continue
        if s == lado_nativo:
            frames.append(base.copy())
        else:
            frames.append(base.resize((s, s), Image.Resampling.LANCZOS))
    return frames


# ------------------------------------------------------------------------------
#   Formatos que Pillow no abre (los decodifica FFmpeg; los SVG, Qt)
# ------------------------------------------------------------------------------
_IMG_EXT_SOLO_FFMPEG = {".svg", ".heic", ".heif", ".jxl"}      # Pillow no trae JPEG XL: lo lee (y lo escribe) FFmpeg


# FFmpeg falla con PSD con transparencia y, en AVIF, no entrega el canal alfa; Pillow sí
_IMG_EXT_VIA_PILLOW = {".psd", ".ico", ".avif"}


_IMG_SALIDA_UN_CUADRO = {"jpg", "jpeg", "png", "tif", "tiff", "bmp", "jxl"}


# "Solo reducir 50%": formatos que FFmpeg no puede volver a escribir (AVIF pasa a WEBP, que también guarda transparencia)
_IMG_SIN_REESCRITURA = {".heic": "jpg", ".heif": "jpg", ".svg": "png", ".psd": "png", ".avif": "webp"}


# Opciones de FFmpeg para escribir JPEG XL: distancia 1.0 = "visualmente sin pérdida"
JXL_FFMPEG = ["-c:v", "libjxl", "-distance", "1.0", "-effort", "7"]


_SVG_LADO_POR_DEFECTO = 1024


def _img_flags_sin_ventana():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def _img_tmp_png():
    fd, ruta = tempfile.mkstemp(prefix="dmt_img_", suffix=".png")
    os.close(fd)
    return ruta


def _img_sobre_blanco(img):
    """Compone una imagen RGBA sobre blanco (destinos sin transparencia: JPG, OCR)."""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    fondo = Image.new("RGB", img.size, (255, 255, 255))
    fondo.paste(img, mask=img.getchannel("A"))
    return fondo


def _svg_medidas(path):
    """(ancho, alto, proporción) declarados en el SVG; None si no se pueden leer."""
    import xml.etree.ElementTree as _ET
    try:
        raiz = _ET.parse(path).getroot()
    except Exception:
        return None, None, None

    def _px(valor):
        m = re.match(r"^\s*([0-9]*\.?[0-9]+)\s*(px)?\s*$", valor or "")
        return float(m.group(1)) if m else None

    ancho, alto = _px(raiz.get("width")), _px(raiz.get("height"))
    proporcion = None
    vb = raiz.get("viewBox") or raiz.get("viewbox")
    if vb:
        partes = [p for p in re.split(r"[\s,]+", vb.strip()) if p]
        try:
            if len(partes) == 4 and float(partes[3]) > 0:
                proporcion = float(partes[2]) / float(partes[3])
        except ValueError:
            proporcion = None
    return ancho, alto, proporcion


def _svg_tamano(path, lado_min=None):
    """
    (ancho, alto) en píxeles a los que se dibuja un SVG. Con width/height en px se respeta su tamaño
    real; si no lo declara se usa 1024 px en el lado mayor. lado_min: que el lado mayor mida al menos eso.
    """
    ancho, alto, prop = _svg_medidas(path)
    if ancho and alto:
        w, h = ancho, alto
    elif prop and (ancho or alto):
        w, h = (ancho, ancho / prop) if ancho else (alto * prop, alto)
    elif prop:
        w, h = (_SVG_LADO_POR_DEFECTO, _SVG_LADO_POR_DEFECTO / prop) if prop >= 1 else (_SVG_LADO_POR_DEFECTO * prop, _SVG_LADO_POR_DEFECTO)
    else:
        w, h = _SVG_LADO_POR_DEFECTO, _SVG_LADO_POR_DEFECTO
    if lado_min and max(w, h) < lado_min:
        f = lado_min / max(w, h)
        w, h = w * f, h * f
    return max(1, int(round(w))), max(1, int(round(h)))


def _svg_a_png(path, destino, lado_min=None):
    """
    Dibuja un SVG en un PNG con transparencia. Lo hace Qt (el FFmpeg de la app no trae lector de SVG) y, si Qt no
    entiende el archivo, PyMuPDF. Se puede llamar desde los hilos de trabajo.
    """
    ancho, alto = _svg_tamano(path, lado_min)
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    dibujo = QSvgRenderer(path)
    if dibujo.isValid():
        dibujo.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        lienzo = QImage(ancho, alto, QImage.Format.Format_ARGB32_Premultiplied)
        if lienzo.isNull():
            raise RuntimeError(f"El SVG es demasiado grande para dibujarlo ({ancho}×{alto})")
        lienzo.fill(Qt.GlobalColor.transparent)
        pintor = QPainter(lienzo)
        pintor.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                              | QPainter.RenderHint.SmoothPixmapTransform)
        dibujo.render(pintor, QRectF(0, 0, ancho, alto))
        pintor.end()
        if lienzo.save(destino, "PNG"):
            return destino
    try:
        with candado_pdf, fitz.open(path) as doc:
            hoja = doc[0]
            escala = min(ancho / hoja.rect.width, alto / hoja.rect.height)
            hoja.get_pixmap(matrix=fitz.Matrix(escala, escala), alpha=True).save(destino)
        return destino
    except Exception as e:
        raise RuntimeError(f"No se pudo leer el SVG: {str(e)[:120]}") from e


def _img_decodificar_ffmpeg(path, destino=None, svg_lado=None):
    """Decodifica el primer cuadro de una imagen con FFmpeg a PNG RGBA (8 bits). Los SVG los dibuja _svg_a_png."""
    destino = destino or _img_tmp_png()
    if os.path.splitext(path)[1].lower() == ".svg":
        try:
            return _svg_a_png(path, destino, svg_lado)
        except Exception:
            _img_borrar_temporales([destino])
            raise
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-frames:v", "1", "-pix_fmt", "rgba", destino]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                       encoding="utf-8", errors="ignore", startupinfo=_startup_info_modulo(),
                       creationflags=_img_flags_sin_ventana())
    if r.returncode != 0 or not os.path.isfile(destino) or os.path.getsize(destino) == 0:
        try:
            os.remove(destino)
        except OSError:
            pass
        raise RuntimeError("FFmpeg no pudo leer la imagen: " + (r.stderr or "").strip()[:120])
    return destino


def img_open_any(path, target_px=None, exif=True, svg_lado=None):
    """
    Abre CUALQUIER imagen admitida y devuelve RGBA (primer cuadro):
      1) Pillow (ICO con la mejor capa, EXIF, 16 bits bien escalados, PSD)
      2) si Pillow no puede, FFmpeg la decodifica a un PNG temporal (HEIC, JXL...); un SVG lo dibuja Qt
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in _IMG_EXT_SOLO_FFMPEG:
        try:
            img = img_open_smart(path, target_px=target_px, exif=exif)
            img.load()
            return img
        except Exception:
            pass
    tmp = _img_decodificar_ffmpeg(path, svg_lado=svg_lado)
    try:
        with Image.open(tmp) as im:
            im.load()
            return im.convert("RGBA") if im.mode != "RGBA" else im.copy()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _img_pixfmt_con_alfa(path):
    """True si FFmpeg decodifica la imagen con canal alfa (o paleta con posible transparencia)."""
    if os.path.splitext(path)[1].lower() == ".svg":
        return True
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=pix_fmt", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=20, startupinfo=_startup_info_modulo(),
            creationflags=_img_flags_sin_ventana()).stdout.strip().lower()
    except Exception:
        return False
    return out.startswith(("rgba", "bgra", "argb", "abgr", "ya8", "ya16", "yuva", "gbrap",
                           "pal8", "ayuv", "vuya"))


def _img_es_animada(path):
    """True si la imagen de origen tiene varios cuadros (GIF / WebP / APNG animados)."""
    if os.path.splitext(path)[1].lower() not in (".gif", ".webp", ".png"):
        return False
    try:
        with Image.open(path) as im:
            return bool(getattr(im, "is_animated", False))
    except Exception:
        return False


def _img_opciones_webp(path_original):
    """
    Codificador WEBP: el de imagen fija (libwebp) salvo que el origen sea animado.
    FFmpeg usa por defecto libwebp_anim, que en algunos PNG/PSD con transparencia
    pierde el canal alfa (queda fondo negro).
    """
    return [] if _img_es_animada(path_original) else ["-c:v", "libwebp"]


def _img_entrada_ffmpeg(path, opaco=False, con_filtro=False):
    """
    Prepara la entrada de FFmpeg para convertir/comprimir una imagen.
    Devuelve (ruta_entrada, temporales_a_borrar).
      · PSD / ICO: Pillow arma la imagen (FFmpeg falla con PSD transparentes y
        así el ICO usa su capa más grande).
      · SVG: se rasteriza a su tamaño real (1024 px si no lo declara).
      · opaco=True (destino JPG): la transparencia se compone sobre BLANCO
        (antes quedaba negra).
      · con_filtro=True (se va a aplicar -vf): los HEIC de iPhone vienen en
        mosaico y FFmpeg no permite combinarlo con -vf, así que se arman antes.
    """
    ext = os.path.splitext(path)[1].lower()
    temporales = []
    if ext in _IMG_EXT_VIA_PILLOW or (con_filtro and ext in (".heic", ".heif")):
        img = img_open_any(path)
        if opaco:
            img = _img_sobre_blanco(img)
        tmp = _img_tmp_png()
        temporales.append(tmp)
        img.save(tmp, format="PNG", compress_level=1)
        return tmp, temporales

    if ext == ".svg" and not opaco:
        tmp = _img_decodificar_ffmpeg(path)
        return tmp, [tmp]
    if opaco and _img_pixfmt_con_alfa(path):
        tmp_rgba = _img_decodificar_ffmpeg(path)
        temporales.append(tmp_rgba)
        with Image.open(tmp_rgba) as im:
            im.load()
            rgba = im.convert("RGBA")
        a_min, a_max = rgba.getchannel("A").getextrema()
        if a_min < 255:
            tmp_rgb = _img_tmp_png()
            temporales.append(tmp_rgb)
            _img_sobre_blanco(rgba).save(tmp_rgb, format="PNG", compress_level=1)
            return tmp_rgb, temporales
        if ext == ".svg":
            return tmp_rgba, temporales
    return path, temporales


def guardar_animada(ruta, salida, al_cuadro=None):
    """
    Un GIF o WebP animado guardado como GIF o WebP (según la extensión de 'salida') con todos sus cuadros y sus
    tiempos. al_cuadro(imagen RGBA) -> imagen: lo que haya que hacerle a cada uno. Devuelve cuántos cuadros son.
    """
    with Image.open(ruta) as im:
        cuadros, tiempos = [], []
        for i in range(im.n_frames):
            im.seek(i)
            cuadro = im.convert("RGBA")
            cuadros.append(al_cuadro(cuadro) if al_cuadro else cuadro)
            tiempos.append(im.info.get("duration", 100))
        extra = {"disposal": 2} if salida.lower().endswith(".gif") else {"quality": 90, "method": 4}
        cuadros[0].save(salida, save_all=True, append_images=cuadros[1:], duration=tiempos, loop=im.info.get("loop", 0), **extra)
    return len(cuadros)


def tiene_transparencia(img):
    """True si la imagen RGBA tiene algún píxel que no sea del todo opaco."""
    return img.mode in ("RGBA", "LA") and img.getchannel("A").getextrema()[0] < 255


def guardar_imagen(img, ruta, calidad=95, exif=None, icc=None):
    """
    Guarda una imagen de Pillow en el formato que diga la extensión, con los ajustes de mejor calidad de
    cada uno: JPG 4:4:4, WEBP y AVIF con su método más cuidadoso, PNG y TIFF sin pérdida, JPEG XL con FFmpeg.
    Donde no cabe la transparencia (JPG, BMP) se compone sobre blanco. Devuelve la ruta.
    """
    ext = os.path.splitext(ruta)[1].lower().lstrip(".")
    if img.mode not in ("RGB", "RGBA", "L", "LA"):
        img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
    if img.mode in ("RGBA", "LA") and not tiene_transparencia(img):
        img = img.convert("RGB" if img.mode == "RGBA" else "L")       # un canal alfa vacío solo engorda el archivo
    extra = {}
    if icc:
        extra["icc_profile"] = icc
    if exif:
        extra["exif"] = exif
    if ext in ("jpg", "jpeg", "bmp"):
        if img.mode in ("RGBA", "LA"):
            img = _img_sobre_blanco(img)
        if ext == "bmp":
            img.save(ruta, format="BMP")
        else:
            img.save(ruta, format="JPEG", quality=calidad, subsampling=0 if calidad >= 90 else 2, optimize=True, **extra)
    elif ext == "png":
        img.save(ruta, format="PNG", compress_level=6, **extra)
    elif ext == "webp":
        img.save(ruta, format="WEBP", quality=calidad, method=6, **extra)
    elif ext == "avif":
        img.save(ruta, format="AVIF", quality=calidad, speed=5, **extra)
    elif ext in ("tif", "tiff"):
        img.save(ruta, format="TIFF", compression="tiff_lzw", **({"icc_profile": icc} if icc else {}))
    elif ext == "gif":
        img.save(ruta, format="GIF")
    elif ext == "jxl":
        tmp = _img_tmp_png()
        try:
            img.save(tmp, format="PNG", compress_level=1, **({"icc_profile": icc} if icc else {}))
            r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-frames:v", "1", *JXL_FFMPEG, ruta],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               errors="ignore", startupinfo=_startup_info_modulo(), creationflags=_img_flags_sin_ventana())
            if r.returncode != 0:
                raise RuntimeError("FFmpeg no pudo escribir el JPEG XL: " + (r.stderr or "").strip()[:120])
        finally:
            _img_borrar_temporales([tmp])
    else:
        raise ValueError(f"No se puede guardar como .{ext}")
    return ruta


def _img_borrar_temporales(rutas):
    for ruta in rutas or ():
        try:
            if ruta and os.path.isfile(ruta):
                os.remove(ruta)
        except OSError:
            pass
