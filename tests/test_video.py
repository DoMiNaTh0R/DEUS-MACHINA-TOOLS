"""Video: mismas salidas que la 3.1 (formato, códec y nombre). En CPU, para no depender de la GPU."""
import os

import pytest
from conftest import codec_audio, codec_video, duracion

from deus_machina.servicios import video
from deus_machina.servicios.lotes import Destino

ORIGEN = "video de prueba.mp4"


def test_convertir_mismo_codec_copia(copia, ctx):
    """Mismo códec y sin reescalar: copia idéntica en segundos, no recodifica."""
    origen = copia(ORIGEN)
    op = video.OpcionesVideo("convert", formato="mp4 (H.264)", gpu=False)
    ok, msg = video.convertir(origen, op, ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + "_conv.mp4"
    assert os.path.exists(salida)
    assert codec_video(salida) == "h264"
    assert abs(duracion(salida) - duracion(origen)) < 1.0


@pytest.mark.parametrize("formato,ext,codec", [("avi", "avi", "mpeg4"), ("wmv", "wmv", "wmv2")])
def test_convertir_otros_formatos(copia, ctx, formato, ext, codec):
    origen = copia(ORIGEN)
    ok, msg = video.convertir(origen, video.OpcionesVideo("convert", formato=formato, gpu=False), ctx)
    assert ok, msg
    assert codec_video(os.path.splitext(origen)[0] + f"_conv.{ext}") == codec


def test_extraer_audio(copia, ctx):
    origen = copia(ORIGEN)
    ok, msg = video.convertir(origen, video.OpcionesVideo("extract", formato_audio="flac"), ctx)
    assert ok, msg
    assert codec_audio(os.path.splitext(origen)[0] + ".flac") == "flac"


def test_subcarpeta(copia, ctx):
    origen = copia(ORIGEN)
    op = video.OpcionesVideo("extract", formato_audio="mp3", destino=Destino("sub", "VIDEO_AUDIO"))
    ok, msg = video.convertir(origen, op, ctx)
    assert ok, msg
    assert os.path.exists(os.path.join(os.path.dirname(origen), "VIDEO_AUDIO", os.path.splitext(ORIGEN)[0] + ".mp3"))


def test_no_existe(ctx):
    ok, msg = video.convertir(r"C:\no\existe.mp4", video.OpcionesVideo(), ctx)
    assert not ok and "NO ENCONTRADO" in msg


def test_mapas_y_subs():
    info = {"subs": ["subrip"], "acodec": "aac", "audios": [{"codec": "aac", "abr": 128000}]}
    assert video._vid_mapas(info, [0], "mkv", None) == ["-map", "0:V:0?", "-map", "0:a:0", "-map", "0:s:0"]
    assert video._vid_subs_compatibles([{"codec": "subrip"}, {"codec": "hdmv_pgs_subtitle"}], "mp4") == [0]
    assert video._vid_subs_compatibles([{"codec": "subrip"}, {"codec": "hdmv_pgs_subtitle"}], "mkv") == [0, 1]
    assert video._vid_subs_compatibles([{"codec": "subrip"}], "avi") == []
    assert video._vid_audio_args("mp4", info, "convert") == ["-c:a", "copy"]
    assert video._vid_audio_args("mp4", info, "compress", keep_audio=False) == ["-an"]
    assert video._vid_pix("h264_nvenc", True) == "yuv420p"
    assert video._vid_pix("hevc_nvenc", True) == "p010le"
