"""Descargas: cola, conversión con FFmpeg real, flujo de cada tarea (sin red) y la página."""
import contextlib
import os
import shutil
import subprocess
import sys
import threading
import time
import types

import pytest

from deus_machina.servicios.descargas import actualizar_ytdlp, bajar_spotify, bajar_video, caratula, cola, preferencias, tarea
from deus_machina.servicios.descargas.tarea import AvisosTarea, ConfigDescarga, GestorDescargas

from conftest import codec_audio, codec_video, ffprobe

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

VIDEO = "video de prueba.mp4"
AUDIO = "01 audio.mp3"
IMAGEN = "imagen.jpg"


class Registro:
    """Junta lo que una tarea le avisa a la interfaz."""

    def __init__(self):
        self.titulos, self.estados, self.progresos, self.decisiones = [], [], [], []
        self.pausable = True
        self.al_decidir = None

    def avisos(self):
        return AvisosTarea(titulo=self.titulos.append, estado_=lambda t, c=None: self.estados.append(t),
                           progreso_=self.progresos.append, pausable=lambda si: setattr(self, "pausable", si),
                           decision=self._decision)

    def _decision(self, mensaje):
        self.decisiones.append(mensaje)
        if self.al_decidir and mensaje:
            self.al_decidir()


def esperar(cond, limite=15):
    fin = time.time() + limite
    while time.time() < fin:
        if cond():
            return True
        time.sleep(0.02)
    return False


# --- la cola ---------------------------------------------------------------------------
class TareaCola:
    def __init__(self):
        self.av = AvisosTarea()
        self.turno = None
        self.parar = False
        self.estados = []
        self.av.estado_ = lambda t, c=None: self.estados.append(t)

    def detenida(self, _hilo=None):
        return self.parar


def test_cola_deja_bajar_hasta_el_maximo_en_orden():
    c = cola.ColaDescargas(maximo=2)
    tareas = [TareaCola() for _ in range(3)]
    turnos = {}

    def _tomar(i):
        turnos[i] = c.tomar(tareas[i])

    hilos = [threading.Thread(target=_tomar, args=(i,), daemon=True) for i in range(3)]
    for h in hilos:
        h.start()
        time.sleep(0.05)
    assert esperar(lambda: len(turnos) == 2) and 2 not in turnos
    assert esperar(lambda: "En cola (#1)" in tareas[2].estados)
    c.soltar(turnos[0])
    assert esperar(lambda: 2 in turnos)
    assert tareas[2].turno is turnos[2]


def test_soltar_de_mas_no_hace_nada():
    c = cola.ColaDescargas(maximo=1)
    turno = c.tomar(TareaCola())
    c.soltar(turno)
    c.soltar(turno)
    c.soltar(None)
    c.tomar(TareaCola())


def test_salir_de_la_cola_si_se_cancela_mientras_espera():
    c = cola.ColaDescargas(maximo=1)
    ocupada = c.tomar(TareaCola())
    t = TareaCola()
    errores = []

    def _tomar():
        try:
            c.tomar(t)
        except cola._YtDetenido as e:
            errores.append(e)

    h = threading.Thread(target=_tomar, daemon=True)
    h.start()
    assert esperar(lambda: t.estados == ["En cola (#1)"])
    t.parar = True
    c.despertar()
    h.join(3)
    assert errores and not h.is_alive()
    c.soltar(ocupada)
    assert c.tomar(TareaCola()) is not None         # no dejó su lugar trabado


def test_limpieza_de_temporales_viejos_solo_toca_los_de_la_app(tmp_path):
    uuid_ok = "temp_12345678-1234-1234-1234-123456789abc"
    (tmp_path / uuid_ok).mkdir()
    (tmp_path / "Mi lista" / "_tmp_12345678_3").mkdir(parents=True)
    (tmp_path / "Mi lista" / "_sp_tmp_12345678").mkdir()
    (tmp_path / "temp_mio").mkdir()
    reciente = tmp_path / "temp_abcdef12-1234-1234-1234-123456789abc"
    reciente.mkdir()
    viejo = time.time() - 3600
    for ruta in (tmp_path / uuid_ok, tmp_path / "Mi lista" / "_tmp_12345678_3", tmp_path / "Mi lista" / "_sp_tmp_12345678",
                 tmp_path / "temp_mio"):
        os.utime(ruta, (viejo, viejo))
    cola.limpiar_temporales_viejos(str(tmp_path))
    assert not (tmp_path / uuid_ok).exists() and not (tmp_path / "Mi lista" / "_tmp_12345678_3").exists()
    assert not (tmp_path / "Mi lista" / "_sp_tmp_12345678").exists()
    assert (tmp_path / "temp_mio").exists() and reciente.exists() and (tmp_path / "Mi lista").exists()


# --- preferencias ----------------------------------------------------------------------
@pytest.fixture
def cfg_falsa(monkeypatch):
    from deus_machina.nucleo import config
    datos = {}
    monkeypatch.setattr(config, "leer", lambda: dict(datos))
    monkeypatch.setattr(config, "guardar", lambda **k: datos.update(k))
    return datos


def test_preferencias_por_defecto(cfg_falsa):
    p = preferencias.leer()
    assert (p.codec, p.pistas, p.subs, p.letras, p.avisar_spotify, p.metadatos) == ("h264", "original", "no", False, True, False)
    assert p.subs_cfg() is None and p.resumen() == "Ahora: H.264 · audio original · sin subtítulos"


def test_preferencias_de_versiones_anteriores(cfg_falsa):
    cfg_falsa.update(yt_codec="auto", yt_audio_pistas="todas", yt_subs=True, yt_subs_idiomas="no-existe")
    p = preferencias.leer()
    assert (p.codec, p.pistas, p.subs) == ("h264", "original", "ambos")


def test_guardar_conserva_el_ultimo_idioma_de_subtitulos(cfg_falsa):
    preferencias.guardar(preferencias.Preferencias(codec="h265", pistas="es", subs="en", letras=True, avisar_spotify=False))
    assert cfg_falsa == {"yt_codec": "h265", "yt_audio_pistas": "es", "yt_subs": True, "yt_subs_idiomas": "en", "yt_letras": True,
                         "ocultar_aviso_spotify": True, "yt_sponsorblock": "no", "yt_capitulos": False}
    p = preferencias.leer()
    assert p.resumen() == "Ahora: H.265 · audio en español · subtítulos EN · con letra"
    preferencias.guardar(preferencias.Preferencias(subs="no"))
    assert cfg_falsa["yt_subs"] is False and cfg_falsa["yt_subs_idiomas"] == "en"


# --- metadatos y carátula --------------------------------------------------------------
def test_metadatos_de_cancion_de_youtube():
    info = {"extractor_key": "Youtube", "track": "La fin", "artist": "Nacho Vegas", "album": "Disco", "track_number": 3, "title": "x",
            "upload_date": "20200101", "release_year": 2011,
            "thumbnails": [{"url": "http://a/16x9", "width": 1280, "height": 720}, {"url": "http://a/1x1", "width": 544, "height": 544}]}
    m = caratula.armar_metadatos(info, "fallback", "https://music.youtube.com/watch?v=1")
    assert m == {"title": "La fin", "artist": "Nacho Vegas", "album": "Disco", "track": "3", "date": "2011",
                 "_thumbnail": "http://a/1x1", "_is_music": True}


def test_musica_sin_fecha_de_lanzamiento_no_usa_la_de_subida():
    assert caratula.anio_de({"upload_date": "20200101"}, True) == ""
    assert caratula.anio_de({"upload_date": "20200101"}, False) == "2020"


def test_tiktok_con_cancion_de_fondo_no_es_musica():
    info = {"extractor_key": "TikTok", "track": "sonido", "artist": "x", "title": "Mi video", "uploader": "yo",
            "thumbnail": "http://t/o.jpg", "upload_date": "20240505"}
    m = caratula.armar_metadatos(info, "Mi video", "https://tiktok.com/x")
    assert m == {"title": "Mi video", "artist": "yo", "date": "2024", "_thumbnail": "http://t/o.jpg", "_is_music": False}


def test_miniatura_sin_medidas_usa_la_pista_de_la_url():
    info = {"thumbnails": [{"url": "http://g/x=w120-h90"}, {"url": "http://g/x=w544-h544"}, {"url": "http://g/x=w226-h226"}]}
    assert caratula.mejor_miniatura(info, True) == "http://g/x=w544-h544"
    assert caratula.mejor_miniatura({"thumbnails": [{"url": "a", "width": 10, "height": 10}, {"url": "b", "width": 20, "height": 20}]}) == "b"
    assert caratula.mejor_miniatura({}) == ""


# --- conversión con FFmpeg de verdad -----------------------------------------------------
@pytest.fixture
def bajada(tmp_path, muestra):
    """temp_dir con un archivo 'bajado' y la tarea mínima que usa convertir()."""
    def _crear(nombre):
        temp = tmp_path / "temp"
        temp.mkdir(exist_ok=True)
        shutil.copy2(muestra(nombre), temp / nombre)
        return str(temp), types.SimpleNamespace(process_handle=None, nota=lambda _t: None, av=AvisosTarea())
    return _crear


def _convertir(bajada, tmp_path, entrada, ext, modo, contenedor, modo_audio="original", **kw):
    temp, t = bajada(entrada)
    final = str(tmp_path / f"final.{ext}")
    kw.setdefault("debe_abortar", lambda: False)
    ok = caratula.convertir(t=t, temp_dir=temp, final_path=final, ext_final=ext, modo=modo, contenedor=contenedor,
                            modo_audio=modo_audio, embed_meta=kw.pop("embed_meta", False), meta=kw.pop("meta", {}), **kw)
    return ok, final


@pytest.mark.parametrize("contenedor,modo_audio,codec", [("MP3", "original", "mp3"), ("MP3", "light", "mp3"), ("M4A", "standard", "aac"),
                                                         ("OPUS", "optimized", "opus"), ("WAV", "original", "pcm_s16le")])
def test_audio_a_cada_contenedor(bajada, tmp_path, contenedor, modo_audio, codec):
    ok, final = _convertir(bajada, tmp_path, AUDIO, contenedor.lower(), "Audio", contenedor, modo_audio)
    assert ok and codec_audio(final) == codec


def test_audio_ligero_es_mono_y_liviano(bajada, tmp_path):
    ok, final = _convertir(bajada, tmp_path, AUDIO, "mp3", "Audio", "MP3", "light")
    assert ok and ffprobe(final, "-select_streams", "a:0", "-show_entries", "stream=channels") == "1"


def test_m4a_con_aac_se_copia_sin_recodificar(bajada, tmp_path):
    avances = []
    ok, final = _convertir(bajada, tmp_path, VIDEO, "m4a", "Audio", "M4A", "original", al_avance=lambda f, copia: avances.append(copia))
    assert ok and codec_audio(final) == "aac" and (not avances or avances[-1] is True)


def test_video_mp4_copia_el_video(bajada, tmp_path):
    origen = codec_video(bajada(VIDEO)[0] + os.sep + VIDEO)
    ok, final = _convertir(bajada, tmp_path, VIDEO, "mp4", "Video", "MP4")
    assert ok and codec_video(final) == origen and codec_audio(final) == "aac"


def test_video_mkv(bajada, tmp_path):
    ok, final = _convertir(bajada, tmp_path, VIDEO, "mkv", "Video", "MKV")
    assert ok and ffprobe(final, "-show_entries", "format=format_name").startswith("matroska")


def test_metadatos_de_texto(bajada, tmp_path):
    ok, final = _convertir(bajada, tmp_path, AUDIO, "mp3", "Audio", "MP3", embed_meta=True, meta={"title": "Título", "artist": "Yo", "_is_music": True})
    assert ok and ffprobe(final, "-show_entries", "format_tags=title") == "Título"


@pytest.mark.parametrize("ext,contenedor,modo,entrada", [("mp3", "MP3", "Audio", AUDIO), ("m4a", "M4A", "Audio", AUDIO), ("mp4", "MP4", "Video", VIDEO),
                                                         ("mkv", "MKV", "Video", VIDEO), ("opus", "OPUS", "Audio", AUDIO)])
def test_caratula_real_en_cada_formato(bajada, tmp_path, muestra, monkeypatch, ext, contenedor, modo, entrada):
    def _bajar(url, destino, recorte_cuadrado=False):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", muestra(IMAGEN), "-frames:v", "1", "-vf", "scale=64:64", destino], check=True)
        return True
    monkeypatch.setattr(caratula, "bajar_miniatura", _bajar)
    notas = []
    temp, t = bajada(entrada)
    t.nota = notas.append
    final = str(tmp_path / f"final.{ext}")
    ok = caratula.convertir(t=t, temp_dir=temp, final_path=final, ext_final=ext, modo=modo, contenedor=contenedor, modo_audio="original",
                            embed_meta=True, meta={"title": "T", "_thumbnail": "http://x/y.jpg"}, debe_abortar=lambda: False)
    assert ok and notas == [] and os.path.getsize(final) > 0
    if ext == "opus":
        from mutagen.oggopus import OggOpus
        assert OggOpus(final).get("metadata_block_picture")
    elif ext == "mkv":
        assert "cover.jpg" in subprocess.run(["ffprobe", "-v", "error", "-show_streams", final], capture_output=True, text=True,
                                             encoding="utf-8", errors="replace").stdout
    else:
        assert "attached_pic=1" in subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream_disposition=attached_pic", final],
                                                  capture_output=True, text=True).stdout.replace(" ", "")


def test_caratula_que_falla_no_rompe_y_deja_nota(bajada, tmp_path, monkeypatch):
    monkeypatch.setattr(caratula, "bajar_miniatura", lambda *_a, **_k: False)
    notas = []
    temp, t = bajada(AUDIO)
    t.nota = notas.append
    final = str(tmp_path / "final.mp3")
    assert caratula.convertir(t=t, temp_dir=temp, final_path=final, ext_final="mp3", modo="Audio", contenedor="MP3", modo_audio="original",
                              embed_meta=True, meta={"_thumbnail": "x"}, debe_abortar=lambda: False)
    assert notas == [" · sin carátula"] and os.path.exists(final)


def test_cancelar_a_media_conversion_no_deja_nada_en_destino(bajada, tmp_path):
    ok, final = _convertir(bajada, tmp_path, VIDEO, "mp3", "Audio", "MP3", debe_abortar=lambda: True)
    assert ok is False and not os.path.exists(final)
    assert not [f for f in os.listdir(tmp_path / "temp") if f.startswith("_dmt_salida")]


def test_sin_archivo_bajado_lo_dice(tmp_path):
    with pytest.raises(Exception, match="Archivo no encontrado"):
        caratula.convertir(t=types.SimpleNamespace(), temp_dir=str(tmp_path), final_path="x", ext_final="mp3", modo="Audio", contenedor="MP3",
                           modo_audio="original", embed_meta=False, meta={}, debe_abortar=lambda: False)


def test_etiqueta_de_letra_mp3_y_mp4(copia):
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4
    mp3, mp4 = copia(AUDIO), copia(VIDEO)
    assert caratula.etiquetar_letra(mp3, "mp3", "la la la") and ID3(mp3).getall("USLT")[0].text == "la la la"
    assert caratula.etiquetar_letra(mp4, "mp4", "la la la") and MP4(mp4)["\xa9lyr"] == ["la la la"]
    assert caratula.etiquetar_letra(mp3, "wav", "x") is False


# --- ayudas de bajar_video ----------------------------------------------------------------
@pytest.mark.parametrize("calidad,alto", [("Max 4K", 2160), ("Max 2K", 1440), ("Max 1080p", 1080), ("Max 720p", 720), ("Max 480p", 480)])
def test_alto_de_cada_calidad(calidad, alto):
    assert bajar_video.alto_de(calidad) == alto


@pytest.mark.parametrize("calidad,modo", [("Original", "original"), ("Optimizado", "optimized"), ("Estándar", "standard"), ("Ligero (Solo Voz)", "light")])
def test_modo_audio_de_cada_calidad(calidad, modo):
    assert bajar_video.modo_audio_de(calidad) == modo


def test_es_lista_real():
    assert bajar_video.es_lista_real("https://y/watch?v=a") == ("", False)
    assert bajar_video.es_lista_real("https://y/watch?v=a&list=PL1") == ("PL1", False)
    assert bajar_video.es_lista_real("https://y/watch?v=a&list=RDa") == ("", True)
    assert bajar_video.es_lista_real("https://y/watch?v=a&list=PL1&start_radio=1") == ("", True)


def test_medir_existente(copia):
    assert bajar_video.medir_existente(copia(VIDEO), "video") > 0
    assert bajar_video.medir_existente(copia(AUDIO), "audio") > 0
    assert bajar_video.medir_existente("no-existe.mp4", "video") == 0


def test_duracion_real(copia):
    assert abs(bajar_video.duracion_real(copia(AUDIO)) - 42) < 2


def test_avisa_si_dura_distinto(tmp_path, copia, monkeypatch):
    notas = []
    t = types.SimpleNamespace(nota=notas.append)
    (tmp_path / "x.part").write_bytes(b"1")
    copia(AUDIO)
    bajar_video._revisar_duracion(t, str(tmp_path), 42)
    assert notas == []
    bajar_video._revisar_duracion(t, str(tmp_path), 100)
    assert "YouTube dice 100 s" in notas[0]


def test_hook_corta_si_se_pauso():
    t = types.SimpleNamespace(cancel_flag=True, status=tarea.PAUSADA, vigente=lambda _h: True)
    with pytest.raises(Exception, match="Detenido"):
        bajar_video._hook_progreso(t, {"status": "downloading"})


def test_hook_avisa_solo_cuando_cambia_el_porcentaje():
    r = Registro()
    t = types.SimpleNamespace(cancel_flag=False, status=tarea.EN_CURSO, vigente=lambda _h: True, av=r.avisos(), ult_pct=None)
    for bytes_ in (100, 101, 102, 500):
        bajar_video._hook_progreso(t, {"status": "downloading", "total_bytes": 1000, "downloaded_bytes": bytes_})
    assert r.estados == ["Bajando: 10%", "Bajando: 50%"]
    bajar_video._hook_progreso(t, {"status": "finished"})
    assert r.progresos[-1] == 0.99 and t.ult_pct is None


@pytest.mark.parametrize("error,esperado", [
    ("Sign in to confirm you're not a bot", "YouTube bloqueó — se requieren cookies"),
    ("getaddrinfo failed", "Sin Internet (DNS)"),
    ("Read timed out", "Conexión inestable"),
    ("Unsupported URL: x", "URL no válida"),
    ("otra cosa", "Error: otra cosa"),
])
def test_mensajes_de_error(error, esperado):
    t = types.SimpleNamespace(reintentos=0)
    assert bajar_video._mensaje_de_error(t, error, None) == esperado


def test_yt_dlp_viejo_se_actualiza_una_sola_vez():
    actualizaciones, arranques = [], []
    r = Registro()
    t = types.SimpleNamespace(reintentos=0, av=r.avisos(), status=tarea.CON_ERROR, arrancar=lambda: arranques.append(1),
                              gestor=types.SimpleNamespace(actualizador=types.SimpleNamespace(actualizar_y_esperar=lambda: actualizaciones.append(1))))
    assert bajar_video._mensaje_de_error(t, "nsig extraction failed", None) is None
    assert actualizaciones == [1] and arranques == [1] and t.status == tarea.EN_CURSO
    assert bajar_video._mensaje_de_error(t, "nsig extraction failed", None).startswith("Error tras actualizar")
    assert arranques == [1]


# --- el flujo de una descarga, con yt-dlp sustituido --------------------------------------
class Sitio:
    """Lo que devolvería el sitio: qué info entrega y qué 'baja' (copia una muestra)."""

    def __init__(self, muestra, archivo=VIDEO, titulo="Mi Video: raro"):
        self.muestra = muestra
        self.archivo = archivo
        self.info = {"title": titulo, "extractor_key": "Youtube", "duration": 0}
        self.lista = None
        self.bajadas = []
        self.falla = None
        self.al_bajar = None
        self.preguntas = []
        self.respuestas = []

    def extraer(self, opts, url, debe_parar, crudo_out=None, solo_audio=False, aviso=None):
        if debe_parar():
            raise cola._YtDetenido("x")
        return self.lista if opts.get("extract_flat") else dict(self.info)

    def bajar(self, t, _ydl, url, _crudo, carpeta=None, duracion=None):
        self.bajadas.append(url)
        if self.al_bajar:
            self.al_bajar(t)
        if self.falla:
            raise Exception(self.falla)
        destino = os.path.join(carpeta, f"bajado{os.path.splitext(self.archivo)[1]}")
        shutil.copy2(self.muestra(self.archivo), destino)

    def preguntar(self, titulo, _texto):
        self.preguntas.append(titulo)
        return self.respuestas.pop(0) if self.respuestas else True


@pytest.fixture
def sitio(monkeypatch, muestra):
    muestra(VIDEO), muestra(AUDIO)      # sin ellas se salta aquí: dentro del hilo de la descarga sería un fallo
    s = Sitio(muestra)
    monkeypatch.setattr(bajar_video, "extraer_info", s.extraer)
    monkeypatch.setattr(bajar_video, "_bajar", s.bajar)
    monkeypatch.setattr(bajar_video, "_yt_ydl", lambda opts, codec=None: contextlib.nullcontext(types.SimpleNamespace(opts=opts, params=opts)))
    monkeypatch.setattr(bajar_video, "_yt_capturar_info", lambda _y: {})
    monkeypatch.setattr(bajar_video, "asegurar_deno_disponible", lambda status_cb=None: True)
    monkeypatch.setattr(bajar_video, "_esperar_entre_items", lambda *_a, **_k: None)
    return s


def correr(sitio, tmp_path, url="https://x.com/v", registro=None, **cfg):
    r = registro or Registro()
    gestor = GestorDescargas(preguntar=sitio.preguntar)
    config = ConfigDescarga(url=url, carpeta=str(tmp_path / "salida"), **cfg)
    t = gestor.agregar(config, r.avisos())
    t.thread.join(40)
    assert not t.thread.is_alive()
    return t, r


def carpetas_temporales(tmp_path):
    return [d for _r, ds, _f in os.walk(tmp_path / "salida") for d in ds if d.startswith(("temp_", "_tmp_", "_sp_tmp_"))]


def test_video_llega_con_nombre_seguro_y_borra_lo_temporal(sitio, tmp_path):
    t, r = correr(sitio, tmp_path, calidad="Max 720p")
    assert t.status == tarea.TERMINADA and r.estados[-1] == "Terminado"
    assert os.listdir(tmp_path / "salida") == ["Mi Video raro.mp4"]
    assert r.titulos == ["Mi Video raro"] and carpetas_temporales(tmp_path) == []
    assert t.gestor.temporales == [] and not r.pausable


def test_audio_a_mp3(sitio, tmp_path):
    sitio.archivo = AUDIO
    t, _r = correr(sitio, tmp_path, modo="Audio", calidad="Estándar", contenedor="MP3")
    final = tmp_path / "salida" / "Mi Video raro.mp3"
    assert t.status == tarea.TERMINADA and codec_audio(str(final)) == "mp3"


def test_la_nota_llega_al_estado_final(sitio, tmp_path):
    sitio.info["extractor_key"] = "Youtube"
    t, r = correr(sitio, tmp_path, pistas="es")
    assert r.estados[-1] == "Terminado · solo había audio original"


def test_titulo_que_queda_vacio_usa_uno_generado(sitio, tmp_path):
    sitio.info["title"] = '"?*'
    t, _r = correr(sitio, tmp_path)
    assert os.listdir(tmp_path / "salida") == [f"Video_{t.id[:8]}.mp4"]


def test_video_que_ya_existe_con_la_misma_altura_se_omite(sitio, tmp_path, monkeypatch):
    (tmp_path / "salida").mkdir()
    (tmp_path / "salida" / "Mi Video raro.mp4").write_bytes(b"x")
    monkeypatch.setattr(bajar_video, "medir_existente", lambda *_a: 2160)
    t, r = correr(sitio, tmp_path)
    assert t.status == tarea.OMITIDA and r.estados[-1] == "Ya existe (2160p)." and sitio.bajadas == []
    assert carpetas_temporales(tmp_path) == []


@pytest.mark.parametrize("calidad,kbps,omite", [("Ligero (Solo Voz)", 64, True), ("Ligero (Solo Voz)", 128, False), ("Estándar", 128, True),
                                                ("Estándar", 320, False), ("Original", 256, True), ("Optimizado", 128, False)])
def test_audio_que_ya_existe_segun_el_modo(sitio, tmp_path, monkeypatch, calidad, kbps, omite):
    sitio.archivo = AUDIO
    (tmp_path / "salida").mkdir()
    (tmp_path / "salida" / "Mi Video raro.mp3").write_bytes(b"x")
    monkeypatch.setattr(bajar_video, "medir_existente", lambda *_a: kbps * 1000)
    r = Registro()
    t_ref = {}
    r.al_decidir = lambda: t_ref["t"].responder("no")
    gestor = GestorDescargas()
    t = gestor.crear(ConfigDescarga(url="https://x.com/v", carpeta=str(tmp_path / "salida"), modo="Audio", calidad=calidad, contenedor="MP3"), r.avisos())
    t_ref["t"] = t
    t.arrancar()
    t.thread.join(30)
    if omite:
        assert t.status == tarea.OMITIDA
    else:
        assert t.status == tarea.TERMINADA and r.estados[-1] == "Saltado por usuario." and "¿Reemplazar" in r.decisiones[0]


def test_reemplazar_el_que_existe_si_se_responde_que_si(sitio, tmp_path, monkeypatch):
    (tmp_path / "salida").mkdir()
    viejo = tmp_path / "salida" / "Mi Video raro.mp4"
    viejo.write_bytes(b"viejo")
    monkeypatch.setattr(bajar_video, "medir_existente", lambda *_a: 480)
    r = Registro()
    gestor = GestorDescargas()
    t = gestor.crear(ConfigDescarga(url="https://x.com/v", carpeta=str(tmp_path / "salida"), calidad="Max 1080p"), r.avisos())
    r.al_decidir = lambda: t.responder("yes")
    t.arrancar()
    t.thread.join(40)
    assert t.status == tarea.TERMINADA and viejo.stat().st_size > 100
    assert r.decisiones == ["Existe (480p). ¿Reemplazar con 1080p?", None] and sitio.bajadas


def test_error_de_descarga_queda_en_la_fila(sitio, tmp_path):
    sitio.falla = "Unsupported URL: nada"
    t, r = correr(sitio, tmp_path)
    assert t.status == tarea.CON_ERROR and r.estados[-1] == "URL no válida" and carpetas_temporales(tmp_path) == []


def test_pausar_conserva_lo_temporal_y_reanudar_termina(sitio, tmp_path):
    bajando, seguir = threading.Event(), threading.Event()
    primera = []

    def _al_bajar(t):
        if not primera:
            primera.append(1)
            with open(os.path.join(tarea.carpeta_temporal(t), "video.part"), "w") as f:
                f.write("a medias")
            bajando.set()
            seguir.wait(10)
            raise Exception("Detenido por usuario")     # lo que hace el hook de yt-dlp al pausar

    sitio.al_bajar = _al_bajar
    r = Registro()
    gestor = GestorDescargas()
    t = gestor.agregar(ConfigDescarga(url="https://x.com/v", carpeta=str(tmp_path / "salida")), r.avisos())
    assert bajando.wait(10)
    gestor.pausar_o_reanudar(t.id)
    hilo = t.thread
    seguir.set()
    hilo.join(10)
    temp = tarea.carpeta_temporal(t)
    assert t.status == tarea.PAUSADA and os.path.exists(os.path.join(temp, "video.part")) and "Pausado" in r.estados
    assert temp in gestor.temporales

    gestor.pausar_o_reanudar(t.id)
    assert t.thread is not hilo
    t.thread.join(40)
    assert t.status == tarea.TERMINADA and os.listdir(tmp_path / "salida") == ["Mi Video raro.mp4"]
    assert not os.path.exists(temp) and gestor.temporales == []


def test_cancelar_mata_el_proceso_y_borra_lo_temporal(sitio, tmp_path):
    bajando, seguir = threading.Event(), threading.Event()

    def _al_bajar(t):
        bajando.set()
        seguir.wait(10)
        raise Exception("Detenido por usuario")

    sitio.al_bajar = _al_bajar
    gestor = GestorDescargas()
    t = gestor.agregar(ConfigDescarga(url="https://x.com/v", carpeta=str(tmp_path / "salida")))
    assert bajando.wait(10)
    gestor.cancelar(t.id)
    assert t.id not in gestor.tareas and t.status == tarea.CANCELADA
    seguir.set()
    t.thread.join(10)
    assert carpetas_temporales(tmp_path) == []


def test_cancelar_una_pausada_borra_su_carpeta(tmp_path):
    gestor = GestorDescargas()
    t = gestor.crear(ConfigDescarga(url="https://x.com/v", carpeta=str(tmp_path)))
    t.status = tarea.PAUSADA
    temp = tarea.carpeta_temporal(t)
    os.makedirs(temp)
    gestor.temporales.append(temp)
    gestor.cancelar(t.id)
    assert esperar(lambda: not os.path.exists(temp)) and gestor.temporales == []


def test_quitar_terminadas_deja_las_activas(tmp_path):
    gestor = GestorDescargas()
    estados = [tarea.TERMINADA, tarea.CON_ERROR, tarea.OMITIDA, tarea.EN_CURSO, tarea.PAUSADA]
    tareas_ = [gestor.crear(ConfigDescarga(url="u", carpeta=str(tmp_path))) for _ in estados]
    for t, s in zip(tareas_, estados):
        t.status = s
    assert set(gestor.quitar_terminadas()) == {t.id for t in tareas_[:3]}
    assert set(gestor.tareas) == {t.id for t in tareas_[3:]} and gestor.activas() == 1


def test_cerrar_la_app_borra_lo_que_quedo_a_medias(tmp_path):
    gestor = GestorDescargas()
    t = gestor.crear(ConfigDescarga(url="u", carpeta=str(tmp_path)))
    temp = tmp_path / "temp_x"
    temp.mkdir()
    gestor.temporales.append(str(temp))
    matados = []
    t.process_handle = types.SimpleNamespace(kill=lambda: matados.append(1))
    gestor.detener_todo()
    assert matados == [1] and not temp.exists() and t.cancel_flag


# --- listas -------------------------------------------------------------------------------
LISTA = "https://www.youtube.com/watch?v=a&list=PL1"


def _entradas(n):
    return [{"url": f"https://y/{i}", "title": f"Video {i}"} for i in range(n)]


def test_lista_guarda_en_su_subcarpeta_y_salta_los_que_existen(sitio, tmp_path):
    sitio.lista = {"title": "Mi: Lista", "entries": _entradas(3) + [None, {"title": "sin url"}]}
    (tmp_path / "salida" / "Mi Lista").mkdir(parents=True)
    (tmp_path / "salida" / "Mi Lista" / "Video 1.mp4").write_bytes(b"x")
    t, r = correr(sitio, tmp_path, url=LISTA)
    assert sitio.preguntas == ["Playlist detectada"] and t.status == tarea.TERMINADA
    assert sorted(os.listdir(tmp_path / "salida" / "Mi Lista")) == ["Video 0.mp4", "Video 1.mp4", "Video 2.mp4"]
    assert sitio.bajadas == ["https://y/0", "https://y/2"] and carpetas_temporales(tmp_path) == []
    assert "3/4 videos" in r.estados[-1] and r.titulos[-1] == "Mi Lista  (3/4)"


def test_rechazar_la_lista_no_baja_nada(sitio, tmp_path):
    sitio.lista = {"title": "L", "entries": _entradas(2)}
    sitio.respuestas = [False]
    t, r = correr(sitio, tmp_path, url=LISTA)
    assert t.status == tarea.TERMINADA and r.estados[-1] == "Cancelado por usuario." and sitio.bajadas == []


def test_lista_larga_pregunta_cada_50(sitio, tmp_path):
    sitio.lista = {"title": "L", "entries": _entradas(60)}
    sitio.archivo = AUDIO
    sitio.respuestas = [True, False]
    t, r = correr(sitio, tmp_path, url=LISTA, modo="Audio", calidad="Ligero (Solo Voz)", contenedor="WAV")
    assert sitio.preguntas == ["Playlist detectada", "Continuar playlist"] and len(sitio.bajadas) == 50
    assert r.estados[-1] == "Detenido por usuario (50/60)"


def test_elemento_que_falla_no_detiene_la_lista(sitio, tmp_path):
    sitio.lista = {"title": "L", "entries": _entradas(2)}
    original = sitio.bajar

    def _bajar(t, ydl, url, crudo, carpeta=None, duracion=None):
        if url.endswith("/0"):
            raise Exception("privado")
        original(t, ydl, url, crudo, carpeta, duracion)
    bajar_video._bajar = _bajar
    t, r = correr(sitio, tmp_path, url=LISTA)
    assert t.status == tarea.TERMINADA and "1/2 videos" in r.estados[-1]


def test_si_la_lista_no_se_lee_se_baja_el_video(sitio, tmp_path, monkeypatch):
    original = sitio.extraer

    def _extraer(opts, *a, **k):
        if opts.get("extract_flat"):
            raise RuntimeError("lista privada")
        return original(opts, *a, **k)
    monkeypatch.setattr(bajar_video, "extraer_info", _extraer)
    t, _r = correr(sitio, tmp_path, url=LISTA)
    assert t.status == tarea.TERMINADA and sitio.preguntas == [] and sitio.bajadas == [LISTA]


# --- Preguntarme ---------------------------------------------------------------------------
INFO_DOBLADO = {"title": "V", "formats": [
    {"vcodec": "none", "acodec": "aac", "language": "en", "language_preference": 10},
    {"vcodec": "none", "acodec": "aac", "language": "es", "language_preference": -1}],
    "subtitles": {"es": [{"name": "Español"}], "en": [{"name": "English"}], "live_chat": [{}]}}


def _tarea_elegir(devuelve):
    llamadas = []

    def _elegir(*args):
        llamadas.append(args)
        return devuelve.pop(0)
    gestor = GestorDescargas(elegir_opciones=_elegir)
    return gestor.crear(ConfigDescarga(url="u")), llamadas


def test_preguntar_pistas_y_subtitulos():
    t, llamadas = _tarea_elegir([(["es"], True), (["en"], True)])
    assert bajar_video.preguntar_pistas_subs(t, INFO_DOBLADO, "Video", "preguntar", "preguntar", lista=True) == (["es"], ["en"])
    assert llamadas[0][0] == "Pistas de audio" and llamadas[1][0] == "Subtítulos"
    assert llamadas[0][4][0][2] is True and llamadas[0][4][0][1] == "en"     # la original, marcada
    # El resto de la lista usa lo mismo sin volver a preguntar
    assert bajar_video.preguntar_pistas_subs(t, INFO_DOBLADO, "Video", "preguntar", "preguntar", lista=True) == (["es"], ["en"])
    assert len(llamadas) == 2 and t.gestor.subs_ultimos == {"en"}


def test_cancelar_la_pregunta_no_corta_la_descarga():
    t, _ = _tarea_elegir([(None, False), (None, False)])
    assert bajar_video.preguntar_pistas_subs(t, INFO_DOBLADO, "Video", "preguntar", "preguntar") == ("original", None)


def test_con_una_sola_pista_ni_se_pregunta():
    t, llamadas = _tarea_elegir([])
    info = {"formats": [{"vcodec": "none", "acodec": "aac", "language": "es"}], "subtitles": {}}
    assert bajar_video.preguntar_pistas_subs(t, info, "Video", "preguntar", "preguntar") == ("original", None) and llamadas == []


def test_tiktok_no_ofrece_subtitulos():
    t, llamadas = _tarea_elegir([])
    info = {"extractor_key": "TikTok", "subtitles": {"es": [{}]}}
    assert bajar_video.preguntar_pistas_subs(t, info, "Video", "original", "preguntar") == ("original", None) and llamadas == []


def test_los_subtitulos_no_impiden_el_video(tmp_path, monkeypatch):
    class _Falla:
        def __init__(self, _o):
            pass

        def __enter__(self):
            raise RuntimeError("HTTP 429")

        def __exit__(self, *_a):
            return False
    monkeypatch.setattr(bajar_video, "yt_dlp", types.SimpleNamespace(YoutubeDL=_Falla))
    assert bajar_video.bajar_subtitulos("https://y", str(tmp_path), "n", "es") == 0
    assert bajar_video.bajar_subtitulos("https://www.tiktok.com/x", str(tmp_path), "n", "es") == 0
    assert bajar_video.bajar_subtitulos("https://y", str(tmp_path), "n", "es", info={"subtitles": {"fr": []}}) == 0


# --- Spotify -------------------------------------------------------------------------------
class ProcesoFalso:
    def __init__(self, lineas):
        self.stdout = iter(lineas)
        self.returncode = 0

    def wait(self):
        return 0

    def kill(self):
        pass


@pytest.fixture
def spoti(monkeypatch):
    s = types.SimpleNamespace(canciones=[], comandos=[], lineas=["Yo - A: Downloading\n", "1/1 complete\n"], preguntas=[], respuestas=[])

    def _popen(cmd, **_k):
        s.comandos.append(cmd)
        return ProcesoFalso(list(s.lineas))

    def _preguntar(titulo, _t):
        s.preguntas.append(titulo)
        return s.respuestas.pop(0) if s.respuestas else True

    s.preguntar = _preguntar
    monkeypatch.setattr(bajar_spotify, "asegurar_spotdl_disponible", lambda status_cb=None: True)
    monkeypatch.setattr(bajar_spotify, "asegurar_deno_disponible", lambda status_cb=None: True)
    monkeypatch.setattr(bajar_spotify, "_spotdl_listar", lambda *_a, **_k: s.canciones)
    monkeypatch.setattr(bajar_spotify.subprocess, "Popen", _popen)
    return s


def correr_spotify(spoti, tmp_path, url="https://open.spotify.com/track/1", **cfg):
    r = Registro()
    gestor = GestorDescargas(preguntar=spoti.preguntar)
    t = gestor.agregar(ConfigDescarga(url=url, carpeta=str(tmp_path / "salida"), modo="Audio", calidad=cfg.pop("calidad", "Original"),
                                      contenedor=cfg.pop("contenedor", "MP3")), r.avisos())
    t.thread.join(20)
    assert not t.thread.is_alive()
    return t, r


def test_spotify_una_cancion(spoti, tmp_path):
    spoti.canciones = [{"name": "A", "artist": "Yo", "url": "https://open.spotify.com/track/1"}]
    t, r = correr_spotify(spoti, tmp_path)
    assert t.es_spotify and t.status == tarea.TERMINADA and r.titulos == ["Yo - A"] and spoti.preguntas == []
    assert r.estados[-1] == "1/1 descargadas" and "(1/1) Descargando: Yo - A" in r.estados
    cmd = spoti.comandos[0]
    assert "https://open.spotify.com/track/1" in cmd and cmd[cmd.index("--format") + 1] == "mp3" and cmd[cmd.index("--bitrate") + 1] == "disable"
    assert carpetas_temporales(tmp_path) == []


@pytest.mark.parametrize("calidad,contenedor,bitrate,formato", [("Optimizado", "MP3", "192k", "mp3"), ("Estándar", "OPUS", "128k", "opus"),
                                                                ("Ligero (Solo Voz)", "M4A", "64k", "m4a"), ("Max 4K", "MP4", "disable", "m4a")])
def test_spotify_respeta_formato_y_calidad(spoti, tmp_path, calidad, contenedor, bitrate, formato):
    spoti.canciones = [{"name": "A", "artist": "Yo"}]
    correr_spotify(spoti, tmp_path, calidad=calidad, contenedor=contenedor)
    cmd = spoti.comandos[0]
    assert cmd[cmd.index("--bitrate") + 1] == bitrate and cmd[cmd.index("--format") + 1] == formato and "Yo - A" in cmd


def test_spotify_album_pregunta_y_usa_subcarpeta(spoti, tmp_path):
    spoti.canciones = [{"name": f"C{i}", "artist": "Yo", "album_name": "Disco"} for i in range(3)]
    spoti.lineas = ["3/3 complete\n"]
    t, r = correr_spotify(spoti, tmp_path, url="https://open.spotify.com/album/1")
    assert spoti.preguntas == ["Album de Spotify detectada"] and os.path.isdir(tmp_path / "salida" / "Album - Disco")
    assert r.estados[-1] == "3/3 descargadas" and r.titulos[0] == "Album - Disco  (0/3)"


def test_spotify_rechazado(spoti, tmp_path):
    spoti.canciones = [{"name": "A"}, {"name": "B"}]
    spoti.respuestas = [False]
    t, r = correr_spotify(spoti, tmp_path, url="https://open.spotify.com/playlist/1")
    assert r.estados[-1] == "Cancelado por usuario." and spoti.comandos == [] and carpetas_temporales(tmp_path) == []


def test_spotify_lote_de_50_y_pregunta(spoti, tmp_path):
    spoti.canciones = [{"name": f"C{i}", "artist": "Yo", "list_name": "PL"} for i in range(60)]
    spoti.lineas = ["50/50 complete\n"]
    spoti.respuestas = [True, False]
    t, r = correr_spotify(spoti, tmp_path, url="https://open.spotify.com/playlist/1")
    assert len(spoti.comandos) == 1 and spoti.preguntas[-1] == "Continuar descarga de Spotify"
    assert r.estados[-1] == "Detenido por usuario (50/60)"


def test_spotify_sin_lista_usa_la_url_directo(spoti, tmp_path):
    spoti.canciones = []
    t, r = correr_spotify(spoti, tmp_path)
    assert r.estados[-1] == "1/1 descargadas" and "https://open.spotify.com/track/1" in spoti.comandos[0]


def test_spotify_error_al_bajar_no_dice_que_termino_bien(spoti, tmp_path):
    spoti.canciones = [{"name": "A", "artist": "Yo"}]
    spoti.lineas = ["AudioProviderError: Unable to download API page\n", "1/1 complete\n"]
    t, r = correr_spotify(spoti, tmp_path)
    assert t.status == tarea.CON_ERROR and r.estados[-1].startswith("No se pudo descargar: AudioProviderError")


def test_spotify_cuenta_solo_lo_que_bajo(spoti, tmp_path):
    spoti.canciones = [{"name": f"C{i}", "artist": "Yo"} for i in range(3)]
    spoti.lineas = ["LookupError: No results found for song: Yo - C1\n", "3/3 complete\n"]
    t, r = correr_spotify(spoti, tmp_path, url="https://open.spotify.com/album/1")
    assert t.status == tarea.TERMINADA and r.estados[-1] == "2/3 descargadas  (sin match: 1)"


def test_spotify_ya_existente_no_es_un_error(spoti, tmp_path):
    spoti.canciones = [{"name": "A", "artist": "Yo"}]
    spoti.lineas = ["Skipping Yo - A (file already exists) (duplicate)\n", "1/1 complete\n"]
    _t, r = correr_spotify(spoti, tmp_path)
    assert r.estados[-1] == "1/1 descargadas"


def test_comando_de_spotdl_por_el_lanzador():
    from deus_machina.nucleo.procesos import _DMT_ARG_MODULO, _cmd_modulo_python
    cmd = _cmd_modulo_python("spotdl")
    assert cmd[0] == sys.executable and cmd[1].endswith("Deus_machina_tools.py") and cmd[2:] == [_DMT_ARG_MODULO, "spotdl"]


def test_spotify_sin_coincidencia(spoti, tmp_path):
    spoti.canciones = [{"name": "A", "artist": "Yo"}]
    spoti.lineas = ["No match could be found for Yo - A\n"]
    _t, r = correr_spotify(spoti, tmp_path)
    assert r.estados[-1] == "No se encontró match en YouTube"


def test_spotdl_no_disponible(spoti, tmp_path, monkeypatch):
    monkeypatch.setattr(bajar_spotify, "asegurar_spotdl_disponible", lambda status_cb=None: False)
    t, r = correr_spotify(spoti, tmp_path)
    assert t.status == tarea.CON_ERROR and "spotDL no disponible" in r.estados[-1]


# --- actualizador ------------------------------------------------------------------------
def _pypi(monkeypatch, version="2099.1.1", wheel=b"contenido", sha=None):
    import hashlib
    import io
    import json
    digest = sha or hashlib.sha256(wheel).hexdigest()
    datos = {"info": {"version": version}, "releases": {version: [
        {"packagetype": "bdist_wheel", "filename": "yt_dlp-none-any.whl", "url": "http://w", "digests": {"sha256": digest}}]}}

    class _R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False
    monkeypatch.setattr(actualizar_ytdlp.urllib.request, "urlopen", lambda *_a, **_k: _R(json.dumps(datos).encode()))

    def _bajar(_url, destino):
        with open(destino, "wb") as f:
            f.write(wheel)
    monkeypatch.setattr(actualizar_ytdlp.urllib.request, "urlretrieve", _bajar)
    return datos


def test_verificar_compara_versiones(monkeypatch):
    estados = []
    a = actualizar_ytdlp.ActualizadorYtdlp(al_estado=lambda t, c=None: estados.append(t))
    _pypi(monkeypatch, "2025.1.15")
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: "2025.01.15")
    a.verificar()
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: "2024.12.1")
    a.verificar()
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: None)
    a.verificar()
    assert estados == ["yt-dlp 2025.01.15 (última versión)", "yt-dlp 2024.12.1  →  2025.1.15 disponible", "yt-dlp no detectado. Pulsa para instalar."]


def test_avisa_si_hay_version_nueva(monkeypatch):
    hay, instalada = [], ["2024.12.1"]
    a = actualizar_ytdlp.ActualizadorYtdlp(al_disponible=hay.append)
    _pypi(monkeypatch, "2025.1.15")
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: instalada[0])
    monkeypatch.setattr(actualizar_ytdlp, "_is_frozen_build", lambda: False)
    monkeypatch.setattr(actualizar_ytdlp, "_ytdlp_purgar_modulos", lambda: None)
    monkeypatch.setattr(actualizar_ytdlp.importlib, "import_module", lambda _m: None)
    corrida = types.SimpleNamespace(returncode=1, stderr="falló")
    monkeypatch.setattr(actualizar_ytdlp.subprocess, "run", lambda *_a, **_k: corrida)
    a.verificar()
    assert hay == [True]
    a.actualizar(True)
    assert hay == [True, True]                  # no se pudo instalar: sigue habiendo
    corrida.returncode = 0
    a.actualizar(True)
    assert hay == [True, True, True, False]     # instalada
    instalada[0], hay[:] = "2025.01.15", []
    a.verificar()
    assert hay == [False]

    def _sin_red(*_a, **_k):
        raise OSError("sin red")
    monkeypatch.setattr(actualizar_ytdlp.urllib.request, "urlopen", _sin_red)
    a.verificar()
    a.actualizar(True)
    assert hay == [False]                       # sin red no se sabe: el botón no cambia


def test_verificar_sin_red(monkeypatch):
    estados = []

    def _sin_red(*_a, **_k):
        raise OSError("sin red")
    monkeypatch.setattr(actualizar_ytdlp.urllib.request, "urlopen", _sin_red)
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: "2025.1.1")
    actualizar_ytdlp.ActualizadorYtdlp(al_estado=lambda t, c=None: estados.append(t)).verificar()
    assert "sin red para verificar" in estados[0]


def test_actualizar_si_ya_es_la_ultima_no_instala(monkeypatch):
    _pypi(monkeypatch, "2025.1.1")
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: "2025.1.1")
    corridas = []
    monkeypatch.setattr(actualizar_ytdlp.subprocess, "run", lambda *a, **k: corridas.append(a))
    estados, ocupado = [], []
    a = actualizar_ytdlp.ActualizadorYtdlp(lambda t, c=None: estados.append(t), ocupado.append)
    a.actualizar(False)
    assert "ya es la versión más reciente" in estados[-1] and corridas == [] and ocupado == [True, False] and not a.ocupado


def test_firma_que_no_coincide_no_instala_y_borra(tmp_path):
    destino = tmp_path / "w.whl"
    with pytest.raises(Exception, match="no coincide"):
        import urllib.request as u
        original = u.urlretrieve
        u.urlretrieve = lambda _url, d: open(d, "wb").write(b"alterado")
        try:
            actualizar_ytdlp._bajar_verificado({"url": "http://w", "digests": {"sha256": "abc"}}, str(destino), "yt-dlp")
        finally:
            u.urlretrieve = original
    assert not destino.exists()


def test_sin_firma_publicada_no_se_instala(tmp_path):
    with pytest.raises(Exception, match="no publicó la firma"):
        actualizar_ytdlp._bajar_verificado({"url": "http://w", "digests": {}}, str(tmp_path / "w"), "yt-dlp")


def test_compilado_extrae_el_wheel_verificado(monkeypatch, tmp_path):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("yt_dlp/__init__.py", "x = 1")
    _pypi(monkeypatch, "2099.1.1", wheel=buf.getvalue())
    monkeypatch.setattr(actualizar_ytdlp, "version_local", lambda: "2025.1.1")
    monkeypatch.setattr(actualizar_ytdlp, "_is_frozen_build", lambda: True)
    monkeypatch.setattr(actualizar_ytdlp, "_ytdlp_live_dir", lambda: str(tmp_path))
    monkeypatch.setattr(actualizar_ytdlp, "_ytdlp_purgar_modulos", lambda: None)
    monkeypatch.setattr(actualizar_ytdlp.importlib, "import_module", lambda _m: None)
    ruta_antes = list(sys.path)
    estados = []
    try:
        actualizar_ytdlp.ActualizadorYtdlp(lambda t, c=None: estados.append(t)).actualizar()
    finally:
        sys.path[:] = ruta_antes
    assert (tmp_path / "yt_dlp" / "__init__.py").exists() and not (tmp_path / "_yt_dlp_new.whl").exists()
    assert estados[-1] == "yt-dlp 2099.1.1 activo en esta sesión."


def test_una_descarga_espera_a_la_actualizacion_en_curso():
    a = actualizar_ytdlp.ActualizadorYtdlp()
    a.ocupado = True
    threading.Timer(0.3, lambda: setattr(a, "ocupado", False)).start()
    t0 = time.time()
    a.actualizar_y_esperar()
    assert time.time() - t0 >= 0.25


# --- la página, sin mostrar ventanas -------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch, cfg_falsa, tmp_path, sitio):
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import descargas as m
    from deus_machina.ui.tema import motor as tema
    puente.instalar()
    tema.instalar(qapp)
    monkeypatch.setattr(m, "preguntar", lambda *_a, **_k: True)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p._fijar_carpeta(str(tmp_path / "salida"))
    yield p
    p.detener_todo()


def agregar(p, url="https://x.com/v"):
    p.enlace.campo.setText(url)
    p.agregar()
    return p.modelo.filas[-1]["id"]


def test_cambiar_de_modo_recuerda_el_contenedor_y_reinicia_la_calidad(pagina):
    assert pagina.contenedor.valor() == "MP4" and pagina.c_calidad.currentText() == "Max 4K"
    pagina.contenedor.fijar("MKV", emitir=True)
    pagina.c_calidad.setCurrentText("Max 720p")
    pagina.modo.fijar("Audio", emitir=True)
    assert pagina.contenedor.valor() == "MP3" and pagina.c_calidad.currentText() == "Original"
    pagina.contenedor.fijar("OPUS", emitir=True)
    pagina.modo.fijar("Video", emitir=True)
    assert pagina.contenedor.valor() == "MKV" and pagina.c_calidad.currentText() == "Max 4K"
    pagina.modo.fijar("Audio", emitir=True)
    assert pagina.contenedor.valor() == "OPUS"


def test_metadatos_se_recuerda(pagina, cfg_falsa):
    pagina.chk_meta.setChecked(True)
    assert cfg_falsa["yt_metadatos"] is True


def test_carpeta(pagina, monkeypatch, tmp_path):
    from deus_machina.ui.paginas import descargas as m
    monkeypatch.setattr(m.QFileDialog, "getExistingDirectory", lambda *_a, **_k: str(tmp_path))
    pagina.cambiar_carpeta()
    assert pagina._carpeta == os.path.normpath(str(tmp_path)) and pagina.e_carpeta.isReadOnly()
    pagina.carpeta_defecto()
    assert pagina._carpeta == cola.CARPETA_DEFECTO == pagina.e_carpeta.text()


def test_sin_enlace_no_hace_nada(pagina):
    pagina.agregar()
    assert pagina.modelo.rowCount() == 0 and pagina.pila.currentIndex() == 0


def test_descarga_de_principio_a_fin(pagina, qtbot, tmp_path, sitio, cfg_falsa):
    from deus_machina.ui.actividad import actividad
    cfg_falsa.update(yt_codec="h265", yt_audio_pistas="es", yt_subs=True, yt_subs_idiomas="en", yt_letras=True)
    tid = agregar(pagina)
    assert pagina.enlace.texto() == "" and pagina.pila.currentIndex() == 1
    t = pagina.gestor.tareas[tid]
    assert (t.cfg.codec, t.cfg.pistas, t.cfg.subs, t.cfg.letras) == ("h265", "es", "en", True)
    assert pagina.trabajos_en_curso() == ["1 descarga en YouTube Downloader"]
    qtbot.waitUntil(lambda: t.status == tarea.TERMINADA, timeout=30000)
    qtbot.waitUntil(lambda: "terminadas" in pagina.lbl_resumen.text(), timeout=5000)
    fila = pagina.modelo.fila(tid)
    assert fila["titulo"] == "Mi Video raro" and "Terminado" in fila["estado"] and not fila["pausable"] and not fila["naranja"]
    assert pagina.barra_global.value() == pagina.barra_global.maximum()
    assert actividad.recientes[0]["modulo"] == "descargas" and actividad.recientes[0]["estado"] == "ok"
    assert pagina.trabajos_en_curso() == []
    pagina.limpiar_terminadas()
    assert pagina.modelo.rowCount() == 0 and pagina.pila.currentIndex() == 0 and pagina.lbl_resumen.text() == "Cola vacía"


def test_cancelar_quita_la_fila(pagina, qtbot, sitio):
    from deus_machina.ui.actividad import actividad
    bajando, seguir = threading.Event(), threading.Event()

    def _al_bajar(_t):
        bajando.set()
        seguir.wait(10)
        raise Exception("Detenido por usuario")
    sitio.al_bajar = _al_bajar
    tid = agregar(pagina)
    assert bajando.wait(10)
    pagina.accion_fila("cancelar", tid)
    seguir.set()
    assert pagina.modelo.rowCount() == 0 and tid not in pagina.gestor.tareas
    assert actividad.recientes[0]["estado"] == "cancelado"


def test_el_boton_de_abajo_agrega_y_mientras_baja_cancela(pagina, qtbot, sitio):
    bajando, seguir = threading.Event(), threading.Event()

    def _al_bajar(_t):
        bajando.set()
        seguir.wait(10)
    sitio.al_bajar = _al_bajar
    assert not pagina.b_pie_agregar.isHidden() and pagina.b_pie_cancelar.isHidden()
    pagina.b_pie_agregar.click()                    # sin enlace: avisa y no agrega nada
    assert not pagina.modelo.filas
    pagina.enlace.campo.setText("https://x.com/v")
    pagina.b_pie_agregar.click()
    assert bajando.wait(10) and len(pagina.modelo.filas) == 1 and pagina.enlace.texto() == ""
    qtbot.waitUntil(lambda: pagina.b_pie_agregar.isHidden() and not pagina.b_pie_cancelar.isHidden(), timeout=5000)
    assert not pagina.b_pie_cancelar.isEnabled()    # un doble clic no cancela lo que se acaba de agregar
    qtbot.waitUntil(pagina.b_pie_cancelar.isEnabled, timeout=3000)
    pagina.b_pie_cancelar.click()
    assert not pagina.modelo.filas and not pagina.b_pie_agregar.isHidden()
    seguir.set()


def test_pausar_desde_la_fila(pagina, qtbot, sitio):
    bajando, seguir = threading.Event(), threading.Event()
    primera = []

    def _al_bajar(_t):
        if not primera:
            primera.append(1)
            bajando.set()
            seguir.wait(10)
            raise Exception("Detenido por usuario")
    sitio.al_bajar = _al_bajar
    tid = agregar(pagina)
    assert bajando.wait(10)
    pagina.accion_fila("pausa", tid)
    qtbot.waitUntil(lambda: pagina.modelo.fila(tid)["pausada"], timeout=5000)
    assert pagina.modelo.fila(tid)["estado"] == "Pausado" and "en pausa" in pagina.lbl_resumen.text()
    seguir.set()
    t = pagina.gestor.tareas[tid]
    hilo = t.thread
    hilo.join(10)
    pagina.accion_fila("pausa", tid)
    qtbot.waitUntil(lambda: t.status == tarea.TERMINADA, timeout=30000)
    qtbot.waitUntil(lambda: not pagina.modelo.fila(tid)["pausada"], timeout=5000)


def test_preguntar_si_reemplaza_desde_la_fila(pagina, qtbot, tmp_path, monkeypatch):
    (tmp_path / "salida").mkdir()
    (tmp_path / "salida" / "Mi Video raro.mp4").write_bytes(b"x")
    monkeypatch.setattr(bajar_video, "medir_existente", lambda *_a: 480)
    tid = agregar(pagina)
    qtbot.waitUntil(lambda: bool(pagina.modelo.fila(tid)["decision"]), timeout=10000)
    assert "¿Reemplazar con 2160p?" in pagina.modelo.fila(tid)["decision"]
    pagina.accion_fila("no", tid)
    qtbot.waitUntil(lambda: pagina.gestor.tareas[tid].status == tarea.TERMINADA, timeout=10000)
    qtbot.waitUntil(lambda: pagina.modelo.fila(tid)["decision"] is None, timeout=5000)
    assert pagina.modelo.fila(tid)["estado"] == "Saltado por usuario."


def test_cancelar_todo(pagina, sitio):
    bajando, seguir = threading.Event(), threading.Event()

    def _al_bajar(_t):
        bajando.set()
        seguir.wait(10)
        raise Exception("Detenido por usuario")
    sitio.al_bajar = _al_bajar
    agregar(pagina)
    agregar(pagina, "https://x.com/otro")
    assert bajando.wait(10)
    pagina.cancelar_todo()
    seguir.set()
    assert pagina.modelo.rowCount() == 0 and pagina.gestor.tareas == {}


def test_spotify_avisa_antes(pagina, monkeypatch, spoti):
    from deus_machina.ui.dialogos import config_descargas
    avisos = []
    monkeypatch.setattr(config_descargas, "aviso_spotify", lambda _v: avisos.append(1) or False)
    pagina.enlace.campo.setText("https://open.spotify.com/track/1")
    pagina.agregar()
    assert avisos == [1] and pagina.modelo.rowCount() == 0 and pagina.enlace.texto() != ""


def test_aviso_spotify_se_puede_ocultar(qtbot, qapp, cfg_falsa, monkeypatch):
    from PySide6.QtWidgets import QCheckBox, QDialog, QPushButton

    from deus_machina.ui.dialogos import config_descargas
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)

    def _exec(d):
        d.findChild(QCheckBox).setChecked(True)
        next(b for b in d.findChildren(QPushButton) if b.text() == "Continuar").click()
        return 0
    monkeypatch.setattr(QDialog, "exec", _exec)
    assert config_descargas.aviso_spotify(None) is True and cfg_falsa["ocultar_aviso_spotify"] is True
    assert config_descargas.aviso_spotify(None) is True     # ya no se muestra


def test_panel_de_configuracion_guarda_al_momento(qtbot, qapp, cfg_falsa):
    from deus_machina.ui.dialogos.config_descargas import PanelConfigDescargas
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)
    cfg_falsa.update(yt_codec="h265", yt_subs=True, yt_subs_idiomas="es")
    panel = PanelConfigDescargas()
    qtbot.addWidget(panel)
    assert panel.codec.valor() == "H.265 · más liviano" and panel.subs.valor() == "Español" and panel.spotify.isChecked()
    panel.pistas.fijar("Preguntarme", emitir=True)
    panel.subs.fijar("No", emitir=True)
    panel.letras.setChecked(True)
    panel.spotify.setChecked(False)
    assert cfg_falsa["yt_audio_pistas"] == "preguntar" and cfg_falsa["yt_subs"] is False and cfg_falsa["yt_letras"] is True
    assert cfg_falsa["ocultar_aviso_spotify"] is True and "con letra" in panel.lbl_resumen.text()


def test_la_fila_ofrece_las_acciones_correctas(pagina):
    from PySide6.QtCore import QRect

    from deus_machina.ui.paginas.descargas import _Delegado
    d = _Delegado(pagina)
    rect = QRect(0, 0, 800, 68)
    normal = d._zonas(rect, {"pausable": True, "pausada": False})
    assert [z[0] for z in normal] == ["pausa", "cancelar"] and normal[0][2] == "pausa" and normal[0][4]
    assert d._zonas(rect, {"pausada": True})[0][2] == "play"
    assert not d._zonas(rect, {"pausable": False})[0][4]
    assert [z[0] for z in d._zonas(rect, {"decision": "¿Reemplazar?"})] == ["si", "no"]


def test_la_version_y_el_boton_de_actualizar(pagina):
    pagina._version("yt-dlp 2025.1.1 (última versión)", "#2ecc71")
    assert pagina.lbl_version.text().startswith("yt-dlp 2025.1.1")
    pagina._actualizando(True)
    assert not pagina.b_actualizar.isEnabled()
    pagina._actualizando(False)
    assert pagina.b_actualizar.isEnabled()


def test_el_boton_de_actualizar_se_pone_verde_si_hay_version_nueva(pagina, qapp):
    from deus_machina.ui.tema.tokens import MARCA_RELLENO
    b = pagina.b_actualizar
    b.resize(160, 32)
    orilla = lambda: b.grab().toImage().pixelColor(6, b.height() // 2).name()
    antes = orilla()
    pagina.actualizador.al_disponible(True)
    qapp.processEvents()
    assert orilla() == MARCA_RELLENO and b.text() == "  Actualizar yt-dlp"
    pagina._actualizando(True)
    assert orilla() != MARCA_RELLENO            # apagado mientras trabaja
    pagina._actualizando(False)
    assert orilla() == MARCA_RELLENO
    pagina.actualizador.al_disponible(False)
    qapp.processEvents()
    assert orilla() == antes and b.property("tipo") == "ghost"


def test_abrir_la_pagina_no_carga_librerias_pesadas():
    codigo = "import sys; import deus_machina.ui.paginas.descargas; print(' '.join(sorted(sys.modules)))"
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=raiz, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stderr
    cargados = {m.split(".")[0] for m in r.stdout.split()}
    assert not cargados & {"numpy", "yt_dlp", "faster_whisper", "cv2", "mutagen", "spotdl"}, cargados


def test_varios_enlaces_entran_todos_a_la_cola(pagina, monkeypatch, cfg_falsa):
    from deus_machina.ui.paginas import descargas as m
    from deus_machina.servicios.descargas import tarea
    arrancadas, avisos = [], []
    monkeypatch.setattr(tarea.Tarea, "arrancar", lambda self: arrancadas.append(self.cfg))
    monkeypatch.setattr(m, "aviso", lambda t, *_a, **_k: avisos.append(t))
    monkeypatch.setattr(m, "pedir_enlaces", lambda *_a, **_k: ["https://x.com/1", "https://x.com/2", "https://x.com/3"])
    pagina.modo.fijar("Audio", emitir=True)
    pagina.contenedor.fijar("M4A", emitir=True)
    pagina.agregar_varios()
    assert pagina.modelo.rowCount() == 3 and [c.url for c in arrancadas] == ["https://x.com/1", "https://x.com/2", "https://x.com/3"]
    assert {(c.modo, c.contenedor, c.carpeta) for c in arrancadas} == {("Audio", "M4A", pagina._carpeta)}
    assert avisos == ["3 enlaces en la cola."]


def test_varios_enlaces_spotify_pregunta_una_vez(pagina, monkeypatch, cfg_falsa):
    from deus_machina.ui.paginas import descargas as m
    from deus_machina.servicios.descargas import tarea
    preguntas, arrancadas = [], []
    monkeypatch.setattr(tarea.Tarea, "arrancar", lambda self: arrancadas.append(self.cfg.url))
    monkeypatch.setattr(m, "aviso", lambda *_a, **_k: None)
    monkeypatch.setattr(m.config_descargas, "aviso_spotify", lambda _v: preguntas.append(1) or False)
    monkeypatch.setattr(m, "pedir_enlaces", lambda *_a, **_k: ["https://open.spotify.com/track/1", "https://x.com/2",
                                                                 "https://open.spotify.com/track/3"])
    pagina.agregar_varios()
    assert preguntas == [1] and arrancadas == ["https://x.com/2"]
    monkeypatch.setattr(m, "pedir_enlaces", lambda *_a, **_k: None)
    pagina.agregar_varios()
    assert pagina.modelo.rowCount() == 1


# --- opciones avanzadas: solo un tramo, SponsorBlock y capítulos -----------------------
def test_avanzadas_apagadas_no_agregan_nada():
    from deus_machina.servicios.descargas import avanzadas
    cfg = ConfigDescarga(url="https://x.com/v")
    assert avanzadas.opciones_ytdlp(cfg) == {} and not avanzadas.con_tramo(cfg) and not avanzadas.cambia_la_duracion(cfg)
    assert avanzadas.sufijo_tramo(cfg) == "" and avanzadas.nota_tramo(cfg) == "" and avanzadas.nota_sponsorblock(cfg, {}) == ""


def test_tramo_pide_solo_ese_trozo_y_se_nota_en_el_nombre():
    from deus_machina.servicios.descargas import avanzadas
    cfg = ConfigDescarga(desde=80, hasta=225, sponsorblock="quitar", capitulos=True)
    opts = avanzadas.opciones_ytdlp(cfg)
    assert set(opts) == {"download_ranges"}             # con tramo no van SponsorBlock ni capítulos
    assert [(s["start_time"], s["end_time"]) for s in opts["download_ranges"]({}, None)] == [(80, 225)]
    assert avanzadas.sufijo_tramo(cfg) == " [1.20-3.45]" and avanzadas.nota_tramo(cfg) == " · tramo 1:20 – 3:45"
    # Dos tramos que solo cambian en décimas son dos archivos: antes el segundo se omitía ("Ya existe")
    nombres = [avanzadas.sufijo_tramo(ConfigDescarga(desde=d, hasta=85)) for d in (61, 61.2, 61.4, 61.45)]
    assert nombres == [" [1.01-1.25]", " [1.01,2-1.25]", " [1.01,4-1.25]", " [1.01,45-1.25]"]
    assert avanzadas.nota_tramo(ConfigDescarga(desde=61.2, hasta=85.05)) == " · tramo 1:01.2 – 1:25.05"
    solo_inicio = ConfigDescarga(desde=3723)
    assert avanzadas.sufijo_tramo(solo_inicio) == " [1.02.03-fin]" and avanzadas.nota_tramo(solo_inicio).endswith("– final")
    assert [(s["start_time"], s["end_time"]) for s in avanzadas.opciones_ytdlp(solo_inicio)["download_ranges"]({}, None)] == [(3723, float("inf"))]
    # En una lista el tramo no aplica: quedan las otras opciones
    assert "download_ranges" not in avanzadas.opciones_ytdlp(cfg, con_el_tramo=False)
    assert avanzadas.cambia_la_duracion(cfg)


@pytest.mark.parametrize("modo,quita,con_capitulos", [("quitar", ["sponsor", "selfpromo", "interaction"], False),
                                                      ("quitar_todo", ["sponsor", "selfpromo", "interaction", "intro", "outro", "preview"], False),
                                                      ("marcar", [], True)])
def test_sponsorblock_arma_los_pasos_de_ytdlp(modo, quita, con_capitulos):
    from deus_machina.servicios.descargas import avanzadas
    cfg = ConfigDescarga(sponsorblock=modo)
    pasos = avanzadas.opciones_ytdlp(cfg)["postprocessors"]
    assert pasos[0]["key"] == "SponsorBlock" and pasos[0]["when"] == "after_filter"
    assert pasos[1]["key"] == "ModifyChapters" and pasos[1]["remove_sponsor_segments"] == quita
    assert (pasos[-1]["key"] == "FFmpegMetadata") == con_capitulos
    assert avanzadas.cambia_la_duracion(cfg) == (modo != "marcar")
    # yt-dlp acepta esos pasos tal cual (si cambiara sus nombres, esto lo delata)
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "postprocessors": pasos}) as ydl:
        nombres = [type(pp).__name__ for lista in ydl._pps.values() for pp in lista]
    assert "SponsorBlockPP" in nombres and "ModifyChaptersPP" in nombres


def test_capitulos_solo_agrega_los_capitulos():
    from deus_machina.servicios.descargas import avanzadas
    pasos = avanzadas.opciones_ytdlp(ConfigDescarga(capitulos=True))["postprocessors"]
    assert pasos == [{"key": "FFmpegMetadata", "add_chapters": True, "add_metadata": False, "add_infojson": False}]


def test_nota_de_sponsorblock():
    from deus_machina.servicios.descargas import avanzadas
    info = {"sponsorblock_chapters": [{"category": "sponsor", "start_time": 10, "end_time": 70},
                                      {"category": "intro", "start_time": 0, "end_time": 5},
                                      {"category": "interaction", "start_time": 100, "end_time": 130}]}
    assert avanzadas.nota_sponsorblock(ConfigDescarga(sponsorblock="quitar"), info) == " · SponsorBlock: 2 tramos quitados (1:30)"
    assert avanzadas.nota_sponsorblock(ConfigDescarga(sponsorblock="marcar"), info) == " · SponsorBlock: 3 tramos marcados (1:35)"
    assert "nada marcado" in avanzadas.nota_sponsorblock(ConfigDescarga(sponsorblock="quitar_todo"), {})
    assert avanzadas.nota_sponsorblock(ConfigDescarga(sponsorblock="quitar", desde=5), info) == ""


@pytest.fixture
def opciones_vistas(monkeypatch, sitio):
    """Las opciones con las que se abre yt-dlp en cada descarga."""
    vistas = []
    monkeypatch.setattr(bajar_video, "_yt_ydl", lambda opts, codec=None: vistas.append(opts) or contextlib.nullcontext(
        types.SimpleNamespace(opts=opts, params=opts)))
    return vistas


def test_descarga_de_un_tramo(sitio, opciones_vistas, tmp_path, monkeypatch):
    """Si el camino rápido no se puede (tramo.bajar_tramo da None), se baja como antes: FFmpeg con el tramo."""
    duraciones = []
    monkeypatch.setattr(bajar_video.tramo, "bajar_tramo", lambda *_a, **_k: None)

    def _bajar(t, y, url, crudo, carpeta=None, duracion=None):
        duraciones.append(duracion)
        sitio.bajar(t, y, url, crudo, carpeta, duracion)
    monkeypatch.setattr(bajar_video, "_bajar", _bajar)
    sitio.info["duration"] = 600
    t, r = correr(sitio, tmp_path, desde=80, hasta=225, sponsorblock="quitar", capitulos=True)
    assert t.status == tarea.TERMINADA
    assert os.listdir(tmp_path / "salida") == ["Mi Video raro [1.20-3.45].mp4"]         # no pisa al video completo
    assert r.estados[-1] == "Terminado · tramo 1:20 – 3:45" and "Bajando el tramo..." in r.estados
    opts = opciones_vistas[-1]
    assert "download_ranges" in opts and "postprocessors" not in opts
    assert duraciones == [None]             # dura menos a propósito: no se compara con lo que anuncia el sitio


def test_sponsorblock_y_capitulos_llegan_a_ytdlp(sitio, opciones_vistas, tmp_path, monkeypatch):
    monkeypatch.setattr(bajar_video, "_yt_capturar_info", lambda _y: {"info": {"sponsorblock_chapters": [
        {"category": "sponsor", "start_time": 0, "end_time": 30}]}})
    t, r = correr(sitio, tmp_path, sponsorblock="quitar", capitulos=True)
    assert t.status == tarea.TERMINADA and r.estados[-1] == "Terminado · SponsorBlock: 1 tramo quitado (0:30)"
    claves = [p["key"] for p in opciones_vistas[-1]["postprocessors"]]
    assert claves == ["SponsorBlock", "ModifyChapters", "FFmpegMetadata"] and "download_ranges" not in opciones_vistas[-1]
    assert os.listdir(tmp_path / "salida") == ["Mi Video raro.mp4"]


def test_sin_avanzadas_las_opciones_de_ytdlp_no_cambian(sitio, opciones_vistas, tmp_path):
    t, r = correr(sitio, tmp_path)
    assert t.status == tarea.TERMINADA and r.estados[-1] == "Terminado"
    assert "postprocessors" not in opciones_vistas[-1] and "download_ranges" not in opciones_vistas[-1]


def test_preferencias_avanzadas_se_guardan_y_se_leen(cfg_falsa):
    p = preferencias.leer()
    assert (p.sponsorblock, p.capitulos) == ("no", False)
    p.sponsorblock, p.capitulos = "quitar_todo", True
    preferencias.guardar(p)
    assert cfg_falsa["yt_sponsorblock"] == "quitar_todo" and cfg_falsa["yt_capitulos"] is True
    leida = preferencias.leer()
    assert (leida.sponsorblock, leida.capitulos) == ("quitar_todo", True)
    assert leida.resumen().endswith("· sin patrocinios ni intros · con capítulos")
    cfg_falsa["yt_sponsorblock"] = "algo de otra versión"
    assert preferencias.leer().sponsorblock == "no"


def test_solo_un_tramo_en_la_pagina_vale_para_un_enlace(pagina, qtbot, monkeypatch, cfg_falsa):
    from deus_machina.ui.paginas import descargas as m
    avisos = []
    monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: avisos.append(texto))
    cfg_falsa.update(yt_sponsorblock="marcar", yt_capitulos=True)
    assert pagina.caja_tramo.isHidden()
    pagina.chk_tramo.setChecked(True)
    assert not pagina.caja_tramo.isHidden()
    pagina.enlace.campo.setText("https://x.com/v")
    pagina.agregar()
    assert pagina.modelo.rowCount() == 0 and "desde dónde" in avisos[-1]          # marcado pero sin tiempos
    pagina.tramo.desde.setText("2:00")
    pagina.tramo.hasta.setText("1:00")
    pagina.agregar()
    assert pagina.modelo.rowCount() == 0 and "después del inicio" in avisos[-1] and pagina.enlace.texto()
    pagina.tramo.hasta.setText("3:30")
    pagina.agregar()
    t = pagina.gestor.tareas[pagina.modelo.filas[-1]["id"]]
    assert (t.cfg.desde, t.cfg.hasta, t.cfg.sponsorblock, t.cfg.capitulos) == (120, 210, "marcar", True)
    # Era para ese enlace: se apaga sola y el siguiente se baja entero
    assert not pagina.chk_tramo.isChecked() and pagina.caja_tramo.isHidden() and pagina.tramo.desde.text() == ""
    tid = agregar(pagina, "https://x.com/otro")
    assert (pagina.gestor.tareas[tid].cfg.desde, pagina.gestor.tareas[tid].cfg.hasta) == (None, None)
    qtbot.waitUntil(lambda: all(x.status == tarea.TERMINADA for x in pagina.gestor.tareas.values()), timeout=30000)


def test_avanzadas_en_la_configuracion(qtbot, qapp, cfg_falsa):
    from deus_machina.ui.dialogos.config_descargas import PanelConfigDescargas
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)
    panel = PanelConfigDescargas()
    qtbot.addWidget(panel)
    assert not panel.avanzadas.abierta() and "activa" not in panel.avanzadas.boton.text()
    panel.sponsorblock.setCurrentText("Quitar patrocinios")
    panel.capitulos.setChecked(True)
    assert cfg_falsa["yt_sponsorblock"] == "quitar" and cfg_falsa["yt_capitulos"] is True
    assert "2 activas" in panel.avanzadas.boton.text() and "sin patrocinios" in panel.lbl_resumen.text()
    cfg_falsa.update(yt_sponsorblock="no", yt_capitulos=False)
    panel.recargar()
    assert panel.sponsorblock.currentText() == "No usar" and not panel.capitulos.isChecked()
    assert "activa" not in panel.avanzadas.boton.text()
