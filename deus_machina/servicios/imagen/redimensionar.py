# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Redimensionar imágenes con la mejor calidad que se puede sin IA:
  · Lanczos, el filtro más nítido para reducir, calculado en LUZ LINEAL. Las imágenes guardan sus colores con
    una curva (sRGB): promediar esos números tal cual oscurece los detalles finos y los bordes de alto contraste.
    Aquí se quita la curva, se reescala y se vuelve a poner.
  · La transparencia se multiplica antes de reescalar: sin eso, los bordes recortados salen con un halo.
  · Se conservan el perfil de color y los datos de la foto (EXIF), ya con la orientación aplicada.
Para AMPLIAR sin que quede suave hace falta IA (Upscayl); aquí se amplía con Lanczos, sin inventar detalle.
"""
import os
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica, _ruta_unica_reservando
from deus_machina.nucleo.carga import Image, np
from deus_machina.servicios.imagen.base import (_img_es_animada, guardar_animada, guardar_imagen, img_open_any,
                                                tiene_transparencia)
from deus_machina.servicios.imagen.marca import aplicar as aplicar_marca
from deus_machina.servicios.lotes import Destino

MODOS = ["Lado mayor", "Porcentaje", "Ancho", "Alto", "Ancho × alto"]
AJUSTES = ["Ajustar dentro (sin deformar)", "Rellenar y recortar", "Estirar"]
MISMO_FORMATO = "El mismo"
FORMATOS_SALIDA = [MISMO_FORMATO, "jpg", "png", "webp", "avif", "jxl"]
# Tamaños de un clic para "Lado mayor"
TAMANOS_COMUNES = {"4K (3840)": 3840, "2K (2560)": 2560, "Full HD (1920)": 1920, "HD (1280)": 1280,
                   "Redes (1080)": 1080, "Web (800)": 800, "Miniatura (320)": 320}
# Formatos que no se pueden volver a escribir: en qué se guardan con "El mismo"
_SIN_ESCRITURA = {"heic": "jpg", "heif": "jpg", "svg": "png", "psd": "png", "ico": "png"}
_ESCRIBIBLES = {"jpg", "jpeg", "png", "webp", "avif", "jxl", "tif", "tiff", "bmp", "gif"}
MAX_LINEAL_MP = 40          # megapíxeles: por encima, la luz lineal pediría más de 1 GB de memoria por imagen
ORIENTACION_EXIF = 0x0112


@dataclass
class OpcionesRedimension:
    modo: str = MODOS[0]
    lado: int = 1920
    porcentaje: float = 50.0
    ancho: int = 1920
    alto: int = 1080
    ajuste: str = AJUSTES[0]
    no_ampliar: bool = True
    formato: str = MISMO_FORMATO
    destino: Destino = field(default_factory=Destino)
    marca: object = None                # OpcionesMarca (servicios/imagen/marca.py), opcional


def calcular(w, h, op):
    """
    A qué medidas queda una imagen de w × h: (ancho, alto, caja). 'caja' es el trozo del original que se usa
    (solo en "Rellenar y recortar": lo que sobra de un lado se recorta por igual). None si no hay nada que
    hacer: ya mide eso, o habría que ampliarla y está marcado "No ampliar".
    """
    if w <= 0 or h <= 0:
        return None
    caja = None
    if op.modo == "Ancho × alto":
        tw, th = max(1, int(op.ancho)), max(1, int(op.alto))
        if op.ajuste == AJUSTES[2]:                         # estirar: cada lado por su cuenta
            fx, fy = tw / w, th / h
            if op.no_ampliar and max(fx, fy) > 1:
                return None
            nw, nh = tw, th
        elif op.ajuste == AJUSTES[1]:                       # rellenar: cubre la caja y recorta lo que sobra
            f = max(tw / w, th / h)
            if op.no_ampliar and f > 1:
                return None
            cw, ch = tw / f, th / f                         # la parte del original que cabe en la caja
            caja = ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2)
            nw, nh = tw, th
        else:
            f = min(tw / w, th / h)
            nw, nh = max(1, round(w * f)), max(1, round(h * f))
    else:
        if op.modo == "Porcentaje":
            f = float(op.porcentaje) / 100.0
        elif op.modo == "Ancho":
            f = int(op.ancho) / w
        elif op.modo == "Alto":
            f = int(op.alto) / h
        else:
            f = int(op.lado) / max(w, h)
        if f <= 0:
            return None
        nw, nh = max(1, round(w * f)), max(1, round(h * f))
    if caja is None:
        if (nw, nh) == (w, h):
            return None
        if op.no_ampliar and (nw > w or nh > h):
            return None
    return nw, nh, caja


def _tabla_a_lineal():
    v = np.arange(256, dtype=np.float32) / 255.0
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4).astype(np.float32)


def _a_srgb(x):
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def _plano(arr, tam, caja):
    """Un canal (float32) reescalado con Lanczos."""
    return np.asarray(Image.fromarray(arr).resize(tam, Image.Resampling.LANCZOS, box=caja), dtype=np.float32)


def reescalar(img, tam, caja=None):
    """
    Imagen RGB o RGBA (8 bits) a 'tam' = (ancho, alto), en luz lineal y con la transparencia premultiplicada.
    Las imágenes enormes se reescalan con el Lanczos normal de Pillow (ya premultiplica), para no agotar la memoria.
    """
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    if img.width * img.height > MAX_LINEAL_MP * 1_000_000:
        return img.resize(tam, Image.Resampling.LANCZOS, box=caja)
    datos = np.asarray(img)
    lineal = _tabla_a_lineal()[datos[..., :3]]                  # (alto, ancho, 3) en luz lineal, 0..1
    alfa = None
    if img.mode == "RGBA":
        alfa = datos[..., 3].astype(np.float32) / 255.0
        lineal = lineal * alfa[..., None]
    canales = [_plano(np.ascontiguousarray(lineal[..., c]), tam, caja) for c in range(3)]
    del lineal
    if alfa is not None:
        alfa = np.clip(_plano(np.ascontiguousarray(alfa), tam, caja), 0.0, 1.0)
        divisor = np.where(alfa > 1e-6, alfa, 1.0)
        canales = [c / divisor for c in canales]
    salida = np.stack([np.rint(_a_srgb(c) * 255.0) for c in canales], axis=-1)
    if alfa is not None:
        salida = np.concatenate([salida, np.rint(alfa * 255.0)[..., None]], axis=-1)
    return Image.fromarray(salida.astype(np.uint8))


def _extension_salida(origen, formato):
    if formato != MISMO_FORMATO:
        return formato
    ext = os.path.splitext(origen)[1].lower().lstrip(".")
    ext = _SIN_ESCRITURA.get(ext, ext)
    return ext if ext in _ESCRIBIBLES else "png"


def _datos_del_original(ruta):
    """(EXIF sin la orientación, perfil de color, ¿es en escala de grises?) del archivo, si Pillow lo puede leer."""
    try:
        with Image.open(ruta) as im:
            exif = im.getexif()
            if ORIENTACION_EXIF in exif:
                del exif[ORIENTACION_EXIF]          # la imagen ya se guarda derecha: dejarla la giraría otra vez
            return (exif.tobytes() if len(exif) else None), im.info.get("icc_profile"), im.mode in ("L", "LA", "1", "I;16")
    except Exception:
        return None, None, False


def redimensionar(ruta, op, ctx):
    """Una imagen a las medidas pedidas. Devuelve (ok, mensaje)."""
    salida = ""
    if not os.path.exists(ruta):
        return False, "❌ ARCHIVO NO ENCONTRADO"
    try:
        if not ctx.cortar:
            ctx.estado("Redimensionando…", "yellow")
        ext = _extension_salida(ruta, op.formato)
        es_svg = ruta.lower().endswith(".svg")
        # Un SVG no tiene píxeles: se dibuja grande y de ahí se baja (o se dibuja ya al tamaño pedido)
        img = img_open_any(ruta, svg_lado=max(2048, int(op.lado), int(op.ancho), int(op.alto)) if es_svg else None)
        plan = calcular(img.width, img.height, op)
        if plan is None:
            return False, f"⏭ Ya mide {img.width}×{img.height}: no se amplía ni se cambia"
        nw, nh, caja = plan
        carpeta = op.destino.carpeta_para(ruta)
        ctx.salida(carpeta)
        base = os.path.splitext(os.path.basename(ruta))[0]
        salida = os.path.join(carpeta, f"{base}_{nw}x{nh}.{ext}")
        reservadas = ctx.extra.get("reservadas")
        salida = (_ruta_unica(salida) if reservadas is None
                  else _ruta_unica_reservando(salida, reservadas, ctx.extra["reservadas_lock"]))
        medidas = f"{img.width}×{img.height} → {nw}×{nh}"

        if ext in ("gif", "webp") and _img_es_animada(ruta):
            guardar_animada(ruta, salida, lambda c: c.resize((nw, nh), Image.Resampling.LANCZOS, box=caja))
            return True, f"{medidas} · animación completa"

        exif, icc, gris = _datos_del_original(ruta)
        if not tiene_transparencia(img):
            img = img.convert("RGB")
        resultado = reescalar(img, (nw, nh), caja)
        con_marca = op.marca is not None and op.marca.lista()
        if con_marca:                               # ya del tamaño final: la marca queda del tamaño pedido
            resultado = aplicar_marca(resultado, op.marca)
        if gris:
            resultado = resultado.convert("LA" if resultado.mode == "RGBA" else "L")
        guardar_imagen(resultado, salida, calidad=95, exif=exif if ext in ("jpg", "jpeg", "webp", "png", "avif") else None, icc=icc)
        if ctx.saltar:
            os.remove(salida)
            return False, "CANCELADO"
        return True, medidas + (" · ampliada" if nw > img.width or nh > img.height else "") + (" · con marca de agua" if con_marca else "")
    except Exception as e:
        try:
            if salida and os.path.exists(salida):
                os.remove(salida)
        except OSError:
            pass
        return False, str(e)[:160]
