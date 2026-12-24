# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
PDF buscable: a un PDF escaneado (o a una imagen) se le agrega una capa de texto invisible para
poder buscar, seleccionar y copiar. La hoja se ve exactamente igual: no se vuelve a dibujar nada.
Cada página se decide por separado, igual que al extraer texto: la que ya trae texto se deja como está.
"""
import io
import os

from deus_machina.nucleo.archivos import VALID_PDF_EXT, _plural_pag, _ruta_unica
from deus_machina.nucleo.carga import ImageOps, candado_pdf, fitz, np, recolectar
from deus_machina.servicios.imagen.base import _img_sobre_blanco, img_open_any
from deus_machina.servicios.ocr import extraer as _ex
from deus_machina.servicios.ocr.capa_texto import capa_de_texto, comprobar_capa, es_vertical
from deus_machina.servicios.orden_lectura import ordenar_cajas
from deus_machina.servicios.ocr.constantes import OCR_DPI_PDF, OCR_MIN_CHARS_PAGINA, OCR_NOMBRES, _OcrSinMotor

SUFIJO = "_buscable.pdf"
ESCALA = OCR_DPI_PDF / 72.0
# Una página con más de esta parte de sus palabras fuera de sitio se avisa en el resumen
FUERA_TOLERADO = 0.05
# Lo que el motor lee con menos confianza que esto es casi siempre basura de logotipos o fotos: no se agrega
# (quedaría texto raro y seleccionable en medio de las imágenes)
MIN_CONFIANZA = 0.5


# ------------------------------------------------------------------------------
#   Hojas acostadas: se leen enderezadas y las cajas vuelven a su sitio
# ------------------------------------------------------------------------------
def _peso(linea):
    return len("".join(linea[0].split()))


def _acostada(lineas):
    """La mayor parte del texto está en renglones de arriba abajo: la hoja se escaneó de lado."""
    total = sum(_peso(l) for l in lineas)
    vertical = sum(_peso(l) for l in lineas if es_vertical(l[0], l[1]))
    return total >= 12 and vertical > total / 2


def _confianza(lineas):
    """Promedio de la confianza del motor, pesando cada renglón por sus letras."""
    total = sum(_peso(l) for l in lineas)
    if not total:
        return 0.0
    return sum((l[3] if len(l) > 3 else 0.0) * _peso(l) for l in lineas) / total


def _a_la_original(lineas, cuartos, ancho, alto):
    """
    Cajas leídas en la imagen girada 'cuartos' veces 90° contra el reloj (np.rot90), llevadas a la imagen
    original de ancho × alto. El orden de las esquinas se conserva: siguen siendo las del texto.
    """
    def _punto(p):
        x, y = p
        if cuartos == 1:
            return [ancho - 1 - y, x]
        if cuartos == 3:
            return [y, alto - 1 - x]
        return [ancho - 1 - x, alto - 1 - y]

    def _poli(poli):
        return [_punto(p) for p in poli]
    return [(l[0], _poli(l[1]), [(p, _poli(c)) for p, c in l[2]], l[3] if len(l) > 3 else 0.0) for l in lineas]


# ------------------------------------------------------------------------------
#   Orden de lectura: por columnas cuando la hoja las tiene
# ------------------------------------------------------------------------------
def orden_de_lectura(lineas):
    """
    Los renglones en el orden en que se leen: el que sigue la selección al arrastrar el ratón. Los motores
    entregan los renglones de arriba abajo, mezclando columnas y recuadros que están a la misma altura.
    """
    if len(lineas) < 2:
        return list(lineas)
    cajas = []
    for l in lineas:
        xs, ys = [p[0] for p in l[1]], [p[1] for p in l[1]]
        cajas.append((min(xs), min(ys), max(xs), max(ys), l))
    return [c[4] for c in ordenar_cajas(cajas, filas=True)]


def leer_con_cajas(img, reconocer):
    """
    Lo que hay escrito en la imagen, con la caja de cada palabra y en orden de lectura. Si la hoja está
    acostada se vuelve a leer girada hacia un lado y hacia el otro, y se queda la lectura en la que el
    motor está más seguro. reconocer(img) -> [(texto, polígono, [(palabra, polígono)], confianza)].
    """
    lineas = reconocer(img)
    if not _acostada(lineas):
        return orden_de_lectura(_confiables(lineas))
    # La orientación se decide con TODO lo leído: de lado, el motor lee casi solo basura de poca confianza
    alto, ancho = img.shape[:2]
    mejor, nota = orden_de_lectura(_confiables(lineas)), _confianza(lineas)
    for cuartos in (1, 3):
        girada = np.ascontiguousarray(np.rot90(img, k=cuartos))
        candidata = reconocer(girada)
        if candidata and not _acostada(candidata) and _confianza(candidata) > nota:
            # El orden de lectura se decide con la hoja derecha; después las cajas vuelven a su sitio
            mejor = _a_la_original(orden_de_lectura(_confiables(candidata)), cuartos, ancho, alto)
            nota = _confianza(candidata)
    return mejor


def _confiables(lineas):
    """Sin lo que el motor leyó con poca confianza (basura de logotipos y fotos)."""
    return [l for l in lineas if len(l) < 4 or l[3] >= MIN_CONFIANZA]


# ------------------------------------------------------------------------------
#   Imagen suelta -> PDF de una hoja
# ------------------------------------------------------------------------------
def _pdf_de_imagen(ruta):
    """
    PDF de una página con la imagen. JPG y PNG entran tal cual (sin recomprimir); lo demás se pasa a PNG.
    El tamaño de la hoja sale de la resolución que declara la imagen; si no la trae, se supone un escaneo
    (200 DPI) cuando es grande y 72 DPI cuando es chica.
    """
    pil = img_open_any(ruta, svg_lado=2048)
    ancho, alto = pil.size
    dpi = 0
    try:
        dpi = float((pil.info.get("dpi") or (0, 0))[0])
    except (TypeError, ValueError, IndexError):
        dpi = 0
    if not 50 <= dpi <= 1200:
        dpi = 200 if max(ancho, alto) > 1400 else 72
    directo = os.path.splitext(ruta)[1].lower() in (".jpg", ".jpeg", ".png") and pil.mode in ("RGB", "L")
    try:
        girada = (pil.getexif().get(0x0112, 1) or 1) != 1
    except Exception:
        girada = False
    datos = None
    if not directo or girada:
        limpio = _img_sobre_blanco(ImageOps.exif_transpose(pil))
        ancho, alto = limpio.size                   # la orientación EXIF puede cambiar alto por ancho
        buf = io.BytesIO()
        limpio.save(buf, format="PNG", optimize=True)
        datos = buf.getvalue()
    with candado_pdf:
        doc = fitz.open()
        page = doc.new_page(width=ancho * 72 / dpi, height=alto * 72 / dpi)
        if datos is None:
            page.insert_image(page.rect, filename=ruta)
        else:
            page.insert_image(page.rect, stream=datos)
    return doc


# ------------------------------------------------------------------------------
#   El trabajo
# ------------------------------------------------------------------------------
def hacer_buscable(ruta, op, ctx):
    """
    Crea <nombre>_buscable.pdf con la capa de texto. Devuelve (ok, mensaje).
    op: las mismas OpcionesOCR que al extraer texto (motor elegido, destino, avisos).
    """
    if not os.path.exists(ruta):
        return False, "Archivo movido o no existe"
    doc = None
    salida = None
    try:
        carpeta = op.destino.carpeta_para(ruta)
        ctx.salida(carpeta)
        base = os.path.splitext(os.path.basename(ruta))[0]
        _ex._fase(op, ctx, "preparando")
        ctx.progreso(0)
        es_pdf = os.path.splitext(ruta)[1].lower() in VALID_PDF_EXT
        with candado_pdf:
            doc = fitz.open(ruta) if es_pdf else _pdf_de_imagen(ruta)
            con_clave = doc.needs_pass
            paginas = len(doc)
        if con_clave:
            return False, "Tiene contraseña: ábrelo y guárdalo sin ella antes de hacerlo buscable"

        usados, cargado = [], []

        def _motor_listo():
            if not cargado:
                pedido = _ex.modo_objetivo(op.elegido, op.gpu_apta)
                if not _ex.motor.esta_listo(pedido):
                    _ex._fase(op, ctx, "cargando", OCR_NOMBRES[pedido])
                modo = _ex._asegurar_motor(pedido, op, ctx)
                if modo is None:
                    raise _OcrSinMotor()
                cargado.append(modo)
            return cargado[0]

        def _reconocer(img):
            modo = _motor_listo()
            lineas = _ex._reconocer(img, op, ctx, cajas=True)
            nombre = OCR_NOMBRES.get(_ex.motor.modo or modo, "OCR")
            if nombre not in usados:
                usados.append(nombre)
            return lineas

        total = max(1, paginas)
        nativas = con_capa = sin_texto = 0
        por_pagina = {}             # página -> palabras escritas, para comprobarlas al final
        for i in range(paginas):
            # SALTAR: la página en curso siempre se termina; se corta antes de la siguiente
            if ctx.saltar:
                raise InterruptedError(f"se detuvo en la pág. {i + 1} de {total}")
            detalle = f"pág {i + 1}/{total}" if total > 1 else ""
            with candado_pdf:
                page = doc[i]
                ya_tiene = len(page.get_text().strip()) >= OCR_MIN_CHARS_PAGINA
            if ya_tiene:
                _ex._fase(op, ctx, "nativo", detalle)
                nativas += 1                    # ya trae texto: no se le pone otra capa encima
            else:
                _motor_listo()
                _ex._fase(op, ctx, "escaneando", detalle)
                img = _ex._rasterizar_pagina(page)
                lineas = leer_con_cajas(img, _reconocer)
                img = None
                with candado_pdf:
                    escritas = capa_de_texto(page, lineas, ESCALA)
                if escritas:
                    con_capa += 1
                    por_pagina[i] = escritas
                else:
                    sin_texto += 1
                recolectar()
            ctx.progreso((i + 1) / total)

        if ctx.saltar:
            raise InterruptedError()
        if not con_capa:
            if nativas and not sin_texto:
                return True, " ⏭ Ya tenía texto en todas sus páginas: no hizo falta"
            return False, "No se detectó texto"

        _ex._fase(op, ctx, "guardando")
        salida = _ruta_unica(os.path.join(carpeta, f"{base}{SUFIJO}"))
        with candado_pdf:
            page = None
            datos = doc.metadata or {}
            if not (datos.get("title") or "").strip():      # lo que muestran la pestaña del visor y los lectores de pantalla
                doc.set_metadata({**datos, "title": base})
            doc.save(salida, garbage=3, deflate=True)
            doc.close()
        doc = None

        # Comprobación: se vuelve a abrir lo guardado y se mira que cada palabra quedó donde debía
        dudosas = []
        with candado_pdf, fitz.open(salida) as hecho:
            for i, escritas in por_pagina.items():
                n, fuera, _peor = comprobar_capa(hecho[i], escritas)
                if n and fuera / n > FUERA_TOLERADO:
                    dudosas.append(i + 1)
        ctx.progreso(1)
        ia = " + ".join(usados)
        partes = [f"{_plural_pag(con_capa)} con texto nuevo"]
        if nativas:
            partes.append(f"{nativas} ya lo traía{'n' if nativas != 1 else ''}")
        if sin_texto:
            partes.append(f"{sin_texto} sin texto")
        mensaje = f" ✅ PDF buscable (Motor: {ia} · {' · '.join(partes)})"
        if dudosas:
            mensaje += f" ⚠️ revisa la alineación en pág. {', '.join(map(str, dudosas[:8]))}"
        return True, mensaje

    except _OcrSinMotor:
        _ex._fase(op, ctx, "error")
        return False, "Error Carga Motor OCR"
    except InterruptedError as e:
        return False, f"CANCELADO: {e}" if str(e) else "CANCELADO"
    except FileNotFoundError:
        return False, "Archivo movido o no existe"
    except Exception as e:
        if salida and os.path.exists(salida):
            try:
                os.remove(salida)
            except OSError:
                pass
        print(f"ERROR PDF buscable: {e}")
        texto = str(e).lower()
        if "no such file" in texto:
            return False, "Archivo movido o no existe"
        if "encrypted" in texto or "password" in texto:
            return False, "Tiene contraseña: ábrelo y guárdalo sin ella antes de hacerlo buscable"
        return False, f"Error: {str(e)[:60]}"
    finally:
        if doc is not None:
            try:
                with candado_pdf:
                    doc.close()
            except Exception:
                pass
        recolectar()
