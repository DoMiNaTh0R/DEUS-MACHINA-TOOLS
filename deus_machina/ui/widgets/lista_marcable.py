# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Lista de opciones para marcar (casillas) o para elegir una (exclusiva), para las ventanas
de pistas de audio y subtítulos. filas: [(texto, valor, marcada)] o [(texto, valor, marcada,
habilitada)]; (texto, None, None) es el título de un grupo (no se marca).
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from deus_machina.ui.tema.escala import px
from deus_machina.ui.widgets.base import fuente

ALTO_FILA = 30


class ListaMarcable(QListWidget):
    cambio = Signal()

    def __init__(self, filas, multiple=True, filas_visibles=9):
        super().__init__()
        self._multiple = bool(multiple)
        self._ajustando = False
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setProperty("clase", "marco_lista")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        elegibles = []
        for f in filas:
            texto, valor, marcada = f[0], f[1], f[2]
            it = QListWidgetItem(str(texto))
            if valor is None and marcada is None:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                it.setFont(fuente(11, 700))
            else:
                habilitada = len(f) < 4 or bool(f[3])
                banderas = Qt.ItemFlag.ItemIsUserCheckable
                if habilitada:
                    banderas |= Qt.ItemFlag.ItemIsEnabled
                    elegibles.append(it)
                it.setFlags(banderas)
                it.setCheckState(Qt.CheckState.Checked if marcada else Qt.CheckState.Unchecked)
                it.setData(Qt.ItemDataRole.UserRole, valor)
            it.setSizeHint(it.sizeHint().expandedTo(self.sizeHint().__class__(0, px(ALTO_FILA))))
            self.addItem(it)
        if not self._multiple and elegibles:          # elegir una: exactamente una marcada
            marcadas = [i for i in elegibles if i.checkState() == Qt.CheckState.Checked]
            for i in marcadas[1:]:
                i.setCheckState(Qt.CheckState.Unchecked)
            if not marcadas:
                elegibles[0].setCheckState(Qt.CheckState.Checked)
        self.setFixedHeight(min(max(1, len(filas)), filas_visibles) * px(ALTO_FILA) + 10)
        self.itemChanged.connect(self._al_cambiar)
        self.itemClicked.connect(self._al_clic)

    def _al_clic(self, it):
        # Un clic en cualquier parte de la fila marca (no solo en la casilla)
        if not (it.flags() & Qt.ItemFlag.ItemIsEnabled):
            return
        pos = self.viewport().mapFromGlobal(self.cursor().pos())
        if pos.x() > px(26):
            marcada = it.checkState() == Qt.CheckState.Checked
            if self._multiple:
                it.setCheckState(Qt.CheckState.Unchecked if marcada else Qt.CheckState.Checked)
            elif not marcada:
                it.setCheckState(Qt.CheckState.Checked)

    def _al_cambiar(self, it):
        if self._ajustando:
            return
        if not self._multiple:
            self._ajustando = True
            if it.checkState() == Qt.CheckState.Checked:
                for i in range(self.count()):
                    otro = self.item(i)
                    if otro is not it and (otro.flags() & Qt.ItemFlag.ItemIsUserCheckable):
                        otro.setCheckState(Qt.CheckState.Unchecked)
            else:
                it.setCheckState(Qt.CheckState.Checked)      # no puede quedar ninguna
            self._ajustando = False
        self.cambio.emit()

    def valores(self):
        """Valores marcados, en el orden de la lista."""
        salida = []
        for i in range(self.count()):
            it = self.item(i)
            if (it.flags() & Qt.ItemFlag.ItemIsUserCheckable) and it.checkState() == Qt.CheckState.Checked:
                salida.append(it.data(Qt.ItemDataRole.UserRole))
        return salida

    def marcar(self, criterio):
        """Marca o desmarca según criterio(valor) -> bool (botones Todas / Ninguna / Original)."""
        self._ajustando = True
        for i in range(self.count()):
            it = self.item(i)
            if it.flags() & Qt.ItemFlag.ItemIsEnabled and it.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                it.setCheckState(Qt.CheckState.Checked if criterio(it.data(Qt.ItemDataRole.UserRole))
                                 else Qt.CheckState.Unchecked)
        self._ajustando = False
        self.cambio.emit()
