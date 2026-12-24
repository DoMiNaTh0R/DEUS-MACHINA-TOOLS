# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Ajustes: tema, tarjeta gráfica, actualizaciones, descargas y dónde guarda sus datos la app."""
import os

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from deus_machina.nucleo.gpu import _nvml_info, analizar_gpu, cuda_del_driver
from deus_machina.nucleo.rutas import _dmt_base_dir
from deus_machina.ui import actualizaciones
from deus_machina.ui.dialogos.config_descargas import PanelConfigDescargas
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema import motor
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import t as tokens_actuales
from deus_machina.ui.tema.motor import tema
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA, MODULOS, TEMAS, TEMAS_CLAROS, TEMAS_OSCUROS, Modulo, tokens
from deus_machina.ui.widgets.barra_destino import abrir_en_explorador
from deus_machina.ui.widgets.base import (alto_fijo, boton, color_etiqueta, etiqueta, etiqueta_marca, fila, fuente, icono, poner_acento,
                                          tam_fijo, tarjeta)
from deus_machina.ui.widgets.liberar_ia import BotonLiberarIA

YO = Modulo("ajustes", "Ajustes", "Ajustes", "#555b6a", "#b4bac6", "ajustes", "Tema, tarjeta gráfica, actualizaciones y descargas")
ANCHO_DOS_COLUMNAS = 1120   # con menos que esto las secciones van una debajo de otra
ANCHO_MUESTRA = 158         # lo que pide cada muestra de tema: de aquí salen las columnas

# Cada sección con su degradado: (nombre del icono, color de la izquierda, color de la derecha)
DEGRADADOS = {"apariencia": ("paleta", "#8b3fd9", "#d6336c"),
              "gpu": ("tarjeta_grafica", "#3f9c35", "#0f6b4f"),
              "actualizaciones": ("nube_bajar", "#1f7fd1", "#0b5cad"),
              "descargas": ("download", "#e01818", "#7a0606"),
              "datos": ("caja", "#c9831e", "#8a4b12")}


class _BotonTema(QAbstractButton):
    """Muestra del tema: una ventanita en miniatura con sus colores de verdad y el nombre abajo."""

    def __init__(self, nombre, base):
        super().__init__()
        self.nombre, self.base = nombre, base
        self._t = tokens(base)
        alto_fijo(self, 84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(nombre)
        self.setAccessibleName(f"Tema {nombre}")

    def sizeHint(self):
        return QSize(px(ANCHO_MUESTRA), px(84))

    def minimumSizeHint(self):
        return QSize(px(110), px(84))

    def paintEvent(self, _ev):
        tk = tokens_actuales()
        m = self._t
        elegido = tema.nombre == self.nombre
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        ruta = QPainterPath()
        ruta.addRoundedRect(caja, px(10), px(10))
        p.fillPath(ruta, QColor(m.fondo))

        # La miniatura: barra lateral, una tarjeta y un botón de color
        p.setClipPath(ruta)
        lateral = QRectF(caja.left(), caja.top(), caja.width() * 0.2, caja.height())
        p.fillRect(lateral, QColor(m.lateral))
        p.setPen(Qt.PenStyle.NoPen)
        izq = lateral.right() + px(8)
        ancho = caja.right() - izq - px(8)
        p.setBrush(QColor(m.sup2))
        p.drawRoundedRect(QRectF(izq, caja.top() + px(9), ancho, px(26)), px(5), px(5))
        p.setBrush(QColor(m.borde2))
        p.drawRoundedRect(QRectF(izq + px(6), caja.top() + px(15), ancho * 0.42, px(5)), px(2), px(2))
        p.setBrush(QColor(m.txt3))
        p.drawRoundedRect(QRectF(izq + px(6), caja.top() + px(24), ancho * 0.26, px(4)), px(2), px(2))
        p.setBrush(QColor(MARCA))
        p.drawRoundedRect(QRectF(izq + ancho - px(26), caja.top() + px(16), px(20), px(12)), px(4), px(4))
        for i in range(3):
            p.setBrush(QColor(m.borde2))
            p.drawRoundedRect(QRectF(lateral.left() + px(6), caja.top() + px(12 + i * 11), lateral.width() - px(12), px(5)), px(2), px(2))
        p.setClipping(False)

        # El nombre, con el texto del propio tema
        f = fuente(12, 600)
        p.setFont(f)
        p.setPen(QColor(m.txt))
        area = QRect(int(izq), int(caja.bottom()) - px(36), int(ancho) - (px(18) if elegido else 0), px(30))
        p.drawText(area, Qt.AlignmentFlag.AlignVCenter, QFontMetrics(f).elidedText(self.nombre, Qt.TextElideMode.ElideRight, area.width()))
        if elegido:
            lado = px(15)
            p.drawPixmap(int(caja.right()) - px(8) - lado, area.center().y() - lado // 2, pix("check", MARCA, 15, 2.8))

        borde = QColor(MARCA if elegido else (tk.borde2 if self.underMouse() else tk.borde))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(borde, px(2) if elegido else 1))
        p.drawPath(ruta)
        p.end()


class _BandaSeccion(QWidget):
    """El encabezado de cada sección: su degradado y su icono, para ubicarla de un vistazo."""

    def __init__(self, clave, titulo, subtitulo=""):
        super().__init__()
        nombre_icono, self._c1, self._c2 = DEGRADADOS[clave]
        alto_fijo(self, 58)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 0, 16, 0)
        h.setSpacing(12)
        cuadro = QFrame()
        tam_fijo(cuadro, 38, 38)
        cuadro.setObjectName("cuadro_seccion")
        cuadro.setStyleSheet("#cuadro_seccion { background: rgba(255,255,255,0.17); border: 1px solid rgba(255,255,255,0.28); border-radius: 10px; }")
        adentro = QVBoxLayout(cuadro)
        adentro.setContentsMargins(0, 0, 0, 0)
        adentro.addWidget(icono(nombre_icono, "#ffffff", 23, 1.8), alignment=Qt.AlignmentFlag.AlignCenter)
        h.addWidget(cuadro)
        tx = QVBoxLayout()
        tx.setSpacing(0)
        tx.addStretch(1)
        tx.addWidget(etiqueta_marca(titulo, 15, color="#ffffff"))
        if subtitulo:
            tx.addWidget(etiqueta(subtitulo, 11, color="#ffffff", recortar=Qt.TextElideMode.ElideRight))
        tx.addStretch(1)
        h.addLayout(tx, 1)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        radio = px(12)
        ruta = QPainterPath()
        r = QRectF(self.rect())
        ruta.moveTo(r.left(), r.bottom())
        ruta.lineTo(r.left(), r.top() + radio)
        ruta.quadTo(r.left(), r.top(), r.left() + radio, r.top())
        ruta.lineTo(r.right() - radio, r.top())
        ruta.quadTo(r.right(), r.top(), r.right(), r.top() + radio)
        ruta.lineTo(r.right(), r.bottom())
        ruta.closeSubpath()
        degradado = QLinearGradient(0, 0, self.width(), 0)
        degradado.setColorAt(0.0, QColor(self._c1))
        degradado.setColorAt(1.0, QColor(self._c2))
        p.fillPath(ruta, degradado)
        p.end()


def _seccion(clave, titulo, subtitulo, *hijos):
    t = tarjeta()
    v = QVBoxLayout(t)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    v.addWidget(_BandaSeccion(clave, titulo, subtitulo))
    cuerpo = QVBoxLayout()
    cuerpo.setContentsMargins(16, 12, 16, 14)
    cuerpo.setSpacing(8)
    for h in hijos:
        if isinstance(h, QWidget):
            cuerpo.addWidget(h)
        else:
            cuerpo.addLayout(h)
    cuerpo.addStretch(1)
    v.addLayout(cuerpo, 1)
    return t


class Pagina(PaginaBase):
    clave = "ajustes"

    def __init__(self, ventana):
        super().__init__(ventana)
        self.m = YO
        self._gpu_medida = False
        self._columnas_temas = 0
        self._dos_columnas = None
        cuerpo = self.armar(margenes=(28, 14, 16, 12))

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contenido = QWidget()
        self.rejilla_secciones = QGridLayout(contenido)
        self.rejilla_secciones.setContentsMargins(0, 0, 12, 8)
        self.rejilla_secciones.setSpacing(12)

        # --- Apariencia ---
        self.rejilla_temas = QGridLayout()
        self.rejilla_temas.setSpacing(10)
        self.lbl_oscuros = etiqueta("OSCUROS", 11, 700, rol="terciario", espaciado=0.8)
        self.lbl_claros = etiqueta("CLAROS", 11, 700, rol="terciario", espaciado=0.8)
        self.temas = {}
        for nombre, base in TEMAS.items():
            b = _BotonTema(nombre, base)
            b.clicked.connect(lambda _=False, n=nombre: self.elegir_tema(n))
            self.temas[nombre] = b
        self.s_apariencia = _seccion("apariencia", "Apariencia", "Se aplica a toda la app y se recuerda al abrirla", self.rejilla_temas)

        # --- Tarjeta gráfica ---
        self.lbl_gpu = etiqueta("Detectando tarjeta gráfica…", 13, 600, envolver=True)
        self.lbl_gpu_detalle = etiqueta("", 12, rol="secundario", envolver=True)
        self.s_gpu = _seccion("gpu", "Tarjeta gráfica", "La que usan la IA y los videos", self.lbl_gpu, self.lbl_gpu_detalle,
                              fila(BotonLiberarIA(alto=32, ancho=210), None))

        # --- Actualizaciones ---
        self.lbl_upd = etiqueta("", 13, envolver=True)
        self.lbl_upd_extra = etiqueta("", 12, rol="secundario", envolver=True)
        self.b_upd = boton("Buscar actualizaciones", "normal", "refrescar", GRIS_ICONO, alto=32, al_pulsar=actualizaciones.boton_pulsado)
        self.s_upd = _seccion("actualizaciones", "Actualizaciones", "Nuevas versiones de la app", self.lbl_upd, self.lbl_upd_extra,
                              fila(self.b_upd, None))
        actualizaciones.estado.cambio.connect(self._refrescar_upd)
        self._refrescar_upd()

        # --- Descargas ---
        self.config_descargas = PanelConfigDescargas()
        rojo = MODULOS["descargas"]
        poner_acento(self.config_descargas, rojo.relleno, rojo.brillante)
        self.s_descargas = _seccion("descargas", "Descargas", "Se aplica a lo que agregues desde ahora en YouTube Downloader",
                                    self.config_descargas)

        # --- Datos ---
        self.carpeta_datos = _dmt_base_dir()
        self.s_datos = _seccion("datos", "Datos de la app", "Configuración, registros y modelos descargados",
                                etiqueta(self.carpeta_datos, 11, rol="terciario", envolver=True),
                                fila(boton("Abrir la carpeta de datos", "normal", "carpeta", GRIS_ICONO, alto=32, al_pulsar=self.abrir_datos),
                                     boton("Abrir los registros", "ghost", "lista", GRIS_ICONO, alto=32, al_pulsar=self.abrir_registros), None))

        self.area.setWidget(contenido)
        cuerpo.addWidget(self.area, 1)
        self._acomodar()

    # --- que aproveche el ancho -----------------------------------------------------------
    def _acomodar(self):
        ancho = (self.width() if self.width() > px(400) else px(1000)) - px(28 + 16 + 22)
        self._acomodar_temas(ancho)
        dos = ancho >= px(ANCHO_DOS_COLUMNAS)
        if dos == self._dos_columnas:
            return
        self._dos_columnas = dos
        g = self.rejilla_secciones
        for s in (self.s_apariencia, self.s_gpu, self.s_upd, self.s_descargas, self.s_datos):
            g.removeWidget(s)
        g.addWidget(self.s_apariencia, 0, 0, 1, 2 if dos else 1)
        if dos:
            g.addWidget(self.s_gpu, 1, 0)
            g.addWidget(self.s_upd, 1, 1)
            g.addWidget(self.s_datos, 2, 1)
            g.addWidget(self.s_descargas, 2, 0, 2, 1)
            g.setColumnStretch(0, 3)
            g.setColumnStretch(1, 2)
            g.setRowStretch(3, 1)
            g.setRowStretch(4, 0)
        else:
            g.addWidget(self.s_gpu, 1, 0)
            g.addWidget(self.s_upd, 2, 0)
            g.addWidget(self.s_descargas, 3, 0)
            g.addWidget(self.s_datos, 4, 0)
            g.setColumnStretch(0, 1)
            g.setColumnStretch(1, 0)
            g.setRowStretch(3, 0)
            g.setRowStretch(4, 0)

    def _acomodar_temas(self, ancho):
        columnas = max(3, min(8, (ancho - px(32)) // px(ANCHO_MUESTRA + 10)))
        if columnas == self._columnas_temas:
            return
        self._columnas_temas = columnas
        g = self.rejilla_temas
        for w in (self.lbl_oscuros, self.lbl_claros, *self.temas.values()):
            g.removeWidget(w)
        fila_actual = 0
        for rotulo, nombres in ((self.lbl_oscuros, TEMAS_OSCUROS), (self.lbl_claros, TEMAS_CLAROS)):
            g.addWidget(rotulo, fila_actual, 0, 1, columnas)
            fila_actual += 1
            for i, n in enumerate(nombres):
                g.addWidget(self.temas[n], fila_actual + i // columnas, i % columnas)
            fila_actual += (len(nombres) + columnas - 1) // columnas
        for c in range(8):
            g.setColumnStretch(c, 1 if c < columnas else 0)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._acomodar()

    def reescalar(self):
        self._acomodar()

    # --- lo que la ventana le pide a cada página ---------------------------------
    def al_entrar(self):
        self._acomodar()
        self.config_descargas.recargar()
        if not self._gpu_medida:
            self._gpu_medida = True
            en_hilo(self._medir_gpu, nombre="dmt_gpu_ajustes")
        if actualizaciones.estado.firma == "pendiente":
            en_hilo(actualizaciones.medir_firma, nombre="dmt_firma")

    def elegir_tema(self, nombre):
        motor.aplicar(nombre)
        for b in self.temas.values():
            b.update()

    def _medir_gpu(self):
        try:
            activa, texto, color = analizar_gpu(is_video=False, ligero=True)
            _nombre, cc = _nvml_info()
            driver = cuda_del_driver()
        except Exception as e:
            print(f"[Ajustes] No se pudo evaluar la GPU: {e}")
            activa, texto, color, cc, driver = False, "No se pudo evaluar la GPU", None, None, None
        partes = []
        if driver:
            partes.append(f"El driver admite hasta CUDA {driver[0]}.{driver[1]}")
        if cc:
            partes.append(f"capacidad de cómputo {cc[0]}.{cc[1]}")
        detalle = " · ".join(partes) if activa else "Sin GPU NVIDIA compatible: las herramientas de IA usan la CPU."
        en_ui(self._poner_gpu, texto, color, detalle)

    def _poner_gpu(self, texto, color, detalle):
        self.lbl_gpu.setText(texto)
        color_etiqueta(self.lbl_gpu, color if color != "gray" else None)
        self.lbl_gpu_detalle.setText(detalle)

    def _refrescar_upd(self):
        e = actualizaciones.estado
        texto, color = e.texto()
        self.lbl_upd.setText(texto)
        color_etiqueta(self.lbl_upd, color)
        self.lbl_upd_extra.setText(e.extra())
        self.lbl_upd_extra.setVisible(bool(e.extra()))
        self.b_upd.setText("  " + e.texto_boton())
        self.b_upd.setEnabled(not e.ocupado())

    def abrir_datos(self):
        os.makedirs(self.carpeta_datos, exist_ok=True)
        abrir_en_explorador(self.carpeta_datos, self.window())

    def abrir_registros(self):
        carpeta = os.path.join(self.carpeta_datos, "logs")
        os.makedirs(carpeta, exist_ok=True)
        abrir_en_explorador(carpeta, self.window())
