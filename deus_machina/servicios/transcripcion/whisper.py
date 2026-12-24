# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Whisper: opciones, lectura del audio a memoria, transcripción segura y guardado del resultado."""
import subprocess
import threading
from dataclasses import dataclass

from deus_machina.nucleo.carga import np
from deus_machina.nucleo.ffmpeg import get_startup_info

# "turbo" es large-v3-turbo, de OpenAI: el large-v3 con el decodificador recortado (1.6 GB en vez de 3 GB).
# Casi tan preciso y varias veces más rápido; no sirve para traducir al inglés (no se entrenó para eso).
MODELOS = ("tiny (Muy Rápido)", "base (Rápido)", "small (Recomendado)", "medium (Preciso)",
           "turbo (Muy Preciso y Rápido)", "large (Solo GPU Potente)")
MODELO_DEFECTO = "small (Recomendado)"
MODELOS_VIVO = ("tiny (Ultra Rápido)", "base (Rápido)", "small (Equilibrado)", "medium (Preciso - GPU)",
                "turbo (Muy Preciso - GPU)", "large (Lento - GPU Potente)")
MODELO_VIVO_DEFECTO = "small (Equilibrado)"
FORMATOS = (".txt (Texto Plano)", ".srt (Subtítulos)", ".vtt (Web Video)", ".lrc (Letra con tiempos)")

# Corte de los subtítulos: (letras por línea, líneas). None = los renglones tal como los entrega Whisper.
CORTE_ORIGINAL = "Como los da Whisper"
CORTES = {CORTE_ORIGINAL: None, "Estándar · 2 líneas de 42 letras": (42, 2), "Una línea de 42 letras": (42, 1),
          "Vertical · 2 líneas de 32 letras": (32, 2)}
CORTE_LRC = (60, 1)             # una letra de canción va en renglones cortos, de una sola línea
_FIN_FRASE = (".", "?", "!", "…", "。", "？", "！")
_PAUSA_MENOR = (",", ";", ":", "—", "、", "，")


@dataclass
class Ajustes:
    """Lo que afina el resultado sin cambiar de modelo."""
    vocabulario: str = ""           # nombres y términos que Whisper suele escribir mal
    corte: str = CORTE_ORIGINAL     # CORTES


def es_turbo(modelo):
    return str(modelo or "").split()[0:1] == ["turbo"]


def tarea_real(modelo, tarea):
    """El modelo turbo no sabe traducir: con él siempre se transcribe en el idioma del audio."""
    return "transcribe" if es_turbo(modelo) else tarea


def medidas_de_corte(formato, ajustes):
    """(letras por línea, líneas) con que se cortan los renglones de ese formato, o None si no se tocan."""
    if ".lrc" in formato:
        return CORTE_LRC
    if ".srt" in formato or ".vtt" in formato:
        return CORTES.get(getattr(ajustes, "corte", None))
    return None


# Whisper trabaja por dentro SIEMPRE con audio float32, 16 kHz, mono.
WHISPER_SR = 16000


# Idioma del audio para Whisper (None = detectarlo solo, que es lo predeterminado)
TRANS_IDIOMA_AUTO = "Automático (detectar)"


# Para material que MEZCLA idiomas (una canción en japonés + inglés + coreano, una
# entrevista bilingüe...): Whisper detecta el idioma en cada segmento en vez de
# fijar uno solo para todo el archivo.
TRANS_IDIOMA_MULTI = "Multilingüe (mezcla)"


TRANS_IDIOMAS = {
    TRANS_IDIOMA_AUTO: None,
    TRANS_IDIOMA_MULTI: "multi",
    "Español": "es", "Inglés": "en", "Portugués": "pt", "Francés": "fr", "Italiano": "it",
    "Alemán": "de", "Catalán": "ca", "Neerlandés": "nl", "Polaco": "pl", "Ruso": "ru",
    "Ucraniano": "uk", "Turco": "tr", "Árabe": "ar", "Hindi": "hi", "Japonés": "ja",
    "Coreano": "ko", "Chino": "zh",
}


def _trans_opts_idioma(idioma):
    """
    Opción elegida -> parámetros de faster-whisper:
      · None     → detecta el idioma una vez y lo usa para todo (Automático)
      · "multi"  → detecta el idioma en CADA segmento (material que mezcla idiomas)
      · "es"/... → fija ese idioma
    """
    if idioma == "multi":
        return {"language": None, "multilingual": True}
    return {"language": idioma}


class _SegmentoDMT:
    """Trozo de transcripción con los mismos campos que usan las pantallas."""
    __slots__ = ("start", "end", "text", "words")

    def __init__(self, start, end, text, words=None):
        self.start, self.end, self.text, self.words = start, end, text, words


def _partir_segmento(seg, max_dur=6.0, max_chars=84):
    """
    El modo por lotes devuelve trozos de hasta 30 s: con los tiempos de cada
    palabra se parten en renglones de subtítulo normales (hasta ~6 s u 84
    caracteres, cortando en pausas o al terminar una frase).
    """
    palabras = [w for w in (getattr(seg, "words", None) or []) if w.word.strip()]
    if not palabras or (seg.end - seg.start) <= max_dur:
        return [seg]
    trozos, actual = [], []
    for w in palabras:
        if actual:
            texto = "".join(x.word for x in actual)
            fin_de_frase = (texto.rstrip().endswith((".", "?", "!", "…", "。", "？", "！"))
                            and actual[-1].end - actual[0].start >= 1.5)
            if (w.end - actual[0].start > max_dur or len(texto) + len(w.word) > max_chars
                    or w.start - actual[-1].end > 0.6 or fin_de_frase):
                trozos.append(_SegmentoDMT(actual[0].start, actual[-1].end, texto.strip(), actual))
                actual = []
        actual.append(w)
    if actual:
        trozos.append(_SegmentoDMT(actual[0].start, actual[-1].end,
                                   "".join(x.word for x in actual).strip(), actual))
    return trozos


def _transcribe_por_lotes(model, audio, **kwargs):
    """
    Modo rápido: BatchedInferencePipeline de faster-whisper. El audio se corta
    por la voz (VAD) y varios trozos se transcriben A LA VEZ en la GPU (8 por
    tanda; 4 en CPU), en vez de uno detrás de otro. Medido con 6 min de voz:
    GPU (small) 21 s -> 4.3 s y CPU (base) 38 s -> 21 s, con el mismo acierto.
    Se piden los tiempos por palabra (casi no cuestan) para que los .srt/.vtt
    salgan en renglones normales. Si el primer lote falla (por ejemplo, sin
    memoria de video), se sigue en el modo normal sin perder nada.
    """
    from faster_whisper import BatchedInferencePipeline
    originales = dict(kwargs)
    en_gpu = str(getattr(getattr(model, "model", None), "device", "")).lower() == "cuda"
    kwargs["vad_filter"] = True          # el modo por lotes corta el audio por la voz
    kwargs["word_timestamps"] = True
    segmentos, info = BatchedInferencePipeline(model=model).transcribe(
        audio, batch_size=8 if en_gpu else 4, **kwargs)

    def _con_respaldo():
        it = iter(segmentos)
        try:
            primero = next(it)
        except StopIteration:
            return
        except Exception as e:
            print(f"[Whisper] Modo rápido falló al empezar ({e}); se sigue en modo normal.")
            normales, _ = _transcribe_safe(model, audio, **originales)
            yield from normales
            return
        yield from _partir_segmento(primero)
        for seg in it:
            yield from _partir_segmento(seg)

    return _con_respaldo(), info


def _transcribe_safe(model, audio, rapido=False, **kwargs):
        """
        Wrapper para faster_whisper.transcribe() que hace fallback sin VAD
        si onnxruntime no está disponible en el entorno frozen (exe compilado).
        Si la versión instalada no conoce 'multilingual', reintenta sin esa opción.
        rapido=True: modo por lotes (2-4x más rápido en archivos largos con GPU);
        si no se puede usar, sigue en el modo normal.
        """
        if rapido:
            try:
                return _transcribe_por_lotes(model, audio, **kwargs)
            except Exception as e:
                print(f"[Whisper] Modo rápido no disponible ({e}); se usa el normal.")
        try:
            return model.transcribe(audio, **kwargs)
        except TypeError as e:
            if "multilingual" not in str(e) or "multilingual" not in kwargs:
                raise
            print("[WARN] Esta versión de faster-whisper no soporta multilingüe por segmento.")
            kwargs.pop("multilingual", None)
            return model.transcribe(audio, **kwargs)
        except RuntimeError as e:
            err = str(e).lower()
            if "onnxruntime" in err or "vad" in err:
                print("[WARN] VAD filter no disponible, reintentando sin VAD...")
                kwargs.pop("vad_filter", None)
                kwargs.pop("vad_parameters", None)
                return model.transcribe(audio, vad_filter=False, **kwargs)
            raise


def transcribir_audio(modelo, audio, idioma=None, tarea="transcribe", rapido=False, vocabulario="", por_palabra=False):
    """
    La transcripción de archivos y enlaces, siempre con los mismos parámetros. Devuelve (segmentos, info).
    vocabulario: nombres y términos que se le dan a Whisper como pista en cada tramo del audio.
    por_palabra: pide el tiempo de cada palabra (hace falta para cortar los subtítulos por líneas).
    """
    extra = {}
    terminos = [" ".join(t.split()) for t in (vocabulario or "").replace("\n", ",").split(",")]
    if any(terminos):
        extra["hotwords"] = ", ".join(t for t in terminos if t)[:600]
    if por_palabra:
        extra["word_timestamps"] = True
    return _transcribe_safe(modelo, audio, rapido=rapido, beam_size=5, **_trans_opts_idioma(idioma), task=tarea,
                            condition_on_previous_text=True, vad_filter=True,
                            vad_parameters=dict(min_silence_duration_ms=500), **extra)


# ------------------------------------------------------------------------------
#   Subtítulos cortados por líneas (con el tiempo de cada palabra)
# ------------------------------------------------------------------------------
def cabe(texto, max_linea, max_lineas):
    """
    ¿Ese texto entra en un renglón? No basta con contar letras: dos líneas de 42 no admiten cualquier texto
    de 84, porque las palabras no se parten. Tiene que haber un espacio que deje las dos líneas dentro del ancho.
    """
    texto = " ".join(texto.split())
    if len(texto) <= max_linea:
        return True
    if max_lineas < 2 or len(texto) > 2 * max_linea + 1:
        return False
    if " " not in texto:
        return len(texto) <= 2 * max_linea
    return any(i <= max_linea and len(texto) - i - 1 <= max_linea for i, c in enumerate(texto) if c == " ")


def envolver(texto, max_linea, max_lineas):
    """El texto de un subtítulo en una o dos líneas parejas (una pirámide corta arriba se lee peor)."""
    texto = " ".join(texto.split())
    if max_lineas < 2 or len(texto) <= max_linea:
        return texto
    espacios = [i for i, c in enumerate(texto) if c == " "]
    if not espacios:
        mitad = len(texto) // 2             # idiomas sin espacios (japonés, chino)
        return texto[:mitad] + "\n" + texto[mitad:]

    def _costo(i):
        izq, der = i, len(texto) - i - 1
        pasa = max(0, izq - max_linea) + max(0, der - max_linea)
        tras_coma = texto[i - 1] in _PAUSA_MENOR + _FIN_FRASE
        return pasa * 100 + abs(izq - der) - (6 if tras_coma else 0)

    corte = min(espacios, key=_costo)
    return texto[:corte] + "\n" + texto[corte + 1:]


def _sin_palabras(seg, max_linea, max_lineas):
    """Un renglón que llegó sin el tiempo de cada palabra: se parte por su texto y el tiempo se reparte por letras."""
    texto = " ".join(seg.text.split())
    if cabe(texto, max_linea, max_lineas):
        return [_SegmentoDMT(seg.start, seg.end, envolver(texto, max_linea, max_lineas))]
    trozos, actual = [], ""
    for palabra in texto.split(" "):
        if actual and not cabe(f"{actual} {palabra}", max_linea, max_lineas):
            trozos.append(actual)
            actual = palabra
        else:
            actual = f"{actual} {palabra}".strip()
    if actual:
        trozos.append(actual)
    total, t0, salida = max(1, sum(len(x) for x in trozos)), seg.start, []
    for trozo in trozos:
        t1 = t0 + (seg.end - seg.start) * len(trozo) / total
        salida.append(_SegmentoDMT(t0, t1, envolver(trozo, max_linea, max_lineas)))
        t0 = t1
    return salida


def recortar_subtitulos(segmentos, max_linea=42, max_lineas=2, max_dur=7.0, min_dur=0.8):
    """
    Renglones de subtítulo cómodos de leer: como mucho 'max_lineas' de 'max_linea' letras y 7 segundos.
    Se corta donde se cortaría al hablar: al terminar una frase, en una pausa o, si no cabe, en la última coma.
    Cada renglón empieza y acaba con sus propias palabras (por eso hace falta el tiempo de cada una).
    """
    capacidad = max_linea * max_lineas
    salida, actual = [], []

    def _cerrar():
        if actual:
            texto = "".join(w.word for w in actual).strip()
            salida.append(_SegmentoDMT(actual[0].start, actual[-1].end, envolver(texto, max_linea, max_lineas)))
            actual.clear()

    for seg in segmentos:
        palabras = [w for w in (getattr(seg, "words", None) or []) if w.word.strip()]
        if not palabras:
            _cerrar()
            salida.extend(_sin_palabras(seg, max_linea, max_lineas))
            continue
        for w in palabras:
            if actual:
                texto = "".join(x.word for x in actual)
                dura = actual[-1].end - actual[0].start
                fin_frase = texto.rstrip().endswith(_FIN_FRASE) and (len(texto) > capacidad * 0.4 or dura >= 1.5)
                pausa = w.start - actual[-1].end > 0.6
                desborda = not cabe(texto + w.word, max_linea, max_lineas) or w.end - actual[0].start > max_dur
                if fin_frase or pausa:
                    _cerrar()
                elif desborda:
                    # No cabe: mejor cortar donde acabó una frase o en la última coma (pasado el primer tercio)
                    # que a media idea; lo que sigue a ese punto pasa al renglón siguiente
                    zona = range(len(actual) - 2, len(actual) // 3 - 1, -1)
                    corte = next((i for i in zona if actual[i].word.rstrip().endswith(_FIN_FRASE)), None)
                    if corte is None:
                        # Una coma entre números ("15, 2020", "1,500") no es una pausa
                        corte = next((i for i in zona if actual[i].word.rstrip().endswith(_PAUSA_MENOR)
                                      and not actual[i + 1].word.strip()[:1].isdigit()), None)
                    resto = actual[corte + 1:] if corte is not None else []
                    if resto:
                        del actual[corte + 1:]
                    _cerrar()
                    actual.extend(resto)
            actual.append(w)
    _cerrar()
    # Un renglón que dura un parpadeo no se alcanza a leer: se alarga hasta donde empieza el siguiente
    for i, s in enumerate(salida):
        if s.end - s.start < min_dur:
            tope = salida[i + 1].start if i + 1 < len(salida) else s.start + min_dur
            s.end = max(s.end, min(s.start + min_dur, tope))
    return salida


def preparar_segmentos(segmentos, formato, ajustes=None):
    """Los renglones como se van a escribir en ese formato (cortados por líneas, si así se pidió)."""
    medidas = medidas_de_corte(formato, ajustes)
    return recortar_subtitulos(segmentos, *medidas) if medidas else list(segmentos)


def decodificar(ruta, pista=None, debe_parar=None, al_proceso=None):
    """
    Decodifica el audio de CUALQUIER archivo (audio o video) directo a memoria,
    en el formato exacto que Whisper usa por dentro: float32, 16 kHz, mono.

    · Sin filtros: Whisper rinde mejor con el audio crudo (su front-end log-Mel
      ya maneja el volumen; normalizar/filtrar no ayuda y puede dar alucinaciones).
    · Sin archivos temporales: FFmpeg escribe al pipe y aquí se arma el arreglo.
    · Corre en un proceso aparte (no compite con la interfaz) y se puede matar.

    pista: índice de la pista de audio si el archivo tiene varias (None = la
    que elige FFmpeg). al_proceso(proc): para poder matarlo desde afuera.
    Devuelve np.ndarray, o None si se canceló.
    Lanza RuntimeError con un mensaje claro si FFmpeg no puede leer el audio.
    """
    debe_parar = debe_parar or (lambda: False)
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "0",
           "-i", ruta, *(["-map", f"0:a:{int(pista)}"] if pista is not None else []),
           "-vn", "-sn", "-dn",
           "-ac", "1", "-ar", str(WHISPER_SR),
           "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, startupinfo=get_startup_info(),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if al_proceso:
        al_proceso(proc)
    errores = []

    def _drenar_stderr():
        # Leer stderr en paralelo evita que el pipe se llene y congele a FFmpeg
        try:
            for linea in iter(proc.stderr.readline, b""):
                texto = linea.decode("utf-8", "ignore").strip()
                if texto:
                    errores.append(texto)
                    del errores[:-20]
        except Exception:
            pass

    hilo_err = threading.Thread(target=_drenar_stderr, daemon=True)
    hilo_err.start()

    datos = bytearray()
    try:
        while True:
            bloque = proc.stdout.read(1 << 20)     # 1 MiB ≈ 16 s de audio
            if not bloque:
                break
            datos += bloque
            if debe_parar():
                try:
                    proc.kill()
                except Exception:
                    pass
                break
        proc.wait()
    finally:
        if al_proceso:
            al_proceso(None)
        try:
            proc.stdout.close()
        except Exception:
            pass
    hilo_err.join(timeout=2)

    if debe_parar():
        return None
    if proc.returncode != 0:
        detalle = errores[-1] if errores else f"código {proc.returncode}"
        todo = " ".join(errores).lower()
        if "does not contain any stream" in todo or "matches no streams" in todo or "no audio" in todo:
            raise RuntimeError("El archivo no tiene pista de audio")
        raise RuntimeError(f"FFmpeg no pudo leer el audio: {detalle[:160]}")

    usable = len(datos) - (len(datos) % 4)
    if usable <= 0:
        raise RuntimeError("El archivo no tiene audio (0 muestras)")
    if usable != len(datos):
        del datos[usable:]
    return np.frombuffer(datos, dtype=np.float32)


def extension_de(formato):
    return next((e for e in (".srt", ".vtt", ".lrc") if e in formato), ".txt")


def tiempo_lrc(segundos):
    """[mm:ss.cc], como lo leen los reproductores de música."""
    centesimas = int(round(max(0.0, segundos) * 100))
    return f"[{centesimas // 6000:02}:{(centesimas // 100) % 60:02}.{centesimas % 100:02}]"


def formato_tiempo(segundos, separador):
    """Para SRT/VTT: HH:MM:SS,mmm."""
    horas = int(segundos // 3600)
    minutos = int((segundos % 3600) // 60)
    secs = int(segundos % 60)
    milis = int((segundos - int(segundos)) * 1000)
    return f"{horas:02}:{minutos:02}:{secs:02}{separador}{milis:03}"


def guardar_segmentos(segmentos, formato, ruta, ajustes=None):
    """Escribe el resultado en el formato elegido (con los renglones cortados por líneas, si se pidió)."""
    segmentos = preparar_segmentos(segmentos, formato, ajustes)
    with open(ruta, "w", encoding="utf-8") as f:
        if ".lrc" in formato:
            for s in segmentos:
                f.write(f"{tiempo_lrc(s.start)}{' '.join(s.text.split())}\n")
        elif ".txt" in formato:
            f.write(" ".join([s.text.strip() for s in segmentos]))
        elif ".srt" in formato:
            for i, s in enumerate(segmentos):
                f.write(f"{i + 1}\n{formato_tiempo(s.start, ',')} --> {formato_tiempo(s.end, ',')}\n{s.text.strip()}\n\n")
        elif ".vtt" in formato:
            f.write("WEBVTT\n\n")
            for s in segmentos:
                f.write(f"{formato_tiempo(s.start, '.')} --> {formato_tiempo(s.end, '.')}\n{s.text.strip()}\n\n")
