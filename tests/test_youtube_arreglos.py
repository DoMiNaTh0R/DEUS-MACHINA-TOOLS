"""
YouTube: lo temporal de yt-dlp fuera de la carpeta actual, el nombre del archivo, el arranque en system32 y el
tramo rápido y exacto (solo los pedacitos del tramo, corte con imagen desde el primer cuadro).
"""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import types

import pytest

from deus_machina.nucleo import temporales
from deus_machina.servicios.descargas import bajar_video, subtitulos, tarea, tramo
from deus_machina.servicios.descargas.tarea import EN_CURSO
from deus_machina.servicios.descargas.ytdlp import _yt_opts_robustos
from deus_machina.servicios.subs_tiempos import quitar_cortes

from test_descargas import Sitio, correr

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _donde_prueba_formatos(opts, carpeta_actual, monkeypatch):
    """En qué carpeta deja yt-dlp el archivo con el que prueba un formato (sin red: la descarga se finge)."""
    import yt_dlp
    monkeypatch.chdir(carpeta_actual)
    vistos = []
    with yt_dlp.YoutubeDL(dict(opts, quiet=True)) as ydl:
        ydl.dl = lambda nombre, _f, test=False: vistos.append(nombre) or (True, None)
        list(ydl._check_formats([{"format_id": "x", "url": "https://ejemplo.invalid/v", "protocol": "https"}]))
    return os.path.dirname(os.path.abspath(vistos[0]))


def test_sin_carpeta_temporal_yt_dlp_prueba_en_la_carpeta_actual(tmp_path, monkeypatch):
    """Lo que pasaba: en C:\\Windows\\system32 ese archivo daba "[Errno 13] Permission denied"."""
    actual = tmp_path / "actual"
    actual.mkdir()
    assert os.path.normcase(_donde_prueba_formatos({}, actual, monkeypatch)) == os.path.normcase(str(actual))


def test_con_las_opciones_de_la_app_prueba_en_la_carpeta_temporal(tmp_path, monkeypatch):
    actual = tmp_path / "actual"
    actual.mkdir()
    opts = _yt_opts_robustos()
    assert opts["paths"]["temp"] == tempfile.gettempdir()
    donde = _donde_prueba_formatos(opts, actual, monkeypatch)
    assert os.path.normcase(donde) == os.path.normcase(os.path.abspath(tempfile.gettempdir()))


def test_en_system32_ya_no_falla(monkeypatch):
    sistema = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    if not os.path.isdir(sistema):
        pytest.skip("Solo en Windows")
    donde = _donde_prueba_formatos(_yt_opts_robustos(), sistema, monkeypatch)
    assert os.path.normcase(donde) != os.path.normcase(sistema)


@pytest.mark.parametrize("url, nombre", [
    ("https://www.youtube.com/watch?v=a47NUNHhivM", "Video_a47NUNHhivM"),
    ("https://www.youtube.com/watch?v=a47NUNHhivM&list=PLx&t=10", "Video_a47NUNHhivM"),
    ("https://youtu.be/a47NUNHhivM?si=abc", "Video_a47NUNHhivM"),
    ("https://www.youtube.com/shorts/AbC_123-xyz", "Video_AbC_123-xyz"),
    ("https://www.tiktok.com/", "Video_Sin_Nombre"),
    ("", "Video_Sin_Nombre"),
])
def test_nombre_de_respaldo_lleva_el_id(url, nombre):
    assert bajar_video.titulo_respaldo(url) == nombre


@pytest.fixture
def sitio_sin_analisis(monkeypatch, muestra):
    """El análisis falla (como con el error de system32), pero la descarga sí trae el título."""
    muestra("video de prueba.mp4")
    s = Sitio(muestra, titulo="Título de la descarga")
    caja = {}

    def _extraer(*_a, **_k):
        raise PermissionError(13, "Permission denied", r"C:\Windows\system32\tmpabc.tmp")

    def _bajar(t, ydl, url, crudo, carpeta=None, duracion=None):
        s.bajar(t, ydl, url, crudo, carpeta, duracion)
        caja["info"] = dict(s.info)

    monkeypatch.setattr(bajar_video, "extraer_info", _extraer)
    monkeypatch.setattr(bajar_video, "_bajar", _bajar)
    monkeypatch.setattr(bajar_video, "_yt_ydl", lambda opts, codec=None: contextlib.nullcontext(types.SimpleNamespace(opts=opts)))
    monkeypatch.setattr(bajar_video, "_yt_capturar_info", lambda _y: caja)
    monkeypatch.setattr(bajar_video, "asegurar_deno_disponible", lambda status_cb=None: True)
    return s, caja


def test_si_el_analisis_falla_el_nombre_sale_de_la_descarga(sitio_sin_analisis, tmp_path):
    s, _caja = sitio_sin_analisis
    t, r = correr(s, tmp_path, url="https://www.youtube.com/watch?v=a47NUNHhivM")
    assert t.status == tarea.TERMINADA
    assert os.listdir(tmp_path / "salida") == ["Título de la descarga.mp4"]
    assert r.titulos[-1] == "Título de la descarga"


def test_el_nombre_de_la_descarga_no_pisa_uno_que_ya_existe(sitio_sin_analisis, tmp_path):
    s, _caja = sitio_sin_analisis
    (tmp_path / "salida").mkdir()
    (tmp_path / "salida" / "Título de la descarga.mp4").write_bytes(b"x")
    t, _r = correr(s, tmp_path, url="https://www.youtube.com/watch?v=a47NUNHhivM")
    assert t.status == tarea.TERMINADA
    assert sorted(os.listdir(tmp_path / "salida")) == ["Título de la descarga (2).mp4", "Título de la descarga.mp4"]
    assert (tmp_path / "salida" / "Título de la descarga.mp4").read_bytes() == b"x"


def test_sin_titulo_en_ningun_lado_usa_el_id(sitio_sin_analisis, tmp_path):
    s, caja = sitio_sin_analisis
    s.info = {"extractor_key": "Youtube"}
    t, _r = correr(s, tmp_path, url="https://youtu.be/a47NUNHhivM")
    assert os.listdir(tmp_path / "salida") == ["Video_a47NUNHhivM.mp4"]


# --- arranque con la carpeta actual en Windows ---------------------------------------------
def test_arranque_en_system32_pasa_a_la_carpeta_temporal(monkeypatch, tmp_path):
    sistema = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    cambios = []
    monkeypatch.setattr(temporales.os, "getcwd", lambda: sistema)
    monkeypatch.setattr(temporales.os, "chdir", cambios.append)
    monkeypatch.setattr(temporales, "_DMT_TEMP_SESION", str(tmp_path))
    assert temporales._dmt_carpeta_actual_segura() == str(tmp_path)
    assert cambios == [str(tmp_path)]


def test_arranque_en_carpeta_sin_permiso_pasa_a_la_temporal(monkeypatch, tmp_path):
    cambios = []
    monkeypatch.setattr(temporales.os, "getcwd", lambda: str(tmp_path / "otra"))
    monkeypatch.setattr(temporales, "_dmt_se_puede_escribir", lambda _c: False)
    monkeypatch.setattr(temporales.os, "chdir", cambios.append)
    monkeypatch.setattr(temporales, "_DMT_TEMP_SESION", str(tmp_path))
    assert temporales._dmt_carpeta_actual_segura() == str(tmp_path) and cambios == [str(tmp_path)]


def test_arranque_en_carpeta_normal_no_cambia_nada(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cambios = []
    monkeypatch.setattr(temporales.os, "chdir", cambios.append)
    assert temporales._dmt_carpeta_actual_segura() is None and cambios == []
    assert os.listdir(tmp_path) == []           # la prueba de escritura no deja nada


# --- tramo: rápido y exacto ------------------------------------------------------------------------
LISTA_HLS = """#EXTM3U
#EXT-X-VERSION:6
#EXT-X-PLAYLIST-TYPE:VOD
#EXT-X-TARGETDURATION:8
#EXT-X-MAP:URI="init.mp4"
#EXTINF:5.0,
s0.mp4
#EXTINF:5.0,
s1.mp4
#EXTINF:5.0,
s2.mp4
#EXTINF:5.0,
s3.mp4
#EXTINF:5.0,
s4.mp4
#EXT-X-ENDLIST
"""


def test_solo_los_pedacitos_del_tramo_y_uno_de_cada_lado():
    init, segs, s0 = tramo.segmentos_del_tramo(LISTA_HLS, "https://x.invalid/v/lista.m3u8", 11.0, 13.0)
    assert init == "https://x.invalid/v/init.mp4"
    assert [u.rsplit("/", 1)[1] for _s, _d, u in segs] == ["s1.mp4", "s2.mp4", "s3.mp4"] and s0 == 5.0
    _i, segs, s0 = tramo.segmentos_del_tramo(LISTA_HLS, "https://x.invalid/v/lista.m3u8", 0, 3)
    assert [u.rsplit("/", 1)[1] for _s, _d, u in segs] == ["s0.mp4", "s1.mp4"] and s0 == 0


@pytest.mark.parametrize("lista", ["#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nv.m3u8\n",
                                   '#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n#EXTINF:5,\ns0.ts\n',
                                   "#EXTM3U\n#EXTINF:5,\n#EXT-X-BYTERANGE:100@0\ns0.ts\n"])
def test_listas_raras_se_bajan_como_antes(lista):
    with pytest.raises(tramo.NoSePuede):
        tramo.segmentos_del_tramo(lista, "https://x.invalid/l.m3u8", 0, 3)


def test_video_completo_solo_si_pesa_menos_de_3_gb():
    assert tramo._peso_estimado({"filesize": 2 * 1024 ** 3}, 600) < tramo.LIMITE_COMPLETO
    assert tramo._peso_estimado({"filesize_approx": 4 * 1024 ** 3}, 600) > tramo.LIMITE_COMPLETO
    assert tramo._peso_estimado({"tbr": 20000}, 3 * 3600) > tramo.LIMITE_COMPLETO     # 20 Mb/s por 3 horas
    assert tramo._peso_estimado({}, 1800) == 0 and tramo._peso_estimado({}, 5 * 3600) is None


class _Avisos:
    def __init__(self):
        self.estados = []

    def estado(self, texto, *_a):
        self.estados.append(texto)


def _tarea():
    return types.SimpleNamespace(cancel_flag=False, status=EN_CURSO, av=_Avisos(), process_handle=None)


def _hacer(ruta, *args):
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", *args, str(ruta)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr[-300:]
    return str(ruta)


def _sondeo(ruta, *campos):
    return subprocess.run(["ffprobe", "-v", "error", *campos, "-of", "csv=p=0", str(ruta)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def _psnr(a, b):
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", a, "-i", b, "-lavfi", "psnr", "-f", "null", "-"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace").stderr
    valor = [linea for linea in r.splitlines() if "PSNR" in linea][-1].split("average:")[1].split()[0]
    return float("inf") if valor == "inf" else float(valor)


@pytest.fixture
def fuentes(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("Falta FFmpeg")
    audio = _hacer(tmp_path / "a.webm", "-f", "lavfi", "-i", "sine=frequency=500:duration=12", "-c:a", "libopus", "-b:a", "64k")

    def _video(nombre, *codec):
        return _hacer(tmp_path / nombre, "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=12", *codec,
                      "-pix_fmt", "yuv420p")
    return tmp_path, audio, _video


@pytest.mark.parametrize("codec, args, corte_por_bordes", [
    ("vp9", ("-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-g", "90", "-b:v", "500k"), True),
    ("av1", ("-c:v", "libsvtav1", "-preset", "12", "-g", "90"), True),
    ("h264", ("-c:v", "libx264", "-preset", "fast", "-g", "90", "-sc_threshold", "0"), False),
])
def test_corte_exacto_con_imagen_desde_el_primer_cuadro(fuentes, codec, args, corte_por_bordes):
    carpeta, audio, hacer_video = fuentes
    video = hacer_video(f"v_{codec}.mp4", *args)
    trabajo = carpeta / "trabajo"
    trabajo.mkdir()
    salida = str(carpeta / "tramo.mkv")
    nota = tramo.cortar_exacto(_tarea(), (video, 0.0), [(audio, 0.0, "opus")], 4.3, 9.7, salida, str(trabajo), "MP4")
    assert (nota == "") is corte_por_bordes, nota
    cuadros = int(_sondeo(salida, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets"))
    assert cuadros == round((9.7 - 4.3) * 30)                   # ni un cuadro de más ni de menos
    esperado = codec if corte_por_bordes else "h264"            # por bordes: el formato original, sin perder calidad
    assert _sondeo(salida, "-select_streams", "v:0", "-show_entries", "stream=codec_name") == esperado
    # El primer cuadro es el del segundo 4.3 del original (antes empezaba en el cuadro clave anterior)
    ref = _hacer(carpeta / "ref.png", "-ss", "4.3", "-i", video, "-frames:v", "1")
    primero = _hacer(carpeta / "primero.png", "-i", salida, "-frames:v", "1")
    assert _psnr(ref, primero) > 35
    assert abs(float(_sondeo(salida, "-show_entries", "format=duration")) - 5.4) < 0.05


def test_corte_de_audio_exacto_en_flac(fuentes):
    carpeta, audio, _v = fuentes
    salida = str(carpeta / "tramo.flac")
    tramo.cortar_audio(_tarea(), (audio, 0.0, "opus"), 2.5, 7.0, salida)
    assert _sondeo(salida, "-show_entries", "stream=codec_name") == "flac"
    assert abs(float(_sondeo(salida, "-show_entries", "format=duration")) - 4.5) < 0.03


@pytest.fixture
def sitio_rapido(monkeypatch, muestra):
    """Una descarga con tramo: el camino rápido deja el archivo del tramo en la carpeta temporal."""
    muestra("video de prueba.mp4")
    s = Sitio(muestra, titulo="Título de la descarga")
    llamadas = []
    s.params_vistos = []

    def _rapido(t, ydl, url, crudo, carpeta, nombre, cfg, captura):
        llamadas.append("rapido")
        shutil.copy2(muestra("video de prueba.mp4"), os.path.join(carpeta, f"{nombre}.mkv"))
        return ""

    def _bajar(t, ydl, url, crudo, carpeta=None, duracion=None):
        llamadas.append("como antes")
        s.params_vistos.append(dict(ydl.params))
        s.bajar(t, ydl, url, crudo, carpeta, duracion)

    def _ydl(opts, codec=None):
        return contextlib.nullcontext(types.SimpleNamespace(opts=opts, params=dict(opts)))

    monkeypatch.setattr(bajar_video, "extraer_info", s.extraer)
    monkeypatch.setattr(tramo, "bajar_tramo", _rapido)
    monkeypatch.setattr(bajar_video, "_bajar", _bajar)
    monkeypatch.setattr(bajar_video, "_yt_ydl", _ydl)
    monkeypatch.setattr(bajar_video, "_yt_capturar_info", lambda _y: {})
    monkeypatch.setattr(bajar_video, "asegurar_deno_disponible", lambda status_cb=None: True)
    return s, llamadas


def test_tramo_rapido_en_la_descarga(sitio_rapido, tmp_path):
    s, llamadas = sitio_rapido
    t, r = correr(s, tmp_path, url="https://www.youtube.com/watch?v=a47NUNHhivM", desde=240, hasta=480)
    assert t.status == tarea.TERMINADA, r.estados
    assert os.listdir(tmp_path / "salida") == ["Título de la descarga [4.00-8.00].mp4"]
    assert r.estados[-1] == "Terminado · tramo 4:00 – 8:00" and llamadas == ["rapido"]


def test_si_el_rapido_no_se_puede_se_baja_como_antes(sitio_rapido, tmp_path, monkeypatch):
    s, llamadas = sitio_rapido
    monkeypatch.setattr(tramo, "bajar_tramo", lambda *_a, **_k: llamadas.append("rapido") or None)
    t, r = correr(s, tmp_path, url="https://www.youtube.com/watch?v=a47NUNHhivM", desde=240, hasta=480)
    assert t.status == tarea.TERMINADA and llamadas == ["rapido", "como antes"]
    assert "download_ranges" in s.params_vistos[-1]


# --- los subtítulos y la letra de un tramo ------------------------------------------------------------------
SRT = """1
00:00:05,000 --> 00:00:09,000
Antes del tramo

2
00:03:58,000 --> 00:04:02,500
<font color="#00BCE7">Empieza antes</font>

3
00:04:10,250 --> 00:04:12,000
Adentro
en dos renglones

4
00:07:59,000 --> 00:08:03,000
Se pasa del final

5
00:08:30,000 --> 00:08:31,000
Después del tramo

"""


def test_subtitulos_del_tramo(tmp_path):
    (tmp_path / "v.es.srt").write_text(SRT, encoding="utf-8")
    (tmp_path / "v.en.vtt").write_text(
        "WEBVTT\nKind: captions\n\nSTYLE\n::cue { color: red }\n\n04:10.250 --> 04:12.000 align:start position:10%\n"
        "<c.red>Hola</c><00:04:11.000> a todos\n\nsegunda parte\n\n09:00.000 --> 09:01.000\nLejos\n\nsegunda parte de lo lejano\n",
        encoding="utf-8")
    (tmp_path / "v.fr.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nNada en el tramo\n", encoding="utf-8")
    (tmp_path / "v.mkv").write_bytes(b"video")
    assert subtitulos.recortar_subtitulos(str(tmp_path), 240, 480) == 2
    assert sorted(os.listdir(tmp_path)) == ["v.en.vtt", "v.es.srt", "v.mkv"]
    assert subtitulos._subs_leer(str(tmp_path / "v.es.srt")) == [
        [0, 2.5, "Empieza antes"], [10.25, 12, "Adentro\nen dos renglones"], [239, 240, "Se pasa del final"]]
    assert '<font color="#00BCE7">' in (tmp_path / "v.es.srt").read_text("utf-8")
    vtt = (tmp_path / "v.en.vtt").read_text("utf-8")
    assert vtt.startswith("WEBVTT\n") and "::cue" in vtt and "lejano" not in vtt
    assert "00:00:10.250 --> 00:00:12.000 align:start position:10%\n<c.red>Hola</c> a todos\n\nsegunda parte" in vtt


def test_subtitulos_ass_del_tramo_hasta_el_final(tmp_path):
    (tmp_path / "v.srt").write_text(SRT, encoding="utf-8")
    _hacer(tmp_path / "v.es.ass", "-i", str(tmp_path / "v.srt"))
    os.remove(tmp_path / "v.srt")
    assert subtitulos.recortar_subtitulos(str(tmp_path), 480) == 1
    assert [c[:2] for c in subtitulos._subs_leer(str(tmp_path / "v.es.srt"))] == [[0, 3], [30, 31]]
    assert os.listdir(tmp_path) == ["v.es.srt"]


def test_el_metodo_de_respaldo_empieza_en_el_cuadro_clave(tmp_path):
    """FFmpeg copiando de 12 a 22 s puede traer 2 s de más al principio: los subtítulos se corren lo mismo."""
    todo, trozo = tmp_path / "todo.mkv", tmp_path / "bajado.mkv"
    _hacer(todo, "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=40", "-g", "150", "-c:v", "libx264", "-preset", "ultrafast")
    _hacer(trozo, "-ss", "12", "-t", "10", "-i", str(todo), "-c", "copy")
    os.remove(todo)
    cfg = types.SimpleNamespace(desde=12, hasta=22)
    assert bajar_video._donde_empieza(cfg, str(tmp_path), 40) == pytest.approx(10, abs=0.1)
    cfg = types.SimpleNamespace(desde=12, hasta=24)     # la duración cuadra: empieza donde se pidió
    assert bajar_video._donde_empieza(cfg, str(tmp_path), 40) == 12
    assert bajar_video._donde_empieza(types.SimpleNamespace(desde=None, hasta=5), str(tmp_path), 40) == 0


@pytest.mark.parametrize("contenedor", ["MP4", "MKV"])
def test_el_video_del_tramo_lleva_sus_subtitulos_y_su_letra_a_tiempo(sitio_rapido, tmp_path, monkeypatch, contenedor):
    s, _llamadas = sitio_rapido

    def _subs(_url, carpeta, nombre, *_a, **_k):
        with open(os.path.join(carpeta, f"{nombre}.es.srt"), "w", encoding="utf-8") as fh:
            fh.write("1\n00:03:00,000 --> 00:03:05,000\nAntes\n\n2\n00:04:01,000 --> 00:04:02,000\nHola\n")
        return 1

    monkeypatch.setattr(bajar_video, "bajar_subtitulos", _subs)
    monkeypatch.setattr(bajar_video, "_letra_para_incrustar", lambda *_a, **_k: ("[03:50.00]No va\n[03:59.00]Sigue\n[04:01.50]Canto", "Letra"))
    t, r = correr(s, tmp_path, url="https://music.youtube.com/watch?v=a47NUNHhivM", desde=240, hasta=480, subs="es", letras=True,
                  contenedor=contenedor)
    assert t.status == tarea.TERMINADA, r.estados
    final, = (tmp_path / "salida").iterdir()
    pistas = []
    for n in range(2):
        srt = tmp_path / f"p{n}.srt"
        _hacer(srt, "-i", str(final), "-map", f"0:s:{n}")
        pistas.append(subtitulos._subs_leer(str(srt)))
    assert [(round(a, 1), texto) for a, _b, texto in pistas[0]] == [(1.0, "Hola")]
    assert [(round(a, 1), texto) for a, _b, texto in pistas[1]] == [(0.0, "Sigue"), (1.5, "Canto")]


# --- quitar patrocinios: lo que se corta también se corta en los subtítulos y en la letra --------------------
def test_los_subtitulos_se_adelantan_lo_que_se_quito(tmp_path):
    cues = [[1, 3, "antes"], [9, 12, "entra al corte"], [11, 14, "adentro"], [18, 22, "sale del corte"], [25, 27, "después"], [41, 43, "final"]]
    assert quitar_cortes(cues, [(10, 20), (30, 35)]) == [
        [1, 3, "antes"], [9, 10, "entra al corte"], [10, 12, "sale del corte"], [15, 17, "después"], [26, 28, "final"]]
    assert quitar_cortes(cues, []) == cues
    (tmp_path / "v.es.srt").write_text(SRT, encoding="utf-8")
    (tmp_path / "v.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nSolo en el corte\n", encoding="utf-8")
    assert subtitulos.subtitulos_sin_cortes(str(tmp_path), [(0, 60), (242, 250)]) == 1
    assert [c[:2] for c in subtitulos._subs_leer(str(tmp_path / "v.es.srt"))] == [[178, 182], [182.25, 184], [411, 415], [442, 443]]


@pytest.fixture
def con_patrocinio(tmp_path, monkeypatch):
    """Un 'YouTube' de 20 s en disco, con el yt-dlp de verdad: patrocinio de 4 a 6 y autopromoción de 5 a 9."""
    from yt_dlp.postprocessor.sponsorblock import SponsorBlockPP
    video = tmp_path / "fuente.mp4"
    _hacer(video, "-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=20", "-f", "lavfi", "-i", "sine=d=20", "-shortest",
           "-c:v", "libx264", "-g", "5", "-c:a", "aac")
    trozo = lambda cat, a, b: {"videoID": "x", "segment": [a, b], "category": cat, "actionType": "skip", "UUID": "u",
                               "videoDuration": 0, "description": ""}
    monkeypatch.setattr(SponsorBlockPP, "_get_sponsor_segments",
                        lambda *_a: [trozo("sponsor", 4.0, 6.0), trozo("selfpromo", 5.0, 9.0), trozo("intro", 12.0, 13.0)])
    return {"id": "abc", "title": "Con patrocinio", "ext": "mp4", "url": video.as_uri(), "extractor": "youtube",
            "extractor_key": "Youtube", "webpage_url": "https://www.youtube.com/watch?v=abc", "duration": 20}


@pytest.mark.parametrize("modo, cortes, nota", [
    ("quitar", [(4.0, 9.0)], "2 tramos quitados"), ("quitar_todo", [(4.0, 9.0), (12.0, 13.0)], "3 tramos quitados"),
    ("marcar", None, "3 tramos marcados")])
def test_se_anota_lo_que_ytdlp_quito_de_verdad(con_patrocinio, tmp_path, modo, cortes, nota):
    """La nota decía «nada marcado en este video» aunque sí quitaba: yt-dlp vacía su info al terminar."""
    from deus_machina.nucleo.ffmpeg import get_duration
    from deus_machina.servicios.descargas import avanzadas
    from deus_machina.servicios.descargas.formatos import _yt_capturar_info
    from deus_machina.servicios.descargas.ytdlp import _yt_ydl
    cfg = tarea.ConfigDescarga(sponsorblock=modo)
    opts = {"quiet": True, "no_warnings": True, "enable_file_urls": True, "outtmpl": str(tmp_path / "s" / "v.%(ext)s"),
            **avanzadas.opciones_ytdlp(cfg)}
    with _yt_ydl(opts) as ydl:
        captura = _yt_capturar_info(ydl)
        ydl.process_ie_result(con_patrocinio, download=True)
    assert captura.get("cortes") == cortes
    assert nota in avanzadas.nota_sponsorblock(cfg, captura["info"])
    assert captura["info"]["title"] == "Con patrocinio"
    quitado = sum(b - a for a, b in cortes or [])
    assert get_duration(str(tmp_path / "s" / "v.mp4")) == pytest.approx(20 - quitado, abs=0.6)


@pytest.mark.parametrize("contenedor", ["MP4", "MKV"])
def test_sin_patrocinios_los_subtitulos_y_la_letra_van_a_tiempo(sitio_rapido, tmp_path, monkeypatch, contenedor):
    s, _llamadas = sitio_rapido

    def _subs(_url, carpeta, nombre, *_a, **_k):
        with open(os.path.join(carpeta, f"{nombre}.es.srt"), "w", encoding="utf-8") as fh:
            fh.write("1\n00:00:01,000 --> 00:00:02,000\nAntes\n\n2\n00:01:04,000 --> 00:01:05,000\nHola\n")
        return 1

    def _con_cortes(ydl, capturar=bajar_video._yt_capturar_info):
        caja = capturar(ydl)
        caja["cortes"] = [(3.0, 63.0)]
        return caja

    monkeypatch.setattr(bajar_video, "bajar_subtitulos", _subs)
    monkeypatch.setattr(bajar_video, "_yt_capturar_info", _con_cortes)
    monkeypatch.setattr(bajar_video, "_letra_para_incrustar", lambda *_a, **_k: ("[00:01.50]Uno\n[00:30.00]No va\n[01:05.00]Dos", "Letra"))
    t, r = correr(s, tmp_path, url="https://music.youtube.com/watch?v=a47NUNHhivM", subs="es", letras=True, contenedor=contenedor,
                  sponsorblock="quitar")
    assert t.status == tarea.TERMINADA, r.estados
    final, = (tmp_path / "salida").iterdir()
    pistas = []
    for n in range(2):
        srt = tmp_path / f"p{n}.srt"
        _hacer(srt, "-i", str(final), "-map", f"0:s:{n}")
        pistas.append(subtitulos._subs_leer(str(srt)))
    assert [(round(a, 1), texto) for a, _b, texto in pistas[0]] == [(1.0, "Antes"), (4.0, "Hola")]
    assert [(round(a, 1), texto) for a, _b, texto in pistas[1]][0] == (1.5, "Uno")
    assert (5.0, "Dos") in [(round(a, 1), texto) for a, _b, texto in pistas[1]]


# --- el aviso de "hay una versión nueva" que volvía siempre ------------------------------------------------
def _copia(carpeta, version):
    os.makedirs(carpeta / "yt_dlp", exist_ok=True)
    (carpeta / "yt_dlp" / "version.py").write_text(f"# auto\n__version__ = '{version}'\n", encoding="utf-8")
    (carpeta / "yt_dlp" / "__init__.py").write_text("", encoding="utf-8")
    return str(carpeta)


@pytest.mark.parametrize("compilado, bajada, incluida, toca", [
    (False, "2026.12.20", "2026.12.12", False),         # desde el código manda la del entorno (la que actualiza pip)
    (True, "2026.10.26", "2026.12.12", False),          # la app nueva ya trae una más reciente que la copia
    (True, "2026.12.20", "2026.12.12", True),
    (True, "2026.12.20", None, True),
    (True, None, "2026.12.12", False)])
def test_cuando_se_usa_la_copia_bajada(tmp_path, monkeypatch, compilado, bajada, incluida, toca):
    from deus_machina.nucleo import ytdlp_live
    if bajada:
        _copia(tmp_path, bajada)
    monkeypatch.setattr(ytdlp_live, "_is_frozen_build", lambda: compilado)
    monkeypatch.setattr(ytdlp_live, "version_incluida", lambda: incluida)
    assert ytdlp_live.conviene_live(str(tmp_path)) is toca


def test_abrir_la_app_desde_el_codigo_no_pone_la_copia_vieja_al_frente(tmp_path, monkeypatch):
    from deus_machina.nucleo import ffmpeg
    carpeta = _copia(tmp_path / "yt_dlp_live", "2026.10.26")
    monkeypatch.setattr(ffmpeg, "_ytdlp_live_dir", lambda: carpeta)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("PATH", os.environ["PATH"])
    ffmpeg.configurar_ffmpeg_local()
    assert carpeta not in sys.path
