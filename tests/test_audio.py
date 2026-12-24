"""Convertidor de audio: mismo resultado que la 3.1 para cada formato."""
import os

import pytest
from conftest import codec_audio, duracion

from deus_machina.servicios import audio
from deus_machina.servicios.lotes import Destino

ORIGEN = "01 audio.wma"
ESPERADO = {"mp3": ("mp3", "mp3"), "wav": ("wav", "pcm_s16le"), "m4a (aac)": ("m4a", "aac"),
            "m4a (alac)": ("m4a", "alac"), "flac": ("flac", "flac"), "ogg": ("ogg", "vorbis"),
            "opus": ("opus", "opus"), "ac3": ("ac3", "ac3"), "aiff": ("aiff", "pcm_s16be")}


@pytest.mark.parametrize("formato", list(ESPERADO))
def test_formatos(copia, ctx, formato):
    origen = copia(ORIGEN)
    ok, msg = audio.convertir(origen, audio.OpcionesAudio(formato), ctx)
    assert ok, msg
    ext, codec = ESPERADO[formato]
    salida = os.path.splitext(origen)[0] + f".{ext}"
    assert os.path.exists(salida)
    assert codec_audio(salida) == codec
    assert abs(duracion(salida) - duracion(origen)) < 1.0


def test_mismo_formato_se_omite(copia, ctx):
    origen = copia("01 audio.mp3")
    ok, msg = audio.convertir(origen, audio.OpcionesAudio("mp3"), ctx)
    assert ok and msg.startswith("OMITIDO")


def test_m4a_nunca_pisa_el_original(copia, ctx):
    origen = copia("audio con acentuación.m4a")
    tam = os.path.getsize(origen)
    ok, msg = audio.convertir(origen, audio.OpcionesAudio("m4a (alac)"), ctx)
    assert ok, msg
    assert os.path.getsize(origen) == tam
    assert os.path.exists(os.path.splitext(origen)[0] + " (1).m4a")


def test_subcarpeta_y_salida(copia, ctx):
    origen = copia(ORIGEN)
    vistas = []
    ctx.al_salida = vistas.append
    ok, msg = audio.convertir(origen, audio.OpcionesAudio("mp3", destino=Destino("sub", "AUDIO_CONV")), ctx)
    assert ok, msg
    carpeta = os.path.join(os.path.dirname(origen), "AUDIO_CONV")
    assert os.path.exists(os.path.join(carpeta, "01 audio.mp3"))
    assert vistas == [carpeta]


def test_archivo_que_no_existe(ctx):
    ok, msg = audio.convertir(r"C:\no\existe.mp3", audio.OpcionesAudio("wav"), ctx)
    assert not ok and "NO ENCONTRADO" in msg


def test_ligero_es_mono(copia, ctx):
    origen = copia(ORIGEN)
    ok, _ = audio.convertir(origen, audio.OpcionesAudio("mp3", audio.CALIDADES[3]), ctx)
    assert ok
    from conftest import ffprobe
    assert ffprobe(os.path.splitext(origen)[0] + ".mp3", "-select_streams", "a:0",
                   "-show_entries", "stream=channels") == "1"


def test_aviso_de_calidad():
    assert audio.aviso_calidad("mp3", audio.CALIDADES[0]) == ("", None)
    assert audio.aviso_calidad("wav", audio.CALIDADES[0])[1] == "info"
    assert audio.aviso_calidad("m4a (alac)", audio.CALIDADES[2])[1] == "aviso"
