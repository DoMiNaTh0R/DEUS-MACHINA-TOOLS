# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Lo que hay detrás de Reparar (PDF):
  · que_es: qué es de verdad un archivo que se llama .pdf (muchos «PDF dañados» son una foto o una página web).
  · danos: qué páginas de un PDF que sí abre traen partes que no se pueden leer.
  · rearmar: un PDF al que le falta el final (la descarga cortada) pierde su lista de páginas aunque las páginas sigan
    ahí; se buscan una por una en lo que quedó del archivo y se les hace una lista nueva.
"""
import os
import re
import zipfile
import zlib

from deus_machina.nucleo.carga import candado_pdf, fitz

IMAGEN, PDF, OTRO = "imagen", "pdf", "otro"
_FIRMAS = [
    (b"\xff\xd8\xff", IMAGEN, "una imagen JPG", ".jpg"), (b"\x89PNG\r\n\x1a\n", IMAGEN, "una imagen PNG", ".png"),
    (b"GIF87a", IMAGEN, "una imagen GIF", ".gif"), (b"GIF89a", IMAGEN, "una imagen GIF", ".gif"),
    (b"II*\x00", IMAGEN, "una imagen TIFF", ".tif"), (b"MM\x00*", IMAGEN, "una imagen TIFF", ".tif"),
    (b"8BPS", IMAGEN, "una imagen de Photoshop (PSD)", ".psd"), (b"\xff\x0a", IMAGEN, "una imagen JPEG XL", ".jxl"),
    (b"\x00\x00\x00\x0cJXL ", IMAGEN, "una imagen JPEG XL", ".jxl"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", OTRO, "un documento de Office antiguo (.doc, .xls o .ppt)", ""),
    (b"{\\rtf", OTRO, "un documento de texto RTF (.rtf)", ""), (b"%!PS", OTRO, "un archivo PostScript (.ps)", ""),
    (b"Rar!\x1a\x07", OTRO, "un archivo comprimido RAR (.rar)", ""), (b"7z\xbc\xaf\x27\x1c", OTRO, "un archivo comprimido 7-Zip (.7z)", ""),
    (b"\x1f\x8b", OTRO, "un archivo comprimido GZIP (.gz)", ""), (b"\x1aE\xdf\xa3", OTRO, "un video (.mkv o .webm)", ""),
    (b"ID3", OTRO, "un audio MP3", ""), (b"fLaC", OTRO, "un audio FLAC", ""), (b"OggS", OTRO, "un audio OGG", ""),
    (b"MZ", OTRO, "un programa de Windows (.exe): si no sabes de dónde salió, no lo abras", ""),
    (b"SQLite format 3", OTRO, "una base de datos", "")]
_DENTRO_ZIP = (("word/", "un documento de Word (.docx)"), ("xl/", "un libro de Excel (.xlsx)"),
               ("ppt/", "una presentación de PowerPoint (.pptx)"), ("META-INF/container.xml", "un libro electrónico (.epub)"),
               ("content.xml", "un documento de LibreOffice (.odt, .ods u .odp)"))
# Los avisos de MuPDF que son partes perdidas (los demás, de fuentes y perfiles de color, los trae cualquier PDF sano)
_GRAVES = re.compile(r"zlib error|syntax error|format error|repairing|truncated|premature|corrupt|cannot (?:find|load|decode|open|read)"
                     r"|out of range|invalid (?:object|stream|xref|key)|error in", re.I)


def que_es(ruta):
    """
    (tipo, texto, extensión): tipo es PDF, IMAGEN u OTRO; texto, "una imagen JPG"; extensión, la que le toca si es una
    imagen. (OTRO, "", "") si no se reconoce: puede ser un PDF con el principio perdido.
    """
    with open(ruta, "rb") as f:
        inicio = f.read(65536)
    if not inicio:
        return OTRO, "un archivo vacío (0 bytes)", ""
    if b"%PDF-" in inicio[:1024]:
        return PDF, "un PDF", ""
    for firma, tipo, texto, ext in _FIRMAS:
        if inicio.startswith(firma):
            return tipo, texto, ext
    if inicio[:2] == b"BM" and len(inicio) > 14 and int.from_bytes(inicio[10:14], "little") in range(26, 2048):
        return IMAGEN, "una imagen BMP", ".bmp"
    if inicio[:4] == b"RIFF":
        que = {b"WEBP": (IMAGEN, "una imagen WEBP", ".webp"), b"AVI ": (OTRO, "un video AVI", ""), b"WAVE": (OTRO, "un audio WAV", "")}
        return que.get(inicio[8:12], (OTRO, "un archivo multimedia", ""))
    if inicio[4:8] == b"ftyp":
        marca = inicio[8:12].lower()
        if marca in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
            return IMAGEN, "una imagen HEIC", ".heic"
        if marca in (b"avif", b"avis"):
            return IMAGEN, "una imagen AVIF", ".avif"
        return OTRO, "un audio M4A" if marca.startswith(b"m4a") else "un video (.mp4 o .mov)", ""
    if inicio[:2] == b"PK":
        try:
            with zipfile.ZipFile(ruta) as z:
                nombres = z.namelist()
            for empieza, texto in _DENTRO_ZIP:
                if any(n.startswith(empieza) for n in nombres):
                    return OTRO, texto, ""
        except Exception:
            pass
        return OTRO, "un archivo comprimido ZIP (.zip)", ""
    if b"%PDF-" in inicio or b" obj" in inicio and b"endobj" in inicio:
        return PDF, "un PDF", ""
    if not inicio.strip(b"\x00"):
        return OTRO, "un archivo que solo trae ceros (la copia o la descarga nunca escribió su contenido)", ""
    texto = _como_texto(inicio)
    if texto is None:
        return OTRO, "", ""
    limpio = texto.lstrip("\ufeff \t\r\n").lower()
    if "<svg" in limpio[:2000] and limpio.startswith(("<?xml", "<svg", "<!--", "<!doctype svg")):
        return IMAGEN, "una imagen SVG", ".svg"
    if limpio.startswith(("<!doctype html", "<html", "<head", "<body")) or "<html" in limpio[:2000]:
        return OTRO, "una página web (HTML): pasa cuando la descarga falló o el sitio pedía iniciar sesión", ""
    if limpio.startswith("<?xml"):
        return OTRO, "un archivo XML", ""
    return OTRO, "un archivo de texto", ""


def _como_texto(datos):
    """Los datos como texto si de verdad lo parecen; None si no."""
    for codigo in ("utf-8", "utf-16" if datos[:2] in (b"\xff\xfe", b"\xfe\xff") else "cp1252"):
        try:
            texto = datos.decode(codigo)
        except UnicodeDecodeError as e:
            if codigo != "utf-8" or e.start < len(datos) - 4:       # el corte de los 64 KB puede partir la última letra
                continue
            texto = datos[:e.start].decode(codigo)
        raros = sum(1 for c in texto if ord(c) < 32 and c not in "\t\r\n\f\v" or 0x7f <= ord(c) < 0xa0)
        return texto if raros <= len(texto) * 0.02 else None
    return None


def danos(doc, avanzar=None, cortar=None):
    """
    Los números (desde 1) de las páginas con partes que no se pueden leer. Hay que dibujarlas: el texto y las imágenes
    dañadas no se notan hasta que se leen. Un documento de fitz ya abierto; llamar con el candado de PDF tomado.
    """
    malas = []
    fitz.TOOLS.reset_mupdf_warnings()
    for i in range(doc.page_count):
        if cortar and cortar():
            break
        try:
            pagina = doc.load_page(i)
            k = 200 / max(1.0, pagina.rect.width, pagina.rect.height)
            pagina.get_pixmap(matrix=fitz.Matrix(k, k))
            avisos = fitz.TOOLS.mupdf_warnings()
        except Exception as e:
            avisos = f"error in {e}"
        if _GRAVES.search(avisos):
            malas.append(i + 1)
        fitz.TOOLS.reset_mupdf_warnings()
        if avanzar:
            avanzar((i + 1) / doc.page_count)
    return malas


# ------------------------------------------------------------------------------
#   Rearmar: buscar las páginas en lo que quedó del archivo
# ------------------------------------------------------------------------------
_OBJETO = re.compile(rb"(?<!\d)(\d{1,8})[ \t\r\n]+(\d{1,5})[ \t\r\n]+obj(?![a-z])")
_ES_PAGINA = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_ES_ARBOL = re.compile(rb"/Type\s*/Pages(?![A-Za-z])")
_PADRE = re.compile(rb"/Parent\s+(\d+)\s+\d+\s+R")
_REF = re.compile(rb"(\d+)\s+\d+\s+R")


def _leer_objetos(datos):
    """{número: (generación, contenido)} de cada objeto completo del archivo, también los guardados en paquetes."""
    objetos, pos = {}, 0
    while True:
        m = _OBJETO.search(datos, pos)
        if not m:
            break
        desde = m.end()
        fin = datos.find(b"endobj", desde)
        flujo = datos.find(b"stream", desde)
        if 0 <= flujo and (fin < 0 or flujo < fin):         # dentro de un flujo puede haber cualquier cosa, hasta "endobj"
            cierre = datos.find(b"endstream", flujo + 6)
            fin = datos.find(b"endobj", cierre) if cierre >= 0 else -1
        if fin < 0:
            pos = desde                                     # se quedó a medias: el siguiente puede estar completo
            continue
        objetos[int(m[1])] = (int(m[2]), datos[desde:fin].strip())
        pos = fin + 6
    for _gen, cuerpo in list(objetos.values()):
        cabeza = cuerpo[:cuerpo.find(b"stream")] if b"stream" in cuerpo else b""
        if not re.search(rb"/Type\s*/ObjStm", cabeza):
            continue
        n, primero = re.search(rb"/N\s+(\d+)", cabeza), re.search(rb"/First\s+(\d+)", cabeza)
        if not n or not primero:
            continue
        bruto = cuerpo[cuerpo.find(b"stream") + 6:].lstrip(b"\r").removeprefix(b"\n")
        try:
            texto = zlib.decompressobj().decompress(bruto) if b"FlateDecode" in cabeza else bruto
            numeros = [int(v) for v in texto[:int(primero[1])].split()[:2 * int(n[1])]]
        except (zlib.error, ValueError):
            continue
        inicios = [int(primero[1]) + v for v in numeros[1::2]] + [len(texto)]
        for k, numero in enumerate(numeros[::2]):
            objetos.setdefault(numero, (0, texto[inicios[k]:inicios[k + 1]].strip()))
    return objetos


def _valor(cuerpo, clave):
    """El valor de una clave del diccionario (número, referencia, [lista] o <<diccionario>>), tal cual; None si no está."""
    m = re.search(re.escape(clave) + rb"(?![A-Za-z])\s*", cuerpo)
    if not m:
        return None
    resto = cuerpo[m.end():]
    for abre, cierra in ((b"<<", b">>"), (b"[", b"]")):
        if resto.startswith(abre):
            hondo = i = 0
            while i < len(resto):
                if resto.startswith(abre, i):
                    hondo, i = hondo + 1, i + len(abre)
                elif resto.startswith(cierra, i):
                    hondo, i = hondo - 1, i + len(cierra)
                    if not hondo:
                        return resto[:i]
                else:
                    i += 1
            return None
    m = re.match(rb"\d+\s+\d+\s+R|[-\d.]+", resto)
    return m[0] if m else None


def rearmar(ruta):
    """
    (bytes de un PDF nuevo con las páginas encontradas, cuántas tenía el original o 0 si no se sabe). (None, 0) si no
    quedó ninguna, o si está cifrado (sin su clave no hay nada que leer).
    """
    with open(ruta, "rb") as f:
        datos = f.read()
    if re.search(rb"/Encrypt\s*(?:<<|\d+\s+\d+\s+R)", datos):
        return None, 0
    objetos = _leer_objetos(datos)
    paginas, tenia = [], 0
    for numero, (_g, cuerpo) in objetos.items():
        if _ES_ARBOL.search(cuerpo):
            cuantas = _valor(cuerpo, b"/Count")
            if cuantas and cuantas.isdigit() and not _PADRE.search(cuerpo):        # solo la raíz cuenta todas
                tenia = max(tenia, int(cuantas))
        elif _ES_PAGINA.search(cuerpo) and b"stream" not in cuerpo:
            contenido = _valor(cuerpo, b"/Contents")
            if contenido is None or any(int(r) in objetos for r in _REF.findall(contenido)):     # None: una hoja en blanco
                paginas.append(numero)
    if not paginas:
        return None, 0

    # El orden: el del árbol de páginas donde se conserve y, para las demás, el del archivo
    lugar = {}

    def _recorrer(numero, vistos):
        if numero in vistos or numero not in objetos:
            return
        vistos.add(numero)
        cuerpo = objetos[numero][1]
        if _ES_ARBOL.search(cuerpo):
            for r in _REF.findall(_valor(cuerpo, b"/Kids") or b""):
                _recorrer(int(r), vistos)
        elif numero not in lugar:
            lugar[numero] = len(lugar)

    vistos = set()
    for numero, (_g, cuerpo) in sorted(objetos.items(), key=lambda o: _PADRE.search(o[1][1]) is not None):
        if _ES_ARBOL.search(cuerpo):
            _recorrer(numero, vistos)
    orden = {n: i for i, n in enumerate(paginas)}
    if all(n in lugar for n in paginas):
        paginas.sort(key=lugar.get)
    else:
        paginas.sort(key=orden.get)

    raiz, catalogo = max(objetos) + 1, max(objetos) + 2
    for numero in paginas:
        gen, cuerpo = objetos[numero]
        for clave in (b"/MediaBox", b"/Resources", b"/Rotate", b"/CropBox"):      # lo que heredaba del árbol que se perdió
            padre, saltos = _PADRE.search(cuerpo), 0
            while _valor(cuerpo, clave) is None and padre and saltos < 20:
                de_arriba = objetos.get(int(padre[1]), (0, b""))[1]
                valor = _valor(de_arriba, clave)
                if valor is not None:
                    cuerpo = cuerpo.replace(b"<<", b"<<" + clave + b" " + valor + b" ", 1)
                    break
                padre, saltos = _PADRE.search(de_arriba), saltos + 1
        nuevo = b"/Parent %d 0 R" % raiz
        cuerpo = _PADRE.sub(nuevo, cuerpo) if _PADRE.search(cuerpo) else cuerpo.replace(b"<<", b"<<" + nuevo, 1)
        objetos[numero] = (gen, cuerpo)
    hijos = b" ".join(b"%d %d R" % (n, objetos[n][0]) for n in paginas)
    objetos[raiz] = (0, b"<</Type/Pages/Count %d/MediaBox[0 0 612 792]/Kids[%s]>>" % (len(paginas), hijos))
    objetos[catalogo] = (0, b"<</Type/Catalog/Pages %d 0 R>>" % raiz)

    salida, tabla = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), [b"xref\n0 1\n0000000000 65535 f \n"]
    for numero in sorted(objetos):
        gen, cuerpo = objetos[numero]
        if not numero or re.search(rb"/Type\s*/(?:ObjStm|XRef)(?![A-Za-z])", cuerpo[:400]):
            continue
        tabla.append(b"%d 1\n%010d %05d n \n" % (numero, len(salida), gen))
        salida += b"%d %d obj\n" % (numero, gen) + cuerpo + b"\nendobj\n"
    inicio = len(salida)
    salida += b"".join(tabla) + b"trailer\n<</Size %d/Root %d 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (catalogo + 1, catalogo, inicio)
    return bytes(salida), tenia


def guardar_rearmado(ruta, salida):
    """Rearma el PDF y lo guarda ya limpio en 'salida'. Devuelve (páginas guardadas, cuántas tenía el original)."""
    datos, tenia = rearmar(ruta)
    if not datos:
        return 0, 0
    with candado_pdf, fitz.open(stream=datos, filetype="pdf") as doc:
        buenas = []
        for i in range(doc.page_count):
            try:
                doc.load_page(i).get_text("text")
                buenas.append(i)
            except Exception as e:
                print(f"[PDF] La pág. {i + 1} de {os.path.basename(ruta)} no se pudo rescatar: {e}")
        if not buenas:
            return 0, tenia
        if len(buenas) < doc.page_count:
            doc.select(buenas)
        doc.save(salida, garbage=4, clean=True, deflate=True)
        return len(buenas), tenia
