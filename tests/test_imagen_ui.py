"""La pantalla de Imágenes: Redimensionar, las opciones de Quitar fondo, el peso real al comprimir y comparar."""
import os

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


@pytest.fixture
def pagina(qtbot, qapp, monkeypatch):
    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base
    from deus_machina.ui.paginas import imagen as m
    from deus_machina.ui.tema import motor as tema
    monkeypatch.setattr(config, "guardar", lambda **_k: None)
    monkeypatch.setattr(base, "mostrar_resumen", lambda *_a, **_k: None)
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos = []
    monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: p.avisos.append(texto))
    p.qt = qtbot
    yield p
    p.detener_todo()


@pytest.fixture
def foto(tmp_path):
    def _crear(nombre="foto.jpg", tam=(800, 600), color=(40, 90, 160)):
        ruta = tmp_path / nombre
        img = Image.new("RGB", tam, color)
        for x in range(0, tam[0], 7):               # algo de detalle: que comprimir tenga qué hacer
            img.putpixel((x, x % tam[1]), (255, 255, 255))
        img.save(ruta, quality=95)
        return str(ruta)
    return _crear


def test_cuatro_pestanas_y_cada_una_con_su_lista(pagina):
    from deus_machina.ui.paginas import imagen as m
    assert list(m.PESTANAS) == ["Convertir formato", "Comprimir", "Redimensionar", "Quitar fondo"]
    assert set(pagina._listas) == {"convert", "compress", "resize", "rembg"}
    pagina.tabs.fijar("Redimensionar", emitir=True)
    assert pagina.submodo == "resize" and pagina.panel.btn_iniciar.text() == "REDIMENSIONAR"


def test_formatos_nuevos_con_su_explicacion(pagina):
    assert pagina.nota_formato.isHidden()
    pagina.c_formato.setCurrentText("avif")
    assert not pagina.nota_formato.isHidden() and "mitad del peso" in pagina.nota_formato.text()
    pagina.c_formato.setCurrentText("jxl")
    assert "pocos programas" in pagina.nota_formato.text()
    pagina.c_formato.setCurrentText("png")
    assert pagina.nota_formato.isHidden()


# --- Redimensionar ---------------------------------------------------------------------------------------
def test_redimensionar_opciones_y_ejemplo(pagina, foto):
    from deus_machina.servicios.imagen import redimensionar as red
    pagina.tabs.fijar("Redimensionar", emitir=True)
    assert not pagina.caja_lado.isHidden() and pagina.caja_pct.isHidden() and pagina.t_ajuste.isHidden()
    assert pagina.lbl_ejemplo.isHidden()
    pagina.recibir_archivos([foto()])
    assert pagina.lbl_ejemplo.text() == "foto.jpg: 800×600 se queda igual"         # 1920 la ampliaría
    pagina.t_comunes.setCurrentText("Miniatura (320)")
    assert pagina.t_lado.text() == "320" and pagina.t_comunes.currentIndex() == 0
    assert pagina.lbl_ejemplo.text() == "foto.jpg: 800×600 → 320×240"
    pagina.t_modo.setCurrentText("Ancho × alto")
    assert pagina.caja_lado.isHidden() and not pagina.caja_ancho.isHidden() and not pagina.caja_alto.isHidden()
    pagina.t_ancho.setText("300")
    pagina.t_alto.setText("300")
    pagina.t_ajuste.setCurrentIndex(1)
    op = pagina.opciones_tamano()
    assert (op.modo, op.ancho, op.alto, op.ajuste, op.no_ampliar) == ("Ancho × alto", 300, 300, red.AJUSTES[1], True)
    assert pagina.lbl_ejemplo.text() == "foto.jpg: 800×600 → 300×300"
    pagina.t_modo.setCurrentText("Porcentaje")
    pagina.t_pct.setText("12,5")
    assert pagina.opciones_tamano().porcentaje == 12.5 and pagina.lbl_ejemplo.text().endswith("→ 100×75")


def test_redimensionar_un_numero_mal_escrito_no_arranca(pagina, foto):
    pagina.tabs.fijar("Redimensionar", emitir=True)
    pagina.recibir_archivos([foto()])
    pagina.t_lado.setText("grande")
    pagina.iniciar()
    assert pagina.lote is None and "Escribe un número" in pagina.avisos[-1]
    pagina.t_lado.setText("0")
    pagina.iniciar()
    assert pagina.lote is None and "entre 1 y" in pagina.avisos[-1]


def test_redimensionar_de_punta_a_punta(pagina, foto):
    pagina.tabs.fijar("Redimensionar", emitir=True)
    a, b = foto("a.jpg"), foto("b.jpg", (600, 800))
    pagina.recibir_archivos([a, b])
    pagina.t_lado.setText("400")
    pagina.iniciar()
    pagina.qt.waitUntil(lambda: pagina.lote is None, timeout=30000)
    carpeta = os.path.dirname(a)
    assert {"a_400x300.jpg", "b_300x400.jpg"} <= set(os.listdir(carpeta))


def test_la_recomendacion_de_upscayl_abre_su_pagina(pagina, monkeypatch):
    from deus_machina.ui.paginas import imagen as m
    abiertas = []
    monkeypatch.setattr(m.webbrowser, "open", abiertas.append)
    pagina.b_upscayl.click()
    assert abiertas == ["https://github.com/upscayl/upscayl"]


# --- Comprimir: primero estimado, luego real -------------------------------------------------------------
def test_comprimir_muestra_el_peso_real_al_terminar(pagina, foto):
    pagina.tabs.fijar("Comprimir", emitir=True)
    origen = foto(tam=(1200, 900))
    pagina.recibir_archivos([origen])
    assert "Estimado" in pagina.lbl_estimacion.text()
    pagina.iniciar()
    pagina.qt.waitUntil(lambda: pagina.lote is None, timeout=30000)
    assert "Real:" in pagina.lbl_estimacion.text() and "Estimado" not in pagina.lbl_estimacion.text()
    assert pagina.panel.lbl_estado.text() == "Completado"
    pagina.r_nivel.setCurrentText("Alta Compresión")         # otro nivel: vuelve a ser una estimación
    assert "Estimado" in pagina.lbl_estimacion.text()


def test_comparar_no_guarda_nada_junto_al_original(pagina, foto, monkeypatch):
    from deus_machina.ui.dialogos import comparar as dialogo
    pagina.tabs.fijar("Comprimir", emitir=True)
    pagina.comparar()
    assert "Agrega una imagen" in pagina.avisos[-1]
    origen = foto(tam=(1200, 900))
    pagina.recibir_archivos([origen])
    vistas = []
    monkeypatch.setattr(dialogo, "mostrar_comparacion", lambda _v, o, r, *_a: vistas.append((o, r)))
    pagina.r_formato.setCurrentText("Convertir a AVIF")
    pagina.comparar()
    assert not pagina.b_comparar.isEnabled()
    pagina.qt.waitUntil(lambda: bool(vistas), timeout=30000)
    original, resultado = vistas[0]
    assert original == origen and resultado.endswith("_mini.avif") and os.path.getsize(resultado) > 0
    assert os.path.dirname(resultado) != os.path.dirname(origen)
    assert os.listdir(os.path.dirname(origen)) == ["foto.jpg"]
    assert pagina.b_comparar.isEnabled()


def test_ventana_de_comparar(qtbot, qapp, foto, tmp_path):
    from deus_machina.ui.dialogos.comparar import DialogoComparar, peso
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)
    original = foto(tam=(1200, 900))
    chica = str(tmp_path / "chica.jpg")
    with Image.open(original) as img:
        img.resize((600, 450)).save(chica, quality=40)
    d = DialogoComparar(None, original, chica, "#e67e22")
    qtbot.addWidget(d)
    assert "1200×900" in d.lbl_antes.text() and "600×450" in d.lbl_despues.text() and "% menos" in d.lbl_despues.text()
    d.lienzo.resize(800, 600)
    assert d.lienzo.corte == 0.5
    marco = d.lienzo._marco()
    punto = QPointF(marco.left() + marco.width() * 0.25, marco.center().y())
    d.lienzo.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, punto, d.lienzo.mapToGlobal(QPoint(0, 0)),
                                         Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert abs(d.lienzo.corte - 0.25) < 0.01
    d.lienzo.grab()                                 # se dibuja sin errores
    assert peso(1536) == "2 KB" and peso(3 * 1024 * 1024) == "3.00 MB"


# --- Quitar fondo ----------------------------------------------------------------------------------------
def test_opciones_de_quitar_fondo(pagina, foto):
    from deus_machina.servicios.imagen import quitar_fondo as qf
    pagina.tabs.fijar("Quitar fondo", emitir=True)
    op = pagina.opciones_fondo()
    assert (op.modelo, op.fondo, op.al_sujeto, op.formato) == (qf.MODELO_FINO, qf.FONDOS[0], False, "png")
    assert qf.OpcionesFondo().modelo == qf.MODELO_FINO and "224 MB" in pagina.nota_modelo.text()       # el que viene elegido
    assert pagina.caja_color.isHidden() and pagina.caja_imagen.isHidden()
    pagina.f_modelo.setCurrentText(qf.MODELO_RAPIDO)
    assert pagina.opciones_fondo().modelo == qf.MODELO_RAPIDO and "224 MB" not in pagina.nota_modelo.text()
    pagina.f_modelo.setCurrentText(qf.MODELO_FINO)
    pagina.f_formato.setCurrentText("jpg")
    assert "se guarda en PNG" in pagina.nota_formato_fondo.text()         # JPG sin fondo no sirve
    pagina.f_fondo.setCurrentText("Color")
    assert not pagina.caja_color.isHidden() and "ligero" in pagina.nota_formato_fondo.text()
    pagina._color_fondo = "#00ff00"
    pagina.f_sujeto.setChecked(True)
    op = pagina.opciones_fondo()
    assert (op.modelo, op.fondo, op.color, op.al_sujeto, op.formato) == (qf.MODELO_FINO, "Color", "#00ff00", True, "jpg")
    pagina.f_fondo.setCurrentText("Imagen")
    assert not pagina.caja_imagen.isHidden() and pagina.caja_color.isHidden()
    pagina.recibir_archivos([foto()])
    pagina.iniciar_fondo()
    assert pagina.control_fondo.lote is None and "Elige la imagen" in pagina.avisos[-1]
    pagina._imagen_fondo = foto("playa.jpg")
    assert pagina.opciones_fondo().imagen.endswith("playa.jpg")
