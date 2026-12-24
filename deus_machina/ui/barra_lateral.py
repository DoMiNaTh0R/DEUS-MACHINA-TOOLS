# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Barra lateral: siempre visible, con el trabajo en curso de cada módulo. Sus filas ceden alto cuando la
ventana es baja: en 1080p al 150 % solo quedan 641 píxeles y todo tiene que seguir cabiendo.
"""
from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import FUENTE_MARCA, GRIS_ICONO, GRUPOS_LATERAL, MARCA, MARCA_RELLENO, MODULOS, ORDEN_MENU
from deus_machina.ui.widgets.base import ancho_fijo, boton, etiqueta, etiqueta_logo, fijar_icono, fuente, icono, poner_tema

LADO_LOGO = 64


class ItemNav(QAbstractButton):
    """Una fila de la barra. Se dibuja entera: es un solo widget, por rápida y por nítida."""
    ALTO, ALTO_MINIMO = 38, 30

    def __init__(self, nombre_icono, texto, relleno, brillante):
        super().__init__()
        self._icono, self._texto = nombre_icono, texto
        self._r, self._b = relleno, brillante
        self._activo = False
        self._badge = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def sizeHint(self):
        return QSize(px(200), px(self.ALTO))

    def minimumSizeHint(self):
        return QSize(px(80), px(self.ALTO_MINIMO))

    def reescalar(self):
        self.updateGeometry()

    def fijar_activo(self, activo):
        if activo != self._activo:
            self._activo = activo
            self.update()

    def fijar_badge(self, n):
        if n != self._badge:
            self._badge = n
            self.update()

    def paintEvent(self, _ev):
        tk = t()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(self.rect())
        alto = self.height()
        radio = px(7)
        if self._activo:
            fondo = QColor(self._r)
            fondo.setAlphaF(0.2 if tk.claro else 0.32)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fondo)
            p.drawRoundedRect(caja, radio, radio)
            p.setBrush(QColor(legible(self._b)))
            p.drawRoundedRect(QRectF(0, alto * 0.2, px(3), alto * 0.6), px(1.5), px(1.5))
        elif self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tk.sup3 if tk.claro else tk.sup1))
            p.drawRoundedRect(caja, radio, radio)
        ico = px(17)
        p.drawPixmap(px(12), (alto - ico) // 2, pix(self._icono, self._b, 17))
        derecha = self.width() - px(10)
        if self._badge:
            ancho = px(20 if self._badge < 10 else 26)
            pill = QRectF(derecha - ancho, (alto - px(18)) / 2, ancho, px(18))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._r))
            p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            p.setPen(QColor("#ffffff"))
            p.setFont(fuente(11, 700))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, str(self._badge))
            derecha -= ancho + px(6)
        f = fuente(13, 600 if self._activo else 400)
        p.setFont(f)
        p.setPen(QColor(tk.txt))
        izq = px(40)
        area = QRect(izq, 0, derecha - izq, alto)
        p.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f).elidedText(self._texto, Qt.TextElideMode.ElideRight, area.width()))
        p.end()


class BarraLateral(QFrame):
    ir_a = Signal(str)
    abrir_acerca = Signal()
    abrir_licencias = Signal()

    def __init__(self):
        super().__init__()
        poner_tema(self)
        self.setProperty("clase", "lateral")
        ancho_fijo(self, 240)
        self._items = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(2)

        marca = QHBoxLayout()
        marca.setSpacing(10)
        marca.setContentsMargins(0, 0, 0, 0)
        self.logo = etiqueta_logo(LADO_LOGO)
        marca.addWidget(self.logo)
        tx = QVBoxLayout()
        tx.setSpacing(1)
        tx.addStretch(1)
        tx.addWidget(etiqueta("DEUS MACHINA", 14, 700, fam=FUENTE_MARCA, espaciado=0.4))
        tx.addWidget(etiqueta("T O O L S", 10, 500, color=MARCA, fam=FUENTE_MARCA, espaciado=1.2))
        tx.addStretch(1)
        marca.addLayout(tx)
        marca.addStretch(1)
        v.addLayout(marca)
        v.addSpacing(6)

        self._agregar(v, "inicio", "grid", "Inicio", MARCA_RELLENO, MARCA, "Ctrl+0")
        atajo = {k: f"Ctrl+{i}" for i, k in enumerate(ORDEN_MENU, start=1)}
        for titulo, claves in GRUPOS_LATERAL:
            v.addSpacing(6)
            l = etiqueta(titulo, 10, 600, rol="terciario", espaciado=1.1)
            l.setContentsMargins(12, 0, 0, 2)
            v.addWidget(l)
            for k in claves:
                m = MODULOS[k]
                self._agregar(v, k, m.icono, m.corto, m.relleno, m.brillante, atajo[k])
        v.addStretch(1)
        self._agregar(v, "actividad", "actividad", "Actividad", "#555b6a", GRIS_ICONO)
        self._agregar(v, "ajustes", "ajustes", "Ajustes", "#555b6a", GRIS_ICONO)
        v.addSpacing(6)

        pie = QHBoxLayout()
        pie.setSpacing(6)
        chip = QFrame()
        chip.setProperty("clase", "chip")
        g = QHBoxLayout(chip)
        g.setContentsMargins(9, 5, 9, 5)
        g.setSpacing(7)
        self.ico_gpu = icono("tarjeta_grafica", GRIS_ICONO, 16)
        self.lbl_gpu = etiqueta("Detectando GPU…", 11, rol="secundario", recortar=Qt.TextElideMode.ElideRight)
        g.addWidget(self.ico_gpu)
        g.addWidget(self.lbl_gpu, 1)
        pie.addWidget(chip, 1)
        self.b_acerca = boton("", "ghost", "info", GRIS_ICONO, 30, 30, al_pulsar=self.abrir_acerca.emit, ayuda="Acerca de…")
        pie.addWidget(self.b_acerca)
        pie.addWidget(boton("", "ghost", "escudo", GRIS_ICONO, 30, 30, al_pulsar=self.abrir_licencias.emit, ayuda="Licencias"))
        v.addLayout(pie)

    def _agregar(self, v, clave, nombre_icono, texto, relleno, brillante, atajo=None):
        it = ItemNav(nombre_icono, texto, relleno, brillante)
        it.clicked.connect(lambda _=False, k=clave: self.ir_a.emit(k))
        it.setToolTip(f"{texto} ({atajo})" if atajo else texto)
        self._items[clave] = it
        v.addWidget(it)

    def marcar(self, clave):
        for k, it in self._items.items():
            it.fijar_activo(k == clave)

    def fijar_contadores(self, conteo):
        for k, it in self._items.items():
            if k == "actividad":
                it.fijar_badge(sum(conteo.values()))
            elif k != "inicio" and k != "ajustes":
                it.fijar_badge(conteo.get(k, 0))

    def fijar_gpu(self, nombre, cuda=None):
        """cuda: (mayor, menor) hasta donde llega el driver, si se pudo saber."""
        if nombre:
            corto = nombre.replace("NVIDIA ", "").replace("GeForce ", "")
            self.lbl_gpu.setText(corto)
            fijar_icono(self.ico_gpu, "tarjeta_grafica", MARCA, 16)
            self.lbl_gpu.setToolTip(f"{nombre} · el driver admite hasta CUDA {cuda[0]}.{cuda[1]}" if cuda else nombre)
        else:
            self.lbl_gpu.setText("Sin GPU NVIDIA")
            self.lbl_gpu.setToolTip("Sin GPU NVIDIA: se usa la CPU")

    def fijar_actualizacion(self, hay):
        """El aviso discreto de versión nueva: el botón de Acerca de cambia de icono y de color."""
        fijar_icono(self.b_acerca, "flecha_arriba" if hay else "info", MARCA if hay else GRIS_ICONO, 16)
        self.b_acerca.setToolTip("Hay una versión nueva: ábrelo para instalarla" if hay else "Acerca de…")
