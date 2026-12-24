# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Orden de lectura de los trozos de una hoja (renglones de OCR, párrafos de un PDF). Es el orden que sigue
la selección al arrastrar el ratón en un visor de PDF: si dos zonas se intercalan, la selección brinca.

Algoritmo de Breuel (el de OCRopus): un trozo va antes que otro si
  1. se solapan a lo ancho y está más arriba (en el mismo renglón, el de la izquierda), o
  2. está a su izquierda y ningún otro trozo los separa: uno que pase a lo ancho por encima de los dos,
     a una altura entre ellos (un título que cruza las dos columnas).
Así cada columna, recuadro o logotipo se lee completo antes de pasar al de al lado.

Con renglones de OCR (filas=True) antes se buscan las tablas: dos columnas de renglones cortos que van
fila con fila ("Folio trámite:" | "419773"). Una tabla se lee por filas, de izquierda a derecha.
"""
from deus_machina.nucleo.carga import np

SOLAPE = 0.25           # parte del más angosto que deben compartir a lo ancho para estar uno encima del otro
MISMA_FILA = 0.5        # parte del más bajo que deben compartir a lo alto para estar en el mismo renglón
ALTURAS = 1.6           # dos renglones de un mismo párrafo o tabla no difieren más que esto en alto
SALTO = 1.0             # entre dos renglones seguidos de un párrafo hay como mucho un renglón de espacio
EMPAREJADOS = 0.7       # en una tabla, esta parte de los renglones de cada columna tiene pareja en la otra
CORTO = 15              # celdas de tabla: renglones de menos de 15 veces su alto (la prosa es más ancha)
CERCA = 12              # y las columnas de una tabla no están a más de 12 altos de distancia


# ------------------------------------------------------------------------------
#   Columnas de renglones y tablas
# ------------------------------------------------------------------------------
def _cadenas(c):
    """
    Renglones seguidos de un mismo párrafo o columna: cada uno con el único renglón que tiene justo debajo,
    si ese también lo tiene a él como único de arriba. Un título que cruza dos columnas no se encadena
    con ninguna (tiene dos debajo). Devuelve el número de cadena de cada renglón.
    """
    n = len(c)
    x0, y0, x1, y1 = c[:, 0], c[:, 1], c[:, 2], c[:, 3]
    w, h = np.maximum(x1 - x0, 1e-6), np.maximum(y1 - y0, 1e-6)
    solape = np.minimum(x1[:, None], x1[None, :]) - np.maximum(x0[:, None], x0[None, :])
    se_solapan = solape > SOLAPE * np.minimum(w[:, None], w[None, :])
    hueco = y0[None, :] - y1[:, None]                       # de i (arriba) a j (abajo)
    hmin = np.minimum(h[:, None], h[None, :])
    parecidos = np.maximum(h[:, None], h[None, :]) <= ALTURAS * hmin
    debajo = se_solapan & parecidos & (y0[None, :] > y0[:, None] + 0.5 * h[:, None]) & (hueco <= SALTO * hmin)
    np.fill_diagonal(debajo, False)

    def _unico(fila, distancias, alto):
        idx = np.nonzero(fila)[0]
        if not len(idx):
            return -1
        cerca = idx[distancias[idx] <= distancias[idx].min() + 0.5 * alto]
        return int(cerca[0]) if len(cerca) == 1 else -1

    abajo = [_unico(debajo[i], hueco[i], h[i]) for i in range(n)]
    arriba = [_unico(debajo[:, j], hueco[:, j], h[j]) for j in range(n)]
    cadena = list(range(n))
    # Los enlaces van de arriba abajo: recorriendo por altura, el de arriba ya tiene su cadena definitiva
    for i in sorted(range(n), key=lambda k: y0[k]):
        j = abajo[i]
        if j >= 0 and arriba[j] == i:
            cadena[j] = cadena[i]
    return cadena


def _tablas(c, cadena):
    """
    Cadenas que van fila con fila y son de renglones cortos y cercanos: columnas de una misma tabla.
    Devuelve el número de tabla de cada renglón (o -1 si no está en ninguna).
    """
    grupos = {}
    for i, k in enumerate(cadena):
        grupos.setdefault(k, []).append(i)
    columnas = [g for g in grupos.values() if len(g) >= 2]
    if len(columnas) < 2:
        return [-1] * len(c)
    x0, y0, x1, y1 = c[:, 0], c[:, 1], c[:, 2], c[:, 3]
    h = np.maximum(y1 - y0, 1e-6)

    def _corta(g):
        return float(np.median((x1[g] - x0[g]) / h[g])) <= CORTO

    def _pareja(i, otra):
        """El renglón de 'otra' en el mismo renglón que i, o -1."""
        solape = np.minimum(y1[otra], y1[i]) - np.maximum(y0[otra], y0[i])
        ok = (solape >= MISMA_FILA * np.minimum(h[otra], h[i])) & (np.maximum(h[otra], h[i]) <= ALTURAS * np.minimum(h[otra], h[i]))
        idx = np.nonzero(ok)[0]
        return int(otra[idx[0]]) if len(idx) else -1

    padre = list(range(len(columnas)))

    def _raiz(k):
        while padre[k] != k:
            padre[k] = padre[padre[k]]
            k = padre[k]
        return k

    for a in range(len(columnas)):
        A = np.array(columnas[a])
        if not _corta(A):
            continue
        for b in range(a + 1, len(columnas)):
            B = np.array(columnas[b])
            if not _corta(B):
                continue
            izquierda, derecha = (A, B) if np.median(x0[A]) < np.median(x0[B]) else (B, A)
            parejas = [(i, _pareja(i, derecha)) for i in izquierda]
            parejas = [(i, j) for i, j in parejas if j >= 0]
            if len(parejas) < EMPAREJADOS * len(izquierda):
                continue
            vueltas = sum(1 for j in derecha if _pareja(j, izquierda) >= 0)
            if vueltas < EMPAREJADOS * len(derecha):
                continue
            huecos = [x0[j] - x1[i] for i, j in parejas]
            altos = [h[i] for i, _j in parejas]
            if np.median(huecos) < -0.5 * np.median(altos) or np.median(huecos) > CERCA * np.median(altos):
                continue
            padre[_raiz(a)] = _raiz(b)

    tabla = [-1] * len(c)
    tamanos = {}
    for k in range(len(columnas)):
        tamanos[_raiz(k)] = tamanos.get(_raiz(k), 0) + 1
    for k, g in enumerate(columnas):
        if tamanos[_raiz(k)] >= 2:
            for i in g:
                tabla[i] = _raiz(k)
    return tabla


def _filas_de_tabla(c, miembros):
    """Los renglones de una tabla agrupados en filas (de arriba abajo), cada fila de izquierda a derecha."""
    x0, y0, y1 = c[:, 0], c[:, 1], c[:, 3]
    filas = []
    for i in sorted(miembros, key=lambda k: (y0[k] + y1[k]) / 2):
        if filas:
            ultima = filas[-1]
            arriba, abajo = min(y0[k] for k in ultima), max(y1[k] for k in ultima)
            alto = min(abajo - arriba, y1[i] - y0[i])
            if min(abajo, y1[i]) - max(arriba, y0[i]) >= MISMA_FILA * alto:
                ultima.append(i)
                continue
        filas.append([i])
    return [sorted(f, key=lambda k: x0[k]) for f in filas]


# ------------------------------------------------------------------------------
#   Breuel: orden parcial y orden total
# ------------------------------------------------------------------------------
def _orden_parcial(c):
    """antes[i, j] = el trozo i va antes que el j (reglas 1 y 2 de Breuel)."""
    n = len(c)
    x0, y0, x1, y1 = c[:, 0], c[:, 1], c[:, 2], c[:, 3]
    w, h = np.maximum(x1 - x0, 1e-6), np.maximum(y1 - y0, 1e-6)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    solape = np.minimum(x1[:, None], x1[None, :]) - np.maximum(x0[:, None], x0[None, :])
    se_solapan = solape > SOLAPE * np.minimum(w[:, None], w[None, :])
    alto_comun = np.minimum(y1[:, None], y1[None, :]) - np.maximum(y0[:, None], y0[None, :])
    misma_fila = alto_comun >= MISMA_FILA * np.minimum(h[:, None], h[None, :])
    arriba = np.where(misma_fila, cx[:, None] < cx[None, :], cy[:, None] < cy[None, :])
    antes = se_solapan & arriba
    izquierda = ~se_solapan & (cx[:, None] < cx[None, :])
    np.fill_diagonal(izquierda, False)
    for a in range(n):
        bs = np.nonzero(izquierda[a])[0]
        if not len(bs):
            continue
        desde, hasta = np.minimum(y0[a], y0[bs]), np.maximum(y1[a], y1[bs])
        entre = (y1[:, None] > desde[None, :]) & (y0[:, None] < hasta[None, :])      # (w, b)
        separa = entre & se_solapan[:, a][:, None] & se_solapan[:, bs]
        separa[a, :] = False
        separa[bs, np.arange(len(bs))] = False
        antes[a, bs] = ~separa.any(axis=0)
    return antes


def _orden_total(antes, inicial):
    """Un orden que respeta 'antes' (recorrido en profundidad, como OCRopus); los empates, por 'inicial'."""
    rango = {k: r for r, k in enumerate(inicial)}
    previos = [sorted(np.nonzero(antes[:, k])[0].tolist(), key=lambda p: rango[p]) for k in range(len(antes))]
    visto = [False] * len(antes)
    salida = []
    for k in inicial:
        if visto[k]:
            continue
        visto[k] = True
        pila = [(k, iter(previos[k]))]
        while pila:
            nodo, pendientes = pila[-1]
            for p in pendientes:
                if not visto[p]:
                    visto[p] = True
                    pila.append((p, iter(previos[p])))
                    break
            else:
                pila.pop()
                salida.append(nodo)
    return salida


def ordenar_cajas(cajas, filas=False):
    """
    cajas: [(x0, y0, x1, y1, lo que sea)] con y hacia abajo. Devuelve las mismas en orden de lectura.
    filas=True: son renglones de OCR, y las tablas se leen por filas.
    """
    cajas = list(cajas)
    if len(cajas) < 2:
        return cajas
    c = np.array([[float(v) for v in k[:4]] for k in cajas])
    if filas:
        # Cada párrafo (renglones encadenados) es una sola pieza: así nada se le puede meter en medio
        # (unas letras de una foto, un poco más a la izquierda que su último renglón); cada tabla, por filas
        cadena = _cadenas(c)
        tabla = _tablas(c, cadena)
        parrafos = {}
        for i in range(len(cajas)):
            if tabla[i] < 0:
                parrafos.setdefault(cadena[i], []).append(i)
        unidades = [sorted(g, key=lambda k: c[k, 1]) for g in parrafos.values()]
        for t in sorted(set(t for t in tabla if t >= 0)):
            unidades += _filas_de_tabla(c, [i for i in range(len(cajas)) if tabla[i] == t])
    else:
        unidades = [[i] for i in range(len(cajas))]
    u = np.array([[c[m, 0].min(), c[m, 1].min(), c[m, 2].max(), c[m, 3].max()] for m in (np.array(g) for g in unidades)])
    inicial = sorted(range(len(unidades)), key=lambda k: (u[k, 1], u[k, 0]))
    salida = []
    for k in _orden_total(_orden_parcial(u), inicial):
        salida += [cajas[i] for i in unidades[k]]
    return salida
