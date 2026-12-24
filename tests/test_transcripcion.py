"""Transcripción: lectura del audio, guardado, modelo, enlaces, subtítulos y letras, en vivo y la página."""
import glob
import importlib.machinery
import os
import shutil
import subprocess
import sys
import threading
import time
import types

import pytest

from deus_machina.nucleo.carga import np
from deus_machina.nucleo.trabajos import LoteTrabajo
from deus_machina.servicios.lotes import Contexto, Destino
from deus_machina.servicios.transcripcion import archivos, desde_web, modelo, subs_letras, vivo
from deus_machina.servicios.transcripcion import whisper as w

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

VOZ = "video de prueba.mp4"
MUSICA = "01 audio.mp3"


class Seg:
    def __init__(self, inicio, fin, texto):
        self.start, self.end, self.text = inicio, fin, texto
        self.words = None


class ModeloFalso:
    """Lo que usa la app de faster-whisper: anota con qué parámetros se llamó."""

    def __init__(self, segmentos=None, al_segmento=None):
        self.segmentos = segmentos if segmentos is not None else [Seg(0.0, 1.5, " Hola "), Seg(1.5, 3.25, " mundo ")]
        self.al_segmento = al_segmento
        self.llamadas = []

    def transcribe(self, audio, **kw):
        self.llamadas.append((audio, kw))

        def _gen():
            for s in self.segmentos:
                if self.al_segmento:
                    self.al_segmento(s)
                yield s
        return _gen(), types.SimpleNamespace(language="es", language_probability=0.9)


@pytest.fixture
def falso(monkeypatch):
    """Modelo sustituido: nada se carga de verdad."""
    m = ModeloFalso()

    def _asegurar(raw, usar_gpu, aviso=None, rango=(0, 1), debe_parar=None):
        if debe_parar and debe_parar():
            raise InterruptedError("cancelado")
        modelo.whisper.modelo = m
        return modelo.tamano_de(raw), "cpu", False

    monkeypatch.setattr(modelo.whisper, "asegurar", _asegurar)
    yield m
    modelo.whisper.modelo = None


def video_sin_audio(tmp_path):
    ruta = tmp_path / "mudo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64", "-pix_fmt", "yuv420p", str(ruta)],
                   check=True, capture_output=True)
    return str(ruta)


# --- lectura y guardado ---------------------------------------------------------------
def test_decodificar_da_16k_mono(copia):
    audio = w.decodificar(copia(MUSICA))
    assert audio.dtype == np.float32 and audio.ndim == 1
    assert abs(audio.shape[0] / w.WHISPER_SR - 42) < 2


def test_decodificar_avisa_del_proceso_y_lo_suelta(copia):
    vistos = []
    w.decodificar(copia(MUSICA), al_proceso=vistos.append)
    assert len(vistos) == 2 and vistos[0] is not None and vistos[1] is None


def test_decodificar_sin_audio_lo_dice(tmp_path):
    with pytest.raises(RuntimeError, match="no tiene pista de audio"):
        w.decodificar(video_sin_audio(tmp_path))


def test_decodificar_cancelado_devuelve_none(copia):
    assert w.decodificar(copia(MUSICA), debe_parar=lambda: True) is None


def test_formato_tiempo():
    assert w.formato_tiempo(3661.25, ",") == "01:01:01,250"
    assert w.formato_tiempo(0.5, ".") == "00:00:00.500"


@pytest.mark.parametrize("fmt,esperado", [
    (".txt (Texto Plano)", "Hola mundo"),
    (".srt (Subtítulos)", "1\n00:00:00,000 --> 00:00:01,500\nHola\n\n2\n00:00:01,500 --> 00:00:03,250\nmundo\n\n"),
    (".vtt (Web Video)", "WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nHola\n\n00:00:01.500 --> 00:00:03.250\nmundo\n\n"),
])
def test_guardar_segmentos(tmp_path, fmt, esperado):
    ruta = tmp_path / ("x" + w.extension_de(fmt))
    w.guardar_segmentos([Seg(0.0, 1.5, " Hola "), Seg(1.5, 3.25, " mundo ")], fmt, str(ruta))
    assert ruta.read_text(encoding="utf-8") == esperado


# --- archivos -------------------------------------------------------------------------
def test_transcribir_guarda_y_usa_los_parametros_de_siempre(falso, copia, ctx):
    ruta = copia(MUSICA)
    ok, msg, tiempos = archivos.transcribir(ruta, archivos.OpcionesTranscripcion(idioma="es", tarea="translate"), ctx)
    assert ok and "LISTO (ES)" in msg and "Total:" in tiempos and "Modelo:" in tiempos
    assert open(os.path.splitext(ruta)[0] + ".txt", encoding="utf-8").read() == "Hola mundo"
    _audio, kw = falso.llamadas[0]
    assert kw["beam_size"] == 5 and kw["language"] == "es" and kw["task"] == "translate" and kw["vad_filter"]
    assert kw["condition_on_previous_text"] and kw["vad_parameters"] == {"min_silence_duration_ms": 500}


def test_multilingue_detecta_por_segmento(falso, copia, ctx):
    archivos.transcribir(copia(MUSICA), archivos.OpcionesTranscripcion(idioma="multi"), ctx)
    assert falso.llamadas[0][1]["multilingual"] is True and falso.llamadas[0][1]["language"] is None


def test_no_pisa_los_subtitulos_que_ya_traia(falso, copia, ctx, tmp_path):
    ruta = copia(MUSICA)
    existente = tmp_path / "01 audio.srt"
    existente.write_text("mio", encoding="utf-8")
    archivos.transcribir(ruta, archivos.OpcionesTranscripcion(formato=".srt (Subtítulos)"), ctx)
    assert existente.read_text(encoding="utf-8") == "mio" and len(glob.glob(str(tmp_path / "*.srt"))) == 2


def test_destino_subcarpeta(falso, copia, ctx, tmp_path):
    archivos.transcribir(copia(MUSICA), archivos.OpcionesTranscripcion(destino=Destino("sub", "TRANSCRIPCIONES")), ctx)
    assert os.listdir(tmp_path / "TRANSCRIPCIONES") == ["01 audio.txt"]


def test_archivo_sin_audio_no_rompe_y_conserva_el_modelo(falso, ctx, tmp_path):
    ok, msg, _ = archivos.transcribir(video_sin_audio(tmp_path), archivos.OpcionesTranscripcion(), ctx)
    assert not ok and "no tiene pista de audio" in msg and modelo.whisper.modelo is falso


def test_saltar_a_media_transcripcion_no_guarda(falso, copia, ctx, tmp_path):
    falso.al_segmento = lambda _s: setattr(ctx.lote, "saltar", True)
    ruta = copia(MUSICA)
    assert archivos.transcribir(ruta, archivos.OpcionesTranscripcion(), ctx) == (False, "SALTADO", "")
    assert glob.glob(str(tmp_path / "*.txt")) == [] and modelo.whisper.modelo is falso


def test_error_grave_libera_el_modelo(falso, copia, ctx, monkeypatch):
    liberado = []
    monkeypatch.setattr(modelo.whisper, "descargar", lambda: liberado.append(1))
    falso.al_segmento = lambda _s: (_ for _ in ()).throw(ValueError("explotó"))
    ok, msg, _ = archivos.transcribir(copia(MUSICA), archivos.OpcionesTranscripcion(), ctx)
    assert not ok and "explotó" in msg and liberado == [1]


def _ctx_con_pistas(respuesta):
    return Contexto(lote=LoteTrabajo("transcribe"), en_ui_espera=lambda fn, *a, **k: fn(*a, **k),
                    extra={"elegir_pistas_audio": lambda *_a: (respuesta, False)})


def test_varias_pistas_se_pregunta_cual(falso, copia, monkeypatch):
    monkeypatch.setattr(archivos, "vid_info", lambda _r: {"audios": [{"idioma": "es"}, {"idioma": "en"}]})
    usadas = []
    original = w.decodificar
    monkeypatch.setattr(archivos, "decodificar", lambda r, p, *a: (usadas.append(p), original(r, None, *a))[1])
    ok, *_ = archivos.transcribir(copia(MUSICA), archivos.OpcionesTranscripcion(), _ctx_con_pistas([1]))
    assert ok and usadas == [1]


def test_sin_elegir_pista_se_omite(falso, copia, monkeypatch):
    monkeypatch.setattr(archivos, "vid_info", lambda _r: {"audios": [{"idioma": "es"}, {"idioma": "en"}]})
    assert archivos.transcribir(copia(MUSICA), archivos.OpcionesTranscripcion(), _ctx_con_pistas(None))[1].startswith("⏭")


# --- el modelo ------------------------------------------------------------------------
class CargaFalsa:
    def __init__(self, tarda=0, falla=None):
        self.tarda, self.falla, self.creados = tarda, falla, []

    def __call__(self, arg, device=None, compute_type=None, **_):
        time.sleep(self.tarda)
        if self.falla:
            raise self.falla
        self.creados.append((arg, device, compute_type))
        return object()


@pytest.fixture
def modelo_limpio(monkeypatch):
    m = modelo.ModeloWhisper()
    monkeypatch.setattr(m, "dispositivo", lambda usar_gpu: "cuda" if usar_gpu else "cpu")
    return m


def test_asegurar_carga_y_reusa(modelo_limpio, monkeypatch):
    carga = CargaFalsa()
    monkeypatch.setattr(modelo, "WhisperModel", carga)
    assert modelo_limpio.asegurar("small (Recomendado)", False) == ("small", "cpu", False)
    assert modelo_limpio.asegurar("small (Recomendado)", False) == ("small", "cpu", True)
    assert len(carga.creados) == 1 and carga.creados[0][1:] == ("cpu", "int8")


def test_asegurar_usa_int8_float16_en_gpu_y_cambia_de_modelo(modelo_limpio, monkeypatch):
    carga = CargaFalsa()
    monkeypatch.setattr(modelo, "WhisperModel", carga)
    avisos = []
    modelo_limpio.asegurar("small", True)
    modelo_limpio.asegurar("base", True, aviso=lambda t, c, f: avisos.append(t))
    assert carga.creados[0][1:] == ("cuda", "int8_float16") and len(carga.creados) == 2
    assert modelo_limpio.config == ("base", "cuda") and avisos[0].startswith("Cambiando de modelo (small → base)")


def test_asegurar_error_se_propaga_sin_dejar_nada_cargado(modelo_limpio, monkeypatch):
    monkeypatch.setattr(modelo, "WhisperModel", CargaFalsa(falla=OSError("sin espacio")))
    with pytest.raises(OSError):
        modelo_limpio.asegurar("small", False)
    assert modelo_limpio.modelo is None


def test_cancelar_durante_la_carga(modelo_limpio, monkeypatch):
    monkeypatch.setattr(modelo, "WhisperModel", CargaFalsa(tarda=1))
    with pytest.raises(InterruptedError):
        modelo_limpio.asegurar("small", False, debe_parar=lambda: True)
    assert modelo_limpio.modelo is None


def test_descargar_marca_el_gestor(modelo_limpio, monkeypatch):
    from deus_machina.servicios.ia import gestor_ia
    monkeypatch.setattr(modelo, "WhisperModel", CargaFalsa())
    modelo_limpio.asegurar("small", False)
    assert gestor_ia.cargado("whisper")
    modelo_limpio.descargar()
    assert modelo_limpio.modelo is None and not gestor_ia.cargado("whisper")


def test_en_disco_conoce_las_variantes_de_large(tmp_path, monkeypatch):
    monkeypatch.setattr(modelo.os.path, "expanduser", lambda _p: str(tmp_path))
    (tmp_path / ".cache/huggingface/hub/models--Systran--faster-whisper-large-v3").mkdir(parents=True)
    local = str(tmp_path / "no" / "faster-whisper-large")
    assert modelo._en_disco("large", local) and not modelo._en_disco("small", str(tmp_path / "no" / "x"))


# --- enlaces --------------------------------------------------------------------------
class Avisos:
    def __init__(self, respuestas=()):
        self.logs, self.estados, self.preguntas = [], [], []
        self.respuestas = list(respuestas)

    def log(self, texto, color=None):
        self.logs.append(texto)

    def estado(self, texto, color=None, fraccion=None):
        self.estados.append(texto)

    def preguntar(self, titulo, texto):
        self.preguntas.append(titulo)
        return self.respuestas.pop(0) if self.respuestas else True


@pytest.fixture
def enlace(falso, monkeypatch, muestra, tmp_path):
    """TrabajoEnlace con la descarga sustituida: copia una muestra como si la hubiera bajado yt-dlp."""
    muestra(MUSICA)         # sin ella se salta aquí: dentro del hilo del trabajo sería un fallo
    bajados = []

    def _bajar(self, url):
        destino = tmp_path / f"bajado_{len(bajados)}.mp3"
        shutil.copy2(muestra(MUSICA), destino)
        bajados.append(str(destino))
        return str(destino), None, {"title": f"Título: raro/{len(bajados)}"}

    monkeypatch.setattr(desde_web.TrabajoEnlace, "_bajar_audio", _bajar)
    monkeypatch.setattr(desde_web, "disponible", lambda _s: True)
    monkeypatch.setattr(desde_web, "asegurar_deno_disponible", lambda status_cb=None: True)
    monkeypatch.setattr(desde_web, "_esperar_entre_items", lambda *_a, **_k: None)

    def _crear(url, avisos=None, **op):
        av = avisos or Avisos()
        t = desde_web.TrabajoEnlace(url, desde_web.OpcionesEnlace(carpeta=str(tmp_path / "salida"), **op), av.log, av.estado, av.preguntar)
        t.av = av
        t.bajados = bajados
        return t
    return _crear


def test_un_video_se_transcribe_y_borra_su_temporal(enlace, tmp_path):
    t = enlace("https://www.youtube.com/watch?v=abc")
    t.correr()
    assert t.av.estados[-1] == "¡Transcripción completada!"
    assert os.listdir(tmp_path / "salida") == ["Título_ raro_1.txt"] and not os.path.exists(t.bajados[0])
    assert t.carpeta_salida == str(tmp_path / "salida")


def test_mix_de_youtube_es_un_solo_video(enlace):
    t = enlace("https://www.youtube.com/watch?v=abc&list=RDabc&start_radio=1")
    t.correr()
    assert any("Mix detectado" in l for l in t.av.logs) and t.av.preguntas == []


@pytest.mark.parametrize("url,lista,mix", [("https://y.com/watch?v=a", "", False), ("https://y.com/watch?v=a&list=PL1", "PL1", False),
                                           ("https://y.com/watch?v=a&list=RDa", "", True), ("https://y.com/w?list=PL1&start_radio=1", "", True)])
def test_clasificar_enlace(url, lista, mix):
    assert desde_web._clasificar_enlace(url) == (lista, mix)


def test_cancelar_al_descargar_no_guarda(enlace, tmp_path):
    t = enlace("https://x.com/v")
    t.cancelado = True
    t.correr()
    assert t.av.estados[-1] == desde_web.CANCELADO and not os.path.exists(tmp_path / "salida")
    assert not os.path.exists(t.bajados[0])


def test_lista_pregunta_y_guarda_en_su_carpeta(enlace, monkeypatch, tmp_path):
    t = enlace("https://www.youtube.com/playlist?list=PL1")
    monkeypatch.setattr(t, "_intentar_lista", lambda _u, _l: t._lista([{"url": "u1", "title": "Uno"}, {"url": "u2", "title": "Dos"}, {}], "Mi: lista") or True)
    t.correr()
    assert t.av.preguntas == ["Playlist detectada"]
    carpeta = tmp_path / "salida" / "Mi lista"
    assert sorted(os.listdir(carpeta)) == ["Dos.txt", "Uno.txt"]
    assert t.av.estados[-1] == "Playlist terminada: 2/3 transcritos" and any("sin URL" in l for l in t.av.logs)


def test_lista_rechazada_no_baja_nada(enlace):
    t = enlace("https://y.com", Avisos([False]))
    t._lista([{"url": "u1", "title": "Uno"}], "Lista")
    assert t.bajados == [] and "cancelada" in t.av.logs[-1]


def test_lista_larga_pregunta_cada_25(enlace, falso):
    t = enlace("https://y.com", Avisos([True, False]))
    t._lista([{"url": f"u{i}", "title": f"V{i}"} for i in range(30)], "Lista")
    assert t.av.preguntas == ["Playlist detectada", "Continuar transcripción"]
    assert len(t.bajados) == 25 and "Detenido (25/30)" in t.av.estados[-1]


def _spotify(monkeypatch, canciones):
    monkeypatch.setattr(desde_web, "asegurar_spotdl_disponible", lambda status_cb=None: True)
    monkeypatch.setattr(desde_web, "_spotdl_listar", lambda *_a, **_k: canciones)


def test_spotify_una_cancion(enlace, monkeypatch, tmp_path):
    _spotify(monkeypatch, [{"name": "Canción", "artist": "Yo", "download_url": "https://youtu.be/x"}])
    t = enlace("https://open.spotify.com/track/1")
    t.correr()
    assert os.listdir(tmp_path / "salida") == ["Yo - Canción.txt"] and t.av.preguntas == []


def test_spotify_album_es_una_lista(enlace, monkeypatch, tmp_path):
    _spotify(monkeypatch, [{"name": "A", "artist": "Yo", "album_name": "Disco", "download_url": "u1"},
                           {"name": "B", "artist": "Yo", "download_url": "u2"}, {"name": "C", "artist": "Yo"}])
    t = enlace("https://open.spotify.com/album/1")
    t.correr()
    assert sorted(os.listdir(tmp_path / "salida" / "Álbum - Disco")) == ["Yo - A.txt", "Yo - B.txt"]
    assert any("1 canción(es) sin coincidencia" in l for l in t.av.logs)


def test_spotify_sin_resultados(enlace, monkeypatch):
    _spotify(monkeypatch, [])
    t = enlace("https://open.spotify.com/track/1")
    t.correr()
    assert t.av.estados[-1] == "No se pudo leer el enlace de Spotify"


def test_localizar_audio(tmp_path):
    (tmp_path / "yt_trans_abc.opus").write_bytes(b"x")
    (tmp_path / "yt_trans_abc.part").write_bytes(b"x")
    assert desde_web._localizar_audio({}, str(tmp_path), "abc").endswith(".opus")
    assert desde_web._localizar_audio({"requested_downloads": [{"filepath": str(tmp_path / "yt_trans_abc.part")}]},
                                      str(tmp_path), "zzz").endswith(".part")
    assert desde_web._localizar_audio({}, str(tmp_path), "nada") is None


# --- subtítulos y letras --------------------------------------------------------------
OP_ES = ("Español · subido", "es", "subtitles", False)
OP_EN = ("Inglés · subido", "en", "subtitles", False)
OP_AUTO = ("Inglés · automático", "en-orig", "automatic_captions", True)


def test_marcados_de_entrada():
    assert subs_letras.marcados_de_entrada([OP_EN, OP_ES], {"en"}) == {"en"}
    assert subs_letras.marcados_de_entrada([OP_EN, OP_ES], set()) == {"es"}
    assert subs_letras.marcados_de_entrada([OP_AUTO], set()) == {"en-orig"}


def test_filas_con_titulo_de_grupo():
    filas = subs_letras.filas_de_idiomas([OP_ES, OP_AUTO], set())
    assert filas[0] == ("Subidos por el autor", None, None) and filas[1] == ("Español", OP_ES, True)
    assert filas[2][0].startswith("Automáticos") and filas[3][2] is False


def test_equivalentes_en_otro_video():
    otro = ("Español (Latinoamérica)", "es-419", "subtitles", False)
    assert subs_letras.equivalentes_lista([("es", "subtitles")], [OP_EN, otro]) == [otro]
    assert subs_letras.equivalentes_lista([("fr", "subtitles")], [OP_EN]) == []


@pytest.mark.parametrize("url,esperado", [
    ("https://www.youtube.com/watch?v=abc&list=PL1", ("PL1", "abc")),
    ("https://youtu.be/abc?list=PL1", ("PL1", "abc")),
    ("https://www.youtube.com/playlist?list=PL1", ("PL1", None)),
    ("https://www.youtube.com/watch?v=abc&list=RDabc", (None, None)),
    ("https://www.tiktok.com/@x/video/1", (None, None)),
])
def test_lista_de_url(url, esperado):
    assert subs_letras.lista_de_url(url) == esperado


def test_texto_de_error():
    assert subs_letras.texto_error(Exception("ERROR: ERROR: algo\nmás")) == "algo"
    assert "HTTP 429" in subs_letras.texto_error(Exception("HTTP Error 429: Too Many"))


def test_nombre_de_archivo():
    assert subs_letras.nombre_archivo('a<b>:"/\\|?*c. ') == "abc"
    assert subs_letras.nombre_archivo("", "letra") == "letra"


class AvisosSubs(Avisos):
    def __init__(self, elegir, lista=True, respuestas=()):
        super().__init__(respuestas)
        self.elegir, self.lista = elegir, lista

    def estado(self, texto, color=None):
        self.estados.append(texto)

    def preguntar_lista(self, titulo, texto):
        self.preguntas.append(titulo)
        return self.lista

    def elegir_idiomas(self, titulo, nota, filas):
        self.filas = filas
        return self.elegir


def trabajo_subs(av, tmp_path, **p):
    op = subs_letras.OpcionesSubs(url="https://y.com/v", destino=str(tmp_path / "subs"), **p)
    return subs_letras.TrabajoSubs(op, subs_letras.Memoria(), av.log, av.estado, av.preguntar, av.preguntar_lista, av.elegir_idiomas)


@pytest.fixture
def subs(monkeypatch):
    monkeypatch.setattr(subs_letras, "disponible", lambda _s: True)
    monkeypatch.setattr(subs_letras, "_esperar_entre_items", lambda *_a, **_k: None)
    monkeypatch.setattr(subs_letras.time, "sleep", lambda _s: None)
    baja = []

    def _bajar(a, p, lang, dic, auto):
        os.makedirs(p.destino, exist_ok=True)
        ruta = os.path.join(p.destino, f"{a['titulo']} [{lang}]{p.formato}")
        open(ruta, "w").close()
        baja.append(lang)
        return ruta, 10
    monkeypatch.setattr(subs_letras, "bajar_un_subtitulo", _bajar)
    return baja


def _video(titulo="Video", opciones=(OP_ES, OP_EN)):
    return {"url": "https://y.com/v", "spotify": False, "info": {}, "opciones": list(opciones),
            "canciones": [{"titulo": "Canción", "artista": "Yo"}], "titulo": titulo}


def test_subtitulos_de_un_video(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    av = AvisosSubs([OP_ES, OP_EN])
    t = trabajo_subs(av, tmp_path)
    t.correr()
    assert subs == ["es", "en"] and t.carpeta_salida == str(tmp_path / "subs")
    assert av.estados[-1] == "Terminado: 2/2 subtítulos guardados con éxito." and t.memoria.idiomas == {"es", "en"}


def test_el_analisis_se_reutiliza(subs, monkeypatch, tmp_path):
    veces = []
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: (veces.append(1), _video())[1])
    t = trabajo_subs(AvisosSubs([OP_ES]), tmp_path)
    t.correr()
    t.correr()
    assert veces == [1]


def test_sin_subtitulos_sugiere_la_letra(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video(opciones=()))
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path).correr()
    assert subs == [] and "Letra de canción" in av.estados[-1]


def test_cancelar_la_ventana_de_idiomas(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path).correr()
    assert subs == [] and av.estados[-1] == "Cancelado"


def _letras(monkeypatch, encontradas=True):
    monkeypatch.setattr(subs_letras, "_buscar_letra", lambda c, t, log=None: {"fuente": "LRCLIB"} if encontradas else None)
    monkeypatch.setattr(subs_letras, "_letra_texto_final", lambda r, c, t: ("letra", ".lrc" if t else ".txt", False))


def test_es_una_cancion_baja_la_letra(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    _letras(monkeypatch)
    av = AvisosSubs("letra")
    trabajo_subs(av, tmp_path).correr()
    assert os.listdir(tmp_path / "subs") == ["Yo - Canción.txt"] and any("LRCLIB" in l for l in av.logs)


def test_letra_sin_tiempos_lo_avisa(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    _letras(monkeypatch)
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path, modo="letra", con_tiempos=True).correr()
    assert "sin versión con tiempos" in av.estados[-1] and os.listdir(tmp_path / "subs") == ["Yo - Canción.lrc"]


def test_letra_que_no_se_encuentra(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    _letras(monkeypatch, encontradas=False)
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path, modo="letra").correr()
    assert av.estados[-1] == "Terminado: no se encontró la letra (0/1)."


def test_spotify_no_tiene_subtitulos(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: {**_video(opciones=()), "spotify": True})
    _letras(monkeypatch)
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path).correr()
    assert any("Spotify no tiene subtítulos" in l for l in av.logs) and len(os.listdir(tmp_path / "subs")) == 1


def _lista(n=3):
    entradas = [{"url": f"u{i}", "titulo": f"V{i}"} for i in range(n)]
    return {"url": "https://y.com/v", "spotify": False, "playlist": True, "info": None, "opciones": [], "entradas": entradas,
            "canciones": [{"titulo": f"C{i}", "artista": "Yo", "lista": "Disco"} for i in range(n)], "titulo": "Disco"}


def test_lista_elige_idiomas_una_vez_y_guarda_en_subcarpeta(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _lista())
    otro = ("Español (Latinoamérica)", "es-419", "subtitles", False)
    videos = {"u0": _video("V0"), "u1": _video("V1", (otro,)), "u2": _video("V2", (OP_EN,))}
    monkeypatch.setattr(subs_letras, "analizar_video", lambda u, sin_listas=False: videos[u])
    av = AvisosSubs([OP_ES])
    t = trabajo_subs(av, tmp_path)
    t.correr()
    assert subs == ["es", "es-419"] and t.carpeta_salida.endswith("Subtítulos - Disco")
    assert av.preguntas == ["Lista detectada"] and "2/3 videos" in av.estados[-1] and "1 sin subtítulos" in av.estados[-1]


def test_rechazar_la_lista(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _lista())
    av = AvisosSubs([OP_ES], respuestas=[False])
    trabajo_subs(av, tmp_path).correr()
    assert subs == [] and av.estados[-1] == "Cancelado"


def test_video_dentro_de_una_lista_puede_ser_solo_ese(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: {**_lista(), "video_suelto": "https://y.com/v"})
    monkeypatch.setattr(subs_letras, "analizar_video", lambda _u, sin_listas=False: _video("Solo"))
    av = AvisosSubs([OP_ES], lista=False)
    trabajo_subs(av, tmp_path).correr()
    assert subs == ["es"] and any("Solo este video" in l for l in av.logs)


def test_letras_de_una_lista_larga_preguntan_por_tandas(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _lista(30))
    _letras(monkeypatch)
    av = AvisosSubs([], respuestas=[True, False])
    trabajo_subs(av, tmp_path, modo="letra").correr()
    assert av.preguntas == ["Lista detectada", "Continuar lista"]
    assert len(os.listdir(tmp_path / "subs" / "Letras - Disco")) == 25 and "Detenido: 25/30" in av.estados[-1]


def test_detener_entre_elementos(subs, monkeypatch, tmp_path):
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    av = AvisosSubs([OP_ES, OP_EN])
    t = trabajo_subs(av, tmp_path)
    original = subs_letras.bajar_un_subtitulo

    def _y_detener(*a):
        t.pedir_detener()
        return original(*a)
    monkeypatch.setattr(subs_letras, "bajar_un_subtitulo", _y_detener)
    t.correr()
    assert subs == ["es"] and "Detenido por el usuario: 1/2" in av.estados[-1]


def test_error_al_analizar_se_muestra(subs, monkeypatch, tmp_path):
    def _falla(_u, _l):
        raise RuntimeError("ERROR: Video no disponible")
    monkeypatch.setattr(subs_letras, "analizar", _falla)
    av = AvisosSubs([])
    trabajo_subs(av, tmp_path).correr()
    assert av.estados[-1] == "Video no disponible" and av.logs[-1] == "❌ Video no disponible"


# --- en vivo --------------------------------------------------------------------------
def test_punto_de_corte_busca_el_silencio():
    audio = np.ones(5 * w.WHISPER_SR, dtype=np.float32)
    audio[int(4.5 * w.WHISPER_SR):int(4.6 * w.WHISPER_SR)] = 0
    corte = vivo.punto_de_corte(audio, w.WHISPER_SR, 5)
    assert abs(corte / w.WHISPER_SR - 4.55) < 0.06


def test_punto_de_corte_con_poco_audio():
    audio = np.ones(10, dtype=np.float32)
    assert vivo.punto_de_corte(audio, w.WHISPER_SR, 0.0005) == 10


class PyAudioFalso(types.ModuleType):
    """El micrófono: entrega un tono como si alguien hablara. Nunca toca un micrófono de verdad."""
    paInt16 = 8

    def __init__(self, abre=True):
        super().__init__("pyaudio")
        self.__spec__ = importlib.machinery.ModuleSpec("pyaudio", None)
        self.abre = abre
        self.abiertos = []
        self.cerrado = threading.Event()
        modulo = self

        class _Stream:
            def read(self, n, exception_on_overflow=False):
                time.sleep(n / w.WHISPER_SR / 20)   # 20 veces más rápido que el tiempo real
                return b"\x10\x00" * n

            def stop_stream(self):
                pass

            def close(self):
                modulo.cerrado.set()

        class _PA:
            def open(self, **kw):
                if not modulo.abre:
                    raise OSError("micrófono ocupado")
                modulo.abiertos.append(kw)
                return _Stream()

            def terminate(self):
                pass

        self.PyAudio = _PA


@pytest.fixture
def mic(monkeypatch):
    falso_mic = PyAudioFalso()
    monkeypatch.setitem(sys.modules, "pyaudio", falso_mic)
    return falso_mic


def grabar(g, hasta, limite=8):
    hilo = threading.Thread(target=g.correr, daemon=True)
    hilo.start()
    fin = time.time() + limite
    while time.time() < fin and not hasta():
        time.sleep(0.02)
    g.detener()
    hilo.join(5)
    assert not hilo.is_alive()


def test_en_vivo_escribe_y_se_detiene(falso, mic):
    textos, empezo, estados = [], [], []
    g = vivo.GrabacionEnVivo("small", False, 3, None, al_estado=lambda t, c=None: estados.append(t), al_texto=textos.append,
                             al_empezar=lambda: empezo.append(1))
    grabar(g, lambda: bool(textos))
    assert textos and textos[0] == "Hola   mundo" or textos[0].startswith("Hola")
    assert empezo == [1] and mic.abiertos[0]["input_device_index"] == 3 and mic.abiertos[0]["rate"] == w.WHISPER_SR
    assert mic.cerrado.is_set() and g.terminada.is_set() and g.error is None
    assert "Grabando..." in estados and "(idioma: ES)" in estados[-1]


class ModeloQueDetecta(ModeloFalso):
    """Cada llamada con language=None responde lo que siga en la lista: (idioma, seguridad)."""

    def __init__(self, detecciones):
        super().__init__()
        self.detecciones = list(detecciones)

    def transcribe(self, audio, **kw):
        segmentos, _info = super().transcribe(audio, **kw)
        if kw.get("language"):
            return segmentos, types.SimpleNamespace(language=kw["language"], language_probability=1)
        idioma, seguridad = self.detecciones.pop(0)
        return segmentos, types.SimpleNamespace(language=idioma, language_probability=seguridad)


def idiomas_de_fragmentos(detecciones):
    """Graba un fragmento por detección y devuelve (idioma pedido en cada llamada, estados que se mostraron)."""
    m = ModeloQueDetecta(detecciones)
    modelo.whisper.modelo = m
    estados = []
    g = vivo.GrabacionEnVivo("small", False, None, None, al_estado=lambda t, c=None: estados.append(t))
    idioma = None
    audio = np.zeros(10, dtype=np.float32)
    for _ in detecciones:
        _texto, idioma = g._transcribir(audio, idioma)
    modelo.whisper.modelo = None
    return [kw.get("language") for _a, kw in m.llamadas], estados, idioma


def test_en_vivo_cambia_de_idioma_cuando_cambias_de_idioma():
    pedidos, estados, final = idiomas_de_fragmentos([("en", 0.99), ("en", 0.97), ("es", 0.95), ("es", 0.98)])
    assert pedidos == [None, None, None, None]      # cada fragmento se detecta por su cuenta
    assert estados == ["Grabando... (idioma: EN)", "Grabando... (idioma: ES)"] and final == "es"


def test_en_vivo_un_fragmento_dudoso_no_cambia_el_idioma():
    pedidos, estados, final = idiomas_de_fragmentos([("es", 0.98), ("nn", 0.42), ("en", 0.65), ("es", 0.99)])
    # Lo dudoso se vuelve a pedir con el idioma que venía, sin avisar de ningún cambio
    assert pedidos == [None, None, "es", None, "es", None]
    assert estados == ["Grabando... (idioma: ES)"] and final == "es"


def test_en_vivo_con_un_idioma_elegido_no_detecta_nada(falso):
    g = vivo.GrabacionEnVivo("small", False, None, "es")
    modelo.whisper.modelo = falso
    _texto, idioma = g._transcribir(np.zeros(10, dtype=np.float32), "es")
    assert idioma == "es" and [kw["language"] for _a, kw in falso.llamadas] == ["es"]


def test_en_vivo_ignora_el_silencio_con_vad(falso, mic):
    textos = []
    g = vivo.GrabacionEnVivo("small", False, None, None, al_texto=textos.append)
    grabar(g, lambda: bool(textos))
    assert falso.llamadas[0][1]["vad_filter"] is True and falso.llamadas[0][1]["beam_size"] == 2


def test_lo_ultimo_que_se_dijo_tambien_se_transcribe(falso, mic):
    textos = []
    g = vivo.GrabacionEnVivo("small", False, None, "es", al_texto=textos.append)
    grabar(g, lambda: bool(mic.abiertos) and (time.sleep(0.1) is None), limite=2)
    # Se detuvo antes de juntar un fragmento completo y aun así quedó texto
    assert textos and len(falso.llamadas) == 1


def test_microfono_ocupado_lo_dice(falso, monkeypatch):
    m = PyAudioFalso(abre=False)
    monkeypatch.setitem(sys.modules, "pyaudio", m)
    g = vivo.GrabacionEnVivo("small", False, None, None)
    g.correr()
    assert "micrófono ocupado" in g.error and g.terminada.is_set()


def test_en_cpu_los_modelos_grandes_bajan_a_small(falso, mic, monkeypatch):
    monkeypatch.setattr(modelo.whisper, "dispositivo", lambda _g: "cpu")
    pedidos, sistema, cambios = [], [], []
    original = modelo.whisper.asegurar
    monkeypatch.setattr(modelo.whisper, "asegurar", lambda raw, *a, **k: (pedidos.append(raw), original(raw, *a, **k))[1])
    g = vivo.GrabacionEnVivo("large (Lento - GPU Potente)", False, None, "es", al_sistema=sistema.append, al_modelo=cambios.append)
    grabar(g, lambda: bool(pedidos), limite=1)
    assert pedidos == ["small"] and cambios == ["small"] and "CPU detectada" in sistema[0]


def test_detener_durante_la_carga_del_modelo(mic, monkeypatch):
    def _asegurar(*_a, debe_parar=None, **_k):
        raise InterruptedError()
    monkeypatch.setattr(modelo.whisper, "asegurar", _asegurar)
    estados = []
    g = vivo.GrabacionEnVivo("small", False, None, None, al_estado=lambda t, c=None: estados.append(t))
    g.correr()
    assert estados == ["Cancelado"] and mic.abiertos == [] and g.error is None


def test_listar_microfonos_limpia_los_nombres(monkeypatch):
    class _PA:
        def get_default_input_device_info(self):
            return {"name": "MicrÃ³fono (USB)"}

        def get_host_api_info_by_index(self, _i):
            return {"deviceCount": 4}

        def get_device_info_by_host_api_device_index(self, _a, i):
            return [{"name": "Microsoft Sound Mapper - Input", "maxInputChannels": 2},
                    {"name": "MicrÃ³fono (USB)", "maxInputChannels": 1},
                    {"name": "MicrÃ³fono (USB)", "maxInputChannels": 1},
                    {"name": "Altavoces", "maxInputChannels": 0}][i]

        def terminate(self):
            pass
    monkeypatch.setitem(sys.modules, "pyaudio", types.SimpleNamespace(PyAudio=_PA))
    assert vivo.listar_microfonos() == {"Predeterminado - Micrófono (USB)": 0, "Micrófono (USB)": 1, "Micrófono (USB) (2)": 2}


def test_listar_microfonos_sin_pyaudio_no_rompe(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyaudio", None)
    assert vivo.listar_microfonos() == {"Default (Sistema)": None}


# --- con Whisper de verdad ----------------------------------------------------------------
def _modelo_mas_chico():
    for tamano in ("tiny", "base"):
        if modelo._en_disco(tamano, modelo.ruta_local(tamano)):
            return tamano
    pytest.skip("No hay un modelo de Whisper descargado")


def test_whisper_de_verdad_en_cpu(copia, ctx):
    ruta = copia(VOZ)
    try:
        op = archivos.OpcionesTranscripcion(modelo=_modelo_mas_chico(), usar_gpu=False, formato=".srt (Subtítulos)")
        ok, msg, tiempos = archivos.transcribir(ruta, op, ctx)
        assert ok, msg
        texto = open(os.path.splitext(ruta)[0] + ".srt", encoding="utf-8").read()
        assert " --> " in texto and len(texto) > 50
    finally:
        modelo.whisper.descargar()


# --- la página, sin mostrar ventanas -------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch, tmp_path):
    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base, transcripcion as m
    from deus_machina.ui.paginas.transcripcion import enlaces, vivo as pvivo
    from deus_machina.ui.tema import motor as tema
    guardado = {}
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos = []
    p.reportes = []
    p.guardado = guardado
    monkeypatch.setattr(base, "mostrar_resumen", lambda _v, report, *_a: p.reportes.append(report))
    monkeypatch.setattr(enlaces, "advertir", lambda _v, titulo, texto: p.avisos.append((titulo, texto)))
    monkeypatch.setattr(pvivo, "informar", lambda _v, titulo, texto: p.avisos.append((titulo, texto)))
    monkeypatch.setattr(pvivo, "error", lambda _v, titulo, texto: p.avisos.append((titulo, texto)))
    p.vivo._mics = {"Micrófono": 7}
    p.vivo._mics_detectados = True
    p.vivo.c_mic.clear()
    p.vivo.c_mic.addItem("Micrófono")
    yield p
    p.detener_todo()


def test_las_pestanas_cambian_contenido_y_panel(pagina):
    pagina.tabs.fijar("En Vivo", emitir=True)
    assert pagina.pila.currentWidget() is pagina.vivo and pagina.pila_paneles.currentWidget() is pagina.vivo.panel.widget


def test_soltar_archivos_vuelve_a_la_pestana_archivos(pagina, copia):
    pagina.tabs.fijar("En Vivo", emitir=True)
    pagina.recibir_archivos([copia(MUSICA)])
    assert pagina.pila.currentWidget() is pagina.archivos and len(pagina.archivos.lista.rutas()) == 1


@pytest.mark.parametrize("activa,color,encendida", [(True, "#2cc985", True), (True, "#f1c40f", True), (True, "gray", False),
                                                    (True, "#c92c2c", False), (False, "#c92c2c", False)])
def test_la_gpu_se_enciende_sola_si_es_recomendada(pagina, activa, color, encendida):
    pagina._poner_gpu(activa, "RTX X", color)
    for f in pagina._formularios:
        assert f.usar_gpu() is encendida and f.sw_gpu.isEnabled() is activa and f.lbl_gpu.text() == "RTX X"


def test_modo_rapido_es_uno_solo_y_se_recuerda(pagina):
    pagina.op_archivos.chk_rapido.setChecked(True)
    assert pagina.op_enlaces.rapido() and pagina.guardado["trans_rapido"] is True
    pagina.op_enlaces.chk_rapido.setChecked(False)
    assert not pagina.op_archivos.rapido() and pagina.guardado["trans_rapido"] is False


def test_el_formulario_entrega_lo_elegido(pagina):
    f = pagina.op_archivos
    f.c_idioma.setCurrentText("Japonés")
    f.c_formato.setCurrentText(".vtt (Web Video)")
    f.chk_traducir.setChecked(True)
    assert (f.idioma(), f.formato(), f.tarea()) == ("ja", ".vtt (Web Video)", "translate")
    assert f.modelo() == "small (Recomendado)" and pagina.op_vivo.modelo() == "small (Equilibrado)"
    assert pagina.op_vivo.c_formato is None


def test_lote_de_archivos_con_reloj_y_reporte(pagina, falso, qtbot, copia):
    from deus_machina.ui.actividad import actividad
    ruta = copia(MUSICA)
    pagina.recibir_archivos([ruta])
    pagina.archivos.iniciar()
    assert not pagina.op_archivos.isEnabled() and pagina.trabajos_en_curso() == ["Transcripción (1 archivo)"]
    qtbot.waitUntil(lambda: pagina.archivos.control.lote is None, timeout=30000)
    panel = pagina.archivos.panel
    assert panel.lbl_estado.text() == "Completado" and panel.lbl_reloj.text().startswith("Total: ")
    assert pagina.reportes[0] == ["01 audio.mp3: ✅ OK"] and pagina.op_archivos.isEnabled()
    assert os.path.exists(os.path.splitext(ruta)[0] + ".txt")
    assert actividad.recientes[0]["modulo"] == "transcripcion" and actividad.recientes[0]["estado"] == "ok"


def test_saltar_un_archivo(pagina, falso, qtbot, copia):
    def _saltar(_s):
        from deus_machina.ui.puente import en_ui_espera
        en_ui_espera(pagina.archivos.saltar)
    falso.al_segmento = _saltar
    pagina.recibir_archivos([copia(MUSICA)])
    pagina.archivos.iniciar()
    qtbot.waitUntil(lambda: pagina.archivos.control.lote is None, timeout=30000)
    assert pagina.reportes[0] == ["01 audio.mp3: SALTADO"]


def test_enlace_vacio_u_ocupado_avisan(pagina):
    pagina.enlaces.iniciar()
    assert pagina.avisos[-1][0] == "URL vacía" and pagina.enlaces.trabajo is None


def test_enlace_de_principio_a_fin(pagina, enlace, qtbot, monkeypatch, tmp_path):
    from deus_machina.ui.actividad import actividad
    pestana = pagina.enlaces
    pestana.destino.seg.fijar("Elegir otra…")
    pestana.destino._ruta = str(tmp_path / "salida")
    pestana.enlace.campo.setText("https://x.com/v")
    pestana.iniciar()
    assert pestana.enlace.texto() == "" and pagina.trabajos_en_curso() == ["Transcripción de YouTube"]
    pestana.iniciar()
    assert pagina.avisos[-1][0] == "Ocupado"
    qtbot.waitUntil(lambda: pestana.trabajo is None, timeout=30000)
    assert pestana.panel.lbl_estado.text() == "¡Transcripción completada!"
    assert pestana.panel.lbl_reloj.text().startswith("Total: ") and "Guardado en" in pestana.registro.texto()
    assert os.listdir(tmp_path / "salida") and actividad.recientes[0]["carpeta"] == str(tmp_path / "salida")
    assert pestana.opciones.isEnabled() and pestana.panel.btn_iniciar.isEnabled()


def test_cancelar_enlace_mientras_espera_turno(pagina, enlace, qtbot):
    from deus_machina.servicios.ia import carril_ia
    tomado, soltar = threading.Event(), threading.Event()

    def _otro():
        with carril_ia.turno("ocr", "Extracción de texto"):
            tomado.set()
            soltar.wait(20)
    threading.Thread(target=_otro, daemon=True).start()
    assert tomado.wait(5)
    pestana = pagina.enlaces
    try:
        pestana.enlace.campo.setText("https://x.com/v")
        pestana.iniciar()
        qtbot.waitUntil(lambda: "Esperando a que termine Extracción" in pestana.panel.lbl_estado.text(), timeout=5000)
        pestana.cancelar()
        qtbot.waitUntil(lambda: pestana.trabajo is None, timeout=5000)
    finally:
        soltar.set()
    assert pestana.panel.lbl_estado.text() == "Cancelado antes de empezar"


def test_pestana_subtitulos_de_principio_a_fin(pagina, subs, monkeypatch, qtbot, tmp_path):
    from deus_machina.ui.paginas.transcripcion import subtitulos as ps
    monkeypatch.setattr(subs_letras, "analizar", lambda _u, _l: _video())
    monkeypatch.setattr(ps, "dialogo_listas", lambda *_a, **k: ([[OP_ES]], False))
    pestana = pagina.subtitulos
    pestana.destino.seg.fijar("Elegir otra…")
    pestana.destino._ruta = str(tmp_path / "s")
    pestana.c_formato.setCurrentText(".vtt (Web Video)")
    pestana.enlace.campo.setText("https://y.com/v")
    pestana.iniciar()
    assert pestana.trabajo.p.formato == ".vtt" and pagina.trabajos_en_curso() == ["Subtítulos y letras"]
    qtbot.waitUntil(lambda: pestana.trabajo is None, timeout=15000)
    assert subs == ["es"] and "Terminado" in pestana.panel.lbl_estado.text() and "✅" in pestana.registro.texto()


def test_subtitulos_sin_enlace_lo_pide(pagina):
    pagina.subtitulos.iniciar()
    assert pagina.subtitulos.panel.lbl_estado.text() == "Pega un enlace primero."


def test_colores_se_recuerdan(pagina):
    pagina.subtitulos.colores.fijar("Persona 1, 2…", emitir=True)
    assert pagina.guardado["subs_colores"] == "persona"


def test_cambiar_entre_subtitulos_y_letra(pagina):
    pagina.subtitulos.modo.fijar("Letra de canción", emitir=True)
    assert pagina.subtitulos.pila.currentIndex() == 1


def test_elegir_idiomas_devuelve_lo_de_la_ventana(pagina, monkeypatch):
    from deus_machina.ui.paginas.transcripcion import subtitulos as ps
    for respuesta, esperado in ((([[OP_ES]], False), [OP_ES]), (("letra", False), "letra"), ((None, False), [])):
        monkeypatch.setattr(ps, "dialogo_listas", lambda *_a, r=respuesta, **k: r)
        assert pagina.subtitulos._elegir_idiomas("Título", None, []) == esperado


def test_grabar_de_principio_a_fin(pagina, falso, mic, qtbot):
    from deus_machina.ui.actividad import actividad
    pestana = pagina.vivo
    pestana.alternar()
    assert pestana.panel.btn_iniciar.text() == "DETENER" and not pagina.op_vivo.isEnabled()
    assert pagina.trabajos_en_curso() == ["Transcripción en vivo (grabando)"]
    qtbot.waitUntil(lambda: bool(pestana.texto.toPlainText()), timeout=10000)
    assert mic.abiertos[0]["input_device_index"] == 7 and pestana._timer.isActive()
    pestana.alternar()
    assert not pestana.panel.btn_iniciar.isEnabled()
    qtbot.waitUntil(lambda: pestana.grabacion is None, timeout=10000)
    assert pestana.panel.btn_iniciar.text() == "INICIAR GRABACIÓN" and pestana.panel.btn_iniciar.isEnabled()
    assert pestana.panel.lbl_estado.text() == "Listo (modelo en memoria)" and pagina.op_vivo.isEnabled()
    assert actividad.recientes[0]["titulo"] == "Transcripción en vivo"


def test_error_del_microfono_se_ve(pagina, falso, monkeypatch, qtbot):
    monkeypatch.setitem(sys.modules, "pyaudio", PyAudioFalso(abre=False))
    pestana = pagina.vivo
    pestana.alternar()
    qtbot.waitUntil(lambda: pestana.grabacion is None, timeout=10000)
    assert "No se pudo abrir el micrófono" in pestana.panel.lbl_estado.text()


def test_inactividad_pregunta_y_se_puede_seguir(pagina, qtbot):
    from deus_machina.ui.paginas.transcripcion.vivo import _DialogoInactividad
    seguir, agotar = [], []
    d = _DialogoInactividad(None, lambda: seguir.append(1), lambda: agotar.append(1))
    qtbot.addWidget(d)
    assert d.lbl.text() == "Cierre automático en: 120s"
    d._quedan = 1
    d._tic()
    assert agotar == [1] and seguir == []


def test_la_inactividad_detiene_la_grabacion_y_avisa(pagina, falso, mic, qtbot, monkeypatch):
    pestana = pagina.vivo
    pestana.alternar()
    qtbot.waitUntil(lambda: pestana._t0 is not None, timeout=10000)
    pestana._ultimo_chequeo = time.time() - 1000
    pestana._tic()
    assert pestana._dialogo is not None
    pestana._dialogo._quedan = 1
    pestana._dialogo._tic()
    qtbot.waitUntil(lambda: pestana.grabacion is None, timeout=10000)
    assert pagina.avisos[-1][0] == "Tiempo agotado"


def test_guardar_lo_grabado(pagina, monkeypatch, tmp_path):
    from deus_machina.ui.paginas.transcripcion import vivo as pv
    ruta = tmp_path / "t.txt"
    monkeypatch.setattr(pv.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(ruta), ""))
    pagina.vivo.guardar()
    assert not ruta.exists()
    pagina.vivo.texto.setPlainText("hola mundo")
    pagina.vivo.guardar()
    assert ruta.read_text(encoding="utf-8") == "hola mundo"


def test_detectar_microfonos_conserva_el_elegido(pagina):
    pagina.vivo._poner_microfonos({"A": 1, "Micrófono": 7, "B": 2})
    assert pagina.vivo.c_mic.currentText() == "Micrófono" and pagina.vivo.c_mic.count() == 3
    pagina.vivo._poner_microfonos({})
    assert pagina.vivo.c_mic.currentText() == "No detectado"


def test_la_guia_de_modelos_se_arma(pagina, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from deus_machina.ui.dialogos import ayuda_modelos
    vistas = []
    monkeypatch.setattr(QDialog, "exec", lambda d: vistas.append(d.windowTitle()))
    ayuda_modelos.abrir(None)
    assert vistas == ["¿Cuál modelo elegir?"]


def test_abrir_la_pagina_no_carga_librerias_pesadas():
    codigo = "import sys; import deus_machina.ui.paginas.transcripcion; print(' '.join(sorted(sys.modules)))"
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=raiz, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stderr
    cargados = {m.split(".")[0] for m in r.stdout.split()}
    assert not cargados & {"numpy", "faster_whisper", "ctranslate2", "yt_dlp", "pyaudio", "cv2"}, cargados


# --- todo el lote en un solo archivo y varios enlaces ----------------------------------
def test_archivos_unidos_en_un_solo_srt(falso, copia, ctx, tmp_path):
    from deus_machina.servicios.archivo_unico import ArchivoUnico
    unir = ArchivoUnico("Transcripciones unidas", ".srt")
    op = archivos.OpcionesTranscripcion(formato=".srt (Subtítulos)", unir=unir)
    a = copia(MUSICA)
    b = str(tmp_path / "otro.mp3")
    shutil.copy2(a, b)
    for ruta in (a, b):
        ok, msg, _t = archivos.transcribir(ruta, op, ctx)
        assert ok and msg == "✅ LISTO (ES) · agregado al archivo único"
    assert sorted(f for f in os.listdir(tmp_path) if f.endswith(".srt")) == [os.path.basename(unir.ruta)]
    texto = open(unir.ruta, encoding="utf-8").read()
    bloques = texto.strip().split("\n\n")
    assert [x.split("\n")[0] for x in bloques] == ["1", "2", "3", "4"]
    # El segundo archivo empieza donde termina el primero (unos 42 s de audio)
    inicio = bloques[2].split("\n")[1].split(" --> ")[0]
    assert inicio.startswith("00:00:4") and bloques[2].endswith("Hola")


def test_el_formulario_da_el_archivo_unico_del_formato_elegido(pagina):
    f = pagina.op_archivos
    assert f.archivo_unico("X") is None
    f.chk_unir.setChecked(True)
    f.c_formato.setCurrentText(".vtt (Web Video)")
    assert f.archivo_unico("X").extension == ".vtt" and pagina.guardado["trans_unir"] is True
    assert pagina.op_vivo.chk_unir is None and not pagina.op_enlaces.chk_unir.isChecked()
    pagina.op_enlaces.chk_unir.setChecked(True)
    assert pagina.guardado["yt_trans_unir"] is True


def test_varios_enlaces_uno_tras_otro(enlace, tmp_path):
    t = enlace(["https://www.youtube.com/watch?v=a", "https://www.youtube.com/watch?v=b"])
    t.correr()
    assert sorted(os.listdir(tmp_path / "salida")) == ["Título_ raro_1.txt", "Título_ raro_2.txt"]
    assert t.guardados == 2 and t.av.estados[-1] == "Terminado: 2 de 2 enlaces"
    assert any("Enlace 2/2" in l for l in t.av.logs) and not any(os.path.exists(b) for b in t.bajados)


def test_si_un_enlace_falla_se_sigue_con_el_siguiente(enlace, monkeypatch, tmp_path):
    original = desde_web.TrabajoEnlace._bajar_audio

    def _bajar(self, url):
        if url.endswith("=malo"):
            raise RuntimeError("Video privado")
        return original(self, url)
    monkeypatch.setattr(desde_web.TrabajoEnlace, "_bajar_audio", _bajar)
    t = enlace(["https://www.youtube.com/watch?v=malo", "https://www.youtube.com/watch?v=b"])
    t.correr()
    assert os.listdir(tmp_path / "salida") == ["Título_ raro_1.txt"]
    assert t.av.estados[-1] == "Terminado: 1 de 2 enlaces" and any("Sin transcripción: enlace 1." in l for l in t.av.logs)


def test_cancelar_corta_la_lista_de_enlaces(enlace, falso, tmp_path):
    t = enlace(["https://y.com/1", "https://y.com/2", "https://y.com/3"])
    falso.al_segmento = lambda _s: t.cancelar()
    t.correr()
    assert t.av.estados[-1] == desde_web.CANCELADO and len(t.bajados) == 1


def test_varios_enlaces_unidos_en_un_solo_archivo(enlace, monkeypatch, tmp_path):
    from deus_machina.servicios.archivo_unico import ArchivoUnico
    unir = ArchivoUnico("Transcripciones YT unidas", ".txt")
    t = enlace(["https://www.youtube.com/watch?v=a", "https://www.youtube.com/playlist?list=PL1"], unir=unir)
    monkeypatch.setattr(t, "_intentar_lista", lambda _u, _l: t._lista([{"url": "u1", "title": "Uno"}], "Mi lista") or True)
    t.correr()
    assert os.listdir(tmp_path / "salida") == [os.path.basename(unir.ruta)]     # sin subcarpeta de la lista
    texto = open(unir.ruta, encoding="utf-8").read()
    assert "Título: raro/1" in texto and "\nUno\n" in texto and texto.count("Hola mundo") == 2
    assert t.carpeta_salida == str(tmp_path / "salida") and any("Todo quedó en" in l for l in t.av.logs)


def test_la_pestana_abre_la_ventana_de_varios_enlaces(pagina, monkeypatch):
    from deus_machina.ui.paginas.transcripcion import enlaces
    arrancados = []
    monkeypatch.setattr(enlaces, "pedir_enlaces", lambda *_a, **_k: ["https://y.com/1", "https://y.com/2"])
    monkeypatch.setattr(pagina.enlaces, "_arrancar", arrancados.append)
    pagina.enlaces.iniciar_varios()
    monkeypatch.setattr(enlaces, "pedir_enlaces", lambda *_a, **_k: ["https://y.com/solo"])
    pagina.enlaces.iniciar_varios()
    monkeypatch.setattr(enlaces, "pedir_enlaces", lambda *_a, **_k: None)
    pagina.enlaces.iniciar_varios()
    assert arrancados == [["https://y.com/1", "https://y.com/2"], "https://y.com/solo"]
