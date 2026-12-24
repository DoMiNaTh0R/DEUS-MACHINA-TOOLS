# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Más herramientas de PDF, todas con PyMuPDF y sin tocar el original (siempre una copia):
  · Organizar: reordenar, girar y quitar páginas.
  · Marcar: números de página y marca de agua (texto o imagen).
  · Proteger: ponerle contraseña (AES-256) o quitársela sabiendo la clave.
  · Word, Excel y PowerPoint a PDF: con el Office de la PC (o LibreOffice), que es el que sabe dibujarlos.
"""
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import EXT_OFFICE, _plural_pag, _ruta_unica
from deus_machina.nucleo.carga import candado_pdf, fitz
from deus_machina.nucleo.ffmpeg import get_startup_info
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.pdf import ErrorPDF, interpretar_paginas, revisar_pdf

POSICIONES = ["Abajo al centro", "Abajo a la derecha", "Abajo a la izquierda", "Arriba al centro", "Arriba a la derecha",
              "Arriba a la izquierda"]
FORMATOS_NUMERO = ["1", "Página 1", "Página 1 de 10", "1 / 10", "- 1 -"]
MARCAS = ["Sin marca de agua", "Texto", "Imagen"]
DIRECCIONES = ["En diagonal (sube)", "En diagonal (baja)", "Horizontal"]
# Dónde va la marca de agua, de izquierda a derecha y de arriba abajo; LIBRE = donde se arrastró en la vista previa
POSICIONES_MARCA = ["Arriba a la izquierda", "Arriba al centro", "Arriba a la derecha",
                    "En medio a la izquierda", "Al centro", "En medio a la derecha",
                    "Abajo a la izquierda", "Abajo al centro", "Abajo a la derecha"]
LIBRE = "Donde la arrastraste"
TAMANO_TEXTO, TAMANO_IMAGEN = 0.7, 0.4       # de fábrica: qué parte del largo disponible ocupa el texto y del ancho, la imagen
COLORES_MARCA = {"Gris": (0.5, 0.5, 0.5), "Rojo": (0.8, 0.1, 0.1), "Azul": (0.1, 0.3, 0.8), "Negro": (0, 0, 0)}
MARGEN = 28             # puntos (≈ 1 cm) desde la orilla de la hoja


# ------------------------------------------------------------------------------
#   Organizar: orden, giro y páginas quitadas
# ------------------------------------------------------------------------------
def organizar(ruta, orden, giros, destino, ctx):
    """
    orden: índices de las páginas originales en el orden en que van a quedar (las que no están se quitan).
    giros: {índice original: grados a sumar (90, 180, 270)}. Devuelve el texto del resultado.
    """
    total = revisar_pdf(ruta)
    if not orden:
        raise ErrorPDF("Quitaste todas las páginas: deja al menos una.")
    if any(not 0 <= i < total for i in orden):
        raise ErrorPDF("El PDF cambió mientras lo organizabas: vuelve a abrirlo.")
    carpeta = destino.carpeta_para(ruta)
    ctx.salida(carpeta)
    base = os.path.splitext(os.path.basename(ruta))[0]
    salida = _ruta_unica(os.path.join(carpeta, f"{base}_organizado.pdf"))
    ctx.estado("Acomodando páginas…")
    with candado_pdf, fitz.open(ruta) as doc:
        formulario = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
        doc.select(list(orden))
        _reponer_formulario(doc, formulario)
        for n, original in enumerate(orden):
            extra = giros.get(original, 0) % 360
            if extra:
                pagina = doc[n]
                pagina.set_rotation((pagina.rotation + extra) % 360)
        ctx.progreso(0.6)
        doc.save(salida, garbage=3, deflate=True)
    ctx.progreso(1)
    quitadas = total - len(set(orden))
    partes = [_plural_pag(len(orden))]
    if quitadas:
        partes.append(f"{quitadas} quitada{'s' if quitadas != 1 else ''}")
    if any(g % 360 for g in giros.values()):
        partes.append("con páginas giradas")
    return f"Guardado: {os.path.basename(salida)} ({', '.join(partes)})"


def _reponer_formulario(doc, formulario):
    """
    Al quitar o mover páginas, PyMuPDF suelta la lista de campos del PDF: el campo sigue ahí, pero Chrome y Edge ya no
    muestran lo escrito. Se vuelve a poner, solo con los campos de las páginas que quedaron.
    """
    tipo, valor = formulario
    if tipo not in ("dict", "xref"):
        return
    campos = []
    for pagina in doc:
        for xref, clase, _id in pagina.annot_xrefs():
            if clase != fitz.PDF_ANNOT_WIDGET:
                continue
            for _ in range(50):         # la lista lleva el campo de más arriba, no cada casilla
                tipo_padre, padre = doc.xref_get_key(xref, "Parent")
                if tipo_padre != "xref":
                    break
                xref = int(padre.split()[0])
            if xref not in campos:
                campos.append(xref)
    if not campos:
        return
    doc.xref_set_key(doc.pdf_catalog(), "AcroForm", valor)
    objeto, prefijo = (int(valor.split()[0]), "") if tipo == "xref" else (doc.pdf_catalog(), "AcroForm/")
    doc.xref_set_key(objeto, prefijo + "Fields", "[" + " ".join(f"{x} 0 R" for x in campos) + "]")
    for viejo in ("CO", "XFA"):         # hablan del formulario completo
        if doc.xref_get_key(objeto, prefijo + viejo)[0] != "null":
            doc.xref_set_key(objeto, prefijo + viejo, "null")


def miniaturas(ruta, ancho=150, al_una=None, debe_parar=None):
    """
    Una imagen pequeña de cada página (PNG en bytes), con su giro, para verlas y acomodarlas.
    al_una(indice, png, giro) se llama con cada una apenas está lista: un PDF largo se ve llenarse.
    """
    with candado_pdf:
        doc = fitz.open(ruta)
        total = doc.page_count
    try:
        for i in range(total):
            if debe_parar and debe_parar():
                return
            with candado_pdf:
                pagina = doc[i]
                escala = ancho / max(1.0, pagina.rect.width)
                png = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala), alpha=False).tobytes("png")
                giro = pagina.rotation
            if al_una:
                al_una(i, png, giro)
    finally:
        with candado_pdf:
            doc.close()


# ------------------------------------------------------------------------------
#   Marcar: números de página y marca de agua
# ------------------------------------------------------------------------------
@dataclass
class OpcionesMarca:
    destino: Destino = field(default_factory=Destino)
    numerar: bool = True
    posicion: str = POSICIONES[0]
    formato: str = FORMATOS_NUMERO[0]
    empezar_en: int = 1
    saltar_primera: bool = False        # portada sin número (la cuenta empieza en la segunda)
    tamano_numero: float = 10
    paginas: str = ""                   # solo en estas páginas (vacío = todas)
    marca: str = MARCAS[0]
    texto: str = "CONFIDENCIAL"
    color: str = "Gris"
    opacidad: float = 0.25
    direccion: str = DIRECCIONES[0]
    imagen: str = ""                    # con marca "Imagen": un logo, mejor PNG con transparencia
    escala_imagen: float = TAMANO_IMAGEN    # qué parte del ancho de la hoja ocupa la imagen
    escala_texto: float = TAMANO_TEXTO      # qué parte de la diagonal (o del ancho, si va horizontal) ocupa el texto
    posicion_marca: str = "Al centro"       # una de POSICIONES_MARCA o LIBRE
    centro: tuple = (0.5, 0.5)              # con LIBRE: el centro de la marca, en partes del ancho y del alto de la hoja


def texto_numero(formato, n, total):
    return {"Página 1": f"Página {n}", "Página 1 de 10": f"Página {n} de {total}", "1 / 10": f"{n} / {total}",
            "- 1 -": f"- {n} -"}.get(formato, str(n))


def _en_la_hoja(pagina, punto):
    """Un punto de la hoja tal como se ve (con su giro) al sistema de la página, que es en el que se dibuja."""
    return fitz.Point(punto) * pagina.derotation_matrix


def _sello(pagina, texto, centro, tamano, color, opacidad, angulo=0):
    """
    Texto centrado en 'centro' (coordenadas como se ve la hoja), derecho para quien la lee aunque la hoja esté girada.
    angulo: grados que sube hacia la derecha.
    """
    ancho = fitz.get_text_length(texto, fontname="helv", fontsize=tamano)
    giro = pagina.rotation
    p = _en_la_hoja(pagina, fitz.Point(centro.x - ancho / 2, centro.y + tamano * 0.35))
    eje = _en_la_hoja(pagina, centro)
    morph = (eje, fitz.Matrix(angulo)) if angulo else None
    pagina.insert_text(p, texto, fontsize=tamano, fontname="helv", color=color, rotate=giro,
                       morph=morph, fill_opacity=opacidad, stroke_opacity=opacidad, overlay=True)


def _punto_numero(rect, posicion, tamano):
    """Dónde va el centro del número en la hoja tal como se ve."""
    y = rect.y1 - MARGEN if posicion.startswith("Abajo") else rect.y0 + MARGEN
    medio = rect.x0 + rect.width / 2
    if "derecha" in posicion:
        return fitz.Point(rect.x1 - MARGEN - tamano * 2, y)
    if "izquierda" in posicion:
        return fitz.Point(rect.x0 + MARGEN + tamano * 2, y)
    return fitz.Point(medio, y)


def _medidas_marca(rect, op, logo=None):
    """
    (ancho, alto, tamaño de letra, ángulo) de la marca en una hoja de esas medidas, en puntos: la caja que ocupa ya
    girada. logo: (png, (ancho, alto)) si la marca es una imagen.
    """
    if op.marca == MARCAS[2]:
        w = rect.width * max(0.02, min(1.0, op.escala_imagen))
        lw, lh = logo[1]
        return w, w * lh / max(1, lw), 0, 0
    import math
    diagonal = op.direccion != DIRECCIONES[2]
    largo = math.hypot(rect.width, rect.height) if diagonal else rect.width
    por_punto = max(0.01, fitz.get_text_length(op.texto, fontname="helv", fontsize=1))
    # Un texto muy corto no llena la hoja de lado a lado: su letra tiene un tope (160 puntos en una A4, de fábrica)
    tope = 160 * (op.escala_texto / TAMANO_TEXTO) * min(rect.width, rect.height) / 595
    tamano = max(6.0, min(tope, largo * op.escala_texto / por_punto))
    angulo = round(_grados(rect)) if diagonal else 0
    w, h, a = por_punto * tamano, tamano, math.radians(angulo)
    return (w * math.cos(a) + h * math.sin(a), w * math.sin(a) + h * math.cos(a), tamano,
            -angulo if op.direccion == DIRECCIONES[1] else angulo)


def centro_marca(rect, op, ancho, alto):
    """
    El centro de la marca en la hoja tal como se ve. En las orillas queda a MARGEN del borde; si no cabe así, se
    centra en ese sentido.
    """
    if op.posicion_marca == LIBRE:
        x, y = (max(0.0, min(1.0, v)) for v in op.centro)
        return fitz.Point(rect.x0 + rect.width * x, rect.y0 + rect.height * y)
    k = POSICIONES_MARCA.index(op.posicion_marca) if op.posicion_marca in POSICIONES_MARCA else 4

    def _lugar(cual, inicio, largo, mide):
        medio = inicio + largo / 2
        if cual == 1 or mide + 2 * MARGEN > largo:
            return medio
        return inicio + MARGEN + mide / 2 if cual == 0 else inicio + largo - MARGEN - mide / 2
    return fitz.Point(_lugar(k % 3, rect.x0, rect.width, ancho), _lugar(k // 3, rect.y0, rect.height, alto))


def _poner_marca(pagina, op, logo=None, opacidad=None):
    """Dibuja la marca de agua en la página. opacidad: otra distinta de la pedida (la vista previa la aplica aparte)."""
    rect = pagina.rect             # la hoja tal como se ve
    w, h, tamano, angulo = _medidas_marca(rect, op, logo)
    c = centro_marca(rect, op, w, h)
    if op.marca == MARCAS[1]:
        _sello(pagina, op.texto, c, tamano, COLORES_MARCA.get(op.color, COLORES_MARCA["Gris"]),
               op.opacidad if opacidad is None else opacidad, angulo)
    else:
        caja = fitz.Rect(c.x - w / 2, c.y - h / 2, c.x + w / 2, c.y + h / 2)
        pagina.insert_image(caja * pagina.derotation_matrix, stream=logo[0], rotate=pagina.rotation, overlay=True)


def _poner_numero(pagina, op, texto):
    _sello(pagina, texto, _punto_numero(pagina.rect, op.posicion, op.tamano_numero), op.tamano_numero, (0, 0, 0), 1.0)


def reparto(op, total):
    """(páginas a las que les toca algo, de ellas las que llevan número), por índice. ErrorPDF si no existen."""
    elegidas = interpretar_paginas(op.paginas, total) if op.paginas.strip() else list(range(total))
    elegidas = sorted(set(elegidas))
    return elegidas, [i for i in elegidas if op.numerar and not (op.saltar_primera and i == 0)]


# --- vista previa: las piezas por separado, para poder mover la marca sin volver a leer el PDF -------------
def vista_hoja(ruta, indice, ancho, alto):
    """
    (PNG de la página sin marcar, ancho y alto de la hoja en puntos, cuántas páginas tiene el PDF), dibujada para
    caber en ancho×alto píxeles. Sin ruta, una hoja carta en blanco. ErrorPDF si no se puede leer.
    """
    if not ruta:
        return None, 612.0, 792.0, 0
    total = revisar_pdf(ruta)
    with candado_pdf, fitz.open(ruta) as doc:
        pagina = doc[max(0, min(total - 1, indice))]
        r = pagina.rect
        k = min(ancho / r.width, alto / r.height)
        return pagina.get_pixmap(matrix=fitz.Matrix(k, k), alpha=False).tobytes("png"), r.width, r.height, total


def _pieza(ancho, alto, escala, dibujar):
    with candado_pdf, fitz.open() as doc:
        pagina = doc.new_page(width=ancho, height=alto)
        dibujar(pagina)
        return pagina.get_pixmap(matrix=fitz.Matrix(escala, escala), alpha=True).tobytes("png")


def vista_marca(op, ancho, alto, escala, logo=None):
    """(PNG de la marca sola y sin transparentar, su ancho, su alto) para una hoja de ancho×alto puntos. None si no lleva."""
    if op.marca == MARCAS[0] or (op.marca == MARCAS[1] and not op.texto.strip()) or (op.marca == MARCAS[2] and logo is None):
        return None
    with candado_pdf:
        w, h, tamano, angulo = _medidas_marca(fitz.Rect(0, 0, ancho, alto), op, logo)

    def _dibujar(pagina):
        centro = fitz.Point(w / 2, h / 2)
        if op.marca == MARCAS[1]:
            _sello(pagina, op.texto, centro, tamano, COLORES_MARCA.get(op.color, COLORES_MARCA["Gris"]), 1.0, angulo)
        else:
            pagina.insert_image(pagina.rect, stream=logo[0])
    return _pieza(w, h, escala, _dibujar), w, h


def vista_numero(op, indice, total, ancho, alto, escala):
    """PNG transparente del tamaño de la hoja con su número de página; None si a esa página no le toca."""
    con_numero = reparto(op, max(1, total))[1]
    if indice not in con_numero:
        return None
    texto = texto_numero(op.formato, op.empezar_en + con_numero.index(indice), op.empezar_en + len(con_numero) - 1)
    return _pieza(ancho, alto, escala, lambda pagina: _poner_numero(pagina, op, texto))


def imagen_marca(ruta, opacidad=1.0, lado=None):
    """El logo listo para ponerse: (png, (ancho, alto)). lado: reducido a eso (basta para la vista previa)."""
    return _imagen_con_opacidad(ruta, opacidad, lado)


def _imagen_con_opacidad(ruta, opacidad, lado=None):
    """La imagen como PNG (bytes) con la transparencia pedida, respetando la que ya traía."""
    import io
    from deus_machina.servicios.imagen.base import img_open_any
    img = img_open_any(ruta)
    if lado:
        img.thumbnail((lado, lado))
    alfa = img.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacidad))))
    img.putalpha(alfa)
    datos = io.BytesIO()
    img.save(datos, format="PNG")
    return datos.getvalue(), img.size


def marcar(archivos, op, ctx):
    """Números y/o marca de agua en cada PDF; sale una copia «_marcado.pdf». Devuelve el reporte."""
    if not op.numerar and op.marca == MARCAS[0]:
        raise ErrorPDF("Elige poner números de página, una marca de agua o las dos cosas.")
    if op.marca == MARCAS[1] and not op.texto.strip():
        raise ErrorPDF("Escribe el texto de la marca de agua.")
    logo = None
    if op.marca == MARCAS[2]:
        if not op.imagen or not os.path.isfile(op.imagen):
            raise ErrorPDF("Elige la imagen de la marca de agua.")
        logo = _imagen_con_opacidad(op.imagen, op.opacidad)
    reporte, total_archivos = [], len(archivos)
    for k, ruta in enumerate(archivos, 1):
        nombre = os.path.basename(ruta)
        salida = None
        try:
            if getattr(ctx.lote, "cortar", False):
                reporte.append(f"{nombre}: CANCELADO")
                continue
            total = revisar_pdf(ruta)
            elegidas, numeradas = reparto(op, total)
            carpeta = op.destino.carpeta_para(ruta)
            ctx.salida(carpeta)
            salida = _ruta_unica(os.path.join(carpeta, f"{os.path.splitext(nombre)[0]}_marcado.pdf"))
            ctx.estado(f"Marcando… ({k}/{total_archivos})")
            ultimo = op.empezar_en + len(numeradas) - 1
            with candado_pdf, fitz.open(ruta) as doc:
                lugar = {i: k for k, i in enumerate(numeradas)}
                for n, i in enumerate(elegidas):
                    pagina = doc[i]
                    if op.marca != MARCAS[0]:
                        _poner_marca(pagina, op, logo)
                    if i in lugar:
                        _poner_numero(pagina, op, texto_numero(op.formato, op.empezar_en + lugar[i], ultimo))
                    ctx.progreso(((k - 1) + (n + 1) / max(1, len(elegidas))) / total_archivos)
                doc.save(salida, garbage=3, deflate=True)
            partes = []
            if op.numerar:
                partes.append(f"{_plural_pag(len(numeradas))} numerada{'s' if len(numeradas) != 1 else ''}")
            if op.marca != MARCAS[0]:
                partes.append("con marca de agua")
            reporte.append(f"{nombre}: ✅ {', '.join(partes)}")
        except ErrorPDF as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ {e}")
        except Exception as e:
            _quitar(salida)
            print(f"[PDF] Marcar {nombre}: {e}")
            reporte.append(f"{nombre}: ❌ Error: {str(e)[:80]}")
    return reporte


def _grados(rect):
    """El ángulo de la diagonal de la hoja (de abajo a la izquierda hacia arriba a la derecha)."""
    import math
    return math.degrees(math.atan2(rect.height, rect.width))


# ------------------------------------------------------------------------------
#   Proteger: poner o quitar contraseña
# ------------------------------------------------------------------------------
def proteger(archivos, clave, destino, ctx, permitir_imprimir=True, permitir_copiar=False):
    """
    Copia «_protegido.pdf» que pide 'clave' para abrirse (AES-256, el cifrado más fuerte de los PDF).
    Lo que se puede hacer una vez abierto (imprimir, copiar el texto) lo deciden las casillas.
    """
    if len(clave) < 4:
        raise ErrorPDF("La contraseña tiene que tener al menos 4 caracteres.")
    permisos = fitz.PDF_PERM_ACCESSIBILITY
    if permitir_imprimir:
        permisos |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    if permitir_copiar:
        permisos |= fitz.PDF_PERM_COPY
    reporte = []
    for k, ruta in enumerate(archivos, 1):
        nombre, salida = os.path.basename(ruta), None
        try:
            revisar_pdf(ruta)
            carpeta = destino.carpeta_para(ruta)
            ctx.salida(carpeta)
            salida = _ruta_unica(os.path.join(carpeta, f"{os.path.splitext(nombre)[0]}_protegido.pdf"))
            ctx.estado(f"Protegiendo… ({k}/{len(archivos)})")
            with candado_pdf, fitz.open(ruta) as doc:
                # La clave del dueño es otra, al azar: con la del usuario se abre, pero no se le quitan los permisos
                doc.save(salida, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=clave,
                         owner_pw=os.urandom(16).hex(), permissions=permisos)
            reporte.append(f"{nombre}: ✅ protegido con contraseña")
        except ErrorPDF as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ {e}")
        except Exception as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ Error: {str(e)[:80]}")
        ctx.progreso(k / len(archivos))
    return reporte


def quitar_clave(archivos, clave, destino, ctx):
    """Copia «_sin_clave.pdf» de cada PDF que se abre con esa contraseña. El original queda como estaba."""
    reporte = []
    for k, ruta in enumerate(archivos, 1):
        nombre, salida = os.path.basename(ruta), None
        try:
            if not os.path.exists(ruta):
                raise ErrorPDF("ya no existe")
            with candado_pdf, fitz.open(ruta) as doc:
                if not doc.needs_pass and not doc.is_encrypted:
                    reporte.append(f"{nombre}: ⏭ no tiene contraseña")
                    continue
                if doc.needs_pass and not doc.authenticate(clave):
                    reporte.append(f"{nombre}: ❌ la contraseña no es correcta")
                    continue
                carpeta = destino.carpeta_para(ruta)
                ctx.salida(carpeta)
                salida = _ruta_unica(os.path.join(carpeta, f"{os.path.splitext(nombre)[0]}_sin_clave.pdf"))
                ctx.estado(f"Quitando la contraseña… ({k}/{len(archivos)})")
                doc.save(salida, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
            reporte.append(f"{nombre}: ✅ sin contraseña")
        except ErrorPDF as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ {e}")
        except Exception as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ Error: {str(e)[:80]}")
        ctx.progreso(k / len(archivos))
    return reporte


# ------------------------------------------------------------------------------
#   Word, Excel y PowerPoint a PDF
# ------------------------------------------------------------------------------
def buscar_libreoffice():
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        ruta = os.path.join(base, "LibreOffice", "program", "soffice.exe")
        if os.path.isfile(ruta):
            return ruta
    return shutil.which("soffice")


def office_instalado():
    """Qué programas de Office registró Windows: {'word', 'excel', 'powerpoint'} (vacío si no hay)."""
    hay = set()
    try:
        import winreg
        for clave, nombre in (("Word.Application", "word"), ("Excel.Application", "excel"), ("PowerPoint.Application", "powerpoint")):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, clave))
                hay.add(nombre)
            except OSError:
                pass
    except ImportError:
        pass
    return hay


def _programa_de(ext):
    if ext in (".xls", ".xlsx", ".xlsm", ".ods", ".csv"):
        return "excel"
    if ext in (".ppt", ".pptx", ".pps", ".ppsx", ".odp"):
        return "powerpoint"
    return "word"


# Office por su automatización (COM), con PowerShell: sin librerías extra. Se abre oculto, en solo lectura,
# sin avisos, y se cierra siempre (aunque falle) para no dejar un Word escondido ocupando memoria.
_PS_OFFICE = {
    "word": "$a = New-Object -ComObject Word.Application; $a.Visible = $false; $a.DisplayAlerts = 0; "
            "try {{ $d = $a.Documents.Open('{e}', $false, $true, $false); $d.ExportAsFixedFormat('{s}', 17); $d.Close(0) }} "
            "finally {{ $a.Quit() }}",
    "excel": "$a = New-Object -ComObject Excel.Application; $a.Visible = $false; $a.DisplayAlerts = $false; "
             "try {{ $d = $a.Workbooks.Open('{e}', 0, $true); $d.ExportAsFixedFormat(0, '{s}'); $d.Close($false) }} "
             "finally {{ $a.Quit() }}",
    "powerpoint": "$a = New-Object -ComObject PowerPoint.Application; "
                  "try {{ $d = $a.Presentations.Open('{e}', -1, 0, 0); $d.SaveAs('{s}', 32); $d.Close() }} "
                  "finally {{ $a.Quit() }}",
}


def _con_office(entrada, salida, programa, ctx, limite=300):
    def _ps(ruta):
        return os.path.abspath(ruta).replace("'", "''")
    script = _PS_OFFICE[programa].format(e=_ps(entrada), s=_ps(salida))
    proc = ctx.proceso = subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=get_startup_info(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        _salida, errores = proc.communicate(timeout=limite)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise ErrorPDF(f"{programa.capitalize()} tardó demasiado (¿se quedó esperando una ventana?)")
    if proc.returncode != 0 or not os.path.isfile(salida):
        detalle = errores.decode("utf-8", "replace").strip().splitlines()
        raise ErrorPDF((detalle[0] if detalle else "Office no pudo exportarlo")[:120])


def _con_libreoffice(soffice, entrada, salida, ctx, limite=300):
    tmp = tempfile.mkdtemp(prefix="dmt_lo_")
    try:
        perfil = "file:///" + os.path.join(tmp, "perfil").replace("\\", "/")      # no choca con un LibreOffice abierto
        proc = ctx.proceso = subprocess.Popen(
            [soffice, f"-env:UserInstallation={perfil}", "--headless", "--convert-to", "pdf", "--outdir", tmp, entrada],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=get_startup_info(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            proc.communicate(timeout=limite)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise ErrorPDF("LibreOffice tardó demasiado")
        hecho = os.path.join(tmp, os.path.splitext(os.path.basename(entrada))[0] + ".pdf")
        if not os.path.isfile(hecho):
            raise ErrorPDF("LibreOffice no pudo convertirlo")
        shutil.move(hecho, salida)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def office_a_pdf(archivos, destino, ctx):
    """Cada documento de Office a PDF, como lo imprime su propio programa. Devuelve el reporte."""
    office, soffice = office_instalado(), buscar_libreoffice()
    if not office and not soffice:
        raise ErrorPDF("Para convertir documentos de Office hace falta Microsoft Office o LibreOffice (gratis) en esta PC.")
    reporte = []
    for k, ruta in enumerate(archivos, 1):
        nombre, salida = os.path.basename(ruta), None
        try:
            if getattr(ctx.lote, "cortar", False):
                reporte.append(f"{nombre}: CANCELADO")
                continue
            if not os.path.isfile(ruta):
                raise ErrorPDF("ya no existe")
            ext = os.path.splitext(ruta)[1].lower()
            programa = _programa_de(ext)
            carpeta = destino.carpeta_para(ruta)
            ctx.salida(carpeta)
            salida = _ruta_unica(os.path.join(carpeta, os.path.splitext(nombre)[0] + ".pdf"))
            usado = "Microsoft Office" if programa in office and ext not in (".odt", ".ods", ".odp") or not soffice else "LibreOffice"
            ctx.estado(f"Convirtiendo con {usado}… ({k}/{len(archivos)})")
            if usado == "Microsoft Office":
                if programa not in office:
                    raise ErrorPDF(f"falta {programa.capitalize()} para abrir este archivo")
                _con_office(ruta, salida, programa, ctx)
            else:
                _con_libreoffice(soffice, ruta, salida, ctx)
            paginas = revisar_pdf(salida)
            reporte.append(f"{nombre}: ✅ {_plural_pag(paginas)} · con {usado}")
        except ErrorPDF as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ {e}")
        except Exception as e:
            _quitar(salida)
            reporte.append(f"{nombre}: ❌ Error: {str(e)[:80]}")
        finally:
            ctx.proceso = None
        ctx.progreso(k / len(archivos))
    return reporte


def _quitar(ruta):
    try:
        if ruta and os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass
