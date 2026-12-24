# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
La fuente de la capa de texto de un PDF buscable: "sin letras" (GlyphLess, la misma idea que usan
Tesseract y OCRmyPDF). Todos los caracteres miden medio cuadratín y van al mismo glifo. Así:
  · cualquier idioma se escribe igual: el código de cada carácter es su Unicode y el ToUnicode lo
    devuelve tal cual al buscar y copiar;
  · cada palabra se estira con Tz hasta medir lo mismo que en la imagen, sin depender de una tipografía.
La fuente TrueType se arma aquí mismo (unos cientos de bytes): no hace falta ningún archivo ni librería.

El glifo NO está vacío: es un rectángulo del tamaño de la letra (no se ve nunca: la capa se escribe en
modo invisible). Con un glifo vacío, Chrome y Edge (PDFium) calculan que un trozo de un solo carácter
mide cero y lo descartan: se perdían las palabras de una letra ("a", "y") y los espacios entre palabras.
"""
import math
import struct

UNIDADES = 1000
ANCHO = 500                     # avance de cada carácter, en milésimas del tamaño de letra
ASCENSO, DESCENSO = 800, -200   # el cuadratín va de 0.2 bajo la línea base a 0.8 sobre ella
NOMBRE_PS = "DMTGlyphLess"


def _checksum(datos):
    datos = datos + b"\0" * (-len(datos) % 4)
    return sum(struct.unpack(f">{len(datos) // 4}I", datos)) & 0xFFFFFFFF


def _rectangulo(x0, y0, x1, y1):
    """Un glifo simple con un solo contorno rectangular (en el sentido de las agujas del reloj)."""
    puntos = [(x0, y0), (x0, y1), (x1, y1), (x1, y0)]
    dx, dy, antes = [], [], (0, 0)
    for p in puntos:
        dx.append(p[0] - antes[0])
        dy.append(p[1] - antes[1])
        antes = p
    glifo = (struct.pack(">hhhhh", 1, x0, y0, x1, y1) + struct.pack(">HH", 3, 0) + bytes([1] * 4)
             + struct.pack(">4h", *dx) + struct.pack(">4h", *dy))
    return glifo + b"\0" * (-len(glifo) % 4)


def fuente_ttf():
    """Bytes de una TrueType con dos glifos: .notdef y el de todos los caracteres (un rectángulo del tamaño de la letra)."""
    glifo0 = _rectangulo(50, 0, 450, 700)
    glifo1 = _rectangulo(0, DESCENSO, ANCHO, ASCENSO)
    glyf = glifo0 + glifo1
    loca = struct.pack(">3H", 0, len(glifo0) // 2, (len(glifo0) + len(glifo1)) // 2)

    head = struct.pack(">IIIIHHqqhhhhHHhhh", 0x00010000, 0x00010000, 0, 0x5F0F3CF5, 0x000B, UNIDADES, 0, 0,
                       0, DESCENSO, ANCHO, ASCENSO, 0, 8, 2, 0, 0)
    hhea = struct.pack(">IhhhHhhhhhhhhhhhH", 0x00010000, ASCENSO, DESCENSO, 0, ANCHO, 0, 0, ANCHO, 1, 0, 0,
                       0, 0, 0, 0, 0, 2)
    maxp = struct.pack(">IHHHHHHHHHHHHHH", 0x00010000, 2, 4, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0)
    hmtx = struct.pack(">HhHh", ANCHO, 50, ANCHO, 0)
    # cmap formato 4: el espacio al glifo 1 y el segmento final obligatorio
    subtabla = struct.pack(">HHHHHHH", 4, 32, 0, 4, 4, 1, 0) + struct.pack(">HH", 0x0020, 0xFFFF) + struct.pack(">H", 0)
    subtabla += struct.pack(">HH", 0x0020, 0xFFFF) + struct.pack(">hh", 1 - 0x20, 1) + struct.pack(">HH", 0, 0)
    cmap = struct.pack(">HHHHI", 0, 1, 3, 1, 12) + subtabla
    os2 = struct.pack(">HhHHH" + "h" * 10 + "h" + "10s" + "IIII" + "4s" + "HHH" + "hhh" + "HH" + "II" + "hhHHH",
                      4, ANCHO, 400, 5, 0,
                      650, 700, 0, 140, 650, 700, 0, 480, 50, 250,
                      0, bytes(10), 0, 0, 0, 0, b"DMT ",
                      0x0040, 0x0020, 0x0020,
                      ASCENSO, DESCENSO, 0, ASCENSO, -DESCENSO, 1, 0,
                      500, 700, 0, 0x20, 1)
    nombres = {1: "DMT GlyphLess", 2: "Regular", 3: "DMT GlyphLess Regular", 4: "DMT GlyphLess Regular",
               5: "Version 1.0", 6: NOMBRE_PS}
    registros, cadenas = b"", b""
    for nid, texto in sorted(nombres.items()):
        t = texto.encode("utf-16-be")
        registros += struct.pack(">HHHHHH", 3, 1, 0x409, nid, len(t), len(cadenas))
        cadenas += t
    name = struct.pack(">HHH", 0, len(nombres), 6 + 12 * len(nombres)) + registros + cadenas
    post = struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 1, 0, 0, 0, 0)

    tablas = {b"OS/2": os2, b"cmap": cmap, b"glyf": glyf, b"head": head, b"hhea": hhea, b"hmtx": hmtx,
              b"loca": loca, b"maxp": maxp, b"name": name, b"post": post}
    n = len(tablas)
    potencia = 2 ** int(math.log2(n))
    cabecera = struct.pack(">IHHHH", 0x00010000, n, potencia * 16, int(math.log2(potencia)), n * 16 - potencia * 16)
    inicio = 12 + 16 * n
    directorio, cuerpo, pos_head = b"", b"", 0
    for etiqueta in sorted(tablas):
        datos = tablas[etiqueta]
        if etiqueta == b"head":
            pos_head = inicio + len(cuerpo)
        directorio += struct.pack(">4sIII", etiqueta, _checksum(datos), inicio + len(cuerpo), len(datos))
        cuerpo += datos + b"\0" * (-len(datos) % 4)
    fuente = cabecera + directorio + cuerpo
    ajuste = (0xB1B0AFBA - _checksum(fuente)) & 0xFFFFFFFF
    return fuente[:pos_head + 8] + struct.pack(">I", ajuste) + fuente[pos_head + 12:]


def to_unicode():
    """CMap que devuelve cada código tal cual: el código de cada carácter es su Unicode (UTF-16)."""
    rangos = [f"<{a:02X}00> <{a:02X}FF> <{a:02X}00>" for a in range(256)]
    bloques = []
    for i in range(0, len(rangos), 100):            # la norma pide como mucho 100 por bloque
        parte = rangos[i:i + 100]
        bloques.append(f"{len(parte)} beginbfrange\n" + "\n".join(parte) + "\nendbfrange")
    return ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
            "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
            "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            + "\n".join(bloques)
            + "\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n")


def _objeto(doc, texto):
    xref = doc.get_new_xref()
    doc.update_object(xref, texto)
    return xref


def _stream(doc, datos):
    xref = _objeto(doc, "<<>>")
    doc.update_stream(xref, datos, compress=True)
    return xref


def crear_en(doc):
    """Agrega la fuente al documento (fitz.Document). Devuelve el xref del font Type0, para las páginas."""
    ttf = fuente_ttf()
    x_ttf = _stream(doc, ttf)
    doc.xref_set_key(x_ttf, "Length1", str(len(ttf)))
    x_mapa = _stream(doc, b"\x00\x01" * 65536)          # todo código (CID) al glifo 1, el vacío
    x_uni = _stream(doc, to_unicode().encode("ascii"))
    x_desc = _objeto(doc, f"<< /Type /FontDescriptor /FontName /{NOMBRE_PS} /Flags 5 "
                          f"/FontBBox [0 {DESCENSO} {ANCHO} {ASCENSO}] /ItalicAngle 0 /Ascent {ASCENSO} "
                          f"/Descent {DESCENSO} /CapHeight 700 /StemV 80 /FontFile2 {x_ttf} 0 R >>")
    x_cid = _objeto(doc, f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{NOMBRE_PS} "
                         f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
                         f"/FontDescriptor {x_desc} 0 R /DW {ANCHO} /CIDToGIDMap {x_mapa} 0 R >>")
    return _objeto(doc, f"<< /Type /Font /Subtype /Type0 /BaseFont /{NOMBRE_PS} /Encoding /Identity-H "
                        f"/DescendantFonts [{x_cid} 0 R] /ToUnicode {x_uni} 0 R >>")
