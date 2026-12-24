# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Colores de la app: los temas oscuros y claros, y la identidad de color de cada módulo."""
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtGui import QColor

FUENTE_MARCA = "JetBrains Mono"
MARCA = "#2cc985"               # verde de la marca (splash, Acerca de, "listo")
MARCA_RELLENO = "#1c7a55"
AMARILLO = "#e5b94a"            # cronómetro en marcha
ROJO = "#c92c2c"                # acciones de cortar
ROJO_TEXTO = "#ff8f8f"
NARANJA = "#f39c12"
GRIS_ICONO = "#b7bbc9"          # iconos neutros (en los temas claros se oscurecen solos: ver legible)
TEMA_DEFECTO = "Cyberpunk City"

TEMAS_OSCUROS = {
    "Cyberpunk City": "#1a1a2e",
    "Black Iron": "#141618",
    "Obsidian Shard": "#26262b",
    "Nebula Space": "#081332",
    "Forest Mist": "#0b2015",
    "Neon Rain": "#170b33",
    "Void Echo": "#0c1317",
    "Deep Ember": "#1c0b0e",
    "Abyssal Tide": "#07262d",
    "Mocha Forge": "#221912",
    "Storm Slate": "#1c2633",
    "Velvet Dusk": "#27152b",
}
TEMAS_CLAROS = {
    "Marble Dawn": "#f5ecda",
    "Arctic Frost": "#dde9f8",
    "Sakura Mist": "#f9e1e8",
    "Sage Paper": "#dfebd6",
    "Lavender Haze": "#ddd6f5",
    "Peach Ember": "#fbd9c5",
    "Lagoon Breeze": "#c2e6e2",
}
TEMAS = {**TEMAS_OSCUROS, **TEMAS_CLAROS}


@dataclass(frozen=True)
class Modulo:
    clave: str
    corto: str              # en la barra lateral
    titulo: str             # título de su página (el de siempre)
    relleno: str            # botones, selección
    brillante: str          # texto e iconos
    icono: str
    descripcion: str


MODULOS = {m.clave: m for m in (
    Modulo("video", "Videos", "Convertidor de Videos", "#1f6aa5", "#62b0f0", "film",
           "Convierte, reduce o extrae audio con NVENC"),
    Modulo("audio", "Audio", "Convertidor de Audio", "#0d7f2c", "#46d97f", "music",
           "MP3, FLAC, WAV, OPUS, M4A y más"),
    Modulo("imagen", "Imágenes", "Convertidor de Imágenes", "#a55a22", "#ec9c5e", "image",
           "Formatos, compresión, ICO y quitar fondo"),
    Modulo("renombrar", "Renombrador", "Renombrador Masivo", "#5d3491", "#a58bf5", "rename",
           "Lotes con vista previa y deshacer"),
    Modulo("pdf", "PDF", "Herramientas PDF", "#25978d", "#4fd6c8", "pdf",
           "Unir, dividir, convertir, comprimir y reparar"),
    Modulo("ocr", "Extractor de texto", "Extractor de Texto", "#d85803", "#f7a254", "ocr",
           "OCR de PDF e imágenes con IA"),
    Modulo("transcripcion", "Transcripción", "Transcribir Audio a Texto", "#8e44ad", "#c88cf0", "wave",
           "Whisper, subtítulos, letras y en vivo"),
    Modulo("metadatos", "Metadatos", "Editor de Metadatos", "#565b66", "#b4bac6", "tag",
           "Lee, edita y limpia sin recomprimir"),
    Modulo("descargas", "Descargas", "YouTube Downloader", "#cc0000", "#ff6b6b", "download",
           "YouTube, Spotify, TikTok, X y más"),
)}

# El orden de los grupos de la barra lateral. La cuadrícula de Inicio y los atajos Ctrl+1…9 siguen este mismo orden.
GRUPOS_LATERAL = (("CONVERTIR", ("video", "audio", "imagen")),
                  ("DOCUMENTOS", ("pdf", "ocr", "renombrar", "metadatos")),
                  ("IA Y WEB", ("transcripcion", "descargas")))
ORDEN_MENU = tuple(k for _titulo, claves in GRUPOS_LATERAL for k in claves)


def mezcla(a, b, t):
    """Mezcla de dos colores '#rrggbb' (t=0 -> a, t=1 -> b)."""
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * t),
                  round(ca.green() + (cb.green() - ca.green()) * t),
                  round(ca.blue() + (cb.blue() - ca.blue()) * t)).name()


def alfa(color, a):
    q = QColor(color)
    return f"rgba({q.red()},{q.green()},{q.blue()},{a})"


def _luminancia(color):
    def _canal(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    q = QColor(color)
    return 0.2126 * _canal(q.red()) + 0.7152 * _canal(q.green()) + 0.0722 * _canal(q.blue())


def contraste(a, b):
    """Contraste WCAG entre dos colores (de 1 a 21; el texto normal pide 4.5)."""
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@lru_cache(maxsize=2048)
def oscurecer_hasta(color, fondo, minimo=4.5):
    """El mismo tono, lo menos oscurecido posible para leerse sobre ese fondo."""
    if not QColor(color).isValid():
        return color
    original = QColor(color).name()
    for i in range(21):
        candidato = mezcla(original, "#000000", i * 0.05)
        if contraste(candidato, fondo) >= minimo:
            return candidato
    return "#000000"


def para_blanco(color):
    """El color de un módulo, donde el texto blanco siempre se lee."""
    return oscurecer_hasta(color, "#ffffff", 4.6)


@dataclass(frozen=True)
class Tokens:
    claro: bool
    fondo: str
    lateral: str
    sup1: str       # tarjetas
    sup2: str       # controles
    sup3: str       # controles al pasar el cursor, pistas de las barras
    borde: str
    borde2: str
    txt: str
    txt2: str
    txt3: str
    campo: str      # donde se escribe
    pozo: str       # el área hundida donde van las listas
    pista: str      # el fondo de los botones segmentados


def es_claro(base):
    return _luminancia(base) > 0.5


def tokens(base):
    """Las superficies salen del color del tema: así el tema tiñe toda la interfaz."""
    blanco, negro = "#ffffff", "#000000"
    if es_claro(base):
        return Tokens(claro=True, fondo=base,
                      lateral=mezcla(base, negro, 0.055),
                      sup1=mezcla(base, blanco, 0.6),
                      sup2=mezcla(base, blanco, 0.8),
                      sup3=mezcla(base, negro, 0.08),
                      borde=mezcla(base, negro, 0.13),
                      borde2=mezcla(base, negro, 0.25),
                      txt=mezcla(base, negro, 0.88),
                      txt2=mezcla(base, negro, 0.69),
                      txt3=mezcla(base, negro, 0.59),
                      campo=mezcla(base, blanco, 0.88),
                      pozo=mezcla(base, negro, 0.03),
                      pista=mezcla(base, negro, 0.08))
    sup2 = mezcla(base, blanco, 0.085)
    return Tokens(claro=False, fondo=base,
                  lateral=mezcla(base, negro, 0.22),
                  sup1=mezcla(base, blanco, 0.045),
                  sup2=sup2,
                  sup3=mezcla(base, blanco, 0.13),
                  borde=mezcla(base, blanco, 0.12),
                  borde2=mezcla(base, blanco, 0.22),
                  txt="#eceef5",
                  txt2=mezcla(base, blanco, 0.66),
                  txt3=mezcla(base, blanco, 0.5),
                  campo=mezcla(base, negro, 0.18),
                  pozo=mezcla(base, negro, 0.12),
                  pista=sup2)
