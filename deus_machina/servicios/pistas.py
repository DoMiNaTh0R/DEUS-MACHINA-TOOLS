# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Archivos con varias pistas de audio o subtítulos: textos de las opciones y qué elección
se aplica a los demás archivos de un lote. La ventana que pregunta la pone la interfaz.
"""
from deus_machina.servicios.descargas.idiomas import _idioma_nombre

PISTAS_TEXTOS = {
    "transcribe": ("¿Qué pista transcribir?",
                   "Este archivo tiene {n} pistas de audio. Elige cuál transcribir."),
    "extract": ("¿Qué pistas extraer?",
                "Este video tiene {n} pistas de audio. Marca una o varias: se guarda "
                "un archivo por pista."),
}

_SUBS_CODEC_NOMBRE = {"subrip": "SRT", "srt": "SRT", "ass": "ASS", "ssa": "SSA", "mov_text": "texto",
                      "webvtt": "WebVTT", "text": "texto", "hdmv_pgs_subtitle": "PGS (imagen)",
                      "dvd_subtitle": "DVD (imagen)", "dvb_subtitle": "DVB (imagen)"}


def pista_texto(i, a):
    """'Pista 2 · Español · AAC 5.1 · Doblaje' para las ventanas de elección."""
    canales = {1: "mono", 2: "estéreo", 6: "5.1", 8: "7.1"}.get(
        a.get("canales"), f"{a.get('canales')} canales" if a.get("canales") else "")
    partes = [f"Pista {i + 1}", _idioma_nombre(a.get("idioma"))]
    tecnico = " ".join(x for x in ((a.get("codec") or "").upper(), canales) if x)
    if tecnico:
        partes.append(tecnico)
    if a.get("titulo"):
        partes.append(str(a["titulo"])[:40])
    if a.get("defecto"):
        partes.append("predeterminada")
    return " · ".join(partes)


def sub_texto(k, s):
    """'Subtítulo 2 · Español · SRT · forzado' para las ventanas de elección."""
    partes = [f"Subtítulo {k + 1}", _idioma_nombre(s.get("idioma"))]
    codec = _SUBS_CODEC_NOMBRE.get(s.get("codec"), str(s.get("codec") or "").upper())
    if codec:
        partes.append(codec)
    if s.get("forzado"):
        partes.append("forzado")
    if s.get("titulo"):
        partes.append(str(s["titulo"])[:40])
    if s.get("defecto"):
        partes.append("predeterminado")
    return " · ".join(partes)


def pistas_equivalentes(recuerdo, audios, multiple):
    """La elección recordada aplicada a otro archivo: por idioma si lo hay; si no, por número."""
    idiomas = [str(a.get("idioma") or "").lower() for a in audios]
    elegidas = []
    for i, idioma in recuerdo:
        idioma = str(idioma or "").lower()
        if idioma and idioma != "und" and idioma in idiomas:
            j = idiomas.index(idioma)
        elif i < len(audios):
            j = i
        else:
            continue
        if j not in elegidas:
            elegidas.append(j)
    elegidas = elegidas or [0]
    return elegidas if multiple else elegidas[:1]


def subs_equivalentes(recuerdo, subs, compat):
    """Los subtítulos recordados aplicados a otro archivo: por idioma si lo hay; si no, por número."""
    elegidos = []
    for k0, idioma in recuerdo:
        idioma = str(idioma or "").lower()
        j = None
        if idioma and idioma != "und":
            j = next((k for k in compat if k not in elegidos
                      and str(subs[k].get("idioma") or "").lower() == idioma), None)
        if j is None and k0 in compat and k0 not in elegidos:
            j = k0
        if j is not None:
            elegidos.append(j)
    return elegidos


def pistas_subs_para(ctx, ruta, audios, subs, compat, contexto, ext, principal):
    """
    (Hilo del lote) Convertir / Reducir tamaño: pistas de audio y subtítulos a conservar
    ({"audio": índices | None, "subs": índices}) o None si se omite el archivo. Con "usar la
    misma elección en los demás" no vuelve a preguntar en este lote: busca lo mismo por
    idioma (o por número).
    """
    reducir = contexto == "compress"
    memoria = getattr(ctx.lote, "pistas_audio", None)
    clave = f"video_{contexto}"
    if isinstance(memoria, dict) and clave in memoria:
        recuerdo = memoria[clave]
        if not audios:
            audio = None
        elif recuerdo.get("audio") is None:        # el primero no tenía audio que elegir
            audio = [principal] if reducir else list(range(len(audios)))
        else:
            audio = pistas_equivalentes(recuerdo["audio"], audios, True)
        if recuerdo.get("subs") is None:           # el primero no tenía subtítulos
            subs_el = [] if reducir else list(compat)
        else:
            subs_el = subs_equivalentes(recuerdo["subs"], subs, compat)
        return {"audio": audio, "subs": subs_el}
    eleccion, recordar = ctx.preguntar(ctx.extra["elegir_pistas_subs"], ruta, audios, subs, compat, contexto, ext, principal)
    if eleccion is None:
        return None
    if recordar and isinstance(memoria, dict):
        memoria[clave] = {
            "audio": (None if eleccion["audio"] is None
                      else [(i, audios[i].get("idioma")) for i in eleccion["audio"]]),
            "subs": [(k, subs[k].get("idioma")) for k in eleccion["subs"]] if compat else None}
    return eleccion


def pistas_para(ctx, ruta, audios, contexto, multiple):
    """
    (Hilo del lote) Qué pista(s) de audio usar de un archivo que tiene varias. Devuelve los
    índices (entre sus pistas de audio) o None si se omite el archivo. Con "usar la misma
    elección en los demás" no vuelve a preguntar en este lote.
    """
    memoria = getattr(ctx.lote, "pistas_audio", None)
    if memoria is None:
        memoria = {}
    if contexto in memoria:
        return pistas_equivalentes(memoria[contexto], audios, multiple)
    indices, recordar = ctx.preguntar(ctx.extra["elegir_pistas_audio"], ruta, audios, multiple, contexto)
    if indices and recordar and hasattr(ctx.lote, "pistas_audio"):
        memoria[contexto] = [(i, audios[i].get("idioma")) for i in indices]
    return indices
