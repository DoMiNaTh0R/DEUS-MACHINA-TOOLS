# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Extensiones admitidas y nombres de salida que no pisan nada."""
import os


# --- LISTAS DE ADMISIÓN (EL CANDADO) ---
VALID_VIDEO_EXT = {'.mp4', '.mov', '.avi', '.mkv', '.wmv', '.flv', '.webm', '.m4v', '.mpeg', '.mpg', '.3gp', '.ts'}


# Formatos de imagen admitidos (arrastrar y selectores usan ESTA lista).
# Se retiraron .raw / .nef / .cr2: ni FFmpeg ni Pillow los revelan (en NEF solo
# sale la miniatura de 160x120; CR2 y .raw fallan por completo).
VALID_IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tiff', '.tif', '.gif', '.ico', '.psd', '.svg', '.heic', '.heif',
                   '.avif', '.jxl'}


VALID_PDF_EXT = {'.pdf'} # <--- NUEVO CANDADO
# Lo que «Word, Excel o PowerPoint a PDF» sabe convertir
EXT_OFFICE = {".doc", ".docx", ".rtf", ".odt", ".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".ppt", ".pptx", ".pps", ".ppsx", ".odp"}


VALID_AUDIO_EXT = {'.mp3', '.wav', '.aac', '.m4a', '.flac', '.ogg', '.wma', '.aiff', '.opus', '.ac3', '.ape', '.alac', '.pcm'}


def _filtro_imagenes(nombre="Imágenes"):
    """Filtro de diálogo con exactamente los formatos admitidos al arrastrar."""
    return [(nombre, " ".join("*" + e for e in sorted(VALID_IMAGE_EXT)))]


def _filtro_videos(nombre="Videos"):
    """Filtro de diálogo con exactamente los formatos de video admitidos al arrastrar."""
    return [(nombre, " ".join("*" + e for e in sorted(VALID_VIDEO_EXT)))]


def _plural_pag(n):
    """Plural correcto en los mensajes: '1 pág.' / '70 págs.'"""
    return f"{n} pág." if n == 1 else f"{n} págs."


def _ruta_unica(path):
    """
    Ruta de salida que nunca pisa un archivo existente (ni el de origen):
    'nombre.ext' -> 'nombre (1).ext', 'nombre (2).ext'...
    """
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 1
    while os.path.exists(f"{base} ({i}){ext}"):
        i += 1
    return f"{base} ({i}){ext}"


def _ruta_unica_reservando(path, reservadas, candado):
    """
    _ruta_unica para trabajos que corren A LA VEZ: además de lo que ya existe en
    disco, evita los nombres que otro hilo ya eligió y todavía no terminó de
    escribir (si no, dos 'foto.webp' se pisarían).
    """
    with candado:
        base, ext = os.path.splitext(path)
        candidata, i = path, 1
        while os.path.exists(candidata) or os.path.normcase(candidata) in reservadas:
            candidata = f"{base} ({i}){ext}"
            i += 1
        reservadas.add(os.path.normcase(candidata))
        return candidata
