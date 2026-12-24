"""
Pruebas de la lógica, sin interfaz. Los archivos de muestra están en 'z Pruebas 2' (no se
suben al repositorio): sin esa carpeta, las pruebas que los usan se saltan solas. Aquí se
piden por un nombre genérico; 'muestras.json', en esa misma carpeta, dice cuál es cada uno.
Toda salida va a una carpeta temporal y los datos de la app quedan aislados.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
MUESTRAS = os.path.join(RAIZ, "z Pruebas 2")


def _nombres_de_muestras():
    try:
        with open(os.path.join(MUESTRAS, "muestras.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


NOMBRES = _nombres_de_muestras()


@pytest.fixture(scope="session", autouse=True)
def _entorno(tmp_path_factory):
    """Datos aislados y FFmpeg local en el PATH, como al arrancar la app."""
    base = tmp_path_factory.mktemp("datos")
    os.environ["LOCALAPPDATA"] = str(base)
    from deus_machina.nucleo.ffmpeg import configurar_ffmpeg_local
    configurar_ffmpeg_local()


@pytest.fixture
def muestra():
    def _m(nombre):
        ruta = os.path.join(MUESTRAS, NOMBRES.get(nombre, nombre))
        if not os.path.exists(ruta):
            pytest.skip(f"Falta la muestra {nombre}")
        return ruta
    return _m


@pytest.fixture
def copia(muestra, tmp_path):
    """Copia de una muestra en una carpeta temporal: el original no se toca nunca."""
    def _c(nombre):
        destino = tmp_path / nombre
        shutil.copy2(muestra(nombre), destino)
        return str(destino)
    return _c


@pytest.fixture
def ctx():
    from deus_machina.nucleo.trabajos import LoteTrabajo
    from deus_machina.servicios.lotes import Contexto
    return Contexto(lote=LoteTrabajo("prueba"))


@pytest.fixture
def fabrica(tmp_path):
    """
    Videos y audios de prueba hechos al momento con FFmpeg (barras de colores y un tono): las pruebas
    que los usan no dependen de las muestras. Sin FFmpeg, esas pruebas se saltan.
    """
    if not shutil.which("ffmpeg"):
        pytest.skip("Falta FFmpeg")

    def _correr(args, salida):
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", *args, str(salida)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        assert r.returncode == 0, r.stderr[-400:]
        return str(salida)

    class Fabrica:
        carpeta = tmp_path

        @staticmethod
        def video(nombre="video.mp4", dur=4, tam="320x240", fps=30, audio=True, codec=("-c:v", "libx264", "-preset", "ultrafast"),
                  extra=()):
            entradas = ["-f", "lavfi", "-i", f"testsrc2=size={tam}:rate={fps}:duration={dur}"]
            if audio:
                entradas += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={dur}"]
            # Un cuadro clave por segundo: los cortes sin recodificar caen cerca de donde se piden
            return _correr([*entradas, *codec, "-pix_fmt", "yuv420p", "-g", str(fps),
                            *(("-c:a", "aac", "-b:a", "96k", "-ac", "2") if audio else ()), *extra], tmp_path / nombre)

        @staticmethod
        def audio(nombre="audio.mp3", dur=6, tono=440, extra=(), filtro=None):
            fuente = filtro or f"sine=frequency={tono}:sample_rate=44100:duration={dur}"
            return _correr(["-f", "lavfi", "-i", fuente, *extra], tmp_path / nombre)

    return Fabrica


def ffprobe(ruta, *campos):
    r = subprocess.run(["ffprobe", "-v", "error", *campos, "-of", "default=nw=1:nk=1", ruta],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip()


def duracion(ruta):
    return float(ffprobe(ruta, "-show_entries", "format=duration") or 0)


def codec_audio(ruta):
    return ffprobe(ruta, "-select_streams", "a:0", "-show_entries", "stream=codec_name")


def codec_video(ruta):
    return ffprobe(ruta, "-select_streams", "v:0", "-show_entries", "stream=codec_name")
