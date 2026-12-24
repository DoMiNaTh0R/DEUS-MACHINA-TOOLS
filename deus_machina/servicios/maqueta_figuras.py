# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Las figuras, fórmulas y tablas de una hoja de PDF.

Una gráfica de un PDF no es una imagen: son cientos de líneas sueltas, varias fotos y los números de los ejes como
texto. Aquí se junta todo lo que es de la misma figura en una sola zona, para sacarla entera como imagen, sin
tragarse el texto que la rodea ni su pie. Lo mismo con las fórmulas de varios pisos (fracciones, matrices).
"""
import re
import statistics

from deus_machina.nucleo.carga import cv2, np
from deus_machina.servicios.maqueta import MATE_ALTA, PIE_DE_FIGURA, Trozo, limpio, renglones

FONDO = 0.7                 # una imagen que tapa esta parte de la hoja es su fondo
_MATE = re.compile(r"math|cmmi|cmsy|cmex|txmi|txsy|txex|txbsy|msam|msbm|symbol|lmmi|lmsy|stix|mtmi|mtsy|eufm", re.IGNORECASE)
_TITULO = re.compile(r"^\s*(?:\d{1,2}|[A-Z]|[IVX]{1,5})(?:\.\d{1,2})*\.?\s+[^\W\d_]{3,}")          # «4.1. Resultados»
_FUNCIONES = {"sin", "cos", "tan", "cot", "sec", "csc", "sen", "log", "exp", "erf", "erfc", "mod", "arcsin", "arccos", "arctan", "sinh", "cosh",
              "tanh", "min", "max", "lim", "det", "sup", "inf", "arg", "sgn", "var", "cov", "rank", "diag"}
_PALABRA = re.compile(r"[^\W\d_]{3,}")
_NUMERO = re.compile(r"^\s*\(?[A-Z]?\.?\d{1,3}(?:\.\d{1,3})?[a-z]?\)?\s*$")          # el número de una fórmula: (3), (A.12)
_SIGNOS = re.compile(r"[=√∑∫∏∂∞≤≥≈≃×÷±−α-ωΑ-Ω]")
CELDA = 3.0                 # puntos por cuadrito al buscar dibujos que se tocan


class Zona:
    """Un pedazo de hoja que entra como imagen (tipo «figura» o «formula») o una tabla (tipo «tabla», con .datos)."""
    __slots__ = ("x0", "y0", "x1", "y1", "tipo", "datos", "imagenes", "dibujos", "textos", "suelta", "borde")

    def __init__(self, caja, tipo="figura", datos=None):
        self.x0, self.y0, self.x1, self.y1 = caja
        self.tipo, self.datos, self.imagenes, self.dibujos, self.textos = tipo, datos, [], 0, []
        self.borde = None               # color de las líneas de una tabla
        self.suelta = False             # tiene texto a un lado: va puesta en su lugar de la hoja, sin ocupar renglones

    @property
    def caja(self):
        return (self.x0, self.y0, self.x1, self.y1)

    def crecer(self, caja):
        self.x0, self.y0 = min(self.x0, caja[0]), min(self.y0, caja[1])
        self.x1, self.y1 = max(self.x1, caja[2]), max(self.y1, caja[3])

    def tiene(self, x, y, margen=0.0):
        return self.x0 - margen <= x <= self.x1 + margen and self.y0 - margen <= y <= self.y1 + margen


def _solape(a, b):
    """Parte de la más chica de las dos cajas que tapa la otra."""
    ancho, alto = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if ancho <= 0 or alto <= 0:
        return 0.0
    chica = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return ancho * alto / max(1e-6, chica)


# ------------------------------------------------------------------------------
#   Dibujos
# ------------------------------------------------------------------------------
class Dibujos:
    """Los trazos de una hoja separados en: ricos (curvas, diagonales), cajas rellenas, marcos, y rayas."""

    def __init__(self, page):
        ancho, alto = page.rect.width, page.rect.height
        self.ricos, self.rellenos, self.marcos, self.rayas = [], [], [], []     # rellenos: (caja, color)
        for d in page.get_cdrawings():
            x0, y0, x1, y1 = d["rect"]
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(ancho, x1), min(alto, y1)
            if x1 < x0 or y1 < y0:
                continue
            caja = (x0, y0, x1, y1)
            w, h = x1 - x0, y1 - y0
            relleno = d.get("fill") if "f" in d.get("type", "") else None
            trazo = "s" in d.get("type", "")
            if relleno is not None and not trazo and min(relleno) > 0.985 and w * h < ancho * alto * 0.98:
                continue                            # tapar con blanco no se ve
            if d.get("fill_opacity", 1) == 0 and not trazo:
                continue
            if h <= 2.2 and w >= 8 or w <= 2.2 and h >= 8:
                self.rayas.append((caja, d.get("color") or relleno))
                continue
            curvas = diagonales = 0
            for it in d["items"]:
                if it[0] == "c":
                    curvas += 1
                elif it[0] == "l" and abs(it[1][0] - it[2][0]) > 0.08 and abs(it[1][1] - it[2][1]) > 0.08:
                    diagonales += 1
            marco_redondo = curvas in (2, 4, 8) and not diagonales and len(d["items"]) <= 16 and w > 30 and h > 12
            if (curvas or diagonales) and not marco_redondo:
                if w > 1 or h > 1:
                    self.ricos.append(caja)
            elif relleno is not None:
                self.rellenos.append((caja, relleno))
            else:
                self.marcos.append(caja)
                for it in d["items"]:                # una rejilla dibujada de una vez: sus rayas por separado
                    if it[0] == "l":
                        (ax, ay), (bx, by) = it[1], it[2]
                        self.rayas.append(((min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)), d.get("color")))

    def parece_tabla(self, zonas):
        """¿Hay rayas y cajas suficientes para una tabla, fuera de las figuras?"""
        hs, vs = set(), set()
        fuera = [c for c, _k in self.rayas if not any(z.tiene((c[0] + c[2]) / 2, (c[1] + c[3]) / 2, 3) for z in zonas)]
        for c in fuera:
            if c[2] - c[0] > c[3] - c[1]:
                hs.add(round(c[1] / 3))
            else:
                vs.add(round(c[0] / 3))
        for c in [m for m in self.marcos] + [r for r, _k in self.rellenos]:
            if not any(z.tiene((c[0] + c[2]) / 2, (c[1] + c[3]) / 2, 3) for z in zonas):
                hs.update((round(c[1] / 3), round(c[3] / 3)))
                vs.update((round(c[0] / 3), round(c[2] / 3)))
        return len(hs) >= 2 and len(vs) >= 2 and len(hs) + len(vs) >= 5


def _racimos(cajas, ancho, alto):
    """Las cajas que se tocan (o casi), juntas: [(caja de todas, cuántas son)]. Va por cuadritos: aguanta miles de trazos."""
    if not cajas:
        return []
    w, h = int(ancho / CELDA) + 3, int(alto / CELDA) + 3
    mapa = np.zeros((h, w), np.uint8)
    for x0, y0, x1, y1 in cajas:
        mapa[max(0, int(y0 / CELDA)):int(y1 / CELDA) + 2, max(0, int(x0 / CELDA)):int(x1 / CELDA) + 2] = 1
    _n, etiquetas = cv2.connectedComponents(mapa, connectivity=8)
    grupos = {}
    for c in cajas:
        k = int(etiquetas[min(h - 1, int((c[1] + c[3]) / 2 / CELDA)), min(w - 1, int((c[0] + c[2]) / 2 / CELDA))])
        g = grupos.setdefault(k, [list(c), 0])
        g[0] = [min(g[0][0], c[0]), min(g[0][1], c[1]), max(g[0][2], c[2]), max(g[0][3], c[3])]
        g[1] += 1
    return [(tuple(c), n) for c, n in grupos.values()]


# ------------------------------------------------------------------------------
#   Figuras
# ------------------------------------------------------------------------------
class _Hoja:
    """Lo que hace falta saber del texto para no confundir una etiqueta de un eje con un párrafo."""

    def __init__(self, trozos):
        letras = {}
        for t in trozos:
            if not t.girado:
                k = (t.familia, round(t.tam))
                letras[k] = letras.get(k, 0) + len(t.texto)
        self.familia, self.tam = max(letras, key=letras.get) if letras else ("Arial", 10)
        self.fuentes = set()
        for t in trozos:
            if self.prosa(t):
                self.fuentes.update(t.fuentes)

    def prosa(self, t):
        """Un renglón de párrafo (o el pie de una figura): nunca es parte de un dibujo."""
        if t.girado:
            return False
        if PIE_DE_FIGURA.match(t.texto):
            return True
        n = t.palabras
        return n >= 7 or n >= 4 and t.familia == self.familia and abs(t.tam - self.tam) < 1.6 and t.x1 - t.x0 > self.tam * 9

    def etiqueta(self, t):
        """Un texto que, pegado a un dibujo, es suyo: el número de un eje, el nombre de una curva."""
        if self.prosa(t) or t.negrita and t.palabras and t.tam > self.tam * 0.98 or not t.girado and _TITULO.match(t.texto):
            return False
        return t.girado or t.tam < self.tam * 0.93 or not self.fuentes.issuperset(t.fuentes)


def _absorber(zonas, trozos, hoja):
    """Mete en cada figura el texto que tiene encima y las etiquetas pegadas a ella, hasta que ya no crezca."""
    libres = [t for t in trozos if not hoja.prosa(t)]
    cambio = True
    while cambio:
        cambio = False
        for t in list(libres):
            cx, cy = (t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2
            for z in zonas:
                dentro = z.tiene(cx, cy, 2)
                if not dentro and z.dibujos and hoja.etiqueta(t):
                    dx, dy = max(z.x0 - t.x1, t.x0 - z.x1), max(z.y0 - t.y1, t.y0 - z.y1)
                    sobre_x = min(z.x1, t.x1) - max(z.x0, t.x0) > (t.x1 - t.x0) * 0.3
                    sobre_y = min(z.y1, t.y1) - max(z.y0, t.y0) > (t.y1 - t.y0) * 0.3
                    cerca = max(12.0, t.tam * 1.6)
                    dentro = sobre_x and dy < cerca or sobre_y and dx < cerca
                if dentro:
                    z.crecer(t.caja)
                    z.textos.append(t)
                    libres.remove(t)
                    cambio = True
                    break
        if _fundir(zonas, 1.0):
            cambio = True


def _fundir(zonas, margen, permiso=None):
    """Junta las zonas que se enciman (o quedan a menos de 'margen'). permiso(a, b, caja de las dos) puede negarse."""
    hubo = False
    i = 0
    while i < len(zonas):
        j = i + 1
        while j < len(zonas):
            a, b = zonas[i], zonas[j]
            dx, dy = max(a.x0 - b.x1, b.x0 - a.x1), max(a.y0 - b.y1, b.y0 - a.y1)
            junta = (min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))
            if dx < margen and dy < margen and (permiso is None or permiso(a, b, junta)):
                a.crecer(b.caja)
                a.imagenes += b.imagenes
                a.textos += b.textos
                a.dibujos += b.dibujos
                zonas.pop(j)
                hubo = True
                j = i + 1
            else:
                j += 1
        i += 1
    return hubo


def _tinta(page, caja, trozos):
    """
    Lo que de verdad se ve de una imagen: muchas vienen recortadas (o con orilla transparente) y su caja tapa el texto
    de alrededor. Se dibuja la hoja en chico, se borra el texto que no es suyo y se mide lo que queda.
    """
    escala = 0.75
    pix = page.get_pixmap(matrix=_matriz(escala), alpha=False)
    m = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n].reshape(pix.height, pix.width, pix.n)
    oscuro = m.min(axis=2) < 246
    for t in trozos:
        oscuro[max(0, int((t.y0 - 3) * escala)):int((t.y1 + 3) * escala) + 1, max(0, int((t.x0 - 2) * escala)):int((t.x1 + 2) * escala) + 1] = False
    a, b, c, d = (int(v * escala) for v in caja)
    zona = oscuro[max(0, b):d + 1, max(0, a):c + 1]
    if not zona.any():
        return caja
    ys, xs = np.nonzero(zona.any(axis=1))[0], np.nonzero(zona.any(axis=0))[0]
    return (max(0, a) / escala + xs[0] / escala, max(0, b) / escala + ys[0] / escala,
            max(0, a) / escala + (xs[-1] + 1) / escala, max(0, b) / escala + (ys[-1] + 1) / escala)


def _matriz(escala):
    from deus_machina.nucleo.carga import fitz
    return fitz.Matrix(escala, escala)


def figuras(page, trozos, dibujos, todos=None):
    """
    (figuras, imágenes de fondo, lo que se sabe de la letra): las zonas de la hoja que son una figura entera y las de las
    imágenes que son fondo. todos: también el encabezado y el pie, que no son de ninguna figura.
    """
    ancho, alto = page.rect.width, page.rect.height
    hoja = _Hoja(trozos)
    prosa = [t for t in trozos if hoja.prosa(t)]
    zonas, fondos = [], []
    propios = {id(t) for t in trozos}
    ajenos = [t for t in (todos or trozos) if hoja.prosa(t) or id(t) not in propios]

    cabeza = max((t.y1 for t in ajenos if id(t) not in propios and t.y1 < alto * 0.2), default=0)
    pie = min((t.y0 for t in ajenos if id(t) not in propios and t.y0 > alto * 0.8), default=alto)

    def _visible(caja):
        encima = caja[1] < cabeza or caja[3] > pie or any(min(caja[2], t.x1) - max(caja[0], t.x0) > (t.x1 - t.x0) * 0.1 and caja[1] < (t.y0 + t.y1) / 2 < caja[3] for t in ajenos)
        return Zona(_tinta(page, caja, ajenos) if encima else caja)

    for info in page.get_image_info(xrefs=True):
        x0, y0, x1, y1 = info["bbox"]
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(ancho, x1), min(alto, y1)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        z = _visible((x0, y0, x1, y1))
        x0, y0, x1, y1 = z.caja
        encima = sum(z.tiene((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2) for t in prosa)
        z.imagenes.append(info)
        if encima and (not z.dibujos) or (x1 - x0) * (y1 - y0) > ancho * alto * FONDO and trozos:
            fondos.append(z)                        # tiene párrafos encima: es un fondo, y va detrás del texto
            continue
        z.datos = encima
        zonas.append(z)
    for caja, n in _racimos(dibujos.ricos, ancho, alto):
        if max(caja[2] - caja[0], caja[3] - caja[1]) < 16 or (caja[2] - caja[0]) * (caja[3] - caja[1]) > ancho * alto * 0.92:
            continue
        z = _visible(caja)
        z.dibujos = n
        if sum(z.tiene((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2) for t in prosa) >= 2:
            continue                                # un recuadro o adorno alrededor de texto
        zonas.append(z)
    _fundir(zonas, 1.0)
    _con_marcos(zonas, dibujos, prosa, ancho, alto)
    return zonas, fondos, hoja


def _con_marcos(zonas, dibujos, prosa, ancho, alto):
    """Le suma a cada figura los marcos, rellenos y rayas que la tocan, si no encierran párrafos."""
    if not zonas:
        return
    cajas = [c for c in dibujos.marcos + [r for r, _k in dibujos.rellenos] + [r for r, _k in dibujos.rayas]]
    prosas = np.array([[(t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2] for t in prosa]) if prosa else np.zeros((0, 2))

    def _con_prosa(c, m=0.0):
        return len(prosas) and bool(((prosas[:, 0] > c[0] - m) & (prosas[:, 0] < c[2] + m) & (prosas[:, 1] > c[1] - m)
                                     & (prosas[:, 1] < c[3] + m)).any())

    sueltas = [c for c in cajas if not _con_prosa(c) and (c[2] - c[0]) * (c[3] - c[1]) < ancho * alto * 0.8]
    for _vuelta in range(3):
        quedan = []
        for c in sueltas:
            for z in zonas:
                if c[0] < z.x1 + 3 and c[2] > z.x0 - 3 and c[1] < z.y1 + 3 and c[3] > z.y0 - 3:
                    nueva = (min(c[0], z.x0), min(c[1], z.y0), max(c[2], z.x1), max(c[3], z.y1))
                    if not _con_prosa(nueva) or _con_prosa(z.caja):
                        z.crecer(c)
                        z.dibujos += 1
                        break
            else:
                quedan.append(c)
        if len(quedan) == len(sueltas):
            break
        sueltas = quedan


def barras(dibujos, zonas, tablas, trozos, hoja, ancho, alto):
    """Gráficas hechas solo de rectángulos (de barras, mapas de cuadritos): varias cajas rellenas con poco texto encima."""
    ocupado = [z.caja for z in zonas] + [t.caja for t in tablas]
    cajas = [c for c, _k in dibujos.rellenos if not any(_solape(c, o) > 0.3 for o in ocupado)]
    nuevas = []
    for caja, n in _racimos(cajas, ancho, alto):
        if n < 6 or caja[2] - caja[0] < 40 or caja[3] - caja[1] < 30:
            continue
        z = Zona(caja)
        dentro = [t for t in trozos if z.tiene((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2)]
        texto = sum((t.x1 - t.x0) * (t.y1 - t.y0) for t in dentro)
        if texto > (caja[2] - caja[0]) * (caja[3] - caja[1]) * 0.2 or any(hoja.prosa(t) for t in dentro):
            continue
        z.dibujos = n
        nuevas.append(z)
    _con_marcos(nuevas, dibujos, [t for t in trozos if hoja.prosa(t)], ancho, alto)
    return nuevas


def armar(zonas, trozos, hoja, ancho):
    """
    Termina las figuras: les mete sus etiquetas, junta los paneles de una misma figura y las recorta para que no
    tapen el texto de alrededor. Devuelve las que valen la pena.
    """
    prosa = [t for t in trozos if hoja.prosa(t)]
    pies = [t for t in prosa if PIE_DE_FIGURA.match(t.texto)]
    _absorber(zonas, trozos, hoja)

    def _pie(z):
        """El pie que le toca a una figura: el primer párrafo que hay debajo de ella, si es un pie."""
        debajo = [(p.y0 - z.y1, p) for p in prosa if min(p.x1, z.x1) - max(p.x0, z.x0) > min(p.x1 - p.x0, z.x1 - z.x0) * 0.3
                  and p.y0 - z.y1 > -4]
        p = min(debajo, key=lambda k: k[0])[1] if debajo else None
        return p if p is not None and PIE_DE_FIGURA.match(p.texto) else None

    def _misma(a, b, junta):
        """Dos paneles son de la misma figura si están alineados, no hay texto entre ellos y no tienen cada uno su pie."""
        if not (a.dibujos or a.textos or b.dibujos or b.textos) and not pies:
            return False                                # dos fotos una junto a otra: cada una por su lado
        sobre_x = min(a.x1, b.x1) - max(a.x0, b.x0)
        sobre_y = min(a.y1, b.y1) - max(a.y0, b.y0)
        lado = sobre_y > min(a.y1 - a.y0, b.y1 - b.y0) * 0.5
        encima = sobre_x > min(a.x1 - a.x0, b.x1 - b.x0) * 0.5
        if not lado and not encima:
            return False
        for t in prosa:
            if junta[0] < (t.x0 + t.x1) / 2 < junta[2] and junta[1] < (t.y0 + t.y1) / 2 < junta[3]:
                return False
        pa, pb = _pie(a), _pie(b)
        return not (lado and pa is not None and pb is not None and pa is not pb and abs(pa.x0 - pb.x0) > 40)

    while _fundir(zonas, 45.0, _misma):
        _absorber(zonas, trozos, hoja)
    buenas = []
    for z in zonas:
        for t in prosa:                                 # que no se coma el renglón de arriba ni el de abajo
            if min(t.x1, z.x1) - max(t.x0, z.x0) <= 2:
                continue
            cy = (t.y0 + t.y1) / 2
            if cy > z.y1 - 1 or (t.y0 < z.y1 and cy > (z.y0 + z.y1) / 2 and not z.imagenes and t.y1 > z.y1):
                z.y1 = min(z.y1, t.y0)
            elif cy < z.y0 + 1:
                z.y0 = max(z.y0, t.y1)
        if z.x1 - z.x0 < 10 or z.y1 - z.y0 < 10 or not z.imagenes and max(z.x1 - z.x0, z.y1 - z.y0) < 18:
            continue
        # Lo que quedó dentro ya se ve en la imagen: que no salga otra vez como texto
        propios = {id(t) for t in z.textos}
        z.textos += [t for t in trozos if id(t) not in propios and _solape(t.caja, z.caja) > 0.7 and z.tiene((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2, 0)]
        buenas.append(z)
    return buenas


# ------------------------------------------------------------------------------
#   Fórmulas de varios pisos
# ------------------------------------------------------------------------------
def formulas(trozos, izq, der):
    """
    Las fórmulas de una columna que no caben en un renglón de texto (fracciones, raíces, matrices, sistemas): zonas que
    entran como imagen, con sus trozos en .textos. Las que van dentro de un párrafo se quedan como texto. También los
    letreros con letras encimadas (un logotipo hecho con texto): zonas de tipo «figura».
    """
    n = len(trozos)
    if n < 2:
        return []
    semillas, encimadas = set(), []
    for i, t in enumerate(trozos):
        if any(MATE_ALTA.search(f) for f in t.fuentes):
            semillas.add(i)
    orden = sorted(range(n), key=lambda i: trozos[i].y0)
    for a, i in enumerate(orden):
        t = trozos[i]
        for j in orden[a + 1:]:
            u = trozos[j]
            if u.y0 > t.y1 + t.tam * 0.2:
                break
            chico = min(t.tam, u.tam) < max(t.tam, u.tam) * 0.86
            comun = min(t.y1, u.y1) - max(t.y0, u.y0)
            hueco = max(t.x0 - u.x1, u.x0 - t.x1)
            if chico and hueco < 0 and max(t.tam, u.tam) * 0.62 < abs(t.base - u.base) < max(t.tam, u.tam) * 0.95:
                semillas.update((i, j))                 # el piso de abajo de una fracción, en letra chica
            if abs(t.base - u.base) > t.tam * 0.3 and comun > min(t.y1 - t.y0, u.y1 - u.y0) * 0.12 and hueco < 60:
                if not chico:
                    semillas.update((i, j))
                if hueco < 0 and comun > min(t.y1 - t.y0, u.y1 - u.y0) * 0.2 and max(t.tam, u.tam) > 12:
                    encimadas.append((i, j))
    ancho = max(1.0, der - izq)

    def _es_mate(t):
        return any(_MATE.search(f) for f in t.fuentes) or bool(_SIGNOS.search(t.texto))

    def _es_prosa(r):
        """Un renglón de párrafo: varias palabras de verdad (o una sola, sin nada de matemáticas)."""
        palabras = sum(p.lower() not in _FUNCIONES for t, e in r.tramos if not e[5] for p in _PALABRA.findall(t))
        if palabras >= 3:
            return True
        return palabras >= 1 and not any(_es_mate(t) for t in r.trozos) and r.x1 - r.x0 < ancho * 0.5 and "(" not in r.texto

    buenas = []
    filas = renglones(trozos)
    de_semilla = [any(id(t) in {id(trozos[i]) for i in semillas} for t in r.trozos) for r in filas] if semillas else []
    usados = set()
    cajas = [(min(t.y0 for t in r.trozos), max(t.y1 for t in r.trozos)) for r in filas]
    for k in range(len(filas)):
        if not semillas or not de_semilla[k] or k in usados or _es_prosa(filas[k]):
            continue
        dentro, y0, y1, sirve = {k}, *cajas[k], True
        creciendo = True
        while creciendo and sirve:
            creciendo = False
            for m, r in enumerate(filas):
                if m in dentro or m in usados:
                    continue
                a, b = cajas[m]
                comun = min(b, y1) - max(a, y0)
                encimado = comun > min(b - a, r.tam) * 0.12
                pegado = comun > -r.tam * 0.9 and (any(_es_mate(t) for t in r.trozos) or _NUMERO.match(r.texto) is not None)
                if not encimado and not pegado:
                    continue
                if _es_prosa(r):
                    if encimado:
                        sirve = False               # va dentro de un párrafo
                        break
                    continue
                dentro.add(m)
                y0, y1 = min(y0, a), max(y1, b)
                creciendo = True
        if not sirve or y1 - y0 > 260:
            continue
        textos = [t for m in dentro for t in filas[m].trozos]
        if not any(_es_mate(t) for t in textos):
            continue
        usados |= dentro
        z = Zona((min(t.x0 for t in textos), y0, max(t.x1 for t in textos), y1), "formula")
        z.textos = textos
        # Los símbolos grandes se salen de la caja de su letra
        ids = {id(t) for t in textos}
        techo = max((t.y1 for t in trozos if id(t) not in ids and t.y1 <= y0 + 2), default=y0 - 6)
        piso = min((t.y0 for t in trozos if id(t) not in ids and t.y0 >= y1 - 2), default=y1 + 6)
        z.y0, z.y1 = max(techo, y0 - 6), min(piso, y1 + 6)
        buenas.append(z)
    ya = {id(t) for z in buenas for t in z.textos}
    letreros = []
    for i, j in encimadas:
        t, u = trozos[i], trozos[j]
        if id(t) in ya or id(u) in ya or t.palabras > 4 or u.palabras > 4:
            continue
        z = next((z for z in letreros if any(q is t or q is u for q in z.textos)), None)
        if z is None:
            z = Zona(t.caja)
            letreros.append(z)
        for q in (t, u):
            if not any(q is v for v in z.textos):
                z.textos.append(q)
                z.crecer(q.caja)
    return buenas + letreros


# ------------------------------------------------------------------------------
#   Tablas
# ------------------------------------------------------------------------------
class Celda:
    __slots__ = ("fila", "columna", "alto", "ancho", "caja", "trozos", "color")

    def __init__(self, fila, columna, alto, ancho, caja):
        self.fila, self.columna, self.alto, self.ancho, self.caja = fila, columna, alto, ancho, caja
        self.trozos, self.color = [], None


def _separar(c, xs):
    """Una celda que parece combinada pero lleva un texto en cada columna (sin línea entre ellas): son varias."""
    if c.ancho < 2 or len(c.trozos) < 2:
        return [c]
    partes = [Celda(c.fila, c.columna + k, c.alto, 1, (xs[c.columna + k], c.caja[1], xs[c.columna + k + 1], c.caja[3])) for k in range(c.ancho)]
    for t in c.trozos:
        p = next((p for p in partes if p.caja[0] - 2 <= t.x0 and t.x1 <= p.caja[2] + 2), None)
        if p is None:
            return [c]
        p.trozos.append(t)
    return partes if sum(bool(p.trozos) for p in partes) > 1 else [c]


def _pos(bordes, v):
    return min(range(len(bordes)), key=lambda k: abs(bordes[k] - v))


def tablas(page, trozos, dibujos, zonas):
    """Las tablas con rejilla: Zona(tipo "tabla") con .datos = (bordes en x, bordes en y, [Celda]). Sin las que son figuras."""
    if not dibujos.parece_tabla(zonas):
        return []
    try:
        # use_layout=False: PyMuPDF 2 pasa las tablas por una IA que descarta las que no reconoce (y tarda más).
        # Primero solo con las líneas; los rellenos de color confunden, y quedan para las tablas que no tienen otra cosa
        encontradas = list(page.find_tables(strategy="lines_strict", use_layout=False).tables)
        sueltos = [r for r, _k in dibujos.rellenos if not any(_solape(r, t.bbox) > 0.5 for t in encontradas)
                   and not any(_solape(r, z.caja) > 0.5 for z in zonas)]
        if not encontradas or len(sueltos) >= 6:
            encontradas += [t for t in page.find_tables(use_layout=False).tables
                            if not any(_solape(t.bbox, o.bbox) > 0.1 for o in encontradas)]
    except Exception as e:
        print(f"[PDF a Word] Sin tablas en esta página: {e}")
        return []
    salida = []
    for t in encontradas:
        caja = tuple(t.bbox)
        if any(_solape(caja, z.caja) > 0.25 for z in zonas):
            continue
        cajas = sorted({tuple(round(v, 1) for v in c) for fila in t.rows for c in fila.cells if c})
        if len(cajas) < 4:
            continue

        def _bordes(valores):
            juntos = []
            for v in sorted(valores):
                if not juntos or v - juntos[-1][-1] > 3:
                    juntos.append([v])
                else:
                    juntos[-1].append(v)
            return [statistics.mean(g) for g in juntos]

        xs, ys = _bordes([c[0] for c in cajas] + [c[2] for c in cajas]), _bordes([c[1] for c in cajas] + [c[3] for c in cajas])
        # Columnas de menos de 8 puntos: la orilla del color de una celda, no una columna
        for bordes in (xs, ys):
            k = 0
            while k < len(bordes) - 1:
                if bordes[k + 1] - bordes[k] < (8 if bordes is xs else 5) and len(bordes) > 2:
                    bordes.pop(k + 1 if k == 0 else k)
                else:
                    k += 1
        if len(xs) < 2 or len(ys) < 2 or len(xs) == len(ys) == 2:
            continue
        celdas, ocupadas = [], set()
        for c in sorted(cajas, key=lambda c: (c[1], c[0])):
            i0, i1, j0, j1 = _pos(ys, c[1]), _pos(ys, c[3]), _pos(xs, c[0]), _pos(xs, c[2])
            lugares = {(i, j) for i in range(i0, i1) for j in range(j0, j1)}
            if not lugares or lugares & ocupadas:
                continue
            ocupadas |= lugares
            celdas.append(Celda(i0, j0, i1 - i0, j1 - j0, c))
        z = Zona(caja, "tabla", (xs, ys, celdas))
        for t_ in trozos:
            cx, cy = (t_.x0 + t_.x1) / 2, (t_.y0 + t_.y1) / 2
            for c in celdas:
                if c.caja[0] - 1 <= cx <= c.caja[2] + 1 and c.caja[1] - 1 <= cy <= c.caja[3] + 1:
                    c.trozos.append(t_)
                    z.textos.append(t_)
                    break
        celdas[:] = [n for c in celdas for n in _separar(c, xs)]
        llenas = sum(bool(c.trozos) for c in celdas)
        if llenas < 2 or llenas < len(celdas) * 0.25:
            continue
        colores = {}
        for r, color in dibujos.rayas:
            if caja[0] - 2 <= r[0] and r[2] <= caja[2] + 2 and caja[1] - 2 <= r[1] and r[3] <= caja[3] + 2 and color:
                colores[tuple(color)] = colores.get(tuple(color), 0) + 1
        z.borde = max(colores, key=colores.get) if colores else None
        for c in celdas:
            for r, color in dibujos.rellenos:
                ancho, alto = min(r[2], c.caja[2]) - max(r[0], c.caja[0]), min(r[3], c.caja[3]) - max(r[1], c.caja[1])
                if ancho > 0 and alto > 0 and ancho * alto > (c.caja[2] - c.caja[0]) * (c.caja[3] - c.caja[1]) * 0.65:
                    c.color = color
        salida.append(z)
    return salida


def filas_de_texto(zona):
    """La tabla como listas de texto (para Markdown y para quien no necesite el formato)."""
    xs, ys, celdas = zona.datos
    filas = [["" for _ in range(len(xs) - 1)] for _ in range(len(ys) - 1)]
    for c in celdas:
        texto = " ".join(limpio(t.texto).strip() for t in sorted(c.trozos, key=lambda t: (round(t.base / 3), t.x0)))
        filas[c.fila][c.columna] = " ".join(texto.split())
    return filas


__all__ = ["Zona", "Dibujos", "Celda", "figuras", "barras", "armar", "formulas", "tablas", "filas_de_texto", "FONDO", "Trozo"]
