# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Ventanas para elegir pistas de audio y subtítulos de un archivo (hilo de la interfaz)."""
import os

from deus_machina.servicios.pistas import PISTAS_TEXTOS, pista_texto, sub_texto
from deus_machina.ui.dialogos.listas import dialogo_listas
from deus_machina.ui.tema.tokens import MARCA


def elegir_pistas_audio(parent, color, ruta, audios, multiple, contexto):
    """Devuelve (índices elegidos o None si se omite el archivo, ¿usar lo mismo en los demás?)."""
    titulo, texto = PISTAS_TEXTOS[contexto]
    pre = next((i for i, a in enumerate(audios) if a.get("defecto")), 0)
    filas = [(pista_texto(i, a), i, (i == pre) if (contexto == "extract" or not multiple) else True)
             for i, a in enumerate(audios)]
    # Hay que quedarse con una como mínimo: en vez de "Ninguna", "Principal"
    rapidos = ([("Todas", lambda v: True)] if multiple else []) + [("Principal", lambda v: v == pre)]
    res, recordar = dialogo_listas(
        parent, titulo_ventana="Pistas de audio", titulo=titulo, subtitulo=os.path.basename(ruta),
        texto=texto.format(n=len(audios)),
        secciones=[{"filas": filas, "multiple": multiple, "minimo": 1, "rapidos": rapidos,
                    "aviso_minimo": "Marca al menos una pista."}],
        color=color, texto_cancelar="Omitir este archivo",
        texto_recordar="Usar la misma elección en los demás archivos de esta lista")
    return (res[0] if isinstance(res, list) else None), recordar


def elegir_pistas_subs_video(parent, color, ruta, audios, subs, compat, contexto, ext, principal):
    """
    Convertir / Reducir tamaño: qué pistas de audio y qué subtítulos conservar. audios: [] si no
    hay audio que elegir; subs: todos los subtítulos del archivo; compat: los que caben en el
    formato de salida. Devuelve ({"audio": índices | None, "subs": índices}, ¿recordar?) o
    (None, False) si se omite el archivo.
    """
    reducir = contexto == "compress"
    secciones = []
    if audios:
        secciones.append({
            "titulo": f"Pistas de audio ({len(audios)})",
            "filas": [(pista_texto(i, a), i, (i == principal) if reducir else True) for i, a in enumerate(audios)],
            "multiple": True, "minimo": 1, "aviso_minimo": "Marca al menos una pista de audio.",
            # hay que quedarse con una como mínimo: en vez de "Ninguna", "Principal"
            "rapidos": [("Todas", lambda v: True), ("Principal", lambda v: v == principal)]})
    if compat:
        fuera = len(subs) - len(compat)
        secciones.append({
            "titulo": f"Subtítulos ({len(compat)})",
            "filas": [(sub_texto(k, subs[k]), k, not reducir) for k in compat],
            "multiple": True, "minimo": 0,
            "rapidos": [("Todos", lambda v: True), ("Ninguno", lambda v: False)],
            "nota": (f"{fuera} subtítulo{'s' if fuera > 1 else ''} de imagen (PGS/DVD) no "
                     f"cabe{'n' if fuera > 1 else ''} en .{ext}: solo en MKV.") if fuera else None})
    if reducir:
        texto = ("Para que pese menos, de entrada queda solo el audio principal y sin subtítulos. "
                 "Marca lo que quieras conservar.")
    else:
        texto = "Marca las pistas de audio y los subtítulos que quieres en el video convertido."
    if subs and not compat:
        texto += f" El formato .{ext} no guarda subtítulos."
    elif compat and ext in ("mp4", "mov"):
        texto += " Los subtítulos quedan como pistas que se activan en el reproductor."
    res, recordar = dialogo_listas(
        parent, titulo_ventana="Pistas y subtítulos", titulo="¿Qué quieres conservar?",
        subtitulo=os.path.basename(ruta), texto=texto, secciones=secciones,
        color=MARCA if reducir else color, texto_cancelar="Omitir este archivo",
        texto_recordar="Usar la misma elección en los demás archivos de esta lista")
    if not isinstance(res, list):
        return None, False
    return {"audio": res[0] if audios else None, "subs": res[-1] if compat else []}, recordar
