# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Capa de texto invisible para un PDF escaneado: cada palabra queda justo encima de donde se ve, y al
arrastrar el ratón la selección corre de corrido, renglón por renglón.

Cómo se escribe (como Tesseract y OCRmyPDF):
  · La página original NO se toca: se le agrega un bloque de texto aparte, encima.
  · Los renglones van en orden de lectura (ver orden_lectura.py): los visores seleccionan lo que hay
    entre el inicio y el fin EN ESE ORDEN, así que si dos zonas se intercalan, la selección brinca.
  · Un solo bloque BT…ET con operadores válidos dentro: un Tm por renglón (su posición y giro) y,
    por palabra, Td para llegar a su sitio y Tz para que mida justo lo que mide en la imagen.
    (Antes cada palabra llevaba un "cm" dentro del bloque de texto: la norma no lo permite y Acrobat,
    que hoy usa también Edge, lo ignora y dejaba las palabras encimadas: la selección se volvía loca.)
  · Entre palabra y palabra va un espacio de verdad que cubre el hueco: al copiar salen separadas.
  · La fuente es "sin letras" (fuente_invisible.py): sirve para cualquier idioma y no dibuja nada.
  · Las coordenadas pasan de la imagen a la página con el giro (/Rotate) y el recorte en cuenta.
"""
import math
import unicodedata

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios.ocr import fuente_invisible as fi

NOMBRE = "DMTOCR"                               # nombre de la fuente en los recursos de la página
PARTE_UTIL = 0.86                               # del alto de la caja del renglón, cuánto ocupa la letra
VERTICAL = 1.5                                  # una caja así de alta respecto a su ancho es un renglón de arriba abajo
SOBRE, BAJO = fi.ASCENSO / fi.UNIDADES, -fi.DESCENSO / fi.UNIDADES     # 0.8 y 0.2 del tamaño de letra
AVANCE = fi.ANCHO / fi.UNIDADES                 # cada carácter avanza medio tamaño de letra (antes de Tz)
TZ_MIN, TZ_MAX = 1.0, 100000.0
# El espacio entre palabras nunca mide menos que esto (en tamaños de letra), aunque las cajas del motor se
# toquen: un espacio de ancho casi cero algunos visores lo tiran y las palabras salen pegadas al copiar
ESPACIO_MIN = 0.12


def _sin_espacios(texto):
    return "".join(texto.split())


def _palabras_validas(texto, palabras):
    """Las cajas por palabra solo se usan si juntas dicen lo mismo que el renglón."""
    return bool(palabras) and _sin_espacios("".join(p[0] for p in palabras)) == _sin_espacios(texto)


def _de_arriba_abajo(poli):
    """
    Renglón que se lee de arriba hacia abajo (texto girado un cuarto con el reloj): las esquinas de la
    imagen pasan a ser las del texto. Arriba-izquierda del texto = arriba-derecha de la imagen, etc.
    """
    return [poli[1], poli[2], poli[3], poli[0]]


def es_vertical(texto, poli):
    """Un renglón de varias letras cuya caja es mucho más alta que ancha."""
    if len(_sin_espacios(texto)) < 3 or len(poli) != 4:
        return False
    ancho = math.dist(poli[0], poli[1])
    alto = math.dist(poli[0], poli[3])
    return alto > VERTICAL * ancho


def limpiar(texto):
    """Lo que de verdad se escribe: sin caracteres de control; lo que no cabe en UTF-16 de 2 bytes, como '?'."""
    salida = []
    for c in texto:
        if unicodedata.category(c) in ("Cc", "Cs"):
            continue
        salida.append(c if ord(c) <= 0xFFFF else "?")
    return "".join(salida)


def _hex(texto):
    return "".join(f"{ord(c):04X}" for c in texto)


def _n(v):
    """Número corto para el contenido del PDF (sin notación científica)."""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


# ------------------------------------------------------------------------------
#   La página: fuente en sus recursos y el bloque de texto al final de su contenido
# ------------------------------------------------------------------------------
def _fuente_del_documento(doc):
    """El xref de la fuente sin letras en este documento: se crea una vez y la comparten todas las páginas."""
    xref = getattr(doc, "_dmt_fuente_ocr", None)
    if xref is None:
        xref = fi.crear_en(doc)
        doc._dmt_fuente_ocr = xref
    return xref


def _heredado(doc, xref, clave):
    """El valor de 'clave' que la página hereda de sus antecesores en el árbol de páginas (o None)."""
    vistos = set()
    while xref and xref not in vistos:
        vistos.add(xref)
        tipo, valor = doc.xref_get_key(xref, "Parent")
        if tipo != "xref":
            return None
        xref = int(valor.split()[0])
        tipo, valor = doc.xref_get_key(xref, clave)
        if tipo != "null":
            return valor
    return None


def _poner_fuente(doc, page, xref_fuente):
    """Agrega /DMTOCR a /Resources /Font de la página, sin perder nada de lo que ya tenía (o heredaba)."""
    ref = f"{xref_fuente} 0 R"
    tipo, valor = doc.xref_get_key(page.xref, "Resources")
    if tipo == "null":
        doc.xref_set_key(page.xref, "Resources", _heredado(doc, page.xref, "Resources") or "<<>>")
        tipo, valor = doc.xref_get_key(page.xref, "Resources")
    dueno, ruta = (int(valor.split()[0]), "") if tipo == "xref" else (page.xref, "Resources/")
    tipo_f, valor_f = doc.xref_get_key(dueno, ruta + "Font")
    if tipo_f == "xref":
        doc.xref_set_key(int(valor_f.split()[0]), NOMBRE, ref)
    elif tipo_f == "dict":
        doc.xref_set_key(dueno, ruta + "Font/" + NOMBRE, ref)
    else:
        doc.xref_set_key(dueno, ruta + "Font", f"<</{NOMBRE} {ref}>>")


def _agregar_contenido(doc, page, datos):
    """El bloque de texto como un stream más de /Contents, al final (encima de todo)."""
    page.wrap_contents()            # lo que la página dejó a medias (una escala abierta) no nos afecta
    nuevo = fi._stream(doc, datos)
    tipo, valor = doc.xref_get_key(page.xref, "Contents")
    if tipo == "xref":
        actual = int(valor.split()[0])
        if doc.xref_is_stream(actual):
            doc.xref_set_key(page.xref, "Contents", f"[{actual} 0 R {nuevo} 0 R]")
        else:                       # un arreglo guardado como objeto aparte
            arreglo = doc.xref_object(actual, compressed=True).strip()
            doc.update_object(actual, arreglo[:-1].rstrip() + f" {nuevo} 0 R]")
    elif tipo == "array":
        doc.xref_set_key(page.xref, "Contents", valor.strip()[:-1].rstrip() + f" {nuevo} 0 R]")
    else:
        doc.xref_set_key(page.xref, "Contents", f"[{nuevo} 0 R]")


# ------------------------------------------------------------------------------
#   La capa
# ------------------------------------------------------------------------------
def _trozos(texto, palabras, u, abajo_izq, largo, punto):
    """(palabra, inicio, fin) medidos sobre la línea base del renglón, en orden."""
    if not _palabras_validas(texto, palabras):
        return [(texto.strip(), 0.0, largo)]
    trozos = []
    for palabra, caja in palabras:
        t0 = (punto(caja[3]) - abajo_izq) * u
        t1 = (punto(caja[2]) - abajo_izq) * u
        partes = palabra.split()
        if len(partes) < 2:
            trozos.append((palabra.strip(), t0, t1))
            continue
        # El motor juntó varias palabras en una caja: se reparte según las letras de cada una
        letras = sum(len(x) for x in partes) + len(partes) - 1
        paso, x = (t1 - t0) / letras, t0
        for parte in partes:
            trozos.append((parte, x, x + paso * len(parte)))
            x += paso * (len(parte) + 1)
    return trozos


def capa_de_texto(page, lineas, escala, visible=False):
    """
    Escribe sobre 'page' el texto invisible de 'lineas' = [(texto, polígono, [(palabra, polígono)], ...)],
    en ese orden (el de lectura), con los polígonos en píxeles de la imagen que se sacó de la página a
    'escala' px por punto. Devuelve las palabras escritas: [(texto, x0, y0, x1, y1)] en las coordenadas sin
    giro de la página, que son las que da PyMuPDF al leer el texto (get_text), para comprobar después que
    quedaron en su sitio. visible=True además dibuja en rojo la caja de cada palabra (solo para revisarla).
    """
    doc = page.parent
    desgirar = page.derotation_matrix       # de "como se ve" a las coordenadas sin giro
    alto_pdf = page.mediabox_size.y
    recorte = page.cropbox_position

    def _punto(xy):
        return fitz.Point(xy[0] / escala, xy[1] / escala) * desgirar

    def _pdf(p):                            # coordenadas sin giro -> espacio del PDF (y hacia arriba)
        return p.x + recorte.x, alto_pdf - p.y - recorte.y

    contenido = ["q", "BT", "3 Tr"]
    escritas, cajas = [], []
    for linea in lineas:
        texto, poli = linea[0], linea[1]
        palabras = linea[2] if len(linea) > 2 else []
        if not texto or not texto.strip() or len(poli) != 4:
            continue
        if es_vertical(texto, poli):
            # Renglón suelto de arriba abajo en una hoja derecha (una nota al margen, el lomo de una tabla)
            poli = _de_arriba_abajo(poli)
            palabras = [(p, _de_arriba_abajo(c)) for p, c in palabras if len(c) == 4]
        arriba_izq, abajo_der, abajo_izq = _punto(poli[0]), _punto(poli[2]), _punto(poli[3])
        base = abajo_der - abajo_izq
        largo = abs(base)
        if largo < 0.5:
            continue
        u = base / largo                                    # hacia dónde corre el renglón
        arriba = fitz.Point(u.y, -u.x)                      # perpendicular, hacia arriba del renglón
        alto = (arriba_izq - abajo_izq) * arriba
        if alto < 0.5:
            continue
        tam = alto * PARTE_UTIL                             # el cuadratín, centrado en la caja del renglón
        sobre_base = (alto - tam) / 2 + BAJO * tam          # de la orilla de abajo a la línea base
        origen = abajo_izq + arriba * sobre_base
        ox, oy = _pdf(origen)
        # En el PDF la y crece hacia arriba: la dirección del renglón (u.x, -u.y) y su perpendicular
        contenido.append(f"/{NOMBRE} {_n(tam)} Tf")
        contenido.append(f"{_n(u.x)} {_n(-u.y)} {_n(u.y)} {_n(u.x)} {_n(ox)} {_n(oy)} Tm")

        trozos = [(limpiar(p), t0, t1) for p, t0, t1 in _trozos(texto, palabras, u, abajo_izq, largo, _punto)]
        trozos = [(p, t0, t1) for p, t0, t1 in trozos if p and t1 - t0 > 0.05]
        posicion = 0.0                                      # dónde quedó el último Td, sobre la línea base
        for k, (palabra, t0, t1) in enumerate(trozos):
            siguiente = trozos[k + 1][1] if k + 1 < len(trozos) else None
            fin = t1
            if siguiente is not None:
                # Si las cajas del motor se tocan, la palabra cede lo justo para que quepa el espacio: un
                # espacio encimado con la palabra siguiente, PDFium lo pasa detrás de ella ("ensu " en vez de "en su")
                fin = max(min(t1, siguiente - ESPACIO_MIN * tam), t0 + 0.5 * (t1 - t0))
            contenido.append(f"{_n(t0 - posicion)} 0 Td")
            posicion = t0
            tz = max(TZ_MIN, min(TZ_MAX, 100 * (fin - t0) / (len(palabra) * AVANCE * tam)))
            fin = t0 + len(palabra) * AVANCE * tam * tz / 100
            contenido.append(f"{_n(tz)} Tz <{_hex(palabra)}> Tj")
            if siguiente is not None:
                # El espacio cubre el hueco hasta la siguiente palabra
                hueco = max(0.02 * tam, siguiente - fin)
                tz_esp = max(TZ_MIN, min(TZ_MAX, 100 * hueco / (AVANCE * tam)))
                contenido.append(f"{_n(tz_esp)} Tz <0020> Tj")
            esquinas = [abajo_izq + u * a + arriba * b for a in (t0, fin)
                        for b in (sobre_base - BAJO * tam, sobre_base + SOBRE * tam)]
            xs, ys = [e.x for e in esquinas], [e.y for e in esquinas]
            escritas.append((palabra, min(xs), min(ys), max(xs), max(ys)))
            cajas.append([esquinas[0], esquinas[2], esquinas[3], esquinas[1]])
    if not escritas:
        return escritas
    contenido += ["ET", "Q"]
    _poner_fuente(doc, page, _fuente_del_documento(doc))
    _agregar_contenido(doc, page, ("\n".join(contenido) + "\n").encode("ascii"))
    if visible:
        forma = page.new_shape()
        for c in cajas:
            forma.draw_polyline(c + [c[0]])
        forma.finish(color=(1, 0, 0), width=0.6)
        forma.commit()
    return escritas


def comprobar_capa(page, escritas, tolerancia=None):
    """
    Lee el texto de la página y mira si cada palabra escrita quedó donde debía.
    Devuelve (cuántas se comprobaron, cuántas están fuera de sitio, peor desvío en puntos).
    Una palabra está en su sitio si el centro de lo que se lee cae dentro de su caja.
    """
    leidas = page.get_text("words")
    por_texto = {}
    for w in leidas:
        por_texto.setdefault(w[4], []).append(w)
    comprobadas = fuera = 0
    peor = 0.0
    for texto, x0, y0, x1, y1 in escritas:
        clave = texto.strip()
        candidatas = por_texto.get(clave)
        if not candidatas or " " in clave:
            continue            # renglones enteros (sin cajas por palabra) se leen partidos: no se comparan así
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        w = min(candidatas, key=lambda c: abs((c[0] + c[2]) / 2 - cx) + abs((c[1] + c[3]) / 2 - cy))
        desvio = max(abs((w[0] + w[2]) / 2 - cx), abs((w[1] + w[3]) / 2 - cy))
        limite = tolerancia if tolerancia is not None else max(2.0, min(x1 - x0, y1 - y0) / 2)
        comprobadas += 1
        peor = max(peor, desvio)
        if desvio > limite:
            fuera += 1
    return comprobadas, fuera, peor
