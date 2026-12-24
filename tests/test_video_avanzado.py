"""
Opciones avanzadas de Video: recortar, girar, cuadros por segundo, subtítulos de un archivo aparte,
WebM, GIF / WebP animado y unir. Con videos hechos al momento y en CPU: no dependen de las muestras ni de la GPU.
"""
import os
import subprocess

import pytest
from conftest import codec_audio, codec_video, duracion, ffprobe
from PIL import Image, ImageChops, ImageStat

from deus_machina.nucleo import tiempo
from deus_machina.servicios import video
from deus_machina.servicios.video import FPS_OPCIONES, GIROS, SUBS_MODOS, OpcionesVideo

SRT = "1\n00:00:02,000 --> 00:00:03,000\nSEÑAL DE PRUEBA\n"


def _medidas(ruta):
    return ffprobe(ruta, "-select_streams", "v:0", "-show_entries", "stream=width,height").split()


def _cuadro(ruta, segundo, destino):
    """Un cuadro del video como imagen, para ver si lleva subtítulos."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(segundo), "-i", ruta, "-frames:v", "1", str(destino)], check=True)
    with Image.open(destino) as im:
        return im.convert("L")


def _diferencia_abajo(a, b):
    """Cuánto cambian dos cuadros en su tercio inferior, donde van los subtítulos."""
    caja = (0, a.height * 2 // 3, a.width, a.height)
    return ImageStat.Stat(ImageChops.difference(a.crop(caja), b.crop(caja))).mean[0]


# --- tiempos ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("texto,esperado", [("1:20", 80), ("1:02:03", 3723), ("90", 90), ("1,5", 1.5), ("0:05.5", 5.5),
                                            ("90:00", 5400), ("", None), ("   ", None)])
def test_leer_tiempo(texto, esperado):
    assert tiempo.leer_tiempo(texto) == esperado


@pytest.mark.parametrize("texto", ["abc", "1:80", "1:2:3:4", "-5", "1:"])
def test_leer_tiempo_mal_escrito(texto):
    with pytest.raises(ValueError):
        tiempo.leer_tiempo(texto)


def test_tramos():
    assert tiempo.leer_tramo("", "") == (None, None)
    assert tiempo.leer_tramo("0:00", "1:00") == (None, 60)       # desde 0 es desde el principio
    with pytest.raises(ValueError):
        tiempo.leer_tramo("2:00", "1:00")
    assert tiempo.ajustar_tramo(10, 500, 100) == (10, None, 90)   # un final más allá del final se ignora
    assert tiempo.ajustar_tramo(None, None, 100) == (None, None, 100)
    with pytest.raises(ValueError):
        tiempo.ajustar_tramo(150, None, 100)
    assert tiempo.formato_tiempo(80) == "1:20" and tiempo.formato_tiempo(3723) == "1:02:03"


# --- recortar --------------------------------------------------------------------------------------------
def test_recorte_sin_recodificar(fabrica, ctx):
    origen = fabrica.video(dur=5)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", desde=1, hasta=3), ctx)
    assert ok, msg
    assert "copia directa" in msg and "recorte 0:01 – 0:03" in msg
    salida = os.path.splitext(origen)[0] + "_conv.mp4"
    assert codec_video(salida) == "h264"
    assert 1.8 <= duracion(salida) <= 3.2        # el corte cae en el cuadro clave anterior


def test_recorte_exacto_recodifica(fabrica, ctx):
    origen = fabrica.video(dur=5)
    op = OpcionesVideo("convert", formato="mp4 (H.264)", desde=1.5, hasta=3.5, corte_exacto=True)
    ok, msg = video.convertir(origen, op, ctx)
    assert ok, msg
    assert "copia directa" not in msg
    assert abs(duracion(os.path.splitext(origen)[0] + "_conv.mp4") - 2.0) < 0.2


def test_recorte_solo_el_final(fabrica, ctx):
    origen = fabrica.video(dur=5)
    ok, msg = video.convertir(origen, OpcionesVideo("compress", hasta=2), ctx)
    assert ok, msg
    assert abs(duracion(os.path.splitext(origen)[0] + "_mini.mp4") - 2.0) < 0.2


def test_recorte_mas_alla_del_final_se_omite(fabrica, ctx):
    origen = fabrica.video(dur=3)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", desde=60), ctx)
    assert not ok and msg.startswith("⏭")
    assert not os.path.exists(os.path.splitext(origen)[0] + "_conv.mp4")


def test_extraer_audio_de_un_tramo(fabrica, ctx):
    origen = fabrica.video(dur=5)
    ok, msg = video.convertir(origen, OpcionesVideo("extract", formato_audio="mp3", desde=1, hasta=3), ctx)
    assert ok, msg
    assert abs(duracion(os.path.splitext(origen)[0] + ".mp3") - 2.0) < 0.2


# --- girar, voltear y cuadros por segundo ----------------------------------------------------------------
def test_girar_cambia_las_medidas(fabrica, ctx):
    origen = fabrica.video(dur=2, tam="320x240")
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", girar=GIROS[1]), ctx)
    assert ok, msg
    assert "copia directa" not in msg
    assert _medidas(os.path.splitext(origen)[0] + "_conv.mp4") == ["240", "320"]


def test_filtros_en_orden():
    info = {"fps": 30.0}
    op = OpcionesVideo(girar=GIROS[3], voltear=video.VOLTEOS[1], fps="15")
    assert video._vid_filtros(op, info)[0] == ["hflip,vflip", "hflip", "fps=15"]
    filtros, notas = video._vid_filtros(OpcionesVideo(fps="60"), info)
    assert filtros == [] and "no se cambian" in notas[0]         # los cuadros por segundo nunca suben
    assert not OpcionesVideo().con_filtros() and OpcionesVideo(fps="24").con_filtros()


def test_bajar_cuadros_por_segundo(fabrica, ctx):
    origen = fabrica.video(dur=2, fps=30)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", fps="15"), ctx)
    assert ok, msg
    assert ffprobe(os.path.splitext(origen)[0] + "_conv.mp4", "-select_streams", "v:0",
                   "-show_entries", "stream=avg_frame_rate") == "15/1"


def test_sin_opciones_avanzadas_todo_sigue_igual(fabrica, ctx):
    """Con las avanzadas como vienen, el mismo códec sigue siendo una copia directa."""
    origen = fabrica.video(dur=2)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", fps=FPS_OPCIONES[0]), ctx)
    assert ok and msg == "copia directa (sin recodificar)"


# --- subtítulos de un archivo aparte ---------------------------------------------------------------------
def test_buscar_subtitulos(tmp_path):
    v = tmp_path / "Mi video.mp4"
    v.write_bytes(b"")
    assert video.buscar_subtitulos(str(v)) is None
    (tmp_path / "Mi video.es.vtt").write_text("WEBVTT\n", encoding="utf-8")
    assert video.buscar_subtitulos(str(v)).endswith("Mi video.es.vtt")
    (tmp_path / "Mi video.srt").write_text(SRT, encoding="utf-8")
    assert video.buscar_subtitulos(str(v)).endswith("Mi video.srt")      # el del nombre exacto va primero


@pytest.mark.parametrize("codificacion", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_subtitulos_en_cualquier_codificacion(tmp_path, codificacion):
    origen = tmp_path / "raro's.srt"
    origen.write_bytes(SRT.encode(codificacion))
    nombre = video._subs_a_utf8(str(origen), str(tmp_path))
    assert nombre == "subs.srt"
    assert "SEÑAL DE PRUEBA" in (tmp_path / nombre).read_text(encoding="utf-8")


@pytest.mark.parametrize("formato,ext,codec", [("mp4 (H.264)", "mp4", "mov_text"), ("mkv (AV1)", "mkv", "subrip")])
def test_subtitulos_como_pista(fabrica, ctx, formato, ext, codec):
    origen = fabrica.video(dur=4, codec=("-c:v", "libsvtav1", "-preset", "12") if ext == "mkv" else ("-c:v", "libx264"))
    with open(os.path.splitext(origen)[0] + ".srt", "w", encoding="utf-8") as f:
        f.write(SRT)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato=formato, subs_modo=SUBS_MODOS[1]), ctx)
    assert ok, msg
    assert "subtítulos como pista" in msg
    salida = os.path.splitext(origen)[0] + f"_conv.{ext}"
    assert ffprobe(salida, "-select_streams", "s", "-show_entries", "stream=codec_name") == codec
    assert codec_audio(salida) == "aac"            # el audio sigue ahí


def test_sin_archivo_de_subtitulos_se_convierte_igual(fabrica, ctx):
    origen = fabrica.video(dur=2)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", subs_modo=SUBS_MODOS[1]), ctx)
    assert ok and "sin subtítulos" in msg


def test_subtitulos_quemados_y_a_su_hora_con_recorte(fabrica, ctx, tmp_path):
    """
    El letrero va de 2 a 3 s. Recortando desde 1.5 s tiene que verse de 0.5 a 1.5 s del resultado:
    si los subtítulos no siguieran al recorte, saldría medio segundo... o nunca.
    """
    origen = fabrica.video(dur=5, tam="640x360")
    srt = tmp_path / "letrero con 'comillas'.srt"
    srt.write_text(SRT, encoding="utf-8")
    base = OpcionesVideo("convert", formato="mp4 (H.264)", desde=1.5, hasta=4.5, corte_exacto=True)
    ok, msg = video.convertir(origen, base, ctx)
    assert ok, msg
    limpio = os.path.splitext(origen)[0] + "_conv.mp4"
    con = OpcionesVideo("convert", formato="mp4 (H.264)", desde=1.5, hasta=4.5, subs_modo=SUBS_MODOS[2], subs_archivo=str(srt))
    ok, msg = video.convertir(origen, con, ctx)
    assert ok, msg
    assert "subtítulos quemados" in msg
    quemado = os.path.splitext(origen)[0] + "_conv (1).mp4"
    assert ffprobe(quemado, "-select_streams", "s", "-show_entries", "stream=codec_name") == ""
    assert abs(duracion(quemado) - 3.0) < 0.2
    dentro = _diferencia_abajo(_cuadro(limpio, 1.0, tmp_path / "a.png"), _cuadro(quemado, 1.0, tmp_path / "b.png"))
    fuera = _diferencia_abajo(_cuadro(limpio, 2.2, tmp_path / "c.png"), _cuadro(quemado, 2.2, tmp_path / "d.png"))
    assert dentro > 1.0 > fuera, (dentro, fuera)


# --- formatos nuevos -------------------------------------------------------------------------------------
def test_webm(fabrica, ctx):
    origen = fabrica.video(dur=2)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="webm (VP9)"), ctx)
    assert ok, msg
    salida = os.path.splitext(origen)[0] + "_conv.webm"
    assert codec_video(salida) == "vp9" and codec_audio(salida) == "opus"


@pytest.mark.parametrize("formato,ext", [("gif (animado)", "gif"), ("webp (animado)", "webp")])
def test_animacion(fabrica, ctx, formato, ext):
    origen = fabrica.video(dur=3, tam="640x360")
    op = OpcionesVideo("convert", formato=formato, desde=1, hasta=2, anim_fps="10", anim_ancho="320 px")
    ok, msg = video.convertir(origen, op, ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + f".{ext}") as im:
        assert im.is_animated and 8 <= im.n_frames <= 12       # 1 segundo a 10 cuadros
        assert im.width == 320


def test_animacion_no_amplia(fabrica, ctx):
    origen = fabrica.video(dur=1, tam="320x240")
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="gif (animado)", anim_ancho="800 px"), ctx)
    assert ok, msg
    with Image.open(os.path.splitext(origen)[0] + ".gif") as im:
        assert im.width == 320


# --- unir ------------------------------------------------------------------------------------------------
def test_unir_iguales_sin_recodificar(fabrica, ctx):
    a, b = fabrica.video("a.mp4", dur=2), fabrica.video("b's.mp4", dur=3)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", formato="mp4 (H.264)"), ctx)
    assert ok, msg
    assert "copia directa" in msg
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert abs(duracion(salida) - 5.0) < 0.3 and codec_video(salida) == "h264" and codec_audio(salida) == "aac"


def test_unir_distintos_recodifica_al_tamano_del_mas_grande(fabrica, ctx):
    a = fabrica.video("a.mp4", dur=2, tam="320x240")
    b = fabrica.video("b.mp4", dur=2, tam="640x360", fps=25, audio=False)      # otro tamaño y sin sonido
    estados = []
    ctx.al_estado = lambda t, c=None: estados.append(t)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", formato="mp4 (H.264)"), ctx)
    assert ok, msg
    assert "copia directa" not in msg and "640x360" in msg
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert _medidas(salida) == ["640", "360"]
    assert abs(duracion(salida) - 4.0) < 0.3
    assert codec_audio(salida) == "aac"            # el segundo, mudo, lleva silencio: el sonido no se desfasa


def test_unir_pide_dos_videos_y_un_formato_de_video(fabrica, ctx):
    a = fabrica.video("a.mp4", dur=1)
    assert not video.unir([a], OpcionesVideo(), ctx)[0]
    assert not video.unir([a, a], OpcionesVideo("convert", formato="gif (animado)"), ctx)[0]
    assert "no se encontró" in video.unir([a, r"C:\no\existe.mp4"], OpcionesVideo(), ctx)[1].lower()


# --- subtítulos como pista en un recorte: una frase ya empezada en el corte no debe desacomodar a las demás ---
CRUZADO = ("1\n00:00:00,500 --> 00:00:02,500\nYa venía empezada\n\n2\n00:00:03,000 --> 00:00:03,500\n<i>En su lugar</i>\n\n"
           "3\n00:00:04,000 --> 00:00:09,000\nSe pasa del final\n\n4\n00:00:08,000 --> 00:00:09,000\nDespués\n")


@pytest.mark.parametrize("formato", ["mp4 (H.264)", "mkv (AV1)", "webm (VP9)"])
@pytest.mark.parametrize("ext", [".srt", ".ass"])
def test_subtitulos_como_pista_en_un_recorte(fabrica, ctx, tmp_path, formato, ext):
    from deus_machina.servicios.subs_tiempos import subs_segundos
    origen = fabrica.video(dur=10)
    subs = tmp_path / f"aparte{ext}"
    (tmp_path / "base.srt").write_text(CRUZADO, encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp_path / "base.srt"), str(subs)], check=True)
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato=formato, gpu=False, desde=2, hasta=6, subs_modo=SUBS_MODOS[1],
                                                    subs_archivo=str(subs)), ctx)
    assert ok, msg
    salida, = [str(p) for p in tmp_path.iterdir() if p.suffix in (".mp4", ".mkv", ".webm") and p.name != "video.mp4"]
    texto = subprocess.run(["ffmpeg", "-v", "error", "-i", salida, "-map", "0:s:0", "-f", "srt", "-"], capture_output=True, text=True,
                           encoding="utf-8").stdout
    tiempos = [tuple(round(subs_segundos(t), 1) for t in l.split("-->")) for l in texto.splitlines() if "-->" in l]
    assert tiempos == [(0.0, 0.5), (1.0, 1.5), (2.0, 4.0)] and "En su lugar" in texto and "Después" not in texto
    assert abs(duracion(salida) - 4.0) < 0.2                # antes duraba lo que durara la última frase
    assert float(ffprobe(salida, "-show_entries", "format=start_time") or 0) < 0.05


def test_recorte_donde_los_subtitulos_no_dicen_nada(fabrica, ctx, tmp_path):
    origen = fabrica.video(dur=5)
    (tmp_path / "video.srt").write_text(SRT, encoding="utf-8")
    ok, msg = video.convertir(origen, OpcionesVideo("convert", formato="mp4 (H.264)", desde=3.5, hasta=4.5, subs_modo=SUBS_MODOS[1]), ctx)
    assert ok and "no dicen nada en ese tramo" in msg, msg


def test_unir_muchos_videos_que_no_caben_en_un_solo_comando(fabrica, ctx, monkeypatch):
    from deus_machina.nucleo import ffmpeg
    rutas = [fabrica.video(f"v{n}.mp4", dur=1, tam="160x120" if n % 2 else "320x240", audio=n != 2) for n in range(5)]
    monkeypatch.setattr(ffmpeg, "LARGO_COMANDO", 2 * (len(rutas[0]) + 170))
    ok, msg = video.unir(rutas, OpcionesVideo("convert", formato="mp4 (H.264)"), ctx)
    assert ok and "sin recodificar" in msg, msg
    salida = os.path.join(os.path.dirname(rutas[0]), next(n for n in os.listdir(os.path.dirname(rutas[0])) if "unido" in n))
    assert abs(duracion(salida) - 5) < 0.2
    volumen = lambda s: subprocess.run(["ffmpeg", "-v", "info", "-ss", str(s), "-t", "0.4", "-i", salida, "-af", "volumedetect", "-f", "null", "-"],
                                       capture_output=True, text=True).stderr.split("mean_volume: ")[1].split(" ")[0]
    assert float(volumen(1.3)) > -40 and float(volumen(2.3)) < -60 and float(volumen(3.3)) > -40      # el mudo sigue en su lugar
