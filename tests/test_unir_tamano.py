"""
Unir videos distintos: el tamaño y la orientación son los del más grande, los cuadros por segundo los del más fluido,
y si se pide una resolución que ninguno tiene se pregunta antes de ampliar. Y los clips ya recortados sin recodificar,
que traen cuadros escondidos al principio: no deben volver a salir ni al unir ni al pasar a MKV.
"""
import os
import subprocess

import pytest

from deus_machina.nucleo.ffmpeg import inicio_oculto
from deus_machina.servicios import audio, video
from deus_machina.servicios.audio import OpcionesAudio
from deus_machina.servicios.video import OpcionesVideo

from conftest import duracion, ffprobe

H264 = ("-c:v", "libx264", "-preset", "ultrafast")
GRANDE = ("-c:v", "libx264", "-preset", "ultrafast", "-crf", "40")
UNIR = dict(formato="mp4 (H.264)")


def _medidas(ruta):
    return ffprobe(ruta, "-select_streams", "v:0", "-show_entries", "stream=width,height").split()


def _fps(ruta):
    a, b = ffprobe(ruta, "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate").split("/")
    return round(int(a) / int(b), 1)


def _salida(a):
    return os.path.join(os.path.dirname(a), "a_unido.mp4")


def _ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-nostdin", *args], check=True)


@pytest.fixture
def recortado(fabrica, tmp_path):
    """Un clip cortado sin recodificar a media separación de cuadros clave: esconde medio segundo."""
    largo = fabrica.video("largo.mp4", dur=5, tam="320x240", codec=(*H264, "-g", "60", "-keyint_min", "60", "-sc_threshold", "0"))
    clip = str(tmp_path / "clip.mp4")
    _ff("-ss", "1.5", "-i", largo, "-t", "2", "-c", "copy", clip)
    assert inicio_oculto(clip) > 0.3
    return clip


def test_manda_el_mas_grande_aunque_no_sea_el_primero(fabrica, ctx):
    a = fabrica.video("a.mp4", dur=1, tam="320x180", codec=H264)
    b = fabrica.video("b.mp4", dur=1, tam="640x360", fps=50, codec=H264)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", **UNIR), ctx)
    assert ok and "640x360" in msg, msg
    assert _medidas(_salida(a)) == ["640", "360"] and _fps(_salida(a)) == 50.0
    assert "1 recodificado y 1 sin recodificar" in msg          # el grande ya estaba como debía: no se toca


def test_la_orientacion_es_la_del_mas_grande(fabrica, ctx):
    a = fabrica.video("a.mp4", dur=1, tam="180x320", codec=H264)
    b = fabrica.video("b.mp4", dur=1, tam="640x360", codec=H264)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", unir_recodificar_todo=True, **UNIR), ctx)
    assert ok, msg
    assert _medidas(_salida(a)) == ["640", "360"]


@pytest.mark.parametrize("contesta", [True, False])
def test_si_ninguno_llega_se_pregunta_y_se_amplia(fabrica, ctx, contesta):
    a, b = fabrica.video("a.mp4", dur=1, tam="320x240"), fabrica.video("b.mp4", dur=1, tam="640x360")
    preguntas = []
    op = OpcionesVideo("convert", resolucion="720p (HD)", confirmar_ampliar=lambda t: preguntas.append(t) or contesta, **UNIR)
    ok, msg = video.unir([a, b], op, ctx)
    assert len(preguntas) == 1 and "720p" in preguntas[0] and "640×360" in preguntas[0] and "1280×720" in preguntas[0]
    assert ok is contesta
    if contesta:
        assert _medidas(_salida(a)) == ["1280", "720"] and "ampliado a 1280x720" in msg
    else:
        assert msg == "CANCELADO" and not os.path.exists(_salida(a))


def test_si_alguno_llega_no_se_pregunta(fabrica, ctx):
    a, b = fabrica.video("a.mp4", dur=1, tam="320x240"), fabrica.video("b.mp4", dur=1, tam="1280x720", codec=GRANDE)
    op = OpcionesVideo("convert", resolucion="480p (SD)", confirmar_ampliar=lambda t: pytest.fail(t), **UNIR)
    ok, msg = video.unir([a, b], op, ctx)
    assert ok, msg
    assert _medidas(_salida(a)) == ["854", "480"]


def test_reducir_tamano_tambien_usa_el_mas_grande(fabrica, ctx):
    a, b = fabrica.video("a.mp4", dur=1, tam="320x240"), fabrica.video("b.mp4", dur=1, tam="640x360")
    assert video.unir([a, b], OpcionesVideo("compress"), ctx)[0]
    assert _medidas(_salida(a)) == ["640", "360"]


def test_girar_y_unir_dice_las_medidas_que_salen(fabrica, ctx):
    a, b = fabrica.video("a.mp4", dur=1, tam="640x360"), fabrica.video("b.mp4", dur=1, tam="640x360")
    ok, msg = video.unir([a, b], OpcionesVideo("convert", girar=video.GIROS[1], **UNIR), ctx)
    assert ok and "360x640" in msg, msg
    assert _medidas(_salida(a)) == ["360", "640"]


def test_un_clip_recortado_no_alarga_la_union(fabrica, ctx, recortado):
    a = fabrica.video("a.mp4", dur=2, tam="320x240", codec=H264)
    for orden in ([a, recortado], [recortado, recortado]):
        ok, msg = video.unir(orden, OpcionesVideo("convert", **UNIR), ctx)
        assert ok, msg
        assert "copia directa" not in msg
        nombre = os.path.splitext(os.path.basename(orden[0]))[0]
        assert abs(duracion(os.path.join(os.path.dirname(orden[0]), f"{nombre}_unido.mp4")) - 4.0) < 0.12


def test_un_clip_recortado_no_se_alarga_en_mkv(ctx, recortado):
    ok, msg = video.convertir(recortado, OpcionesVideo("convert", formato="mkv (AV1)"), ctx)
    assert ok, msg
    salida = os.path.join(os.path.dirname(recortado), "clip_conv.mkv")
    assert abs(duracion(salida) - 2.0) < 0.1


# --- audio -------------------------------------------------------------------------------------------------
@pytest.fixture
def envolvente(tmp_path):
    """5.1 con el orden de los AC3 y DTS ("5.1 (side)"), que OPUS no conoce."""
    ruta = str(tmp_path / "seis.ac3")
    _ff("-f", "lavfi", "-i", "sine=d=6", "-af", "aformat=channel_layouts=5.1(side)", "-c:a", "ac3", "-b:a", "384k", ruta)
    return ruta


@pytest.mark.parametrize("formato,canales", [("wma", "2"), ("opus", "6"), ("ogg", "6"), ("flac", "6")])
def test_audio_5_1_a_todos(ctx, envolvente, formato, canales):
    for op in (OpcionesAudio(formato), OpcionesAudio(formato, normalizar=True)):
        ok, msg = audio.convertir(envolvente, op, ctx)
        assert ok, msg
    salida = os.path.join(os.path.dirname(envolvente), f"seis.{formato}")
    assert ffprobe(salida, "-show_entries", "stream=channels").strip() == canales


def test_extraer_5_1_y_recorte_exacto_al_copiar(ctx, envolvente, tmp_path, fabrica):
    mudo = fabrica.video("mudo.mp4", dur=6, audio=False, codec=(*H264, "-g", "300"))
    pelicula = str(tmp_path / "peli.mkv")
    _ff("-i", mudo, "-i", envolvente, "-map", "0:v", "-map", "1:a", "-c", "copy", pelicula)
    for formato in ("wma", "opus"):
        ok, msg = video.convertir(pelicula, OpcionesVideo("extract", formato_audio=formato), ctx)
        assert ok, msg
    ok, msg = video.convertir(pelicula, OpcionesVideo("extract", formato_audio="ac3", desde=2.0, hasta=5.0), ctx)
    assert ok and "copia directa" in msg, msg
    assert abs(duracion(str(tmp_path / "peli.ac3")) - 3.0) < 0.1


def test_portada_a_ogg_y_opus(ctx, tmp_path):
    mutagen = pytest.importorskip("mutagen")
    origen = str(tmp_path / "con.mp3")
    _ff("-f", "lavfi", "-i", "sine=d=2", "-f", "lavfi", "-i", "color=red:s=200x200:d=1", "-map", "0:a", "-map", "1:v",
        "-frames:v", "1", "-c:v", "mjpeg", "-disposition:v:0", "attached_pic", "-id3v2_version", "3", origen)
    for formato in ("ogg", "opus"):
        ok, msg = audio.convertir(origen, OpcionesAudio(formato), ctx)
        assert ok, msg
        assert mutagen.File(str(tmp_path / f"con.{formato}")).get("metadata_block_picture")


def test_frecuencias_que_el_formato_no_admite_se_avisan(ctx, tmp_path):
    assert audio.aviso_frecuencia("opus", "16000 Hz") and audio.aviso_frecuencia("ac3", "22050 Hz")
    assert not audio.aviso_frecuencia("mp3", "16000 Hz") and not audio.aviso_frecuencia("opus", "48000 Hz")
    assert not audio.aviso_frecuencia("opus", "Original")
    origen = str(tmp_path / "a.wav")
    _ff("-f", "lavfi", "-i", "sine=d=1", origen)
    ok, msg = audio.convertir(origen, OpcionesAudio("opus", frecuencia="16000 Hz"), ctx)
    assert ok and "48000" in msg and "16000" not in msg


def test_recortar_un_m4a_ya_recortado(ctx, tmp_path):
    largo, corto = str(tmp_path / "largo.m4a"), str(tmp_path / "corto.m4a")
    _ff("-f", "lavfi", "-i", "sine=d=10", "-c:a", "aac", largo)
    # Un recorte que esconde un segundo, como los que deja cortar un video por su cuadro clave
    video_largo = str(tmp_path / "v.mp4")
    _ff("-f", "lavfi", "-i", "color=c=blue:s=64x64:d=10", "-i", largo, "-c:v", "libx264", "-g", "300", "-c:a", "copy", video_largo)
    clip = str(tmp_path / "v_clip.mp4")
    _ff("-ss", "1.5", "-i", video_largo, "-t", "6", "-c", "copy", clip)
    _ff("-i", clip, "-vn", "-c", "copy", corto)
    if inicio_oculto(corto, "a:0") < 0.5:
        pytest.skip("este FFmpeg ya no deja audio escondido")
    ok, msg = audio.convertir(corto, OpcionesAudio("wav", desde=2.0, hasta=5.0), ctx)
    assert ok, msg
    assert abs(duracion(str(tmp_path / "corto_recorte.wav")) - 3.0) < 0.05
