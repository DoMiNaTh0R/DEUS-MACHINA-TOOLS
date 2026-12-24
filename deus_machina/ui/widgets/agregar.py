# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Cómo entran los archivos a un módulo. Se pueden soltar en cualquier parte de la ventana (ver CapaSoltar en
ventana.py); aquí están los botones para elegir archivos o una carpeta y lo que se ve mientras no hay nada.
"""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QFrame, QVBoxLayout, QWidget

from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible
from deus_machina.ui.tema.tokens import alfa
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.base import boton, estilo, etiqueta, fila, icono, tam_fijo

LIMITE_CARPETA = 5000       # una carpeta enorme por error no debe llenar la lista
LIMITE_VISITADAS = 200000   # ni tener a la app recorriendo un disco entero (soltar C:\ por error)


def filtro_dialogo(nombre, extensiones):
    """'Videos (*.mp4 *.mkv);;Todos los archivos (*.*)' para el buscador de archivos."""
    patron = " ".join("*" + e for e in sorted(extensiones))
    return f"{nombre} ({patron});;Todos los archivos (*.*)"


def rutas_de_soltar(mime):
    """Rutas locales de un arrastre (rutas con espacios, varias a la vez, unidades de red)."""
    if not mime.hasUrls():
        return []
    return [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]


def separar_validas(rutas, extensiones):
    """(admitidas, cuántas se rechazaron) según las extensiones del módulo."""
    if not extensiones:
        return list(rutas), 0
    buenas = [r for r in rutas if os.path.splitext(r)[1].lower() in extensiones]
    return buenas, len(rutas) - len(buenas)


def buscar_en_carpetas(rutas, extensiones=None):
    """
    Lo recibido, con cada carpeta cambiada por sus archivos admitidos (y los de sus subcarpetas, en orden).
    Devuelve (archivos, cortado): cortado = se llegó a LIMITE_CARPETA o a LIMITE_VISITADAS y puede faltar algo.
    Puede tardar (discos lentos, unidades de red): desde la interfaz se llama con expandir_en_hilo.
    """
    salida, visitadas = [], 0
    for r in rutas:
        if not os.path.isdir(r):
            salida.append(r)
            continue
        for base, carpetas, nombres in os.walk(r):
            carpetas.sort()
            visitadas += len(nombres) + 1
            for n in sorted(nombres):
                if not extensiones or os.path.splitext(n)[1].lower() in extensiones:
                    salida.append(os.path.join(base, n))
                    if len(salida) >= LIMITE_CARPETA:
                        return salida, True
            if visitadas >= LIMITE_VISITADAS:
                return salida, True
    return salida, False


def archivos_de_carpeta(carpeta, extensiones=None):
    """Los archivos de una carpeta y sus subcarpetas, en orden, hasta LIMITE_CARPETA."""
    return buscar_en_carpetas([carpeta], extensiones)[0]


def expandir_rutas(rutas, extensiones=None):
    """Lo soltado, con cada carpeta cambiada por sus archivos."""
    return buscar_en_carpetas(rutas, extensiones)[0]


def expandir_en_hilo(rutas, extensiones, al_terminar, widget=None):
    """
    al_terminar(archivos, cortado), siempre en el hilo de la interfaz. Sin carpetas responde al momento;
    con carpetas las recorre en segundo plano: una carpeta enorme o una unidad lenta no congela la ventana.
    """
    rutas = list(rutas)
    if not any(os.path.isdir(r) for r in rutas):
        al_terminar(rutas, False)
        return
    aviso("Buscando archivos en la carpeta…", "info", widget, ms=1800)

    def _trabajo():
        try:
            resultado = buscar_en_carpetas(rutas, extensiones)
        except Exception as e:
            print(f"[Carpeta] No se pudo recorrer: {e}")
            resultado = ([], False)
        en_ui(al_terminar, *resultado)
    en_hilo(_trabajo, nombre="dmt_carpeta")


def aviso_carpeta_cortada(n, widget=None):
    aviso(f"La carpeta es muy grande: solo se tomaron los primeros {n} archivos.", "aviso", widget, ms=7000)


class BotonesAgregar(QWidget):
    """'Agregar archivos' y 'Agregar carpeta', con el color del módulo."""
    archivos = Signal(list)         # rutas admitidas
    rechazados = Signal(int)        # cuántas no eran del formato admitido

    def __init__(self, brillante, extensiones=None, nombre_filtro="Archivos", varios=True, filtros=None, alto=32, al_buscar=None,
                 corto=False):
        super().__init__()
        self._extensiones = set(extensiones or ())
        self._nombre_filtro = nombre_filtro
        self._varios = varios
        self._filtros = filtros
        self._al_buscar = al_buscar
        if not varios:
            texto = "Cambiar" if corto else "Elegir archivo"
        else:
            texto = "Archivos" if corto else "Agregar archivos"
        self.b_archivos = boton(texto, "acento", "mas", brillante, alto=alto, al_pulsar=self.buscar,
                                ayuda="Agregar archivos" if corto and varios else None)
        self.b_carpeta = boton("Carpeta" if corto else "Agregar carpeta", "normal", "carpeta_mas", alto=alto, al_pulsar=self.buscar_carpeta,
                               ayuda="Agregar todos los archivos de una carpeta")
        self.setLayout(fila(self.b_archivos, self.b_carpeta))
        # Después de meterlo en su lugar: un botón suelto que se hace visible es una ventana propia,
        # y se veía aparecer y desaparecer una ventanita cada vez que se abría un módulo
        if not varios:
            self.b_carpeta.hide()

    def buscar(self):
        if self._al_buscar:
            self._al_buscar()
            return
        filtro = self._filtros or (filtro_dialogo(self._nombre_filtro, self._extensiones) if self._extensiones
                                   else "Todos los archivos (*.*)")
        if self._varios:
            rutas, _ = QFileDialog.getOpenFileNames(self.window(), self._nombre_filtro, "", filtro)
        else:
            ruta, _ = QFileDialog.getOpenFileName(self.window(), self._nombre_filtro, "", filtro)
            rutas = [ruta] if ruta else []
        # El buscador también deja elegir "Todos los archivos": se revisa igual que al soltar
        self._entregar([os.path.normpath(r) for r in rutas])

    def buscar_carpeta(self):
        carpeta = QFileDialog.getExistingDirectory(self.window(), "Agregar carpeta")
        if not carpeta:
            return
        expandir_en_hilo([os.path.normpath(carpeta)], self._extensiones, self._llego_carpeta, self)

    def _llego_carpeta(self, rutas, cortado):
        if not rutas:
            aviso("En esa carpeta no hay archivos que este módulo admita.", "aviso", self)
            return
        if cortado:
            aviso_carpeta_cortada(len(rutas), self)
        self.archivos.emit(rutas)

    def _entregar(self, rutas):
        buenas, malas = separar_validas(rutas, self._extensiones)
        if buenas:
            self.archivos.emit(buenas)
        if malas:
            self.rechazados.emit(malas)


class EstadoVacio(QFrame):
    """Lo que se ve sin archivos: el icono del módulo, qué hacer y los botones. Un clic en cualquier parte abre el buscador."""

    def __init__(self, nombre_icono, relleno, brillante, titulo, detalle, botones=None, al_pulsar=None):
        super().__init__()
        self._botones = botones
        self._al_pulsar = al_pulsar
        if botones or al_pulsar:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 12, 24, 12)
        v.setSpacing(4)
        v.addStretch(1)
        self._tile = tile = QFrame()
        tam_fijo(tile, 72, 72)
        estilo(tile, lambda: f"background:{alfa(relleno, 0.26)}; border:1px solid {alfa(legible(brillante), 0.4)}; border-radius:{px(20)}px;")
        adentro = QVBoxLayout(tile)
        adentro.setContentsMargins(0, 0, 0, 0)
        adentro.addWidget(icono(nombre_icono, brillante, 34, 1.7), alignment=Qt.AlignmentFlag.AlignCenter)
        v.addWidget(tile, alignment=Qt.AlignmentFlag.AlignCenter)
        v.addSpacing(10)
        self.lbl_titulo = etiqueta(titulo, 16, 600, alinear=Qt.AlignmentFlag.AlignCenter, envolver=True)
        self.lbl_detalle = etiqueta(detalle, 12, rol="secundario", alinear=Qt.AlignmentFlag.AlignCenter, envolver=True)
        v.addWidget(self.lbl_titulo)
        v.addWidget(self.lbl_detalle)
        if botones is not None:
            v.addSpacing(12)
            v.addWidget(botones, alignment=Qt.AlignmentFlag.AlignCenter)
        v.addStretch(1)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._tile.setVisible(self.height() >= px(206))     # en un hueco bajo, el icono se encimaba con el título

    def fijar_texto(self, titulo=None, detalle=None):
        if titulo is not None:
            self.lbl_titulo.setText(titulo)
        if detalle is not None:
            self.lbl_detalle.setText(detalle)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(ev.position().toPoint()):
            if self._al_pulsar:
                self._al_pulsar()
            elif self._botones is not None:
                self._botones.buscar()
