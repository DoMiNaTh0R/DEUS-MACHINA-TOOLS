"""Soltar archivos: elegir también la herramienta del módulo, y Convertir (PDF) que se acomoda a lo que le sueltan."""
import os

import pytest

from deus_machina.ui import ventana as mod
from deus_machina.ui.paginas import imagen, pdf, video
from deus_machina.ui.tema.tokens import MODULOS

from test_interfaz import ui, ventana  # noqa: F401  (las mismas fixtures)

PDF_, FOTO, WORD = "D:/a.pdf", "D:/f.jpg", "D:/w.docx"


@pytest.fixture
def menu(monkeypatch):
    """El menú contesta lo que se le diga y recuerda lo que ofreció: {módulo o texto: [herramientas]}."""
    class _Menu(mod.QMenu):
        elegir = None
        visto = {}
        veces = 0

        def exec(self, *_a):
            _Menu.veces += 1
            _Menu.visto = {}
            hojas = []
            for a in self.actions():
                if not a.data():
                    continue
                sub = a.menu()
                _Menu.visto[a.data()] = [h.text() for h in sub.actions()] if sub else []
                hojas += sub.actions() if sub else [a]
            return next((h for h in hojas if h.data() == _Menu.elegir), None)
    monkeypatch.setattr(mod, "QMenu", _Menu)
    monkeypatch.setattr(pdf, "QMenu", _Menu)
    return _Menu


def test_las_herramientas_son_las_pestanas_de_cada_modulo(ventana):
    for clave, m in (("video", video), ("imagen", imagen)):
        assert [h for h, _e in m.HERRAMIENTAS] == list(m.PESTANAS) == list(ventana.pagina(clave).tabs._botones)
    nombres = [h for h, _e in pdf.HERRAMIENTAS]
    assert nombres == ["Unir", "Dividir", "Organizar", *pdf.CONVERSIONES, "Comprimir", "Marcar", "Proteger", "Reparar"]


@pytest.mark.parametrize("herramienta", [h for h, e in pdf.HERRAMIENTAS if ".pdf" in e])
def test_un_pdf_desde_inicio_elige_la_herramienta(ventana, menu, monkeypatch, herramienta):
    p = ventana.pagina("pdf")
    abiertos = []
    monkeypatch.setattr(p, "abrir_para_organizar", abiertos.append)
    menu.elegir = f"pdf|{herramienta}"
    ventana.ir_a("inicio")
    ventana._distribuir([PDF_])
    assert menu.veces == 1 and menu.visto["pdf"] == [h for h, e in pdf.HERRAMIENTAS if ".pdf" in e]
    assert "ocr" in menu.visto and "imagen" not in menu.visto
    assert ventana._actual == "pdf"
    if herramienta in pdf.CONVERSIONES:
        assert p.tabs.valor() == "Convertir" and p.modo_conv.currentText() == herramienta
    else:
        assert p.tabs.valor() == herramienta
    assert (abiertos if herramienta == "Organizar" else p._lista_actual().rutas()) == [PDF_]


def test_fotos_y_office_solo_ofrecen_lo_que_las_admite(ventana, menu):
    ventana.ir_a("inicio")
    ventana._distribuir([FOTO])
    assert menu.visto["pdf"] == [pdf.IMG_A_PDF] and menu.visto["imagen"] == list(imagen.PESTANAS)
    ventana._distribuir([WORD])
    assert menu.visto["pdf"] == [pdf.OFFICE_A_PDF] and "imagen" not in menu.visto
    menu.elegir = "imagen|Quitar fondo"
    ventana._distribuir([FOTO])
    p = ventana.pagina("imagen")
    assert ventana._actual == "imagen" and p.submodo == "rembg" and p._listas["rembg"].rutas() == [FOTO]


def test_si_el_modulo_esta_trabajando_no_se_cambia_de_herramienta(ventana, menu, monkeypatch):
    avisos = []
    monkeypatch.setattr(mod, "aviso", lambda t, *_a, **_k: avisos.append(t))
    p = ventana.pagina("video")
    p.tabs.setEnabled(False)
    menu.elegir = "video|Extraer audio"
    ventana.ir_a("inicio")
    ventana._distribuir(["D:/a.mp4"])
    assert p.submodo == "convert" and not p._listas["extract"].rutas() and "Extraer audio" in avisos[0]


@pytest.mark.parametrize("pestana", ["Unir", "Dividir", "Comprimir", "Marcar", "Proteger", "Reparar"])
def test_dentro_de_cada_pestana_de_pdf_no_se_pregunta(ventana, menu, pestana):
    ventana.ir_a("pdf")
    p = ventana.pagina("pdf")
    p.tabs.fijar(pestana, emitir=True)
    assert ventana._modulo_que_recibe([PDF_]) is MODULOS["pdf"]
    ventana._distribuir([PDF_])
    assert menu.veces == 0 and p._lista_actual().rutas() == [PDF_]


def test_un_pdf_en_convertir_pregunta_imagenes_o_word(ventana, menu):
    ventana.ir_a("pdf")
    p = ventana.pagina("pdf")
    p.tabs.fijar("Convertir", emitir=True)
    assert p.modo_conv.currentText() == pdf.IMG_A_PDF and ventana._modulo_que_recibe([PDF_]) is MODULOS["pdf"]
    ventana._distribuir([PDF_])                      # cancela
    assert list(menu.visto) == [pdf.PDF_A_IMG, pdf.PDF_A_WORD]
    assert p.modo_conv.currentText() == pdf.IMG_A_PDF and not p.l_p2i.rutas()
    menu.elegir = pdf.PDF_A_WORD
    ventana._distribuir([PDF_])
    assert p.modo_conv.currentText() == pdf.PDF_A_WORD and p.l_p2i.rutas() == [PDF_]
    ventana._distribuir(["D:/b.pdf"])                # ya está en uno de PDF: entra sin preguntar
    assert menu.veces == 2 and p.l_p2i.rutas() == ["D:/b.pdf"]


def test_convertir_cambia_solo_con_fotos_y_con_office(ventana, menu, monkeypatch):
    avisos = []
    monkeypatch.setattr(pdf, "aviso", lambda t, *_a, **_k: avisos.append(t))
    ventana.ir_a("pdf")
    p = ventana.pagina("pdf")
    p.tabs.fijar("Convertir", emitir=True)
    ventana._distribuir([WORD])
    assert p.modo_conv.currentText() == pdf.OFFICE_A_PDF and p.l_office.rutas() == [WORD]
    ventana._distribuir([FOTO])
    assert p.modo_conv.currentText() == pdf.IMG_A_PDF and p.l_img.rutas() == [FOTO]
    ventana._distribuir(["D:/g.png", PDF_])          # mezclados: entra lo del modo elegido y se dice lo demás
    assert menu.veces == 0 and p.l_img.rutas() == [FOTO, "D:/g.png"] and "1 archivo no es para" in avisos[0]


def test_horizontal_enciende_forzar_a4(ventana):
    p = ventana.pagina("pdf")
    assert not p.i_a4.isChecked() and not p.i_hor.isChecked()
    p.i_hor.setChecked(True)
    assert p.i_a4.isChecked()
    p.i_a4.setChecked(False)
    assert not p.i_hor.isChecked()
    p.i_a4.setChecked(True)
    assert p.i_a4.isChecked() and not p.i_hor.isChecked()
