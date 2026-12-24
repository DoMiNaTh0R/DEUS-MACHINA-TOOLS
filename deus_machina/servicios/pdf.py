# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Herramientas PDF: unir, dividir, convertir, comprimir (y pasar a grises) con Ghostscript, y reparar."""
import concurrent.futures
import io
import os
import re
import shutil
import subprocess
import tempfile
import threading

from deus_machina.nucleo.archivos import _plural_pag, _ruta_unica, _ruta_unica_reservando
from deus_machina.nucleo.carga import Image, ImageOps, candado_pdf, fitz, pypdf
from deus_machina.nucleo.ffmpeg import get_startup_info
from deus_machina.nucleo.procesos import _correr_cancelable
from deus_machina.nucleo.rutas import carpeta_app


NIVELES_COMPRESION = [
    "1. Ligera (Alta Calidad | 300 DPI)",
    "2. Equilibrada (Estándar | 150 DPI)",
    "3. Alta Compresión (Pantalla | 72 DPI)",
    "4. Extrema (Email/Web | 50 DPI)",
]
EXT_IMAGENES_PDF = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}
# DPI de salida para PDF -> Imagen (300 DPI: calidad de impresión)
PDF_IMG_DPI = 300
# DPI de Imágenes a PDF: con A4 es el máximo de la imagen sobre la hoja; sin A4, el tamaño de la hoja
IMG_PDF_DPI = 300
DPIS_IMAGEN = (72, 144, 200, 300)
NOMBRE_UNIDO = "Unido_Completo"
# Formas de dividir: (texto, clave)
MODOS_DIVIDIR = (("Extraer a un solo PDF", "extraer"), ("Un PDF por cada rango", "rangos"),
                 ("Un PDF cada N páginas", "cada"), ("Un PDF por página", "paginas"))
_PROHIBIDOS = '<>:"/\\|?*\n\r\t'


class ErrorPDF(Exception):
    """Algo que se le explica al usuario tal cual."""


class FaltaGhostscript(Exception):
    """No hay Ghostscript en esta PC."""


def revisar_pdf(ruta):
    """
    Cuántas páginas tiene. Lanza ErrorPDF con un mensaje claro si ya no está, pide contraseña o está dañado
    (en vez de dejar pasar el error en inglés de la librería).
    """
    nombre = os.path.basename(ruta)
    if not os.path.exists(ruta):
        raise ErrorPDF(f"«{nombre}» ya no existe.")
    try:
        with candado_pdf, fitz.open(ruta) as doc:
            if doc.needs_pass:
                raise ErrorPDF(f"«{nombre}» tiene contraseña: ábrelo y guárdalo sin ella para poder trabajarlo.")
            if not doc.is_pdf:
                raise ErrorPDF(f"«{nombre}» no es un PDF.")
            return doc.page_count
    except ErrorPDF:
        raise
    except Exception as e:
        raise ErrorPDF(f"«{nombre}» está dañado o no es un PDF válido. Prueba con la pestaña Reparar.") from e


def _nombre_archivo(texto, defecto):
    """Lo que escribió el usuario como nombre, sin la extensión ni lo que Windows no admite."""
    limpio = "".join(c for c in str(texto or "") if c not in _PROHIBIDOS).strip(". ")
    if limpio.lower().endswith(".pdf"):
        limpio = limpio[:-4].strip(". ")
    return limpio[:120] or defecto


def find_ghostscript():
    """
    Busca el ejecutable de Ghostscript en este orden:
    1. Carpeta local 'tools/ghostscript' (Versión portable distribuida con la App).
    2. PATH del sistema.
    3. Carpetas de instalación estándar en Windows.
    """
    base_path = carpeta_app()

    # ------------------------------------------------------------------------
    # 1. PRIORIDAD MÁXIMA: Buscar en la carpeta local 'tools' (Tu distribución)
    # ------------------------------------------------------------------------
    # Buscamos específicamente la versión de consola ('c') para subprocess
    exes_buscados = ["gswin64c.exe", "gswin32c.exe"] 

    rutas_locales = [
        # Estructura recomendada: dist/tools/ghostscript/bin/gswin64c.exe
        os.path.join(base_path, "tools", "ghostscript", "bin"),
        # Estructura simple: dist/tools/ghostscript/gswin64c.exe
        os.path.join(base_path, "tools", "ghostscript")
    ]

    for ruta in rutas_locales:
        for exe in exes_buscados:
            full_path = os.path.join(ruta, exe)
            if os.path.exists(full_path):
                print(f"DEBUG: Ghostscript PORTABLE encontrado en: {full_path}")
                return full_path

    # ------------------------------------------------------------------------
    # 2. Intentar buscar en el PATH del sistema
    # ------------------------------------------------------------------------
    posibles = ["gswin64c", "gswin32c", "gs"]
    for cmd in posibles:
        ruta_path = shutil.which(cmd)
        if ruta_path:
            print(f"DEBUG: Ghostscript encontrado en PATH: {ruta_path}")
            return ruta_path

    # ------------------------------------------------------------------------
    # 3. Búsqueda MANUAL INTELIGENTE en C:\Program Files\gs\
    # ------------------------------------------------------------------------
    rutas_base_sistema = [
        r"C:\Program Files\gs",
        r"C:\Program Files (x86)\gs"
    ]

    for base in rutas_base_sistema:
        if os.path.exists(base):
            try:
                # Listamos carpetas y ordenamos reverse para intentar la versión más nueva
                carpetas = [d for d in os.listdir(base) if d.startswith("gs")]
                carpetas.sort(reverse=True)

                for carpeta in carpetas:
                    bin_path = os.path.join(base, carpeta, "bin")
                    for exe in exes_buscados:
                        full_path = os.path.join(bin_path, exe)
                        if os.path.exists(full_path):
                            print(f"DEBUG: Ghostscript encontrado en sistema manual: {full_path}")
                            return full_path
            except Exception:
                continue

    print("ERROR: No se encontró ninguna instalación de Ghostscript.")
    return None


def _fmt_bytes(n):
    """Convierte bytes a string legible con 2 decimales (KB o MB)."""
    if n >= 1_048_576:
        return f"{n / 1_048_576:.2f} MB"
    return f"{n / 1_024:.2f} KB"


# Ghostscript usa la API ANSI de Windows: no abre rutas de más de 260
# caracteres. Por encima de este margen se trabaja con copias en una carpeta
# temporal corta y el resultado se mueve al destino real.
GS_LARGO_SEGURO = 230


class _Cortado(Exception):
    """Se pidió detener (se cierra la app): Ghostscript se mató y no hay resultado."""


def _gs_comprimir(gs_exe, entrada, salida, preset, dpi, debe_parar=None, grises=False):
    """
    Corre Ghostscript una vez. Si las rutas son largas (o si falla por eso),
    reintenta con copias en una carpeta temporal de ruta corta.
    Devuelve (ok, detalle) — 'detalle' explica el fallo para el resumen.
    debe_parar(): si se vuelve True, mata Ghostscript (no queda corriendo solo al cerrar la app).
    grises=True: además pasa todo (imágenes, texto y dibujos) a escala de grises.
    """
    a_grises = (["-sColorConversionStrategy=Gray", "-dProcessColorModel=/DeviceGray", "-dOverrideICC"] if grises else [])

    def _cmd(ent, sal):
        return [
            gs_exe,
            "-sDEVICE=pdfwrite",
            *a_grises,
            "-dCompatibilityLevel=1.4",
            "-dNOPAUSE",
            "-dQUIET",
            "-dBATCH",
            "-dSAFER",
            f"-dPDFSETTINGS={preset}",
            "-dColorImageDownsampleThreshold=1.0",
            "-dGrayImageDownsampleThreshold=1.0",
            "-dMonoImageDownsampleThreshold=1.0",
            f"-dColorImageResolution={dpi}",
            f"-dGrayImageResolution={dpi}",
            f"-dMonoImageResolution={dpi}",
            "-dDownsampleColorImages=true",
            "-dDownsampleGrayImages=true",
            "-dDownsampleMonoImages=true",
            # Esto evita que rote páginas automáticamente si no debe
            "-dAutoRotatePages=/None",
            # Ghostscript toma '%' de -sOutputFile como patrón (%d = nº de página)
            "-sOutputFile=" + sal.replace("%", "%%"),
            ent,
        ]

    def _correr(ent, sal):
        try:
            p = _correr_cancelable(
                _cmd(ent, sal), debe_parar=debe_parar,
                startupinfo=get_startup_info(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                text=True, encoding="utf-8", errors="replace")
        except Exception as e:
            if debe_parar and debe_parar():
                raise _Cortado() from e
            raise
        salida_txt = ((p.stderr or "") + "\n" + (p.stdout or "")).strip()
        return p.returncode, salida_txt

    def _ultima_linea(txt):
        lineas = [l.strip() for l in (txt or "").splitlines() if l.strip()]
        return lineas[-1][:130] if lineas else ""

    rutas_largas = max(len(entrada), len(salida)) > GS_LARGO_SEGURO
    err = ""
    codigo = -1
    if not rutas_largas:
        codigo, err = _correr(entrada, salida)
        if codigo == 0 and os.path.isfile(salida):
            return True, ""
        try:
            if os.path.exists(salida):
                os.remove(salida)
        except OSError:
            pass

    # --- Plan B: rutas cortas en la carpeta temporal de la sesión ---
    tmp_dir = None
    try:
        tmp_dir = tempfile.mkdtemp(prefix="gs_")
        ent_corta = os.path.join(tmp_dir, "e.pdf")
        sal_corta = os.path.join(tmp_dir, "s.pdf")
        shutil.copy2(entrada, ent_corta)
        codigo2, err2 = _correr(ent_corta, sal_corta)
        if codigo2 != 0 or not os.path.isfile(sal_corta):
            detalle = _ultima_linea(err2) or _ultima_linea(err)
            return False, (f"Ghostscript no pudo procesarlo (código {codigo2})"
                           + (f": {detalle}" if detalle else ""))
        try:
            os.makedirs(os.path.dirname(salida), exist_ok=True)
            shutil.move(sal_corta, salida)
        except OSError as e_mov:
            if len(salida) > 255:
                return False, ("la ruta de destino es demasiado larga para Windows "
                               f"({len(salida)} caracteres): guarda en una carpeta más corta")
            return False, f"no se pudo guardar el archivo final: {str(e_mov)[:90]}"
        if rutas_largas:
            print(f"[PDF] Ruta larga ({max(len(entrada), len(salida))} caracteres): "
                  f"se comprimió usando una carpeta temporal corta.")
        return True, ""
    except OSError as e_copia:
        return False, f"no se pudo preparar el archivo para comprimir: {str(e_copia)[:90]}"
    finally:
        if tmp_dir:
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _pdf_insertar_imagen(doc, path, op):
    """
    Agrega UNA imagen como página nueva de 'doc' (PyMuPDF). Solo esta imagen
    está decodificada en memoria. Las transparencias se componen sobre blanco.
      · Sin 'Forzar A4': la hoja mide lo que la imagen impresa a op['dpi'] (todos sus píxeles).
      · 'Forzar A4': hoja A4 real (595×842 pt) y la imagen a op['dpi'] (150/300).
    Un JPG que no necesita girarse ni reducirse se incrusta tal cual (sin recomprimir).
    Con A4, el DPI elegido es un TECHO, no una meta: si la imagen trae menos resolución
    de la que pide ese DPI, se deja como está (nunca se amplía: inventar píxeles
    solo engordaría el PDF sin mejorar nada).
    Devuelve (se_redujo, dpi_real_en_la_hoja).
    """
    A4_W, A4_H = 595.28, 841.89
    with open(path, "rb") as fh:
        crudo = fh.read()
    with Image.open(io.BytesIO(crudo)) as im0:
        try:
            orientacion = im0.getexif().get(0x0112, 1) or 1
        except Exception:
            orientacion = 1
        jpg_directo = im0.format == "JPEG" and im0.mode in ("RGB", "L") and orientacion == 1
        img = ImageOps.exif_transpose(im0)
    w_px, h_px = img.size

    if op.get("a4"):
        pw, ph = (A4_H, A4_W) if op.get("horizontal") else (A4_W, A4_H)
        margen = min(pw, ph) * 0.05 if op.get("margen") else 0
        caja_w, caja_h = pw - 2 * margen, ph - 2 * margen
        escala = min(caja_w / w_px, caja_h / h_px)
        ancho_pt, alto_pt = w_px * escala, h_px * escala
        x0, y0 = margen + (caja_w - ancho_pt) / 2, margen + (caja_h - alto_pt) / 2
        rect = fitz.Rect(x0, y0, x0 + ancho_pt, y0 + alto_pt)
        dpi = int(op.get("dpi") or 150)
        max_w = max(1, round(ancho_pt / 72 * dpi))
        max_h = max(1, round(alto_pt / 72 * dpi))
        reducir = w_px > max_w * 1.02 or h_px > max_h * 1.02
        calidad = 90 if dpi >= 300 else 85
        # Resolución real que tendrá la imagen sobre la hoja
        dpi_real = dpi if reducir else round(min(w_px / max(ancho_pt / 72, 0.01),
                                                 h_px / max(alto_pt / 72, 0.01)))
    else:
        # La hoja mide lo que la imagen impresa a ese DPI, con TODOS sus píxeles: a 300 DPI una foto de
        # 2480×3508 da una hoja A4. (Antes cada píxel era un punto: una foto grande daba hojas de más de un metro.)
        dpi = int(op.get("dpi") or IMG_PDF_DPI)
        pw, ph = w_px * 72.0 / dpi, h_px * 72.0 / dpi
        rect = fitz.Rect(0, 0, pw, ph)
        reducir, calidad, dpi_real = False, 90, None

    if jpg_directo and not reducir:
        datos = crudo
    else:
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            fondo = Image.new("RGB", rgba.size, (255, 255, 255))
            fondo.paste(rgba, mask=rgba.split()[3])
            img = fondo
        elif img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if reducir:
            img = img.resize((max_w, max_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=calidad, optimize=True)
        datos = buf.getvalue()
    img = None

    page = doc.new_page(width=pw, height=ph)
    page.insert_image(rect, stream=datos)
    return reducir, dpi_real


def estimar_compresion(rutas, nivel):
    """Un RANGO de estimación realista según la agresividad del nivel."""
    total_mb = sum(os.path.getsize(f) for f in rutas if os.path.exists(f)) / (1024 * 1024)
    bajo, alto = 1.0, 1.0
    if "1." in nivel:
        bajo, alto = 0.80, 0.95
    elif "2." in nivel:
        bajo, alto = 0.60, 0.80
    elif "3." in nivel:
        bajo, alto = 0.40, 0.60
    elif "4." in nivel:
        bajo, alto = 0.20, 0.40
    return f"Origen: {total_mb:.1f} MB  ➜  Estimado: {total_mb * bajo:.1f} – {total_mb * alto:.1f} MB"


def _marcadores(doc_src, titulo, inicio, con_titulo):
    """
    Los marcadores (el índice) de un PDF, movidos a donde quedó dentro del unido. Con varios archivos,
    cada uno lleva además un marcador con su nombre y los suyos van debajo.
    """
    salida = [[1, titulo, inicio + 1]] if con_titulo else []
    baja = 1 if con_titulo else 0
    nivel_antes = 1 if con_titulo else 0
    try:
        originales = doc_src.get_toc(simple=True)
    except Exception:
        originales = []
    for nivel, texto, pagina in originales:
        if not 1 <= pagina <= doc_src.page_count:
            continue                                # marcador que no apunta a ninguna página
        nivel = min(max(1, nivel) + baja, nivel_antes + 1)      # un índice no puede saltarse niveles
        salida.append([nivel, str(texto).strip() or "(sin título)", pagina + inicio])
        nivel_antes = nivel
    return salida


def _numeros(doc, xref, clave):
    """Los números de una lista del PDF ('[0 0 595 842]'), también si está guardada aparte. [] si no hay."""
    tipo, valor = doc.xref_get_key(xref, clave)
    if tipo == "xref":
        valor = doc.xref_object(int(valor.split()[0]))
    try:
        return [float(n) for n in valor.strip().strip("[]").split()] if tipo in ("array", "xref") else []
    except ValueError:
        return []


def _caja_visible(doc, xref):
    """Lo que se ve de una página, en sus propias medidas (sin girar): x0, y0, x1, y1."""
    def _caja(clave):
        n = _numeros(doc, xref, clave)
        return (min(n[0], n[2]), min(n[1], n[3]), max(n[0], n[2]), max(n[1], n[3])) if len(n) == 4 else None

    hoja = _caja("MediaBox") or (0.0, 0.0, 612.0, 792.0)
    corte = _caja("CropBox")
    if corte:
        x0, y0, x1, y1 = max(hoja[0], corte[0]), max(hoja[1], corte[1]), min(hoja[2], corte[2]), min(hoja[3], corte[3])
        if x1 > x0 and y1 > y0:
            return x0, y0, x1, y1
    return hoja


# Las medidas de una nota, un enlace o un campo: dónde está y los trazos que lleva
_MEDIDAS_NOTA = ("Rect", "QuadPoints", "Vertices", "L", "CL")


def _poner_en_hojas(doc, desde, ancho, alto):
    """
    Las páginas de 'desde' en adelante quedan en hojas de ese tamaño, enteras y centradas. El contenido se encoge o se
    agranda como una sola pieza, y con él los enlaces, las notas y los campos de formulario, que siguen funcionando.
    """
    cambios = {}                # página -> (escala, x, y, ancho y alto de su hoja)
    for n in range(desde, doc.page_count):
        pagina = doc[n]
        xref = pagina.xref
        x0, y0, x1, y1 = _caja_visible(doc, xref)
        # El giro de la página se queda: la hoja se acuesta por dentro para que girada mida lo pedido
        w, h = (alto, ancho) if pagina.rotation in (90, 270) else (ancho, alto)
        escala = min(w / (x1 - x0), h / (y1 - y0))
        dx, dy = (w - escala * (x1 - x0)) / 2 - escala * x0, (h - escala * (y1 - y0)) / 2 - escala * y0
        cambios[xref] = (escala, dx, dy, w, h)
        contenido, recursos = pagina.read_contents(), doc.xref_get_key(xref, "Resources")
        pieza = doc.get_new_xref()
        doc.update_object(pieza, f"<</Type/XObject/Subtype/Form/BBox[{x0:g} {y0:g} {x1:g} {y1:g}]"
                                 f"/Resources {recursos[1] if recursos[0] in ('dict', 'xref') else '<<>>'}>>")
        doc.update_stream(pieza, contenido, new=True)
        dibujo = doc.get_new_xref()
        doc.update_object(dibujo, "<<>>")
        doc.update_stream(dibujo, f"q {escala:.6f} 0 0 {escala:.6f} {dx:.4f} {dy:.4f} cm /DmtHoja Do Q".encode(), new=True)
        doc.xref_set_key(xref, "Contents", f"{dibujo} 0 R")
        doc.xref_set_key(xref, "Resources", f"<</XObject<</DmtHoja {pieza} 0 R>>>>")
        doc.xref_set_key(xref, "MediaBox", f"[0 0 {w} {h}]")
        for sobra in ("CropBox", "BleedBox", "TrimBox", "ArtBox", "UserUnit"):
            if doc.xref_get_key(xref, sobra)[0] != "null":
                doc.xref_set_key(xref, sobra, "null")

    for xref, (escala, dx, dy, _w, _h) in cambios.items():
        def _mover(numeros):
            return " ".join(f"{v * escala + (dy if i % 2 else dx):.3f}" for i, v in enumerate(numeros))

        for nota in _notas_de(doc, xref):
            for clave in _MEDIDAS_NOTA:
                numeros = _numeros(doc, nota, clave)
                if numeros:
                    doc.xref_set_key(nota, clave, f"[{_mover(numeros)}]")
            tipo, trazos = doc.xref_get_key(nota, "InkList")
            if tipo == "array":
                doc.xref_set_key(nota, "InkList", "[" + "".join(
                    f"[{_mover([float(v) for v in t.split()])}]" for t in re.findall(r"\[([^\[\]]+)\]", trazos)) + "]")
            # Un enlace a otra página también dice a qué altura: se pasa a la medida de esa hoja
            for clave in ("A/D", "Dest"):
                tipo, destino = doc.xref_get_key(nota, clave)
                m = re.match(r"\[\s*(\d+) 0 R\s*/XYZ\s+([-\d.]+)\s+([-\d.]+)(.*)\]$", destino, re.S) if tipo == "array" else None
                if m and int(m[1]) in cambios:
                    e, x, y, w, h = cambios[int(m[1])]
                    x, y = min(max(float(m[2]) * e + x, 0), w), min(max(float(m[3]) * e + y, 0), h)
                    doc.xref_set_key(nota, clave, f"[{m[1]} 0 R/XYZ {x:.3f} {y:.3f}{m[4]}]")


def _notas_de(doc, xref):
    """Las notas, enlaces y campos de una página (sus números de objeto)."""
    tipo, valor = doc.xref_get_key(xref, "Annots")
    if tipo == "xref":
        valor = doc.xref_object(int(valor.split()[0]))
    return [int(n) for n in re.findall(r"(\d+) 0 R", valor)] if tipo in ("array", "xref") else []


def unir(lista, use_a4, force_landscape, destino, ctx, nombre=""):
    """
    Une los PDF con el nombre que se pida (por defecto Unido_Completo) y conserva los marcadores de cada
    uno. Devuelve el mensaje final o lanza ErrorPDF.
    """
    doc_out = None
    try:
        for pdf_path in lista:
            revisar_pdf(pdf_path)           # antes de empezar: uno con contraseña o dañado se dice claro
        with candado_pdf:
            doc_out = fitz.open()
        indice = []
        for n, pdf_path in enumerate(lista, start=1):
            ctx.estado(f"Uniendo… ({n}/{len(lista)})", "yellow")
            with candado_pdf:
                doc_src = fitz.open(pdf_path)
                try:
                    inicio = doc_out.page_count
                    doc_out.insert_pdf(doc_src)             # Modo Original: copia exacta
                    if use_a4:
                        # Modo A4 Forzado (puntos: 595 x 842)
                        _poner_en_hojas(doc_out, inicio, *((842, 595) if force_landscape else (595, 842)))
                    titulo = os.path.splitext(os.path.basename(pdf_path))[0]
                    indice += _marcadores(doc_src, titulo, inicio, len(lista) > 1)
                finally:
                    doc_src.close()
            ctx.progreso(n / len(lista))
        folder = destino.carpeta_para(lista[0])
        ctx.salida(folder)
        out = _ruta_unica(os.path.join(folder, f"{_nombre_archivo(nombre, NOMBRE_UNIDO)}.pdf"))
        with candado_pdf:
            if indice:
                try:
                    doc_out.set_toc(indice)
                except Exception as e:
                    print(f"[PDF] No se pudieron poner los marcadores: {e}")
            paginas = doc_out.page_count
            doc_out.save(out, garbage=1 if use_a4 else 0)
        return f"¡Éxito! Archivo creado: {os.path.basename(out)} ({_plural_pag(paginas)})"
    finally:
        if doc_out is not None:
            try:
                with candado_pdf:
                    doc_out.close()
            except Exception:
                pass


def interpretar_paginas(page_str, total_pages):
    """Lo que escribió el usuario ('1-3, 5') a índices ordenados. Lanza ErrorPDF si no tiene sentido."""
    paginas = set()
    for part in page_str.split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:                      # Rango (ej: 2-5)
            try:
                start, end = map(int, part.split('-'))
            except ValueError:
                raise ErrorPDF(f"'{part}' no es un formato válido.")
            if start < 1 or end > total_pages:
                raise ErrorPDF(f"El rango '{part}' es imposible. El PDF solo tiene {total_pages} páginas.")
            if start > end:
                raise ErrorPDF(f"El rango '{part}' está al revés.")
            for p in range(start, end + 1):
                paginas.add(p - 1)
        else:                                # Número suelto (ej: 8)
            try:
                p = int(part)
            except ValueError:
                raise ErrorPDF(f"'{part}' no es un número.")
            if p < 1 or p > total_pages:
                raise ErrorPDF(f"Pides página {p}, pero el PDF solo tiene {total_pages}.")
            paginas.add(p - 1)
    if not paginas:
        raise ErrorPDF("No escribiste ninguna página válida.")
    return sorted(paginas)


def grupos_de_paginas(page_str, total):
    """'1-3, 5' -> [("1-3", [0, 1, 2]), ("5", [4])]: cada trozo entre comas, en el orden escrito."""
    grupos = []
    for parte in page_str.split(","):
        parte = parte.strip()
        if parte:
            grupos.append((parte.replace(" ", ""), interpretar_paginas(parte, total)))
    if not grupos:
        raise ErrorPDF("No escribiste ninguna página válida.")
    return grupos


def dividir(page_str, pdf_file, destino, ctx, modo="extraer", cada=1):
    """
    Saca páginas a PDF nuevos. modo: "extraer" (lo escrito, a un solo PDF), "rangos" (un PDF por cada trozo
    entre comas), "cada" (un PDF cada 'cada' páginas) o "paginas" (uno por página).
    Devuelve el mensaje final o lanza ErrorPDF.
    """
    total = revisar_pdf(pdf_file)
    ctx.estado("Verificando rangos...", "yellow")
    ctx.progreso(0)
    base_name = os.path.splitext(os.path.basename(pdf_file))[0]
    ancho = max(2, len(str(total)))
    if modo == "extraer":
        partes = [(f"{base_name}_extracto", interpretar_paginas(page_str, total))]
    elif modo == "rangos":
        partes = [(f"{base_name}_p{nombre}", idx) for nombre, idx in grupos_de_paginas(page_str, total)]
    elif modo == "cada":
        try:
            n = int(cada)
        except (TypeError, ValueError):
            n = 0
        if n < 1:
            raise ErrorPDF("Escribe cada cuántas páginas quieres cortar (1 o más).")
        partes = [(f"{base_name}_p{i + 1:0{ancho}d}-{min(i + n, total):0{ancho}d}", list(range(i, min(i + n, total))))
                  for i in range(0, total, n)]
    else:
        partes = [(f"{base_name}_pag{i + 1:0{max(3, ancho)}d}", [i]) for i in range(total)]

    try:
        reader = pypdf.PdfReader(pdf_file)
        folder = destino.carpeta_para(pdf_file)
        ctx.salida(folder)
        ctx.estado("Extrayendo páginas...", "yellow")
        creados = []
        for i, (nombre, indices) in enumerate(partes):
            # append y no add_page: ese se traía, escondidas, las hojas a las que apuntan los enlaces de estas (un índice
            # se llevaba el libro entero) y dejaba fuera el formulario (en Chrome y Edge no se veía lo escrito)
            writer = pypdf.PdfWriter()
            writer.append(reader, pages=indices)
            out = _ruta_unica(os.path.join(folder, f"{nombre}.pdf"))
            with open(out, "wb") as f:
                writer.write(f)
            creados.append(out)
            ctx.progreso((i + 1) / len(partes))
            if len(partes) > 1:
                ctx.estado(f"Extrayendo páginas... ({i + 1}/{len(partes)})", "yellow")
    except ErrorPDF:
        raise
    except Exception as e:
        raise ErrorPDF(f"No se pudo dividir «{os.path.basename(pdf_file)}»: {str(e)[:90]}") from e
    ctx.progreso(1)
    if len(creados) == 1:
        return f"¡Listo! Archivo creado: {os.path.basename(creados[0])}"
    return f"¡Listo! {len(creados)} archivos creados, del {os.path.basename(creados[0])} al {os.path.basename(creados[-1])}"


def imagenes_a_pdf(lista, op, destino, ctx):
    """
    Arma el PDF página por página con PyMuPDF. En memoria hay UNA sola foto decodificada
    a la vez. Devuelve el mensaje final o lanza ErrorPDF.
    """
    doc = None
    try:
        ctx.estado("Procesando imágenes...", "yellow")
        with candado_pdf:
            doc = fitz.open()
        perdidas = reducidas = 0
        dpi_bajos = []          # las que ya venían por debajo del DPI elegido
        for n, path in enumerate(lista, start=1):
            if not os.path.exists(path):
                print(f"Imagen perdida: {path}")
                perdidas += 1
                continue
            ctx.estado(f"Procesando imágenes... ({n}/{len(lista)})", "yellow")
            ctx.progreso(n / len(lista))
            with candado_pdf:
                redujo, dpi_real = _pdf_insertar_imagen(doc, path, op)
            if redujo:
                reducidas += 1
            elif dpi_real:
                dpi_bajos.append(dpi_real)
        if doc.page_count == 0:
            raise ErrorPDF("No quedó ninguna imagen válida para crear el PDF.")
        folder = destino.carpeta_para(lista[0])
        ctx.salida(folder)
        out_path = _ruta_unica(os.path.join(folder, "Imagenes_Unidas.pdf"))
        with candado_pdf:
            doc.save(out_path, garbage=3, deflate=True)
        texto = f"¡PDF creado! {os.path.basename(out_path)} ({_plural_pag(doc.page_count)})"
        notas = []
        if op.get("a4"):
            # Qué pasó de verdad con el DPI elegido (es un techo, no una meta)
            dpi = int(op.get("dpi") or 150)
            if reducidas:
                notas.append(f"{reducidas} reducida{'s' if reducidas != 1 else ''} a {dpi} DPI")
            if dpi_bajos:
                notas.append(f"{len(dpi_bajos)} ya bajo {dpi} DPI (mín. {min(dpi_bajos)})")
        if perdidas:
            notas.append(f"{perdidas} no encontrada{'s' if perdidas != 1 else ''}")
        if notas:
            texto += " · " + " · ".join(notas)
        return texto
    finally:
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass


def pdf_a_imagenes(pdf_path, fmt, destino, ctx, dpi=PDF_IMG_DPI, paginas=""):
    """
    Exporta páginas como imagen a 'dpi'. paginas: "1-3, 5" o vacío para todas.
    Devuelve el mensaje final o lanza ErrorPDF.
    """
    total_doc = revisar_pdf(pdf_path)
    elegidas = interpretar_paginas(paginas, total_doc) if (paginas or "").strip() else list(range(total_doc))
    try:
        dpi = int(dpi)
    except (TypeError, ValueError):
        dpi = PDF_IMG_DPI
    dpi = max(36, min(600, dpi))
    doc = None
    try:
        ctx.estado("Extrayendo imágenes...", "yellow")
        with candado_pdf:
            doc = fitz.open(pdf_path)
        folder = destino.carpeta_para(pdf_path)
        ctx.salida(folder)
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        # PyMuPDF renderiza DIRECTO a la resolución final (72 DPI = escala 1.0)
        escala = dpi / 72.0
        total = len(elegidas)
        for n, i in enumerate(elegidas, start=1):
            out_path = _ruta_unica(os.path.join(folder, f"{base_name}_pag{i + 1:03d}.{fmt}"))
            with candado_pdf:
                # alpha=False: páginas opacas (obligatorio para JPG)
                pix = doc.load_page(i).get_pixmap(matrix=fitz.Matrix(escala, escala), alpha=False)
                pix.save(out_path)
                pix = None
            ctx.estado(f"Extrayendo imágenes... ({n}/{total})", "yellow")
            ctx.progreso(n / total)
        return f"¡Listo! {total} {'imágenes extraídas' if total != 1 else 'imagen extraída'} a {dpi} DPI."
    finally:
        if doc is not None:
            try:
                with candado_pdf:
                    doc.close()
            except Exception:
                pass


def comprimir(archivos, nivel, destino, ctx, grises=False):
    """
    Comprime con Ghostscript, tres a la vez. grises=True: además lo deja en escala de grises (sale como
    _gris.pdf y se entrega aunque no pese menos). Devuelve el reporte (una línea por archivo).
    """
    gs_exe = find_ghostscript()
    if not gs_exe:
        raise FaltaGhostscript()
    ctx.progreso(0)
    total_files = len(archivos)

    # --- MAPEO DE 4 NIVELES A GHOSTSCRIPT ---
    gs_preset, target_dpi = "/printer", 300          # 1. Ligera / Alta Calidad
    if "2." in nivel:                                 # 2. Equilibrada (Standard)
        gs_preset, target_dpi = "/ebook", 150
    elif "3." in nivel:                               # 3. Alta Compresión
        gs_preset, target_dpi = "/screen", 72
    elif "4." in nivel:                               # 4. Extrema: /screen con menos DPI
        gs_preset, target_dpi = "/screen", 50

    # Tres Ghostscript a la vez: cada PDF es independiente.
    # Medido: 3 a la vez tardan casi lo mismo que 1 solo (19.7 s contra 16.5 s)
    hilos = min(3, total_files)
    reservadas, candado_nombres = set(), threading.Lock()
    candado_avance = threading.Lock()
    listos = [0]

    def cortar():
        return bool(getattr(ctx.lote, "cortar", False))

    def _quitar(ruta):
        try:
            if ruta and os.path.exists(ruta):
                os.remove(ruta)
        except OSError:
            pass

    def _comprimir_uno(pdf_path):
        """Devuelve la línea del resumen de ese PDF."""
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        out_path = None
        try:
            if not os.path.exists(pdf_path):
                return f"{base_name}: ❌ El archivo ya no existe"
            # Con contraseña Ghostscript no avisa: entrega UNA hoja en blanco y dice que todo salió bien
            try:
                paginas = revisar_pdf(pdf_path)
            except ErrorPDF as e:
                return f"{base_name}: ❌ {str(e).split('» ', 1)[-1]}"
            folder = destino.carpeta_para(pdf_path)
            ctx.salida(folder)
            sufijo = "_gris.pdf" if grises else "_opt.pdf"
            out_path = _ruta_unica_reservando(os.path.join(folder, f"{base_name}{sufijo}"), reservadas, candado_nombres)
            if cortar():
                return f"{base_name}: CANCELADO"
            ok_gs, detalle_gs = _gs_comprimir(gs_exe, pdf_path, out_path, gs_preset, target_dpi, cortar, grises)
            if ok_gs and os.path.isfile(out_path):
                try:
                    with candado_pdf, fitz.open(out_path) as hecho:
                        paginas_hechas = hecho.page_count
                except Exception:
                    paginas_hechas = -1
                if paginas_hechas != paginas:
                    # Nunca se entrega un PDF al que le faltan páginas como si fuera una compresión
                    os.remove(out_path)
                    return (f"{base_name}: ❌ Ghostscript no pudo leerlo completo (entregó {max(paginas_hechas, 0)} de "
                            f"{_plural_pag(paginas)}); se conservó el original.")
                orig = os.path.getsize(pdf_path)
                final = os.path.getsize(out_path)
                if grises:
                    cambio = (f"de {_fmt_bytes(orig)} a {_fmt_bytes(final)}")
                    print(f"✅ {base_name}: a escala de grises, {cambio}")
                    return f"{base_name}: ✅  En escala de grises ({_plural_pag(paginas)}), {cambio}"
                if final >= orig:
                    # No redujo (PDF ya optimizado): no se entrega un archivo más pesado
                    os.remove(out_path)
                    return (f"{base_name}: ⚠️ OMITIDO: ya estaba optimizado (habría quedado en "
                            f"{_fmt_bytes(final)} y pesa {_fmt_bytes(orig)}); se conservó el original.")
                perc = int(((orig - final) / orig) * 100) if orig > 0 else 0
                msg = (f"¡Compresión exitosa! Tamaño original: {_fmt_bytes(orig)}  →  "
                       f"Nuevo tamaño: {_fmt_bytes(final)}  (Reducción del {perc}%)")
                print(f"✅ {base_name}: {msg}")
                return f"{base_name}: ✅  {msg}"
            print(f"❌ Error GS en {base_name}: {detalle_gs}")
            if out_path and os.path.exists(out_path):
                os.remove(out_path)
            return f"{base_name}: ❌ {detalle_gs or 'Ghostscript no pudo procesarlo'}"
        except _Cortado:
            _quitar(out_path)       # lo que Ghostscript dejó a medias no se entrega
            return f"{base_name}: CANCELADO"
        except Exception as e:
            print(f"Error general PDF: {e}")
            return f"{base_name}: ❌ Error: {str(e)[:80]}"
        finally:
            with candado_avance:
                listos[0] += 1
                n = listos[0]
            ctx.progreso(n / total_files)
            if n < total_files:
                ctx.estado(f"Reconstruyendo… {n}/{total_files} listos" + (f" ({hilos} a la vez)" if hilos > 1 else ""), "yellow")

    ctx.estado(f"Reconstruyendo 0/{total_files}" + (f" ({hilos} a la vez)..." if hilos > 1 else "..."), "yellow")
    with concurrent.futures.ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="dmt_gs") as pool:
        return list(pool.map(_comprimir_uno, archivos))     # map conserva el orden
