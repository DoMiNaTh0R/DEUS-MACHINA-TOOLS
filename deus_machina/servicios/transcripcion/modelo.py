# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""El modelo de Whisper en memoria: uno solo, compartido por Archivos, Enlaces y En vivo."""
import os
import threading
import time

from deus_machina.nucleo.carga import WhisperModel, recolectar
from deus_machina.nucleo.gpu import torch, whisper_kwargs_dispositivo
from deus_machina.nucleo.rutas import carpeta_app
from deus_machina.servicios.ia import gestor_ia

COLOR_DESCARGA, COLOR_CARGA = "#e67e22", "#4dd0e1"
LIMITE_CARGA_S = 600


def tamano_de(raw):
    """'small (Recomendado)' -> 'small'."""
    return raw.split()[0]


def ruta_local(tamano):
    """tools/faster_whisper/models/faster-whisper-{tamaño} junto al programa."""
    return os.path.join(carpeta_app(), "tools", "faster_whisper", "models", f"faster-whisper-{tamano}")


def _en_disco(tamano, local):
    """
    True si el modelo ya está descargado, en la carpeta de la app o en el caché de
    HuggingFace: así no se dice 'Descargando' si ya existe. 'large' se descarga como
    'large-v3' (o v2/v1), por eso se buscan todas sus variantes.
    """
    if os.path.isdir(local):
        return True
    variantes = {"large": ("large-v3", "large-v2", "large-v1"), "turbo": ("large-v3-turbo",)}.get(tamano, ())
    base = os.path.dirname(local)
    if any(os.path.isdir(os.path.join(base, f"faster-whisper-{v}")) for v in variantes):
        return True
    cache = os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub")
    # Los modelos de siempre los publica Systran; el turbo (large-v3-turbo), Mobius Labs: es el que trae faster-whisper
    return any(os.path.isdir(os.path.join(cache, f"models--{autor}--faster-whisper-{n}"))
               for n in (tamano, *variantes) for autor in ("Systran", "mobiuslabsgmbh"))


class ModeloWhisper:
    def __init__(self):
        self.candado = threading.Lock()     # protege el puntero: lo pueden liberar desde otro hilo
        self.modelo = None
        self.config = None                  # (tamaño, dispositivo)

    @staticmethod
    def dispositivo(usar_gpu):
        return "cuda" if usar_gpu and torch.cuda.is_available() else "cpu"

    def asegurar(self, raw, usar_gpu, aviso=None, rango=(0.10, 0.45), debe_parar=None):
        """
        Deja en memoria el modelo pedido. Si había otro, primero lo libera: dos a la vez saturan
        la RAM/VRAM. aviso(texto, color, fraccion) informa la carga dentro de 'rango'. Si cancelan
        lanza InterruptedError: el hilo de carga termina solo y su resultado se descarta.
        Devuelve (tamaño, dispositivo, ¿ya estaba en memoria?).
        """
        aviso = aviso or (lambda *_: None)
        tamano = tamano_de(raw)
        dispositivo = self.dispositivo(usar_gpu)
        config = (tamano, dispositivo)
        if self.modelo is not None and self.config != config:
            aviso(f"Cambiando de modelo ({self.config[0] if self.config else '?'} → {tamano})…", "#f39c12", rango[0])
            self.descargar()
            time.sleep(0.3)
        if self.modelo is not None:
            return tamano, dispositivo, True

        local = ruta_local(tamano)
        arg = local if os.path.isdir(local) else tamano         # local (sin internet) o se descarga sola
        accion, color = (("Cargando", COLOR_CARGA) if _en_disco(tamano, local) else ("Descargando", COLOR_DESCARGA))
        aviso(f"{accion} modelo {tamano}…", color, rango[0])
        compute = "int8_float16" if dispositivo == "cuda" else "int8"
        caja = {}

        def _cargar():
            try:
                caja["modelo"] = WhisperModel(arg, device=dispositivo, compute_type=compute,
                                              **whisper_kwargs_dispositivo(dispositivo))
            except Exception as e:
                caja["error"] = e

        gestor_ia.antes_de_cargar("whisper")
        hilo = threading.Thread(target=_cargar, name="dmt_whisper_carga", daemon=True)
        hilo.start()
        inicio = time.time()
        while hilo.is_alive():
            hilo.join(timeout=0.5)
            if debe_parar and debe_parar():
                raise InterruptedError("Cancelado durante la carga del modelo")
            pasados = time.time() - inicio
            if pasados >= LIMITE_CARGA_S:
                raise TimeoutError(f"Carga del modelo '{tamano}' superó {LIMITE_CARGA_S} s. Revisa tu conexión.")
            if hilo.is_alive():
                aviso(f"{accion} modelo {tamano}… ({int(pasados)} s)", color,
                      min(rango[0] + pasados / LIMITE_CARGA_S, rango[1]))
        if "error" in caja:
            raise caja["error"]
        with self.candado:
            self.modelo = caja["modelo"]
            self.config = config
        gestor_ia.marcar_cargado("whisper")
        print(f"✅ Modelo '{tamano}' cargado en {dispositivo}.")
        return tamano, dispositivo, False

    def descargar(self):
        """
        Libera el modelo de RAM/VRAM desde CUALQUIER hilo. El candado solo protege el puntero:
        la destrucción ocurre fuera, para no bloquear a CTranslate2 mientras libera sus hilos.
        """
        print("🧹 Liberando recursos de Whisper...")
        with self.candado:
            modelo = self.modelo
            self.modelo = None
            self.config = None
        if modelo is not None:
            # La caché de CUDA se vacía ANTES de destruir el modelo: CTranslate2 libera su
            # contexto al borrarlo y hacerlo después provoca un crash que Python no puede atrapar.
            try:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            try:
                del modelo
            except Exception as e:
                print(f"[Whisper cleanup] del model: {e}")
        recolectar()
        gestor_ia.marcar_descargado("whisper")
        print("✅ Modelo liberado.")


whisper = ModeloWhisper()
gestor_ia.registrar("whisper", whisper.descargar)
