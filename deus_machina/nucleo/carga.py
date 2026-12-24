# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Librerías pesadas bajo demanda.

Hasta la 3.1 se cargaban todas al abrir la app (numpy, OpenCV, PyMuPDF, python-docx,
faster-whisper, yt-dlp...), usara o no el módulo que las necesita. Aquí cada nombre es
un sustituto ligero: la librería se importa la primera vez que alguien la usa, y el
resto del código la escribe igual que siempre (np.array, fitz.open, yt_dlp.YoutubeDL).

Se resuelve siempre contra sys.modules: si yt-dlp se actualiza en caliente y se vuelve
a importar, todos pasan a usar la copia nueva sin tener que avisarles.
"""
import importlib
import sys
import threading


class Perezoso:
    """Sustituye a un módulo (o a un atributo suyo) hasta que hace falta de verdad."""
    __slots__ = ("_modulo", "_attr", "_cargador")

    def __init__(self, modulo, attr=None, cargador=None):
        self._modulo = modulo
        self._attr = attr
        self._cargador = cargador

    def _resolver(self):
        mod = sys.modules.get(self._modulo)
        # Otro hilo puede estar a medio importarlo (la precarga de una pantalla): import_module espera a que termine
        if mod is None or getattr(getattr(mod, "__spec__", None), "_initializing", False):
            mod = self._cargador() if self._cargador else importlib.import_module(self._modulo)
        return getattr(mod, self._attr) if self._attr else mod

    def __getattr__(self, nombre):
        return getattr(self._resolver(), nombre)

    def __call__(self, *args, **kwargs):
        return self._resolver()(*args, **kwargs)

    def __instancecheck__(self, obj):
        return isinstance(obj, self._resolver())

    def __repr__(self):
        return f"<Perezoso {self._modulo}{'.' + self._attr if self._attr else ''}>"


def _cargar_pymupdf():
    mod = importlib.import_module("pymupdf")
    # PyMuPDF imprime en consola errores de PDFs con imágenes dañadas
    # ("MuPDF error: ... image height is zero"); no afectan el resultado.
    try:
        mod.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
    return mod


def _cargar_whisper():
    # CUDA PRIMERO y SOLO: CTranslate2 reutiliza las DLL de CUDA 12.9 / cuDNN 9.10 ya
    # cargadas. Hacerlo en otro orden volvía aleatoria la carga de DLLs.
    from deus_machina.nucleo.gpu import torch
    try:
        torch.cuda.is_available()
    except Exception as e:
        print(f"[CUDA] No disponible: {e}")
    return importlib.import_module("faster_whisper")


def _cargar_ytdlp():
    from deus_machina.nucleo import ytdlp_live
    try:
        return importlib.import_module("yt_dlp")
    except Exception as e:
        finder = ytdlp_live._YTDLP_LIVE_FINDER
        if finder is None or not finder.activo:
            raise
        print(f"[yt-dlp] La copia actualizada no cargó ({e}); se usa la incluida en la app.")
        ytdlp_live._desactivar_ytdlp_live()
        return importlib.import_module("yt_dlp")


np = Perezoso("numpy")
cv2 = Perezoso("cv2")
pypdf = Perezoso("pypdf")
fitz = Perezoso("pymupdf", cargador=_cargar_pymupdf)
# PyMuPDF no admite que dos hilos lo usen a la vez: puede tumbar la app entera (violación de acceso).
# Y pasa de verdad: la lista lee las páginas de cada PDF en segundo plano mientras un trabajo abre otro.
# Todo lo que use fitz toma este candado, y los trabajos largos lo sueltan entre página y página.
candado_pdf = threading.RLock()


_pedir_recoleccion = None


def usar_recolector(pedir):
    """La interfaz se encarga de recolectar en su hilo: pedir() se lo encarga desde cualquier otro hilo."""
    global _pedir_recoleccion
    _pedir_recoleccion = pedir


def recolectar():
    """
    gc.collect(), sin peligro desde cualquier hilo. Con interfaz, se hace en el hilo de ella (si lo hace un hilo
    de trabajo y libera objetos de Qt, la app se cae); y siempre con el candado de PDF, porque al recolectar
    también se liberan objetos de PyMuPDF, y eso también es usarlo.
    """
    import gc
    if _pedir_recoleccion is not None and threading.current_thread() is not threading.main_thread():
        _pedir_recoleccion()
        return
    with candado_pdf:
        gc.collect()
faster_whisper = Perezoso("faster_whisper", cargador=_cargar_whisper)
WhisperModel = Perezoso("faster_whisper", "WhisperModel", cargador=_cargar_whisper)
yt_dlp = Perezoso("yt_dlp", cargador=_cargar_ytdlp)
piexif = Perezoso("piexif")
mutagen = Perezoso("mutagen")
EasyID3 = Perezoso("mutagen.easyid3", "EasyID3")
MP4 = Perezoso("mutagen.mp4", "MP4")
Document = Perezoso("docx", "Document")
openpyxl = Perezoso("openpyxl")
Presentation = Perezoso("pptx", "Presentation")
Image = Perezoso("PIL.Image")
ImageOps = Perezoso("PIL.ImageOps")


def disponible(sustituto):
    """True si la librería de ese sustituto se puede usar (la importa si hace falta)."""
    try:
        sustituto._resolver()
        return True
    except Exception as e:
        print(f"[Carga] {sustituto!r} no disponible: {e}")
        return False


def precargar(*sustitutos):
    """Importa en un hilo aparte lo que una pantalla va a necesitar, sin hacerla esperar."""
    def _trabajo():
        for s in sustitutos:
            disponible(s)
    threading.Thread(target=_trabajo, name="dmt_precarga", daemon=True).start()
