"""
Unir videos recodificando SOLO los distintos: dos H.265 y un H.264 con salida H.265 → se recodifica el H.264 y
los otros dos se pegan tal cual. Se revisan cuadros, duración, sincronía del audio y que se vea sin errores.
"""
import os
import subprocess

import pytest

from deus_machina.servicios import video
from deus_machina.servicios.video import OpcionesVideo

from conftest import codec_video, duracion, ffprobe

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

H265 = ("-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error")
H264 = ("-c:v", "libx264", "-preset", "ultrafast")


def _cuadros(ruta):
    return int(ffprobe(ruta, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets") or 0)


def _dur(ruta, flujo):
    return float(ffprobe(ruta, "-select_streams", flujo, "-show_entries", "stream=duration") or 0)


def _sin_errores(ruta):
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", ruta, "-f", "null", "-"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.returncode == 0 and not r.stderr.strip()


@pytest.fixture
def espia(monkeypatch):
    """Los comandos de FFmpeg que corrió la unión."""
    vistos = []
    original = video._vid_ejecutar

    def _ejecutar(ctx, cmd, *a, **k):
        vistos.append(cmd)
        return original(ctx, cmd, *a, **k)

    monkeypatch.setattr(video, "_vid_ejecutar", _ejecutar)
    return vistos


def _recodificados(vistos):
    """Qué archivos pasaron por un codificador (los que se igualaron o la recodificación completa)."""
    salida = []
    for cmd in vistos:
        if "-c:v" in cmd and cmd[cmd.index("-c:v") + 1] != "copy":
            salida += [os.path.basename(cmd[i + 1]) for i, x in enumerate(cmd) if x == "-i"]
    return salida


def test_dos_h265_y_un_h264_solo_recodifica_el_h264(fabrica, ctx, espia):
    a = fabrica.video("a.mp4", dur=2, codec=H265)
    b = fabrica.video("b.mp4", dur=3, codec=H264)
    c = fabrica.video("c.mp4", dur=1.5, codec=H265)
    ok, msg = video.unir([a, b, c], OpcionesVideo("convert", formato="mp4 (H.265)"), ctx)
    assert ok, msg
    assert "1 recodificado y 2 sin recodificar" in msg
    assert _recodificados(espia) == ["b.mp4"]
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert codec_video(salida) == "hevc"
    assert _cuadros(salida) == (2 + 3 + 1.5) * 30
    assert abs(_dur(salida, "v:0") - 6.5) < 0.05
    assert abs(_dur(salida, "a:0") - _dur(salida, "v:0")) < 0.05       # el audio no se desfasa
    assert _sin_errores(salida)


def test_el_distinto_se_iguala_en_tamano_y_cuadros_y_lleva_silencio(fabrica, ctx, espia):
    a = fabrica.video("a.mp4", dur=2, tam="320x240", codec=H264)
    b = fabrica.video("b.mp4", dur=2, tam="256x144", fps=25, audio=False, codec=H265)
    c = fabrica.video("c.mp4", dur=1, tam="320x240", codec=H264)
    ok, msg = video.unir([a, b, c], OpcionesVideo("convert", formato="mp4 (H.264)"), ctx)
    assert ok, msg
    assert "1 recodificado y 2 sin recodificar" in msg and "320x240" in msg
    assert _recodificados(espia) == ["b.mp4"]
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert ffprobe(salida, "-select_streams", "v:0", "-show_entries", "stream=width,height").split() == ["320", "240"]
    assert _cuadros(salida) == 5 * 30
    assert abs(_dur(salida, "a:0") - _dur(salida, "v:0")) < 0.05
    assert _sin_errores(salida)


def test_si_el_primero_es_el_distinto_manda_el_que_ya_tiene_el_formato(fabrica, ctx, espia):
    a = fabrica.video("a.mp4", dur=1, codec=H264)
    b = fabrica.video("b.mp4", dur=2, codec=H265)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", formato="mp4 (H.265)"), ctx)
    assert ok and "1 recodificado y 1 sin recodificar" in msg, msg
    assert _recodificados(espia) == ["a.mp4"]
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert _cuadros(salida) == 90 and _sin_errores(salida)


def test_con_la_casilla_se_recodifica_todo(fabrica, ctx, espia):
    a = fabrica.video("a.mp4", dur=1, codec=H265)
    b = fabrica.video("b.mp4", dur=1, codec=H264)
    op = OpcionesVideo("convert", formato="mp4 (H.265)", unir_recodificar_todo=True)
    ok, msg = video.unir([a, b], op, ctx)
    assert ok, msg
    assert "sin recodificar" not in msg and "copia directa" not in msg
    assert sorted(_recodificados(espia)) == ["a.mp4", "b.mp4"]       # los dos, en una sola pasada


def test_con_la_casilla_tambien_se_recodifican_los_iguales(fabrica, ctx, espia):
    a, b = fabrica.video("a.mp4", dur=1), fabrica.video("b.mp4", dur=1)
    ok, msg = video.unir([a, b], OpcionesVideo("convert", formato="mp4 (H.264)", unir_recodificar_todo=True), ctx)
    assert ok and "copia directa" not in msg, msg


def test_si_la_revision_falla_se_recodifica_todo(fabrica, ctx, espia, monkeypatch):
    a = fabrica.video("a.mp4", dur=1, codec=H265)
    b = fabrica.video("b.mp4", dur=1, codec=H264)
    monkeypatch.setattr(video, "_vid_unir_revisar", lambda *_a: "prueba: no cuadra")
    ok, msg = video.unir([a, b], OpcionesVideo("convert", formato="mp4 (H.265)"), ctx)
    assert ok and "sin recodificar" not in msg, msg
    salida = os.path.join(os.path.dirname(a), "a_unido.mp4")
    assert abs(duracion(salida) - 2.0) < 0.3 and _sin_errores(salida)


def test_reducir_tamano_no_pega_sin_recodificar(fabrica, ctx, espia):
    a = fabrica.video("a.mp4", dur=1, codec=H265)
    b = fabrica.video("b.mp4", dur=1, codec=H264)
    ok, msg = video.unir([a, b], OpcionesVideo("compress"), ctx)
    assert ok and "sin recodificar" not in msg, msg


# --- la página ------------------------------------------------------------------------------------
def test_unir_esta_a_la_vista_y_recodificar_todo_en_avanzadas(qtbot, qapp):
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import video as m
    from deus_machina.ui.tema import motor
    puente.instalar()
    motor.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    for sub in ("convert", "compress"):
        a = p._avanzadas[sub]
        assert not a.plegable.isAncestorOf(a.unir)                 # fuera de las avanzadas
        assert a.plegable.isAncestorOf(a.recodificar_todo)         # «recodificar todo», dentro
        assert not a.recodificar_todo.isEnabled()
    assert p._avanzadas["extract"].unir is None
    a = p._avanzadas["convert"]
    a.unir.setChecked(True)
    assert a.recodificar_todo.isEnabled() and "activas" not in a.plegable.boton.text()
    a.recodificar_todo.setChecked(True)
    assert "1 activa" in a.plegable.boton.text()
    assert p.opciones("convert").unir_recodificar_todo is True
    a.bloquear(True)
    assert not a.unir.isEnabled()
    a.bloquear(False)
    assert a.unir.isEnabled()
