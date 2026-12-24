# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Transcripción en vivo desde el micrófono, por fragmentos de unos 5 segundos."""
import queue
import threading
import time

from deus_machina.nucleo.carga import np
from deus_machina.servicios.transcripcion.modelo import tamano_de, whisper
from deus_machina.servicios.transcripcion.whisper import WHISPER_SR, _trans_opts_idioma, _transcribe_safe

BLOQUE = 1024
FRAGMENTO_S = 5
# Medido con tiny, base, small y medium: la voz clara da 0.91 o más; el silencio y el ruido, 0.65 o menos
CONFIANZA_IDIOMA = 0.8
_MAPEADORES = ("Microsoft Sound Mapper", "Mapeador de sonido", "Asignador de sonido")


def _seguridad(info):
    return getattr(info, "language_probability", 0) or 0


def _limpiar_nombre(nombre):
    """Arregla errores de codificación (tildes raras) en Windows: 'MicrÃ³fono' -> 'Micrófono'."""
    try:
        return nombre.encode("latin-1").decode("utf-8")
    except Exception:
        return nombre


def listar_microfonos():
    """{nombre limpio: índice}. Tarda ~0.2 s: llamarlo en un hilo. Solo pregunta, no abre ningún micrófono."""
    dispositivos = {}
    try:
        import pyaudio
        p = pyaudio.PyAudio()
        # El nombre REAL del predeterminado de Windows
        real = "Desconocido"
        try:
            real = _limpiar_nombre(p.get_default_input_device_info()["name"])
        except Exception:
            pass
        for i in range(p.get_host_api_info_by_index(0).get("deviceCount")):
            info = p.get_device_info_by_host_api_device_index(0, i)
            if info.get("maxInputChannels") > 0:
                crudo = info.get("name")
                nombre = f"Predeterminado - {real}" if any(x in crudo for x in _MAPEADORES) else _limpiar_nombre(crudo)
                if nombre in dispositivos:
                    nombre = f"{nombre} ({i})"
                dispositivos[nombre] = i
        p.terminate()
    except Exception as e:
        print(f"Error detectando micros: {e}")
        dispositivos = {"Default (Sistema)": None}
    return dispositivos


def punto_de_corte(audio, rate, objetivo_s):
    """Dónde cortar un fragmento para no partir palabras: el momento más silencioso (de 100 ms) del último segundo."""
    n = len(audio)
    ini = int(max(0.0, objetivo_s - 1.0) * rate)
    ventana = max(1, int(0.1 * rate))
    k = (n - ini) // ventana
    if k < 2:
        return n
    zona = audio[ini:ini + k * ventana].reshape(k, ventana)
    j = int(np.argmin((zona * zona).mean(axis=1)))
    return ini + j * ventana + ventana // 2


class GrabacionEnVivo:
    """
    correr() va en un hilo y vuelve al terminar la grabación. al_estado(texto, color), al_texto(texto),
    al_empezar() cuando el modelo ya cargó y empieza a grabar, al_sistema(texto) para avisos que van
    dentro de la transcripción y al_modelo(raw) si se tuvo que cambiar de modelo.
    """

    def __init__(self, raw_modelo, usar_gpu, indice_mic, idioma, al_estado=None, al_texto=None, al_empezar=None,
                 al_sistema=None, al_modelo=None):
        self.raw = raw_modelo
        self.usar_gpu = usar_gpu
        self.indice_mic = indice_mic
        self.idioma_elegido = idioma
        self._estado = al_estado or (lambda *_: None)
        self._texto = al_texto or (lambda *_: None)
        self._empezar = al_empezar or (lambda: None)
        self._sistema = al_sistema or (lambda *_: None)
        self._modelo = al_modelo or (lambda *_: None)
        self.activa = True
        self.terminada = threading.Event()
        self.error = None

    def detener(self):
        self.activa = False

    def _cargar_modelo(self):
        raw = self.raw
        # En CPU los modelos grandes no alcanzan a transcribir al ritmo de la voz
        if whisper.dispositivo(self.usar_gpu) == "cpu" and tamano_de(raw) in ("medium", "turbo", "large"):
            print(f"⚠️ '{tamano_de(raw)}' en CPU — cambiando a 'small'.")
            self._sistema("\n[SISTEMA]: ⚠️ CPU detectada. Cambiando a 'small'.\n\n")
            self._modelo("small")
            raw = "small"
        whisper.asegurar(raw, self.usar_gpu, lambda t, c=None, _f=None: self._estado(t, c or "#f39c12"),
                         debe_parar=lambda: not self.activa)

    def _transcribir(self, audio, idioma):
        """
        Un fragmento (float32, 16 kHz) con el modelo cargado. En Automático el idioma se detecta en
        CADA fragmento: si cambias de idioma al hablar, el texto cambia contigo. Un fragmento dudoso
        (ruido, una palabra suelta) se queda con el idioma que venía. Devuelve (texto, idioma).
        """
        automatico = self.idioma_elegido is None
        opciones = dict(beam_size=2, vad_filter=True, vad_parameters=dict(min_silence_duration_ms=500))
        texto, info = "", None
        # El candado evita que liberen el modelo a mitad de la inferencia
        with whisper.candado:
            modelo = whisper.modelo
            if modelo is not None:
                segmentos, info = _transcribe_safe(modelo, audio, **opciones, **_trans_opts_idioma(None if automatico else idioma))
                # El idioma se detecta al llamar y el texto se decodifica al leerlo: descartar esto no gasta de más
                if automatico and idioma and info.language != idioma and _seguridad(info) < CONFIANZA_IDIOMA:
                    segmentos, info = _transcribe_safe(modelo, audio, **opciones, language=idioma)
                texto = " ".join(s.text for s in segmentos).strip()
            modelo = None
        if automatico and texto and info is not None and info.language != idioma and _seguridad(info) >= CONFIANZA_IDIOMA:
            idioma = info.language
            self._estado(f"Grabando... (idioma: {idioma.upper()})", "#e74c3c")
        return texto, idioma

    def correr(self):
        try:
            self._grabar()
        finally:
            self.terminada.set()

    def _grabar(self):
        import pyaudio
        try:
            self._cargar_modelo()
        except InterruptedError:
            self._estado("Cancelado", None)
            return
        except Exception as e:
            print(f"Error cargando modelo en live: {e}")
            self.error = f"No se pudo cargar el modelo: {str(e)[:120]}"
            return

        p = pyaudio.PyAudio()
        try:
            stream = p.open(format=pyaudio.paInt16, channels=1, rate=WHISPER_SR, input=True,
                            input_device_index=self.indice_mic, frames_per_buffer=BLOQUE)
        except Exception as e:
            print(f"Error abriendo micrófono: {e}")
            self.error = f"No se pudo abrir el micrófono: {str(e)[:120]}"
            try:
                p.terminate()
            except Exception:
                pass
            return

        self._empezar()
        self._estado("Grabando...", "#e74c3c")

        # El micrófono se lee SIN PAUSA en un hilo aparte: mientras Whisper transcribe un
        # fragmento, el siguiente se sigue grabando y no se pierde ese audio.
        cola = queue.Queue()
        capturando = threading.Event()
        capturando.set()

        def _capturar():
            while capturando.is_set():
                try:
                    cola.put(stream.read(BLOQUE, exception_on_overflow=False))
                except Exception:
                    time.sleep(0.01)

        hilo = threading.Thread(target=_capturar, name="dmt_live_mic", daemon=True)
        hilo.start()

        def _tomar():
            datos = []
            while True:
                try:
                    datos.append(cola.get_nowait())
                except queue.Empty:
                    break
            if not datos:
                return np.zeros(0, dtype=np.float32)
            return np.frombuffer(b"".join(datos), dtype=np.int16).astype(np.float32) / 32768.0

        idioma = self.idioma_elegido
        pendiente = np.zeros(0, dtype=np.float32)
        try:
            while self.activa:
                pendiente = np.concatenate([pendiente, _tomar()])
                if len(pendiente) < FRAGMENTO_S * WHISPER_SR:
                    time.sleep(0.05)
                    continue
                corte = punto_de_corte(pendiente, WHISPER_SR, FRAGMENTO_S)
                fragmento, pendiente = pendiente[:corte], pendiente[corte:]
                try:
                    texto, idioma = self._transcribir(fragmento, idioma)
                    if texto:
                        self._texto(texto)
                except Exception as e:
                    print(f"Error Live: {e}")
        finally:
            capturando.clear()
            hilo.join(timeout=1.5)
            # Lo último que se dijo antes de DETENER también se transcribe
            try:
                resto = np.concatenate([pendiente, _tomar()])
                if len(resto) >= int(0.5 * WHISPER_SR):
                    texto, _ = self._transcribir(resto, idioma)
                    if texto:
                        self._texto(texto)
            except Exception as e:
                print(f"Error Live (último fragmento): {e}")
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
            try:
                # Pausa mínima para que PortAudio libere los recursos del driver antes de
                # Pa_Terminate(): sin este margen el driver de audio puede acceder a memoria
                # ya liberada y provocar un crash que no captura try/except.
                time.sleep(0.2)
                p.terminate()
            except Exception:
                pass
