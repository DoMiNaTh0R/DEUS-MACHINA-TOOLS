# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Tiempos como los escribe una persona ('1:20', '1:02:03.5', '90') y de vuelta."""


def leer_tiempo(texto):
    """
    Segundos de '1:20', '1:02:03.5', '90' o '1,5'. None si está vacío.
    ValueError (con un mensaje para mostrar) si no se entiende.
    """
    limpio = (texto or "").strip().replace(",", ".")
    if not limpio:
        return None
    partes = limpio.split(":")
    try:
        if len(partes) > 3:
            raise ValueError
        numeros = [float(p) for p in partes]
    except ValueError:
        raise ValueError(f"«{texto.strip()}» no es un tiempo. Escríbelo como minutos:segundos, por ejemplo 1:20") from None
    # Solo la primera parte puede pasar de 59 ("90:00" son noventa minutos)
    if any(n < 0 for n in numeros) or any(n >= 60 for n in numeros[1:]):
        raise ValueError(f"«{texto.strip()}» no es un tiempo válido: los minutos y segundos van de 0 a 59")
    segundos = 0.0
    for n in numeros:
        segundos = segundos * 60 + n
    return segundos


def formato_tiempo(segundos, decimas=False):
    """'1:20', '1:02:03' (o '1:20.5' con decimas=True)."""
    segundos = max(0.0, float(segundos or 0))
    entero = int(segundos) if decimas else int(round(segundos))
    h, m, s = entero // 3600, (entero % 3600) // 60, entero % 60
    cola = f"{s:02}"
    if decimas:
        fraccion = int(round((segundos - entero) * 10))
        if fraccion:
            cola += f".{min(9, fraccion)}"
    return f"{h}:{m:02}:{cola}" if h else f"{m}:{cola}"


def leer_tramo(desde, hasta):
    """
    (inicio, fin) en segundos a partir de dos textos; cada uno puede faltar (None).
    ValueError si alguno no se entiende o el fin no queda después del inicio.
    """
    inicio, fin = leer_tiempo(desde), leer_tiempo(hasta)
    if inicio is not None and inicio <= 0:
        inicio = None                       # desde 0:00 es "desde el principio"
    if fin is not None and fin <= (inicio or 0):
        raise ValueError("El final del recorte tiene que ir después del inicio")
    return inicio, fin


def ajustar_tramo(inicio, fin, duracion):
    """
    El tramo ya comparado con lo que dura el archivo: (inicio, fin, duración del tramo).
    Un fin más allá del final se ignora; un inicio más allá del final es un error.
    """
    inicio = inicio or None
    if duracion:
        if inicio is not None and inicio >= duracion:
            raise ValueError(f"El recorte empieza en {formato_tiempo(inicio)} y el archivo dura {formato_tiempo(duracion)}")
        if fin is not None and fin >= duracion:
            fin = None
    if inicio is None and fin is None:
        return None, None, duracion
    return inicio, fin, (fin if fin is not None else (duracion or 0)) - (inicio or 0)


def sello(segundos):
    """El tiempo como lo pide FFmpeg."""
    return f"{segundos:.3f}"
