"""
Edición de audio: recortar, quitar silencios, partir, unir, normalizar y cambiar canales o frecuencia.
Con audios hechos al momento (un tono y silencios): no dependen de las muestras.
"""
import os
import re
import subprocess

import pytest
from conftest import codec_audio, duracion, ffprobe

from deus_machina.servicios import audio
from deus_machina.servicios.audio import CANALES, FRECUENCIAS, PARTIR, SILENCIOS, OpcionesAudio

# 1 s de silencio, 2 s de tono, 3 s de silencio, 2 s de tono y 1.5 s de silencio (9.5 s)
CON_SILENCIOS = ("sine=frequency=440:sample_rate=44100:duration=2,adelay=1000,apad=pad_dur=3[a];"
                 "sine=frequency=660:sample_rate=44100:duration=2,apad=pad_dur=1.5[b];[a][b]concat=n=2:v=0:a=1")


def _volumen(ruta):
    """Volumen integrado (LUFS) de un archivo, medido con FFmpeg."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", ruta, "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def _canales(ruta):
    return ffprobe(ruta, "-select_streams", "a:0", "-show_entries", "stream=channels")


def _frecuencia(ruta):
    return ffprobe(ruta, "-select_streams", "a:0", "-show_entries", "stream=sample_rate")


def _salida(origen, sufijo, ext=None):
    base, ext0 = os.path.splitext(origen)
    return f"{base}{sufijo}{'.' + ext if ext else ext0}"


# --- recortar --------------------------------------------------------------------------------------------
def test_recortar_el_mismo_formato_copia_sin_recodificar(fabrica, ctx):
    origen = fabrica.audio("cancion.mp3", dur=8)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", desde=2, hasta=5), ctx)
    assert ok, msg
    assert "sin recodificar" in msg and "recorte 0:02 – 0:05" in msg
    salida = _salida(origen, "_recorte")
    assert abs(duracion(salida) - 3.0) < 0.15 and codec_audio(salida) == "mp3"
    assert os.path.exists(origen)


def test_recortar_cambiando_de_formato(fabrica, ctx):
    origen = fabrica.audio("cancion.mp3", dur=8)
    ok, msg = audio.convertir(origen, OpcionesAudio("flac", desde=1), ctx)
    assert ok, msg
    assert "sin recodificar" not in msg
    salida = _salida(origen, "_recorte", "flac")
    assert abs(duracion(salida) - 7.0) < 0.15 and codec_audio(salida) == "flac"


def test_recorte_fuera_del_audio_se_omite(fabrica, ctx):
    origen = fabrica.audio(dur=3)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", desde=30), ctx)
    assert not ok and msg.startswith("⏭")


def test_recortar_conserva_la_portada(fabrica, ctx, tmp_path):
    portada = tmp_path / "portada.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", str(portada)], check=True)
    origen = fabrica.audio("con portada.mp3", dur=6, extra=("-i", str(portada), "-map", "0:a", "-map", "1:v", "-c:v", "png",
                                                           "-disposition:v:0", "attached_pic", "-metadata", "title=Prueba"))
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", desde=1, hasta=4), ctx)
    assert ok, msg
    salida = _salida(origen, "_recorte")
    assert ffprobe(salida, "-select_streams", "v", "-show_entries", "stream=codec_name") == "png"
    assert ffprobe(salida, "-show_entries", "format_tags=title") == "Prueba"


def test_sin_edicion_el_mismo_formato_se_sigue_omitiendo(fabrica, ctx):
    origen = fabrica.audio("cancion.mp3", dur=2)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3"), ctx)
    assert ok and msg.startswith("OMITIDO")
    assert not OpcionesAudio().con_edicion() and OpcionesAudio(desde=1).con_edicion()
    assert not OpcionesAudio(desde=1).con_filtros() and OpcionesAudio(normalizar=True).con_filtros()


# --- silencios -------------------------------------------------------------------------------------------
def test_detectar_silencios(fabrica, ctx):
    origen = fabrica.audio("pausas.wav", filtro=CON_SILENCIOS)
    silencios = audio.detectar_silencios(origen, ctx)
    assert len(silencios) == 3
    assert silencios[0][0] == 0 and abs(silencios[0][1] - 1.0) < 0.1
    assert abs(silencios[1][0] - 3.0) < 0.1 and abs(silencios[1][1] - 6.0) < 0.1
    assert abs(silencios[2][0] - 8.0) < 0.1


def test_quitar_silencios_del_inicio_y_del_final(fabrica, ctx):
    origen = fabrica.audio("pausas.wav", filtro=CON_SILENCIOS)
    ok, msg = audio.convertir(origen, OpcionesAudio("wav", silencios=SILENCIOS[1]), ctx)
    assert ok, msg
    assert "de silencio quitados" in msg and "sin recodificar" in msg
    # Quedan los 2 s + 3 s de pausa + 2 s (y un respiro al inicio y al final)
    assert 7.0 <= duracion(_salida(origen, "_sin_silencios")) <= 7.4


@pytest.mark.parametrize("limite", [audio.MAX_FILTRO_EN_LINEA, 10])
def test_quitar_tambien_las_pausas_largas(fabrica, ctx, monkeypatch, limite):
    """Con un filtro larguísimo (cientos de pausas) va en un archivo: tiene que dar lo mismo."""
    monkeypatch.setattr(audio, "MAX_FILTRO_EN_LINEA", limite)
    origen = fabrica.audio("pausas.wav", filtro=CON_SILENCIOS)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", silencios=SILENCIOS[2]), ctx)
    assert ok, msg
    # 1 s del inicio + 2.5 s de la pausa + 1.5 s del final, menos los respiros que se dejan
    assert 4.7 <= float(re.search(r"([\d.]+) s de silencio quitados", msg).group(1)) <= 5.1
    salida = _salida(origen, "_sin_silencios", "mp3")
    assert 4.5 <= duracion(salida) <= 4.9           # 2 s + medio segundo de pausa + 2 s
    pausas = [b - a for a, b in audio.detectar_silencios(salida, ctx) if a > 0.3 and b and b < 4.4]
    assert len(pausas) == 1 and abs(pausas[0] - 0.5) < 0.12


def test_pausas_cortas_no_se_tocan(fabrica, ctx):
    corta = ("sine=frequency=440:sample_rate=44100:duration=2,apad=pad_dur=1[a];"
             "sine=frequency=660:sample_rate=44100:duration=2[b];[a][b]concat=n=2:v=0:a=1")
    origen = fabrica.audio("frase.wav", filtro=corta)
    ok, msg = audio.convertir(origen, OpcionesAudio("wav", silencios=SILENCIOS[2]), ctx)
    assert ok, msg
    assert "sin silencios que quitar" in msg and "sin recodificar" in msg
    assert abs(duracion(_salida(origen, "_sin_silencios")) - 5.0) < 0.1


def test_todo_silencio_se_omite(fabrica, ctx):
    origen = fabrica.audio("mudo.wav", filtro="anullsrc=r=44100:cl=mono,atrim=duration=3")
    ok, msg = audio.convertir(origen, OpcionesAudio("wav", silencios=SILENCIOS[1]), ctx)
    assert not ok and "silencio" in msg


# --- partir ----------------------------------------------------------------------------------------------
def test_partir_cada_cierto_tiempo(fabrica, ctx):
    origen = fabrica.audio("largo 100%.mp3", dur=10)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", partir=PARTIR[1], partir_minutos=4 / 60), ctx)
    assert ok, msg
    assert msg.startswith("3 partes")
    partes = sorted(n for n in os.listdir(os.path.dirname(origen)) if "_parte" in n)
    assert partes == ["largo 100%_parte01.mp3", "largo 100%_parte02.mp3", "largo 100%_parte03.mp3"]
    duraciones = [duracion(os.path.join(os.path.dirname(origen), p)) for p in partes]
    assert abs(sum(duraciones) - 10.0) < 0.4 and abs(duraciones[0] - 4.0) < 0.2


def test_partir_no_pisa_partes_que_ya_estaban(fabrica, ctx):
    origen = fabrica.audio("largo.mp3", dur=6)
    op = OpcionesAudio("mp3", partir=PARTIR[1], partir_minutos=4 / 60)
    assert audio.convertir(origen, op, ctx)[0] and audio.convertir(origen, op, ctx)[0]
    nombres = sorted(n for n in os.listdir(os.path.dirname(origen)) if "_parte" in n)
    assert nombres == ["largo (1)_parte01.mp3", "largo (1)_parte02.mp3", "largo_parte01.mp3", "largo_parte02.mp3"]


def test_partir_en_cada_silencio_largo(fabrica, ctx):
    origen = fabrica.audio("pausas.wav", filtro=CON_SILENCIOS)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", partir=PARTIR[2], partir_pausa=2.0), ctx)
    assert ok, msg
    assert msg.startswith("2 partes")
    carpeta = os.path.dirname(origen)
    partes = sorted(n for n in os.listdir(carpeta) if "_parte" in n)
    assert partes == ["pausas_parte01.mp3", "pausas_parte02.mp3"]
    assert abs(duracion(os.path.join(carpeta, partes[0])) - 4.5) < 0.3      # corta a media pausa


def test_partir_sin_donde_cortar_deja_un_archivo(fabrica, ctx):
    origen = fabrica.audio("seguido.mp3", dur=5)
    ok, msg = audio.convertir(origen, OpcionesAudio("wav", partir=PARTIR[2]), ctx)
    assert ok and "no se partió" in msg
    ok, msg = audio.convertir(origen, OpcionesAudio("wav", partir=PARTIR[1], partir_minutos=10), ctx)
    assert ok and "no se partió" in msg


# --- normalizar, canales y frecuencia --------------------------------------------------------------------
def test_normalizar_lleva_el_volumen_al_objetivo(fabrica, ctx):
    origen = fabrica.audio("bajito.wav", dur=6, extra=("-af", "volume=0.05"))
    assert _volumen(origen) < -30
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", normalizar=True), ctx)
    assert ok, msg
    assert "volumen normalizado" in msg
    salida = _salida(origen, "_normalizado", "mp3")
    assert abs(_volumen(salida) - (-16.0)) < 1.5
    assert _frecuencia(salida) == "44100"          # y no los 192 kHz a los que trabaja el filtro


@pytest.mark.parametrize("formato", ["opus", "m4a (aac)", "ogg"])
def test_normalizar_en_formatos_con_frecuencias_fijas(fabrica, ctx, formato):
    origen = fabrica.audio("tono.wav", dur=4)
    ok, msg = audio.convertir(origen, OpcionesAudio(formato, normalizar=True, frecuencia=FRECUENCIAS[2]), ctx)
    assert ok, msg


def test_canales_y_frecuencia(fabrica, ctx):
    origen = fabrica.audio("tono.wav", dur=3, extra=("-ac", "2"))
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", canales=CANALES[1], frecuencia=FRECUENCIAS[4]), ctx)
    assert ok, msg
    salida = _salida(origen, "_ajustado", "mp3")
    assert _canales(salida) == "1" and _frecuencia(salida) == "22050"
    # Lo que se elige manda sobre lo que trae el nivel de calidad (Ligero es mono)
    ok, msg = audio.convertir(origen, OpcionesAudio("mp3", audio.CALIDADES[3], canales=CANALES[2]), ctx)
    assert ok, msg
    assert _canales(_salida(origen, "_ajustado (1)", "mp3")) == "2"
    assert audio._quitar_opcion(["-b:a", "64k", "-ar", "22050", "-ac", "1"], "-ar") == ["-b:a", "64k", "-ac", "1"]


# --- unir ------------------------------------------------------------------------------------------------
def test_unir_iguales_sin_recodificar(fabrica, ctx):
    a, b = fabrica.audio("uno.mp3", dur=3), fabrica.audio("dos's.mp3", dur=4, tono=660)
    ok, msg = audio.unir([a, b], OpcionesAudio("mp3"), ctx)
    assert ok, msg
    assert "sin recodificar" in msg
    assert abs(duracion(_salida(a, "_unido")) - 7.0) < 0.3


def test_unir_distintos_y_normalizar(fabrica, ctx):
    a = fabrica.audio("uno.wav", dur=3, extra=("-af", "volume=0.05"))
    b = fabrica.audio("dos.mp3", dur=3, tono=660, extra=("-ar", "22050", "-ac", "2"))
    ok, msg = audio.unir([a, b], OpcionesAudio("flac", normalizar=True), ctx)
    assert ok, msg
    assert "2 audios unidos" in msg and "volumen normalizado" in msg
    salida = _salida(a, "_unido", "flac")
    assert abs(duracion(salida) - 6.0) < 0.3 and codec_audio(salida) == "flac"
    assert _frecuencia(salida) == "44100"          # la del primero


def test_unir_necesita_dos(fabrica, ctx):
    a = fabrica.audio(dur=1)
    assert not audio.unir([a], OpcionesAudio(), ctx)[0]
    assert "no se encontró" in audio.unir([a, r"C:\no\existe.mp3"], OpcionesAudio(), ctx)[1].lower()


def _etiquetas(ruta):
    return {k.lower(): v for k, v in (l.split("=", 1) for l in subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags=title,artist:stream_tags=title,artist", "-of", "default=nw=1", ruta],
        capture_output=True, text=True, encoding="utf-8").stdout.replace("TAG:", "").splitlines() if "=" in l)}


@pytest.mark.parametrize("ext, args", [("mp3", ()), ("flac", ()), ("ogg", ("-c:a", "libvorbis")), ("m4a", ("-c:a", "aac"))])
@pytest.mark.parametrize("iguales", [True, False])
def test_unir_conserva_el_titulo_y_el_artista_del_primero(fabrica, ctx, ext, args, iguales):
    """Sin recodificar salía sin etiquetas (y en OGG, tampoco recodificando: ahí van en la pista)."""
    suyas = lambda t: ("-metadata", f"title={t}", "-metadata", "artist=Quién")
    a = fabrica.audio(f"uno.{ext}", dur=2, extra=(*args, *suyas("Primera")))
    b = fabrica.audio(f"dos.{ext}", dur=2, tono=660, extra=(*args, *suyas("Segunda"), *(() if iguales else ("-ar", "22050"))))
    ok, msg = audio.unir([a, b], OpcionesAudio("m4a (aac)" if ext == "m4a" else ext), ctx)
    assert ok, msg
    assert ("sin recodificar" in msg or "sin pérdida" in msg) == iguales
    salida = _salida(a, "_unido", ext)
    assert _etiquetas(salida) == {"title": "Primera", "artist": "Quién"} and abs(duracion(salida) - 4) < 0.3


@pytest.mark.parametrize("normalizar", [False, True])
def test_unir_muchos_que_no_caben_en_un_solo_comando(fabrica, ctx, monkeypatch, normalizar):
    from deus_machina.nucleo import ffmpeg
    rutas = [fabrica.audio(f"{n}.wav", dur=1, tono=300 + 200 * n, extra=("-ar", str(44100 if n % 2 else 48000), "-metadata", f"title=T{n}"))
             for n in range(5)]
    monkeypatch.setattr(ffmpeg, "LARGO_COMANDO", 2 * (len(rutas[0]) + 130))
    assert [len(g) for g in ffmpeg.en_tandas(rutas)] == [2, 2, 1]
    ok, msg = audio.unir(rutas, OpcionesAudio("flac", normalizar=normalizar), ctx)
    assert ok, msg
    salida = _salida(rutas[0], "_unido", "flac")
    assert abs(duracion(salida) - 5.0) < 0.1 and _etiquetas(salida).get("title") == "T0"
    for n in range(5):          # cada uno en su lugar: en su segundo suena su tono
        crudo = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(n + 0.25), "-t", "0.5", "-i", salida, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                               capture_output=True).stdout
        import numpy as np
        onda = np.frombuffer(crudo, np.int16).astype(float)
        assert abs(np.abs(np.fft.rfft(onda)).argmax() * 8000 / len(onda) - (300 + 200 * n)) < 5


@pytest.mark.parametrize("fmt, bits", [("s16", "16"), ("s32", "24")])
def test_un_flac_unido_o_recortado_dice_lo_que_dura(fabrica, ctx, fmt, bits):
    """Copiado, seguía diciendo lo que duraba el primero. Y volver a codificarlo no cambia ni una muestra."""
    crudo = lambda r, *x: subprocess.run(["ffmpeg", "-v", "error", *x, "-i", r, "-f", "s32le", "-"], capture_output=True).stdout
    a, b = (fabrica.audio(f"{n}.flac", dur=3, tono=t, extra=("-sample_fmt", fmt)) for n, t in (("uno", 440), ("dos", 660)))
    ok, msg = audio.unir([a, b], OpcionesAudio("flac"), ctx)
    assert ok and "sin pérdida" in msg, msg
    unido = _salida(a, "_unido")
    assert abs(duracion(unido) - 6) < 0.01 and crudo(unido) == crudo(a) + crudo(b)
    assert ffprobe(unido, "-show_entries", "stream=bits_per_raw_sample") == bits
    ok, msg = audio.convertir(a, OpcionesAudio("flac", desde=1, hasta=2), ctx)
    assert ok, msg
    recorte = _salida(a, "_recorte")
    assert abs(duracion(recorte) - 1) < 0.01 and crudo(recorte) == crudo(a, "-ss", "1", "-t", "1")


@pytest.mark.parametrize("ext, codec", [("ogg", "libvorbis"), ("opus", "libopus"), ("mp3", "libmp3lame"), ("m4a", "aac"), ("wma", "wmav2")])
def test_un_recorte_copiado_empieza_donde_se_pidio(fabrica, ctx, ext, codec):
    """En OGG traía de más hasta un segundo de antes del corte (y en OPUS, unas décimas)."""
    import numpy as np
    # Tres tonos seguidos de 5 s: en el recorte (6 a 9 s) solo debe sonar el de en medio
    origen = fabrica.audio(f"tonos.{ext}", filtro="aevalsrc='0.4*sin(2*PI*t*if(lt(t,5),300,if(lt(t,10),900,1500)))':s=48000:d=15", extra=("-c:a", codec))
    ok, msg = audio.convertir(origen, OpcionesAudio("m4a (aac)" if ext == "m4a" else ext, desde=5.3, hasta=9), ctx)
    assert ok and "sin recodificar" in msg, msg
    crudo = subprocess.run(["ffmpeg", "-v", "error", "-i", _salida(origen, "_recorte"), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                           capture_output=True).stdout
    onda = np.frombuffer(crudo, np.int16).astype(float)
    assert abs(len(onda) / 8000 - 3.7) < 0.12
    inicio = np.abs(np.fft.rfft(onda[400:2000]))
    assert abs(inicio.argmax() * 8000 / 1600 - 900) < 20
