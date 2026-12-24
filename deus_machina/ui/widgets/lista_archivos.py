# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Lista de archivos de un trabajo, con sus botones para agregar y lo que se ve cuando está vacía. Las filas
se dibujan a mano sobre una lista de Qt: no crea un widget por fila, así da igual si son 3 archivos o 5,000.
"""
import collections
import concurrent.futures
import os
import re

from PySide6.QtCore import QAbstractListModel, QByteArray, QEvent, QMimeData, QModelIndex, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QMenu, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from deus_machina.ui.puente import en_ui
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA
from deus_machina.ui.widgets.agregar import BotonesAgregar, EstadoVacio
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.base import VistaLista, boton, color_etiqueta, en_widget, etiqueta, fila, fuente, tarjeta

_R_RUTA, _R_DETALLE, _R_ESTADO, _R_COLOR, _R_FRACCION = (Qt.ItemDataRole.UserRole + i for i in range(1, 6))

# Pocos a la vez: leer los datos de un video lanza un ffprobe
_lectores = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="dmt_detalle")
# Las previsualizaciones, aparte: así no esperan detrás de los datos (ni al revés)
_pintores = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="dmt_miniatura")
_MIME_FILA = "application/x-dmt-fila"
LADO_MINIATURA = 44             # el cuadro de la previsualización, dentro de la fila
_MINIATURAS_GUARDADAS = 600     # en memoria a la vez (las que más tiempo llevan sin verse se sueltan)


# Formas de ordenar la lista de un clic: (texto del menú, clave)
ORDENES = (("Nombre (A → Z)", "nombre"), ("Nombre (Z → A)", "nombre_inv"), ("Más antiguo primero", "fecha"),
           ("Más reciente primero", "fecha_inv"), ("Invertir el orden actual", "invertir"))


def orden_natural(texto):
    """Clave para ordenar como una persona: 'cap 2' va antes que 'cap 10'."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.findall(r"\d+|\D+", texto.casefold())]


def _fecha_de(ruta):
    try:
        return os.path.getmtime(ruta)
    except OSError:
        return 0.0


def tam_legible(n):
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} GB"
    if n >= 1024 ** 2:
        return f"{n / 1024 ** 2:.0f} MB"
    return f"{max(1, n // 1024)} KB"


class ModeloArchivos(QAbstractListModel):
    def __init__(self, repetidos=False):
        super().__init__()
        self.filas = []
        self._indice = {}
        self.repetidos = repetidos

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        f = self.filas[index.row()]
        return {Qt.ItemDataRole.DisplayRole: f["nombre"], _R_RUTA: f["ruta"], _R_DETALLE: f["detalle"],
                _R_ESTADO: f["estado"], _R_COLOR: f["color"], _R_FRACCION: f["fraccion"]}.get(role)

    def _reindexar(self):
        self._indice = {f["ruta"]: i for i, f in enumerate(self.filas)}

    def agregar(self, rutas):
        """Agrega las que no estén ya; devuelve las que entraron."""
        if self.repetidos:
            nuevas = list(rutas)
        else:
            vistas = set(self._indice)
            nuevas = [r for r in rutas if not (r in vistas or vistas.add(r))]
        if not nuevas:
            return []
        ini = len(self.filas)
        self.beginInsertRows(QModelIndex(), ini, ini + len(nuevas) - 1)
        for r in nuevas:
            self.filas.append({"ruta": r, "nombre": os.path.basename(r), "detalle": "", "estado": "",
                               "color": None, "fraccion": None})
        self._reindexar()
        self.endInsertRows()
        return nuevas

    def quitar(self, fila_i):
        if 0 <= fila_i < len(self.filas):
            self.beginRemoveRows(QModelIndex(), fila_i, fila_i)
            self.filas.pop(fila_i)
            self._reindexar()
            self.endRemoveRows()

    def limpiar(self):
        self.beginResetModel()
        self.filas = []
        self._indice = {}
        self.endResetModel()

    def mover(self, de, a):
        """Lleva la fila 'de' a la posición 'a'."""
        n = len(self.filas)
        a = max(0, min(n - 1, a))
        if de == a or not 0 <= de < n:
            return a
        destino = a + 1 if a > de else a
        self.beginMoveRows(QModelIndex(), de, de, QModelIndex(), destino)
        self.filas.insert(a, self.filas.pop(de))
        self._reindexar()
        self.endMoveRows()
        return a

    def ordenar(self, clave):
        """Reordena toda la lista: 'nombre', 'nombre_inv', 'fecha', 'fecha_inv' o 'invertir'."""
        if len(self.filas) < 2:
            return
        self.beginResetModel()
        if clave == "invertir":
            self.filas.reverse()
        elif clave.startswith("fecha"):
            self.filas.sort(key=lambda f: (_fecha_de(f["ruta"]), orden_natural(f["nombre"])), reverse=clave.endswith("_inv"))
        else:
            self.filas.sort(key=lambda f: (orden_natural(f["nombre"]), f["ruta"]), reverse=clave.endswith("_inv"))
        self._reindexar()
        self.endResetModel()

    # --- reordenar arrastrando dentro de la lista ---
    fija = False        # mientras corre un trabajo las filas no se mueven

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.fija:
            return base
        if index.isValid():
            return base | Qt.ItemFlag.ItemIsDragEnabled
        return base | Qt.ItemFlag.ItemIsDropEnabled

    def supportedDropActions(self):
        return Qt.DropAction.MoveAction

    def mimeTypes(self):
        return [_MIME_FILA]

    def mimeData(self, indexes):
        datos = QMimeData()
        if indexes:
            datos.setData(_MIME_FILA, QByteArray(str(indexes[0].row()).encode()))
        return datos

    def dropMimeData(self, datos, _accion, fila, _columna, parent):
        if not datos.hasFormat(_MIME_FILA):
            return False
        de = int(bytes(datos.data(_MIME_FILA)).decode())
        a = fila if fila >= 0 else (parent.row() if parent.isValid() else len(self.filas))
        self.mover(de, a - 1 if a > de else a)
        return False        # ya se movió aquí: que la vista no borre nada

    def actualizar(self, ruta, **campos):
        i = self._indice.get(ruta)
        if i is None:
            return
        self.filas[i].update(campos)
        idx = self.index(i)
        self.dataChanged.emit(idx, idx)


class _Delegado(QStyledItemDelegate):
    ALTO = 56
    ANCHO_ESTADO = 120

    def __init__(self, nombre_icono, relleno, brillante, quitable=True):
        super().__init__()
        self._icono = nombre_icono
        self._r, self._b = relleno, brillante
        self.quitable = quitable
        self.miniatura_de = None        # f(ruta) -> QPixmap | None: la previsualización en lugar del icono

    def sizeHint(self, _opt, _idx):
        return QSize(100, px(self.ALTO + 6))

    def _rect_x(self, rect):
        lado = px(28)
        return QRect(rect.right() - px(38), rect.top() + (rect.height() - lado) // 2, lado, lado)

    def paint(self, p, opt, idx):
        tk = t()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(opt.rect).adjusted(0.5, px(3) + 0.5, -0.5, -px(3) - 0.5)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        elegida = bool(opt.state & QStyle.StateFlag.State_Selected)
        b = legible(self._b)
        p.setPen(QColor(b if elegida else (tk.borde2 if hover else tk.borde)))
        p.setBrush(QColor(tk.sup2 if (hover or elegida) else tk.sup1))
        p.drawRoundedRect(caja, px(10), px(10))
        alto = opt.rect.height()
        arriba = opt.rect.top()

        # La previsualización del archivo (si se puede) o el cuadrito con el icono del módulo
        mini = self.miniatura_de(idx.data(_R_RUTA)) if self.miniatura_de else None
        if mini is not None and not mini.isNull():
            lado = px(LADO_MINIATURA)
            cuadro = QRectF(opt.rect.left() + px(9), arriba + (alto - lado) / 2, lado, lado)
            ruta = QPainterPath()
            ruta.addRoundedRect(cuadro, px(6), px(6))
            p.fillPath(ruta, QColor(tk.sup3))
            ancho_m = mini.width() / mini.devicePixelRatio()
            alto_m = mini.height() / mini.devicePixelRatio()
            escala = min(lado / max(1.0, ancho_m), lado / max(1.0, alto_m))
            w, h = ancho_m * escala, alto_m * escala
            p.save()
            p.setClipPath(ruta)
            p.drawPixmap(QRectF(cuadro.left() + (lado - w) / 2, cuadro.top() + (lado - h) / 2, w, h), mini, QRectF(mini.rect()))
            p.restore()
        else:
            lado = px(36)
            cuadro = QRectF(opt.rect.left() + px(12), arriba + (alto - lado) / 2, lado, lado)
            ruta = QPainterPath()
            ruta.addRoundedRect(cuadro, px(8), px(8))
            c = QColor(self._r)
            c.setAlphaF(0.28)
            p.fillPath(ruta, c)
            ico = px(18)
            p.drawPixmap(int(cuadro.left() + (lado - ico) / 2), int(cuadro.top() + (lado - ico) / 2), pix(self._icono, self._b, 18))

        derecha = opt.rect.right() - (px(44) if self.quitable else px(12))
        fraccion = idx.data(_R_FRACCION)
        estado = idx.data(_R_ESTADO) or ""
        ancho_estado = px(self.ANCHO_ESTADO)
        col_x = derecha - ancho_estado - px(8) if (estado or fraccion is not None) else derecha
        izq = opt.rect.left() + px(60)
        centro = arriba + alto // 2

        # Nombre y detalle
        f_nombre, f_detalle = fuente(13, 600), fuente(11)
        detalle = idx.data(_R_DETALLE) or ""
        p.setFont(f_nombre)
        p.setPen(QColor(tk.txt))
        nombre = QFontMetrics(f_nombre).elidedText(idx.data(), Qt.TextElideMode.ElideMiddle, col_x - izq - px(8))
        if detalle:
            p.drawText(QRect(izq, centro - px(20), col_x - izq, px(20)), Qt.AlignmentFlag.AlignVCenter, nombre)
            p.setFont(f_detalle)
            p.setPen(QColor(tk.txt2))
            p.drawText(QRect(izq, centro + px(1), col_x - izq, px(17)), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f_detalle).elidedText(detalle, Qt.TextElideMode.ElideRight, col_x - izq - px(8)))
        else:
            p.drawText(QRect(izq, arriba, col_x - izq, alto), Qt.AlignmentFlag.AlignVCenter, nombre)

        # Estado y barrita
        if estado or fraccion is not None:
            color = legible(idx.data(_R_COLOR)) or b
            p.setFont(fuente(11, 600))
            p.setPen(QColor(color))
            p.drawText(QRect(col_x, centro - px(18), ancho_estado, px(18)),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, estado)
            if fraccion is not None:
                pista = QRectF(col_x, centro + px(5), ancho_estado, px(5))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(tk.sup3))
                p.drawRoundedRect(pista, pista.height() / 2, pista.height() / 2)
                if fraccion > 0:
                    lleno = QRectF(pista)
                    lleno.setWidth(max(pista.height(), ancho_estado * min(1.0, fraccion)))
                    p.setBrush(QColor(color))
                    p.drawRoundedRect(lleno, pista.height() / 2, pista.height() / 2)

        # Quitar
        if self.quitable:
            rx = self._rect_x(opt.rect)
            if hover:
                p.setPen(QColor(tk.borde2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(rx).adjusted(0.5, 0.5, -0.5, -0.5), px(7), px(7))
            ico_x = px(14)
            p.drawPixmap(rx.left() + (rx.width() - ico_x) // 2, rx.top() + (rx.height() - ico_x) // 2,
                         pix("x", tk.txt2 if hover else tk.txt3, 14))
        p.restore()

    def editorEvent(self, ev, model, opt, idx):
        if (self.quitable and ev.type() == QEvent.Type.MouseButtonRelease
                and self._rect_x(opt.rect).contains(ev.position().toPoint())):
            model.quitar(idx.row())
            return True
        return False


class _VistaReordenable(VistaLista):
    """Solo acepta soltar mientras se arrastra una de sus filas: los archivos de fuera son cosa de la ventana."""

    def startDrag(self, acciones):
        self.setAcceptDrops(True)
        try:
            super().startDrag(acciones)
        finally:
            self.setAcceptDrops(False)


class ListaArchivos(QWidget):
    """
    El área de archivos de un módulo. Vacía muestra qué hacer; con archivos, "3 archivos listos · 2.4 GB" y la
    lista. Avisa si cambia lo que hay.
    """
    cambio = Signal()

    def __init__(self, nombre_icono, relleno, brillante, detalle_fn=None, sufijo_vacio="Ningún archivo seleccionado",
                 reordenable=False, repetidos=False, extensiones=None, nombre_filtro="Archivos", varios=True,
                 titulo_vacio="Agrega tus archivos", detalle_vacio="", no_es="un archivo admitido", miniaturas=False):
        super().__init__()
        self._detalle_fn = detalle_fn
        self._sufijo_vacio = sufijo_vacio
        self._bytes, self._total = {}, 0
        self._t_peso = QTimer(self)
        self._t_peso.setSingleShot(True)
        self._t_peso.setInterval(120)
        self._t_peso.timeout.connect(self._pintar_peso)
        self._no_es = no_es
        self._bloqueada = False
        self._varios = varios
        self.modelo = ModeloArchivos(repetidos)
        self.delegado = _Delegado(nombre_icono, relleno, brillante)
        # Previsualizaciones: se leen solo las de las filas que se están viendo, en segundo plano
        self._minis = collections.OrderedDict()     # ruta -> QPixmap (None: no se pudo)
        self._pedidas = set()
        if miniaturas:
            self.delegado.miniatura_de = self._miniatura_de

        self._resumen = etiqueta(sufijo_vacio, 13, 600, rol="secundario", recortar=Qt.TextElideMode.ElideRight)
        self._peso = etiqueta("", 12, rol="secundario")
        self._limpiar = boton("Limpiar", "ghost", "borrador", alto=30, al_pulsar=self.limpiar)
        self._limpiar.setVisible(False)
        self.botones = BotonesAgregar(brillante, extensiones, nombre_filtro, varios, alto=30, corto=True)
        self._botones_vacio = BotonesAgregar(brillante, extensiones, nombre_filtro, varios, alto=38)
        for b in (self.botones, self._botones_vacio):
            b.archivos.connect(self.agregar if varios else self.fijar)
            b.rechazados.connect(self._rechazados)

        self.vista = (_VistaReordenable if reordenable else VistaLista)(self.modelo, self.delegado)
        self.vacio = EstadoVacio(nombre_icono, relleno, brillante, titulo_vacio,
                                 detalle_vacio or "Suéltalos en cualquier parte de la ventana o elígelos aquí.",
                                 botones=self._botones_vacio)

        controles = [self.botones, 4, self._resumen, None, self._peso, self._limpiar]
        self._orden = None
        self._orden_a_la_vista = True
        if reordenable:
            self.vista.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.vista.setDragEnabled(True)
            self.vista.setDropIndicatorShown(True)
            self.vista.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
            self.vista.setDefaultDropAction(Qt.DropAction.MoveAction)
            self.vista.setAcceptDrops(False)
            self.vista.setUniformItemSizes(False)
            self._b_ordenar = boton("Ordenar", "ghost", "ordenar", GRIS_ICONO, alto=30, al_pulsar=self._menu_ordenar,
                                    ayuda="Ordenar toda la lista de un clic")
            orden = [etiqueta("Orden de la lista", 12, rol="secundario"),
                     etiqueta("· mueve las filas con el ratón o con las flechas", 11, rol="terciario"), None, self._b_ordenar]
            for nombre, ayuda, fn in (("flecha_arriba", "Al principio", lambda: self._mover_a(0)),
                                      ("arriba", "Subir", lambda: self._mover_por(-1)),
                                      ("abajo", "Bajar", lambda: self._mover_por(1)),
                                      ("flecha_abajo", "Al final", lambda: self._mover_a(len(self.modelo.filas) - 1))):
                orden.append(boton("", "ghost", nombre, GRIS_ICONO, 30, 30, al_pulsar=fn, ayuda=ayuda))
            self._orden = en_widget(fila(*orden, espacio=6))
            self._orden.setVisible(False)
        self._cabecera = en_widget(fila(*controles, espacio=6))

        pozo = tarjeta("pozo")
        interno = QVBoxLayout(pozo)
        interno.setContentsMargins(10, 10, 10, 8)
        interno.setSpacing(6)
        interno.addWidget(self._cabecera)
        if self._orden is not None:
            interno.addWidget(self._orden)
        self._pila = QStackedWidget()
        self._pila.addWidget(self.vacio)
        self._pila.addWidget(self.vista)
        interno.addWidget(self._pila, 1)
        self._cabecera.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(pozo)

        self.modelo.rowsRemoved.connect(self._al_quitar)

    def rutas(self):
        return [f["ruta"] for f in self.modelo.filas]

    def mostrar_orden(self, si):
        """La barra de "Orden de la lista" solo estorba cuando el orden no importa (se sigue pudiendo arrastrar)."""
        self._orden_a_la_vista = bool(si)
        if self._orden is not None:
            self._orden.setVisible(self._orden_a_la_vista and len(self.modelo.filas) > 1)

    def buscar(self):
        """Ctrl+O."""
        self.botones.buscar()

    def _rechazados(self, n):
        aviso(f"{n} archivo{'s' if n != 1 else ''} no es {self._no_es}.", "aviso", self)

    def _menu_ordenar(self):
        menu = QMenu(self)
        for texto, clave in ORDENES:
            menu.addAction(texto, lambda c=clave: self.ordenar(c))
        menu.exec(self._b_ordenar.mapToGlobal(self._b_ordenar.rect().bottomLeft()))

    def ordenar(self, clave):
        """Ordena toda la lista (ver ORDENES). Con un trabajo en curso no se toca."""
        if self._bloqueada:
            aviso("Espera a que termine el trabajo en curso para cambiar el orden.", "aviso", self)
            return
        self.modelo.ordenar(clave)
        self.cambio.emit()

    def _fila_elegida(self):
        marcadas = self.vista.selectionModel().selectedIndexes()
        return marcadas[0].row() if marcadas else None

    def _mover_a(self, destino):
        if self._bloqueada:
            aviso("Espera a que termine el trabajo en curso para cambiar el orden.", "aviso", self)
            return
        i = self._fila_elegida()
        if i is None:
            aviso("Haz clic en una fila para elegirla.", "info", self)
            return
        final = self.modelo.mover(i, destino)
        self.vista.setCurrentIndex(self.modelo.index(final))

    def _mover_por(self, paso):
        i = self._fila_elegida()
        if i is None:
            aviso("Haz clic en una fila para elegirla.", "info", self)
            return
        self._mover_a(i + paso)

    def agregar(self, rutas):
        if self._bloqueada:
            aviso("Espera a que termine el trabajo en curso para agregar más archivos.", "aviso", self)
            return 0
        nuevas = self.modelo.agregar(rutas)
        if nuevas:
            self._refrescar()
            self.cambio.emit()
            for r in dict.fromkeys(nuevas):     # solo lo que entró, y cada archivo una vez
                self._leer_detalle(r)
        return len(nuevas)

    def fijar(self, rutas):
        if self._bloqueada:
            aviso("Espera a que termine el trabajo en curso.", "aviso", self)
            return
        self.modelo.limpiar()
        self._bytes, self._total = {}, 0
        self.agregar(rutas)

    def limpiar(self):
        self.modelo.limpiar()
        self._bytes, self._total = {}, 0
        self._refrescar()
        self.cambio.emit()

    def bloquear(self, bloqueada):
        """Mientras corre el trabajo no se puede quitar, limpiar ni agregar nada."""
        self._bloqueada = bloqueada
        self.modelo.fija = bloqueada
        if self._orden is not None:
            self._orden.setEnabled(not bloqueada)
        self.delegado.quitable = not bloqueada
        self._limpiar.setEnabled(not bloqueada)
        self.botones.setEnabled(not bloqueada)
        self._botones_vacio.setEnabled(not bloqueada)
        self.vista.viewport().update()

    def _al_quitar(self, *_):
        vivos = self.modelo._indice
        self._bytes = {k: v for k, v in self._bytes.items() if k in vivos}
        self._total = sum(self._bytes.values())
        self._refrescar()
        self.cambio.emit()

    def _leer_detalle(self, ruta):
        fn = self._detalle_fn

        def _trabajo():
            try:
                tam = os.path.getsize(ruta)
            except OSError:
                tam = 0
            detalle = tam_legible(tam) if tam else ""
            en_ui(self._poner_detalle, ruta, detalle, tam)
            if fn:
                try:
                    extra = fn(ruta)
                except Exception as e:
                    print(f"[Lista] Sin datos de {os.path.basename(ruta)}: {e}")
                    return
                if extra:
                    en_ui(self._poner_detalle, ruta, f"{extra} · {detalle}" if detalle else extra, tam)
        _lectores.submit(_trabajo)

    # --- previsualizaciones ---
    def _miniatura_de(self, ruta):
        """La que ya está lista (o None). Si nunca se pidió, se pide: llega sola y la fila se vuelve a pintar."""
        if ruta in self._minis:
            self._minis.move_to_end(ruta)
            return self._minis[ruta]
        if ruta and ruta not in self._pedidas:
            self._pedidas.add(ruta)
            dpr = max(1.0, self.devicePixelRatioF())
            _pintores.submit(self._leer_miniatura, ruta, int(px(LADO_MINIATURA) * dpr), dpr)
        return None

    def _leer_miniatura(self, ruta, lado, dpr):
        from deus_machina.servicios.miniaturas import miniatura
        en_ui(self._poner_miniatura, ruta, miniatura(ruta, lado), dpr)

    def _poner_miniatura(self, ruta, png, dpr):
        try:
            self._pedidas.discard(ruta)
            pm = None
            if png:
                pm = QPixmap.fromImage(QImage.fromData(png))
                pm.setDevicePixelRatio(dpr)
            self._minis[ruta] = pm
            while len(self._minis) > _MINIATURAS_GUARDADAS:
                self._minis.popitem(last=False)
            self.modelo.actualizar(ruta)            # la fila se pinta de nuevo, ya con su imagen
        except RuntimeError:
            pass                                    # la lista ya se cerró

    def _poner_detalle(self, ruta, detalle, tam):
        """Llega una vez o dos por archivo: el total se lleva sumando y se pinta agrupado (con miles no se nota)."""
        if ruta not in self.modelo._indice:
            return      # lo quitaron mientras se leía
        self._total += tam - self._bytes.get(ruta, 0)
        self._bytes[ruta] = tam
        self.modelo.actualizar(ruta, detalle=detalle)
        if not self._t_peso.isActive():
            self._t_peso.start()

    def _pintar_peso(self):
        self._peso.setText(f"{tam_legible(self._total)} en total" if self._total and self.modelo.filas else "")

    def _refrescar(self):
        n = len(self.modelo.filas)
        self._limpiar.setVisible(n > 0)
        self._cabecera.setVisible(n > 0)
        if self._orden is not None:
            self._orden.setVisible(n > 1 and self._orden_a_la_vista)    # con un solo archivo no hay nada que ordenar
        self._pila.setCurrentWidget(self.vista if n else self.vacio)
        if n == 0:
            self._resumen.setText(self._sufijo_vacio)
            self._resumen.setProperty("rol", "secundario")
            color_etiqueta(self._resumen, None)
            self._peso.setText("")
            return
        self._resumen.setText(f"{n} archivo{'s' if n != 1 else ''} listo{'s' if n != 1 else ''}")
        color_etiqueta(self._resumen, MARCA)
        self._pintar_peso()

    def limpiar_estados(self):
        for r in self.rutas():
            self.modelo.actualizar(r, estado="", color=None, fraccion=None)

    def estado(self, ruta, texto, color=None, fraccion=None):
        campos = {"estado": texto, "color": color}
        if fraccion is not None:
            campos["fraccion"] = fraccion
        self.modelo.actualizar(ruta, **campos)

    def avance(self, ruta, fraccion):
        self.modelo.actualizar(ruta, fraccion=fraccion, estado=f"{int(fraccion * 100)} %")
