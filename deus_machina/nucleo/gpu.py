# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""GPU NVIDIA sin PyTorch: DLL de CUDA/cuDNN, detección con cudart y NVML."""
import ctypes
import importlib
import os
import site
import sys
import threading

from deus_machina.nucleo.rutas import _is_frozen_build, resource_path


# --- INICIO DEL TRUCO ---
# Creamos un "torch falso" para que la interfaz no falle al preguntar por .cuda
class DummyCuda:
    def is_available(self): return False
    def device_count(self): return 0
    def empty_cache(self): pass


class DummyTorch:
    def __init__(self): self.cuda = DummyCuda()


# ==============================================================================
#   CUDA SIN TORCH
# ------------------------------------------------------------------------------
#   DMT no usa PyTorch para calcular nada: solo lo usaba para (1) saber si hay
#   GPU NVIDIA, su nombre y su capacidad de cómputo, y (2) cargar las DLL de
#   CUDA 12.9 / cuDNN 9.10 que usan CTranslate2 (Whisper) y PaddlePaddle (OCR).
#   Importar torch cargaba además torch_cuda.dll y torch_cpu.dll (más de 1.5 GB)
#   sin usarlas. Ahora:
#     · las DLL de NVIDIA se precargan directamente desde su carpeta
#         - compilado: <app>\cuda  (PyInstaller: _internal\cuda)
#         - .py:       site-packages\torch\lib  (sin importar torch)
#     · la GPU se detecta con cudart (misma prueba que hace torch) y NVML
#       (driver de NVIDIA) para nombre y capacidad de cómputo.
#   Si algo de esto falla y torch está instalado, se usa torch como antes.
# ==============================================================================
_CUDA_LOCK = threading.Lock()


_CUDA_DIR = None                  # None = sin evaluar; "" = no encontrada


_CUDA_DIR_HANDLES = []


# DLLs propias de PyTorch u opcionales que NO se cargan (ni se empaquetan)
_CUDA_NO_CARGAR_PREFIJOS = ("torch", "c10", "caffe2", "fbgemm", "asmjit", "shm", "uv",
                            "libiomp", "cupti", "cufftw", "cusolvermg")


_CUDA_NO_CARGAR_EXACTOS = {"nvrtc64_120_0.alt.dll"}


_CUDA_ORDEN_CARGA = ("cudart", "nvjitlink", "cublaslt", "cublas", "curand", "cufft",
                     "cusparse", "cusolver", "nvrtc", "zlibwapi", "cudnn_graph",
                     "cudnn_engines", "cudnn_heuristic", "cudnn_ops", "cudnn_cnn",
                     "cudnn_adv", "cudnn64")


def _cuda_dll_util(nombre):
    n = nombre.lower()
    return (n.endswith(".dll") and not n.startswith(_CUDA_NO_CARGAR_PREFIJOS)
            and n not in _CUDA_NO_CARGAR_EXACTOS)


def _cuda_buscar_carpeta():
    candidatos = []
    if os.environ.get("DMT_CUDA_DIR"):
        candidatos.append(os.environ["DMT_CUDA_DIR"])
    candidatos.append(resource_path("cuda"))
    candidatos.append(os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "cuda"))
    try:
        import importlib.util as _ilu
        spec = _ilu.find_spec("torch")          # solo ubica el paquete, NO lo importa
        if spec is not None and spec.origin:
            candidatos.append(os.path.join(os.path.dirname(spec.origin), "lib"))
    except Exception:
        pass
    for carpeta in candidatos:
        if carpeta and os.path.isfile(os.path.join(carpeta, "cudart64_12.dll")):
            return carpeta
    return None


def _cuda_preparar_dlls(precargar=True):
    """Deja listas las DLL de CUDA/cuDNN para CTranslate2 y PaddlePaddle. Devuelve la carpeta o None."""
    global _CUDA_DIR
    with _CUDA_LOCK:
        if _CUDA_DIR is not None:
            return _CUDA_DIR or None
        if os.name != "nt":
            _CUDA_DIR = ""
            return None
        carpeta = _cuda_buscar_carpeta()
        if not carpeta:
            _CUDA_DIR = ""
            print("[CUDA] No se encontraron las DLL de CUDA 12.9 / cuDNN 9.")
            return None
        try:
            _CUDA_DIR_HANDLES.append(os.add_dll_directory(carpeta))
        except Exception:
            pass
        os.environ["PATH"] = carpeta + os.pathsep + os.environ.get("PATH", "")
        if precargar:
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
            k32.LoadLibraryExW.restype = wintypes.HMODULE

            def _orden(nombre):
                n = nombre.lower()
                for i, prefijo in enumerate(_CUDA_ORDEN_CARGA):
                    if n.startswith(prefijo):
                        return (i, n)
                return (len(_CUDA_ORDEN_CARGA), n)

            dlls = sorted((n for n in os.listdir(carpeta) if _cuda_dll_util(n)), key=_orden)
            for nombre in dlls:
                # 0x1100 = LOAD_LIBRARY_SEARCH_DEFAULT_DIRS | LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR (igual que torch)
                if not k32.LoadLibraryExW(os.path.join(carpeta, nombre), None, 0x00001100):
                    print(f"[CUDA] No se pudo cargar {nombre} (error {ctypes.get_last_error()})")
        _CUDA_DIR = carpeta
        return carpeta


def _nvml_abrir():
    """NVML (viene con el driver de NVIDIA) ya iniciada, o None. Hay que cerrarla con nvmlShutdown."""
    nvml = None
    sistema = os.environ.get("SystemRoot", r"C:\Windows")
    for ruta in (os.path.join(sistema, "System32", "nvml.dll"),
                 os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                              "NVIDIA Corporation", "NVSMI", "nvml.dll"),
                 "nvml.dll"):
        try:
            nvml = ctypes.CDLL(ruta)
            break
        except OSError:
            continue
    if nvml is None or nvml.nvmlInit_v2() != 0:
        return None
    return nvml


def cuda_del_driver():
    """Hasta qué versión de CUDA llega el driver, como (mayor, menor). None si no se pudo saber."""
    nvml = _nvml_abrir()
    if nvml is None:
        return None
    try:
        version = ctypes.c_int(0)
        if nvml.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(version)) != 0:
            return None
        return version.value // 1000, (version.value % 1000) // 10
    except AttributeError:
        return None
    finally:
        try:
            nvml.nvmlShutdown()
        except Exception:
            pass


def _nvml_info(bus_id=None):
    """(nombre, (mayor, menor)) de la GPU vía NVML (viene con el driver de NVIDIA)."""
    nvml = _nvml_abrir()
    if nvml is None:
        return None, None
    try:
        disp = ctypes.c_void_p()
        ok = False
        if bus_id:
            ok = nvml.nvmlDeviceGetHandleByPciBusId_v2(ctypes.c_char_p(bus_id), ctypes.byref(disp)) == 0
        if not ok:
            ok = nvml.nvmlDeviceGetHandleByIndex_v2(ctypes.c_uint(0), ctypes.byref(disp)) == 0
        if not ok:
            return None, None
        nombre = None
        buf = ctypes.create_string_buffer(96)
        if nvml.nvmlDeviceGetName(disp, buf, ctypes.c_uint(96)) == 0:
            nombre = buf.value.decode("utf-8", "replace")
        cc = None
        mayor, menor = ctypes.c_int(0), ctypes.c_int(0)
        if nvml.nvmlDeviceGetCudaComputeCapability(disp, ctypes.byref(mayor), ctypes.byref(menor)) == 0:
            cc = (mayor.value, menor.value)
        return nombre, cc
    finally:
        try:
            nvml.nvmlShutdown()
        except Exception:
            pass


class _CudaLigera:
    """Lo único que DMT usaba de torch.cuda, sin cargar PyTorch."""

    def __init__(self):
        self._evaluada = False
        self._disponible = False
        self._nombre = None
        self._cc = None
        self.motivo = ""

    def _evaluar(self):
        if self._evaluada:
            return
        self._evaluada = True
        carpeta = _cuda_preparar_dlls()
        if not carpeta:
            self.motivo = "no se encontraron las DLL de CUDA"
            return
        try:
            cudart = ctypes.CDLL(os.path.join(carpeta, "cudart64_12.dll"))
            cantidad = ctypes.c_int(0)
            codigo = cudart.cudaGetDeviceCount(ctypes.byref(cantidad))
            if codigo != 0 or cantidad.value < 1:
                # 35 = driver demasiado viejo para CUDA 12.9; 100 = no hay GPU NVIDIA
                self.motivo = f"cudaGetDeviceCount={codigo}, dispositivos={cantidad.value}"
                return
        except Exception as e:
            self.motivo = f"{type(e).__name__}: {e}"
            return
        # La GPU ya se confirmó arriba; el bus PCI solo AYUDA a que NVML apunte
        # a la GPU correcta si hay varias. Si algo falla aquí (nombre de función,
        # DLL sin ese símbolo...) no debe invalidar la detección ya hecha.
        bus_id = None
        try:
            bus = ctypes.create_string_buffer(64)
            if cudart.cudaDeviceGetPCIBusId(bus, ctypes.c_int(64), ctypes.c_int(0)) == 0:
                bus_id = bus.value
        except Exception as e:
            print(f"[CUDA] No se pudo leer el bus PCI (se sigue sin distinguir GPU por bus): {e}")
        try:
            self._nombre, self._cc = _nvml_info(bus_id)
        except Exception as e:
            print(f"[CUDA] NVML no disponible (nombre/capacidad de cómputo desconocidos): {e}")
        self._disponible = True

    def is_available(self):
        self._evaluar()
        return self._disponible

    def device_count(self):
        return 1 if self.is_available() else 0

    def get_device_name(self, indice=0):
        if not self.is_available():
            raise RuntimeError("CUDA no disponible")
        return self._nombre or "NVIDIA GPU"

    def get_device_capability(self, indice=0):
        if not self.is_available():
            raise RuntimeError("CUDA no disponible")
        if self._cc is None:
            raise RuntimeError("No se pudo leer la capacidad de cómputo (NVML)")
        return self._cc

    def empty_cache(self):
        # La memoria de GPU la administran CTranslate2 y PaddlePaddle, no torch.
        pass


class _TorchLigero:
    """Sustituto de 'torch' con solo la parte .cuda que usa la interfaz."""
    ligero = True

    def __init__(self):
        self.cuda = _CudaLigera()


def _cuda_iniciar():
    """
    Tier-2: prepara CUDA sin torch. Si no se logra y torch está instalado
    (modo .py o builds antiguos), se usa torch como antes.
    """
    ligero = _TorchLigero()
    try:
        if ligero.cuda.is_available():
            return ligero
    except Exception as e:
        ligero.cuda.motivo = str(e)
    try:
        import importlib.util as _ilu
        if _ilu.find_spec("torch") is not None:
            print(f"[CUDA] Detección sin torch no disponible ({ligero.cuda.motivo}); se intenta con torch.")
            mod = importlib.import_module("torch")
            if mod.cuda.is_available():
                return mod
    except Exception as e:
        print(f"[CUDA] torch tampoco disponible: {e}")
    return ligero


def whisper_kwargs_dispositivo(device):
    """
    Argumentos extra para WhisperModel segun el dispositivo.
    En CPU se fijan los hilos: con PaddlePaddle en el mismo proceso, CTranslate2
    con hilos por defecto transcribe ~2.5x mas lento tras usar PaddleOCR
    (medido en el kit de pruebas CUDA 12.9). Con cpu_threads fijo no pasa.
    """
    if str(device).lower() == "cpu":
        return {"cpu_threads": max(1, (os.cpu_count() or 4) // 2)}
    return {}


def _avisar_dlls_nvidia_de_pip():
    """
    PaddlePaddle precarga todas las DLLs de <site-packages>\\nvidia\\*\\bin. Si existen,
    chocan con el cuDNN/cuBLAS que ya cargo torch y 'import paddle' falla con
    WinError 127. El stack CUDA 12.9 de DMT usa SOLO las DLLs de torch\\lib.
    """
    try:
        bases = set()
        try:
            bases.update(site.getsitepackages())
        except Exception:
            pass
        bases.add(os.path.join(sys.prefix, "Lib", "site-packages"))
        if _is_frozen_build():
            bases.add(os.path.dirname(sys.executable))
            if getattr(sys, "_MEIPASS", None):
                bases.add(sys._MEIPASS)
        for base in bases:
            carpeta = os.path.join(base, "nvidia")
            if not os.path.isdir(carpeta):
                continue
            con_dll = []
            for nombre in os.listdir(carpeta):
                bin_dir = os.path.join(carpeta, nombre, "bin")
                if os.path.isdir(bin_dir) and any(f.lower().endswith(".dll") for f in os.listdir(bin_dir)):
                    con_dll.append(nombre)
            if con_dll:
                print(f"⚠️ [GPU SETUP] DLLs NVIDIA de pip en {carpeta}: {', '.join(sorted(con_dll))}")
                print("   PaddleOCR GPU fallara (WinError 127): chocan con las DLLs de torch. "
                      "Desinstala los paquetes nvidia-* de este entorno.")
    except Exception as e:
        print(f"[GPU SETUP] No se pudo revisar DLLs NVIDIA de pip: {e}")


class _TorchPerezoso:
    """
    El 'torch' que usa la app: prepara CUDA la primera vez que alguien pregunta por
    él. Cargar las DLL tarda: desde la interfaz se pregunta siempre en un hilo.
    """

    def __init__(self):
        self._real = None
        self._candado = threading.Lock()

    def _resolver(self):
        with self._candado:
            if self._real is None:
                try:
                    self._real = _cuda_iniciar()
                except Exception as e:
                    print(f"[CUDA] No disponible: {e}")
                    self._real = DummyTorch()
            return self._real

    @property
    def cuda(self):
        return self._resolver().cuda

    @property
    def ligero(self):
        return getattr(self._resolver(), "ligero", False)

    def evaluado(self):
        """True si ya se evaluó CUDA (preguntar ya no bloquea)."""
        return self._real is not None


torch = _TorchPerezoso()


def nombre_gpu_rapido():
    """Nombre de la GPU solo con NVML: no carga CUDA, sirve para mostrarlo al arrancar."""
    try:
        return _nvml_info()[0]
    except Exception:
        return None


def analizar_gpu(is_video=False, ligero=False):
    """
    (activa, texto, color) de la GPU para las pantallas.
    - is_video=True: muestra advertencias de AV1 en series 2000/3000.
    - ligero=True: solo con NVML, sin cargar CUDA (NVENC no la necesita).
    Llamar en un hilo: sin ligero, la primera vez carga las DLL de CUDA.
    """
    import re
    if ligero:
        name = nombre_gpu_rapido()
        if not name:
            return False, "NO DETECTADA (Probablemente AMD/Intel o Drivers faltantes)", "#c92c2c"
        name = name.upper()
    else:
        if not torch.cuda.is_available():
            return False, "NO DETECTADA (Probablemente AMD/Intel o Drivers faltantes)", "#c92c2c"
        try:
            name = torch.cuda.get_device_name(0).upper()
        except Exception:
            name = "UNKNOWN GPU"

    # 1. Casos "raros" (workstation, server): gris, pero activable manualmente
    special_cards = ["QUADRO", "TESLA", "RTX A", "T1000", "T600", "A2000", "A4000", "A5000", "A6000", "L40"]
    if any(x in name for x in special_cards):
        return True, f"{name} (No probado - Manual)", "gray"

    # 2. Detección numérica (GeForce / RTX)
    nums = re.findall(r'\d{4}', name)
    if nums:
        model_num = int(nums[0])
        if model_num >= 4000:
            return True, f"{name} (DETECTADA)", "#2cc985"
        if 2000 <= model_num < 4000:
            if is_video:
                return True, f"{name} (No recomendada para AV1)", "#f1c40f"
            return True, f"{name} (DETECTADA - Compatible)", "#f1c40f"
        return True, f"{name} (Legacy - Manual)", "#c92c2c"

    # 3. Antiguas (3 dígitos): sigue bloqueado
    if re.findall(r'\d{3}', name):
        return False, f"{name} (Antigua/No soportada)", "#c92c2c"
    return False, f"{name} (Genérica/No probada)", "gray"
