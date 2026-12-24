# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
PDF a Word (.docx) con PyMuPDF (leer) y python-docx (escribir).

Lo que sale es texto EDITABLE acomodado como en el PDF: cada hoja en su hoja, con sus columnas, encabezados y pies,
párrafos con su letra, sangrías y alineación, superíndices, enlaces y tablas. Las figuras y las fórmulas de varios
pisos entran enteras, como imagen. No es una copia exacta: un PDF guarda dónde va cada letra, no párrafos, así que
todo eso se deduce (ver maqueta.py y maqueta_figuras.py). Una hoja escaneada sin texto entra como imagen; si ya se
hizo buscable, entra su texto.
"""
import io
import os
import re
from html import escape

from deus_machina.nucleo.archivos import _plural_pag, _ruta_unica
from deus_machina.nucleo.carga import Document, candado_pdf, fitz
from deus_machina.servicios import maqueta, maqueta_figuras
from deus_machina.servicios.maqueta import Parrafo, Renglon
from deus_machina.servicios.pdf import ErrorPDF, interpretar_paginas, revisar_pdf

DPI_ESCANEO = 150                                     # una hoja sin texto entra como imagen a esta resolución
DPI_FIGURA = 220                                      # y una figura, a esta
APRIETE = (0, -1, -2, -3, -4, -5, -6)                 # espacio entre letras (en veinteavos de punto) para que un párrafo ocupe lo mismo


# ------------------------------------------------------------------------------
#   Una página -> sus bandas de columnas, con párrafos, figuras y tablas
# ------------------------------------------------------------------------------
class Hoja:
    """Lo que se sacó de una página. tipo: "texto", "ocr" (escaneo con capa de texto invisible) o "imagen" (escaneo sin texto)."""

    def __init__(self, ancho, alto, tipo):
        self.ancho, self.alto, self.tipo = ancho, alto, tipo
        self.bandas, self.cabeza, self.pie, self.fondos = [], [], [], []
        self.izq, self.der = ancho * 0.1, ancho * 0.9
        self.imagen = None

    @property
    def elementos(self):
        return [e for b in self.bandas for _a, _b, es in b.columnas for e in es]


def analizar(page, trozos, repetidos=(frozenset(), frozenset()), palabras=(frozenset(), frozenset()), margen=None):
    """
    La Hoja de una página. repetidos: ids de los trozos que son encabezado y pie; palabras: el vocabulario del documento;
    margen: (izquierdo, derecho) del documento.
    """
    ancho, alto = page.rect.width, page.rect.height
    if not trozos and not page.get_image_info() and not page.get_cdrawings():
        return Hoja(ancho, alto, "vacia")
    if not trozos:
        hoja = Hoja(ancho, alto, "imagen")
        hoja.imagen = page.get_pixmap(dpi=DPI_ESCANEO, alpha=False).tobytes("jpg", jpg_quality=88)
        return hoja
    ocr = all(t.invisible for t in trozos)
    hoja = Hoja(ancho, alto, "ocr" if ocr else "texto")
    hoja.cabeza = maqueta.renglones([t for t in trozos if id(t) in repetidos[0]])
    hoja.pie = maqueta.renglones([t for t in trozos if id(t) in repetidos[1]])
    cuerpo = [t for t in trozos if id(t) not in repetidos[0] and id(t) not in repetidos[1]]
    zonas, tablas, dibujos = [], [], None
    if not ocr:
        dibujos = maqueta_figuras.Dibujos(page)
        dibujos.rayas = maqueta.subrayar(trozos, dibujos.rayas)
        zonas, hoja.fondos, letra = maqueta_figuras.figuras(page, cuerpo, dibujos, trozos)
        tablas = maqueta_figuras.tablas(page, cuerpo, dibujos, zonas)
        en_tabla = {id(t) for z in tablas for t in z.textos}
        libres = [t for t in cuerpo if id(t) not in en_tabla]
        zonas = [z for z in zonas if z.imagenes or not any(maqueta_figuras._solape(z.caja, t.caja) > 0.5 for t in tablas)]
        zonas += maqueta_figuras.barras(dibujos, zonas, tablas, libres, letra, ancho, alto)
        zonas = maqueta_figuras.armar(zonas, libres, letra, ancho)
        usados = en_tabla | {id(t) for z in zonas for t in z.textos}
        cuerpo = [t for t in cuerpo if id(t) not in usados]
    girados = [t for t in cuerpo if t.girado]
    piezas = [t for t in cuerpo if not t.girado] + zonas + tablas
    if not piezas:
        piezas, girados = girados, []
    if margen:
        hoja.izq, hoja.der = margen
    sueltos = [t for t in cuerpo if not t.girado] or piezas
    if sueltos:
        hoja.izq, hoja.der = min([hoja.izq, *(t.x0 for t in sueltos)]), max([hoja.der, *(t.x1 for t in sueltos)])
    for b in maqueta.bandas(piezas, hoja.izq, hoja.der):
        columnas = []
        for x0, x1, es in b.columnas:
            textos = [e for e in es if isinstance(e, maqueta.Trozo)]
            otros = [e for e in es if not isinstance(e, maqueta.Trozo)]
            formulas = [] if ocr else maqueta_figuras.formulas(textos, x0, x1)
            en_formula = {id(t) for z in formulas for t in z.textos}
            otros += formulas
            # El texto de una columna se corta donde hay una figura en medio
            otros.sort(key=lambda z: z.y0)
            filas = maqueta.renglones([t for t in textos if id(t) not in en_formula])
            hechos, resto = [], filas
            for z in otros:
                z.suelta = z.tipo == "figura" and any(min(r.base, z.y1) - max(r.base - r.tam * 0.7, z.y0) > r.tam * 0.3 and
                                                      (r.x1 <= z.x0 + 2 or r.x0 >= z.x1 - 2) for r in filas)
                if z.suelta:
                    hechos.insert(0, z)
                    continue
                antes = [r for r in resto if r.base <= (z.y0 + z.y1) / 2]
                resto = resto[len(antes):]
                hechos += maqueta.parrafos(antes, x0, x1, palabras) + [z]
            hechos += maqueta.parrafos(resto, x0, x1, palabras)
            columnas.append((x0, x1, hechos))
        hoja.bandas.append(maqueta.Banda(columnas))
    if girados:                                     # un sello al margen, de lado: va al final, para no perderlo
        filas = [Renglon([t]) for t in girados]
        x0, x1 = hoja.bandas[0].columnas[0][0], hoja.bandas[-1].columnas[-1][1]
        extra = [p for r in filas for p in maqueta.parrafos([r], x0, x1, palabras)]
        fin = hoja.bandas[-1].y1 if hoja.bandas else 0
        for p in extra:
            p.alineacion, p.sangria, p.primera, p.derecha = "izquierda", 0, 0, 0
            p.x0, p.x1, p.y0, p.y1 = x0, x1, fin, fin + p.tam * 1.2
            fin = p.y1
        if len(hoja.bandas[-1].columnas) == 1:
            hoja.bandas[-1].columnas[0][2].extend(extra)
        else:
            hoja.bandas.append(maqueta.Banda([(x0, x1, extra)]))
    if dibujos:
        _adornos(hoja, dibujos)
    return hoja


def _adornos(hoja, dibujos):
    """Las rayas de lado a lado pegadas a un párrafo, y el color de fondo de los que van en letra clara."""
    for b in hoja.bandas:
        for x0, x1, es in b.columnas:
            ps = [e for e in es if isinstance(e, Parrafo)]
            for p in ps:
                for caja, color in reversed(dibujos.rellenos):          # el de más arriba es el que se ve
                    if caja[0] <= p.x0 + 2 and caja[2] >= p.x1 - 2 and caja[1] <= p.bases[0] - p.tam * 0.4 and caja[3] >= p.bases[-1]:
                        p.sombra = _hex(color) if _hex(color) != "FFFFFF" else None
                        break
                colores = {e[3] for t, e in p.tramos if t.strip()}
                if not p.sombra and not hoja.fondos and colores and all(_luz(c) > 0.8 for c in colores):
                    p.tramos = [(t, (*e[:3], 0, *e[4:])) for t, e in p.tramos]      # letra blanca sin nada detrás: en Word no se vería
            for caja, color in dibujos.rayas:
                if caja[3] - caja[1] > 2.3 or caja[2] - caja[0] < (x1 - x0) * 0.6 or caja[0] > x1 or caja[2] < x0:
                    continue
                cerca = [(caja[1] - p.bases[-1], p) for p in ps if -1 < caja[1] - p.bases[-1] < p.tam * 1.1]
                if cerca:
                    min(cerca, key=lambda c: c[0])[1].raya = _hex(color)


def _luz(color):
    return (0.3 * ((color >> 16) & 255) + 0.59 * ((color >> 8) & 255) + 0.11 * (color & 255)) / 255


def _hex(color):
    """El color de un dibujo (de 1, 3 o 4 números entre 0 y 1) como RRGGBB."""
    if not color:
        return "000000"
    c = list(color)
    if len(c) == 1:
        c = c * 3
    elif len(c) == 4:
        c = [(1 - v) * (1 - c[3]) for v in c[:3]]
    return "".join(f"{round(max(0, min(1, v)) * 255):02X}" for v in c[:3])


# ------------------------------------------------------------------------------
#   Imágenes
# ------------------------------------------------------------------------------
def _imagen(page, zona):
    """Los bytes de una figura: la foto original si es solo eso, o el pedazo de hoja dibujado."""
    if len(zona.imagenes) == 1 and not zona.dibujos and not zona.textos:
        info = zona.imagenes[0]
        a, b, c, d = info["transform"][:4]
        entera = _parecidas(info["bbox"], zona.caja)
        if info.get("xref") and entera and a > 0 and d > 0 and abs(b) < 0.01 and abs(c) < 0.01:
            try:
                original = page.parent.extract_image(info["xref"])
                if original and not original.get("smask") and original["ext"] in ("jpeg", "jpg", "png") and original.get("colorspace", 3) <= 3:
                    return original["image"]
            except Exception as e:
                print(f"[PDF a Word] Imagen dibujada en vez de copiada: {e}")
    caja = fitz.Rect(zona.caja)
    if zona.tipo == "figura":
        caja += (-1, -1, 1, 1)
    caja &= page.rect
    dpi = DPI_FIGURA
    if zona.imagenes:           # que una foto grande no pierda detalle, sin pasarse
        propia = max(i["width"] / max(1.0, i["bbox"][2] - i["bbox"][0]) * 72 for i in zona.imagenes)
        dpi = int(max(DPI_FIGURA, min(330, propia)))
    pix = page.get_pixmap(dpi=dpi, clip=caja, alpha=False)
    png = pix.tobytes("png")
    if zona.imagenes and len(png) > 200_000:
        jpg = pix.tobytes("jpg", jpg_quality=92)
        if len(jpg) * 1.6 < len(png):
            return jpg
    return png


def _para_word(datos):
    """La misma imagen, o vuelta a guardar si viene en una variante que python-docx no reconoce (algunos JPG de Adobe)."""
    from docx.image.image import Image as ImagenDocx
    try:
        ImagenDocx.from_blob(datos)
        return datos
    except Exception:
        return fitz.Pixmap(datos).tobytes("png")


def _parecidas(a, b, tol=2.0):
    return all(abs(p - q) < tol for p, q in zip(a, b))


# ------------------------------------------------------------------------------
#   Cuánto mide un texto con la letra que usará Word
# ------------------------------------------------------------------------------
_LETRAS = {"Times New Roman": ("tiro", "tibo", "tiit", "tibi"), "Arial": ("helv", "hebo", "heit", "hebi"),
           "Courier New": ("cour", "cobo", "coit", "cobi")}
_ARCHIVOS = {"Calibri": ("calibri", "calibrib", "calibrii", "calibriz"), "Cambria": ("cambria.ttc", "cambriab", "cambriai", "cambriaz"),
             "Verdana": ("verdana", "verdanab", "verdanai", "verdanaz"), "Tahoma": ("tahoma", "tahomabd", "tahoma", "tahomabd"),
             "Georgia": ("georgia", "georgiab", "georgiai", "georgiaz"), "Segoe UI": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
             "Trebuchet MS": ("trebuc", "trebucbd", "trebucit", "trebucbi"), "Consolas": ("consola", "consolab", "consolai", "consolaz")}


class Medidor:
    """Anchos de letra, guardados: preguntarle a la fuente letra por letra cada vez sería lento."""

    def __init__(self):
        self._fuentes, self._anchos = {}, {}

    def _fuente(self, familia, negrita, cursiva):
        clave = (familia, negrita, cursiva)
        if clave not in self._fuentes:
            k = int(negrita) + 2 * int(cursiva)
            fuente = None
            if familia in _ARCHIVOS:
                nombre = _ARCHIVOS[familia][k]
                ruta = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", nombre if "." in nombre else nombre + ".ttf")
                try:
                    fuente = fitz.Font(fontfile=ruta) if os.path.isfile(ruta) else None
                except Exception:
                    fuente = None
            self._fuentes[clave] = fuente or fitz.Font(_LETRAS.get(familia, _LETRAS["Arial"])[k])
        return self._fuentes[clave]

    def letra(self, c, estilo):
        clave = (c, estilo[4], estilo[0], estilo[1])
        if clave not in self._anchos:
            self._anchos[clave] = self._fuente(estilo[4], estilo[0], estilo[1]).glyph_advance(ord(c))
        return self._anchos[clave] * estilo[2] * (0.65 if estilo[5] else 1.0)

    def renglones(self, tramos, ancho, primera, apriete):
        """En cuántos renglones cabe un párrafo de 'ancho' puntos; primera: lo que se mete (o sale) el primero."""
        n, usado, palabra, blancos = 1, primera, 0.0, 0.0
        for texto, estilo in tramos:
            for c in texto:
                if c == "\n":
                    if usado + blancos + palabra > ancho and usado > 0:
                        n += 1
                    n, usado, palabra, blancos = n + 1, 0.0, 0.0, 0.0
                    continue
                w = self.letra(c, estilo) + apriete
                if c in " \t":
                    if palabra:
                        if usado + blancos + palabra > ancho + 0.1 and usado > primera * (n == 1):
                            n, usado = n + 1, palabra
                        else:
                            usado += blancos + palabra
                        palabra = blancos = 0.0
                    blancos += w
                    continue
                palabra += w
                if c in "-–" and palabra > w:
                    if usado + blancos + palabra > ancho + 0.1 and usado > primera * (n == 1):
                        n, usado = n + 1, palabra
                    else:
                        usado += blancos + palabra
                    palabra = blancos = 0.0
        if palabra and usado + blancos + palabra > ancho + 0.1 and usado > primera * (n == 1):
            n += 1
        return n


# ------------------------------------------------------------------------------
#   Escribir el .docx
# ------------------------------------------------------------------------------
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
_JC = {"centro": "center", "derecha": "right", "justificado": "both"}


def _v(puntos):
    """Puntos -> veinteavos de punto, que es como mide Word."""
    return int(round(puntos * 20))


def _xml_texto(texto):
    """Las piezas <w:t>, <w:tab/> y <w:br/> de un texto."""
    salida = []
    for trozo in re.split(r"([\t\n])", texto):
        if trozo == "\t":
            salida.append("<w:tab/>")
        elif trozo == "\n":
            salida.append("<w:br/>")
        elif trozo:
            salida.append(f'<w:t xml:space="preserve">{escape(trozo, quote=False)}</w:t>')
    return "".join(salida)


def _xml_letra(estilo, apriete=0):
    negrita, cursiva, tam, color, familia, pos, subrayado = estilo
    medio = int(round(max(3, min(200, tam)) * 2))
    return (f'<w:rPr><w:rFonts w:ascii="{familia}" w:hAnsi="{familia}" w:cs="{familia}"/>'
            + ("<w:b/>" if negrita else "") + ("<w:i/>" if cursiva else "")
            + (f'<w:color w:val="{color & 0xFFFFFF:06X}"/>' if color else "")
            + (f'<w:spacing w:val="{apriete}"/>' if apriete else "")
            + f'<w:sz w:val="{medio}"/><w:szCs w:val="{medio}"/>' + ('<w:u w:val="single"/>' if subrayado else "")
            + {"sup": '<w:vertAlign w:val="superscript"/>', "sub": '<w:vertAlign w:val="subscript"/>'}.get(pos, "")
            + "</w:rPr>")


def _xml_parrafo(p, antes, paso, apriete=0, ancho=None, salto=False, exacto=True, campo=None, fuera=(0.0, 0.0)):
    """
    El XML de un párrafo. antes: espacio arriba; paso: alto de renglón; salto: empieza en hoja nueva;
    campo: (inicio, fin) del número de página dentro del texto, que en Word se pone solo; fuera: cuánto se sale de los márgenes.
    """
    paradas = []
    if p.cuerpo and p.alineacion in ("izquierda", "justificado"):
        paradas.append(f'<w:tab w:val="left" w:pos="{_v(p.cuerpo)}"/>')
    if p.tabuladores and ancho:
        base = p.x0 - p.sangria - min(0, p.primera)
        for k, x in enumerate(p.tabuladores):
            x -= base
            ultimo = k == len(p.tabuladores) - 1
            if ultimo and abs(p.x1 - base - ancho) < 4:         # el número de una fórmula, el precio: pegado a la derecha
                paradas.append(f'<w:tab w:val="right" w:pos="{_v(ancho)}"/>')
            elif x > 0:
                paradas.append(f'<w:tab w:val="left" w:pos="{_v(x)}"/>')
    tabs = f"<w:tabs>{''.join(paradas)}</w:tabs>" if paradas else ""
    borde = f'<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="1" w:color="{p.raya}"/></w:pBdr>' if p.raya else ""
    sombra = f'<w:shd w:val="clear" w:color="auto" w:fill="{p.sombra}"/>' if p.sombra else ""
    primera = f' w:firstLine="{_v(p.primera)}"' if p.primera > 1 else f' w:hanging="{_v(-p.primera)}"' if p.primera < -1 else ""
    sangria = p.sangria if p.sangria > 1.5 or p.primera < -1 else 0
    # Un renglón solo que llega casi a la orilla: con otra letra se pasaría al siguiente por un pelo
    derecha = p.derecha if len(p.bases) > 1 or p.derecha > 6 else -6
    ind = ""
    if p.alineacion in ("izquierda", "justificado") and (sangria or primera or derecha) or any(fuera):
        suya = p.alineacion in ("izquierda", "justificado")
        ind = f'<w:ind w:left="{_v((sangria if suya else 0) - fuera[0])}" w:right="{_v((derecha if suya else 0) - fuera[1])}"{primera if suya else ""}/>'
    jc = f'<w:jc w:val="{_JC[p.alineacion]}"/>' if p.alineacion in _JC else ""
    regla = "exact" if exacto else "atLeast"
    partes, resto = [], list(p.tramos)
    if campo:
        resto = _con_campo(resto, *campo)
    for texto, estilo in resto:
        letra = _xml_letra(estilo, apriete)
        if texto is None:
            partes.append(f'<w:r>{letra}<w:fldChar w:fldCharType="begin"/></w:r><w:r>{letra}<w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
                          f'<w:r>{letra}<w:fldChar w:fldCharType="separate"/></w:r><w:r>{letra}<w:t>1</w:t></w:r><w:r>{letra}<w:fldChar w:fldCharType="end"/></w:r>')
        else:
            partes.append(f"<w:r>{letra}{_xml_texto(texto)}</w:r>")
    return (f'<w:p {W}><w:pPr>{"<w:pageBreakBefore/>" if salto else ""}<w:widowControl w:val="0"/>{borde}{sombra}{tabs}'
            f'<w:spacing w:before="{max(0, _v(antes))}" w:after="0" w:line="{max(20, _v(paso))}" w:lineRule="{regla}"/>{ind}{jc}</w:pPr>'
            f'{"".join(partes)}</w:p>')


def _con_campo(tramos, inicio, fin):
    """Los mismos tramos con el pedazo [inicio, fin) del texto cambiado por None (el número de página)."""
    salida, van = [], 0
    for texto, estilo in tramos:
        a, b = max(0, inicio - van), min(len(texto), fin - van)
        if a < b and van <= inicio:
            salida += [(texto[:a], estilo), (None, estilo), (texto[b:], estilo)]
        else:
            salida.append((texto, estilo))
        van += len(texto)
    return [t for t in salida if t[0] is None or t[0]]


def _xml_hueco(alto, contenido="", salto=False):
    """Un párrafo casi invisible de 'alto' puntos: separa tablas, lleva los saltos de columna."""
    return (f'<w:p {W}><w:pPr>{"<w:pageBreakBefore/>" if salto else ""}<w:spacing w:before="0" w:after="0" w:line="{max(20, _v(alto))}" w:lineRule="exact"/>'
            f'<w:rPr><w:sz w:val="2"/></w:rPr></w:pPr>{contenido}</w:p>')


class Escritor:
    """Va armando el documento: hoja por hoja, con una sección de Word cada vez que cambian la hoja, los márgenes o las columnas."""

    def __init__(self):
        from docx.oxml import parse_xml
        self.docx = Document()
        self.cuerpo = self.docx.element.body
        self.parse = parse_xml
        self.medidor = Medidor()
        self.seccion = None             # la que se está llenando: (ancho, alto, márgenes, columnas, tipo, encabezado, pie, número inicial)
        self.encabezados = []           # (encabezado, pie) de cada sección, en orden
        self.fondos = {}                # clave -> (bytes, x, y, ancho): imágenes que van detrás del texto en toda la hoja

    # --- piezas sueltas ---
    def poner(self, xml):
        e = self.parse(xml) if isinstance(xml, str) else xml
        self.cuerpo.insert_element_before(e, "w:sectPr")
        return e

    def imagen(self, datos, ancho, sangria, antes, alineacion=None, salto=False):
        from docx.shared import Pt
        p = self.docx.add_paragraph()
        p.add_run().add_picture(io.BytesIO(datos), width=Pt(max(4.0, ancho)))
        jc = f'<w:jc w:val="{_JC[alineacion]}"/>' if alineacion in _JC else ""
        nuevo = self.parse(f'<w:pPr {W}>{"<w:pageBreakBefore/>" if salto else ""}<w:spacing w:before="{max(0, _v(antes))}" w:after="0" w:line="240" w:lineRule="auto"/>'
                           + (f'<w:ind w:left="{_v(sangria)}"/>' if abs(sangria) > 1 and not jc else "") + jc + '<w:rPr><w:sz w:val="2"/></w:rPr></w:pPr>')
        viejo = p._p.pPr
        if viejo is not None:
            p._p.remove(viejo)
        p._p.insert(0, nuevo)
        return p._p

    def anclada(self, datos, x, y, ancho, parrafo, detras=False, parte=None):
        """Una imagen puesta en su lugar exacto de la hoja, colgada de un párrafo: no empuja al texto que tiene al lado (o encima)."""
        from docx.shared import Pt
        imagen = (parte or self.docx.part).new_pic_inline(io.BytesIO(_para_word(datos)), Pt(max(4.0, ancho)), None)
        ns = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        ancla = self.parse(
            f'<w:r {W}><w:drawing><wp:anchor xmlns:wp="{ns}" distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{251650000 + len(self.cuerpo)}" '
            f'behindDoc="{int(detras)}" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
            f'<wp:positionH relativeFrom="page"><wp:posOffset>{int(x * 12700)}</wp:posOffset></wp:positionH>'
            f'<wp:positionV relativeFrom="page"><wp:posOffset>{int(y * 12700)}</wp:posOffset></wp:positionV></wp:anchor></w:drawing></w:r>')
        dentro = ancla[0][0]
        for hijo in list(imagen):
            if hijo.tag == f"{{{ns}}}docPr":
                dentro.append(self.parse(f'<wp:wrapNone xmlns:wp="{ns}"/>'))
            dentro.append(hijo)
        if parrafo.pPr is not None:
            parrafo.pPr.addnext(ancla)
        else:
            parrafo.insert(0, ancla)

    # --- secciones ---
    def abrir_seccion(self, clave):
        """clave: (ancho, alto, márgenes, columnas [(ancho, espacio)], «nextPage» o «continuous», encabezado, pie, número)."""
        if self.seccion is not None:
            self._cerrar()
        self.seccion = clave

    def _xml_seccion(self, clave):
        ancho, alto, (izq, arriba, der, abajo, cabeza, pie), columnas, tipo, _e, _p, numero = clave
        cols = '<w:cols w:space="0"/>'
        if len(columnas) > 1:
            cols = f'<w:cols w:num="{len(columnas)}" w:equalWidth="0">' + "".join(
                f'<w:col w:w="{_v(w)}"' + (f' w:space="{_v(s)}"' if s else "") + "/>" for w, s in columnas) + "</w:cols>"
        return (f'<w:sectPr {W}><w:type w:val="{tipo}"/><w:pgSz w:w="{_v(ancho)}" w:h="{_v(alto)}"{" w:orient=" + chr(34) + "landscape" + chr(34) if ancho > alto else ""}/>'
                f'<w:pgMar w:top="{_v(arriba)}" w:right="{_v(der)}" w:bottom="{_v(abajo)}" w:left="{_v(izq)}" w:header="{_v(cabeza)}" w:footer="{_v(pie)}" w:gutter="0"/>'
                + (f'<w:pgNumType w:start="{numero}"/>' if numero is not None else "") + cols + "</w:sectPr>")

    def _cerrar(self):
        """La sección que termina se guarda en su último párrafo (así lo quiere Word)."""
        ultimo = self.cuerpo[-2] if len(self.cuerpo) > 1 else None
        if ultimo is None or not ultimo.tag.endswith("}p") or ultimo.pPr is not None and ultimo.pPr.find(_q("sectPr")) is not None:
            ultimo = self.poner(_xml_hueco(1))
        ultimo.get_or_add_pPr().append(self.parse(self._xml_seccion(self.seccion)))
        self.encabezados.append(self.seccion[5:7])

    def terminar(self):
        """La última sección va al final del documento; luego, los encabezados y pies de todas."""
        ultima = self.parse(self._xml_seccion(self.seccion))
        self.cuerpo.remove(self.cuerpo[-1])
        self.cuerpo.append(ultima)
        self.encabezados.append(self.seccion[5:7])
        previos = [None, None]
        for seccion, partes in zip(self.docx.sections, self.encabezados):
            for k, (parte, donde) in enumerate(zip(partes, ("header", "footer"))):
                if parte == previos[k] or parte is None:            # igual que la anterior: Word la hereda
                    continue
                previos[k] = parte
                zona = getattr(seccion, donde)
                zona.is_linked_to_previous = False
                elemento = zona._element
                for viejo in list(elemento):
                    elemento.remove(viejo)
                fondos = [x for x in parte if not isinstance(x, str)]
                for xml in [x for x in parte if isinstance(x, str)] or [_xml_hueco(1)]:
                    elemento.append(self.parse(xml))
                for clave in fondos:
                    datos, x, y, ancho = self.fondos[clave]
                    self.anclada(datos, x, y, ancho, elemento[0], detras=True, parte=zona.part)


def _q(nombre):
    return "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}" + nombre


# --- encabezados y pies ---
def _numeros_de_pagina(filas_por_hoja):
    """
    filas_por_hoja: el texto del encabezado (o pie) de cada hoja, o None. Si un número va subiendo de uno en uno con las
    hojas, es el de la página: (cuál de los números del texto es, cuánto le lleva al orden de la hoja). Si no, None.
    """
    listas = [(n, [int(v) for v in re.findall(r"\d+", t) if len(v) < 7]) for n, t in enumerate(filas_por_hoja) if t]
    if len(listas) < 2:
        return None
    largo = min(len(v) for _n, v in listas)
    for k in range(largo):
        dif = [v[k] - n for n, v in listas]
        if len(set(dif)) == 1 or sum(d == dif[-1] for d in dif) >= len(dif) * 0.8 and dif[-1] == max(set(dif), key=dif.count):
            return k, max(set(dif), key=dif.count)
    return None


def _xml_encabezado(filas, izq, der, n, numero):
    """Los párrafos de un encabezado o pie, con el número de página automático si se reconoció."""
    salida, previo = [], None
    for r in filas:
        izq_r, der_r = min(izq, r.x0), max(der, r.x1)
        p = maqueta.parrafos([r], izq_r, der_r)[0]
        campo = None
        if numero:
            k, dif = numero
            hallados = [m for m in re.finditer(r"\d+", p.texto) if len(m.group()) < 7]
            if k < len(hallados) and int(hallados[k].group()) == n + dif:
                campo = hallados[k].span()
        paso = max(p.tam * 1.15, 3)
        antes = 0 if previo is None else max(0, r.base - previo - paso)
        previo = r.base
        salida.append(_xml_parrafo(p, antes, paso, ancho=der_r - izq_r, exacto=False, campo=campo, fuera=(izq - izq_r, der_r - der)))
        if campo and numero:
            numero = None
    return tuple(salida)


# --- una tabla ---
def _al_centro(filas):
    """¿Los renglones de una celda están centrados entre sí? (sus centros coinciden mejor que sus orillas)"""
    if len(filas) < 2:
        return False
    def _baile(valores):
        return max(valores) - min(valores)
    centros = _baile([(r.x0 + r.x1) / 2 for r in filas])
    return centros < 3 and _baile([r.x0 for r in filas]) > centros * 2 + 1 and _baile([r.x1 for r in filas]) > centros * 2 + 1


def _xml_tabla(zona, sangria, palabras):
    xs, ys, celdas = zona.datos
    anchos = [b - a for a, b in zip(xs, xs[1:])]
    por_lugar = {(c.fila, c.columna): c for c in celdas}
    tapadas = {}
    for c in celdas:
        for i in range(c.fila, c.fila + c.alto):
            tapadas[(i, c.columna)] = c
    filas = []
    for i in range(len(ys) - 1):
        fila, j = [], 0
        while j < len(anchos):
            c = por_lugar.get((i, j)) or tapadas.get((i, j))
            ancho_celda = c.ancho if c else 1
            w = sum(anchos[j:j + ancho_celda])
            prop = f'<w:tcW w:w="{_v(w)}" w:type="dxa"/>' + (f'<w:gridSpan w:val="{ancho_celda}"/>' if ancho_celda > 1 else "")
            if c and c.alto > 1:
                prop += '<w:vMerge w:val="restart"/>' if c.fila == i else "<w:vMerge/>"
            if c and c.color and _luz(int(_hex(c.color), 16)) < 0.985:
                prop += f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(c.color)}"/>'
            contenido, centro = "", False
            if c and c.fila == i and c.trozos:
                rs = maqueta.renglones(c.trozos)
                ps = maqueta.parrafos(rs, c.caja[0] + 2, c.caja[2] - 2, palabras)
                libre_arriba, libre_abajo = rs[0].base - rs[0].tam * 0.8 - c.caja[1], c.caja[3] - rs[-1].base - rs[-1].tam * 0.2
                centro = libre_arriba > 3 and abs(libre_arriba - libre_abajo) < max(4, libre_arriba * 0.6)
                previo = None
                if _al_centro(rs):
                    for p in ps:
                        p.alineacion = "centro"
                for p in ps:
                    p.tabuladores = p.tabuladores if len(p.tabuladores) < 4 else []
                    p.primera = p.primera if abs(p.primera) > 3 else 0
                    p.sangria = p.sangria if p.sangria > 6 else 0
                    antes = 0 if previo is None else max(0, p.y0 - previo)
                    paso = min(p.paso, max(p.tam * 0.95, (c.caja[3] - c.caja[1] - 1) / max(1, len(rs))))
                    contenido += _xml_parrafo(p, antes, paso, ancho=w - 4)
                    previo = p.y1
            prop += '<w:vAlign w:val="center"/>' if centro else ""
            fila.append(f"<w:tc><w:tcPr>{prop}</w:tcPr>{contenido or _xml_hueco(2)}</w:tc>")
            j += ancho_celda
        alto = max(1.0, ys[i + 1] - ys[i])
        filas.append(f'<w:tr><w:trPr><w:cantSplit/><w:trHeight w:val="{_v(alto)}" w:hRule="atLeast"/></w:trPr>{"".join(fila)}</w:tr>')
    color = _hex(zona.borde) if zona.borde else "auto"
    lineas = "".join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="{color}"/>' for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
    return (f'<w:tbl {W}><w:tblPr><w:tblW w:w="{_v(sum(anchos))}" w:type="dxa"/><w:tblInd w:w="{_v(sangria)}" w:type="dxa"/><w:tblBorders>{lineas}</w:tblBorders>'
            f'<w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="40" w:type="dxa"/><w:right w:w="40" w:type="dxa"/></w:tblCellMar></w:tblPr>'
            f'<w:tblGrid>{"".join(f"<w:gridCol w:w={chr(34)}{_v(a)}{chr(34)}/>" for a in anchos)}</w:tblGrid>{"".join(filas)}</w:tbl>')


# --- una hoja ---
def _arriba(hojas):
    """Dónde empieza el texto de cada hoja: donde el de la que empieza más arriba, entre las de su tamaño."""
    salida = []
    for h in hojas:
        alturas = [o.bandas[0].y0 for o in hojas if o.bandas and abs(o.ancho - h.ancho) < 2 and abs(o.alto - h.alto) < 2
                   and bool(o.cabeza) == bool(h.cabeza)]
        salida.append(min(alturas, default=h.alto * 0.1))
    return salida


def _alto_de(e, ancho, medidor, escala=1.0):
    """(alto que ocupará en Word, apriete de letra) de un elemento."""
    if isinstance(e, Parrafo):
        n = len(e.renglones)
        util = ancho - e.sangria - e.derecha
        if e.alineacion in ("centro", "derecha"):
            util = ancho
        elegido, renglones = 0, n
        for apriete in APRIETE:
            renglones = medidor.renglones(e.tramos, util, e.primera, apriete / 20)
            elegido = apriete
            if renglones <= n:
                break
        else:
            elegido = -2
            renglones = medidor.renglones(e.tramos, util, e.primera, elegido / 20)
        if e.tabuladores:
            elegido, renglones = 0, n
        return renglones * e.paso * escala, elegido
    return (e.y1 - e.y0) + 1.5, 0


def _fondo(page, info):
    """Los bytes de una imagen de fondo tal como viene en el PDF (con su transparencia), o None si va girada."""
    a, b, c, d = info["transform"][:4]
    if not info.get("xref") or a <= 0 or d <= 0 or abs(b) > 0.01 or abs(c) > 0.01:
        return None
    try:
        original = page.parent.extract_image(info["xref"])
        if not original.get("smask") and original["ext"] in ("jpeg", "jpg", "png") and original.get("colorspace", 3) <= 3:
            return original["image"]
        pix = fitz.Pixmap(page.parent, info["xref"])
        if pix.colorspace is None or pix.colorspace.n > 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        if original.get("smask"):
            if pix.alpha:
                pix = fitz.Pixmap(pix, 0)
            pix = fitz.Pixmap(pix, fitz.Pixmap(page.parent, original["smask"]))
        return pix.tobytes("png")
    except Exception as e:
        print(f"[PDF a Word] Fondo omitido: {e}")
        return None


def _escribir_hoja(esc, page, hoja, arriba, partes, siguiente_numero, palabras):
    """Pasa una hoja al documento. arriba: dónde empieza el texto; partes: (encabezado, pie) ya en XML."""
    alto, ancho = hoja.alto, hoja.ancho
    if hoja.tipo == "imagen" or not hoja.bandas:
        clave = (ancho, alto, (18.0, 18.0, 18.0, 14.0, 9.0, 9.0), [(ancho - 36, 0)], "nextPage", *partes, siguiente_numero)
        nueva = esc.seccion is None or esc.seccion[:4] != clave[:4] or esc.seccion[5:7] != clave[5:7]
        if nueva:
            esc.abrir_seccion(clave)
        if hoja.imagen:
            escala = min((ancho - 36) / ancho, (alto - 40) / alto)
            esc.imagen(hoja.imagen, ancho * escala, 0, 0, "centro", salto=not nueva)
        else:
            esc.poner(_xml_hueco(10, salto=not nueva))
        return
    izq, der, abajo = hoja.izq, hoja.der, max(b.y1 for b in hoja.bandas)
    fin_cabeza = hoja.cabeza[-1].base + 3 if hoja.cabeza else 0
    margen_arriba = max(10.0, fin_cabeza if hoja.cabeza else 0, min(arriba, alto * 0.5))
    margen_abajo = max(12.0, alto - (hoja.pie[0].base - hoja.pie[0].tam) if hoja.pie else min(alto - abajo - 6, 60.0))
    if alto - margen_abajo < abajo + 1:                         # el texto llega más abajo que el pie: que quepa
        margen_abajo = max(8.0, alto - abajo - 2)
    medidas = (max(0.0, izq), margen_arriba, max(0.0, ancho - der), margen_abajo,
               max(5.0, hoja.cabeza[0].base - hoja.cabeza[0].tam * 0.95) if hoja.cabeza else 20.0,
               max(5.0, alto - hoja.pie[-1].base - hoja.pie[-1].tam * 0.3) if hoja.pie else 14.0)
    y = margen_arriba
    limite = alto - margen_abajo
    detras = [z for z in hoja.fondos if not getattr(z, "datos", None) == "hoja"]
    for nb, banda in enumerate(hoja.bandas):
        columnas = []
        for k, (a, b, _es) in enumerate(banda.columnas):
            sigue = banda.columnas[k + 1][0] if k + 1 < len(banda.columnas) else None
            columnas.append((b - a if sigue is not None else der - a if len(banda.columnas) > 1 else der - izq,
                             max(0.0, sigue - b) if sigue is not None else 0))
        if len(columnas) == 1:
            columnas = [(der - izq, 0)]
        tipo = "nextPage" if nb == 0 else "continuous"
        clave = (ancho, alto, medidas, columnas, tipo, *partes, siguiente_numero if nb == 0 else None)
        misma = esc.seccion is not None and nb == 0 and len(columnas) == 1 and esc.seccion[3] == columnas and esc.seccion[:2] == clave[:2] \
            and esc.seccion[5:7] == clave[5:7] and esc.seccion[2][:3] == medidas[:3] and siguiente_numero is None
        if misma:
            # La misma sección que la hoja de antes: basta con empezar en hoja nueva
            esc.seccion = (*esc.seccion[:2], (*esc.seccion[2][:3], min(esc.seccion[2][3], margen_abajo), *esc.seccion[2][4:]), *esc.seccion[3:])
        else:
            esc.abrir_seccion(clave)
        salto = misma
        fin_banda = y
        for k, (x0, _x1, es) in enumerate(banda.columnas):
            if k:
                esc.poner(_xml_hueco(1, '<w:r><w:br w:type="column"/></w:r>'))
            if len(columnas) == 1:
                x0 = izq
            util = columnas[k][0]
            sueltas = [e for e in es if not isinstance(e, Parrafo) and e.suelta] + (detras if nb == k == 0 else [])
            es = [e for e in es if isinstance(e, Parrafo) or not e.suelta]
            if sueltas and (not es or not isinstance(es[0], Parrafo)):
                esc.poner(_xml_hueco(1, salto=salto))
                salto = False
            # Si por la letra de Word no cabe lo mismo, se recorta primero de los huecos y luego del renglón
            medidos = [_alto_de(e, util, esc.medidor) for e in es]
            huecos, previo = [], y
            for e in es:
                huecos.append(max(0.0, e.y0 - previo))
                previo = max(previo, e.y1)
            sobra = sum(huecos) + sum(m[0] for m in medidos) - (limite - y - 2)
            por_hueco, por_paso = 1.0, 1.0
            if sobra > 0:
                total = sum(huecos)
                por_hueco = max(0.35, 1 - sobra / total) if total > 0 else 1.0
                sobra -= total * (1 - por_hueco)
                texto = sum(m[0] for e, m in zip(es, medidos) if isinstance(e, Parrafo))
                if sobra > 0 and texto:
                    por_paso = max(0.9, 1 - sobra / texto)
            alto_col = 0.0
            for e, (medida, apriete), hueco in zip(es, medidos, huecos):
                hueco *= por_hueco
                if isinstance(e, Parrafo):
                    escrito = esc.poner(_xml_parrafo(e, hueco, e.paso * por_paso, apriete, util, salto, exacto=hoja.tipo != "ocr"))
                    for z in sueltas:
                        with candado_pdf:
                            datos = _fondo(page, z.imagenes[0]) if z in detras else _imagen(page, z)
                        if datos:
                            caja = z.imagenes[0]["bbox"] if z in detras else z.caja
                            esc.anclada(datos, caja[0], caja[1], caja[2] - caja[0], escrito, detras=z in detras)
                    sueltas = []
                    alto_col += hueco + medida * por_paso
                elif e.tipo == "tabla":
                    esc.poner(_xml_hueco(max(1.0, hueco), salto=salto))
                    esc.poner(_xml_tabla(e, e.x0 - x0, palabras))
                    alto_col += max(1.0, hueco) + medida
                else:
                    try:
                        w = min(e.x1 - e.x0, util if len(columnas) > 1 else ancho - 4)
                        x_e = e.x0 - x0 if len(columnas) == 1 else max(0.0, min(e.x0 - x0, util - w))
                        with candado_pdf:
                            datos = _imagen(page, e)
                        centrada = abs((e.x0 + e.x1) / 2 - (x0 + util / 2)) < 6 and e.x0 - x0 > 6
                        esc.imagen(datos, w, x_e, hueco, "centro" if centrada else None, salto)
                        alto_col += hueco + medida
                    except Exception as error:
                        print(f"[PDF a Word] Imagen omitida: {error}")
                        continue
                salto = False
            if es and not isinstance(es[-1], Parrafo) and es[-1].tipo == "tabla":
                esc.poner(_xml_hueco(1))                        # Word pide un párrafo después de una tabla
            fin_banda = max(fin_banda, y + alto_col)
        y = max(fin_banda, banda.y1) if fin_banda <= banda.y1 + 4 else fin_banda


def _clave_fondo(zona):
    info = zona.imagenes[0]
    return ("fondo", info.get("xref"), *(round(v) for v in info["bbox"]))


_IDIOMAS = {"es-MX": {"de", "la", "que", "el", "en", "los", "las", "del", "por", "con", "para", "una", "se", "su"},
            "en-US": {"the", "of", "and", "to", "in", "is", "that", "for", "with", "are", "was", "this", "by", "be"},
            "pt-BR": {"de", "que", "do", "da", "em", "um", "para", "com", "não", "uma", "os", "no", "na", "por"},
            "fr-FR": {"le", "la", "les", "des", "et", "en", "du", "une", "que", "dans", "pour", "est", "sur", "par"}}


def _idioma(textos):
    """El idioma del documento, para que Word no subraye todo en rojo. Se decide por las palabras más comunes."""
    palabras = " ".join(textos).lower().split()[:20000]
    puntos = {k: sum(p in comunes for p in palabras) for k, comunes in _IDIOMAS.items()}
    mejor = max(puntos, key=puntos.get)
    return mejor if puntos[mejor] > 5 else "es-MX"


def _ajustes(docx, idioma, titulo):
    """Idioma del documento y modo de Word actual (sin él lo abre en «modo de compatibilidad»)."""
    from docx.oxml import parse_xml
    rpr = docx.styles.element.find(f".//{_q('rPrDefault')}/{_q('rPr')}")
    if rpr is not None:
        for viejo in rpr.findall(_q("lang")):
            rpr.remove(viejo)
        rpr.append(parse_xml(f'<w:lang {W} w:val="{idioma}" w:eastAsia="en-US" w:bidi="ar-SA"/>'))
    ajustes = docx.settings.element
    for viejo in ajustes.findall(_q("compat")):
        ajustes.remove(viejo)
    compat = parse_xml(f'<w:compat {W}><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>')
    lugar = next((e for e in ajustes if e.tag in (_q("rsids"), _q("themeFontLang"), _q("clrSchemeMapping"), _q("shapeDefaults"),
                                                  _q("decimalSymbol"), _q("listSeparator")) or "math" in e.tag), None)
    if lugar is not None:
        lugar.addprevious(compat)
    else:
        ajustes.append(compat)
    if titulo:
        docx.core_properties.title = maqueta.limpio(titulo)[:250]
    docx.core_properties.author = ""
    docx.core_properties.comments = ""


def pdf_a_word(pdf_path, destino, ctx, paginas=""):
    """
    Crea <nombre>.docx. paginas: "1-3, 5" o vacío para todas. Devuelve el mensaje final o lanza ErrorPDF.
    """
    total_doc = revisar_pdf(pdf_path)
    elegidas = interpretar_paginas(paginas, total_doc) if (paginas or "").strip() else list(range(total_doc))
    doc = None
    total = len(elegidas)
    try:
        ctx.estado("Leyendo el PDF...", "yellow")
        ctx.progreso(0)
        with candado_pdf:
            doc = fitz.open(pdf_path)
            titulo = (doc.metadata or {}).get("title") or ""
        leidas = []
        for n, i in enumerate(elegidas, start=1):
            with candado_pdf:
                page = doc.load_page(i)
                if page.rotation:                   # hoja girada: se endereza (solo en la memoria) para que las medidas sean las que se ven
                    page.remove_rotation()
                    page = doc.load_page(i)
                leidas.append((page.rect.width, page.rect.height, maqueta.trozos_de_pagina(page)))
                page = None
            ctx.progreso(n / total * 0.1)
        listas, repetidos, margenes, palabras = maqueta.preparar(leidas)
        textos = [t.texto for trozos in listas for t in trozos]
        hojas = []
        for n, i in enumerate(elegidas, start=1):
            with candado_pdf:
                page = doc.load_page(i)
                hojas.append(analizar(page, listas[n - 1], repetidos[n - 1], palabras, margenes[n - 1]))
                page = None
            ctx.estado(f"Acomodando columnas y figuras... ({n}/{total})", "yellow")
            ctx.progreso(0.1 + n / total * 0.45)
        como_imagen = sum(h.tipo == "imagen" for h in hojas)
        con_ocr = sum(h.tipo == "ocr" for h in hojas)

        esc = Escritor()
        esc.docx.styles["Normal"].font.name = "Arial"
        _ajustes(esc.docx, _idioma(textos), titulo)
        alturas = _arriba(hojas)
        veces = {}
        for h in hojas:
            for z in h.fondos:
                clave = _clave_fondo(z)
                veces[clave] = veces.get(clave, 0) + 1
        numeros = [_numeros_de_pagina([" ".join(r.texto for r in getattr(h, parte)) or None for h in hojas]) for parte in ("cabeza", "pie")]
        inicio = next((v[1] for v in numeros if v), None)
        for n, (i, hoja) in enumerate(zip(elegidas, hojas)):
            cabeza, pie = (_xml_encabezado(filas, hoja.izq, hoja.der, n, numero) if filas else () for filas, numero in
                           zip((hoja.cabeza, hoja.pie), numeros))
            with candado_pdf:
                page = doc.load_page(i)
                for z in hoja.fondos:           # el membrete o la marca de agua de toda la hoja va en el encabezado, detrás de todo
                    clave = _clave_fondo(z)
                    if veces[clave] < 2 and (z.x1 - z.x0) * (z.y1 - z.y0) < hoja.ancho * hoja.alto * maqueta_figuras.FONDO:
                        continue
                    if clave not in esc.fondos:
                        datos = _fondo(page, z.imagenes[0])
                        caja = z.imagenes[0]["bbox"]
                        esc.fondos[clave] = (datos, caja[0], caja[1], caja[2] - caja[0]) if datos else None
                    z.datos = "hoja"
                    if esc.fondos[clave]:
                        cabeza = (*cabeza, clave)
            _escribir_hoja(esc, page, hoja, alturas[n], (cabeza, pie), inicio if n == 0 and inicio not in (None, 1) and inicio >= 0 else None, palabras)
            page = None
            hojas[n] = None                             # las imágenes ya están en el documento
            ctx.estado(f"Pasando a Word... ({n + 1}/{total})", "yellow")
            ctx.progreso(0.55 + (n + 1) / total * 0.43)
        esc.terminar()

        folder = destino.carpeta_para(pdf_path)
        ctx.salida(folder)
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        out = _ruta_unica(os.path.join(folder, f"{base_name}.docx"))
        esc.docx.save(out)
        ctx.progreso(1)
        texto = f"¡Listo! {os.path.basename(out)} ({_plural_pag(total)})"
        notas = []
        if como_imagen:
            notas.append(f"{como_imagen} escaneada{'s' if como_imagen != 1 else ''} sin texto entr{'aron' if como_imagen != 1 else 'ó'} "
                         "como imagen: hazlo buscable antes en Extractor de texto")
        if con_ocr:
            notas.append(f"{con_ocr} con texto de OCR")
        return texto + (" · " + " · ".join(notas) if notas else "")
    except ErrorPDF:
        raise
    except PermissionError as e:
        raise ErrorPDF("No se pudo guardar el Word: ¿está abierto en otro programa?") from e
    finally:
        if doc is not None:
            try:
                with candado_pdf:
                    doc.close()
            except Exception:
                pass
