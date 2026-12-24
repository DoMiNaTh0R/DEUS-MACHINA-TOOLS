# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Piezas pequeñas que se repiten en todas las pantallas. Cada una recuerda cómo se pidió (tamaño de letra,
alto, icono, color): al cambiar la escala o el tema se vuelve a aplicar y nada hay que armar de nuevo.
"""
from functools import lru_cache

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from deus_machina.ui.rueda import vigilar
from deus_machina.ui.tema.escala import escala, px
from deus_machina.ui.tema.iconos import icono as qicono
from deus_machina.ui.tema.iconos import logo, pix
from deus_machina.ui.tema.motor import acento, hoja, legible, tema
from deus_machina.ui.tema.tokens import FUENTE_MARCA, GRIS_ICONO, alfa, para_blanco


@lru_cache(maxsize=256)
def _fuente(tam, peso, fam, espaciado, f):
    q = QFont(fam)
    q.setPixelSize(int(round(tam * f)))
    q.setWeight(QFont.Weight(peso))
    if espaciado:
        q.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, espaciado * f)
    return q


def fuente(tam=13, peso=400, fam=None, espaciado=None):
    return _fuente(tam, peso, fam or tema.familia_ui, espaciado, escala.f)


# --- lo que se vuelve a aplicar al cambiar la escala o el tema ----------------------------------
def _datos(w):
    d = getattr(w, "_dmt", None)
    if d is None:
        d = w._dmt = {}
    return d


def poner_fuente(w, tam=13, peso=400, fam=None, espaciado=None):
    _datos(w)["fuente"] = (tam, peso, fam, espaciado)
    w.setFont(fuente(tam, peso, fam, espaciado))
    return w


def alto_fijo(w, alto):
    _datos(w)["alto"] = alto
    w.setFixedHeight(px(alto))
    return w


def ancho_fijo(w, ancho):
    _datos(w)["ancho"] = ancho
    w.setFixedWidth(px(ancho))
    return w


def ancho_minimo(w, ancho):
    _datos(w)["ancho_min"] = ancho
    w.setMinimumWidth(px(ancho))
    return w


def alto_minimo(w, alto):
    _datos(w)["alto_min"] = alto
    w.setMinimumHeight(px(alto))
    return w


def alto_maximo(w, alto):
    _datos(w)["alto_max"] = alto
    w.setMaximumHeight(px(alto))
    return w


def ancho_maximo(w, ancho):
    _datos(w)["ancho_max"] = ancho
    w.setMaximumWidth(px(ancho))
    return w


def tam_fijo(w, ancho, alto):
    alto_fijo(w, alto)
    return ancho_fijo(w, ancho)


def fijar_icono(w, nombre, color=GRIS_ICONO, lado=16, grosor=1.9):
    """Un botón o una etiqueta con icono; el mismo icono se redibuja cuando haga falta."""
    _datos(w)["icono"] = (nombre, color, lado, grosor)
    _pintar_icono(w, nombre, color, lado, grosor)
    return w


def _pintar_icono(w, nombre, color, lado, grosor):
    color = color() if callable(color) else color
    if isinstance(w, QAbstractButton):
        ic = qicono(nombre, color, lado, grosor)
        ic.addPixmap(pix(nombre, tema.t.txt3, lado, grosor), QIcon.Mode.Disabled)
        w.setIcon(ic)
        w.setIconSize(QSize(px(lado), px(lado)))
    else:
        w.setPixmap(pix(nombre, color, lado, grosor))


def color_etiqueta(l, color):
    """color: '#rrggbb', None (el del tema) o una función que lo devuelve, si depende del tema."""
    _datos(l)["color"] = color
    color = color() if callable(color) else color
    l.setStyleSheet(f"color:{legible(color)};" if color else "")


def etiqueta_logo(lado):
    """El logo de la app en su tamaño."""
    l = QLabel()
    tam_fijo(l, lado, lado)
    _datos(l)["logo"] = lado
    l.setPixmap(logo(lado))
    l.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return l


def poner_acento(w, relleno, brillante):
    """El color de un módulo para este widget y todo lo que tiene adentro."""
    _datos(w)["acento"] = (relleno, brillante)
    w.setStyleSheet(_hoja_de(w))


def poner_tema(w):
    """
    Este widget lleva puesto todo el estilo del tema, para él y lo que tiene adentro. Lo llevan las pantallas, la barra
    lateral, los avisos y los diálogos: la ventana principal no (ver tema.por_partes).
    """
    _datos(w)["raiz"] = True
    w.setStyleSheet(_hoja_de(w))
    return w


def _hoja_de(w):
    d = _datos(w)
    return (hoja if d.get("raiz") else acento)(*d.get("acento", ()))


class Ventanita(QDialog):
    """Todas las ventanas de la app que no son la principal. Con padre dentro de una pantalla heredan el color de esa pantalla."""

    def __init__(self, parent=None):
        super().__init__(parent)
        arriba = parent
        while arriba is not None and not getattr(arriba, "_dmt", {}).get("raiz"):
            arriba = arriba.parentWidget()
        if arriba is None:
            poner_tema(self)


def refrescar(w):
    """Vuelve a aplicar a un widget lo que depende de la escala o del tema."""
    gancho = getattr(w, "reescalar", None)
    if gancho is not None:
        gancho()
    d = getattr(w, "_dmt", None)
    if not d:
        return
    if "fuente" in d:
        w.setFont(fuente(*d["fuente"]))
    if "color" in d:
        color_etiqueta(w, d["color"])
    if "alto" in d:
        w.setFixedHeight(px(d["alto"]))
    if "alto_max" in d:
        w.setMaximumHeight(px(d["alto_max"]))
    if "ancho" in d:
        w.setFixedWidth(px(d["ancho"]))
    if "ancho_min" in d:
        w.setMinimumWidth(px(d["ancho_min"]))
    if "alto_min" in d:
        w.setMinimumHeight(px(d["alto_min"]))
    if "ancho_max" in d:
        w.setMaximumWidth(px(d["ancho_max"]))
    if "icono" in d:
        _pintar_icono(w, *d["icono"])
    if "logo" in d:
        w.setPixmap(logo(d["logo"]))
    if "estilo" in d:
        w.setStyleSheet(d["estilo"]())


def _escalar_layout(lay):
    """Márgenes y separaciones: lo que dice el código queda guardado en el propio layout."""
    base = lay.property("dmt_base")
    if base is None:
        m = lay.contentsMargins()
        base = [m.left(), m.top(), m.right(), m.bottom(), lay.spacing()]
        lay.setProperty("dmt_base", base)
    f = escala.f
    lay.setContentsMargins(*(int(round(v * f)) for v in base[:4]))
    if base[4] >= 0:
        lay.setSpacing(int(round(base[4] * f)))
    for i in range(lay.count()):
        sub = lay.itemAt(i).layout()
        if sub is not None:
            _escalar_layout(sub)


def escalar_arbol(raiz):
    """Una pantalla recién creada entra con los márgenes de la escala actual."""
    if abs(escala.f - 1.0) < 0.001:
        return
    for w in [raiz, *raiz.findChildren(QWidget)]:
        lay = w.layout()
        if lay is not None:
            _escalar_layout(lay)


def _al_cambiar_escala():
    app = QApplication.instance()
    if app is None:
        return
    # Con hojas de estilo, cambiar la fuente de la app no alcanza a los widgets que ya existen
    normal = fuente(13)
    app.setFont(normal)
    for w in app.topLevelWidgets():
        _medir(w, normal)


def _medir(w, normal):
    """Las medidas nuevas en este widget y lo que tiene adentro. Las pantallas que no se ven quedan pendientes: ver poner_al_dia."""
    if "fuente" not in getattr(w, "_dmt", ()):
        w.setFont(normal)
    refrescar(w)
    lay = w.layout()
    if lay is not None:
        _escalar_layout(lay)
    w.update()
    for h in w.children():
        if isinstance(h, QWidget):
            if _escondida(w, h):
                h._dmt["sin_medir"] = True
            else:
                _medir(h, normal)


def _escondida(padre, w):
    """¿Es una pantalla de la ventana que ahora no se ve?"""
    return isinstance(padre, QStackedWidget) and w is not padre.currentWidget() and "raiz" in getattr(w, "_dmt", ())


def _al_cambiar_tema(_tokens=None):
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        _vestir(w)


def _vestir(w):
    """El tema nuevo en este widget y lo que tiene adentro. Las pantallas que no se ven quedan pendientes: ver poner_al_dia."""
    d = getattr(w, "_dmt", None) or {}
    if "raiz" in d or "acento" in d:
        w.setStyleSheet(_hoja_de(w))
    refrescar(w)
    w.update()
    for h in w.children():
        if not isinstance(h, QWidget) or h.isWindow():
            continue
        if _escondida(w, h):
            h._dmt["sin_vestir"] = True
        else:
            _vestir(h)


def poner_al_dia(w):
    """Una pantalla que no se veía cuando cambió el tema o la escala: se actualiza antes de mostrarla. True si hacía falta."""
    d = getattr(w, "_dmt", {})
    vestir, medir = d.pop("sin_vestir", False), d.pop("sin_medir", False)
    if vestir:
        _vestir(w)
    if medir:
        _medir(w, fuente(13))
    return vestir or medir


escala.cambio.connect(_al_cambiar_escala)
tema.cambio.connect(_al_cambiar_tema)


# --- etiquetas -----------------------------------------------------------------------------------
class EtiquetaRecortada(QLabel):
    """Una sola línea: lo que no cabe se recorta con '…', nunca a media letra ni empujando a sus vecinos."""

    def __init__(self, texto="", modo=Qt.TextElideMode.ElideRight):
        super().__init__()
        self._modo = modo
        self.setText(texto)

    def text(self):
        return self._completo

    def setText(self, texto):
        self._completo = texto or ""
        self._recortar()
        self.updateGeometry()

    def _recortar(self):
        visible = self.fontMetrics().elidedText(self._completo, self._modo, self.width())
        super().setText(visible)
        self.setToolTip(self._completo if visible != self._completo else "")

    def setFont(self, f):
        super().setFont(f)
        self._recortar()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._recortar()

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self._completo) + 2, super().sizeHint().height())

    def minimumSizeHint(self):
        return QSize(24, super().minimumSizeHint().height())


def etiqueta(texto="", tam=13, peso=400, rol=None, color=None, fam=None, espaciado=None, envolver=False, alinear=None,
             recortar=None):
    """QLabel con su fuente. rol: 'secundario' / 'terciario' siguen al tema; color es fijo. recortar: Qt.TextElideMode."""
    l = QLabel(texto) if recortar is None else EtiquetaRecortada(texto, recortar)
    poner_fuente(l, tam, peso, fam, espaciado)
    if rol:
        l.setProperty("rol", rol)
    if color:
        color_etiqueta(l, color)
    if envolver:
        l.setWordWrap(True)
    if alinear is not None:
        l.setAlignment(alinear)
    return l


def etiqueta_marca(texto="", tam=13, peso=700, color=None, espaciado=None, recortar=None):
    """Títulos con la tipografía de la marca (JetBrains Mono)."""
    return etiqueta(texto, tam, peso, color=color, fam=FUENTE_MARCA, espaciado=espaciado, recortar=recortar)


def icono(nombre, color=GRIS_ICONO, lado=18, grosor=1.9):
    l = QLabel()
    tam_fijo(l, lado, lado)
    fijar_icono(l, nombre, color, lado, grosor)
    return l


def estilo(w, reglas):
    """Reglas QSS solo para este widget: QFrame{...} a secas se hereda también a sus QLabel."""
    w.setObjectName(f"w{id(w)}")
    if callable(reglas):
        _datos(w)["estilo"] = lambda: f"#{w.objectName()}{{{reglas()}}}"
        w.setStyleSheet(_datos(w)["estilo"]())
    else:
        w.setStyleSheet(f"#{w.objectName()}{{{reglas}}}")


def cuadro_icono(nombre, relleno, brillante, lado=40, radio=10, en_claro=None):
    """
    El icono de un módulo en su cuadrito teñido. en_claro: en los temas claros, el icono en blanco sobre su color puro
    ('puro') o sobre un velo blanco, si ya está encima de ese color ('velo').
    """
    def en_blanco():
        return bool(en_claro) and tema.t.claro

    def reglas():
        if not en_blanco():
            fondo, borde = alfa(relleno, 0.30), alfa(legible(brillante), 0.32)
        elif en_claro == "velo":
            fondo, borde = alfa("#ffffff", 0.17), alfa("#ffffff", 0.30)
        else:
            fondo = borde = para_blanco(relleno)
        return f"background:{fondo}; border:1px solid {borde}; border-radius:{px(radio)}px;"

    f = QFrame()
    tam_fijo(f, lado, lado)
    estilo(f, reglas)
    lay = QHBoxLayout(f)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(icono(nombre, lambda: "#ffffff" if en_blanco() else brillante, int(lado * 0.52)), alignment=Qt.AlignmentFlag.AlignCenter)
    return f


# --- botones y controles -------------------------------------------------------------------------
def boton(texto="", tipo="normal", nombre_icono=None, color_icono=GRIS_ICONO, ancho=None, alto=32, al_pulsar=None, ayuda=None):
    b = QPushButton(("  " + texto) if (nombre_icono and texto) else texto)
    b.setProperty("tipo", tipo)
    alto_fijo(b, alto)
    if ancho:
        ancho_fijo(b, ancho)
    if nombre_icono:
        fijar_icono(b, nombre_icono, color_icono, 16)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if al_pulsar:
        b.clicked.connect(lambda *_: al_pulsar())
    if ayuda:
        b.setToolTip(ayuda)
    return b


def boton_primario(texto, alto=44, ancho=None, al_pulsar=None):
    """El botón principal de cada pantalla: mayúsculas, JetBrains Mono, color del módulo."""
    b = QPushButton(texto)
    b.setProperty("tipo", "primario")
    alto_fijo(b, alto)
    if ancho:
        ancho_fijo(b, ancho)
    poner_fuente(b, 13, 700, FUENTE_MARCA, 0.6)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if al_pulsar:
        b.clicked.connect(lambda *_: al_pulsar())
    return b


def tarjeta(clase="tarjeta"):
    f = QFrame()
    f.setProperty("clase", clase)
    return f


def ajustar_alto(dialogo, ancho):
    """Ventana de ancho fijo con textos que se envuelven: su alto depende del ancho y se calcula antes de mostrarla."""
    ancho = px(ancho)
    dialogo.setFixedWidth(ancho)
    dialogo.setFixedHeight(dialogo.layout().totalHeightForWidth(ancho))


def separador():
    f = QFrame()
    f.setProperty("clase", "separador")
    f.setFixedHeight(1)
    return f


def combo(opciones=(), actual=None, alto=32, ancho=None, al_cambiar=None):
    c = vigilar(QComboBox())
    c.setView(QListView())
    c.addItems(list(opciones))
    if actual is not None:
        c.setCurrentText(actual)
    alto_fijo(c, alto)
    if ancho:
        ancho_fijo(c, ancho)
    if al_cambiar:
        c.currentTextChanged.connect(al_cambiar)
    return c


def campo(texto="", ayuda="", alto=32, solo_lectura=False, al_cambiar=None):
    e = QLineEdit(texto)
    e.setPlaceholderText(ayuda)
    alto_fijo(e, alto)
    e.setReadOnly(solo_lectura)
    e.setAcceptDrops(False)     # los archivos se pueden soltar en cualquier parte: también encima de un campo
    if al_cambiar:
        e.textChanged.connect(al_cambiar)
    return e


def casilla(texto="", marcada=False, al_cambiar=None):
    c = QCheckBox(texto)
    c.setChecked(marcada)
    c.setCursor(Qt.CursorShape.PointingHandCursor)
    if al_cambiar:
        c.toggled.connect(al_cambiar)
    return c


def barra(valor=0, alto=6):
    b = QProgressBar()
    b.setRange(0, 1000)
    b.setValue(int(valor * 1000))
    b.setTextVisible(False)
    alto_fijo(b, alto)
    return b


def fijar_barra(b, fraccion):
    """Progreso 0..1 (mil pasos: los archivos largos avanzan fino)."""
    b.setValue(int(max(0.0, min(1.0, fraccion or 0)) * 1000))


# --- acomodar ------------------------------------------------------------------------------------
def fila(*hijos, espacio=8, margenes=None):
    lay = QHBoxLayout()
    lay.setSpacing(espacio)
    if margenes is not None:
        lay.setContentsMargins(*margenes)
    else:
        lay.setContentsMargins(0, 0, 0, 0)
    _poblar(lay, hijos)
    return lay


def columna(*hijos, espacio=8, margenes=None):
    lay = QVBoxLayout()
    lay.setSpacing(espacio)
    if margenes is not None:
        lay.setContentsMargins(*margenes)
    else:
        lay.setContentsMargins(0, 0, 0, 0)
    _poblar(lay, hijos)
    return lay


def _poblar(lay, hijos):
    for h in hijos:
        if h is None:
            lay.addStretch(1)
        elif isinstance(h, int):
            lay.addSpacing(h)
        elif isinstance(h, QWidget):
            lay.addWidget(h)
        else:
            lay.addLayout(h)


def rotulado(texto, control):
    """Un control con su nombre encima."""
    return columna(etiqueta(texto, 12, rol="secundario"), control, espacio=4)


def en_widget(layout, clase=None):
    """Mete un layout en un QWidget (para las columnas y pilas)."""
    w = QWidget()
    w.setLayout(layout)
    if clase:
        w.setProperty("clase", clase)
    return w


def expandir(w):
    w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return w


def recortar_medio(texto, maximo):
    """Recorta por el medio conservando el final (la extensión del archivo)."""
    texto = str(texto)
    if len(texto) <= maximo:
        return texto
    cola = max(8, maximo // 3)
    return texto[:maximo - cola - 1] + "…" + texto[-cola:]


class VistaLista(QListView):
    """La lista de las pantallas: filas dibujadas a mano, sin marco, con desplazamiento suave."""

    def __init__(self, modelo, delegado):
        super().__init__()
        self.setModel(modelo)
        self.setItemDelegate(delegado)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSelectionMode(QListView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setUniformItemSizes(True)

    def reescalar(self):
        """El alto de las filas cambió con la escala: que las vuelva a medir."""
        self.setUniformItemSizes(False)
        self.doItemsLayout()
        self.setUniformItemSizes(True)
