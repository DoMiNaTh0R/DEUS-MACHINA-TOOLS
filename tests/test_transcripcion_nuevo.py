"""Transcripción: modelo turbo, vocabulario, subtítulos cortados por líneas y salida .lrc. Sin cargar ningún modelo."""
import os

import pytest

from deus_machina.servicios.archivo_unico import ArchivoUnico
from deus_machina.servicios.transcripcion import archivos, modelo
from deus_machina.servicios.transcripcion import whisper as w

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


class Palabra:
    def __init__(self, texto, inicio, fin):
        self.word, self.start, self.end = texto, inicio, fin


class Seg:
    def __init__(self, inicio, fin, texto, words=None):
        self.start, self.end, self.text, self.words = inicio, fin, texto, words


def hablar(texto, inicio=0.0, por_palabra=0.3, pausas=None):
    """Un renglón de Whisper con el tiempo de cada palabra. pausas: {índice de palabra: segundos de silencio antes}."""
    palabras, t = [], inicio
    for i, p in enumerate(texto.split()):
        t += (pausas or {}).get(i, 0.0)
        palabras.append(Palabra(" " + p, t, t + por_palabra))
        t += por_palabra
    return Seg(inicio, t, " " + texto, palabras)


LARGO = ("Hoy vamos a revisar el presupuesto del proyecto, que incluye tres etapas distintas, y después hablaremos "
         "de los plazos de entrega. La primera etapa empieza en marzo. ¿Alguien tiene dudas sobre el calendario?")


# --- modelo turbo ----------------------------------------------------------------------------------------
def test_turbo_va_antes_del_mas_pesado_y_no_traduce():
    nombres = [m.split()[0] for m in w.MODELOS]
    assert nombres == ["tiny", "base", "small", "medium", "turbo", "large"]
    assert [m.split()[0] for m in w.MODELOS_VIVO].index("turbo") == 4
    assert w.es_turbo("turbo (Muy Preciso y Rápido)") and not w.es_turbo("large (Solo GPU Potente)") and not w.es_turbo("")
    assert w.tarea_real("turbo (x)", "translate") == "transcribe" and w.tarea_real("medium (x)", "translate") == "translate"
    assert modelo.tamano_de(w.MODELOS[4]) == "turbo"
    import faster_whisper.utils as u
    assert "turbo" in u._MODELS              # faster-whisper lo conoce por ese nombre: se descarga solo


def test_en_disco_reconoce_el_turbo_ya_descargado(tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser", lambda _p: str(tmp_path))
    local = str(tmp_path / "no" / "faster-whisper-turbo")
    assert not modelo._en_disco("turbo", local)
    (tmp_path / ".cache/huggingface/hub/models--mobiuslabsgmbh--faster-whisper-large-v3-turbo").mkdir(parents=True)
    assert modelo._en_disco("turbo", local) and not modelo._en_disco("large", str(tmp_path / "no" / "faster-whisper-large"))


# --- vocabulario y tiempos por palabra -------------------------------------------------------------------
class ModeloFalso:
    def __init__(self):
        self.llamadas = []

    def transcribe(self, audio, **kw):
        self.llamadas.append(kw)
        return iter([hablar("Hola mundo")]), None


def test_el_vocabulario_y_los_tiempos_por_palabra_llegan_a_whisper():
    m = ModeloFalso()
    w.transcribir_audio(m, None)
    assert "hotwords" not in m.llamadas[-1] and "word_timestamps" not in m.llamadas[-1]
    w.transcribir_audio(m, None, vocabulario="  Skarch,\nDeus Machina  ", por_palabra=True)
    assert m.llamadas[-1]["hotwords"] == "Skarch, Deus Machina" and m.llamadas[-1]["word_timestamps"] is True
    assert m.llamadas[-1]["beam_size"] == 5 and m.llamadas[-1]["vad_filter"] is True      # lo de siempre no cambia


@pytest.mark.parametrize("formato,corte,esperado", [(".txt (Texto Plano)", "Estándar · 2 líneas de 42 letras", None),
                                                    (".srt (Subtítulos)", w.CORTE_ORIGINAL, None),
                                                    (".srt (Subtítulos)", "Estándar · 2 líneas de 42 letras", (42, 2)),
                                                    (".vtt (Web Video)", "Vertical · 2 líneas de 32 letras", (32, 2)),
                                                    (".lrc (Letra con tiempos)", w.CORTE_ORIGINAL, w.CORTE_LRC)])
def test_cuando_se_cortan_los_renglones(formato, corte, esperado):
    assert w.medidas_de_corte(formato, w.Ajustes(corte=corte)) == esperado
    assert w.medidas_de_corte(formato, None) == (w.CORTE_LRC if ".lrc" in formato else None)


# --- subtítulos cortados por líneas ----------------------------------------------------------------------
def test_envolver_en_dos_lineas_parejas():
    assert w.envolver("Hola mundo", 42, 2) == "Hola mundo"
    dos = w.envolver("Hoy vamos a revisar el presupuesto del proyecto con calma", 42, 2)
    arriba, abajo = dos.split("\n")
    assert len(arriba) <= 42 and len(abajo) <= 42 and abs(len(arriba) - len(abajo)) <= 12
    assert w.envolver("Hoy vamos a revisar el presupuesto del proyecto con calma", 42, 1).count("\n") == 0
    assert w.envolver("こんにちは世界こんにちは世界", 8, 2) == "こんにちは世界\nこんにちは世界"       # sin espacios: por la mitad
    assert w.envolver("Primero vamos a ver esto, después lo otro y nada más", 30, 2).split("\n")[0].endswith(",")
    # Dos líneas de 42 no admiten cualquier texto de 84 letras: las palabras no se parten
    assert w.cabe("que incluye tres etapas distintas, y", 42, 2) and w.cabe("a" * 42, 42, 1) and not w.cabe("a b " * 30, 42, 2)
    assert not w.cabe("que incluye tres etapas distintas, y después hablaremos de los plazos de entrega.", 42, 2)


@pytest.mark.parametrize("max_linea,max_lineas", [(42, 2), (42, 1), (32, 2)])
def test_recortar_respeta_el_ancho_las_lineas_y_el_orden(max_linea, max_lineas):
    renglones = w.recortar_subtitulos([hablar(LARGO)], max_linea, max_lineas)
    assert len(renglones) >= 3
    for r in renglones:
        lineas = r.text.split("\n")
        assert len(lineas) <= max_lineas and all(len(l) <= max_linea for l in lineas), r.text
        assert r.end > r.start and r.end - r.start <= 7.5
    assert all(a.end <= b.start + 1e-6 for a, b in zip(renglones, renglones[1:]))        # no se enciman
    assert " ".join(r.text.replace("\n", " ") for r in renglones) == LARGO                # no se pierde ni una palabra


def test_recortar_corta_al_terminar_la_frase_y_en_las_pausas():
    renglones = w.recortar_subtitulos([hablar(LARGO)], 42, 2)
    textos = [r.text.replace("\n", " ") for r in renglones]
    assert any(t.endswith("de entrega.") for t in textos) and textos[-1] == "¿Alguien tiene dudas sobre el calendario?"
    assert any(t.endswith(",") for t in textos)             # si no cabe, corta en una coma y no a media idea
    fecha = w.recortar_subtitulos([hablar("El reporte del sismo que ocurrió el 15 de febrero, 2020 en la ciudad de "
                                          "Jalisco tumbó una pirámide muy antigua del lugar")], 42, 2)
    assert not any(r.text.replace("\n", " ").endswith("febrero,") for r in fecha[:-1])   # no corta entre "febrero," y "2020"
    con_pausa = w.recortar_subtitulos([hablar("uno dos tres cuatro cinco seis", pausas={3: 1.0})], 42, 2)
    assert [r.text for r in con_pausa] == ["uno dos tres", "cuatro cinco seis"]


def test_recortar_un_renglon_muy_corto_dura_lo_suficiente_para_leerse():
    renglones = w.recortar_subtitulos([hablar("Sí.", 0.0, 0.2), hablar("Vamos a empezar con la reunión.", 3.0)], 42, 2)
    assert renglones[0].text == "Sí." and abs((renglones[0].end - renglones[0].start) - 0.8) < 0.01
    pegados = w.recortar_subtitulos([hablar("Sí.", 0.0, 0.1), hablar("Claro que sí.", 0.75)], 42, 2)
    assert pegados[0].end == pegados[1].start == 0.75    # se alarga, pero nunca encima del siguiente


def test_recortar_sin_tiempos_por_palabra_reparte_por_letras():
    renglones = w.recortar_subtitulos([Seg(10.0, 20.0, " " + LARGO)], 42, 2)
    assert len(renglones) >= 3 and renglones[0].start == 10.0 and abs(renglones[-1].end - 20.0) < 1e-6
    assert all(len(l) <= 42 for r in renglones for l in r.text.split("\n"))
    corto = w.recortar_subtitulos([Seg(0.0, 2.0, " Hola a todos ")], 42, 2)
    assert [(r.start, r.end, r.text) for r in corto] == [(0.0, 2.0, "Hola a todos")]


def test_el_modo_rapido_conserva_los_tiempos_de_cada_palabra():
    """El modo por lotes entrega trozos de 30 s y los parte: esas partes tienen que seguir trayendo sus palabras."""
    partes = w._partir_segmento(hablar(LARGO, por_palabra=0.5))
    assert len(partes) > 1 and all(p.words for p in partes)
    finos = w.recortar_subtitulos(partes, 32, 2)
    assert all(len(l) <= 32 for r in finos for l in r.text.split("\n"))


# --- guardar ---------------------------------------------------------------------------------------------
def test_guardar_srt_cortado_y_sin_cortar(tmp_path):
    segmentos = [hablar(LARGO)]
    w.guardar_segmentos(segmentos, ".srt (Subtítulos)", str(tmp_path / "igual.srt"))
    assert (tmp_path / "igual.srt").read_text(encoding="utf-8").count(" --> ") == 1          # como siempre
    w.guardar_segmentos(segmentos, ".srt (Subtítulos)", str(tmp_path / "cortado.srt"),
                        w.Ajustes(corte="Estándar · 2 líneas de 42 letras"))
    texto = (tmp_path / "cortado.srt").read_text(encoding="utf-8")
    assert texto.count(" --> ") >= 3 and texto.startswith("1\n00:00:00,000 --> ")
    assert all(len(l) <= 42 for l in texto.splitlines() if l and not l[0].isdigit())
    w.guardar_segmentos(segmentos, ".txt (Texto Plano)", str(tmp_path / "t.txt"), w.Ajustes(corte="Una línea de 42 letras"))
    assert (tmp_path / "t.txt").read_text(encoding="utf-8") == LARGO                        # el .txt no se toca


def test_guardar_lrc(tmp_path):
    assert w.extension_de(w.FORMATOS[3]) == ".lrc" and w.extension_de(w.FORMATOS[0]) == ".txt"
    assert w.tiempo_lrc(0) == "[00:00.00]" and w.tiempo_lrc(83.456) == "[01:23.46]" and w.tiempo_lrc(3725.0) == "[62:05.00]"
    w.guardar_segmentos([hablar("Canta y no llores, porque cantando se alegran", 12.5)], w.FORMATOS[3], str(tmp_path / "c.lrc"))
    lineas = (tmp_path / "c.lrc").read_text(encoding="utf-8").splitlines()
    assert lineas[0] == "[00:12.50]Canta y no llores, porque cantando se alegran"
    w.guardar_segmentos([hablar(LARGO)], w.FORMATOS[3], str(tmp_path / "l.lrc"))
    largas = (tmp_path / "l.lrc").read_text(encoding="utf-8").splitlines()
    assert len(largas) >= 3 and all(len(l) - 10 <= 60 and l[0] == "[" for l in largas)      # renglones cortos, de una línea


def test_archivo_unico_en_lrc(tmp_path):
    unico = ArchivoUnico("Letras", ".lrc")
    unico.agregar_segmentos(str(tmp_path), "Uno", [Seg(1.0, 2.0, " primera ")], 60.0)
    ruta = unico.agregar_segmentos(str(tmp_path), "Dos", [Seg(5.0, 6.0, " segunda ")], 30.0)
    assert ruta.endswith(".lrc")
    with open(ruta, encoding="utf-8") as f:
        assert f.read().splitlines() == ["[00:00.00]♪ Uno", "[00:01.00]primera", "[01:00.00]♪ Dos", "[01:05.00]segunda"]


def test_transcribir_usa_los_ajustes(tmp_path, monkeypatch, ctx):
    """De punta a punta con un modelo falso: turbo no traduce, y el vocabulario y el corte llegan a donde deben."""
    from deus_machina.nucleo.carga import np
    falso = ModeloFalso()
    falso.transcribe = lambda audio, **kw: (falso.llamadas.append(kw), (iter([hablar(LARGO)]), type("I", (), {"language": "es"})()))[1]
    monkeypatch.setattr(archivos, "disponible", lambda _m: True)
    monkeypatch.setattr(archivos, "vid_info", lambda _r: {})
    monkeypatch.setattr(archivos, "decodificar", lambda *a, **k: np.zeros(16000 * 40, dtype=np.float32))
    monkeypatch.setattr(archivos.whisper, "asegurar", lambda *a, **k: ("turbo", "cpu", True))
    monkeypatch.setattr(archivos.whisper, "modelo", falso)
    origen = tmp_path / "junta.mp3"
    origen.write_bytes(b"0")
    op = archivos.OpcionesTranscripcion(w.MODELOS[4], False, w.FORMATOS[1], "es", "translate",
                                        ajustes=w.Ajustes("Skarch", "Estándar · 2 líneas de 42 letras"))
    ok, msg, _t = archivos.transcribir(str(origen), op, ctx)
    assert ok, msg
    llamada = falso.llamadas[-1]
    assert llamada["task"] == "transcribe" and llamada["hotwords"] == "Skarch" and llamada["word_timestamps"] is True
    assert (tmp_path / "junta.srt").read_text(encoding="utf-8").count(" --> ") >= 3


# --- la pantalla -----------------------------------------------------------------------------------------
def test_opciones_en_pantalla(qtbot, qapp, monkeypatch):
    from deus_machina.nucleo import config
    from deus_machina.ui.paginas.transcripcion.comun import OpcionesWhisper
    from deus_machina.ui.tema import motor as tema
    from deus_machina.ui.tema.tokens import MODULOS
    guardado = {"trans_vocabulario": "Skarch", "trans_corte": "Una línea de 42 letras"}
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    tema.instalar(qapp)
    o = OpcionesWhisper(MODULOS["transcripcion"])
    qtbot.addWidget(o)
    assert o.ajustes() == w.Ajustes("Skarch", "Una línea de 42 letras")           # lo guardado vuelve
    assert o.caja_corte.isHidden()                                                 # en .txt no hay renglones que cortar
    o.c_formato.setCurrentText(w.FORMATOS[1])
    assert not o.caja_corte.isHidden()
    o.c_formato.setCurrentText(w.FORMATOS[3])
    assert o.caja_corte.isHidden() and o.formato() == w.FORMATOS[3]
    o.c_corte.setCurrentText("Vertical · 2 líneas de 32 letras")
    assert guardado["trans_corte"] == "Vertical · 2 líneas de 32 letras"
    o.e_vocabulario.setText("  Deus Machina ")
    o.e_vocabulario.editingFinished.emit()
    assert guardado["trans_vocabulario"] == "Deus Machina" and o.ajustes().vocabulario == "Deus Machina"
    # Con turbo no se puede traducir
    o.chk_traducir.setChecked(True)
    o.c_modelo.setCurrentText(w.MODELOS[4])
    assert not o.chk_traducir.isEnabled() and o.tarea() == "transcribe"
    o.c_modelo.setCurrentText(w.MODELOS[5])
    assert o.chk_traducir.isEnabled()
    en_vivo = OpcionesWhisper(MODULOS["transcripcion"], w.MODELOS_VIVO, w.MODELO_VIVO_DEFECTO, con_salida=False)
    qtbot.addWidget(en_vivo)
    assert en_vivo.ajustes() == w.Ajustes() and en_vivo.c_corte is None


def test_cada_pestana_recuerda_su_ultimo_modelo(qtbot, qapp, monkeypatch):
    from PySide6.QtCore import Qt

    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.servicios.transcripcion.modelo import tamano_de
    from deus_machina.ui.paginas import transcripcion as m
    from deus_machina.ui.tema import motor as tema
    guardado = {}
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    puente.instalar()
    tema.instalar(qapp)

    def _abrir():
        p = m.Pagina(None)
        qtbot.addWidget(p)
        return p, [tamano_de(o.modelo()) for o in (p.op_archivos, p.op_enlaces, p.op_vivo)]

    p, modelos = _abrir()
    assert modelos == ["small"] * 3 and not guardado                    # la primera vez, el recomendado
    for o, tecla in ((p.op_archivos, "t"), (p.op_enlaces, "l"), (p.op_vivo, "m")):
        qtbot.keyClick(o.c_modelo, tecla)                               # como lo elige una persona
    elegidos = [tamano_de(o.modelo()) for o in (p.op_archivos, p.op_enlaces, p.op_vivo)]
    assert elegidos[1:] == ["large", "medium"] and elegidos[0] in ("tiny", "turbo")
    qtbot.keyClick(p.op_archivos.c_modelo, Qt.Key.Key_End)
    qtbot.keyClick(p.op_archivos.c_modelo, Qt.Key.Key_Up)
    p.vivo._modelo_cambiado()                                           # sin GPU, En Vivo baja solo a small
    assert tamano_de(p.op_vivo.modelo()) == "small"
    assert guardado == {"trans_modelo": "turbo", "yt_trans_modelo": "large", "vivo_modelo": "medium"}

    p, modelos = _abrir()
    assert modelos == ["turbo", "large", "medium"]
    assert not p.op_archivos.chk_traducir.isEnabled() and p.op_enlaces.chk_traducir.isEnabled()     # turbo no traduce

    guardado.update(trans_modelo="uno que ya no existe", yt_trans_modelo=None, vivo_modelo=["dañado"])
    assert _abrir()[1] == ["small"] * 3
