"""Metadata Lab: leer, escribir y sanitizar sin tocar el original, y el flujo completo de la página."""
import hashlib
import os

import pytest

from deus_machina.servicios.metadatos.api import mlab_analyze, mlab_read, mlab_sanitize, mlab_write
from deus_machina.servicios.metadatos.audio import _audio_cover
from deus_machina.servicios.metadatos.base import mlab_caps

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


def huella(ruta):
    with open(ruta, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


@pytest.mark.parametrize("nombre", ["imagen.jpg", "imagen_con_texto.png", "01 audio.mp3", "01 AUDIO 01.flac", "video de prueba.mp4",
                                    "documento.pdf"])
def test_sanitizar_crea_copia_y_no_toca_el_original(copia, nombre):
    origen = copia(nombre)
    antes = huella(origen)
    res = mlab_sanitize(origen)
    assert res["ok"], res.get("error")
    assert os.path.exists(res["dst"]) and "_CLEAN" in os.path.basename(res["dst"])
    assert huella(origen) == antes


def test_capacidades():
    assert mlab_caps("x.jpg")["edit"] and mlab_caps("x.jpg")["clean"]
    assert not mlab_caps("x.dng")["clean"]
    assert not mlab_caps("x.xyz")["kind"]


def test_analizar_lee_sin_escribir(copia):
    origen = copia("imagen.jpg")
    antes = huella(origen)
    rep = mlab_analyze(origen)
    assert rep["name"] == "imagen.jpg" and "fields" in rep
    assert huella(origen) == antes


def test_escribir_y_leer_mp3(copia):
    origen = copia("01 audio.mp3")
    ok, err, salida = mlab_write(origen, {"audio:title": "Prueba 4.0"})
    assert ok, err
    valores = {f["key"]: f["value"] for f in mlab_read(salida or origen)["fields"]}
    assert valores.get("audio:title") == "Prueba 4.0"


# --- la página, sin mostrar ventanas -------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch):
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import metadatos as m
    from deus_machina.ui.tema import motor
    puente.instalar()
    motor.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos = []
    for nombre in ("informar", "advertir", "error"):
        monkeypatch.setattr(m, nombre, lambda _v, titulo, texto, *_a, n=nombre: p.avisos.append((n, titulo, texto)))
    monkeypatch.setattr(m, "preguntar", lambda *_a, **_k: True)
    # El editor se arma cuando termina de leer (en un hilo): las pruebas esperan a que abra
    editar = p.editar

    def _editar_y_esperar(ruta):
        editar(ruta)
        qtbot.waitUntil(lambda: p._leyendo is None, timeout=15000)
    p.editar = _editar_y_esperar
    p.chk_copia.setChecked(False)       # estas pruebas son las de escribir sobre el original
    return p


def test_cola_sin_repetidos_ni_formatos_ajenos(pagina, copia, tmp_path):
    ajeno = tmp_path / "x.xyz"
    ajeno.write_text("x", encoding="utf-8")
    jpg = copia("imagen.jpg")
    pagina.recibir_archivos([jpg, jpg, str(ajeno)])
    assert [f["path"] for f in pagina._cola] == [jpg]
    assert pagina.modelo.rowCount() == 1
    assert "1 archivos no soportados" in pagina.lbl_error.text()
    assert pagina.panel.btn_iniciar.isEnabled() and "1 ARCHIVOS" in pagina.panel.btn_iniciar.text()


def test_orden_por_tipo(pagina, copia):
    pagina.recibir_archivos([copia("imagen_con_texto.png"), copia("imagen.jpg")])
    pagina.c_orden.setCurrentIndex(1)
    assert [os.path.basename(f["path"]) for f in pagina.modelo.filas] == ["imagen.jpg", "imagen_con_texto.png"]


def test_agregar_no_cierra_el_editor(pagina, copia):
    jpg, mp3 = copia("imagen.jpg"), copia("01 audio.mp3")
    pagina.recibir_archivos([jpg])
    pagina.editar(jpg)
    campos = dict(pagina._campos)
    assert campos and pagina.pila.currentIndex() == 1
    pagina.recibir_archivos([mp3])
    assert pagina._ruta_edicion == jpg and pagina.pila.currentIndex() == 1 and pagina._campos == campos
    assert len(pagina._cola) == 2


def test_guardar_escribe_y_quita_de_la_cola(pagina, copia, qtbot):
    mp3 = copia("01 audio.mp3")
    pagina.recibir_archivos([mp3])
    pagina.editar(mp3)
    pagina._fila_campo("Título", "Desde la 4.0", "audio:title")
    pagina.guardar()
    assert pagina._ocupado and not pagina.b_volver.isEnabled()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    assert pagina.avisos[-1][1] == "Guardado" and pagina._cola == []
    assert pagina.pila.currentIndex() == 0
    assert {f["key"]: f["value"] for f in mlab_read(mp3)["fields"]}["audio:title"] == "Desde la 4.0"


def test_error_al_guardar_conserva_lo_escrito(pagina, copia, qtbot, monkeypatch):
    from deus_machina.ui.paginas import metadatos as m
    monkeypatch.setattr(m, "mlab_write", lambda *_a: (False, "fallo de prueba", None))
    mp3 = copia("01 audio.mp3")
    pagina.recibir_archivos([mp3])
    pagina.editar(mp3)
    pagina._fila_campo("Título", "No perder esto", "audio:title")
    pagina.guardar()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    assert pagina.avisos[-1][0] == "error" and "fallo de prueba" in pagina.avisos[-1][2]
    assert pagina.pila.currentIndex() == 1 and pagina._campos["audio:title"].text() == "No perder esto"
    assert pagina.b_guardar.isEnabled() and len(pagina._cola) == 1


def test_guardar_solo_la_caratula(pagina, copia, qtbot):
    mp3, png = copia("01 audio.mp3"), copia("imagen_con_texto.png")
    pagina.recibir_archivos([mp3])
    pagina.editar(mp3)
    pagina._caratula_pendiente = png
    pagina.guardar()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    assert pagina.avisos[-1][1] == "Guardado" and _audio_cover(mp3)


def test_sanitizar_uno_informa_y_quita_de_la_cola(pagina, copia, qtbot):
    jpg = copia("imagen.jpg")
    pagina.recibir_archivos([jpg])
    pagina.accion_fila("limpiar", jpg)
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    assert pagina.avisos[-1][1] == "Sanitizado" and "_CLEAN" in pagina.avisos[-1][2]
    assert pagina._cola == [] and pagina.panel.barra.maximum() > 0


def test_sanitizar_todo_registra_la_actividad(pagina, copia, qtbot):
    from deus_machina.ui.actividad import actividad
    jpg, mp3 = copia("imagen.jpg"), copia("01 audio.mp3")
    antes = {jpg: huella(jpg), mp3: huella(mp3)}
    pagina.recibir_archivos([jpg, mp3])
    pagina.sanitizar_todo()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=30000)
    assert pagina.avisos[-1][1] == "Sanitización Completa" and pagina._cola == []
    assert {jpg: huella(jpg), mp3: huella(mp3)} == antes
    hecho = actividad.recientes[0]
    assert hecho["modulo"] == "metadatos" and hecho["estado"] == "ok" and hecho["carpeta"] == os.path.dirname(jpg)
    assert not pagina.trabajos_en_curso()


def test_solo_analisis_no_ofrece_sanitizar(pagina, tmp_path):
    raw = tmp_path / "foto.dng"
    raw.write_bytes(b"\0" * 16)
    pagina.recibir_archivos([str(raw)])
    assert not pagina.panel.btn_iniciar.isEnabled() and "solo analizables" in pagina.lbl_info.text()


def test_dialogos_se_arman(pagina, copia):
    from deus_machina.ui.paginas import metadatos as m
    assert m._DialogoInforme(pagina, mlab_analyze(copia("imagen.jpg"))).windowTitle() == "Informe de metadatos"
    assert m._DialogoFormatos(pagina).windowTitle() == "Capacidades Metadata Lab"


def test_guardar_como_copia_no_toca_el_original(pagina, copia, qtbot):
    """Con la casilla activada (así viene) los cambios van a una copia «_editado»."""
    from deus_machina.nucleo import config
    mp3 = copia("01 audio.mp3")
    antes = huella(mp3)
    pagina.chk_copia.setChecked(True)
    assert config.leer()["meta_copia"] is True
    pagina.recibir_archivos([mp3])
    pagina.editar(mp3)
    pagina._fila_campo("Título", "En la copia", "audio:title")
    pagina.guardar()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    copia_editada = os.path.splitext(mp3)[0] + "_editado.mp3"
    assert huella(mp3) == antes and os.path.isfile(copia_editada)
    assert {f["key"]: f["value"] for f in mlab_read(copia_editada)["fields"]}["audio:title"] == "En la copia"
    assert "copia" in pagina.avisos[-1][2] and pagina._cola == []


def test_la_copia_nunca_pisa_otra_y_si_falla_no_queda(pagina, copia, qtbot, monkeypatch):
    from deus_machina.ui.paginas import metadatos as m
    mp3 = copia("01 audio.mp3")
    ya_estaba = os.path.splitext(mp3)[0] + "_editado.mp3"
    with open(ya_estaba, "wb") as fh:
        fh.write(b"no me pises")
    monkeypatch.setattr(m, "mlab_write", lambda *_a: (False, "fallo de prueba", None))
    pagina.chk_copia.setChecked(True)
    pagina.recibir_archivos([mp3])
    pagina.editar(mp3)
    pagina._fila_campo("Título", "x", "audio:title")
    pagina.guardar()
    qtbot.waitUntil(lambda: not pagina._ocupado, timeout=15000)
    assert open(ya_estaba, "rb").read() == b"no me pises"
    assert not os.path.exists(os.path.splitext(mp3)[0] + "_editado (1).mp3")       # la copia a medias se quitó


def test_la_casilla_de_copia_viene_activada(qtbot, qapp, monkeypatch):
    from deus_machina.nucleo import config
    from deus_machina.ui.paginas import metadatos as m
    guardado = {}
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    p = m.Pagina(None)
    qtbot.addWidget(p)
    assert p.chk_copia.isChecked()
    p.chk_copia.setChecked(False)
    assert guardado == {"meta_copia": False}
    p2 = m.Pagina(None)
    qtbot.addWidget(p2)
    assert not p2.chk_copia.isChecked()


def test_analizar_no_congela_y_muestra_el_informe(pagina, copia, qtbot, monkeypatch):
    from deus_machina.ui.paginas import metadatos as m
    abiertos = []
    monkeypatch.setattr(m._DialogoInforme, "exec", lambda self: abiertos.append(self.windowTitle()))
    pagina.analizar(copia("imagen.jpg"))
    assert not abiertos                                   # la lectura va en un hilo
    qtbot.waitUntil(lambda: bool(abiertos), timeout=15000)
    assert abiertos == ["Informe de metadatos"]


def test_mov_guarda_la_descripcion_y_no_la_pierde_al_editar_otra_cosa(fabrica):
    """FFmpeg no la escribe en los .mov: decía que se guardó y no quedaba."""
    origen = fabrica.video("grabado.mov", dur=1)
    valores = lambda r: {c["key"]: c["value"] for c in mlab_read(r)["fields"]}
    ok, error, uno = mlab_write(origen, {"video:title": "Título", "video:description": "Descripción «larga»"})
    assert ok, error
    assert valores(uno)["video:description"] == "Descripción «larga»" and valores(uno)["video:title"] == "Título"
    ok, error, dos = mlab_write(uno, {"video:title": "Otro"})
    assert ok, error
    assert valores(dos)["video:description"] == "Descripción «larga»" and valores(dos)["video:title"] == "Otro"
    ok, error, tres = mlab_write(dos, {"video:description": ""})
    assert ok and "video:description" not in valores(tres), error
    limpio = mlab_sanitize(dos)
    assert limpio["ok"] and not {"video:description", "video:title"} & set(valores(limpio["dst"]))
