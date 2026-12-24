# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
El texto de un documento, ordenado: títulos, párrafos, listas y tablas, para guardarlo en Word (.docx) o Markdown (.md).
Sirve igual para lo que lee el OCR (renglones con su caja) y para el texto que ya trae un PDF.

  · Las columnas, los párrafos y las tablas salen de maqueta.py (la misma lectura que usa "PDF a Word").
  · Un título se reconoce por su letra: más grande que la del texto, en negrita, o con número y otra letra.
  · Un párrafo que sigue en la otra columna o en la otra hoja se junta: sale entero, como se escribió.
  · Lo que se repite arriba y abajo de cada hoja (encabezados, números de página) no se copia.
"""
import re
import statistics
from types import SimpleNamespace

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios import maqueta
from deus_machina.servicios.maqueta import PIE_DE_FIGURA, VINETA, limpio

TITULO, SUBTITULO, APARTADO = "titulo", "subtitulo", "apartado"
PARRAFO, LISTA, TABLA, NOTA = "parrafo", "lista", "tabla", "nota"
TITULOS = (TITULO, SUBTITULO, APARTADO)
_SOLO_PUNTO = re.compile(r"^\s*[•·●▪■◦‣○□➢✓–—*-]\s+")
_NUMERADO = re.compile(r"^\s*(?:\d{1,2}|[A-Z]|[IVX]{1,5})(\.\d{1,2})*\.?\s+\S")
_DE_TITULO = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\.?\s+[A-ZÁÉÍÓÚÑ¿¡]")
_LIGA = re.compile(r"\w@\w|://|^\S+\.\w{2,4}(/\S*)?$")
_TERMINA = re.compile(r"[.!?:;…][\"'»”’)\]]*\s*$")
_ALTOS = str.maketrans("0123456789+-−=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿ")
_BAJOS = str.maketrans("0123456789+-−=()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎")


class Bloque(tuple):
    """
    (tipo, texto). tramos: el texto con su formato [(texto, estilo)]. Si es una tabla, filas: el texto de cada celda, y
    juntas: las que ocupan varias [(fila, columna, alto, ancho)].
    """
    def __new__(cls, tipo, texto, tramos=None, filas=None, juntas=()):
        b = super().__new__(cls, (tipo, texto))
        b.tramos, b.filas, b.juntas = tramos, filas, juntas
        return b


# ------------------------------------------------------------------------------
#   Lo que entrega el OCR
# ------------------------------------------------------------------------------
def _inclinacion(lineas):
    """Cuánto sube o baja cada píxel hacia la derecha: la pendiente de los renglones largos (0 si la hoja está derecha)."""
    pares = []
    for l in lineas:
        (x0, y0), (x1, y1) = l[1][0], l[1][1]
        if x1 - x0 > 8 * abs(l[1][3][1] - y0) and abs(y1 - y0) < (x1 - x0) * 0.09:         # hasta unos 5 grados
            pares.append(((y1 - y0) / (x1 - x0), x1 - x0))
    if len(pares) < 3:
        return 0.0
    pares.sort()
    mitad, van = sum(p for _v, p in pares) / 2, 0
    return next(v for v, p in pares if (van := van + p) >= mitad)


def renglones_de_cajas(lineas):
    """
    Lo que entrega el OCR [(texto, polígono, …)] -> [(texto, x0, y0, x1, y1)]. Si la hoja se escaneó un poco chueca,
    las posiciones se enderezan: si no, un renglón de una columna cae a la altura de otro.
    """
    salida = []
    m = _inclinacion(lineas)
    if abs(m) > 0.001:
        lineas = [(l[0], [(x + m * y, y - m * x) for x, y in l[1]]) for l in lineas]
    for l in lineas:
        texto = " ".join(str(l[0]).split())
        if not texto:
            continue
        xs, ys = [p[0] for p in l[1]], [p[1] for p in l[1]]
        salida.append((texto, min(xs), min(ys), max(xs), max(ys)))
    return salida


def a_texto(lineas):
    """
    Los renglones del OCR, ya en orden de lectura, como texto simple: lo que está a la misma altura (el "1." y su texto,
    las casillas de una tabla) va en el mismo renglón.
    """
    salida, antes = [], None
    for texto, x0, y0, x1, y1 in renglones_de_cajas(lineas):
        if antes:
            alto = min(antes[3] - antes[1], y1 - y0) or 1
            if min(antes[3], y1) - max(antes[1], y0) > alto * 0.5 and x0 - antes[2] >= -alto:
                salida[-1] += ("\t" if x0 - antes[2] > alto * 4 else " ") + texto
                antes = (antes[0], y0, x1, y1)
                continue
        salida.append(texto)
        antes = (x0, y0, x1, y1)
    return "\n".join(salida)


class HojaLeida:
    """Una hoja por ordenar: lo que leyó el OCR (sin página) o una página de PDF con texto."""
    def __init__(self, numero, ancho, alto, trozos, indice=None):
        self.numero, self.ancho, self.alto, self.trozos, self.indice = numero, ancho, alto, trozos, indice


def hoja_de_ocr(numero, renglones, escala=None, tamano=None):
    """
    Los renglones del OCR como HojaLeida, en puntos. escala: puntos por píxel (si no se sabe, la que deja la letra
    normal en 10 puntos); tamano: (ancho, alto) de la imagen en píxeles.
    """
    if not renglones:
        return HojaLeida(numero, 595, 842, [])
    if escala is None:
        escala = 10.0 / (statistics.median(max(1.0, r[4] - r[2]) for r in renglones) * 0.78)
    puntos = [(r[0], *(v * escala for v in r[1:5])) for r in renglones]
    ancho, alto = tamano or (max(r[3] for r in renglones), max(r[4] for r in renglones))
    return HojaLeida(numero, ancho * escala, alto * escala, maqueta.trozos_de_ocr(puntos))


def hoja_de_pagina(numero, pagina, indice=None):
    """Una página de PDF con texto como HojaLeida (con el candado de PDF puesto)."""
    trozos = maqueta.trozos_de_pagina(pagina)
    return HojaLeida(numero, pagina.rect.width, pagina.rect.height, trozos, indice)


# ------------------------------------------------------------------------------
#   De hojas a bloques
# ------------------------------------------------------------------------------
class _Normal:
    """La letra del texto corrido del documento: con ella se comparan los títulos."""
    def __init__(self, parrafos):
        tamanos, familias, negritas, total = {}, {}, 0, 1
        for p in parrafos:
            letras = len(p.texto.strip())
            peso = letras if len(p.renglones) > 1 or letras > 60 else letras * 0.3
            tamanos[round(p.tam * 2) / 2] = tamanos.get(round(p.tam * 2) / 2, 0) + peso
            familias[p.familia] = familias.get(p.familia, 0) + peso
            negritas += letras if p.negrita else 0
            total += letras
        self.tam = max(tamanos, key=tamanos.get) if tamanos else 10.0
        self.familia = max(familias, key=familias.get) if familias else ""
        self.en_negrita = negritas > total * 0.5


def _tipo(p, normal, ocr):
    texto = p.texto.replace("\t", " ").strip()
    letras = sum(c.isalpha() for c in texto)
    veces = p.tam / normal.tam
    numero = _NUMERADO.match(texto)
    corto = len(texto) <= 140 and len(p.renglones) <= 3 and letras >= 3 and not _LIGA.search(texto) and (
        not texto.endswith((".", ",", ";", ":")) or bool(numero and p.negrita and texto.endswith((".", ":"))))
    largo = 130 if numero else 100
    if corto and not PIE_DE_FIGURA.match(texto) and not _SOLO_PUNTO.match(texto):
        if veces >= 1.55:
            return TITULO
        distinta = p.familia != normal.familia or all(e[1] for t, e in p.tramos if t.strip())
        if veces >= (1.22 if ocr else 1.12) or not normal.en_negrita and p.negrita and veces > 0.93 and len(texto) <= largo and len(p.renglones) < 3 \
                or numero and distinta and veces > 0.9 and len(texto) <= largo and len(p.renglones) < 3 and not ocr:
            return APARTADO if numero and numero.group(1) else SUBTITULO
    if VINETA.match(texto):
        return LISTA
    return NOTA if veces < 0.93 and not PIE_DE_FIGURA.match(texto) else PARRAFO


def _texto(tramos):
    """El texto corrido: los exponentes y subíndices con sus propios signos (km s⁻¹, H₂O) si existen."""
    partes = []
    for texto, e in tramos:
        if e[5] and texto.strip():
            tabla = _ALTOS if e[5] == "sup" else _BAJOS
            nuevo = texto.translate(tabla)
            texto = nuevo if all(a != b or a in " ,." for a, b in zip(texto, nuevo)) else texto
        partes.append(texto)
    return re.sub(r" {2,}", " ", "".join(partes)).strip()


def _de_figura(zona):
    """Lo escrito dentro de una figura: solo si dice algo (un diagrama); los números de los ejes no."""
    if sum(t.palabras >= 3 for t in zona.textos) < 2:
        return None
    filas = maqueta.renglones([t for t in zona.textos if not t.girado])
    texto = " · ".join(limpio(r.texto).replace("\t", " · ").strip() for r in filas)
    return Bloque(PARRAFO, f"[Figura: {texto}]")


def ordenar(hojas, abrir=None, avisar=None):
    """
    [HojaLeida] -> [(número, [Bloque])]. abrir(índice) -> la página de PDF, para ver sus figuras y tablas (se llama con
    el candado puesto); avisar(n, total): avance.
    """
    from deus_machina.nucleo.carga import candado_pdf
    from deus_machina.servicios import maqueta_figuras, pdf_word
    listas, repetidos, margenes, palabras = maqueta.preparar([(h.ancho, h.alto, h.trozos) for h in hojas])
    piezas = []                     # por hoja: [columna de [Parrafo | Bloque]]
    for n, (h, trozos) in enumerate(zip(hojas, listas)):
        columnas = []
        if trozos:
            with candado_pdf:
                pagina = abrir(h.indice) if h.indice is not None and abrir else SimpleNamespace(rect=fitz.Rect(0, 0, h.ancho, h.alto))
                hecha = pdf_word.analizar(pagina, trozos, repetidos[n], palabras, margenes[n])
                pagina = None
            for b in hecha.bandas:
                for _x0, _x1, es in b.columnas:
                    columna = []
                    for e in es:
                        if isinstance(e, maqueta.Parrafo):
                            columna.append((e, hecha.tipo == "ocr"))
                        elif e.tipo == "tabla":
                            filas = maqueta_figuras.filas_de_texto(e)
                            columna.append((Bloque(TABLA, "\n".join(" | ".join(f) for f in filas), filas=filas,
                                                   juntas=[(c.fila, c.columna, c.alto, c.ancho) for c in e.datos[2] if c.alto * c.ancho > 1]), False))
                        elif e.tipo == "formula":
                            texto = " ".join(limpio(r.texto).replace("\t", " ") for r in maqueta.renglones(e.textos))
                            columna.append((Bloque(PARRAFO, texto), False))
                        else:
                            figura = _de_figura(e)
                            if figura:
                                columna.append((figura, False))
                    if columna:
                        columnas.append(_tablas_leidas(columna) if hecha.tipo == "ocr" else columna)
        piezas.append(columnas)
        if avisar:
            avisar(n + 1, len(hojas))
    parrafos = [e for columnas in piezas for c in columnas for e, _ocr in c if isinstance(e, maqueta.Parrafo)]
    normal = _Normal(parrafos)
    tipos = {id(e): _tipo(e, normal, ocr) for columnas in piezas for c in columnas for e, ocr in c if isinstance(e, maqueta.Parrafo)}
    for columnas in piezas:
        for c in columnas:
            _titulos_por_numero(c, tipos)
            _titulos_largos(c, tipos, palabras)
    _seguir(piezas, tipos, palabras)
    salida = []
    for h, columnas in zip(hojas, piezas):
        bloques_ = []
        for c in columnas:
            for e, _ocr in c:
                if isinstance(e, Bloque):
                    bloques_.append(e)
                else:
                    tipo = tipos[id(e)]
                    texto = _texto(e.tramos)
                    if texto:
                        bloques_.append(Bloque(tipo, re.sub(r"\s+", " ", texto) if tipo in TITULOS else texto, e.tramos))
        salida.append((h.numero, bloques_))
    return salida


def _tablas_leidas(columna):
    """En una hoja leída con OCR no hay rayas que mirar: tres renglones seguidos con las mismas casillas son una tabla."""
    salida, tanda = [], []

    def _cerrar():
        if len(tanda) >= 3:
            filas = [[limpio(c).strip() for c in e.texto.split("\t")] for e, _o in tanda]
            salida.append((Bloque(TABLA, "\n".join(" | ".join(f) for f in filas), filas=filas), False))
        else:
            salida.extend(tanda)
        tanda.clear()

    for par in columna:
        e = par[0]
        casillas = e.texto.count("\t") if isinstance(e, maqueta.Parrafo) and len(e.renglones) == 1 and not VINETA.match(e.texto) else 0
        if not casillas or tanda and (casillas != tanda[-1][0].texto.count("\t") or e.y0 - tanda[-1][0].y1 > e.tam * 3):
            _cerrar()
        if casillas:
            tanda.append(par)
        else:
            salida.append(par)
    _cerrar()
    return salida


def _titulos_por_numero(columna, tipos):
    """
    En una hoja leída con OCR no se sabe qué está en negrita: "2.1. Datos" suelto en su renglón, con texto corrido (o su
    propio 2.1.1) debajo, es un título; seguido de "2.2. Otra cosa" es una lista.
    """
    for (e, ocr), (sigue, _o) in zip(columna, columna[1:]):
        if not ocr or not isinstance(e, maqueta.Parrafo) or not isinstance(sigue, maqueta.Parrafo) or len(e.renglones) > 1:
            continue
        texto = e.texto.replace("\t", " ").strip()
        m = _DE_TITULO.match(texto)
        if not m or tipos[id(e)] in TITULOS or len(texto) > 80 or texto.endswith((".", ",", ";", ":")) or _LIGA.search(texto):
            continue
        debajo = _DE_TITULO.match(sigue.texto.replace("\t", " ").strip())
        if debajo.group(1).startswith(m.group(1) + ".") if debajo else len(sigue.renglones) > 2 and not VINETA.match(sigue.texto):
            tipos[id(e)] = APARTADO if "." in m.group(1) else SUBTITULO


def _titulos_largos(columna, tipos, palabras):
    """Un título de dos o tres renglones centrados es uno solo."""
    k = 0
    while k + 1 < len(columna):
        a, b = columna[k][0], columna[k + 1][0]
        if isinstance(a, maqueta.Parrafo) and isinstance(b, maqueta.Parrafo) and tipos[id(a)] == tipos[id(b)] and tipos[id(a)] in TITULOS \
                and abs(a.tam - b.tam) < 0.3 and b.bases[0] - a.bases[-1] < a.tam * 1.5 and not _NUMERADO.match(b.texto):
            maqueta._unir(a, b, False, palabras)
            a.bases, a.renglones = a.bases + b.bases, a.renglones + b.renglones
            columna.pop(k + 1)
        else:
            k += 1


def _seguir(piezas, tipos, palabras):
    """El párrafo que se corta al final de una columna (o de una hoja) y sigue en la siguiente: se junta en uno."""
    seguidas = [c for columnas in piezas for c in columnas]
    for a, b in zip(seguidas, seguidas[1:]):
        fin = next((e for e, _o in reversed(a) if isinstance(e, maqueta.Parrafo) and tipos[id(e)] != NOTA
                    and not PIE_DE_FIGURA.match(e.texto)), None)
        k = next((i for i, (e, _o) in enumerate(b) if isinstance(e, maqueta.Parrafo) and tipos[id(e)] != NOTA
                  and not PIE_DE_FIGURA.match(e.texto)), None)
        if fin is None or k is None:
            continue
        sigue = b[k][0]
        if tipos[id(fin)] not in (PARRAFO, LISTA) or tipos[id(sigue)] != PARRAFO or abs(fin.tam - sigue.tam) > fin.tam * 0.1:
            continue
        cortado = re.search(r"[^\W\d_]-\s*$", fin.texto)
        inicio = sigue.texto.lstrip()[:1]
        if not cortado and (_TERMINA.search(fin.texto) or not (inicio.islower() or inicio.isdigit() or inicio in "(“«\"")):
            continue
        maqueta._unir(fin, sigue, False, palabras)
        fin.renglones = fin.renglones + sigue.renglones
        b[k:k + 1] = []
        if not b:                       # esa columna se acabó: el párrafo puede seguir en la que viene
            b.append((fin, False))
            a[:] = [x for x in a if x[0] is not fin]


def bloques(renglones, tamano=None):
    """[(tipo, texto)] de lo que leyó el OCR en una imagen: títulos, elementos de lista y párrafos."""
    return ordenar([hoja_de_ocr(1, renglones, tamano=tamano)])[0][1] if renglones else []


# ------------------------------------------------------------------------------
#   Escribir
# ------------------------------------------------------------------------------
_NIVEL = {TITULO: "##", SUBTITULO: "###", APARTADO: "####"}


def a_markdown(paginas, titulo=None):
    """paginas: [(número, [(tipo, texto)])]. Dónde empieza cada página va en un comentario, que no se ve al leerlo."""
    partes = [f"# {titulo}\n"] if titulo else []
    for numero, contenido in paginas:
        if len(paginas) > 1 or numero != 1:
            partes.append(f"<!-- Página {numero} -->\n")
        lista = False                               # los puntos de una lista van pegados; lo demás, con un renglón en medio
        for b in contenido:
            tipo, texto = b[0], b[1].replace("\t", " ")
            punto = tipo == LISTA and bool(_SOLO_PUNTO.match(texto))
            if lista and not punto:
                partes.append("")
            lista = punto
            filas = getattr(b, "filas", None)
            if filas:
                celdas = [[c.replace("|", "\\|").replace("\n", " ") or " " for c in f] for f in filas]
                celdas.insert(1, ["---"] * len(celdas[0]))
                partes.append("\n".join("| " + " | ".join(f) + " |" for f in celdas) + "\n")
            elif tipo in TITULOS:
                partes.append(f"{_NIVEL[tipo]} {texto}\n")
            elif tipo == LISTA:
                partes.append("- " + _SOLO_PUNTO.sub("", texto) if punto else texto + "\n")
            else:
                partes.append(texto.replace("\n", "  \n") + "\n")
        if lista:
            partes.append("")
    return re.sub(r"\n{3,}", "\n\n", "\n".join(partes)).strip() + "\n"


def a_word(paginas, ruta, titulo=None):
    """El mismo contenido en un .docx editable y corrido: títulos con los estilos de Word, listas, tablas y párrafos enteros."""
    from docx import Document
    from docx.shared import Pt, RGBColor
    doc = Document()
    if titulo:
        doc.core_properties.title = limpio(titulo)[:250]
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    for nombre in ("Heading 1", "Heading 2", "Heading 3"):
        doc.styles[nombre].font.color.rgb = RGBColor(0x1F, 0x1F, 0x1F)
    for _numero, contenido in paginas:
        for b in contenido:
            tipo, texto = b[0], limpio(b[1])
            tramos, filas = getattr(b, "tramos", None), getattr(b, "filas", None)
            if filas:
                tabla = doc.add_table(rows=len(filas), cols=len(filas[0]), style="Table Grid")
                for i, fila in enumerate(filas):
                    for j, celda in enumerate(fila):
                        p = tabla.cell(i, j).paragraphs[0]
                        p.paragraph_format.space_after = Pt(0)
                        p.add_run(limpio(celda)).font.size = Pt(9 if len(fila) > 5 else 10)
                for i, j, alto, ancho in b.juntas:
                    hecha = tabla.cell(i, j).merge(tabla.cell(i + alto - 1, j + ancho - 1))
                    for sobra in hecha.paragraphs[1:]:              # python-docx junta también los párrafos vacíos
                        sobra._p.getparent().remove(sobra._p)
                doc.add_paragraph().paragraph_format.space_after = Pt(0)
            elif tipo in TITULOS:
                doc.add_heading(texto.replace("\t", " "), level=TITULOS.index(tipo) + 1)
            else:
                punto = tipo == LISTA and _SOLO_PUNTO.match(texto.replace("\t", " "))
                p = doc.add_paragraph(style="List Bullet" if punto else None)
                _escribir(p, tramos or [(texto, None)], bool(punto), Pt(9) if tipo == NOTA else None)
    doc.save(ruta)
    return ruta


def _escribir(p, tramos, sin_punto, tamano):
    """Los tramos con su negrita, cursiva, exponentes y subíndices."""
    quitar = len(_SOLO_PUNTO.match("".join(t for t, _e in tramos).replace("\t", " ")).group(0)) if sin_punto else 0
    pegado = " "                        # sin espacios al empezar ni dobles entre un tramo y otro
    for texto, e in tramos:
        fuera = min(quitar, len(texto))
        quitar -= fuera
        texto = re.sub(r" {2,}", " ", limpio(texto[fuera:]))
        if pegado.endswith(" "):
            texto = texto.lstrip(" ")
        if not texto:
            continue
        pegado = texto
        r = p.add_run(texto)
        if e:
            r.bold, r.italic = e[0] or None, e[1] or None
            if e[5]:
                setattr(r.font, "superscript" if e[5] == "sup" else "subscript", True)
        if tamano:
            r.font.size = tamano
