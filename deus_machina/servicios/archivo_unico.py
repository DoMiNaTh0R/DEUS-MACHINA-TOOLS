# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
"Unir todo en un solo archivo": los resultados de un lote van a UN archivo, uno tras otro.
Cada resultado se escribe en cuanto termina, así un corte o un error no pierde lo ya hecho.
En .srt y .vtt los tiempos continúan de un archivo al siguiente, como si los audios sonaran
seguidos; el .vtt marca dónde empieza cada uno con una nota.
"""
import os
import threading
import time

from deus_machina.nucleo.archivos import _ruta_unica

SEPARADOR = "=" * 60


def _tiempo(segundos, separador):
    milis_total = int(round(max(0.0, segundos) * 1000))
    horas, resto = divmod(milis_total, 3_600_000)
    minutos, resto = divmod(resto, 60_000)
    secs, milis = divmod(resto, 1000)
    return f"{horas:02}:{minutos:02}:{secs:02}{separador}{milis:03}"


def _tiempo_lrc(segundos):
    centesimas = int(round(max(0.0, segundos) * 100))
    return f"[{centesimas // 6000:02}:{(centesimas // 100) % 60:02}.{centesimas % 100:02}]"


class ArchivoUnico:
    """
    nombre_base: cómo se llama el archivo (sin extensión); se le agrega la fecha.
    extension: ".txt", ".srt" o ".vtt". cabecera: líneas al principio de un .txt (opcional).
    La carpeta es la del primer resultado que llega; el archivo se crea solo si llega alguno.
    """

    def __init__(self, nombre_base, extension=".txt", cabecera=None):
        self.nombre_base = nombre_base
        self.extension = extension if extension in (".txt", ".srt", ".vtt", ".lrc", ".md") else ".txt"
        self.cabecera = list(cabecera or [])
        self.ruta = None
        self.partes = 0
        self._cue = 0
        self._desfase = 0.0
        self._lock = threading.Lock()

    def _abrir(self, carpeta):
        """Crea el archivo la primera vez. Nunca pisa uno que ya exista."""
        if self.ruta is None:
            os.makedirs(carpeta, exist_ok=True)
            fecha = time.strftime("%Y-%m-%d %H.%M")
            self.ruta = _ruta_unica(os.path.join(carpeta, f"{self.nombre_base} {fecha}{self.extension}"))
            with open(self.ruta, "w", encoding="utf-8") as f:
                if self.extension == ".vtt":
                    f.write("WEBVTT\n\n")
                elif self.cabecera:
                    f.write("\n".join(self.cabecera) + "\n\n")
        return self.ruta

    def agregar_texto(self, carpeta, titulo, texto):
        """Un bloque de texto con su título. Devuelve la ruta del archivo único."""
        with self._lock:
            ruta = self._abrir(carpeta)
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(f"{SEPARADOR}\n{titulo}\n{SEPARADOR}\n{(texto or '').strip()}\n\n")
            self.partes += 1
            return ruta

    def agregar_segmentos(self, carpeta, titulo, segmentos, duracion=None):
        """
        Lo que transcribió Whisper (objetos con .start, .end y .text) en el formato del archivo.
        duracion: lo que dura el audio; si no se sabe, el final del último segmento.
        """
        segmentos = list(segmentos)
        if self.extension == ".txt":
            return self.agregar_texto(carpeta, titulo, " ".join(s.text.strip() for s in segmentos))
        with self._lock:
            ruta = self._abrir(carpeta)
            desfase = self._desfase
            separador = "," if self.extension == ".srt" else "."
            partes = []
            if self.extension == ".vtt":
                partes.append(f"NOTE {titulo.replace('-->', '→')}\n\n")
            if self.extension == ".lrc":
                # Letra con tiempos: una línea por renglón; el título marca dónde empieza cada audio
                partes.append(f"{_tiempo_lrc(desfase)}♪ {titulo}\n")
                partes += [f"{_tiempo_lrc(s.start + desfase)}{' '.join(s.text.split())}\n" for s in segmentos]
            for s in (segmentos if self.extension != ".lrc" else ()):
                ini, fin = _tiempo(s.start + desfase, separador), _tiempo(s.end + desfase, separador)
                if self.extension == ".srt":
                    self._cue += 1
                    partes.append(f"{self._cue}\n{ini} --> {fin}\n{s.text.strip()}\n\n")
                else:
                    partes.append(f"{ini} --> {fin}\n{s.text.strip()}\n\n")
            with open(ruta, "a", encoding="utf-8") as f:
                f.write("".join(partes))
            fin_audio = duracion if duracion else (segmentos[-1].end if segmentos else 0.0)
            self._desfase = desfase + max(0.0, float(fin_audio or 0.0))
            self.partes += 1
            return ruta
