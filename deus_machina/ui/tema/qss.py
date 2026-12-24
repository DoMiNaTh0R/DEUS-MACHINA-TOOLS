# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Hojas de estilo. La global sale de los colores del tema; la de acento pinta cada página
con el color de su módulo. Todo control tiene sus estados: normal, hover, pulsado, foco
y deshabilitado.
"""
from functools import lru_cache

from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui.tema.tokens import MARCA_RELLENO, ROJO, alfa, mezcla


def _url(nombre):
    return resource_path(f"imgtype/iconos/{nombre}.svg").replace("\\", "/")


@lru_cache(maxsize=4)
def qss_global(t):
    flecha_abajo = _url("abajo_oscuro" if t.claro else "abajo")
    flecha_arriba = _url("arriba_oscuro" if t.claro else "arriba")
    return f"""
    * {{ outline: none; }}
    QWidget {{ color: {t.txt}; }}
    QMainWindow, QDialog, QWidget[clase="raiz"] {{ background: {t.fondo}; }}
    QLabel {{ background: transparent; }}
    QLabel[rol="secundario"] {{ color: {t.txt2}; }}
    QLabel[rol="terciario"] {{ color: {t.txt3}; }}
    QToolTip {{ background: {t.sup3}; color: {t.txt}; border: 1px solid {t.borde2}; padding: 4px 6px; }}

    /* --- Superficies --- */
    QFrame[clase="lateral"] {{ background: {t.lateral}; border: none; border-right: 1px solid {t.borde}; }}
    QFrame[clase="accion"] {{ background: {t.lateral}; border: none; border-top: 1px solid {t.borde}; }}
    QFrame[clase="tarjeta"] {{ background: {t.sup1}; border: 1px solid {t.borde}; border-radius: 12px; }}
    QFrame[clase="tarjeta_click"] {{ background: {t.sup1}; border: 1px solid {t.borde}; border-radius: 12px; }}
    QFrame[clase="tarjeta_click"]:hover {{ background: {t.sup2}; border-color: {t.borde2}; }}
    QFrame[clase="pozo"] {{ background: {t.pozo}; border: 1px solid {t.borde}; border-radius: 12px; }}
    QFrame[clase="fila"] {{ background: {t.sup1}; border: 1px solid {t.borde}; border-radius: 10px; }}
    QFrame[clase="chip"] {{ background: {t.sup1}; border: 1px solid {t.borde}; border-radius: 8px; }}
    QFrame[clase="aviso"] {{ background: {t.sup3}; border: 1px solid {t.borde2}; border-radius: 10px; }}
    QFrame[clase="seg"] {{ background: {t.pista}; border: 1px solid {t.borde}; border-radius: 9px; }}
    QFrame[clase="separador"] {{ background: {t.borde}; border: none; max-height: 1px; min-height: 1px; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}

    /* --- Botones --- */
    QPushButton[tipo="normal"] {{ background: {t.sup2}; border: 1px solid {t.borde2}; border-radius: 8px; padding: 0 12px; color: {t.txt}; }}
    QPushButton[tipo="normal"]:hover {{ background: {t.sup3}; }}
    QPushButton[tipo="normal"]:pressed {{ background: {t.sup1}; }}
    QPushButton[tipo="normal"]:disabled {{ background: {t.sup1}; border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="ghost"] {{ background: transparent; border: 1px solid {t.borde2}; border-radius: 8px; padding: 0 12px; color: {t.txt2}; }}
    BandaCabecera QPushButton[tipo="ghost"] {{ background: {t.sup1 if t.claro else "transparent"}; }}
    QPushButton[tipo="ghost"]:hover {{ background: {t.sup2}; color: {t.txt}; }}
    QPushButton[tipo="ghost"]:pressed {{ background: {t.sup1}; }}
    QPushButton[tipo="ghost"]:disabled {{ border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="novedad"] {{ background: {MARCA_RELLENO}; border: 1px solid {mezcla(MARCA_RELLENO, "#ffffff", 0.35)}; border-radius: 8px; padding: 0 12px; color: #ffffff; }}
    QPushButton[tipo="novedad"]:hover {{ background: {mezcla(MARCA_RELLENO, "#ffffff", 0.1)}; }}
    QPushButton[tipo="novedad"]:pressed {{ background: {mezcla(MARCA_RELLENO, "#000000", 0.15)}; }}
    QPushButton[tipo="novedad"]:disabled {{ background: {t.sup1}; border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="corte"] {{ background: {ROJO}; border: 1px solid {mezcla(ROJO, "#ffffff", 0.2)}; border-radius: 9px; padding: 0 16px; color: #ffffff; font-weight: 600; }}
    QPushButton[tipo="corte"]:hover {{ background: {mezcla(ROJO, "#ffffff", 0.12)}; }}
    QPushButton[tipo="corte"]:pressed {{ background: {mezcla(ROJO, "#000000", 0.15)}; }}
    QPushButton[tipo="corte"]:disabled {{ background: {t.sup2}; border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="primario"]:disabled {{ background: {t.sup2}; border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="acento"]:disabled {{ background: {t.sup1}; border-color: {t.borde}; color: {t.txt3}; }}
    QPushButton[tipo="plegable"] {{ background: transparent; border: none; border-top: 1px solid {t.borde}; border-radius: 0; padding: 0 2px; color: {t.txt2}; text-align: left; }}
    QPushButton[tipo="plegable"]:hover {{ color: {t.txt}; }}
    QPushButton[tipo="plegable"]:disabled {{ color: {t.txt3}; }}
    QPushButton[clase="seg_item"] {{ background: transparent; border: none; border-radius: 7px; padding: 0 12px; color: {t.txt2}; }}
    QPushButton[clase="seg_item"]:hover {{ color: {t.txt}; background: {t.sup3}; }}
    QPushButton[clase="seg_item"]:disabled {{ color: {t.txt3}; }}

    /* --- Campos --- */
    QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox {{ background: {t.campo}; border: 1px solid {t.borde2}; border-radius: 8px; padding: 2px 10px; color: {t.txt}; selection-background-color: {mezcla("#2cc985", "#000000", 0.25)}; selection-color: #ffffff; }}
    QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QSpinBox:disabled {{ color: {t.txt3}; border-color: {t.borde}; }}
    QPlainTextEdit, QTextEdit, QTextBrowser {{ padding: 8px 10px; }}
    QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ border: none; width: 18px; background: transparent; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{flecha_arriba}"); width: 11px; height: 11px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{flecha_abajo}"); width: 11px; height: 11px; }}
    QComboBox {{ background: {t.sup2}; border: 1px solid {t.borde2}; border-radius: 8px; padding: 0 10px; color: {t.txt}; }}
    QComboBox:hover {{ background: {t.sup3}; }}
    QComboBox:disabled {{ background: {t.sup1}; border-color: {t.borde}; color: {t.txt3}; }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox::down-arrow {{ image: url("{flecha_abajo}"); width: 14px; height: 14px; }}
    QComboBox QAbstractItemView {{ background: {t.sup2}; border: 1px solid {t.borde2}; padding: 4px; color: {t.txt}; outline: none; }}
    QComboBox QAbstractItemView::item {{ min-height: 26px; padding: 0 8px; border-radius: 5px; }}
    QMenu {{ background: {t.sup2}; border: 1px solid {t.borde2}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {t.sup3}; }}
    QMenu::item:disabled {{ color: {t.txt3}; }}

    /* --- Casillas --- */
    QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
    QCheckBox:disabled, QRadioButton:disabled {{ color: {t.txt3}; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t.borde2}; border-radius: 4px; background: {t.sup2}; }}
    QCheckBox::indicator:hover {{ border-color: {t.txt3}; }}
    QCheckBox::indicator:disabled {{ background: {t.sup1}; border-color: {t.borde}; }}
    QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid {t.borde2}; border-radius: 8px; background: {t.sup2}; }}
    QListView::indicator, QListWidget::indicator {{ width: 16px; height: 16px; border: 1px solid {t.borde2}; border-radius: 4px; background: {t.sup2}; }}
    QListView::indicator:disabled, QListWidget::indicator:disabled {{ background: {t.sup1}; border-color: {t.borde}; }}

    /* --- Barras --- */
    QProgressBar {{ background: {t.sup3}; border: none; border-radius: 3px; }}
    QSlider::groove:horizontal {{ background: {t.sup3}; height: 4px; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: #ffffff; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t.borde2}; border-radius: 3px; min-height: 28px; }}
    QScrollBar::handle:vertical:hover {{ background: {t.txt3}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {t.borde2}; border-radius: 3px; min-width: 28px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}

    /* --- Listas y tablas --- */
    QListView, QListWidget, QTableView, QTreeView {{ background: transparent; border: none; outline: none; alternate-background-color: {t.sup1}; }}
    QFrame[clase="marco_lista"] {{ background: {t.pozo}; border: 1px solid {t.borde}; border-radius: 10px; }}
    QHeaderView {{ background: transparent; }}
    QHeaderView::section {{ background: {t.sup1}; color: {t.txt2}; border: none; border-bottom: 1px solid {t.borde}; padding: 6px 8px; font-weight: 600; }}
    QTableView::item {{ padding: 0 8px; border: none; }}
    QTableCornerButton::section {{ background: transparent; border: none; }}
    QSplitter::handle {{ background: transparent; }}
    """


def qss_acento(relleno, brillante, t):
    """Lo que cambia de color según el módulo. Se aplica a la página y hereda a sus diálogos."""
    tinte, tinte_hover, tinte_pulsado = (0.10, 0.18, 0.26) if t.claro else (0.22, 0.38, 0.5)
    return f"""
    QPushButton[tipo="primario"] {{ background: {relleno}; border: 1px solid {alfa(brillante, 0.5)}; border-radius: 9px; padding: 0 22px; color: #ffffff; }}
    QPushButton[tipo="primario"]:hover {{ background: {mezcla(relleno, "#ffffff", 0.12)}; }}
    QPushButton[tipo="primario"]:pressed {{ background: {mezcla(relleno, "#000000", 0.15)}; }}
    QPushButton[tipo="acento"] {{ background: {alfa(relleno, tinte)}; border: 1px solid {alfa(brillante, 0.55)}; border-radius: 8px; padding: 0 14px; color: {brillante}; font-weight: 600; }}
    QPushButton[tipo="acento"]:hover {{ background: {alfa(relleno, tinte_hover)}; }}
    QPushButton[tipo="acento"]:pressed {{ background: {alfa(relleno, tinte_pulsado)}; }}
    QPushButton[tipo="plegable"][activo="true"] {{ color: {brillante}; }}
    QPushButton[clase="seg_item"]:checked {{ background: {relleno}; color: #ffffff; font-weight: 600; }}
    QPushButton[clase="seg_item"]:checked:disabled {{ background: {alfa(relleno, 0.45)}; color: #e6e6e6; }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus {{ border-color: {brillante}; }}
    QProgressBar::chunk {{ background: {brillante}; border-radius: 3px; }}
    QCheckBox::indicator:checked {{ background: {relleno}; border-color: {brillante}; image: url("{_url("check")}"); }}
    QCheckBox::indicator:checked:disabled {{ background: {alfa(relleno, 0.45)}; border-color: transparent; }}
    QListView::indicator:checked, QListWidget::indicator:checked {{ background: {relleno}; border-color: {brillante}; image: url("{_url("check")}"); }}
    QRadioButton::indicator:checked {{ background: {relleno}; border: 4px solid {mezcla(relleno, "#000000", 0.45)}; }}
    QSlider::sub-page:horizontal {{ background: {brillante}; border-radius: 2px; }}
    QComboBox QAbstractItemView {{ selection-background-color: {relleno}; selection-color: #ffffff; }}
    QListView::item:selected, QListWidget::item:selected, QTableView::item:selected {{ background: {alfa(relleno, 0.35)}; color: {t.txt}; }}
    """
