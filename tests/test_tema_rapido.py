# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""El estilo va por pantallas y por diálogos, no en la app entera: así cambiar de tema no congela la ventana."""
import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QSlider, QWidget

from deus_machina.ui.tema import motor
from deus_machina.ui.tema.escala import escala
from deus_machina.ui.tema.tokens import MODULOS, TEMAS, TEMAS_CLAROS, contraste, tokens
from deus_machina.ui.widgets.base import Ventanita, poner_al_dia


@pytest.fixture
def ventana(qtbot, qapp, monkeypatch):
    from deus_machina.servicios.ocr import extraer
    from deus_machina.ui import actualizaciones, puente
    from deus_machina.ui import ventana as modulo
    puente.instalar()
    motor.instalar(qapp)
    escala.fijar(1.0)
    motor.aplicar("Cyberpunk City", guardar=False)
    monkeypatch.setattr(modulo.QTimer, "singleShot", lambda *_a: None)      # sin preguntar por actualizaciones
    monkeypatch.setattr(modulo, "salir_ya", lambda _c=0: None)              # al cerrarla, la app termina el proceso
    monkeypatch.setattr(modulo.VentanaPrincipal, "_alto_pantalla", lambda _s: 1080)
    v = modulo.VentanaPrincipal()
    v._cierre_forzado = True
    v.resize(1240, 800)
    v.show()
    qtbot.waitExposed(v)
    v.activateWindow()
    qtbot.waitUntil(v.isActiveWindow)
    yield v
    actualizaciones.estado.ventana = None
    extraer.motor.on_estado = None
    v.close()
    v.deleteLater()
    escala.fijar(1.0)
    motor.aplicar("Cyberpunk City", guardar=False)


def _color(w, x, y):
    return w.grab().toImage().pixelColor(x, y).name()


def test_con_la_ventana_abierta_la_app_no_lleva_hoja(ventana, qapp):
    assert qapp.styleSheet() == ""
    ventana.ir_a("video")
    assert motor.t().fondo in ventana.pagina("video").styleSheet()


def test_las_pantallas_que_no_se_ven_se_visten_al_entrar(ventana, qapp):
    ventana.ir_a("audio")
    ventana.ir_a("video")
    motor.aplicar("Lagoon Breeze", guardar=False)
    nuevo = tokens(TEMAS["Lagoon Breeze"])
    audio, video = ventana.pagina("audio"), ventana.pagina("video")
    assert nuevo.fondo in video.styleSheet() and nuevo.fondo not in audio.styleSheet()
    ventana.ir_a("audio")
    assert nuevo.fondo in audio.styleSheet()
    assert not poner_al_dia(audio), "ya estaba al día"


def test_dos_cambios_seguidos_dejan_el_ultimo(ventana):
    ventana.ir_a("audio")
    ventana.ir_a("video")
    motor.aplicar("Lagoon Breeze", guardar=False)
    motor.aplicar("Black Iron", guardar=False)
    ventana.ir_a("audio")
    assert tokens(TEMAS["Black Iron"]).fondo in ventana.pagina("audio").styleSheet()
    assert tokens(TEMAS["Lagoon Breeze"]).fondo not in ventana.pagina("audio").styleSheet()


def test_el_fondo_de_la_ventana_cambia(ventana, qapp):
    ventana.ir_a("inicio")
    motor.aplicar("Peach Ember", guardar=False)
    qapp.processEvents()
    pagina = ventana.pagina("inicio")
    punto = pagina.mapTo(ventana, pagina.rect().bottomLeft())
    assert _color(ventana, punto.x() + 3, punto.y() - 3) == tokens(TEMAS["Peach Ember"]).fondo


@pytest.mark.parametrize("padre", ["ventana", "pantalla", "ninguno"])
def test_un_dialogo_siempre_sale_con_el_tema(ventana, qtbot, qapp, padre):
    ventana.ir_a("pdf")
    d = Ventanita({"ventana": ventana, "pantalla": ventana.pagina("pdf"), "ninguno": None}[padre])
    if padre == "ninguno":
        qtbot.addWidget(d)
    d.resize(200, 100)
    d.show()
    assert _color(d, 100, 50) == motor.t().fondo
    motor.aplicar("Sage Paper", guardar=False)
    qapp.processEvents()
    assert _color(d, 100, 50) == tokens(TEMAS["Sage Paper"]).fondo, "un diálogo abierto también cambia"
    d.close()


def test_todos_los_selectores_vigilan_la_rueda(ventana, qapp):
    """La rueda encima de un selector sin usar no debe cambiarle el valor, en ninguna pantalla."""
    from PySide6.QtCore import Qt
    for clave in list(ventana._fabricas) if hasattr(ventana, "_fabricas") else ["video", "audio", "imagen", "pdf", "ocr", "descargas"]:
        for w in ventana.pagina(clave).findChildren(QWidget):
            if isinstance(w, (QComboBox, QSlider)):
                assert w.focusPolicy() != Qt.FocusPolicy.WheelFocus, (clave, w)


# --- la cabecera de cada módulo en los temas claros ---------------------------------------------------------------
def _foto(ventana, banda):
    """La cabecera como se ve: con el fondo de la ventana detrás."""
    return ventana.grab(QRect(banda.mapTo(ventana, QPoint(0, 0)), banda.size())).toImage()


def _pixel(img, x, y):
    return img.pixelColor(x, y).name()


@pytest.mark.parametrize("tema_claro", sorted(TEMAS_CLAROS))
def test_la_cabecera_no_se_pierde_en_los_temas_claros(ventana, qapp, tema_claro):
    """El color del módulo sale puro (sin mezclarse con el del tema), las letras se leen y a la derecha se funde."""
    motor.aplicar(tema_claro, guardar=False)
    for clave in ("video", "pdf", "metadatos"):
        ventana.ir_a(clave)
        qapp.processEvents()
        banda, m = ventana.pagina(clave).banda, MODULOS[clave]
        img = _foto(ventana, banda)
        escala_px = img.width() / banda.width()
        fin_texto = max(l.x() + min(l.width(), l.sizeHint().width()) for l in (banda.lbl_titulo, banda.lbl_subtitulo))
        for x in (4, fin_texto):
            assert contraste("#ffffff", _pixel(img, int(x * escala_px), 6)) >= 4.5, (clave, x)
        assert contraste(_pixel(img, 4, 6), motor.t().fondo) >= 3.5
        assert contraste(_pixel(img, img.width() - 3, 6), motor.t().fondo) < 1.15
        assert "#ffffff" in banda.lbl_titulo.styleSheet() and "#ffffff" in banda.lbl_subtitulo.styleSheet()
        # Y al volver a un tema oscuro queda como siempre
        motor.aplicar("Cyberpunk City", guardar=False)
        assert m.brillante in banda.lbl_titulo.styleSheet() and banda.lbl_subtitulo.styleSheet() == ""
        motor.aplicar(tema_claro, guardar=False)


@pytest.mark.parametrize("ancho", [None, 1240, 1900])
def test_la_version_de_ytdlp_se_lee_sobre_el_color(ventana, qapp, ancho):
    """En los temas claros va en blanco y con el color puro detrás, desde que se abre la pantalla y en cada aviso."""
    motor.aplicar("Sakura Mist", guardar=False)
    ventana.resize(ventana.minimumSize() if ancho is None else QSize(ancho, 800))
    ventana.ir_a("descargas")
    p = ventana.pagina("descargas")
    for texto, color in (("Verificando versión...", None), ("Consultando PyPI...", "#888888"), ("yt-dlp 2026.12.12 (última versión)", "#2ecc71")):
        p._version(texto, color)
        qapp.processEvents()
        img, l = _foto(ventana, p.banda), p.lbl_version
        escala_px = img.width() / p.banda.width()
        assert "#ffffff" in l.styleSheet() and l.width() > 20
        for x in (4, l.x() + 1, l.x() + l.width() - 1):
            assert contraste("#ffffff", _pixel(img, int(x * escala_px), 6)) >= 4.5, (texto, x)
    motor.aplicar("Cyberpunk City", guardar=False)          # en los oscuros, el color de cada aviso
    assert "#2ecc71" in p.lbl_version.styleSheet()


def test_la_cabecera_se_repinta_entera_al_cambiar_un_texto(ventana, qapp):
    """Solo se repintaba el pedazo del texto: el color quedaba cortado hasta que algo más tapara la ventana."""
    class _Espia(QObject):
        def eventFilter(self, w, ev):
            if ev.type() == QEvent.Type.Paint:
                pintado.append(ev.region().boundingRect())
            return False
    motor.aplicar("Sakura Mist", guardar=False)
    ventana.ir_a("descargas")
    p, pintado, espia = ventana.pagina("descargas"), [], _Espia()
    p._version("Verificando versión...")
    for _ in range(5):
        qapp.processEvents()
    p.banda.installEventFilter(espia)
    p._version("yt-dlp 2026.12.12 (última versión)", "#2ecc71")
    for _ in range(5):
        qapp.processEvents()
    p.banda.removeEventFilter(espia)
    assert p.banda.rect() in pintado


@pytest.mark.parametrize("clave", ["inicio", "pdf", "video", "transcripcion"])
def test_el_color_sigue_por_debajo_de_los_botones(ventana, qapp, clave):
    motor.aplicar("Lagoon Breeze", guardar=False)
    ventana.resize(1600, 800)
    ventana.ir_a(clave)
    qapp.processEvents()
    banda = ventana.pagina(clave).banda
    img = _foto(ventana, banda)
    fin_texto = max(l.x() + min(l.width(), l.sizeHint().width()) for l in (banda.lbl_titulo, banda.lbl_subtitulo))
    fondo = QColor(motor.t().fondo)
    distancia = lambda x: sum(abs(a - b) for a, b in zip(img.pixelColor(int(x * img.width() / banda.width()), 6).getRgb()[:3], fondo.getRgb()[:3]))
    assert distancia(fin_texto + (banda.width() - fin_texto) * 0.6) > 25        # antes ya no quedaba color
    tonos = [distancia(x) for x in range(fin_texto + 20, banda.width() - 2, 8)]
    assert all(b <= a + 4 for a, b in zip(tonos, tonos[1:])) and tonos[-1] < 12         # se apaga parejo, sin escalones
