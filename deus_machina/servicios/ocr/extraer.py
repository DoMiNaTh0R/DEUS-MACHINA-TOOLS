# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Extraer texto. Cada página de un PDF se decide por separado: si trae texto real se extrae
directo y si está escaneada se lee con el motor de OCR, que solo se carga si alguna lo necesita.
"""
import os
import re
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import VALID_PDF_EXT, _plural_pag, _ruta_unica
from deus_machina.nucleo.carga import candado_pdf, cv2, fitz, np, recolectar
from deus_machina.nucleo.gpu import _nvml_info, analizar_gpu, cuda_del_driver
from deus_machina.servicios.ia import gestor_ia
from deus_machina.servicios.imagen.base import _img_sobre_blanco, img_open_any
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.ocr.constantes import (OCR_CC_MINIMA, OCR_CUDA_MINIMA, OCR_DPI_PDF, OCR_FASES,
                                                   OCR_MIN_CHARS_PAGINA, OCR_NOMBRES, _OcrSinMotor)
from deus_machina.servicios.ocr import documento
from deus_machina.servicios.ocr.gestor import GestorMotorOCR
from deus_machina.servicios.pdf import ErrorPDF, interpretar_paginas

motor = GestorMotorOCR(gestor_ia=gestor_ia)
gestor_ia.registrar("ocr", motor.descargar)


# ------------------------------------------------------------------------------
#   Qué motor toca
# ------------------------------------------------------------------------------
@dataclass
class EstadoGPU:
    apta: bool = False
    recomendada: bool = False           # se elige sola; si no, se puede usar pero hay que pedirla
    linea: tuple = ("", None)           # (texto, color) cuando se puede usar
    motivo: str = "GPU no compatible"   # por qué no se puede usar


def _nombre_corto(nombre):
    nombre = re.sub(r"(?i)^nvidia\s+", "", (nombre or "").strip())
    nombre = re.sub(r"(?i)^geforce\s+", "", nombre)
    return nombre[:24] or "GPU NVIDIA"


def evaluar_gpu():
    """Si Paddle GPU puede correr aquí. No carga CUDA en este proceso: Paddle trabaja en el suyo."""
    activa, texto, color = analizar_gpu(is_video=False, ligero=True)
    if not activa:
        mayusculas = (texto or "").upper()
        if "NO DETECTADA" in mayusculas:
            return EstadoGPU(motivo="Sin GPU NVIDIA compatible")
        if "ANTIGUA" in mayusculas:
            return EstadoGPU(motivo="GPU antigua (no soportada)")
        return EstadoGPU()
    nombre, cc = _nvml_info()
    if cc and tuple(cc) < OCR_CC_MINIMA:
        return EstadoGPU(motivo=f"GPU sin soporte (CC {cc[0]}.{cc[1]})")
    driver = cuda_del_driver()
    if driver and driver < OCR_CUDA_MINIMA:
        return EstadoGPU(motivo="Driver de NVIDIA muy antiguo")
    corto = _nombre_corto(nombre)
    if color in ("#2cc985", "#f1c40f"):
        return EstadoGPU(True, True, (f"{corto} ✓", "#2cc985"))
    return EstadoGPU(True, False, (f"{corto} · sin garantía", "#f1c40f"))


def modo_objetivo(elegido, gpu_apta):
    """El motor que toca según lo elegido y lo que ya falló en esta sesión."""
    if elegido == "paddle_gpu":
        if not gpu_apta:
            return "paddle_cpu"
        return "rapid_cpu" if motor.gpu_fallida else "paddle_gpu"
    return elegido if elegido in OCR_NOMBRES else "rapid_cpu"


# ------------------------------------------------------------------------------
#   Fases: lo que se muestra bajo la barra
# ------------------------------------------------------------------------------
def _texto_fase(fase, detalle):
    if fase == "esperando":
        return f"Esperando a que termine {detalle}…" if detalle else "Esperando turno…"
    if fase == "cargando":
        if detalle.endswith("…"):
            return detalle
        return f"Cargando {detalle}…" if detalle else "Cargando motor…"
    if fase == "escaneando":
        return f"Escaneando · {detalle}" if detalle else "Escaneando…"
    if fase == "nativo":
        return f"Leyendo texto del PDF · {detalle}" if detalle else "Leyendo texto del PDF…"
    if fase == "saltando":
        return "Saltando al terminar esta página…" if detalle == "pagina" else "Saltando…"
    return {"inactivo": "Listo", "preparando": "Preparando archivo…", "guardando": "Guardando texto…",
            "ordenando": "Acomodando títulos, párrafos y tablas…",
            "saltado": "Saltado", "error": "Error", "con_errores": "Terminado con errores",
            "listo": "COMPLETADO"}.get(fase, str(fase))


def estado_fase(fase, detalle=""):
    """(texto, color) del estado para esta fase."""
    clave = fase
    if fase == "cargando" and detalle.lower().startswith(("descargando", "copiando")):
        clave = detalle.split()[0].lower()
    return _texto_fase(fase, detalle), OCR_FASES.get(clave)


# ------------------------------------------------------------------------------
#   PDF: ¿ya trae texto? (solo para informarlo en la lista)
# ------------------------------------------------------------------------------
_info_pdf = {}


def _leer_info_pdf(ruta):
    """(páginas, trae texto). Se revisan máximo 5 páginas: con más de 100 caracteres ya es digital."""
    try:
        with candado_pdf, fitz.open(ruta) as doc:
            total = sum(len(doc[i].get_text().strip()) for i in range(min(5, len(doc))))
            return len(doc), total > 100
    except Exception as e:
        print(f"Error revisando texto PDF: {e}")
        return 0, False


def info_pdf(ruta):
    """_leer_info_pdf con caché por archivo (ruta + tamaño + fecha)."""
    try:
        st = os.stat(ruta)
        clave = (os.path.normcase(os.path.abspath(ruta)), st.st_size, st.st_mtime)
    except OSError:
        return 0, False
    if clave not in _info_pdf:
        _info_pdf[clave] = _leer_info_pdf(ruta)
    return _info_pdf[clave]


def detalle_archivo(ruta):
    """'12 págs. · Con texto, extracción directa' para la fila del archivo."""
    if os.path.splitext(ruta)[1].lower() not in VALID_PDF_EXT:
        return ""
    paginas, con_texto = info_pdf(ruta)
    if not paginas:
        return ""
    return f"{_plural_pag(paginas)} · " + ("Con texto, extracción directa" if con_texto else "Escaneado, se lee con IA")


# ------------------------------------------------------------------------------
#   El trabajo
# ------------------------------------------------------------------------------
@dataclass
class OpcionesOCR:
    destino: Destino = field(default_factory=Destino)
    elegido: str = "rapid_cpu"
    gpu_apta: bool = False
    al_fallback: object = None          # f(exc): Paddle GPU falló y se pasó a RapidOCR
    al_sin_motor: object = None         # f(nombre, mensaje): no se pudo cargar ningún motor
    fase: str = "inactivo"              # en qué va: SALTAR avisa distinto si está a media página
    unir: object = None                 # ArchivoUnico: todo el lote en un solo .txt (o .md)
    formato: str = "txt"                # "txt" | "docx" (Word) | "md" (Markdown): con títulos y párrafos
    paginas: str = ""                   # "1-5, 8" para leer solo esas páginas de un PDF; vacío = todas


def _fase(op, ctx, fase, detalle=""):
    op.fase = fase
    ctx.estado(*estado_fase(fase, detalle))


def _fallback_gpu(exc, op):
    """PaddleOCR GPU falló: se sigue con RapidOCR CPU sin cerrar la app."""
    if motor.gpu_fallida:
        return
    motor.gpu_fallida = True
    print(f"[OCR] PaddleOCR GPU falló, se usará RapidOCR CPU: {exc}")
    if op.al_fallback:
        op.al_fallback(exc)


def _asegurar_motor(modo, op, ctx):
    """Deja listo el motor; si Paddle GPU no carga, pasa al de respaldo. None si no hay ninguno."""
    try:
        motor.asegurar(modo)
        return modo
    except Exception as e:
        print(f"[OCR] Error cargando {OCR_NOMBRES[modo]}: {e}")
        error = e
        if modo == "paddle_gpu":
            _fallback_gpu(e, op)
            modo = "rapid_cpu"
            try:
                _fase(op, ctx, "cargando", OCR_NOMBRES[modo])
                motor.asegurar(modo)
                return modo
            except Exception as e2:
                error = e2
        if op.al_sin_motor:
            op.al_sin_motor(OCR_NOMBRES[modo], str(error))
        return None


def _reconocer(img_bgr, op, ctx, cajas=False):
    """Reconoce una página. Si Paddle GPU falla (p. ej. sin VRAM), la repite con RapidOCR."""
    try:
        return motor.predecir(img_bgr, cajas=cajas)
    except Exception as e:
        if motor.modo not in (None, "paddle_gpu") or modo_objetivo(op.elegido, op.gpu_apta) != "paddle_gpu":
            raise
        _fallback_gpu(e, op)
        _fase(op, ctx, "cargando", OCR_NOMBRES["rapid_cpu"])
        motor.asegurar("rapid_cpu")
        _fase(op, ctx, "escaneando")
        return motor.predecir(img_bgr, cajas=cajas)


def _rasterizar_pagina(page):
    """Página de PDF -> imagen BGR (convención OpenCV) a OCR_DPI_PDF para el motor."""
    escala = OCR_DPI_PDF / 72.0
    with candado_pdf:
        pix = page.get_pixmap(matrix=fitz.Matrix(escala, escala))
        canales = pix.n
        # copia: la imagen no debe depender de la memoria de PyMuPDF una vez soltado el candado
        img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, canales).copy()
        pix = None
    if canales >= 4:
        return cv2.cvtColor(img_np, cv2.COLOR_RGBA2BGR)
    if canales == 3:
        return cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
    return cv2.cvtColor(img_np, cv2.COLOR_GRAY2BGR)


def leer_imagen(img_bgr, op, ctx):
    """
    El texto de UNA imagen ya en memoria (una captura de pantalla o lo que se pegó con Ctrl+V), en orden de
    lectura, para copiarlo. Usa el motor elegido, igual que un archivo. Devuelve el texto ('' si no hay nada).
    """
    from deus_machina.servicios.ocr.buscable import leer_con_cajas
    pedido = modo_objetivo(op.elegido, op.gpu_apta)
    if not motor.esta_listo(pedido):
        _fase(op, ctx, "cargando", OCR_NOMBRES[pedido])
    if _asegurar_motor(pedido, op, ctx) is None:
        raise _OcrSinMotor()
    _fase(op, ctx, "escaneando")
    renglones = documento.renglones_de_cajas(leer_con_cajas(img_bgr, lambda im: _reconocer(im, op, ctx, cajas=True)))
    return "\n\n".join(b[1] for b in documento.bloques(renglones)).strip()


def extraer(ruta, op, ctx):
    """Genera el .txt de un PDF o una imagen. Devuelve (ok, mensaje)."""
    if not os.path.exists(ruta):
        return False, "Archivo movido o no existe"

    salida = None
    doc = None
    try:
        carpeta = op.destino.carpeta_para(ruta)
        ctx.salida(carpeta)
        base = os.path.splitext(os.path.basename(ruta))[0]
        lineas = []
        _fase(op, ctx, "preparando")
        ctx.progreso(0)

        # El motor de IA se carga SOLO si alguna página lo necesita (la primera vez)
        usados = []
        cargado = []

        def _motor_listo():
            if not cargado:
                pedido = modo_objetivo(op.elegido, op.gpu_apta)
                if not motor.esta_listo(pedido):
                    _fase(op, ctx, "cargando", OCR_NOMBRES[pedido])
                modo = _asegurar_motor(pedido, op, ctx)
                if modo is None:
                    raise _OcrSinMotor()
                cargado.append(modo)
            return cargado[0]

        # Word / Markdown: títulos, párrafos, listas y tablas (con la caja de cada renglón se sabe cuál es cuál).
        # Se arma al final, con todas las hojas: así se sabe qué se repite y qué párrafo sigue en la otra
        estructura = op.formato in ("docx", "md")
        hojas, paginas_doc = [], []             # HojaLeida; luego [(número, [(tipo, texto)])]

        def _leer(img):
            """Lo que dice la hoja, con la caja de cada renglón y en orden de lectura (por columnas si las tiene)."""
            from deus_machina.servicios.ocr.buscable import leer_con_cajas
            modo = _motor_listo()
            # El motor no informa avance dentro de la página: no se inventa ningún porcentaje
            renglones = leer_con_cajas(img, lambda im: _reconocer(im, op, ctx, cajas=True))
            nombre = OCR_NOMBRES.get(motor.modo or modo, "OCR")
            if nombre not in usados:
                usados.append(nombre)
            return renglones

        nativas = con_ia = 0
        if os.path.splitext(ruta)[1].lower() in VALID_PDF_EXT:
            with candado_pdf:
                doc = fitz.open(ruta)
                paginas = len(doc)
            # Solo las páginas pedidas (vacío = todas)
            indices = interpretar_paginas(op.paginas, paginas) if op.paginas.strip() else list(range(paginas))
            total = max(1, len(indices))
            for n, i in enumerate(indices):
                # SALTAR: la página en curso SIEMPRE se termina (cortar el motor a media página
                # lo dejaría inestable); se corta antes de empezar la siguiente
                if ctx.saltar:
                    raise InterruptedError(f"se detuvo en la pág. {i + 1} de {paginas}")
                detalle = f"pág {i + 1}/{paginas}" if paginas > 1 else ""
                with candado_pdf:
                    pagina = doc[i]
                    texto = pagina.get_text()
                    if estructura and len(texto.strip()) >= OCR_MIN_CHARS_PAGINA:
                        if pagina.rotation:             # se endereza en la memoria: las medidas, como se ven
                            pagina.remove_rotation()
                            pagina = doc[i]
                        hojas.append(documento.hoja_de_pagina(i + 1, pagina, i))
                if len(texto.strip()) >= OCR_MIN_CHARS_PAGINA:
                    _fase(op, ctx, "nativo", detalle)
                    lineas += [f"--- Página {i + 1} ---", texto, ""]
                    nativas += 1
                else:
                    _motor_listo()
                    _fase(op, ctx, "escaneando", detalle)
                    img = _rasterizar_pagina(pagina)
                    leido = _leer(img)
                    if estructura:
                        hojas.append(documento.hoja_de_ocr(i + 1, documento.renglones_de_cajas(leido), 72.0 / OCR_DPI_PDF,
                                                           (img.shape[1], img.shape[0])))
                    lineas += [f"--- Página {i + 1} ---", documento.a_texto(leido), "\n"]
                    con_ia += 1
                    img = None
                    recolectar()
                ctx.progreso((n + 1) / total * (0.75 if estructura else 1))
            pagina = None
            if estructura:
                def _avisar(n, de):
                    if ctx.saltar:
                        raise InterruptedError(f"se detuvo al acomodar la pág. {n} de {de}")
                    ctx.progreso(0.75 + 0.25 * n / de)
                _fase(op, ctx, "ordenando")
                paginas_doc = documento.ordenar(hojas, doc.load_page, _avisar)
                hojas = []
            with candado_pdf:
                doc.close()
            doc = None
        else:
            # Cualquier formato admitido (SVG/HEIC vía FFmpeg); la transparencia se compone
            # sobre blanco para no perder texto oscuro
            _motor_listo()
            if ctx.saltar:
                raise InterruptedError()
            _fase(op, ctx, "escaneando")
            pil = _img_sobre_blanco(img_open_any(ruta, svg_lado=2048))
            img = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
            pil = None
            leido = _leer(img)
            if estructura:
                paginas_doc.append((1, documento.bloques(documento.renglones_de_cajas(leido), (img.shape[1], img.shape[0]))))
            lineas += ["--- Página 1 ---", documento.a_texto(leido), "\n"]
            con_ia = 1
            img = None
            ctx.progreso(1)

        # SALTAR durante la última página: 'Saltado' siempre significa que no hay archivo
        if ctx.saltar:
            raise InterruptedError()

        ia = " + ".join(usados)
        if con_ia and nativas:
            corto = f"Nativo + {ia}"
            completo = (f"Mixto: extracción directa (PyMuPDF) en {_plural_pag(nativas)} + "
                        f"Inteligencia Artificial ({ia}, modelos PP-OCRv6) en "
                        f"{_plural_pag(con_ia)} escaneada{'s' if con_ia != 1 else ''}")
            sufijo = "_OCR_IA.txt"
        elif con_ia:
            corto = ia
            completo = f"Inteligencia Artificial ({ia}, modelos PP-OCRv6)"
            sufijo = "_OCR_IA.txt"
        else:
            corto = "Nativo PyMuPDF"
            completo = "Extracción Directa (Librería: PyMuPDF/Fitz)"
            sufijo = "_OCR_Nativo.txt"

        if not lineas:
            return False, "No se detectó texto válido"

        _fase(op, ctx, "guardando")
        if estructura:
            if not any(contenido for _n, contenido in paginas_doc):
                return False, "No se detectó texto válido"
            if op.formato == "md" and op.unir is not None:
                # Todo el lote en un solo .md: cada archivo con su nombre como título
                ruta_unica = op.unir.agregar_texto(carpeta, os.path.basename(ruta), documento.a_markdown(paginas_doc))
                ctx.salida(os.path.dirname(ruta_unica))
                ctx.progreso(1)
                return True, f" ✅ Agregado al Markdown único (Motor: {corto})"
            ext = ".docx" if op.formato == "docx" else ".md"
            salida = _ruta_unica(os.path.join(carpeta, f"{base}_OCR{ext}"))
            if op.formato == "docx":
                documento.a_word(paginas_doc, salida, titulo=base)
            else:
                with open(salida, "w", encoding="utf-8") as f:
                    f.write(documento.a_markdown(paginas_doc))
            ctx.progreso(1)
            return True, f" ✅ {'Word' if op.formato == 'docx' else 'Markdown'} (Motor: {corto})"
        if op.unir is not None:
            # Todo el lote en un solo .txt: este archivo se agrega con su nombre y su motor
            ruta_unica = op.unir.agregar_texto(carpeta, f"{os.path.basename(ruta)}  ·  Motor: {completo}",
                                               "\n".join(lineas))
            ctx.salida(os.path.dirname(ruta_unica))
            ctx.progreso(1)
            return True, f" ✅ Agregado al TXT único (Motor: {corto})"

        # Nunca sobre un .txt que ya exista
        salida = _ruta_unica(os.path.join(carpeta, f"{base}{sufijo}"))
        lineas += ["=" * 40, "Generado por DEUS MACHINA | TOOLS", f"Motor: {completo}",
                   f"Fecha: {time.strftime('%Y-%m-%d %H:%M:%S')}", "=" * 40]
        with open(salida, "w", encoding="utf-8") as f:
            f.write("\n".join(lineas))
        ctx.progreso(1)
        return True, f" ✅ TXT (Motor: {corto})"

    except _OcrSinMotor:
        _fase(op, ctx, "error")
        return False, "Error Carga Motor OCR"
    except ErrorPDF as e:
        return False, f"⏭ Omitido (páginas: {e})"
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
        print(f"ERROR OCR: {e}")
        if "no such file" in str(e).lower():
            return False, "Archivo movido o no existe"
        return False, f"Error: {str(e)[:60]}"
    finally:
        if doc is not None:
            try:
                with candado_pdf:
                    doc.close()
            except Exception:
                pass
        recolectar()
