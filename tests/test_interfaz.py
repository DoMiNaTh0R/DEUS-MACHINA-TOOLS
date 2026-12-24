"""
La interfaz en cualquier pantalla: escala, temas claros y oscuros, soltar en cualquier parte y orden
de los atajos. Sin abrir ninguna ventana y sin tocar los datos reales.
"""
import os

import pytest
from PySide6.QtCore import QEvent, QPoint, QSize
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from deus_machina.nucleo import carga, config
from deus_machina.ui.tema import motor
from deus_machina.ui.tema.escala import MINIMO_ALTO, MINIMO_ANCHO, escala, factor_para, piso_de_pantalla, px
from deus_machina.ui.tema.tokens import (GRUPOS_LATERAL, MARCA, MODULOS, ORDEN_MENU, ROJO_TEXTO, TEMAS, TEMAS_CLAROS, TEMAS_OSCUROS, contraste,
                                         es_claro, oscurecer_hasta, tokens)


@pytest.fixture
def ui(qtbot, qapp, monkeypatch):
    from deus_machina.ui import puente
    guardado = {}
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    monkeypatch.setattr(config, "leer", lambda: dict(guardado))
    puente.instalar()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)    # lo que dejó la prueba anterior
    motor.instalar(qapp)
    yield qtbot
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # Lo que quedó sin dueño (modelos, delegados) se libera aquí, en el hilo de la interfaz: si lo recoge el
    # recolector desde un hilo de trabajo de otra prueba, Qt destruye objetos fuera de su hilo y el proceso se cae
    carga.recolectar()
    motor.aplicar("Cyberpunk City", guardar=False)
    escala.fijar(1.0, 1.0)


@pytest.fixture
def ventana(ui, monkeypatch):
    from deus_machina.ui import ventana as mod
    monkeypatch.setattr(mod.QTimer, "singleShot", lambda *_a: None)
    monkeypatch.setattr(mod, "salir_ya", lambda _c=0: None)
    monkeypatch.setattr(mod.VentanaPrincipal, "_alto_pantalla", lambda _s: 1080)
    v = mod.VentanaPrincipal()
    v._cierre_forzado = True
    yield v
    from deus_machina.servicios.ocr import extraer
    from deus_machina.ui import actualizaciones
    actualizaciones.estado.ventana = None
    extraer.motor.on_estado = None      # la página de OCR que se borra ya no debe recibir avisos del motor
    v.close()
    v.deleteLater()


def _esperar(condicion, limite=5.0):
    """Deja correr la interfaz hasta que se cumpla (lo que vuelve de un hilo llega por la cola de eventos)."""
    import time
    fin = time.monotonic() + limite
    while not condicion() and time.monotonic() < fin:
        QApplication.processEvents()
        time.sleep(0.01)
    assert condicion()


# --- cuánto crece -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("ancho,alto,pantalla,esperado", [
    (1280, 641, 720, 1.0),      # 1080p al 150 %, maximizada
    (1536, 785, 864, 1.0),      # 1080p al 125 %
    (1240, 800, 1080, 1.0),     # el tamaño de siempre
    (1920, 1001, 1080, 1.1),    # 1080p al 100 %
    (1706, 881, 960, 1.05),     # 1440p al 150 %
    (2048, 1073, 1152, 1.15),   # 1440p al 125 %
    (2560, 1361, 1440, 1.3),    # 1440p al 100 % y 4K al 150 %
    (3072, 1649, 1728, 1.4),    # 4K al 125 %
    (3840, 2081, 2160, 1.65),   # 4K al 100 %
])
def test_cuanto_crece_en_cada_pantalla(ancho, alto, pantalla, esperado):
    assert factor_para(ancho, alto, pantalla) == pytest.approx(esperado)


def test_en_4k_una_ventana_pequena_no_queda_diminuta():
    assert factor_para(1240, 800, 2160) == pytest.approx(1.35)
    assert piso_de_pantalla(1440) == 1 and piso_de_pantalla(1080) == 1


def test_la_ventana_nunca_pide_mas_de_lo_que_mide():
    """Lo mínimo crece con la escala, pero siempre menos que la ventana que la provocó."""
    for ancho in range(1240, 3900, 40):
        f = factor_para(ancho, 2081, 0)
        assert MINIMO_ANCHO * f <= ancho
    for alto in range(800, 2100, 40):
        f = factor_para(3840, alto, 0)
        assert MINIMO_ALTO * f <= alto


def test_cambiar_la_escala_se_aplica_y_se_deshace_exacto(ui):
    from deus_machina.ui.widgets.base import boton, combo, etiqueta, fila, icono
    caja = QWidget()
    ui.addWidget(caja)
    l, ic, b, c = etiqueta("Texto", 13, 600), icono("x", "#ff0000", 16), boton("Hola", "normal", "x", alto=32), combo(["a"], alto=30)
    lay = fila(l, ic, b, c, espacio=10, margenes=(20, 10, 20, 10))
    caja.setLayout(lay)
    antes = (l.font().pixelSize(), b.height(), c.height(), ic.width(), lay.spacing(), lay.contentsMargins().left())
    assert antes == (13, 32, 30, 16, 10, 20)

    escala.fijar(1.5)
    assert (l.font().pixelSize(), b.height(), c.height(), ic.width(), lay.spacing(), lay.contentsMargins().left()) == (20, 48, 45, 24, 15, 30)
    assert b.iconSize() == QSize(24, 24) and b.font().pixelSize() == 20
    # Varias vueltas: los márgenes salen de lo que dice el código, no se acumula el redondeo
    escala.fijar(1.3)
    escala.fijar(1.0)
    assert (l.font().pixelSize(), b.height(), c.height(), ic.width(), lay.spacing(), lay.contentsMargins().left()) == antes


def test_los_iconos_salen_a_los_pixeles_de_la_pantalla(ui):
    from deus_machina.ui.tema.iconos import logo, pix
    escala.fijar(1.0, 1.5)
    pm = pix("x", "#ffffff", 16)
    assert pm.devicePixelRatio() == 1.5 and pm.width() == 24
    assert logo(64).width() == 96 and logo(64).devicePixelRatio() == 1.5


# --- que quepa en todas las resoluciones ------------------------------------------------------------------
def test_todo_cabe_en_1080p_al_150(ventana, qapp):
    """1920x1080 al 150 % son 1280x720: quitando barra de tareas y título quedan 1280x641. La 4.0 inicial pedía 690 de alto."""
    from deus_machina.ui.ventana import PAGINAS
    assert ventana.minimumWidth() <= 1280 and ventana.minimumHeight() <= 641
    for clave in PAGINAS:
        ventana.ir_a(clave)
        qapp.processEvents()
        ancho = ventana.lateral.minimumSizeHint().width() + ventana.pagina(clave).minimumSizeHint().width()
        alto = max(ventana.lateral.minimumSizeHint().height(), ventana.pagina(clave).minimumSizeHint().height())
        assert ancho <= MINIMO_ANCHO, clave
        assert alto <= MINIMO_ALTO, clave


def test_con_archivos_tampoco_se_ensancha(ventana, qapp):
    ventana.ir_a("pdf")
    pdf = ventana.pagina("pdf")
    pdf.l_unir.modelo.agregar(["D:/un archivo con un nombre muy largo.pdf"])
    pdf.l_unir._refrescar()
    ventana.ir_a("metadatos")
    meta = ventana.pagina("metadatos")
    meta._cola = [{"path": "D:/a.jpg", "editable": True, "clean": True, "label": "JPG"}]
    meta._refrescar()
    qapp.processEvents()
    lateral = ventana.lateral.minimumSizeHint().width()
    assert lateral + pdf.minimumSizeHint().width() <= MINIMO_ANCHO
    assert lateral + meta.minimumSizeHint().width() <= MINIMO_ANCHO


def test_restaurar_no_queda_atorada_en_el_tamano_grande(ventana, qapp):
    """Con la interfaz crecida al maximizar, volver al tamaño normal debe poder hacerse."""
    ventana.ir_a("metadatos")
    ventana.resize(2560, 1361)
    ventana._medir_escala()
    qapp.processEvents()
    assert escala.f == pytest.approx(1.3)
    ventana.resize(1240, 800)
    ventana._medir_escala()
    qapp.processEvents()
    assert escala.f == 1.0 and ventana.width() == 1240


def test_las_listas_vuelven_a_medir_sus_filas(ventana, qapp):
    ventana.ir_a("video")
    lista = ventana.pagina("video")._listas["convert"]
    lista.modelo.agregar(["D:/a.mp4", "D:/b.mp4"])
    lista._refrescar()
    ventana.show()
    qapp.processEvents()
    alto = lista.vista.visualRect(lista.modelo.index(0)).height()
    ventana.resize(2560, 1361)
    ventana._medir_escala()
    qapp.processEvents()
    assert lista.vista.visualRect(lista.modelo.index(0)).height() == pytest.approx(alto * 1.3, abs=2)


# --- temas ------------------------------------------------------------------------------------------------
def test_hay_doce_temas_oscuros_y_siete_claros():
    assert len(TEMAS) == 19 and len(TEMAS_OSCUROS) == 12 and len(TEMAS_CLAROS) == 7
    for de_siempre in ("Cyberpunk City", "Black Iron", "Obsidian Shard", "Nebula Space", "Forest Mist", "Neon Rain", "Void Echo", "Deep Ember"):
        assert de_siempre in TEMAS
    assert all(es_claro(b) for b in TEMAS_CLAROS.values()) and not any(es_claro(b) for b in TEMAS_OSCUROS.values())


@pytest.mark.parametrize("nombre", TEMAS)
def test_el_texto_se_lee_en_cada_tema(nombre):
    t = tokens(TEMAS[nombre])
    for fondo in (t.fondo, t.sup1, t.lateral, t.pozo):
        assert contraste(t.txt, fondo) >= 7, fondo
        assert contraste(t.txt2, fondo) >= 4.5, fondo
    assert contraste(t.txt3, t.sup1) >= 3.5


@pytest.mark.parametrize("nombre", TEMAS_CLAROS)
def test_los_colores_de_los_modulos_se_leen_en_los_temas_claros(nombre, ui):
    motor.aplicar(nombre, guardar=False)
    t = motor.t()
    assert t.claro
    for color in [m.brillante for m in MODULOS.values()] + [MARCA, ROJO_TEXTO]:
        assert contraste(motor.legible(color), t.sup1) >= 4.5, color
    assert motor.legible("#ffffff") == "#ffffff"     # solo se usa sobre rellenos de color


def test_en_los_temas_oscuros_los_colores_no_se_tocan(ui):
    motor.aplicar("Cyberpunk City", guardar=False)
    assert motor.legible(MODULOS["video"].brillante) == MODULOS["video"].brillante


def test_oscurecer_conserva_el_tono():
    assert oscurecer_hasta("#000000", "#ffffff") == "#000000"
    assert contraste(oscurecer_hasta("#62b0f0", "#ffffff"), "#ffffff") >= 4.5


def test_cambiar_a_un_tema_claro_con_todo_abierto(ventana, qapp):
    """Lo que ya está en pantalla cambia: etiquetas con color e iconos, sin rearmar nada."""
    ventana.ir_a("video")
    p = ventana.pagina("video")
    titulo = p.banda.lbl_titulo
    motor.aplicar("Cyberpunk City", guardar=False)
    assert MODULOS["video"].brillante in titulo.styleSheet()
    motor.aplicar("Arctic Frost", guardar=False)
    assert "#ffffff" in titulo.styleSheet()     # en los claros la cabecera es del color puro del módulo, con letras blancas
    for clave in ventana._paginas:
        ventana.ir_a(clave)
        qapp.processEvents()
        ventana.grab()
    motor.aplicar("Cyberpunk City", guardar=False)
    assert MODULOS["video"].brillante in titulo.styleSheet()


def test_ajustes_muestra_todos_los_temas(ventana):
    ventana.ir_a("ajustes")
    a = ventana.pagina("ajustes")
    assert set(a.temas) == set(TEMAS)
    a.resize(700, 600)
    a._acomodar()
    pocas = a._columnas_temas
    a.resize(1600, 600)
    a._acomodar()
    assert a._columnas_temas > pocas and a._dos_columnas


def test_ajustes_cada_seccion_tiene_su_degradado_e_icono():
    from deus_machina.ui.paginas.ajustes import DEGRADADOS
    from deus_machina.ui.tema.iconos import TRAZOS
    assert set(DEGRADADOS) == {"apariencia", "gpu", "actualizaciones", "descargas", "datos"}
    assert all(i in TRAZOS for i, _c1, _c2 in DEGRADADOS.values())
    # Descargas en rojo, la tarjeta gráfica con una gráfica, los datos con una caja
    icono, c1, c2 = DEGRADADOS["descargas"]
    assert icono == "download" and int(c1[1:3], 16) > 200 and int(c2[1:3], 16) > int(c2[3:5], 16)
    assert DEGRADADOS["gpu"][0] == "tarjeta_grafica" and DEGRADADOS["datos"][0] == "caja" and DEGRADADOS["actualizaciones"][0] == "nube_bajar"


# --- soltar en cualquier parte ------------------------------------------------------------------------------
def test_ningun_control_se_queda_con_lo_que_se_suelta(ventana, qapp):
    """Si un control acepta soltar, sobre él no sale la capa ni se puede soltar nada."""
    from deus_machina.ui.ventana import PAGINAS
    assert ventana.acceptDrops()
    for clave in PAGINAS:
        ventana.ir_a(clave)
        qapp.processEvents()
        aceptan = [w for w in ventana.pagina(clave).findChildren(QWidget) if w.acceptDrops()]
        assert not aceptan, f"{clave}: {[type(w).__name__ for w in aceptan]}"


def test_la_lista_reordenable_solo_acepta_mientras_arrastra_sus_filas(ventana, monkeypatch):
    from deus_machina.ui.widgets import base, lista_archivos
    ventana.ir_a("pdf")
    vista = ventana.pagina("pdf").l_unir.vista
    assert not vista.acceptDrops() and not vista.viewport().acceptDrops()
    durante = []
    monkeypatch.setattr(base.VistaLista, "startDrag", lambda s, _a: durante.append(s.acceptDrops()), raising=False)
    lista_archivos._VistaReordenable.startDrag(vista, None)
    assert durante == [True] and not vista.acceptDrops()


def test_el_editor_de_metadatos_tampoco_acepta_soltar(ui, monkeypatch, tmp_path):
    from deus_machina.ui.paginas import metadatos as m
    p = m.Pagina(None)
    ui.addWidget(p)
    e = p._lay_editor = None
    from PySide6.QtWidgets import QVBoxLayout
    contenedor = QWidget()
    p._lay_editor = QVBoxLayout(contenedor)
    e = p._fila_campo("Título", "x", "audio:title")
    assert not e.acceptDrops()


def test_la_capa_lleva_el_color_del_modulo_que_recibe(ventana):
    from deus_machina.ui.ventana import CapaSoltar
    assert isinstance(ventana.capa, CapaSoltar)
    ventana.ir_a("video")
    assert ventana._modulo_que_recibe(["D:/a.mp4"]) is MODULOS["video"]
    assert ventana._modulo_que_recibe(["D:/a.pdf"]) is None
    ventana.ir_a("renombrar")
    assert ventana._modulo_que_recibe(["D:/a.pdf"]) is MODULOS["renombrar"]
    ventana.ir_a("descargas")
    assert ventana._modulo_que_recibe(["D:/a.mp4"]) is None
    ventana.ir_a("inicio")
    assert ventana._modulo_que_recibe(["D:/a.mp4"]) is None

    ventana.capa.fijar(MODULOS["pdf"], 3)
    titulo, detalle = ventana.capa.textos()
    assert "PDF" in titulo and "3 archivos" in detalle and "Herramientas PDF" in detalle
    ventana.capa.fijar(MODULOS["video"], 1)
    assert "este archivo" in ventana.capa.textos()[1]
    ventana.capa.fijar(None, 2)
    titulo, detalle = ventana.capa.textos()
    assert titulo == "Suelta los archivos aquí" and "2 archivos" in detalle
    ventana.capa.setGeometry(ventana.rect())
    ventana.capa.show()
    ventana.grab()      # se dibuja sin errores
    ventana.capa.hide()


def test_soltar_una_carpeta_trae_sus_archivos(ventana, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.mp4").write_bytes(b"x")
    (tmp_path / "sub" / "b.MKV").write_bytes(b"x")
    (tmp_path / "c.txt").write_text("x")
    ventana.ir_a("video")
    p = ventana.pagina("video")
    ventana._distribuir([str(tmp_path)])
    _esperar(lambda: bool(p._listas["convert"].rutas()))
    assert sorted(os.path.basename(r) for r in p._listas["convert"].rutas()) == ["a.mp4", "b.MKV"]


def test_una_carpeta_sin_nada_admitido_lo_dice(ventana, tmp_path, monkeypatch):
    from deus_machina.ui import ventana as mod
    avisos = []
    monkeypatch.setattr(mod, "aviso", lambda t, *_a: avisos.append(t))
    (tmp_path / "c.txt").write_text("x")
    ventana.ir_a("video")
    ventana._distribuir([str(tmp_path)])
    _esperar(lambda: bool(avisos))
    assert avisos and "carpeta" in avisos[0] and not ventana.pagina("video")._listas["convert"].rutas()


# --- lo vacío y lo que se agrega ------------------------------------------------------------------------------
def test_la_lista_vacia_explica_que_hacer(ui, monkeypatch, tmp_path):
    from deus_machina.ui.widgets import agregar
    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    l = ListaArchivos("film", "#111111", "#eeeeee", extensiones={".mp4"}, titulo_vacio="Agrega tus videos")
    ui.addWidget(l)
    assert l._pila.currentWidget() is l.vacio and not l._cabecera.isVisibleTo(l)
    assert l.vacio.lbl_titulo.text() == "Agrega tus videos"
    a = tmp_path / "a.mp4"
    a.write_bytes(b"x")
    # Un clic en cualquier parte del vacío abre el buscador, igual que el botón
    monkeypatch.setattr(agregar.QFileDialog, "getOpenFileNames", lambda *_x, **_k: ([str(a)], ""))
    from PySide6.QtCore import Qt
    ui.mouseClick(l.vacio, Qt.MouseButton.LeftButton)
    assert l.rutas() == [str(a)] and l._pila.currentWidget() is l.vista and l._cabecera.isVisibleTo(l)
    l.limpiar()
    assert l._pila.currentWidget() is l.vacio


def test_mientras_trabaja_no_entran_archivos(ui, monkeypatch):
    from deus_machina.ui.widgets import lista_archivos as m
    avisos = []
    monkeypatch.setattr(m, "aviso", lambda t, *_a: avisos.append(t))
    l = m.ListaArchivos("film", "#111111", "#eeeeee")
    ui.addWidget(l)
    l.bloquear(True)
    assert l.agregar(["D:/a.mp4"]) == 0 and not l.rutas() and avisos and not l.botones.isEnabled()
    l.bloquear(False)
    assert l.agregar(["D:/a.mp4"]) == 1 and l.botones.isEnabled()


def test_cada_modulo_con_archivos_tiene_botones_para_agregar(ventana):
    from deus_machina.ui.widgets.agregar import BotonesAgregar
    for clave in ("video", "audio", "imagen", "pdf", "renombrar", "ocr", "transcripcion", "metadatos"):
        ventana.ir_a(clave)
        botones = ventana.pagina(clave).findChildren(BotonesAgregar)
        assert botones, clave
        assert all(b.b_archivos.property("tipo") == "acento" for b in botones)


def test_ya_no_dice_arrastra_aqui(ventana):
    """Se puede soltar en cualquier parte: ningún cuadro debe decir que es ahí donde hay que arrastrar."""
    from deus_machina.ui.ventana import PAGINAS
    for clave in PAGINAS:
        ventana.ir_a(clave)
        for l in ventana.pagina(clave).findChildren(QLabel):
            assert "arrastra" not in l.text().lower(), f"{clave}: {l.text()}"


def test_ctrl_o_abre_el_buscador_en_cada_modulo(ventana, monkeypatch):
    from deus_machina.ui.widgets import agregar
    llamadas = []
    monkeypatch.setattr(agregar.QFileDialog, "getOpenFileNames", lambda *_x, **_k: (llamadas.append(1), ([], ""))[1])
    monkeypatch.setattr(agregar.QFileDialog, "getOpenFileName", lambda *_x, **_k: (llamadas.append(1), ("", ""))[1])
    for clave in ("video", "audio", "imagen", "pdf", "renombrar", "ocr", "transcripcion", "metadatos"):
        ventana.ir_a(clave)
        antes = len(llamadas)
        ventana.pagina(clave).buscar_archivos()
        assert len(llamadas) == antes + 1, clave


# --- atajos y barra lateral -----------------------------------------------------------------------------------
def _atajo(ventana, tecla):
    from PySide6.QtGui import QKeySequence, QShortcut
    return next(a for a in ventana.findChildren(QShortcut) if a.key() == QKeySequence(tecla))


def test_los_atajos_siguen_el_orden_de_la_barra_lateral(ventana):
    orden_barra = [k for _titulo, claves in GRUPOS_LATERAL for k in claves]
    assert list(ORDEN_MENU) == orden_barra and [k for k in ventana.lateral._items if k in MODULOS] == orden_barra
    for i, clave in enumerate(orden_barra, start=1):
        _atajo(ventana, f"Ctrl+{i}").activated.emit()
        assert ventana._actual == clave
        assert f"Ctrl+{i}" in ventana.lateral._items[clave].toolTip()


def test_inicio_sigue_el_mismo_orden(ventana):
    from deus_machina.ui.paginas.inicio import _TarjetaModulo
    ventana.ir_a("inicio")
    tarjetas = ventana.pagina("inicio").findChildren(_TarjetaModulo)
    assert [t._m.clave for t in tarjetas] == list(ORDEN_MENU)


def test_el_logo_de_arriba_ya_no_es_chico(ventana):
    assert ventana.lateral.logo.height() >= 60
    escala.fijar(1.3)
    assert ventana.lateral.logo.height() == px(64) and ventana.lateral.logo.pixmap().height() >= px(60)


def test_la_barra_cede_alto_en_ventanas_bajas(ventana):
    from deus_machina.ui.barra_lateral import ItemNav
    it = ventana.lateral._items["video"]
    assert it.sizeHint().height() == ItemNav.ALTO and it.minimumSizeHint().height() == ItemNav.ALTO_MINIMO
    assert ventana.lateral.minimumSizeHint().height() <= 600


# --- Descargas --------------------------------------------------------------------------------------------------
def test_incluir_metadatos_no_se_mueve_entre_video_y_audio(ventana, qapp):
    ventana.ir_a("descargas")
    ventana.show()
    p = ventana.pagina("descargas")
    qapp.processEvents()

    def _x():
        return p.chk_meta.mapTo(p, QPoint(0, 0)).x()
    en_video = _x()
    p.modo.fijar("Audio", emitir=True)
    qapp.processEvents()
    assert p.contenedor.valor() == "MP3" and _x() == en_video
    p.modo.fijar("Video", emitir=True)
    qapp.processEvents()
    assert _x() == en_video


# --- Renombrador --------------------------------------------------------------------------------------------------
@pytest.fixture
def renombrar(ventana):
    ventana.ir_a("renombrar")
    return ventana.pagina("renombrar")


def test_renombrador_panel_a_la_derecha_y_lista_en_columnas(renombrar, ui, tmp_path, qapp):
    from deus_machina.ui.paginas.renombrar import _columnas, _icono_de
    from deus_machina.ui.widgets.panel_opciones import PanelOpciones
    assert renombrar.findChildren(PanelOpciones)
    assert renombrar._pila.currentIndex() == 0 and not renombrar._cabecera.isVisibleTo(renombrar)
    a = tmp_path / "foto.jpg"
    a.write_bytes(b"x")
    renombrar.recibir_archivos([str(a)])
    assert renombrar._pila.currentIndex() == 1 and renombrar._cabecera.isVisibleTo(renombrar)
    assert renombrar.modelo.filas[0]["new_name"] == "foto 01.jpg"
    renombrar.grab()
    x_actual, ancho_actual, x_flecha, ancho_flecha, x_nuevo, ancho_nuevo = _columnas(600)
    assert x_actual + ancho_actual == x_flecha and x_flecha + ancho_flecha == x_nuevo and x_nuevo + ancho_nuevo <= 600
    assert ancho_nuevo > ancho_actual      # lo importante es cómo va a quedar
    assert _icono_de("a.JPG") == "image" and _icono_de("a.mp4") == "film" and _icono_de("a.mp3") == "music"
    assert _icono_de("a.pdf") == "pdf" and _icono_de("a.xyz") == "archivo"


def test_renombrador_quitar_una_fila_con_su_x(renombrar, ui, tmp_path, qapp):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    rutas = []
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text(n)
        rutas.append(str(tmp_path / n))
    renombrar.recibir_archivos(rutas)
    renombrar.vista.resize(600, 300)
    delegado = renombrar.vista.itemDelegate()
    idx = renombrar.modelo.index(0)
    from PySide6.QtWidgets import QStyleOptionViewItem
    opt = QStyleOptionViewItem()
    opt.rect = renombrar.vista.visualRect(idx)
    centro = QPointF(delegado._rect_x(opt.rect).center())
    ev = QMouseEvent(QEvent.Type.MouseButtonRelease, centro, centro, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier)
    assert delegado.editorEvent(ev, renombrar.modelo, opt, idx)
    assert [os.path.basename(f["path"]) for f in renombrar.modelo.filas] == ["b.txt"]


def test_renombrador_repetidos_en_rojo_y_sin_poder_renombrar(renombrar, tmp_path, monkeypatch):
    from deus_machina.ui.paginas import renombrar as m
    rutas = []
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text(n)
        rutas.append(str(tmp_path / n))
    renombrar.recibir_archivos(rutas)
    assert renombrar.panel.btn_iniciar.isEnabled()

    def _repetidos(filas, _op):
        for f in filas:
            f["new_name"], f["dup"] = "igual.txt", True
        return len(filas)
    monkeypatch.setattr(m.servicio, "calcular_nombres", _repetidos)
    renombrar._vista_previa()
    assert not renombrar.panel.btn_iniciar.isEnabled() and "repetidos" in renombrar.panel.lbl_estado.text()
    renombrar.grab()        # las filas repetidas se dibujan en rojo, con su alerta


def test_panel_de_opciones_no_obliga_a_la_altura(ui):
    """En una ventana baja, las opciones se desplazan en vez de empujar lo de abajo."""
    from deus_machina.ui.widgets.base import combo
    from deus_machina.ui.widgets.panel_opciones import PanelOpciones
    p = PanelOpciones("Opciones", "ajustes", "#eeeeee")
    ui.addWidget(p)
    for _ in range(30):
        p.agregar(combo(["a"]))
    assert p.minimumSizeHint().height() < 200


# --- En vivo: lo que no se ve en la interfaz sí se ve en sus textos ------------------------------------------------
def test_ningun_campo_de_texto_acepta_soltar(ventana, qapp):
    from deus_machina.ui.ventana import PAGINAS
    for clave in PAGINAS:
        ventana.ir_a(clave)
        for w in ventana.pagina(clave).findChildren(QLineEdit) + ventana.pagina(clave).findChildren(QPlainTextEdit):
            assert not w.acceptDrops(), f"{clave}: {type(w).__name__}"


def test_los_botones_apagados_se_ven_en_cualquier_tema(ui):
    from PySide6.QtGui import QIcon
    from deus_machina.ui.widgets.base import boton
    motor.aplicar("Marble Dawn", guardar=False)
    b = boton("Saltar", "corte", "saltar", "#ffffff")
    ui.addWidget(b)
    normal = b.icon().pixmap(QSize(16, 16), 1.0, QIcon.Mode.Normal).toImage()
    apagado = b.icon().pixmap(QSize(16, 16), 1.0, QIcon.Mode.Disabled).toImage()
    assert normal != apagado
    assert isinstance(b, QPushButton)


# --- revisión del 10 de noviembre ------------------------------------------------------------------------------
def test_desde_inicio_solo_entra_lo_que_el_modulo_admite(ventana, monkeypatch):
    """Soltar un video y un PDF en Inicio y elegir Videos: el PDF no entra a la lista de videos."""
    from deus_machina.ui import ventana as mod
    avisos = []
    monkeypatch.setattr(mod, "aviso", lambda t, *_a, **_k: avisos.append(t))

    class _Menu(mod.QMenu):
        def exec(self, *_a):
            return next(a for a in self.actions() if a.data() == "video")
    monkeypatch.setattr(mod, "QMenu", _Menu)
    ventana.ir_a("inicio")
    ventana._distribuir(["D:/a.mp4", "D:/b.pdf"])
    assert ventana._actual == "video"
    assert ventana.pagina("video")._listas["convert"].rutas() == ["D:/a.mp4"]
    assert avisos == ["1 archivo no es de ese módulo."]


def test_el_aviso_de_spotify_con_el_exec_de_verdad(ui, monkeypatch):
    """exec() borra el diálogo al volver: la casilla tiene que leerse antes (antes de este arreglo lanzaba RuntimeError)."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QCheckBox, QDialog

    from deus_machina.ui.dialogos import config_descargas

    def _pulsar(texto, marcar):
        def _tic():
            d = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()), None)
            if d is None:
                QTimer.singleShot(20, _tic)
                return
            d.findChild(QCheckBox).setChecked(marcar)
            next(b for b in d.findChildren(QPushButton) if b.text() == texto).click()
        QTimer.singleShot(20, _tic)

    _pulsar("Cancelar", False)
    assert config_descargas.aviso_spotify(None) is False and not config.leer().get("ocultar_aviso_spotify")
    _pulsar("Continuar", False)
    assert config_descargas.aviso_spotify(None) is True and not config.leer().get("ocultar_aviso_spotify")
    _pulsar("Continuar", True)
    assert config_descargas.aviso_spotify(None) is True and config.leer()["ocultar_aviso_spotify"] is True


def test_los_dialogos_que_se_borran_al_cerrar_devuelven_su_respuesta(ui):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog

    from deus_machina.ui.widgets import avisos

    def _tic():
        d = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()), None)
        if d is None:
            QTimer.singleShot(20, _tic)
            return
        next(b for b in d.findChildren(QPushButton) if b.text() == "Sí").click()
    QTimer.singleShot(20, _tic)
    assert avisos.preguntar(None, "Título", "¿Seguro?") is True


def test_descargas_solo_acepta_enlaces(ventana, monkeypatch):
    from deus_machina.servicios.descargas.spotify import es_url_spotify, normalizar_enlace
    from deus_machina.ui.paginas import descargas as m
    assert normalizar_enlace("https://youtu.be/abc") == "https://youtu.be/abc"
    assert normalizar_enlace(" youtube.com/watch?v=1 ") == "https://youtube.com/watch?v=1"
    for malo in ("hola", "", "--exec algo open.spotify.com", "file:///C:/x.mp4", "https://", "una frase con.punto"):
        assert normalizar_enlace(malo) is None, malo
    assert es_url_spotify("https://open.spotify.com/track/1") and es_url_spotify("open.spotify.com/album/2")
    assert not es_url_spotify("https://ejemplo.com/?x=open.spotify.com") and not es_url_spotify(None)

    avisos = []
    monkeypatch.setattr(m, "aviso", lambda t, *_a, **_k: avisos.append(t))
    ventana.ir_a("descargas")
    p = ventana.pagina("descargas")
    p.enlace.campo.setText("esto no es un enlace")
    p.agregar()
    assert avisos and p.modelo.rowCount() == 0 and p.enlace.texto() == "esto no es un enlace"


def test_al_cerrar_se_espera_a_que_cada_trabajo_limpie(ventana, monkeypatch):
    import threading
    import time
    ventana.ir_a("video")
    p = ventana.pagina("video")
    assert p.hilos_en_curso() == [] and p.espera_al_cerrar < 5
    limpio = []

    def _trabajo():
        time.sleep(0.3)
        limpio.append(1)
    h = threading.Thread(target=_trabajo, daemon=True)
    monkeypatch.setattr(type(p), "hilos_en_curso", lambda self: [h])
    h.start()
    ventana._esperar_hilos()
    assert limpio == [1]


def test_pdf_al_cerrar_corta_ghostscript(ventana):
    ventana.ir_a("pdf")
    p = ventana.pagina("pdf")
    trabajo = p.trabajos[3]
    assert p.hilos_en_curso() == []
    trabajo.ocupado, trabajo.hilo = True, object()
    p.detener_todo()
    assert trabajo.lote.cortar and p.hilos_en_curso() == [trabajo.hilo]
    assert not p.trabajos[0].lote.cortar
    trabajo.ocupado = False


def test_ghostscript_se_mata_si_se_pide_parar(tmp_path):
    """Un proceso que tardaría 30 s termina en cuanto debe_parar() dice que sí, y se avisa con _Cortado."""
    import sys
    import time

    from deus_machina.servicios import pdf
    falso = tmp_path / "gs.cmd"         # recibe los argumentos de Ghostscript, los ignora y se queda 30 s
    falso.write_text('@"' + sys.executable + '" -c "import time; time.sleep(30)"' + chr(10), encoding="utf-8")
    t0 = time.monotonic()
    with pytest.raises(pdf._Cortado):
        pdf._gs_comprimir(str(falso), str(tmp_path / "e.pdf"), str(tmp_path / "s.pdf"), "/screen", 72,
                          debe_parar=lambda: time.monotonic() - t0 > 0.5)
    assert time.monotonic() - t0 < 12


def test_el_renombrador_no_recibe_archivos_mientras_renombra(renombrar, tmp_path, monkeypatch):
    from deus_machina.ui.paginas import renombrar as m
    avisos = []
    monkeypatch.setattr(m, "aviso", lambda t, *_a, **_k: avisos.append(t))
    a = tmp_path / "a.txt"
    a.write_text("x")
    renombrar._ocupado = True
    renombrar.recibir_archivos([str(a)])
    assert avisos and not renombrar.modelo.filas and renombrar.espera_al_cerrar >= 30
    renombrar._ocupado = False


def test_un_dialogo_abierto_con_la_interfaz_agrandada_tiene_sus_margenes(ui):
    from deus_machina.ui.widgets import avisos
    escala.fijar(1.5)
    d = avisos.Dialogo(None, "Título", "Texto", [("Aceptar", True, "primario")])
    ui.addWidget(d)
    assert d.layout().contentsMargins().left() == 33 and d.layout().spacing() == 18      # 22 y 12 en el código
    escala.fijar(1.0)
    assert d.layout().contentsMargins().left() == 22 and d.layout().spacing() == 12


def test_un_aviso_sobre_una_ventana_ya_cerrada_no_rompe_el_siguiente(ui):
    """El aviso de un diálogo que se cerró y se borró quedaba en la lista y el siguiente aviso lanzaba RuntimeError."""
    from deus_machina.ui.widgets import avisos
    viejo, nuevo = QWidget(), QWidget()
    ui.addWidget(nuevo)
    viejo.show()
    nuevo.show()
    avisos.aviso("uno", "info", viejo)
    viejo.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    avisos.aviso("dos", "info", nuevo)
    assert len(avisos._visibles) == 1
