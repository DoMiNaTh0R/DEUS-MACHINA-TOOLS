# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Motor de OCR que corre en un proceso aparte. Este módulo nunca importa Qt."""
import multiprocessing
import os
import shutil
import sys
import time

from deus_machina.nucleo.gpu import _cuda_preparar_dlls
from deus_machina.nucleo.registro import _dmt_preparar_stdio_hijo, _dmt_registrar_dlls
from deus_machina.nucleo.rutas import _dir_escribible, _dmt_base_dir, _is_frozen_build, raiz_fuente
from deus_machina.nucleo.sin_ventana import evitar_consolas
from deus_machina.servicios.ocr.constantes import OCR_LIMITE_CPU, OCR_MODELO_DET, OCR_MODELO_REC


def _ocr_dir_base_app():
    if _is_frozen_build():
        return os.path.dirname(sys.executable)
    return raiz_fuente()


_OCR_DIR_PADDLE = None


def _ocr_dir_paddle():
    """
    tools/paddleocr: cache de PaddleX y modelos descargados (official_models).
    Junto al programa si ya trae los modelos o si se puede escribir ahí; si no
    (instalado en una carpeta protegida), en %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools.
    """
    global _OCR_DIR_PADDLE
    if _OCR_DIR_PADDLE:
        return _OCR_DIR_PADDLE
    junto = os.path.join(_ocr_dir_base_app(), "tools", "paddleocr")
    trae_modelos = all(_ocr_modelo_completo(os.path.join(junto, "official_models", n))
                       for n in (OCR_MODELO_DET, OCR_MODELO_REC))
    if trae_modelos or _dir_escribible(junto):
        _OCR_DIR_PADDLE = junto
    else:
        _OCR_DIR_PADDLE = os.path.join(_dmt_base_dir(), "tools", "paddleocr")
        print(f"[OCR] Carpeta del programa sin permisos de escritura; modelos en {_OCR_DIR_PADDLE}")
    return _OCR_DIR_PADDLE


def _ocr_modelo_completo(carpeta):
    try:
        if not os.path.isfile(os.path.join(carpeta, "inference.yml")):
            return False
        return any(f.lower().endswith((".pdiparams", ".safetensors", ".onnx"))
                   for f in os.listdir(carpeta))
    except OSError:
        return False


def _ocr_ruta_modelo(nombre):
    return os.path.join(_ocr_dir_paddle(), "official_models", nombre)


def _ocr_asegurar_modelo(nombre, avisar=None):
    """
    Devuelve la carpeta local del modelo si ya esta completa en tools/paddleocr.
    Si no, devuelve None y PaddleX lo descarga ahi mismo (PADDLE_PDX_CACHE_HOME).
    Si existe en la cache de usuario de PaddleX (~/.paddlex) se copia en vez de descargar.
    """
    destino = _ocr_ruta_modelo(nombre)
    if _ocr_modelo_completo(destino):
        return destino
    if os.path.isdir(destino):
        # Descarga previa incompleta: se aparta (no se borra) para que PaddleX la rehaga
        apartado = f"{destino}_incompleto_{int(time.time())}"
        try:
            os.rename(destino, apartado)
            print(f"[OCR] Modelo incompleto apartado: {apartado}")
        except OSError as e:
            print(f"[OCR] No se pudo apartar {destino}: {e}")
    cache_usuario = os.path.join(os.path.expanduser("~"), ".paddlex", "official_models", nombre)
    if (_ocr_modelo_completo(cache_usuario)
            and os.path.normcase(os.path.abspath(cache_usuario)) != os.path.normcase(os.path.abspath(destino))):
        try:
            if avisar:
                avisar(f"Motor: copiando {nombre} a tools…", "#3498db")
            os.makedirs(os.path.dirname(destino), exist_ok=True)
            shutil.copytree(cache_usuario, destino)
            print(f"[OCR] Modelo copiado desde la cache de usuario: {nombre}")
            return destino
        except Exception as e:
            print(f"[OCR] No se pudo copiar {nombre}: {e}")
            shutil.rmtree(destino, ignore_errors=True)
    return None


def _ocr_preparar_entorno_paddle():
    """Debe correr ANTES del primer import de paddleocr/paddlex."""
    base = _ocr_dir_paddle()
    os.makedirs(base, exist_ok=True)
    os.environ["PADDLE_PDX_CACHE_HOME"] = base
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")


def _ocr_stdio_seguro():
    """En builds sin consola sys.stdout/stderr son None y PaddleX escribe logs ahi."""
    try:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
    except Exception:
        pass


def _ocr_vaciar_cache_paddle():
    try:
        paddle = sys.modules.get("paddle")
        if (paddle is not None and paddle.device.is_compiled_with_cuda()
                and paddle.device.cuda.device_count() > 0):
            paddle.device.cuda.empty_cache()
    except Exception as e:
        print(f"[OCR] No se pudo vaciar la cache de Paddle: {e}")


def _ocr_crear_paddle(gpu, avisar=None):
    # Invariante: las DLLs CUDA/cuDNN ya estan precargadas (_cuda_preparar_dlls).
    _ocr_preparar_entorno_paddle()
    _ocr_stdio_seguro()
    det_dir = _ocr_asegurar_modelo(OCR_MODELO_DET, avisar)
    rec_dir = _ocr_asegurar_modelo(OCR_MODELO_REC, avisar)
    if avisar and not (det_dir and rec_dir):
        avisar("Motor: descargando modelos PP-OCRv6 en tools (solo la primera vez)…", "#3498db")
    from paddleocr import PaddleOCR
    kw = dict(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        text_detection_model_name=OCR_MODELO_DET,
        text_recognition_model_name=OCR_MODELO_REC,
    )
    if det_dir:
        kw["text_detection_model_dir"] = det_dir
    if rec_dir:
        kw["text_recognition_model_dir"] = rec_dir
    if gpu:
        kw["device"] = "gpu:0"
    else:
        # enable_mkldnn=False: con PaddlePaddle 3.3.1 sigue el error
        # ConvertPirAttribute2RuntimeAttribute en la ruta oneDNN/PIR.
        kw.update(device="cpu", enable_mkldnn=False,
                  text_det_limit_type="max", text_det_limit_side_len=OCR_LIMITE_CPU)
    return PaddleOCR(**kw)


def _poligono(caja):
    """Caja de un motor (4 puntos o [x0, y0, x1, y1]) a 4 puntos [x, y]: arriba-izq, arriba-der, abajo-der, abajo-izq."""
    valores = [float(v) for fila in caja for v in (fila if hasattr(fila, "__len__") else [fila])]
    if len(valores) == 4:
        x0, y0, x1, y1 = valores
        return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return [[valores[i], valores[i + 1]] for i in range(0, 8, 2)]


def _cajas_rapid(salida):
    """
    Lo que leyó RapidOCR con posiciones: [(texto, polígono de la línea, [(palabra, polígono), ...], confianza), ...].
    Coordenadas en píxeles de la imagen que se le pasó.
    """
    textos = list(salida.txts or [])
    notas = list(salida.scores or [])
    cajas = salida.boxes if salida.boxes is not None else []
    palabras = list(salida.word_results or [])
    lineas = []
    for i, texto in enumerate(textos):
        por_palabra = []
        if i < len(palabras):
            por_palabra = [(str(p[0]), _poligono(p[2])) for p in palabras[i] if p and str(p[0]).strip()]
        lineas.append((str(texto), _poligono(cajas[i]), por_palabra, float(notas[i]) if i < len(notas) else 0.0))
    return lineas


def _leer_rapid(motor, img, **k):
    """
    Lee sin el paso que busca renglones de cabeza: en hojas apenas chuecas volteaba renglones derechos y salían ilegibles
    (Paddle tampoco lo usa). Solo si casi nada se entendió —una hoja escaneada al revés— se prueba con él.
    """
    salida = motor(img, use_cls=False, **k)
    notas = [float(n) for n in (salida.scores or [])]
    if notas and sum(notas) / len(notas) < 0.75:
        otra = motor(img, use_cls=True, **k)
        nuevas = [float(n) for n in (otra.scores or [])]
        if nuevas and sum(nuevas) > sum(notas):
            return otra
    return salida


def _cajas_paddle(r):
    """Igual que _cajas_rapid. Paddle parte las palabras en trozos (y da los espacios aparte): aquí se vuelven a unir."""
    textos = list(r.get("rec_texts") or [])
    polis = r.get("rec_polys")
    if polis is None:
        polis = r.get("dt_polys")
    if polis is None:
        polis = []
    trozos = r.get("text_word") or []
    notas = list(r.get("rec_scores") or [])
    cajas = r.get("text_word_boxes") or []
    lineas = []
    for i, texto in enumerate(textos):
        por_palabra, actual = [], None
        if i < len(trozos) and i < len(cajas) and len(trozos[i]) == len(cajas[i]):
            for trozo, caja in zip(trozos[i], cajas[i]):
                trozo = str(trozo)
                if not trozo.strip():
                    actual = None               # un espacio cierra la palabra
                    continue
                x0, y0, x1, y1 = (float(v) for v in caja)
                if actual is None:
                    actual = [trozo, x0, y0, x1, y1]
                    por_palabra.append(actual)
                else:
                    actual[0] += trozo
                    actual[1:] = [min(actual[1], x0), min(actual[2], y0), max(actual[3], x1), max(actual[4], y1)]
        poli = _poligono(polis[i])
        # Paddle mide cada palabra del centro de su primera letra al centro de la última: le falta media
        # letra por lado. Se le devuelve, sin pisar a la palabra vecina ni salirse del renglón.
        tope_izq, tope_der = min(p[0] for p in poli), max(p[0] for p in poli)
        medidas = [(p[1], p[3]) for p in por_palabra]        # como las dio el motor, antes de ensanchar ninguna
        for j, p in enumerate(por_palabra):
            letras = len(p[0])
            if letras < 2:
                continue
            x0, x1 = medidas[j]
            media = (x1 - x0) / (2 * (letras - 1))
            izq = max(tope_izq, (medidas[j - 1][1] + x0) / 2) if j else tope_izq
            der = min(tope_der, (medidas[j + 1][0] + x1) / 2) if j + 1 < len(medidas) else tope_der
            p[1], p[3] = max(izq, x0 - media), min(der, x1 + media)
        lineas.append((str(texto), poli, [(p[0], _poligono(p[1:])) for p in por_palabra],
                       float(notas[i]) if i < len(notas) else 0.0))
    return lineas


def _ocr_proceso_principal(conn):
    """
    Punto de entrada del PROCESO del motor OCR (multiprocessing, modo spawn).
    Funciona igual en .py, PyInstaller y Nuitka (freeze_support está en el main).
    """
    # PaddlePaddle corre "where ccache" al cargarse: sin esto, en la app compilada abría una consola negra
    evitar_consolas()
    # Silencia los avisos informativos del registro C++ de Paddle (glog), como
    # "Please NOTE: device: 0, GPU Compute Capability...". Los errores siguen saliendo.
    os.environ.setdefault("GLOG_minloglevel", "2")
    _ocr_stdio_seguro()
    motor = None
    modo = None

    def avisar(texto, color):
        try:
            conn.send(("estado", texto, color))
        except Exception:
            pass

    try:
        padre = multiprocessing.parent_process()
    except Exception:
        padre = None

    while True:
        try:
            if not conn.poll(1.0):
                if padre is not None and not padre.is_alive():
                    break          # la app se cerró: este proceso también
                continue
            msg = conn.recv()
        except (EOFError, OSError):
            break
        orden = msg[0]
        try:
            if orden == "cargar":
                nuevo = msg[1]
                print(f"[OCR proceso] Cargando {nuevo}...")
                _dmt_registrar_dlls("antes de cargar el motor")
                if nuevo == "rapid_cpu":
                    from rapidocr import RapidOCR
                    motor = RapidOCR(params={"Global.log_level": "error", "Rec.rec_batch_num": 1})     # de uno en uno: lee igual y tarda menos
                else:
                    # Primero las DLL CUDA 12.9 / cuDNN 9 que usa PaddlePaddle (sin PyTorch)
                    if not _cuda_preparar_dlls():
                        try:
                            import torch  # noqa: F401  (respaldo: builds con torch)
                        except Exception as e:
                            print(f"[OCR proceso] DLL de CUDA no encontradas: {e}")
                    motor = _ocr_crear_paddle(gpu=(nuevo == "paddle_gpu"), avisar=avisar)
                modo = nuevo
                print(f"[OCR proceso] {nuevo} listo.")
                _dmt_registrar_dlls("motor cargado")
                conn.send(("ok", modo))
            elif orden == "predecir":
                if motor is None:
                    raise RuntimeError("No hay motor OCR cargado")
                img = msg[1]
                con_cajas = len(msg) > 2 and bool(msg[2])     # PDF buscable: hace falta dónde está cada palabra
                if modo == "rapid_cpu":
                    if con_cajas:
                        lineas = _cajas_rapid(_leer_rapid(motor, img, return_word_box=True))
                    else:
                        salida = _leer_rapid(motor, img)
                        lineas = [str(t) for t in (salida.txts or [])]
                else:
                    lineas = []
                    for r in (motor.predict(img, return_word_box=True) if con_cajas else motor.predict(img)):
                        if con_cajas:
                            lineas.extend(_cajas_paddle(r))
                        else:
                            lineas.extend(str(t) for t in (r.get("rec_texts") or []))
                conn.send(("ok", lineas))
            elif orden == "vaciar_cache":
                _ocr_vaciar_cache_paddle()
                conn.send(("ok", None))
            elif orden == "salir":
                conn.send(("ok", None))
                break
        except BaseException as e:  # noqa: BLE001
            import traceback as _tb
            try:
                conn.send(("error", f"{type(e).__name__}: {e}", _tb.format_exc()))
            except Exception:
                break


# Proceso hijo del motor: su salida va al log ANTES de que corra nada más
_dmt_preparar_stdio_hijo()
