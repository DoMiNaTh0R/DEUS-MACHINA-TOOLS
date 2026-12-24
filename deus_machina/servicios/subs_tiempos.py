# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Pasar los tiempos de unos subtítulos a los de un video que ya no está completo: solo un tramo, o sin algunos trozos.
Lo usan las descargas y el módulo Videos. Un cue es [inicio, fin, texto], en segundos.
"""
import os
import re

SUBS_TIEMPO = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")


def subs_segundos(texto):
    """'00:01:02,500' -> 62.5. None si no hay un tiempo."""
    m = SUBS_TIEMPO.search(texto or "")
    if not m:
        return None
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int((ms or "0").ljust(3, "0")) / 1000


def subs_ts(segundos, sep):
    """62.5 -> '00:01:02,500' (sep: ',' en SRT, '.' en VTT)."""
    ms = int(round(max(segundos, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{sep}{ms:03}"


def recortar_cues(cues, desde, hasta=None):
    """[[inicio, fin, texto]] del video completo -> los del tramo, contando desde su principio. Lo de afuera se quita."""
    salida = []
    for inicio, fin, texto in cues:
        a, b = max(inicio, desde), fin if hasta is None else min(fin, hasta)
        if b > a and b - a >= min(0.1, fin - inicio):       # menos de una décima en la orilla: solo sería un parpadeo
            salida.append([a - desde, b - desde, texto])
    return salida


def quitar_cortes(cues, cortes):
    """
    [[inicio, fin, texto]] del video completo -> los del video sin esos [(inicio, fin)]: lo de después se adelanta lo
    que se quitó, y lo que se decía dentro de un corte desaparece.
    """
    def _sin_lo_cortado(s):
        return s - sum(min(max(s - a, 0.0), b - a) for a, b in cortes)

    salida = []
    for inicio, fin, texto in cues:
        a, b = _sin_lo_cortado(inicio), _sin_lo_cortado(fin)
        if b > a and b - a >= min(0.1, fin - inicio):
            salida.append([a, b, texto])
    return salida


def _ajustar_bloques(datos, ajustar, sep):
    """SRT o VTT pasado por ajustar(cues). Solo se tocan los tiempos: colores, estilos y posiciones quedan igual."""
    salida, dentro, quedaron = [], True, 0
    for bloque in re.split(r"\n\s*\n", datos):
        lineas = bloque.split("\n")
        i = next((n for n, l in enumerate(lineas) if "-->" in l), None)
        if i is not None:
            izq, der = lineas[i].split("-->", 1)
            inicio, fin = subs_segundos(izq), subs_segundos(der)
            cue = ajustar([[inicio, fin, ""]]) if inicio is not None and fin is not None else []
            dentro = bool(cue)
            if dentro:
                quedaron += 1
                resto = SUBS_TIEMPO.sub("", der, count=1).strip()
                lineas[i] = f"{subs_ts(cue[0][0], sep)} --> {subs_ts(cue[0][1], sep)}{' ' + resto if resto else ''}"
                # El tiempo de cada palabra (<00:01:02.500>) también era del video completo
                lineas[i + 1:] = [re.sub(r"<(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}>", "", l) for l in lineas[i + 1:]]
        if dentro and bloque.strip():       # un bloque sin tiempos (encabezado, o la segunda parte de un texto) sigue al anterior
            salida.append("\n".join(lineas))
    return "\n\n".join(salida) + "\n", quedaron


def _ajustar_ass(datos, ajustar):
    """ASS / SSA: 'Dialogue: capa,inicio,fin,…' uno por renglón. Los estilos y lo demás quedan igual."""
    salida, quedaron = [], 0
    for linea in datos.split("\n"):
        m = re.match(r"(Dialogue:[^,]*),([^,]*),([^,]*),(.*)$", linea)
        inicio, fin = (subs_segundos(m[2]), subs_segundos(m[3])) if m else (None, None)
        if inicio is not None and fin is not None:
            cue = ajustar([[inicio, fin, ""]])
            if not cue:
                continue
            quedaron += 1
            a, b = (subs_ts(round(t, 2), ".")[1:-1] for t in cue[0][:2])         # H:MM:SS.cc
            linea = f"{m[1]},{a},{b},{m[4]}"
        salida.append(linea)
    return "\n".join(salida), quedaron


def ajustar_archivo(ruta, ajustar):
    """Reescribe un .srt, .vtt, .ass o .ssa (en UTF-8) pasando sus tiempos por ajustar(cues). Cuántas frases quedaron."""
    ext = os.path.splitext(ruta)[1].lower()
    with open(ruta, "r", encoding="utf-8", errors="replace") as fh:
        datos = fh.read().lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    texto, quedaron = _ajustar_ass(datos, ajustar) if ext in (".ass", ".ssa") else _ajustar_bloques(datos, ajustar, "." if ext == ".vtt" else ",")
    with open(ruta, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(texto)
    return quedaron
