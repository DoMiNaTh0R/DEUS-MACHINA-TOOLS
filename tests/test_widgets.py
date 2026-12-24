"""Piezas comunes de la interfaz, sin mostrar ventanas."""
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


@pytest.fixture(autouse=True)
def _tema(qapp):
    from deus_machina.ui import puente
    from deus_machina.ui.tema import motor
    motor.instalar(qapp)
    puente.instalar()                       # las carpetas se recorren en un hilo y vuelven por el puente


def test_etiqueta_recortada_conserva_el_texto_y_no_empuja(qtbot):
    from deus_machina.ui.widgets.base import etiqueta
    largo = "Un nombre de archivo demasiado largo para caber en tan poco espacio.mp4"
    et = etiqueta(largo, 12, recortar=Qt.TextElideMode.ElideMiddle)
    caja = QWidget()
    qtbot.addWidget(caja)
    lay = QHBoxLayout(caja)
    lay.addWidget(et)
    assert et.minimumSizeHint().width() < 40 < et.sizeHint().width()
    caja.setFixedWidth(160)
    caja.show()
    qtbot.waitUntil(lambda: et.width() < 160)
    assert et.text() == largo and et.toolTip() == largo
    visible = super(type(et), et).text()
    assert "…" in visible and visible.endswith(".mp4") and et.fontMetrics().horizontalAdvance(visible) <= et.width()
    et.setText("corto")
    assert super(type(et), et).text() == "corto" and et.toolTip() == ""


def test_panel_acepta_textos_largos_sin_ensanchar_la_ventana(qtbot):
    from deus_machina.ui.widgets.panel_accion import PanelAccion
    panel = PanelAccion("INICIAR", lambda: None, al_saltar=lambda: None, con_reloj=True)
    qtbot.addWidget(panel.widget)
    base = panel.widget.minimumSizeHint().width()
    panel.contador("12/40  —  " + "x" * 200)
    panel.estado("Procesando: " + "y" * 200)
    assert panel.widget.minimumSizeHint().width() <= base + 40


def test_el_buscador_rechaza_lo_que_no_es_del_modulo(qtbot, monkeypatch, tmp_path):
    from deus_machina.ui.widgets.agregar import BotonesAgregar
    zona = BotonesAgregar("#eeeeee", extensiones={".pdf"})
    qtbot.addWidget(zona)
    bueno, malo = str(tmp_path / "a.pdf"), str(tmp_path / "b.xyz")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_a, **_k: ([bueno, malo], ""))
    recibidos, rechazados = [], []
    zona.archivos.connect(recibidos.append)
    zona.rechazados.connect(rechazados.append)
    zona.buscar()
    assert recibidos == [[os.path.normpath(bueno)]] and rechazados == [1]


def test_agregar_una_carpeta_trae_lo_admitido_de_sus_subcarpetas(qtbot, monkeypatch, tmp_path):
    from deus_machina.ui.widgets import agregar
    (tmp_path / "sub").mkdir()
    for n in ("b.pdf", "a.txt", os.path.join("sub", "c.PDF")):
        (tmp_path / n).write_bytes(b"x")
    botones = agregar.BotonesAgregar("#eeeeee", extensiones={".pdf"})
    qtbot.addWidget(botones)
    recibidos = []
    botones.archivos.connect(recibidos.append)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a, **_k: str(tmp_path))
    botones.buscar_carpeta()
    qtbot.waitUntil(lambda: bool(recibidos), timeout=5000)       # la carpeta se recorre en un hilo
    assert recibidos == [[str(tmp_path / "b.pdf"), str(tmp_path / "sub" / "c.PDF")]]
    # Cancelar el cuadro no hace nada
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a, **_k: "")
    botones.buscar_carpeta()
    assert len(recibidos) == 1


def test_carpeta_sin_nada_admitido_avisa(qtbot, monkeypatch, tmp_path):
    from deus_machina.ui.widgets import agregar
    (tmp_path / "a.txt").write_bytes(b"x")
    botones = agregar.BotonesAgregar("#eeeeee", extensiones={".pdf"})
    qtbot.addWidget(botones)
    avisos, recibidos = [], []
    botones.archivos.connect(recibidos.append)
    monkeypatch.setattr(agregar, "aviso", lambda t, *_a, **_k: avisos.append(t))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a, **_k: str(tmp_path))
    botones.buscar_carpeta()
    qtbot.waitUntil(lambda: len(avisos) >= 2, timeout=5000)      # "Buscando…" y luego "no hay archivos"
    assert "no hay archivos" in avisos[-1] and not recibidos


def test_una_carpeta_enorme_tiene_tope(monkeypatch, tmp_path):
    from deus_machina.ui.widgets import agregar
    monkeypatch.setattr(agregar, "LIMITE_CARPETA", 3)
    for i in range(6):
        (tmp_path / f"{i}.pdf").write_bytes(b"x")
    assert len(agregar.archivos_de_carpeta(str(tmp_path))) == 3


def test_expandir_rutas_deja_los_archivos_y_abre_las_carpetas(tmp_path):
    from deus_machina.ui.widgets.agregar import expandir_rutas
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "a.pdf").write_bytes(b"x")
    (tmp_path / "d" / "a.txt").write_bytes(b"x")
    suelto = str(tmp_path / "suelto.xyz")
    assert expandir_rutas([suelto, str(tmp_path / "d")], {".pdf"}) == [suelto, str(tmp_path / "d" / "a.pdf")]


def test_tarjeta_opcion_responde_solo_si_se_puede(qtbot):
    from deus_machina.ui.widgets.tarjeta_opcion import TarjetaOpcion
    elegidas = []
    tarjeta = TarjetaOpcion("gpu", "Título", "Descripción", "#d85803", "#f7a254", "gpu")
    qtbot.addWidget(tarjeta)
    tarjeta.elegida.connect(elegidas.append)
    tarjeta.resize(280, TarjetaOpcion.ALTO)
    qtbot.mouseClick(tarjeta, Qt.MouseButton.LeftButton)
    assert elegidas == ["gpu"]
    tarjeta.fijar(atenuada=True)
    qtbot.mouseClick(tarjeta, Qt.MouseButton.LeftButton)
    tarjeta.fijar(atenuada=False, habilitada=False)
    qtbot.mouseClick(tarjeta, Qt.MouseButton.LeftButton)
    assert elegidas == ["gpu"] and not tarjeta.isEnabled()
    tarjeta.fijar(habilitada=True)
    assert tarjeta.isEnabled() and tarjeta.height() == TarjetaOpcion.ALTO


@pytest.mark.parametrize("sel,hab,aten,estado", [(True, True, False, "RTX 4060 ✓"), (False, False, False, "Sin GPU"),
                                                 (False, True, True, ""), (True, True, True, "En memoria ✓")])
def test_tarjeta_opcion_se_dibuja_en_todos_sus_estados(qtbot, sel, hab, aten, estado):
    from deus_machina.ui.widgets.tarjeta_opcion import TarjetaOpcion
    tarjeta = TarjetaOpcion("x", "Un título bastante largo para esta tarjeta", "Y una descripción que tampoco cabe entera",
                            "#d85803", "#f7a254", "rayo")
    qtbot.addWidget(tarjeta)
    tarjeta.resize(200, TarjetaOpcion.ALTO)
    tarjeta.fijar(seleccionada=sel, habilitada=hab, atenuada=aten)
    tarjeta.fijar_estado(estado, "#2cc985")
    assert not tarjeta.grab().isNull() and tarjeta.toolTip() == estado


def test_recorrer_una_carpeta_no_congela_la_interfaz(qtbot, monkeypatch, tmp_path):
    """La búsqueda corre en un hilo: la llamada vuelve al momento aunque el disco sea lento."""
    import time

    from deus_machina.ui.widgets import agregar
    (tmp_path / "a.pdf").write_bytes(b"x")
    real = agregar.buscar_en_carpetas

    def _lento(*a):
        time.sleep(0.4)
        return real(*a)
    monkeypatch.setattr(agregar, "buscar_en_carpetas", _lento)
    monkeypatch.setattr(agregar, "aviso", lambda *_a, **_k: None)
    llegadas = []
    t0 = time.monotonic()
    agregar.expandir_en_hilo([str(tmp_path)], {".pdf"}, lambda rutas, cortado: llegadas.append((rutas, cortado)))
    assert time.monotonic() - t0 < 0.2 and not llegadas
    qtbot.waitUntil(lambda: bool(llegadas), timeout=5000)
    assert llegadas == [([str(tmp_path / "a.pdf")], False)]


def test_sin_carpetas_responde_en_el_momento(tmp_path):
    from deus_machina.ui.widgets import agregar
    llegadas = []
    agregar.expandir_en_hilo(["D:/a.pdf"], {".pdf"}, lambda rutas, cortado: llegadas.append((rutas, cortado)))
    assert llegadas == [(["D:/a.pdf"], False)]


def test_un_disco_entero_tiene_tope_de_carpetas_visitadas(monkeypatch, tmp_path):
    from deus_machina.ui.widgets import agregar
    monkeypatch.setattr(agregar, "LIMITE_VISITADAS", 5)
    for i in range(4):
        (tmp_path / f"d{i}").mkdir()
        for j in range(3):
            (tmp_path / f"d{i}" / f"{j}.txt").write_bytes(b"x")
    rutas, cortado = agregar.buscar_en_carpetas([str(tmp_path)], {".pdf"})
    assert rutas == [] and cortado


def test_la_lista_con_miles_de_archivos_no_se_arrastra(qtbot):
    import time

    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    lista = ListaArchivos("film", "#111111", "#eeeeee")
    qtbot.addWidget(lista)
    rutas = [f"D:/carpeta/video {i}.mp4" for i in range(5000)]
    assert len(lista.modelo.agregar(rutas)) == 5000 and lista.modelo.agregar(rutas[:10]) == []
    t0 = time.monotonic()
    for r in rutas:
        lista._poner_detalle(r, "1 MB", 1024 * 1024)
    assert time.monotonic() - t0 < 2.0          # antes cada detalle recorría toda la lista
    lista._pintar_peso()
    assert lista._peso.text() == "4.9 GB en total"
    lista.modelo.quitar(0)
    assert lista._total == 4999 * 1024 * 1024
    lista._poner_detalle("D:/ya no está.mp4", "1 MB", 5)
    assert lista._total == 4999 * 1024 * 1024
    lista.limpiar()
    assert lista._total == 0 and lista._peso.text() == ""
