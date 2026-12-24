# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Cómo está armada una hoja con texto: renglones, columnas y párrafos. Un PDF (y el OCR) solo dice dónde va
cada letra; aquí se deduce lo demás. Lo usan "PDF a Word" y el Extractor de texto.

  · Trozo: un pedazo de renglón con su caja, la línea en que se apoya y su letra.
  · Renglón: los trozos que van a la misma altura dentro de una columna.
  · Banda: una franja de la hoja con una o varias columnas. Lo que cruza de lado a lado (el título, el pie de
    una figura ancha) corta las columnas: arriba y abajo de él hay bandas distintas.
  · Párrafo: renglones seguidos. Termina cuando a un renglón le cabía la primera palabra del siguiente, con un
    hueco, con otra letra, o donde la sangría dice que empieza otro.
"""
import re
import statistics

from deus_machina.nucleo.carga import np

NEGRITA, CURSIVA, SERIFA, MONO = 16, 2, 4, 8          # banderas de PyMuPDF en cada tramo de texto
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\xad]")
VINETA = re.compile(r"^\s*(?:[•·●▪■◦‣○□➢✓–—-]|\(?\d{1,3}(?:\.\d{1,3})*[.)]|\(?[a-zA-Z][.)])\s+\S")
_MARCA = re.compile(r"^\s*(?:[•·●▪■◦‣○□➢✓–—\uf0b7\uf0a7-]|\(?\d{1,3}(?:\.\d{1,3})*[.)]?|\(?[a-zA-Z][.)])(\s+)(?=\S)")
SOLO_VINETA = re.compile(r"^\s*(?:[•·●▪■◦‣○□➢✓–—-]|\(?\d{1,3}(?:\.\d{1,2})*[.)]?|\(?[a-zA-Z][.)])\s*$")
PIE_DE_FIGURA = re.compile(r"^\s*(?:fig(?:s|ure|ura)?|tab(?:le|la)?|cuadro|gr[áa]fic[ao]|imagen|esquema|diagrama)\b\.?\s*"
                           r"(?:[A-Z]\.?)?\d", re.IGNORECASE)
MATE_ALTA = re.compile(r"txex|cmex|pxex|mtex|sizeonesym|sizetwosym|lmmathextension|esint", re.IGNORECASE)    # símbolos de varios pisos
_PEDAZOS = re.compile(r"[\uf8e0-\uf8ff�]")          # los trozos de una llave o un corchete grande: solos no dicen nada
_ALTOS = {"◦", "∘", "°", "′", "″", "′′", "º", "ª"}
_GUION = re.compile(r"([^\W\d_]+)-$")
_PRIMERA = re.compile(r"^([^\W\d_]+)")
# Familias de los PDF más comunes -> la que Word sí tiene
_FAMILIAS = (("helvetica", "Arial"), ("arial", "Arial"), ("nimbussan", "Arial"), ("liberationsans", "Arial"),
             ("times", "Times New Roman"), ("nimbusrom", "Times New Roman"), ("liberationserif", "Times New Roman"),
             ("cmr", "Times New Roman"), ("cmb", "Times New Roman"), ("cmti", "Times New Roman"), ("sfrm", "Times New Roman"),
             ("rtx", "Times New Roman"), ("txr", "Times New Roman"), ("txsy", "Times New Roman"), ("stix", "Times New Roman"),
             ("courier", "Courier New"), ("nimbusmon", "Courier New"), ("t1xtt", "Consolas"), ("cmtt", "Consolas"),
             ("calibri", "Calibri"), ("carlito", "Calibri"), ("cambria", "Cambria"), ("verdana", "Verdana"), ("tahoma", "Tahoma"),
             ("georgia", "Georgia"), ("segoe", "Segoe UI"), ("consolas", "Consolas"), ("garamond", "Garamond"),
             ("trebuchet", "Trebuchet MS"), ("bookman", "Bookman Old Style"), ("palatino", "Palatino Linotype"),
             ("century", "Century Gothic"), ("roboto", "Roboto"), ("opensans", "Open Sans"), ("lato", "Lato"),
             ("texgyreheros", "Arial"), ("texgyretermes", "Times New Roman"), ("texgyrecursor", "Courier New"),
             ("texgyrepagella", "Palatino Linotype"), ("texgyrebonum", "Bookman Old Style"), ("texgyreadventor", "Century Gothic"),
             ("t1xbtt", "Consolas"), ("tcxtt", "Consolas"), ("lmmono", "Consolas"), ("lmroman", "Times New Roman"), ("lmsans", "Arial"),
             ("aptos", "Aptos"), ("comic", "Comic Sans MS"), ("impact", "Impact"))


def limpio(texto):
    """Sin los caracteres de control que un .docx (XML) no admite."""
    return _CONTROL.sub("", texto or "")


def familia(fuente, banderas):
    nombre = (fuente or "").split("+")[-1].lower().replace(" ", "")
    for clave, nueva in _FAMILIAS:
        if nombre.startswith(clave):
            return nueva
    if banderas & MONO:
        return "Courier New"
    return "Times New Roman" if banderas & SERIFA else "Arial"


# ------------------------------------------------------------------------------
#   Trozos y renglones
# ------------------------------------------------------------------------------
class Trozo:
    """
    Un pedazo de renglón. tramos: [(texto, estilo, x0, x1)]; estilo: (negrita, cursiva, tamaño, color, familia, posición,
    subrayado). cuerpo: si empieza con una viñeta o un número, dónde empieza el texto que le sigue.
    """
    __slots__ = ("x0", "y0", "x1", "y1", "base", "tam", "tramos", "texto", "girado", "fuentes", "invisible", "cuerpo")

    def __init__(self, caja, base, tam, tramos, girado=False, fuentes=(), invisible=False):
        self.x0, self.y0, self.x1, self.y1 = caja
        self.base, self.tam, self.tramos, self.girado, self.fuentes, self.invisible = base, tam, tramos, girado, fuentes, invisible
        self.texto = "".join(t[0] for t in tramos)
        self.cuerpo = None

    @property
    def caja(self):
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def palabras(self):
        """Cuántas palabras de verdad trae (los números de un eje no cuentan)."""
        return sum(sum(c.isalpha() for c in p) >= 2 for p in self.texto.split())

    @property
    def familia(self):
        largo = {}
        for texto, estilo, _a, _b in self.tramos:
            largo[estilo[4]] = largo.get(estilo[4], 0) + len(texto.strip())
        return max(largo, key=largo.get)

    @property
    def negrita(self):
        return all(e[0] for t, e, _a, _b in self.tramos if t.strip())


def _tam_principal(tramos):
    """El tamaño de letra con más letras (los superíndices y subíndices no cuentan)."""
    letras = {}
    for texto, tam in tramos:
        letras[tam] = letras.get(tam, 0) + len(texto.strip())
    return max(letras, key=lambda k: (letras[k], k)) if letras else 10.0


def trozos_de_pagina(page):
    """Los pedazos de renglón de una página de PDF, sin los vacíos."""
    from deus_machina.nucleo.carga import fitz
    salida = []
    banderas = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP
    datos = page.get_text("dict", flags=banderas)
    palabras = {}
    for w in page.get_text("words", flags=banderas):
        palabras.setdefault((w[5], w[6]), []).append(w)
    for bloque in datos.get("blocks", []):
        for n_linea, linea in enumerate(bloque.get("lines", [])):
            spans = [s for s in linea.get("spans", []) if s.get("text") and s.get("size", 0) > 0.5]
            if not "".join(s["text"] for s in spans).strip():
                continue
            while spans and not spans[0]["text"].strip():
                spans.pop(0)
            while spans and not spans[-1]["text"].strip():
                spans.pop()
            tam = _tam_principal([(s["text"], round(s["size"], 1)) for s in spans])
            apoyos = [s["origin"][1] for s in spans if abs(s["size"] - tam) < 0.2 and s["text"].strip()]
            base = statistics.median(apoyos) if apoyos else spans[0]["origin"][1]
            coseno = linea.get("dir", (1, 0))[0]
            tramos = []
            for s in spans:
                b = s.get("flags", 0)
                fuente = s.get("font", "")
                pos = ""
                if s["size"] < tam * 0.86 and s["text"].strip():
                    pos = "sup" if s["origin"][1] < base - tam * 0.12 else "sub" if s["origin"][1] > base + tam * 0.05 else ""
                negrita = bool(b & NEGRITA) or "bold" in fuente.lower()
                letra = familia(fuente, b)
                medida = (tam if pos else s["size"]) * (0.95 if letra == "Consolas" and "consolas" not in fuente.lower() else 1)
                estilo = (negrita, bool(b & CURSIVA), round(medida * 2) / 2, s.get("color", 0), letra, pos, False)
                texto = limpio(s["text"]).replace("\t", " ")
                if pos == "sup" and texto.strip() in _ALTOS:        # el signo de grados y el de minutos ya van arriba
                    texto, pos = texto.replace("◦", "°").replace("∘", "°"), ""
                if MATE_ALTA.search(fuente):
                    texto = _PEDAZOS.sub("", texto)
                tramos.append((texto, estilo, s["bbox"][0], s["bbox"][2]))
            # La caja de MuPDF usa el alto de toda la fuente: para medir huecos sirve más la letra en sí
            x0, x1 = spans[0]["bbox"][0], max(s["bbox"][2] for s in spans)
            if coseno > 0.99:
                caja = (x0, base - tam * 0.8, x1, base + tam * 0.22)
                if any(_PEDAZOS.search(s["text"]) for s in spans):
                    caja = (x0, min(caja[1], linea["bbox"][1]), x1, max(caja[3], linea["bbox"][3]))
            else:
                caja = tuple(linea["bbox"])
            salida.append(Trozo(caja, base, tam, tramos, coseno <= 0.99, tuple({s.get("font", "") for s in spans}),
                                all(s.get("alpha", 255) == 0 for s in spans)))
            suyas = palabras.get((bloque.get("number"), n_linea), ())
            if len(suyas) > 1 and _MARCA.match(salida[-1].texto) and suyas[1][0] - suyas[0][2] > tam * 0.45:
                salida[-1].cuerpo = suyas[1][0]
    return salida


def trozos_de_ocr(renglones):
    """[(texto, x0, y0, x1, y1)] de lo que leyó el OCR."""
    salida = []
    for r in renglones:
        tam = round(max(1.0, r[4] - r[2]) * 0.78, 1)
        base = (r[2] + r[4]) / 2 + tam * 0.3
        estilo = (False, False, round(tam * 2) / 2, 0, "Arial", "", False)
        salida.append(Trozo((r[1], base - tam * 0.8, r[3], base + tam * 0.22), base, tam, [(limpio(r[0]), estilo, r[1], r[3])], invisible=True))
    return emparejar(salida)


def _centro_pesado(pares):
    """La mediana de [(valor, peso)]."""
    pares = sorted(pares)
    mitad, van = sum(p for _v, p in pares) / 2, 0
    for valor, peso in pares:
        van += peso
        if van >= mitad:
            return valor
    return pares[-1][0]


def emparejar(trozos):
    """
    Lo que leyó un OCR, parejo: cada caja le sale de otro alto aunque la letra sea la misma. Junta en un solo trozo lo que
    va seguido a la misma altura, iguala los tamaños parecidos y alinea las orillas que casi coinciden.
    """
    planos = sorted((t for t in trozos if not t.girado and t.texto.strip()), key=lambda t: t.base)
    if not planos:
        return trozos
    fila = list(range(len(planos)))

    def _raiz(i):
        while fila[i] != i:
            fila[i] = fila[fila[i]]
            i = fila[i]
        return i

    mayor = max(t.tam for t in planos)
    lejos = []                  # a la misma altura, pero con un hueco más grande que un espacio
    for i, t in enumerate(planos):
        for j in range(i + 1, len(planos)):
            u = planos[j]
            if u.base - t.base > mayor * 0.6:
                break
            alto = max(t.tam, u.tam)
            hueco = max(t.x0 - u.x1, u.x0 - t.x1)
            vineta = SOLO_VINETA.match((t if t.x0 < u.x0 else u).texto)          # el "1." o "a)" de una lista va más separado
            if u.base - t.base < alto * 0.45 and hueco < alto * (4 if vineta else 1.7):
                if hueco < alto * 0.6:
                    fila[_raiz(j)] = _raiz(i)
                else:
                    lejos.append((i, j, alto))
    if lejos:                   # se juntan solo si ahí no pasa el canal entre dos columnas
        grupos = {}
        for i, t in enumerate(planos):
            g = grupos.setdefault(_raiz(i), [t.x0, t.x1, 0])
            g[0], g[1], g[2] = min(g[0], t.x0), max(g[1], t.x1), g[2] + max(1, t.palabras)
        largos = [g for g in grupos.values() if g[2] >= 3]

        def _canal(a, b, alto):
            empiezan = sum(a - alto * 0.3 < g[0] < b + alto * 0.6 for g in largos)
            acaban = sum(a - alto * 1.5 < g[1] < b + alto * 0.3 for g in largos)
            cruzan = sum(g[0] < a - alto and g[1] > b + alto for g in largos)
            return empiezan > 3 and acaban > 3 and cruzan < min(empiezan, acaban) * 0.6

        for i, j, alto in lejos:
            t, u = sorted((planos[i], planos[j]), key=lambda o: o.x0)
            if not _canal(t.x1, u.x0, alto):
                fila[_raiz(j)] = _raiz(i)
    filas = {}
    for i, t in enumerate(planos):
        filas.setdefault(_raiz(i), []).append(t)
    datos = []                  # [trozos, letras, tamaño]
    for ts in filas.values():
        datos.append([ts, sum(len(t.texto.strip()) for t in ts), _centro_pesado([(t.tam, len(t.texto)) for t in ts])])
    pendientes = list(datos)
    while pendientes:           # el tamaño más usado se queda con los que se le parecen; luego el siguiente
        usos = {id(d): sum(o[1] for o in pendientes if abs(o[2] / d[2] - 1) < 0.12) for d in pendientes}
        jefe = max(pendientes, key=lambda d: usos[id(d)])[2]
        suyos = [d for d in pendientes if jefe * 0.8 < d[2] < jefe * 1.22]
        normal = _centro_pesado([(d[2], d[1]) for d in suyos])
        pendientes = [d for d in pendientes if d not in suyos]
        for d in suyos:
            d[2] = normal
    salida = [t for t in trozos if t.girado]
    for ts, _letras, tam in datos:
        base = _centro_pesado([(t.base, len(t.texto)) for t in ts])
        ts.sort(key=lambda t: t.x0)
        tramos = []
        for t in ts:
            for texto, e, a, b in t.tramos:
                if tramos and not texto.startswith(" ") and not tramos[-1][0].endswith(" ") and a - tramos[-1][3] > tam * 0.16:
                    tramos[-1] = (tramos[-1][0] + " ", *tramos[-1][1:])
                tramos.append((texto, (*e[:2], round(tam * 2) / 2, *e[3:5], "", e[6]), a, b))
        uno = Trozo((ts[0].x0, base - tam * 0.8, max(t.x1 for t in ts), base + tam * 0.22), base, tam, tramos, False, ts[0].fuentes, ts[0].invisible)
        uno.cuerpo = ts[0].cuerpo or (ts[1].x0 if len(ts) > 1 and SOLO_VINETA.match(ts[0].texto) and ts[1].x0 - ts[0].x1 > tam * 0.45 else None)
        salida.append(uno)
    salida.sort(key=lambda t: (t.girado, t.base, t.x0))
    for lado in ("x0", "x1"):
        orillas = sorted(((getattr(t, lado), t) for t in salida if not t.girado), key=lambda o: o[0])
        k = 0
        while k < len(orillas):
            juntas = [o for o in orillas[k:] if o[0] - orillas[k][0] < orillas[k][1].tam * 0.6]
            comun = statistics.median(o[0] for o in juntas)
            for _x, t in juntas:
                setattr(t, lado, comun)
                n = 0 if lado == "x0" else -1
                texto, e, a, b = t.tramos[n]
                t.tramos[n] = (texto, e, comun, max(b, comun)) if lado == "x0" else (texto, e, min(a, comun), comun)
            k += len(juntas)
    return salida


class Renglon:
    """Los trozos de una columna que van a la misma altura."""
    __slots__ = ("trozos", "base", "tam", "x0", "x1", "tramos", "texto", "tabuladores", "negrita", "familia", "cuerpo")

    def __init__(self, trozos):
        self.trozos = sorted(trozos, key=lambda t: t.x0)
        principal = max(trozos, key=lambda t: (t.tam > 0.86 * max(q.tam for q in trozos), len(t.texto)))
        self.base, self.tam = principal.base, principal.tam
        self.x0, self.x1 = min(t.x0 for t in trozos), max(t.x1 for t in trozos)
        self.negrita, self.familia = all(t.negrita for t in trozos), principal.familia
        self.tramos, self.tabuladores = [], []
        fin = None
        for t in self.trozos:
            chico = t.tam < self.tam * 0.86
            for k, (texto, estilo, x0, x1) in enumerate(t.tramos):
                if chico and not estilo[5]:             # un exponente que MuPDF dejó suelto
                    estilo = (*estilo[:2], round(self.tam * 2) / 2, *estilo[3:5], "sup" if t.base < self.base - self.tam * 0.12
                              else "sub" if t.base > self.base + self.tam * 0.05 else "", estilo[6])
                if fin is not None and self.tramos:
                    hueco = x0 - fin
                    if k == 0 and hueco > max(self.tam * 1.9, 14) and not (
                            hueco < self.tam * 8 and PIE_DE_FIGURA.match("".join(t for t, _e in self.tramos)) and len(self.tramos) < 7):
                        self.tabuladores.append(x0)
                        self._poner("\t", estilo)
                        texto = texto.lstrip()
                    elif self.tramos and hueco > self.tam * 0.16 and not texto.startswith(" ") and not self.tramos[-1][0].endswith((" ", "\t")):
                        self._poner(" ", self.tramos[-1][1])
                self._poner(texto, estilo)
                fin = x1 if fin is None else max(fin, x1)
        self.texto = "".join(t for t, _e in self.tramos)
        self.cuerpo = None
        marca = _MARCA.match(self.texto)
        if marca and self.trozos[0].cuerpo:
            self.cuerpo = self.trozos[0].cuerpo
        elif marca and self.tabuladores and self.texto[marca.start(1)] == "\t":
            self.cuerpo = self.tabuladores.pop(0)
        elif marca and len(self.trozos) > 1 and SOLO_VINETA.match(self.trozos[0].texto) and self.trozos[1].x0 - self.trozos[0].x1 > self.tam * 0.45:
            self.cuerpo = self.trozos[1].x0
        if self.cuerpo:                     # el hueco tras la viñeta, como tabulador: así el texto empieza parejo
            a, b, van, nuevos = *marca.span(1), 0, []
            for texto, estilo in self.tramos:
                i, j = max(0, a - van), min(len(texto), b - van)
                nuevos.append((texto[:i] + ("\t" if van <= a < van + len(texto) else "") + texto[j:] if i < j else texto, estilo))
                van += len(texto)
            self.tramos = [t for t in nuevos if t[0]]
            self.texto = "".join(t for t, _e in self.tramos)

    def _poner(self, texto, estilo):
        if self.tramos and self.tramos[-1][1] == estilo:
            self.tramos[-1] = (self.tramos[-1][0] + texto, estilo)
        elif texto:
            self.tramos.append((texto, estilo))

    @property
    def primera_palabra(self):
        """Lo que mide la primera palabra (hasta el primer espacio o guion), por su parte del renglón."""
        texto = self.texto.lstrip()
        palabra = re.split(r"(?<=[-–])|\s", texto, maxsplit=1)[0] if texto else ""
        return (self.x1 - self.x0) * len(palabra) / max(1, len(texto))


def renglones(trozos):
    """Los trozos de una columna, juntos por altura y de arriba abajo."""
    grupos = []                 # [base, tamaño, trozos]

    def _de_varios_pisos(t):
        return bool(t.fuentes) and all(MATE_ALTA.search(f) for f in t.fuentes)

    def _simbolo(t):
        return _de_varios_pisos(t) or not any(c.isalnum() for c in t.texto)

    for t in sorted(trozos, key=lambda t: (_simbolo(t), -round(t.tam * 2), t.base)):
        mejor = None
        for g in grupos:
            cerca = abs(t.base - g[0])
            if _de_varios_pisos(t) or not any(c.isalnum() for c in t.texto) and \
                    any(q.x0 - g[1] < t.x0 and t.x1 < q.x1 + g[1] for q in g[2]):
                junto = cerca <= g[1] * 1.45        # una raíz o un paréntesis grande: su apoyo no es el del renglón
            elif cerca <= 0.55 * g[1] and all(max(t.x0 - q.x1, q.x0 - t.x1) > max(14, g[1] * 1.9) for q in g[2]):
                junto = True    # dos textos uno a cada lado de la hoja, casi a la misma altura
            elif t.tam >= g[1] * 0.86:
                junto = cerca <= 0.28 * min(t.tam, g[1])
            else:               # letra chica: un exponente o subíndice, si toca a algo del renglón (o versalitas, a su misma altura)
                junto = cerca <= g[1] * 0.1 or cerca <= g[1] * 0.55 and \
                    any(-g[1] * 2.5 <= max(t.x0 - q.x1, q.x0 - t.x1) <= g[1] * 0.5 for q in g[2])
            if junto and (mejor is None or cerca < abs(t.base - mejor[0])):
                mejor = g
        if mejor:
            mejor[2].append(t)
        else:
            grupos.append([t.base, t.tam, [t]])
    return [Renglon(g[2]) for g in sorted(grupos, key=lambda g: g[0])]


# ------------------------------------------------------------------------------
#   Bandas y columnas
# ------------------------------------------------------------------------------
class Banda:
    """Una franja de la hoja. columnas: [(x0, x1, [elementos])]; un elemento es un Trozo o una pieza con .caja."""
    __slots__ = ("columnas",)

    def __init__(self, columnas):
        self.columnas = columnas

    @property
    def y0(self):
        return min(e.y0 for _a, _b, es in self.columnas for e in es)

    @property
    def y1(self):
        return max(e.y1 for _a, _b, es in self.columnas for e in es)


CANALETA = 7.0              # puntos que separan, como poco, dos columnas
PROSA = 11                  # una columna de texto mide, como poco, tantas veces su letra (una celda de tabla, menos)
FILAS = 4                   # y tiene al menos estos renglones


def _es_columna(elementos):
    """¿Esto es una columna de texto (o una figura con lo suyo) y no una etiqueta, un número o las celdas de una tabla?"""
    texto = [e for e in elementos if isinstance(e, Trozo)]
    ancho = max(e.x1 for e in elementos) - min(e.x0 for e in elementos)
    if any(not isinstance(e, Trozo) and e.x1 - e.x0 > 70 for e in elementos):
        return True
    if len(texto) < FILAS:
        return False
    tam = statistics.median(e.tam for e in texto)
    filas = []                              # por renglón: hay PDF que ponen cada palabra por separado
    for e in sorted(texto, key=lambda e: e.base):
        if filas and e.base - filas[-1][0] < tam * 0.3:
            filas[-1][1:] = min(filas[-1][1], e.x0), max(filas[-1][2], e.x1)
        else:
            filas.append([e.base, e.x0, e.x1])
    if len(filas) < FILAS:
        return False
    anchos = sorted(b - a for _base, a, b in filas)
    largos = sum(a > ancho * 0.6 for a in anchos)
    return ancho >= tam * PROSA and anchos[len(anchos) // 2] >= tam * PROSA * 0.8 and largos >= len(anchos) * 0.4


def _mejor_canaleta(elementos):
    """(x, elementos que la cruzan, franjas válidas [(y0, y1)]) de la separación de columnas más larga, o None."""
    if len(elementos) < 2:
        return None
    c = np.array([e.caja for e in elementos], dtype=float)
    x0, y0, x1, y1 = c.T
    izq, der = x0.min(), x1.max()
    candidatos = sorted({round(v + CANALETA / 2, 0) for v in x1} | {round(v - CANALETA / 2, 0) for v in x0})
    mejor = None
    for x in candidatos:
        if x - izq < 40 or der - x < 40:
            continue
        cruza = (x0 < x - 1.5) & (x1 > x + 1.5)
        a_izq, a_der = (x1 <= x + 1.5), (x0 >= x - 1.5)
        a_der &= ~a_izq
        if a_izq.sum() < 1 or a_der.sum() < 1:
            continue
        cortes = sorted((float(a), float(b)) for a, b in zip(y0[cruza], y1[cruza]))
        franjas, desde = [], float(y0.min()) - 1
        for a, b in [*cortes, (float(y1.max()) + 1, 0.0)]:
            if a > desde:
                franjas.append((desde, a))
            desde = max(desde, b)
        cy = (y0 + y1) / 2
        validas, puntos = [], 0.0
        for a, b in franjas:
            en = (cy > a) & (cy < b)
            iz, de = np.nonzero(en & a_izq)[0], np.nonzero(en & a_der)[0]
            if not len(iz) or not len(de):
                continue
            if x0[de].min() - x1[iz].max() < CANALETA:
                continue
            comun = min(y1[iz].max(), y1[de].max()) - max(y0[iz].min(), y0[de].min())
            if comun <= 0 or not _es_columna([elementos[i] for i in iz]) or not _es_columna([elementos[i] for i in de]):
                continue
            validas.append((a, b))
            puntos += comun
        if puntos > 25 and (mejor is None or puntos > mejor[0] + 1):
            mejor = (puntos, x, cruza, validas)
    return mejor and mejor[1:]


def bandas(elementos, x0=None, x1=None, _nivel=0):
    """
    Los elementos de una hoja repartidos en bandas de arriba abajo. x0 y x1: los márgenes (si no, los del contenido).
    """
    if not elementos:
        return []
    izq = min(e.x0 for e in elementos) if x0 is None else x0
    der = max(e.x1 for e in elementos) if x1 is None else x1
    corte = _mejor_canaleta(elementos) if _nivel < 3 else None
    if corte is None:
        return [Banda([(izq, der, sorted(elementos, key=lambda e: (e.y0, e.x0)))])]
    x, cruza, validas = corte
    cruza = set(np.nonzero(cruza)[0].tolist())
    # El último renglón de un texto de lado a lado suele ser corto y ya no cruza: es del mismo párrafo
    orden = sorted(range(len(elementos)), key=lambda i: elementos[i].y0)
    for i in sorted(cruza, key=lambda i: elementos[i].y0):
        e = elementos[i]
        if not isinstance(e, Trozo):
            continue
        anteriores = [elementos[k] for k in cruza if isinstance(elementos[k], Trozo) and 0 < e.base - elementos[k].base < e.tam * 2
                      and abs(elementos[k].x0 - e.x0) < e.tam * 4]
        paso = min((e.base - a.base for a in anteriores), default=e.tam * 1.35)
        for k in orden:
            s = elementos[k]
            if k in cruza or not isinstance(s, Trozo) or abs(s.x0 - e.x0) > 2 or abs(s.tam - e.tam) > 0.3:
                continue
            if 0 < s.base - e.base <= paso * 1.12:
                juntos = [q for q in elementos if q is not s and isinstance(q, Trozo) and abs(q.base - s.base) < 2 and q.x0 > s.x1]
                if not juntos:
                    cruza.add(k)
                break
    franjas = []                # (y, es de columnas, índices)
    resto = [i for i in range(len(elementos)) if i not in cruza]
    cortes = sorted(((elementos[i].y0, elementos[i].y1) for i in cruza))
    grupos = {}
    for i in resto:
        cy = (elementos[i].y0 + elementos[i].y1) / 2
        k = sum(1 for a, b in cortes if (a + b) / 2 < cy)
        grupos.setdefault(k, []).append(i)
    for k, ids in grupos.items():
        ys = [(elementos[i].y0 + elementos[i].y1) / 2 for i in ids]
        de_columnas = any(a <= y <= b for a, b in validas for y in ys)
        franjas.append((min(elementos[i].y0 for i in ids), de_columnas, ids))
    for i in cruza:
        franjas.append((elementos[i].y0, False, [i]))
    franjas.sort(key=lambda f: f[0])
    juntas = []
    for _y, de_columnas, ids in franjas:
        if juntas and juntas[-1][0] == de_columnas:
            juntas[-1][1].extend(ids)
        else:
            juntas.append([de_columnas, list(ids)])
    salida = []
    for de_columnas, ids in juntas:
        es = [elementos[i] for i in ids]
        if not de_columnas:
            # Una sola columna aquí; pero podría tener otra separación, en otro lugar
            salida += bandas(es, izq, der, _nivel + 1) if len(es) < len(elementos) else [Banda([(izq, der, es)])]
            continue
        antes, es, despues = _sin_sobrantes(es, x)
        if antes:
            salida.append(Banda([(izq, der, antes)]))
        columnas = []
        for lado in ([e for e in es if (e.x0 + e.x1) / 2 < x], [e for e in es if (e.x0 + e.x1) / 2 >= x]):
            if lado:
                dentro = bandas(lado, _nivel=_nivel + 1)
                columnas += dentro[0].columnas if len(dentro) == 1 else [(min(e.x0 for e in lado), max(e.x1 for e in lado), lado)]
        if len(columnas) > 1:
            columnas[0] = (min(izq, columnas[0][0]) if columnas[0][0] - izq < 60 else columnas[0][0], *columnas[0][1:])
        salida.append(Banda(columnas))
        if despues:
            salida.append(Banda([(izq, der, despues)]))
    return _unir_bandas(salida)


def _sin_sobrantes(elementos, x):
    """
    (lo de arriba, las columnas, lo de abajo). Lo de arriba y lo de abajo: un renglón o dos de un solo lado, separados
    por un hueco que cruza las dos columnas (la fecha, el título de lo que sigue). No son parte de ninguna.
    """
    orden = sorted(elementos, key=lambda e: e.y0)
    letra = [e.tam for e in orden if isinstance(e, Trozo)]
    tam = statistics.median(letra) if letra else 10.0

    def _suelto(grupo):
        return len({(e.x0 + e.x1) / 2 < x for e in grupo}) == 1 and not _es_columna(grupo)

    a, b = 0, len(orden)
    fin = orden[0].y1
    for i in range(1, len(orden)):
        if orden[i].y0 - fin > tam * 1.2:
            if not _suelto(orden[a:i]):
                break
            a = i
        fin = max(fin, orden[i].y1)
    techos = [orden[0].y1]                      # hasta dónde llega lo de arriba de cada elemento
    for e in orden[1:]:
        techos.append(max(techos[-1], e.y1))
    for i in range(len(orden) - 1, a, -1):
        if orden[i].y0 - techos[i - 1] > tam * 4:
            if not _suelto(orden[i:b]):
                break
            b = i
    return orden[:a], orden[a:b], orden[b:]


def _unir_bandas(lista):
    """Dos bandas seguidas con las mismas columnas son una sola."""
    salida = []
    for b in lista:
        if salida and len(salida[-1].columnas) == len(b.columnas) == 1:
            a = salida[-1].columnas[0]
            c = b.columnas[0]
            salida[-1] = Banda([(min(a[0], c[0]), max(a[1], c[1]), a[2] + c[2])])
        else:
            salida.append(b)
    return salida


# ------------------------------------------------------------------------------
#   Párrafos
# ------------------------------------------------------------------------------
class Parrafo:
    """
    tramos: [(texto, estilo)] (con \\t y \\n donde van); renglones: [(x0, x1)]; alineacion: izquierda, centro,
    derecha o justificado; sangria y primera: a la izquierda, del párrafo y de su primer renglón; der: a la derecha.
    """
    __slots__ = ("tramos", "renglones", "bases", "tam", "paso", "alineacion", "sangria", "primera", "derecha", "tabuladores", "cuerpo",
                 "x0", "y0", "x1", "y1", "vineta", "negrita", "familia", "sombra", "raya")

    def __init__(self, filas):
        self.renglones = [(r.x0, r.x1) for r in filas]
        self.bases = [r.base for r in filas]
        self.tam = max(filas, key=lambda r: len(r.texto)).tam
        pasos = [b - a for a, b in zip(self.bases, self.bases[1:])]
        self.paso = statistics.median(pasos) if pasos else 0.0
        self.x0, self.x1 = min(r.x0 for r in filas), max(r.x1 for r in filas)
        self.tramos, self.tabuladores = [], filas[0].tabuladores
        self.cuerpo = filas[0].cuerpo       # luego, medido desde el borde de la columna
        self.vineta = bool(VINETA.match(filas[0].texto.replace("\t", " ")))
        self.negrita, self.familia = all(r.negrita for r in filas), filas[0].familia
        self.alineacion, self.sangria, self.primera, self.derecha = "izquierda", 0.0, 0.0, 0.0
        self.sombra, self.raya = None, None
        self.medir()

    def medir(self):
        paso = self.paso or self.tam * 1.2
        self.y0, self.y1 = self.bases[0] - paso * 0.8, self.bases[-1] + paso * 0.2

    @property
    def caja(self):
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def texto(self):
        return "".join(t for t, _e in self.tramos)

    def poner(self, texto, estilo):
        if not texto:
            return
        if self.tramos and self.tramos[-1][1] == estilo:
            self.tramos[-1] = (self.tramos[-1][0] + texto, estilo)
        else:
            self.tramos.append((texto, estilo))


def vocabulario(textos):
    """Las palabras enteras y las compuestas con guion que aparecen: para saber si «espacio-» + «temporal» lleva el guion."""
    enteras, compuestas = set(), set()
    cortada = False
    for t in textos:
        t = t.strip().lower()
        partes = re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", t)
        if cortada:                     # la segunda mitad de una palabra cortada no es una palabra
            partes = partes[1:]
        cortada = t.endswith("-")
        if cortada:
            partes = partes[:-1]
        for p in partes:
            (compuestas if "-" in p else enteras).add(p)
    return enteras, compuestas


# Palabras formadas por dos que también existen: cortadas al final del renglón no llevan guion
_JUNTAS = set("another without within however therefore forward someone sometimes something somewhere inside outside into onto cannot maybe "
              "itself himself herself themselves ourselves everything anything nothing although altogether together understand understanding "
              "overall upon background throughout whereas whereby therein thereby furthermore moreover nevertheless output input online "
              "sino aunque porque también asimismo sobretodo conmigo contigo consigo además adonde bienestar mediodía".split())


def _lleva_guion(a, b, palabras):
    """«a-» al final de un renglón y «b» al empezar el otro: ¿es una palabra compuesta (best-quality) o una sola, cortada?"""
    enteras, compuestas = palabras
    if a + b in enteras or a + b in _JUNTAS:
        return False
    if any(c == f"{a}-{b}" or c.startswith(f"{a}-{b}-") or c.endswith(f"-{a}-{b}") for c in compuestas):
        return True
    return len(a) >= 3 and len(b) >= 2 and a in enteras and b in enteras


def _unir(parrafo, fila, salto, palabras):
    """Agrega un renglón al párrafo: une la palabra que quedó cortada con guion, o pone el espacio (o el salto)."""
    tramos = list(fila.tramos)
    if parrafo.tramos:
        texto, estilo = parrafo.tramos[-1]
        corte, sigue = _GUION.search(texto), _PRIMERA.match(fila.texto)
        if texto.endswith("-") and corte and sigue and sigue.group(1)[0].islower() and not salto:
            if not _lleva_guion(corte.group(1).lower(), sigue.group(1).lower(), palabras):
                parrafo.tramos[-1] = (texto[:-1], estilo)
        elif salto:
            parrafo.poner("\n", estilo)
        elif len(texto.split(" ")[-1]) > 24 and texto.endswith(("/", "-", "_", ".", "=", "&", "?")):
            parrafo.poner("\u200b", estilo)              # una dirección web cortada: Word la puede partir ahí, sin espacio
        elif texto.endswith((" -", " –", " —")) or not texto.endswith((" ", "-", "–", "—", "/")):
            parrafo.poner(" ", estilo)
    for texto, estilo in tramos:
        parrafo.poner(texto, estilo)


def _centrado(fila, izq, der):
    margen = min(fila.x0 - izq, der - fila.x1)
    return abs((fila.x0 + fila.x1) - (izq + der)) / 2 < max(2.5, (der - izq) * 0.012) and margen > fila.tam * 1.2


def parrafos(filas, izq, der, palabras=(frozenset(), frozenset())):
    """
    Los renglones de una columna (de arriba abajo) juntados en párrafos. izq y der: los bordes de la columna.
    """
    if not filas:
        return []
    saltos = [b.base - a.base for a, b in zip(filas, filas[1:])]
    normales = [s for s, r in zip(saltos, filas) if s < r.tam * 3]
    tipico = statistics.median(normales) if len(normales) >= 3 else 0.0
    parejo = tipico and sum(abs(s - tipico) < tipico * 0.06 for s in normales) >= len(normales) * 0.55

    def _separados(i):
        """¿Entre el renglón i y el que sigue hay algo que los separa sin duda: un hueco, otra letra, un tabulador?"""
        a, b = filas[i], filas[i + 1]
        tope = max(max(a.tam, b.tam) * 1.55, tipico * 1.15 if parejo else 0)
        if parejo and tipico < a.tam * 1.5:
            tope = min(tope, tipico * 1.3)
        if b.base - a.base > tope or abs(a.tam - b.tam) > max(a.tam, b.tam) * 0.09:
            return True
        if a.negrita != b.negrita and a.familia != b.familia:
            return True
        return any(r.tabuladores and not SOLO_VINETA.match(r.texto.split("\t")[0]) for r in (a, b))

    # Tandas: renglones seguidos con la misma letra y el mismo paso; cada una tiene sus propios bordes
    tandas, desde = [], 0
    for i in range(len(filas) - 1):
        if _separados(i):
            tandas.append(filas[desde:i + 1])
            desde = i + 1
    tandas.append(filas[desde:])
    extremos = [r.x1 for r in filas if not r.tabuladores]
    al_borde = [x for x in extremos if abs(x - der) < 1.6]
    columna_pareja = len(al_borde) >= max(3, len(extremos) * 0.45)
    salida = []
    for tanda in tandas:
        borde = der
        if len(tanda) >= 3:
            tope = max(r.x1 for r in tanda)
            # Con la orilla pareja no hay duda; dispareja, el renglón más largo dice hasta dónde llega el texto
            if sum(abs(r.x1 - tope) < 2 for r in tanda) >= max(2, len(tanda) * 0.4) or \
                    max(r.x1 - r.x0 for r in tanda) > max(tanda[0].tam * 26, (der - izq) * 0.6):
                borde = tope
        izq_t = min(r.x0 for r in tanda)
        centrada = all(_centrado(r, izq, der) for r in tanda) or \
            (len(tanda) > 1 and all(_centrado(r, izq, der) or r.x1 - r.x0 > (der - izq) * 0.96 for r in tanda)
             and _centrado(tanda[-1], izq, der) and tanda[-1].x0 - izq > tanda[-1].tam * 2)
        if centrada:
            p = Parrafo(tanda)
            p.alineacion = "centro"
            for k, r in enumerate(tanda):
                cabia = k and (der - izq) - (tanda[k - 1].x1 - tanda[k - 1].x0) > r.primera_palabra + r.tam * 0.3
                _unir(p, r, bool(cabia), palabras)
            salida.append(p)
            continue

        def _corto(k):
            """¿Al renglón k le cabía la primera palabra del siguiente? Entonces ahí terminó su párrafo."""
            return borde - tanda[k].x1 > tanda[k + 1].primera_palabra + tanda[k].tam * 0.35

        metido = [r.x0 > izq_t + max(3.0, r.tam * 0.45) for r in tanda]
        tras_lleno = sum(1 for k in range(1, len(tanda)) if metido[k] and not metido[k - 1] and not _corto(k - 1))
        tras_corto = sum(1 for k in range(1, len(tanda)) if metido[k] and _corto(k - 1))
        parejos = sum(1 for k in range(1, len(tanda)) if not metido[k] and not metido[k - 1] and not _corto(k - 1))
        # Francesa: el primer renglón sale y los demás van metidos (listas, bibliografía)
        francesa = tras_lleno > tras_corto and tras_lleno > parejos
        grupos = [[tanda[0]]]
        for k in range(1, len(tanda)):
            r = tanda[k]
            vineta = bool(VINETA.match(r.texto.replace("\t", " ")))
            suya = grupos[-1][0].cuerpo
            if r.cuerpo:
                nuevo = True
            elif suya and abs(r.x0 - suya) < 3 and not metido[k - 1] | (len(grupos[-1]) > 1):
                nuevo = _corto(k - 1)
            elif francesa:
                nuevo = not metido[k] or (vineta and _corto(k - 1))
            else:
                nuevo = metido[k] and not metido[k - 1] or _corto(k - 1) or \
                    (metido[k] and metido[k - 1] and len(grupos[-1]) > 1)
                if metido[k] and metido[k - 1] and len(grupos[-1]) == 1 and not _corto(k - 1):
                    nuevo = False
            if vineta and not nuevo:
                nuevo = bool(VINETA.match(grupos[-1][0].texto.replace("\t", " "))) and abs(r.x0 - grupos[-1][0].x0) < 3
            if nuevo:
                grupos.append([r])
            else:
                grupos[-1].append(r)
        for g in grupos:
            p = Parrafo(g)
            for r in g:
                _unir(p, r, False, palabras)
            _acomodar(p, izq, der, borde, columna_pareja)
            salida.append(p)
    # Un párrafo de un renglón toma el paso de sus vecinos con la misma letra
    pasos = {}
    for p in salida:
        if p.paso:
            pasos.setdefault(round(p.tam, 1), []).append(p.paso)
    for p in salida:
        if not p.paso:
            cerca = pasos.get(round(p.tam, 1))
            p.paso = statistics.median(cerca) if cerca else p.tam * 1.2
            p.medir()
    return salida


def _acomodar(p, izq, der, borde, columna_pareja):
    """Alineación y sangrías de un párrafo, según dónde empiezan y terminan sus renglones."""
    ancho = max(1.0, der - izq)
    rs = p.renglones
    cuerpo = min((a for a, _b in rs[1:]), default=rs[0][0])
    if len(rs) == 1 and rs[0][0] - izq > ancho * 0.3 and abs(rs[0][1] - der) < 3 or \
            len(rs) > 1 and all(abs(b - der) < 2.5 for _a, b in rs) and max(a for a, _b in rs) - min(a for a, _b in rs) > p.tam \
            and max(a for a, _b in rs[1:]) - cuerpo > p.tam:
        p.alineacion = "derecha"
        return
    if p.cuerpo and len(rs) == 1:
        cuerpo = p.cuerpo
    p.sangria = max(0.0, cuerpo - izq)
    p.primera = rs[0][0] - cuerpo
    if p.cuerpo:
        p.cuerpo -= izq
    if len(rs) >= 2:
        llenos = [b for _a, b in rs[:-1]]
        if (len(rs) >= 3 and max(llenos) - min(llenos) < 2.0) or (columna_pareja and all(abs(b - borde) < 2.5 for b in llenos)):
            p.alineacion = "justificado"
    if der - borde > 3:
        p.derecha = der - borde


def subrayar(trozos, rayas):
    """Marca como subrayado el texto que tiene una raya justo debajo. rayas: [(caja, color)]; devuelve las que no eran de ningún texto."""
    quedan = []
    planos = [t for t in trozos if not t.girado]
    for caja, color in rayas:
        x0, y0, x1, y1 = caja
        y = (y0 + y1) / 2
        tocados = [t for t in planos if y1 - y0 < 2.3 and x1 - x0 > 3 and -0.5 <= y - t.base <= t.tam * 0.33 and min(x1, t.x1) - max(x0, t.x0) > 2]
        if not tocados or x0 < min(t.x0 for t in tocados) - 4 or x1 > max(t.x1 for t in tocados) + 4:
            quedan.append((caja, color))
            continue
        for t in tocados:
            nuevos = []
            for texto, estilo, a, b in t.tramos:
                comun = min(b, x1) - max(a, x0)
                ancho = max(0.01, b - a)
                if comun < ancho * 0.12 or not texto:
                    nuevos.append((texto, estilo, a, b))
                    continue
                con = (*estilo[:6], True)
                if comun > ancho * 0.88:
                    nuevos.append((texto, con, a, b))
                    continue
                # La raya cubre solo una parte del tramo: se corta en el espacio más cercano
                i, j = (round(len(texto) * (min(max(v, a), b) - a) / ancho) for v in (x0, x1))
                empiezan = [0, len(texto)] + [m.end() for m in re.finditer(r"\s+|/", texto)]
                terminan = [0, len(texto)] + [m.start() for m in re.finditer(r"\s", texto)]
                i, j = min(empiezan, key=lambda c: abs(c - i)), min(terminan, key=lambda c: abs(c - j))
                for desde, hasta, e in ((0, i, estilo), (i, j, con), (j, len(texto), estilo)):
                    if desde < hasta:
                        nuevos.append((texto[desde:hasta], e, a + ancho * desde / len(texto), a + ancho * hasta / len(texto)))
            t.tramos = nuevos
    return quedan


def margenes(paginas):
    """
    paginas: [(ancho, alto, x donde empieza su texto, x donde termina) o None]. Los márgenes izquierdo y derecho de cada
    hoja: los suyos si varias los comparten (así salen bien los libros con márgenes espejo); si no, los del documento.
    """
    salida = []
    for p in paginas:
        if p is None:
            salida.append(None)
            continue
        iguales = [q for q in paginas if q and abs(q[0] - p[0]) < 2 and abs(q[1] - p[1]) < 2]
        izq, der = p[2], p[3]
        if len(iguales) == 1:
            der = max(der, p[0] - izq) if izq < p[0] * 0.3 else der         # una hoja sola: se supone el mismo margen a los dos lados
            if izq >= p[0] * 0.3:
                izq = min(izq, p[0] - der)
        else:
            minimo = max(2, len(iguales) * 0.25)
            lados_izq = sorted({round(q[2]) for q in iguales if sum(abs(q[2] - r[2]) < 4 for r in iguales) >= minimo})
            lados_der = sorted({round(q[3]) for q in iguales if sum(abs(q[3] - r[3]) < 4 for r in iguales) >= minimo})
            izq = max((v for v in lados_izq if v <= izq + 4), default=min(q[2] for q in iguales) if not lados_izq else izq)
            der = min((v for v in lados_der if v >= der - 4), default=max(q[3] for q in iguales) if not lados_der else der)
        salida.append((min(izq, p[2]), max(der, p[3])))
    return salida


def preparar(hojas):
    """
    Lo que hay que saber de TODO el documento antes de acomodar cada hoja. hojas: [(ancho, alto, trozos)]. Devuelve
    (los trozos de cada una, sus encabezados y pies, sus márgenes, el vocabulario).
    """
    listas = [emparejar(ts) if ts and all(t.invisible for t in ts) else ts for _ancho, _alto, ts in hojas]
    repetidos = encabezados([(alto, ts) for (_ancho, alto, _ts), ts in zip(hojas, listas)])
    extremos = []
    for (cabeza, pie), (ancho, alto, _ts), trozos in zip(repetidos, hojas, listas):
        suyos = [t for t in trozos if id(t) not in cabeza and id(t) not in pie and not t.girado]
        extremos.append((ancho, alto, min(t.x0 for t in suyos), max(t.x1 for t in suyos)) if suyos else None)
    return listas, repetidos, margenes(extremos), vocabulario([t.texto for ts in listas for t in ts])


# ------------------------------------------------------------------------------
#   Encabezados y pies que se repiten
# ------------------------------------------------------------------------------
_NUMERO = re.compile(r"\d+")


def _huella(texto):
    return _NUMERO.sub("#", re.sub(r"\s+", " ", texto.strip().lower()))


def encabezados(paginas):
    """
    paginas: [(alto de hoja, [trozos])]. Devuelve [(ids de los trozos del encabezado, ids de los del pie)] por página:
    lo que se repite arriba o abajo en varias hojas (cambiando solo los números) y lo que quede más afuera que eso.
    """
    vistos = {}
    franja = []
    for n, (alto, trozos) in enumerate(paginas):
        arriba = [t for t in trozos if t.y1 < alto * 0.11 and not t.girado]
        abajo = [t for t in trozos if t.y0 > alto * 0.88 and not t.girado]
        franja.append((arriba, abajo))
        for lado, grupo in enumerate((arriba, abajo)):
            for h in {_huella(t.texto) for t in grupo}:
                vistos.setdefault((lado, h), set()).add(n)
    total = len(paginas)
    minimo = 2 if total <= 5 else max(3, round(total * 0.3))
    salida = []
    for arriba, abajo in franja:
        cabeza = [t for t in arriba if len(vistos[(0, _huella(t.texto))]) >= minimo]
        pie = [t for t in abajo if len(vistos[(1, _huella(t.texto))]) >= minimo]
        if cabeza:
            limite = max(t.base for t in cabeza)
            cabeza = [t for t in arriba if t.base <= limite + 1]
        if pie:
            limite = min(t.base for t in pie)
            pie = [t for t in abajo if t.base >= limite - 1]
        salida.append(({id(t) for t in cabeza}, {id(t) for t in pie}))
    # Si con eso las hojas se quedan vacías, no era un encabezado: era lo que decía la hoja
    vacias = sum(1 for (_alto, ts), (c, p) in zip(paginas, salida) if ts and len(c) + len(p) == len(ts))
    return [(set(), set())] * total if vacias > total * 0.5 else salida
