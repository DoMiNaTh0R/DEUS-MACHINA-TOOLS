"""Un solo archivo para todo un lote y la ventana para pegar varios enlaces."""
import os
import threading

import pytest

from deus_machina.servicios.archivo_unico import SEPARADOR, ArchivoUnico

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


class Seg:
    def __init__(self, inicio, fin, texto):
        self.start, self.end, self.text = inicio, fin, texto


def leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return f.read()


# --- el archivo único -----------------------------------------------------------------
def test_sin_resultados_no_crea_nada(tmp_path):
    u = ArchivoUnico("Unido", ".txt")
    assert u.ruta is None and u.partes == 0 and os.listdir(tmp_path) == []


def test_txt_junta_cada_bloque_con_su_titulo(tmp_path):
    u = ArchivoUnico("Texto unido OCR", ".txt", ["Generado por DEUS MACHINA | TOOLS"])
    r1 = u.agregar_texto(str(tmp_path), "uno.pdf", "Hola\n")
    r2 = u.agregar_texto(str(tmp_path / "otra"), "dos.png", "Mundo")
    assert r1 == r2 and os.path.dirname(r1) == str(tmp_path) and u.partes == 2
    assert os.path.basename(r1).startswith("Texto unido OCR ") and r1.endswith(".txt")
    assert leer(r1) == (f"Generado por DEUS MACHINA | TOOLS\n\n{SEPARADOR}\nuno.pdf\n{SEPARADOR}\nHola\n\n"
                        f"{SEPARADOR}\ndos.png\n{SEPARADOR}\nMundo\n\n")
    assert not os.path.exists(tmp_path / "otra")


def test_no_pisa_un_archivo_que_ya_existe(tmp_path, monkeypatch):
    from deus_machina.servicios import archivo_unico
    monkeypatch.setattr(archivo_unico.time, "strftime", lambda _f: "2026-11-11 10.00")
    (tmp_path / "Unido 2026-11-11 10.00.txt").write_text("de antes", encoding="utf-8")
    ruta = ArchivoUnico("Unido").agregar_texto(str(tmp_path), "a", "b")
    assert ruta != str(tmp_path / "Unido 2026-11-11 10.00.txt")
    assert (tmp_path / "Unido 2026-11-11 10.00.txt").read_text(encoding="utf-8") == "de antes"


def test_txt_de_segmentos_es_el_texto_corrido(tmp_path):
    u = ArchivoUnico("T", ".txt")
    ruta = u.agregar_segmentos(str(tmp_path), "a.mp3", [Seg(0, 1, " Hola "), Seg(1, 2, " mundo ")], 2.0)
    assert leer(ruta) == f"{SEPARADOR}\na.mp3\n{SEPARADOR}\nHola mundo\n\n"


def test_srt_sigue_la_numeracion_y_los_tiempos(tmp_path):
    u = ArchivoUnico("T", ".srt")
    u.agregar_segmentos(str(tmp_path), "a.mp3", [Seg(0, 1.5, "Uno"), Seg(1.5, 3, "Dos")], 10.0)
    ruta = u.agregar_segmentos(str(tmp_path), "b.mp3", [Seg(0.25, 2, "Tres")], 4.0)
    assert leer(ruta) == ("1\n00:00:00,000 --> 00:00:01,500\nUno\n\n"
                          "2\n00:00:01,500 --> 00:00:03,000\nDos\n\n"
                          "3\n00:00:10,250 --> 00:00:12,000\nTres\n\n")


def test_vtt_marca_cada_archivo_con_una_nota(tmp_path):
    u = ArchivoUnico("T", ".vtt")
    u.agregar_segmentos(str(tmp_path), "a --> b.mp3", [Seg(0, 1, "Uno")], None)     # sin duración: el final del último
    ruta = u.agregar_segmentos(str(tmp_path), "c.mp3", [Seg(0, 1, "Dos")], 5.0)
    assert leer(ruta) == ("WEBVTT\n\nNOTE a → b.mp3\n\n00:00:00.000 --> 00:00:01.000\nUno\n\n"
                          "NOTE c.mp3\n\n00:00:01.000 --> 00:00:02.000\nDos\n\n")


def test_desde_varios_hilos_no_se_mezcla(tmp_path):
    u = ArchivoUnico("T", ".srt")
    hilos = [threading.Thread(target=u.agregar_segmentos, args=(str(tmp_path), f"{i}", [Seg(0, 1, f"t{i}")] * 20, 1.0))
             for i in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    bloques = leer(u.ruta).strip().split("\n\n")
    assert len(bloques) == 160 and [b.split("\n")[0] for b in bloques] == [str(i) for i in range(1, 161)]


# --- separar los enlaces pegados ---------------------------------------------------------
def test_separar_enlaces():
    from deus_machina.ui.dialogos.varios_enlaces import separar_enlaces
    texto = """
        https://www.youtube.com/watch?v=a
        youtube.com/watch?v=b,   https://www.youtube.com/watch?v=a
        hola que tal
        https://open.spotify.com/track/x;
    """
    enlaces, malos = separar_enlaces(texto)
    assert enlaces == ["https://www.youtube.com/watch?v=a", "https://youtube.com/watch?v=b", "https://open.spotify.com/track/x"]
    assert malos == 1
    assert separar_enlaces("") == ([], 0)
    assert separar_enlaces("https://x.com/a,https://x.com/b") == (["https://x.com/a", "https://x.com/b"], 0)


# --- la ventana, de verdad (exec real) --------------------------------------------------
@pytest.fixture
def qt(qtbot, qapp):
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)
    return qtbot


def _con_la_ventana(accion):
    """Corre accion(dialogo) en cuanto aparece la ventana modal."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog

    def _buscar():
        d = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()), None)
        if d is None:
            QTimer.singleShot(20, _buscar)
        else:
            accion(d)
    QTimer.singleShot(0, _buscar)


def test_la_ventana_devuelve_los_enlaces(qt):
    from PySide6.QtWidgets import QPlainTextEdit, QPushButton
    from deus_machina.ui.dialogos.varios_enlaces import pedir_enlaces
    vistos = {}

    def _llenar(d):
        caja = d.findChild(QPlainTextEdit)
        caja.setPlainText("https://x.com/a\nno es enlace\nhttps://x.com/b\nhttps://x.com/a")
        boton = next(b for b in d.findChildren(QPushButton) if b.text().startswith("AGREGAR"))
        vistos["texto"], vistos["activo"] = boton.text(), boton.isEnabled()
        boton.click()
    _con_la_ventana(_llenar)
    assert pedir_enlaces(None, titulo="Prueba", detalle="x") == ["https://x.com/a", "https://x.com/b"]
    assert vistos == {"texto": "AGREGAR 2", "activo": True}


def test_la_ventana_vacia_no_deja_aceptar_y_cancelar_da_none(qt):
    from PySide6.QtWidgets import QPushButton
    from deus_machina.ui.dialogos.varios_enlaces import pedir_enlaces
    vistos = {}

    def _cancelar(d):
        botones = {b.text().strip(): b for b in d.findChildren(QPushButton)}
        vistos["activo"] = botones["AGREGAR"].isEnabled()
        botones["Cancelar"].click()
    _con_la_ventana(_cancelar)
    assert pedir_enlaces(None, titulo="Prueba", detalle="x") is None
    assert vistos == {"activo": False}


def test_mas_del_maximo_no_se_acepta(qt, monkeypatch):
    from PySide6.QtWidgets import QPlainTextEdit, QPushButton
    from deus_machina.ui.dialogos import varios_enlaces
    monkeypatch.setattr(varios_enlaces, "MAXIMO", 2)
    vistos = {}

    def _llenar(d):
        d.findChild(QPlainTextEdit).setPlainText("https://x.com/1 https://x.com/2 https://x.com/3")
        boton = next(b for b in d.findChildren(QPushButton) if b.text().startswith("AGREGAR"))
        vistos["activo"] = boton.isEnabled()
        d.reject()
    _con_la_ventana(_llenar)
    assert varios_enlaces.pedir_enlaces(None, titulo="Prueba", detalle="x") is None and vistos == {"activo": False}


# --- ordenar la lista: el archivo único sigue ese orden --------------------------------
@pytest.fixture
def lista(qt, tmp_path):
    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    l = ListaArchivos("film", "#111111", "#eeeeee", reordenable=True)
    qt.addWidget(l)
    nombres = ["cap 10.txt", "Cap 2.txt", "anexo.txt", "cap 1.txt"]
    for i, n in enumerate(nombres):
        ruta = tmp_path / n
        ruta.write_text("x", encoding="utf-8")
        os.utime(ruta, (1_700_000_000 + i * 100, 1_700_000_000 + i * 100))     # el primero es el más antiguo
    l.agregar([str(tmp_path / n) for n in nombres])
    l.nombres = lambda: [os.path.basename(r) for r in l.rutas()]
    return l


def test_ordenar_por_nombre_cuenta_los_numeros_como_una_persona(lista):
    lista.ordenar("nombre")
    assert lista.nombres() == ["anexo.txt", "cap 1.txt", "Cap 2.txt", "cap 10.txt"]
    lista.ordenar("nombre_inv")
    assert lista.nombres() == ["cap 10.txt", "Cap 2.txt", "cap 1.txt", "anexo.txt"]


def test_ordenar_por_fecha_e_invertir(lista):
    lista.ordenar("fecha_inv")
    assert lista.nombres() == ["cap 1.txt", "anexo.txt", "Cap 2.txt", "cap 10.txt"]
    lista.ordenar("fecha")
    assert lista.nombres() == ["cap 10.txt", "Cap 2.txt", "anexo.txt", "cap 1.txt"]
    lista.ordenar("invertir")
    assert lista.nombres() == ["cap 1.txt", "anexo.txt", "Cap 2.txt", "cap 10.txt"]
    # Tras ordenar, lo demás sigue funcionando sobre la fila correcta
    lista.estado(lista.rutas()[0], "Listo")
    assert lista.modelo.filas[0]["estado"] == "Listo" and lista.modelo.filas[0]["nombre"] == "cap 1.txt"


def test_con_un_trabajo_en_curso_el_orden_no_se_toca(lista, monkeypatch):
    from PySide6.QtCore import Qt
    from deus_machina.ui.widgets import lista_archivos
    avisos = []
    monkeypatch.setattr(lista_archivos, "aviso", lambda t, *_a, **_k: avisos.append(t))
    antes = lista.nombres()
    lista.bloquear(True)
    lista.ordenar("nombre")
    lista.vista.setCurrentIndex(lista.modelo.index(0))
    lista._mover_a(3)
    assert lista.nombres() == antes and len(avisos) == 2
    assert not lista.modelo.flags(lista.modelo.index(0)) & Qt.ItemFlag.ItemIsDragEnabled and not lista._orden.isEnabled()
    lista.bloquear(False)
    lista._mover_a(3)
    assert lista.nombres() == antes[1:] + antes[:1] and lista._orden.isEnabled()


def test_el_menu_ofrece_todas_las_formas_de_ordenar(lista, monkeypatch):
    from deus_machina.ui.widgets import lista_archivos
    vistos = []

    class _Menu(lista_archivos.QMenu):
        def exec(self, *_a):
            vistos.extend(a.text() for a in self.actions())
            self.actions()[0].trigger()
    monkeypatch.setattr(lista_archivos, "QMenu", _Menu)
    lista._menu_ordenar()
    assert vistos == [t for t, _c in lista_archivos.ORDENES] and lista.nombres()[0] == "anexo.txt"


def test_la_lista_ordenable_con_miles_sigue_rapida(qt):
    import time

    from deus_machina.ui.widgets.lista_archivos import ListaArchivos
    l = ListaArchivos("film", "#111111", "#eeeeee", reordenable=True)
    qt.addWidget(l)
    l.resize(600, 500)
    t0 = time.monotonic()
    l.agregar([f"D:/no existe/video {i}.mp4" for i in range(5000)])
    l.ordenar("nombre_inv")
    l.grab()
    assert time.monotonic() - t0 < 3.0 and os.path.basename(l.rutas()[0]) == "video 4999.mp4"


def test_el_ocr_unido_sigue_el_orden_de_la_lista(qt, tmp_path, monkeypatch):
    """De punta a punta: tres PDF con texto, se ordenan Z → A y el .txt único los trae en ese orden."""
    from deus_machina.nucleo import config
    from deus_machina.nucleo.carga import fitz
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base
    from deus_machina.ui.paginas import ocr as m
    monkeypatch.setattr(config, "guardar", lambda **_k: None)
    monkeypatch.setattr(base, "mostrar_resumen", lambda *_a, **_k: None)
    puente.instalar()
    rutas = []
    for nombre in ("a.pdf", "b.pdf", "c.pdf"):
        with fitz.open() as doc:
            doc.new_page().insert_textbox(fitz.Rect(40, 40, 560, 400), f"Contenido del archivo {nombre}. " * 6)
            doc.save(tmp_path / nombre)
        rutas.append(str(tmp_path / nombre))
    p = m.Pagina(None)
    qt.addWidget(p)
    p.recibir_archivos(rutas)
    p.chk_unir.setChecked(True)
    assert not p.lbl_orden.isHidden()
    p.lista.ordenar("nombre_inv")
    p.iniciar()
    qt.waitUntil(lambda: p.lote is None, timeout=30000)
    unido = [f for f in os.listdir(tmp_path) if f.startswith("Texto unido OCR")]
    assert len(unido) == 1
    texto = leer(str(tmp_path / unido[0]))
    assert texto.index("c.pdf") < texto.index("b.pdf") < texto.index("a.pdf")
    p.detener_todo()
