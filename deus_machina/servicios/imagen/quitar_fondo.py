# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Quitar fondo con rembg. Dos modelos: uno fino para pelo y bordes (BiRefNet), que es el que viene elegido, y el
rápido (u2net). Cada uno se descarga la primera vez que se usa. El resultado puede quedar transparente, sobre un color o
sobre otra imagen, y recortado al sujeto.
"""
import io
import os
import sys
import threading
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.carga import Image, ImageOps, recolectar
from deus_machina.nucleo.rutas import _dmt_base_dir
from deus_machina.servicios.ia import gestor_ia
from deus_machina.servicios.imagen.base import _img_sobre_blanco, guardar_imagen, img_open_any
from deus_machina.servicios.lotes import Destino

_LIBERADOS = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/"
MODELO_RAPIDO = "Rápido"
MODELO_FINO = "Fino (pelo y bordes)"
# nombre: el que conoce rembg · md5: el mismo que verifica rembg · mb: lo que pesa la descarga
MODELOS = {
    MODELO_RAPIDO: {"nombre": "u2net", "mb": 176, "url": _LIBERADOS + "u2net.onnx",
                    "md5": "60024c5c889badc19c04ad937298a77b"},
    MODELO_FINO: {"nombre": "birefnet-general-lite", "mb": 224,
                  "url": _LIBERADOS + "BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
                  "md5": "4fab47adc4ff364be1713e97b7e66334"},
}
MODELO_DEFECTO = MODELO_FINO
FONDOS = ["Transparente", "Color", "Imagen"]
FORMATOS_FONDO = ["png", "webp", "jpg"]


@dataclass
class OpcionesFondo:
    destino: Destino = field(default_factory=Destino)
    modelo: str = MODELO_DEFECTO
    fondo: str = FONDOS[0]
    color: str = "#ffffff"              # con fondo "Color"
    imagen: str = ""                    # con fondo "Imagen": se ajusta para cubrir toda la foto
    al_sujeto: bool = False             # recorta lo que sobra alrededor del sujeto
    formato: str = "png"                # JPG no guarda transparencia: solo con fondo de color o de imagen


def _asegurar_numba_o_sustituto():
    """
    pymatting (dependencia de rembg) importa numba solo por sus decoradores
    (njit, prange, pndindex). El ejecutable no lo incluye (llvmlite pesa 115 MB), así
    que ahí se usa este sustituto mínimo: esas funciones corren en Python normal.
    DMT no usa el "alpha matting" de rembg, así que el resultado es idéntico y las
    librerías cargan más rápido. Si numba está disponible, no se toca.
    """
    if "numba" in sys.modules:
        return
    try:
        import numba  # noqa: F401
        return
    except Exception:
        pass
    import types
    import numpy as _np_numba

    sustituto = types.ModuleType("numba")

    def njit(*args, **kwargs):
        if len(args) == 1 and callable(args[0]) and not kwargs:
            return args[0]
        return lambda funcion: funcion

    sustituto.njit = njit
    sustituto.jit = njit
    sustituto.prange = range
    sustituto.pndindex = _np_numba.ndindex
    sustituto.__version__ = "0+sustituto-dmt"
    sys.modules["numba"] = sustituto
    print("[rembg] numba no está disponible: se usa un sustituto (sin efecto en Quitar fondo).")


def _rembg_dir_modelos():
    """%LOCALAPPDATA%/DEUS MACHINA/DeusMachinaTools/rembg_models (lo que se le pasa a rembg como U2NET_HOME)."""
    return os.path.join(_dmt_base_dir(), "rembg_models")


def ruta_modelo(nombre, existente=True):
    """
    rembg (2.0.7x+) guarda cada modelo en rembg_models/models/<nombre>/<nombre>.onnx y
    todavía lee el de versiones viejas en rembg_models/<nombre>.onnx.
    existente=True: la ruta del modelo ya bajado (o None). False: dónde bajarlo.
    """
    base = _rembg_dir_modelos()
    nueva = os.path.join(base, "models", nombre, f"{nombre}.onnx")
    if not existente:
        return nueva
    for ruta in (nueva, os.path.join(base, f"{nombre}.onnx")):
        try:
            if os.path.isfile(ruta) and os.path.getsize(ruta) > 1024 * 1024:
                return ruta
        except OSError:
            pass
    return None


def modelo_descargado(modelo):
    return ruta_modelo(MODELOS[modelo]["nombre"]) is not None


def _descargar_modelo(spec, on_progreso=None):
    """
    Baja el modelo directo del release oficial de rembg, con avance real. Antes lo bajaba rembg
    (pooch) recién después de cargar todas sus librerías y sin mostrar nada, y parecía que se
    quedaba "conectando". Verifica el MD5 oficial y solo al final lo deja en su lugar. Devuelve la ruta.
    """
    import hashlib
    import urllib.request as _req
    destino = ruta_modelo(spec["nombre"], existente=False)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    parcial = destino + ".part"
    md5 = hashlib.md5(usedforsecurity=False)
    try:
        peticion = _req.Request(spec["url"], headers={"User-Agent": "Mozilla/5.0"})
        with _req.urlopen(peticion, timeout=30) as resp, open(parcial, "wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            hecho = 0
            while True:
                bloque = resp.read(1024 * 1024)
                if not bloque:
                    break
                fh.write(bloque)
                md5.update(bloque)
                hecho += len(bloque)
                if on_progreso:
                    try:
                        on_progreso(hecho, total)
                    except Exception:
                        pass
        if md5.hexdigest() != spec["md5"]:
            raise ValueError("el archivo descargado no coincide con el oficial (MD5)")
        os.replace(parcial, destino)
        return destino
    finally:
        try:
            if os.path.exists(parcial):
                os.remove(parcial)
        except OSError:
            pass


def _rembg_ubicar_modelo(ruta, nombre):
    """Si la versión de rembg incluida busca el modelo en otra carpeta, se deja ahí."""
    if not ruta or not os.path.isfile(ruta):
        return
    try:
        from rembg.sessions import sessions_class
        clase = next(c for c in sessions_class if c.name() == nombre)
        carpeta = clase.model_dir() if hasattr(clase, "model_dir") else clase.u2net_home()
        esperado = os.path.join(carpeta, f"{nombre}.onnx")
    except Exception:
        return
    try:
        if (not os.path.exists(esperado) and os.path.normcase(os.path.abspath(esperado))
                != os.path.normcase(os.path.abspath(ruta))):
            os.makedirs(os.path.dirname(esperado), exist_ok=True)
            os.replace(ruta, esperado)
    except Exception as e:
        print(f"[Quitar fondo] No se pudo mover el modelo a {esperado}: {e}")


def _rembg_quitar_fondo(img, session, remove_fn):
    """
    Quita el fondo con rembg. Si la imagen YA trae transparencia, el modelo la
    ve compuesta sobre blanco (como la ve el usuario) y la máscara se combina
    con su canal alfa original (antes, un PNG/PSD transparente podía salir vacío).
    """
    from PIL import ImageChops
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    alfa = img.getchannel("A")
    if alfa.getextrema()[0] < 255:
        res = remove_fn(_img_sobre_blanco(img), session=session)
        if res.mode != "RGBA":
            res = res.convert("RGBA")
        salida = img.copy()
        salida.putalpha(ImageChops.multiply(res.getchannel("A"), alfa))
        return salida
    return remove_fn(img, session=session)


# ------------------------------------------------------------------------------
#   Después de quitar el fondo: recortar al sujeto y ponerle otro fondo
# ------------------------------------------------------------------------------
def caja_del_sujeto(img, margen=0.02, umbral=16):
    """La caja que encierra lo que quedó visible, con un pequeño margen. None si no quedó nada."""
    caja = img.getchannel("A").point(lambda v: 255 if v > umbral else 0).getbbox()
    if not caja:
        return None
    m = int(round(max(img.size) * margen))
    return (max(0, caja[0] - m), max(0, caja[1] - m), min(img.width, caja[2] + m), min(img.height, caja[3] + m))


def color_rgb(texto):
    """'#ff8800' o 'ff8800' -> (255, 136, 0). Blanco si no se entiende."""
    limpio = (texto or "").strip().lstrip("#")
    try:
        if len(limpio) == 3:
            limpio = "".join(c * 2 for c in limpio)
        return tuple(int(limpio[i:i + 2], 16) for i in (0, 2, 4)) if len(limpio) == 6 else (255, 255, 255)
    except ValueError:
        return 255, 255, 255


def componer(resultado, op):
    """El recorte (RGBA) con lo que se pidió: solo el sujeto, y transparente, sobre un color o sobre otra imagen."""
    if resultado.mode != "RGBA":
        resultado = resultado.convert("RGBA")
    if op.al_sujeto:
        caja = caja_del_sujeto(resultado)
        if caja:
            resultado = resultado.crop(caja)
    if op.fondo == FONDOS[1]:
        fondo = Image.new("RGB", resultado.size, color_rgb(op.color))
    elif op.fondo == FONDOS[2]:
        if not op.imagen or not os.path.isfile(op.imagen):
            raise ValueError("No se encontró la imagen elegida para el fondo")
        # Cubre toda la foto sin deformarse: lo que sobra de un lado se recorta por igual
        fondo = ImageOps.fit(img_open_any(op.imagen).convert("RGB"), resultado.size, Image.Resampling.LANCZOS)
    else:
        return resultado
    fondo.paste(resultado, mask=resultado.getchannel("A"))
    return fondo


# ------------------------------------------------------------------------------
#   El trabajo completo: la sesión se conserva para no recargar el modelo cada vez
# ------------------------------------------------------------------------------
_sesion = None
_sesion_de = None       # con qué modelo se cargó
_remove = None
_candado_sesion = threading.Lock()


def liberar():
    """Libera la sesión cargada (la llama el gestor de modelos)."""
    global _sesion, _sesion_de
    if _sesion is not None:
        _sesion, _sesion_de = None, None
        recolectar()
    gestor_ia.marcar_descargado("rembg")


gestor_ia.registrar("rembg", liberar)


def precargar():
    """
    Carga en segundo plano las librerías (rembg + onnxruntime + numba: unos 2-3 s la primera
    vez, que si no se pagan enteros al pulsar el botón). El MODELO no se carga aquí: eso ocupa
    memoria y se hace al procesar, para no desalojar a otros módulos de IA.
    """
    def _cargar():
        try:
            t0 = time.time()
            _asegurar_numba_o_sustituto()
            import rembg  # noqa: F401
            print(f"[Quitar fondo] Librerías listas en {time.time() - t0:.1f} s (el modelo se carga al procesar).")
        except Exception as e:
            print(f"[Quitar fondo] Precarga no crítica, falló: {e}")
    threading.Thread(target=_cargar, name="dmt_rembg_precarga", daemon=True).start()


def _bajar_modelo_en_paralelo(ctx, spec):
    """Empieza a bajar el modelo en un hilo y muestra el avance real. Al terminar: .ruta o .error."""
    estado = {"hecho": 0, "total": 0}

    def _bajar():
        try:
            hilo.ruta = _descargar_modelo(spec, lambda h, t: estado.update(hecho=h, total=t))
        except Exception as e:
            hilo.error = e

    hilo = threading.Thread(target=_bajar, name="dmt_rembg_descarga", daemon=True)
    hilo.ruta, hilo.error = None, None

    def _reportar():
        mb = 1024 * 1024
        ultimo = None
        while hilo.is_alive():
            time.sleep(0.25)
            h, t = estado["hecho"], estado["total"]
            if not h:
                continue
            if t:
                pct = int(h * 100 / t)
                if pct == ultimo:
                    continue
                ultimo = pct
                ctx.ocupado(False)
                ctx.estado(f"Descargando modelo de IA: {pct}%  ({h / mb:.0f} de {t / mb:.0f} MB) — solo la primera vez", "yellow")
                ctx.progreso(h / t)
            else:
                ctx.estado(f"Descargando modelo de IA: {h / mb:.0f} MB — solo la primera vez", "yellow")

    hilo.reportero = threading.Thread(target=_reportar, name="dmt_rembg_avance", daemon=True)
    hilo.start()
    hilo.reportero.start()
    return hilo


def _preparar_sesion(ctx, modelo=MODELO_DEFECTO):
    """Carga rembg y el modelo pedido si hace falta. Corre dentro del turno de IA."""
    global _sesion, _sesion_de, _remove
    spec = MODELOS.get(modelo) or MODELOS[MODELO_DEFECTO]
    with _candado_sesion:
        if _sesion is not None and _sesion_de == spec["nombre"]:
            return
        if _sesion is not None:         # estaba el otro modelo: los dos a la vez no caben en equipos justos
            _sesion, _sesion_de = None, None
            recolectar()
        # PyInstaller: las DLL y paquetes están en _MEIPASS
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            if meipass not in sys.path:
                sys.path.insert(0, meipass)
            if meipass not in os.environ.get("PATH", ""):
                os.environ["PATH"] = meipass + os.pathsep + os.environ.get("PATH", "")

        # U2NET_HOME → ruta escribible y persistente en CUALQUIER PC
        carpeta = _rembg_dir_modelos()
        os.makedirs(carpeta, exist_ok=True)
        os.environ["U2NET_HOME"] = carpeta

        ctx.ocupado(True)
        if ruta_modelo(spec["nombre"]):
            ctx.estado("Cargando modelo de IA...", "yellow")
            descarga = None
        else:
            ctx.estado(f"Conectando para descargar el modelo de IA ({spec['mb']} MB)... Solo ocurrirá la primera vez.", "yellow")
            # Modelo que falta: se empieza a bajar YA, en paralelo con la carga de las librerías
            descarga = _bajar_modelo_en_paralelo(ctx, spec)

        # rembg llama requires() en sus dependencias y en el .exe no existen los dist-info
        import importlib.metadata as _imeta
        if not getattr(_imeta, "_rembg_patched", False):
            _orig_req = _imeta.requires

            def _safe_req(pkg):
                try:
                    return _orig_req(pkg)
                except Exception:
                    return []
            _imeta.requires = _safe_req
            _imeta._rembg_patched = True

        _asegurar_numba_o_sustituto()

        # Importación con un reintento silencioso
        for intento in range(2):
            try:
                from rembg import new_session, remove
                break
            except Exception:
                if intento == 1:
                    raise
                for mod in [k for k in sys.modules if "rembg" in k]:
                    sys.modules.pop(mod, None)
                time.sleep(0.2)

        if descarga is not None:
            descarga.join()
            descarga.reportero.join(2)
            if descarga.error is not None:
                print(f"[Quitar fondo] La descarga directa del modelo falló ({descarga.error}); la intenta rembg por su cuenta.")
                ctx.estado(f"Descargando modelo de IA ({spec['mb']} MB)... Solo ocurrirá la primera vez.", "yellow")
            else:
                _rembg_ubicar_modelo(descarga.ruta, spec["nombre"])
                ctx.estado("Cargando modelo de IA...", "yellow")
            ctx.ocupado(True)

        # Con --windowed sys.stdout/stderr pueden ser None y pooch/tqdm escriben ahí al descargar
        bak_out, bak_err = sys.stdout, sys.stderr
        if sys.stdout is None:
            sys.stdout = io.StringIO()
        if sys.stderr is None:
            sys.stderr = io.StringIO()
        try:
            gestor_ia.antes_de_cargar("rembg")
            _sesion = new_session(spec["nombre"])
            _sesion_de = spec["nombre"]
            _remove = remove
            gestor_ia.marcar_cargado("rembg")
        finally:
            sys.stdout, sys.stderr = bak_out, bak_err
            ctx.ocupado(False)


def recortar(fpath, op, ctx):
    """
    Quita el fondo de una imagen. 'op' son las OpcionesFondo (o solo el Destino: transparente y en PNG,
    como siempre). Devuelve (ok, mensaje).
    """
    if isinstance(op, Destino):
        op = OpcionesFondo(destino=op)
    try:
        _preparar_sesion(ctx, op.modelo)
    except Exception as e:
        ctx.ocupado(False)
        return False, f"Error al cargar el modelo: {str(e)[:150]}"
    if not os.path.exists(fpath):
        return False, "ARCHIVO NO ENCONTRADO"
    try:
        ctx.estado(f"Recortando: {os.path.basename(fpath)[:60]}", "#90ee90")
        # img_open_any: ICO (capa mayor), PSD, SVG, HEIC, TIFF 16 bits y orientación EXIF correcta
        img = img_open_any(fpath)
        resultado = componer(_rembg_quitar_fondo(img, _sesion, _remove), op)
        # Sin fondo, el JPG no sirve (no guarda transparencia): se queda en PNG
        ext = op.formato if (op.formato in FORMATOS_FONDO and (op.formato != "jpg" or op.fondo != FONDOS[0])) else "png"
        carpeta = op.destino.carpeta_para(fpath)
        ctx.salida(carpeta)
        base = os.path.splitext(os.path.basename(fpath))[0]
        salida = _ruta_unica(os.path.join(carpeta, f"{base}_sin_fondo.{ext}"))
        if ext == "png":
            resultado.save(salida, format="PNG")
        else:
            guardar_imagen(resultado, salida, calidad=95)
        ctx.progreso(1)
        return True, " ✅ COMPLETADO "
    except Exception as e:
        return False, str(e)[:120]
