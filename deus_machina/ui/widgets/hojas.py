# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Las páginas de un PDF en miniatura, para acomodarlas: se arrastran para cambiar el orden, se giran y se
quitan (y se pueden recuperar). Nada se guarda hasta pulsar el botón: aquí solo se decide cómo va a quedar.

El arrastre lo hace esta misma lista (no el modo "libre" de Qt, que solo soltaba si la hoja caía justo entre
dos): al arrastrar, una barra de color marca dónde va a quedar, se puede soltar en cualquier parte, se
mueven todas las elegidas juntas y la lista se desplaza sola al llegar arriba o abajo.
"""
from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QFontMetrics, QIcon, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import MARCA, MARCA_RELLENO, ROJO_TEXTO
from deus_machina.ui.widgets.base import fuente

_ORIGINAL, _GIRO, _QUITADA, _BASE, _LUGAR = (Qt.ItemDataRole.UserRole + i for i in range(1, 6))
_MIME = "application/x-dmt-hojas"
LADO = 150


def texto_hoja(lugar, original, quitada):
    """(lo principal, lo de antes): ("3", "antes 5"), ("3", "") si no se movió, ("Quitada", "antes 5")."""
    if quitada:
        return "Quitada", f"antes {original}"
    return str(lugar), ("" if lugar == original else f"antes {original}")


class _DelegadoHoja(QStyledItemDelegate):
    """La miniatura y, debajo, su lugar nuevo grande y «antes N» en gris tenue."""

    def __init__(self, vista, relleno, brillante):
        super().__init__(vista)
        self._vista = vista
        self._relleno, self._brillante = relleno, brillante

    def sizeHint(self, _opt, _idx):
        g = self._vista.gridSize()
        return QSize(g.width() - px(8), g.height() - px(8))

    def paint(self, p, opt, idx):
        tk = t()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(opt.rect).adjusted(1.5, 1.5, -1.5, -1.5)
        if opt.state & QStyle.StateFlag.State_Selected:
            fondo = QColor(self._relleno)
            fondo.setAlphaF(0.35)
            p.setPen(QPen(QColor(legible(self._brillante)), 1.5))
            p.setBrush(fondo)
            p.drawRoundedRect(caja, px(8), px(8))
        elif opt.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tk.sup2))
            p.drawRoundedRect(caja, px(8), px(8))

        # Miniatura, centrada en su cuadro
        lado = self._vista.iconSize()
        icono = idx.data(Qt.ItemDataRole.DecorationRole)
        arriba = opt.rect.top() + px(6)
        if isinstance(icono, QIcon):
            pm = icono.pixmap(lado)
            ancho = pm.width() / pm.devicePixelRatio()
            alto = pm.height() / pm.devicePixelRatio()
            x = opt.rect.left() + (opt.rect.width() - ancho) / 2
            y = arriba + (lado.height() - alto) / 2
            p.drawPixmap(QRectF(x, y, ancho, alto), pm, QRectF(pm.rect()))

        # Lugar nuevo y de dónde venía
        principal, antes = texto_hoja(idx.data(_LUGAR) or 0, (idx.data(_ORIGINAL) or 0) + 1, bool(idx.data(_QUITADA)))
        f1, f2 = fuente(13, 600), fuente(11)
        m1, m2 = QFontMetrics(f1), QFontMetrics(f2)
        hueco = px(6) if antes else 0
        a1, a2 = m1.horizontalAdvance(principal), (m2.horizontalAdvance(antes) if antes else 0)
        x0 = opt.rect.left() + (opt.rect.width() - (a1 + hueco + a2)) // 2
        zona = QRect(opt.rect.left(), arriba + lado.height() + px(4), opt.rect.width(),
                     max(px(18), opt.rect.bottom() - (arriba + lado.height() + px(4))))
        p.setFont(f1)
        p.setPen(QColor(legible(ROJO_TEXTO) if idx.data(_QUITADA) else tk.txt))
        p.drawText(QRect(x0, zona.top(), a1 + 2, zona.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   principal)
        if antes:
            p.setFont(f2)
            p.setPen(QColor(tk.txt3))
            p.drawText(QRect(x0 + a1 + hueco, zona.top(), a2 + 2, zona.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, antes)
        p.restore()


class Hojas(QListWidget):
    cambio = Signal()

    def __init__(self, relleno=MARCA_RELLENO, brillante=MARCA):
        super().__init__()
        self._brillante = brillante
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)      # el orden lo cambia esta lista, no el modo libre de Qt
        self.setWrapping(True)
        self.setSpacing(px(10))
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)                        # (después de setMovement: Static lo apaga)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDropIndicatorShown(False)                # la barra la dibuja paintEvent
        self.setAutoScroll(False)                        # el desplazamiento al arrastrar lo lleva _auto
        self.setMouseTracking(True)
        # Solo acepta soltar mientras se mueve una de sus hojas: los archivos de fuera son cosa de la ventana
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.setItemDelegate(_DelegadoHoja(self, relleno, brillante))
        self._lugar = None              # (índice donde caería, rectángulo de referencia, ¿a su derecha?)
        self._paso_auto = 0
        self._t_auto = QTimer(self)
        self._t_auto.setInterval(30)
        self._t_auto.timeout.connect(self._auto_paso)
        self.reescalar()

    def reescalar(self):
        self.setIconSize(QSize(px(LADO), px(LADO)))
        self.setGridSize(QSize(px(LADO + 26), px(LADO + 44)))

    # --- llenar ---
    def vaciar(self):
        self.clear()
        self.cambio.emit()

    def agregar_hoja(self, indice, png, giro_original=0):
        """Una página leída (en el hilo de las miniaturas, ya convertida aquí a imagen)."""
        base = QPixmap.fromImage(QImage.fromData(png))
        item = QListWidgetItem()
        item.setData(_ORIGINAL, indice)
        item.setData(_GIRO, 0)
        item.setData(_QUITADA, False)
        item.setData(_BASE, base)
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        item.setFlags((item.flags() | Qt.ItemFlag.ItemIsDragEnabled) & ~Qt.ItemFlag.ItemIsDropEnabled)
        self.addItem(item)
        self._pintar(item)
        self._renumerar()

    # --- lo que se le hace a las elegidas ---
    def _elegidas(self):
        marcadas = self.selectedItems()
        return marcadas or []

    def girar(self, grados):
        for item in self._elegidas():
            item.setData(_GIRO, (item.data(_GIRO) + grados) % 360)
            self._pintar(item)
        self.cambio.emit()

    def quitar(self):
        """Quitar marca la hoja (sale tachada, sin color): un clic en Recuperar la devuelve."""
        for item in self._elegidas():
            item.setData(_QUITADA, not item.data(_QUITADA))
            self._pintar(item)
        self._renumerar()

    def recuperar_todo(self):
        """Todo como estaba en el PDF: orden, giros y páginas quitadas."""
        items = [self.takeItem(0) for _ in range(self.count())]
        for item in sorted(items, key=lambda i: i.data(_ORIGINAL)):
            item.setData(_GIRO, 0)
            item.setData(_QUITADA, False)
            self.addItem(item)
            self._pintar(item)
        self._renumerar()

    def elegir_paginas(self, indices):
        """Selecciona las páginas originales indicadas (para girar o quitar un rango de un jalón)."""
        self.clearSelection()
        for n in range(self.count()):
            item = self.item(n)
            item.setSelected(item.data(_ORIGINAL) in indices)

    def mover_elegidas(self, destino):
        """
        Lleva las hojas elegidas (juntas, en su orden) al lugar 'destino' (0 = al principio, count() = al
        final), contado como estaba la lista ANTES de sacarlas. Es lo que hace soltar una hoja arrastrada.
        """
        filas = sorted(self.row(i) for i in self.selectedItems())
        if not filas:
            return
        destino = max(0, min(self.count(), destino))
        destino -= sum(1 for f in filas if f < destino)
        items = [self.takeItem(f) for f in reversed(filas)][::-1]
        for k, item in enumerate(items):
            self.insertItem(destino + k, item)
        self.clearSelection()
        for item in items:
            item.setSelected(True)
        self.selectionModel().setCurrentIndex(self.indexFromItem(items[0]), self.selectionModel().SelectionFlag.NoUpdate)
        self.scrollToItem(items[0])
        self._renumerar()

    # --- el resultado ---
    def orden(self):
        """Índices originales en el orden en que quedan, sin las quitadas."""
        return [self.item(n).data(_ORIGINAL) for n in range(self.count()) if not self.item(n).data(_QUITADA)]

    def giros(self):
        return {self.item(n).data(_ORIGINAL): self.item(n).data(_GIRO) for n in range(self.count())
                if self.item(n).data(_GIRO)}

    def hay_cambios(self):
        originales = [self.item(n).data(_ORIGINAL) for n in range(self.count())]
        return bool(self.giros()) or self.orden() != originales or originales != sorted(originales)

    # --- arrastrar para reordenar ---
    def lugar_para(self, pos):
        """
        Dónde caería una hoja soltada en 'pos' (coordenadas de la vista): la hoja más cercana manda y, según
        la mitad sobre la que está el ratón, va antes o después de ella. Devuelve (índice, rect, ¿después?).
        """
        mejor = None
        for n in range(self.count()):
            r = self.visualItemRect(self.item(n))
            if r.isEmpty():
                continue
            dx = max(r.left() - pos.x(), 0, pos.x() - r.right())
            dy = max(r.top() - pos.y(), 0, pos.y() - r.bottom())
            d = dx * dx + 4 * dy * dy          # la fila pesa más: no salta a la de arriba por un pelo
            if mejor is None or d < mejor[0]:
                mejor = (d, n, r)
        if mejor is None:
            return 0, None, False
        _d, n, r = mejor
        despues = pos.x() >= r.center().x()
        return (n + 1 if despues else n), r, despues

    def startDrag(self, _acciones):
        elegidas = self.selectedItems()
        if not elegidas:
            return
        drag = QDrag(self)
        datos = QMimeData()
        datos.setData(_MIME, QByteArray(b"hojas"))
        drag.setMimeData(datos)
        drag.setPixmap(self._imagen_arrastre(elegidas))
        drag.setHotSpot(QPoint(drag.pixmap().width() // 2, drag.pixmap().height() // 2))
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.setAcceptDrops(False)
            self.viewport().setAcceptDrops(False)
            self._terminar_arrastre()

    def _imagen_arrastre(self, elegidas):
        """La miniatura que acompaña al ratón (con cuántas son, si son varias)."""
        lado = px(90)
        pm = elegidas[0].icon().pixmap(self.iconSize()).scaled(lado, lado, Qt.AspectRatioMode.KeepAspectRatio,
                                                                Qt.TransformationMode.SmoothTransformation)
        if len(elegidas) > 1:
            pm = QPixmap(pm)
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRect(pm.width() - px(30), 0, px(30), px(22))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(legible(self._brillante)))
            p.drawRoundedRect(r, px(11), px(11))
            p.setPen(QColor("#ffffff"))
            p.setFont(fuente(11, 700))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(len(elegidas)))
            p.end()
        return pm

    def dragEnterEvent(self, ev):
        if ev.source() is self and ev.mimeData().hasFormat(_MIME):
            ev.setDropAction(Qt.DropAction.MoveAction)
            ev.accept()
        else:
            ev.ignore()

    def dragMoveEvent(self, ev):
        if ev.source() is not self:
            ev.ignore()
            return
        pos = ev.position().toPoint()
        self._lugar = self.lugar_para(pos)
        self._auto(pos)
        ev.setDropAction(Qt.DropAction.MoveAction)
        ev.accept()
        self.viewport().update()

    def dragLeaveEvent(self, ev):
        self._terminar_arrastre()
        ev.accept()

    def dropEvent(self, ev):
        if ev.source() is not self:
            ev.ignore()
            return
        destino = self.lugar_para(ev.position().toPoint())[0]
        self._terminar_arrastre()
        self.mover_elegidas(destino)
        ev.setDropAction(Qt.DropAction.MoveAction)
        ev.accept()

    def _terminar_arrastre(self):
        self._lugar = None
        self._paso_auto = 0
        self._t_auto.stop()
        self.viewport().update()

    def _auto(self, pos):
        """Cerca del borde de arriba o de abajo, la lista se desplaza sola (más rápido cuanto más cerca)."""
        borde, alto = px(40), self.viewport().height()
        if pos.y() < borde:
            self._paso_auto = -max(4, (borde - pos.y()) // 2)
        elif pos.y() > alto - borde:
            self._paso_auto = max(4, (pos.y() - (alto - borde)) // 2)
        else:
            self._paso_auto = 0
        if self._paso_auto and not self._t_auto.isActive():
            self._t_auto.start()
        elif not self._paso_auto:
            self._t_auto.stop()

    def _auto_paso(self):
        barra = self.verticalScrollBar()
        barra.setValue(barra.value() + self._paso_auto)
        self._lugar = self.lugar_para(self.viewport().mapFromGlobal(QCursor.pos()))
        self.viewport().update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not self._lugar or self._lugar[1] is None:
            return
        _i, r, despues = self._lugar
        x = r.right() + px(5) if despues else r.left() - px(5)
        x = max(px(2), min(self.viewport().width() - px(2), x))
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pluma = QPen(QColor(legible(self._brillante)), px(4))
        pluma.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pluma)
        p.drawLine(x, r.top() + px(6), x, r.bottom() - px(6))
        p.end()

    # --- dibujo ---
    def _pintar(self, item):
        pix = item.data(_BASE)
        giro = item.data(_GIRO)
        if giro:
            pix = pix.transformed(QTransform().rotate(giro), Qt.TransformationMode.SmoothTransformation)
        if item.data(_QUITADA):
            pix = QPixmap(pix)
            p = QPainter(pix)
            p.fillRect(pix.rect(), QColor(20, 20, 20, 170))
            p.setPen(QPen(QColor("#e74c3c"), max(3, pix.width() // 30)))
            p.drawLine(pix.rect().topLeft(), pix.rect().bottomRight())
            p.drawLine(pix.rect().topRight(), pix.rect().bottomLeft())
            p.end()
        item.setIcon(QIcon(pix))

    def _renumerar(self):
        """Debajo de cada hoja: su lugar nuevo y, si se movió o se quitó, «antes N» (de qué página venía)."""
        lugar = 0
        for n in range(self.count()):
            item = self.item(n)
            original = item.data(_ORIGINAL) + 1
            quitada = bool(item.data(_QUITADA))
            if not quitada:
                lugar += 1
            item.setData(_LUGAR, None if quitada else lugar)
            principal, antes = texto_hoja(lugar, original, quitada)
            item.setText(f"{principal} · {antes}" if antes else principal)     # lo que leen el lector de pantalla y las pruebas
        self.cambio.emit()
