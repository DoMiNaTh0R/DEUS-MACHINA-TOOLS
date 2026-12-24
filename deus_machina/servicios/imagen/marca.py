# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Marca de agua en imágenes: un texto (tu nombre, «© 2026») o un logo, en una esquina, al centro o repetido en
mosaico, con la transparencia que se elija. Se mide contra el tamaño de cada foto: en una de 4000 px y en una de
800 px queda igual de grande a la vista.
"""
import os
from dataclasses import dataclass

from deus_machina.nucleo.carga import Image

TIPOS = ["Texto", "Imagen"]
POSICIONES = ["Abajo a la derecha", "Abajo a la izquierda", "Arriba a la derecha", "Arriba a la izquierda", "Al centro",
              "En mosaico"]
TAMANOS = {"Pequeña": 0.18, "Mediana": 0.30, "Grande": 0.50}     # qué parte del ancho de la foto ocupa
COLORES = {"Blanco": (255, 255, 255), "Negro": (0, 0, 0), "Gris": (128, 128, 128)}
OPACIDADES = ["25 %", "40 %", "60 %", "80 %"]
_FUENTES = ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf")     # con acentos y ñ


@dataclass
class OpcionesMarca:
    activa: bool = False
    tipo: str = TIPOS[0]
    texto: str = ""
    imagen: str = ""
    posicion: str = POSICIONES[0]
    tamano: str = "Pequeña"
    color: str = "Blanco"
    opacidad: float = 0.6

    def lista(self):
        """¿Hay algo que poner? (encendida y con texto o con una imagen que existe)."""
        if not self.activa:
            return False
        if self.tipo == TIPOS[1]:
            return bool(self.imagen) and os.path.isfile(self.imagen)
        return bool(self.texto.strip())


def _fuente(tamano_px):
    from PIL import ImageFont
    carpeta = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for nombre in _FUENTES:
        try:
            return ImageFont.truetype(os.path.join(carpeta, nombre), tamano_px)
        except OSError:
            continue
    return ImageFont.load_default(tamano_px)


def _sello_texto(op, ancho_foto):
    """El texto como una imagen RGBA con su transparencia, del ancho que le toca, con un borde fino para leerse en cualquier fondo."""
    from PIL import ImageDraw
    texto = " ".join(op.texto.split())
    objetivo = max(40, int(ancho_foto * TAMANOS.get(op.tamano, 0.18)))
    fuente = _fuente(100)
    caja = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), texto, font=fuente)
    tam = max(8, int(100 * objetivo / max(1, caja[2] - caja[0])))
    fuente = _fuente(tam)
    borde = max(1, tam // 14)
    caja = ImageDraw.Draw(Image.new("L", (1, 1))).textbbox((0, 0), texto, font=fuente, stroke_width=borde)
    w, h = caja[2] - caja[0] + 2 * borde, caja[3] - caja[1] + 2 * borde
    sello = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    color = COLORES.get(op.color, (255, 255, 255))
    contraste = (0, 0, 0) if sum(color) > 380 else (255, 255, 255)
    alfa = int(255 * max(0.05, min(1.0, op.opacidad)))
    ImageDraw.Draw(sello).text((borde - caja[0], borde - caja[1]), texto, font=fuente, fill=(*color, alfa),
                               stroke_width=borde, stroke_fill=(*contraste, int(alfa * 0.6)))
    return sello


def _sello_imagen(op, ancho_foto):
    from deus_machina.servicios.imagen.base import img_open_any
    logo = img_open_any(op.imagen)
    w = max(16, int(ancho_foto * TAMANOS.get(op.tamano, 0.18)))
    h = max(1, round(logo.height * w / max(1, logo.width)))
    logo = logo.resize((w, h), Image.Resampling.LANCZOS)
    alfa = logo.getchannel("A").point(lambda v: int(v * max(0.05, min(1.0, op.opacidad))))
    logo.putalpha(alfa)
    return logo


def aplicar(img, op):
    """La imagen (cualquier modo) con la marca encima, en RGBA. Si no hay marca que poner, la devuelve tal cual."""
    if op is None or not op.lista():
        return img
    base = img.convert("RGBA") if img.mode != "RGBA" else img.copy()
    sello = _sello_imagen(op, base.width) if op.tipo == TIPOS[1] else _sello_texto(op, base.width)
    margen = max(8, int(min(base.size) * 0.03))
    if op.posicion == "En mosaico":
        # Repetida y en diagonal: es la que más cuesta quitar recortando
        girado = sello.rotate(30, expand=True, resample=Image.Resampling.BICUBIC)
        paso_x, paso_y = int(girado.width * 1.6), int(girado.height * 2.2)
        capa = Image.new("RGBA", base.size, (0, 0, 0, 0))
        for fila, y in enumerate(range(-girado.height // 2, base.height, max(1, paso_y))):
            inicio = -girado.width // 2 + (paso_x // 2 if fila % 2 else 0)
            for x in range(inicio, base.width, max(1, paso_x)):
                capa.paste(girado, (x, y), girado)          # no se enciman: pegar basta (y admite medio sello fuera)
        return Image.alpha_composite(base, capa)
    w, h = sello.size
    x = {"izquierda": margen, "derecha": base.width - w - margen}.get(op.posicion.split()[-1], (base.width - w) // 2)
    if op.posicion.startswith("Abajo"):
        y = base.height - h - margen
    elif op.posicion.startswith("Arriba"):
        y = margen
    else:
        y = (base.height - h) // 2
    capa = Image.new("RGBA", base.size, (0, 0, 0, 0))
    capa.paste(sello, (max(0, x), max(0, y)), sello)
    return Image.alpha_composite(base, capa)


def describir(op):
    return f"marca de agua ({'logo' if op.tipo == TIPOS[1] else 'texto'}, {op.posicion.lower()})"
