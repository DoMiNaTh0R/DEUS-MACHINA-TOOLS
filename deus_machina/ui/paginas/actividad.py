# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Actividad: todo lo que la app está haciendo, de todos los módulos, y lo que terminó hace poco."""
import os

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import QStackedWidget, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout

from deus_machina.nucleo import energia

from deus_machina.ui.actividad import actividad, hace_cuanto
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible
from deus_machina.ui.tema.motor import t as tokens_actuales
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA, MODULOS, NARANJA, ROJO_TEXTO, Modulo
from deus_machina.ui.widgets.barra_destino import abrir_en_explorador
from deus_machina.ui.widgets.agregar import EstadoVacio
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.base import (Ventanita, VistaLista, boton, boton_primario, escalar_arbol, etiqueta, etiqueta_marca, fila,
                                          fuente, tarjeta)
from deus_machina.ui.widgets.segmentado import Segmentado

ALTO_FILA = 60
REFRESCO_MS = 250       # varios avisos seguidos se pintan una sola vez
_ESTADOS = {"ok": ("check", MARCA), "cancelado": ("x", NARANJA), "error": ("alerta", ROJO_TEXTO)}
NADA = "Nada"
AL_TERMINAR = {NADA: None, "Suspender": energia.SUSPENDER, "Apagar": energia.APAGAR}
SEGUNDOS_AVISO = 60
YO = Modulo("actividad", "Actividad", "Actividad", "#555b6a", "#b4bac6", "actividad",
            "Todo lo que la app está haciendo, de todos los módulos")


class _Modelo(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.filas = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        return self.filas[index.row()] if index.isValid() and role == Qt.ItemDataRole.UserRole else None

    def poner(self, filas):
        """Si son los mismos trabajos solo se repintan: la lista no salta ni pierde su posición."""
        if [f["id"] for f in filas] == [f["id"] for f in self.filas]:
            self.filas = filas
            if filas:
                self.dataChanged.emit(self.index(0), self.index(len(filas) - 1))
            return
        self.beginResetModel()
        self.filas = filas
        self.endResetModel()


class _Delegado(QStyledItemDelegate):
    def sizeHint(self, _o, _i):
        return QSize(100, px(ALTO_FILA))

    def _boton(self, rect, d):
        """(rectángulo, icono, color, ayuda) de la acción de la fila, o None."""
        lado = px(30)
        r = QRect(rect.right() - px(44), rect.top() + (rect.height() - lado) // 2, lado, lado)
        if "estado" not in d:
            return (r, "x", ROJO_TEXTO, "Cancelar") if d.get("cancelar") else None
        carpeta = d.get("carpeta")
        return (r, "carpeta", GRIS_ICONO, "Abrir la carpeta") if carpeta and os.path.isdir(carpeta) else None

    def paint(self, p, opt, idx):
        tk = tokens_actuales()
        d = idx.data(Qt.ItemDataRole.UserRole)
        m = MODULOS.get(d["modulo"])
        relleno, brillante = (m.relleno, m.brillante) if m else (YO.relleno, YO.brillante)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        p.setPen(QColor(tk.borde2 if hover else tk.borde))
        p.setBrush(QColor(tk.sup2 if hover else tk.sup1))
        p.drawRoundedRect(QRectF(opt.rect).adjusted(0.5, px(3) + 0.5, -0.5, -px(3) - 0.5), px(10), px(10))
        alto = opt.rect.height()
        arriba = opt.rect.top()

        lado = px(34)
        cuadro = QRectF(opt.rect.left() + px(12), arriba + (alto - lado) / 2, lado, lado)
        ruta = QPainterPath()
        ruta.addRoundedRect(cuadro, px(8), px(8))
        c = QColor(relleno)
        c.setAlphaF(0.30)
        p.fillPath(ruta, c)
        ico = px(18)
        p.drawPixmap(int(cuadro.left() + (lado - ico) / 2), int(cuadro.top() + (lado - ico) / 2), pix(m.icono if m else "actividad", brillante, 18))

        accion = self._boton(opt.rect, d)
        der = (accion[0].left() - px(12)) if accion else (opt.rect.right() - px(14))
        izq = opt.rect.left() + px(58)
        terminado = "estado" in d
        ancho_extra = px(110 if terminado else 130)
        ancho = der - izq - ancho_extra - px(10)
        f1, f2, f3 = fuente(13, 600), fuente(11), fuente(11, 600)
        p.setFont(f1)
        p.setPen(QColor(tk.txt))
        p.drawText(QRect(izq, arriba + px(11), ancho, px(20)), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f1).elidedText(str(d["titulo"]), Qt.TextElideMode.ElideRight, ancho))
        p.setFont(f2)
        p.setPen(QColor(tk.txt2))
        p.drawText(QRect(izq, arriba + px(31), ancho, px(17)), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f2).elidedText(str(d.get("detalle") or ""), Qt.TextElideMode.ElideRight, ancho))

        x = der - ancho_extra
        if terminado:
            icono_, color = _ESTADOS.get(d["estado"], _ESTADOS["error"])
            p.drawPixmap(x, arriba + (alto - px(16)) // 2, pix(icono_, color, 16))
            p.setFont(f2)
            p.setPen(QColor(tk.txt2))
            p.drawText(QRect(x + px(22), arriba, ancho_extra - px(22), alto), Qt.AlignmentFlag.AlignVCenter,
                       hace_cuanto(d.get("fin", 0)))
        else:
            fraccion = max(0.0, min(1.0, d.get("fraccion") or 0))
            b = legible(brillante)
            p.setFont(f3)
            p.setPen(QColor(b))
            p.drawText(QRect(x, arriba + px(12), ancho_extra, px(16)), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{int(fraccion * 100)} %")
            pista = QRectF(x, arriba + px(34), ancho_extra, px(6))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tk.sup3))
            p.drawRoundedRect(pista, pista.height() / 2, pista.height() / 2)
            if fraccion > 0:
                lleno = QRectF(pista)
                lleno.setWidth(max(pista.height(), ancho_extra * fraccion))
                p.setBrush(QColor(b))
                p.drawRoundedRect(lleno, pista.height() / 2, pista.height() / 2)

        if accion:
            r, nombre, color, _ayuda = accion
            p.setPen(QColor(tk.borde2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), px(7), px(7))
            ico = px(16)
            p.drawPixmap(r.left() + (r.width() - ico) // 2, r.top() + (r.height() - ico) // 2, pix(nombre, color, 16))
        p.restore()

    def editorEvent(self, ev, _model, opt, idx):
        if ev.type() != QEvent.Type.MouseButtonRelease or ev.button() != Qt.MouseButton.LeftButton:
            return False
        d = idx.data(Qt.ItemDataRole.UserRole)
        accion = self._boton(opt.rect, d)
        if not accion or not accion[0].contains(ev.position().toPoint()):
            return False
        if "estado" in d:
            abrir_en_explorador(d["carpeta"])
        else:
            d["cancelar"]()
        return True

    def helpEvent(self, ev, vista, opt, idx):
        d = idx.data(Qt.ItemDataRole.UserRole)
        if d is None:
            return False
        accion = self._boton(opt.rect, d)
        texto = accion[3] if accion and accion[0].contains(ev.pos()) else str(d["titulo"])
        QToolTip.showText(ev.globalPos(), texto, vista)
        return True


def _lista():
    modelo = _Modelo()
    return VistaLista(modelo, _Delegado()), modelo


def _en_pozo(widget):
    pozo = tarjeta("pozo")
    interno = QVBoxLayout(pozo)
    interno.setContentsMargins(10, 8, 10, 8)
    interno.addWidget(widget)
    return pozo


class _DialogoCuenta(Ventanita):
    """Antes de apagar o suspender: un minuto para arrepentirse. No roba el foco y queda encima."""

    def __init__(self, parent, accion, al_cancelar, al_cumplir, segundos=SEGUNDOS_AVISO):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Todo terminó")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._accion, self._quedan = accion, segundos
        self._al_cancelar, self._al_cumplir = al_cancelar, al_cumplir
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(8)
        lay.addWidget(etiqueta_marca("Todo terminó", 16))
        self.lbl = etiqueta("", 13, envolver=True)
        lay.addWidget(self.lbl)
        lay.addSpacing(6)
        lay.addLayout(fila(boton("Cancelar", "normal", alto=36, al_pulsar=self.cancelar), None,
                           boton_primario(f"{accion.upper()} YA", alto=36, al_pulsar=self.cumplir)))
        escalar_arbol(self)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tic)
        self._pintar()
        self._timer.start()

    def _pintar(self):
        verbo = "se apagará" if self._accion == energia.APAGAR else "se suspenderá"
        self.lbl.setText(f"La PC {verbo} en {self._quedan} s.")

    def _tic(self):
        self._quedan -= 1
        self._pintar()
        if self._quedan <= 0:
            self.cumplir()

    def cancelar(self):
        self._timer.stop()
        self.close()
        self._al_cancelar()

    def cumplir(self):
        self._timer.stop()
        self.close()
        self._al_cumplir()


class Pagina(PaginaBase):
    clave = "actividad"

    def __init__(self, ventana):
        super().__init__(ventana)
        self.m = YO
        v = self.armar(margenes=(28, 16, 28, 20))

        self.v_curso, self.m_curso = _lista()
        self.v_fin, self.m_fin = _lista()
        self.pila_curso = QStackedWidget()
        self.pila_curso.addWidget(EstadoVacio("actividad", YO.relleno, YO.brillante, "Nada trabajando ahora mismo",
                                              "Lo que pongas a trabajar en cualquier módulo aparece aquí, con su avance."))
        self.pila_curso.addWidget(self.v_curso)
        self.pila_fin = QStackedWidget()
        self.pila_fin.addWidget(EstadoVacio("check", YO.relleno, YO.brillante, "Todavía no hay nada terminado",
                                            "Aquí aparecerá lo que termines, con un botón para abrir su carpeta."))
        self.pila_fin.addWidget(self.v_fin)
        self.b_limpiar = boton("Limpiar", "ghost", "borrador", GRIS_ICONO, alto=28, al_pulsar=self.limpiar)

        # Opción especial: apagar o suspender la PC cuando termine todo (vale una vez; no se recuerda)
        self._al_terminar = None
        self._cuenta = None
        self.s_final = Segmentado(list(AL_TERMINAR), NADA, compacto=True, al_cambiar=self._cambio_al_terminar)
        self.lbl_final = etiqueta("", 11, color=NARANJA, envolver=True)
        self.lbl_final.setVisible(False)
        v.addLayout(fila(etiqueta_marca("En curso", 13), None, etiqueta("Al terminar todo:", 12, rol="secundario"),
                         self.s_final, espacio=8))
        v.addWidget(self.lbl_final)
        v.addWidget(_en_pozo(self.pila_curso), 2)
        v.addLayout(fila(etiqueta_marca("Terminado hace poco", 13), None, self.b_limpiar))
        v.addWidget(_en_pozo(self.pila_fin), 3)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESCO_MS)
        self._timer.timeout.connect(self._refrescar)
        actividad.cambio.connect(self._programar)
        actividad.cambio.connect(self._vigilar)
        self._refrescar()

    def al_entrar(self):
        self._refrescar()

    def _programar(self):
        """Sin gastar nada si la página no está a la vista: al entrar se pone al día."""
        if self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def _refrescar(self):
        activos = list(actividad.activos.values())
        recientes = list(actividad.recientes)
        self.m_curso.poner(activos)
        self.m_fin.poner(recientes)
        self.pila_curso.setCurrentIndex(1 if activos else 0)
        self.pila_fin.setCurrentIndex(1 if recientes else 0)
        self.b_limpiar.setEnabled(bool(recientes))

    def limpiar(self):
        actividad.limpiar_recientes()
        self._refrescar()

    # --- al terminar todo: apagar o suspender -------------------------------------------
    def _cambio_al_terminar(self, valor):
        accion = AL_TERMINAR[valor]
        if accion and not actividad.activos:
            aviso("No hay nada trabajando: elige esto cuando empieces un trabajo largo.", "info", self)
            self.s_final.fijar(NADA)
            accion = None
        self._al_terminar = accion
        self.lbl_final.setVisible(bool(accion))
        if accion:
            verbo = "se apague" if accion == energia.APAGAR else "se suspenda"
            self.lbl_final.setText(f"Cuando termine lo que está trabajando, la PC {verbo} (con un minuto para cancelar). "
                                   "Una Transcripción en vivo cuenta como trabajo hasta que la detengas.")

    def _vigilar(self):
        """Cada cambio de la actividad: si ya no queda nada trabajando y hay algo pedido, empieza la cuenta."""
        if self._al_terminar and not actividad.activos and self._cuenta is None:
            self._cuenta = _DialogoCuenta(self.window(), self._al_terminar, self._cancelar_final, self._cumplir_final)
            self._cuenta.show()

    def _cancelar_final(self):
        self._cuenta = None
        self._al_terminar = None
        self.s_final.fijar(NADA)
        self.lbl_final.setVisible(False)

    def _cumplir_final(self):
        accion = self._al_terminar
        self._cancelar_final()
        if accion:
            energia.ejecutar(accion)
