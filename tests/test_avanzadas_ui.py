"""Las opciones avanzadas en pantalla (Video y Audio): el bloque plegable, los tramos y lo que llega al trabajo."""
import os

import pytest
from conftest import duracion
from PySide6.QtWidgets import QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


@pytest.fixture
def qt(qtbot, qapp, monkeypatch):
    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base
    from deus_machina.ui.tema import motor as tema
    monkeypatch.setattr(config, "guardar", lambda **_k: None)
    monkeypatch.setattr(base, "mostrar_resumen", lambda *_a, **_k: None)
    puente.instalar()
    tema.instalar(qapp)
    return qtbot


@pytest.fixture
def avisos(monkeypatch):
    """Los avisos que salen abajo a la derecha, para leerlos."""
    vistos = []
    from deus_machina.ui.paginas import audio, video
    for m in (audio, video):
        monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: vistos.append(texto))
    return vistos


# --- el bloque plegable ---------------------------------------------------------------------------------
def test_plegable_cerrado_dice_cuantas_opciones_estan_activas(qt):
    from deus_machina.ui.widgets.base import etiqueta
    from deus_machina.ui.widgets.plegable import Plegable
    caja = QWidget()
    qt.addWidget(caja)
    p = Plegable("Opciones avanzadas", "#3498db", etiqueta("adentro"))
    p.setParent(caja)
    assert not p.abierta() and p.cuerpo.isHidden()
    assert "activa" not in p.boton.text()
    p.fijar_activas(2)
    assert p.boton.text().strip() == "Opciones avanzadas  ·  2 activas"
    p.fijar_activas(1)
    assert p.boton.text().strip().endswith("1 activa")
    p.boton.click()
    assert p.abierta() and not p.cuerpo.isHidden()
    assert not p.cuerpo.isWindow()          # nunca una ventanita suelta
    p.fijar_activas(0)
    assert "activa" not in p.boton.text()


def test_campo_de_tramo(qt):
    from deus_machina.ui.widgets.plegable import CampoTiempo
    cambios = []
    c = CampoTiempo(lambda: cambios.append(1))
    caja = QWidget()
    qt.addWidget(caja)
    caja.setLayout(c.layout)
    c.error.setParent(caja)
    assert not c.activo() and c.valores() == (None, None)
    c.desde.setText("1:20")
    c.hasta.setText("3:45")
    assert c.activo() and c.valores() == (80, 225) and cambios and c.validar() == ""
    c.hasta.setText("0:30")
    assert "después del inicio" in c.validar() and not c.error.isHidden()
    with pytest.raises(ValueError):
        c.valores()
    c.hasta.setText("abc")
    assert "no es un tiempo" in c.validar()
    c.limpiar()
    assert not c.activo() and c.error.isHidden()


# --- Video ----------------------------------------------------------------------------------------------
def test_video_las_avanzadas_llegan_al_trabajo(qt):
    from deus_machina.servicios import video as servicio
    from deus_machina.ui.paginas import video as m
    p = m.Pagina(None)
    qt.addWidget(p)
    limpio = p.opciones("convert")
    assert (limpio.desde, limpio.hasta, limpio.girar, limpio.subs_modo) == (None, None, servicio.GIROS[0], servicio.SUBS_MODOS[0])
    assert not limpio.con_filtros()
    a = p._avanzadas["convert"]
    assert not a.plegable.abierta()
    a.tramo.desde.setText("0:10")
    a.tramo.hasta.setText("1:00")
    a.exacto.setChecked(True)
    a.girar.setCurrentIndex(1)
    a.fps.setCurrentText("30")
    a.subs.setCurrentIndex(2)
    assert "5 activas" in a.plegable.boton.text()
    op = p.opciones("convert")
    assert (op.desde, op.hasta, op.corte_exacto) == (10, 60, True)
    assert (op.girar, op.fps, op.subs_modo, op.subs_archivo) == (servicio.GIROS[1], "30", servicio.SUBS_MODOS[2], "")
    # Cada pestaña tiene las suyas: lo de Convertir no se cuela en Reducir tamaño ni en Extraer audio
    assert p.opciones("compress").desde is None and p.opciones("extract").desde is None
    p._avanzadas["extract"].tramo.hasta.setText("90")
    assert p.opciones("extract").hasta == 90
    assert p._avanzadas["extract"].girar is None and p._avanzadas["compress"].exacto is None


def test_video_un_tramo_mal_escrito_no_arranca(qt, avisos, tmp_path):
    from deus_machina.ui.paginas import video as m
    p = m.Pagina(None)
    qt.addWidget(p)
    v = tmp_path / "a.mp4"
    v.write_bytes(b"0")
    p.recibir_archivos([str(v)])
    p._avanzadas["convert"].tramo.desde.setText("2:00")
    p._avanzadas["convert"].tramo.hasta.setText("1:00")
    p.iniciar()
    assert p.lote is None and "después del inicio" in avisos[-1]
    assert p._avanzadas["convert"].plegable.abierta()       # se abre para que se vea qué está mal


def test_video_gif_muestra_sus_opciones(qt):
    from deus_machina.ui.paginas import video as m
    p = m.Pagina(None)
    qt.addWidget(p)
    a = p._avanzadas["convert"]
    assert a.caja_anim.isHidden() and p.c_res.isEnabled()
    p.c_formato.setCurrentText("gif (animado)")
    assert not a.caja_anim.isHidden() and a.plegable.abierta() and not p.c_res.isEnabled()
    a.anim_ancho.setCurrentText("320 px")
    assert p.opciones("convert").anim_ancho == "320 px"
    p.c_formato.setCurrentText("mp4 (H.264)")
    assert a.caja_anim.isHidden() and p.c_res.isEnabled()


def test_video_unir_de_punta_a_punta(qt, avisos, fabrica):
    from deus_machina.ui.paginas import video as m
    p = m.Pagina(None)
    qt.addWidget(p)
    a = p._avanzadas["convert"]
    a.unir.setChecked(True)
    assert p.panel.btn_iniciar.text() == "UNIR VIDEOS" and not a.tramo.desde.isEnabled()
    uno, dos = fabrica.video("uno.mp4", dur=2), fabrica.video("dos.mp4", dur=2)
    p.recibir_archivos([uno])
    p.iniciar()
    assert p.lote is None and "al menos dos" in avisos[-1]
    p.recibir_archivos([dos])
    p._listas["convert"].ordenar("nombre")          # dos.mp4 va primero: el unido lleva su nombre
    p.iniciar()
    assert p.lote is not None
    qt.waitUntil(lambda: p.lote is None, timeout=60000)
    salida = os.path.join(os.path.dirname(uno), "dos_unido.mp4")
    assert abs(duracion(salida) - 4.0) < 0.3
    assert "2 videos unidos" in p.panel.lbl_contador.text()
    a.unir.setChecked(False)
    assert p.panel.btn_iniciar.text() == "INICIAR CONVERSIÓN" and a.tramo.desde.isEnabled()
    p.detener_todo()


# --- Audio ----------------------------------------------------------------------------------------------
def test_audio_la_edicion_llega_al_trabajo(qt):
    from deus_machina.servicios import audio as servicio
    from deus_machina.ui.paginas import audio as m
    p = m.Pagina(None)
    qt.addWidget(p)
    assert not p.opciones().con_edicion()
    p.tramo.desde.setText("0:30")
    p.silencios.setCurrentIndex(2)
    p.partir.setCurrentIndex(1)
    assert not p.caja_minutos.isHidden() and p.caja_pausa.isHidden()
    p.minutos.setText("2,5")
    p.normalizar.setChecked(True)
    p.canales.setCurrentIndex(1)
    assert "3 activas" in p.editar.boton.text() and "2 activas" in p.avanzadas.boton.text()
    op = p.opciones()
    assert (op.desde, op.hasta, op.silencios, op.partir, op.partir_minutos) == (30, None, servicio.SILENCIOS[2], servicio.PARTIR[1], 2.5)
    assert op.normalizar and op.canales == servicio.CANALES[1] and op.frecuencia == servicio.FRECUENCIAS[0]
    p.partir.setCurrentIndex(2)
    p.pausa.setCurrentText("3 s")
    assert p.caja_minutos.isHidden() and not p.caja_pausa.isHidden() and p.opciones().partir_pausa == 3.0


def test_audio_minutos_mal_escritos_no_arranca(qt, avisos, tmp_path):
    from deus_machina.ui.paginas import audio as m
    p = m.Pagina(None)
    qt.addWidget(p)
    a = tmp_path / "a.mp3"
    a.write_bytes(b"0")
    p.recibir_archivos([str(a)])
    p.partir.setCurrentIndex(1)
    p.minutos.setText("muchos")
    p.iniciar()
    assert p.lote is None and "cuántos minutos" in avisos[-1]


def test_audio_unir_de_punta_a_punta(qt, avisos, fabrica):
    from deus_machina.ui.paginas import audio as m
    p = m.Pagina(None)
    qt.addWidget(p)
    p.tramo.desde.setText("0:01")           # con Unir marcado, el recorte no cuenta
    p.unir.setChecked(True)
    assert p.panel.btn_iniciar.text() == "UNIR AUDIOS" and p.opciones().desde is None
    uno, dos = fabrica.audio("uno.mp3", dur=2), fabrica.audio("dos.mp3", dur=3, tono=660)
    p.recibir_archivos([uno, dos])
    p.iniciar()
    qt.waitUntil(lambda: p.lote is None, timeout=60000)
    assert abs(duracion(os.path.join(os.path.dirname(uno), "uno_unido.mp3")) - 5.0) < 0.3
    p.detener_todo()
