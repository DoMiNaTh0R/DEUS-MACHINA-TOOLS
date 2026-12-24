# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""La tarjeta de vista previa de Marcar (PDF): la hoja tal como va a quedar, con la marca de agua que se arrastra."""
import os

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QVBoxLayout

from deus_machina.servicios import pdf_editar as servicio
from deus_machina.servicios.pdf import ErrorPDF
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.widgets.base import boton, etiqueta, fila
from deus_machina.ui.widgets.vista_marca import VistaMarca

LADO_LOGO = 1000        # el logo reducido a esto basta para verlo; al marcar se usa entero


class PreviaMarca(QFrame):
    movida = Signal(float, float)

    def __init__(self, brillante):
        super().__init__()
        self.setProperty("clase", "pozo")
        self.vista = VistaMarca(brillante)
        self.lbl_titulo = etiqueta("Vista previa", 12, 600, recortar=Qt.TextElideMode.ElideMiddle)
        self.b_antes = boton("", "ghost", "izquierda", ancho=28, alto=26, al_pulsar=lambda: self._pasar(-1), ayuda="Página anterior")
        self.b_despues = boton("", "ghost", "derecha", ancho=28, alto=26, al_pulsar=lambda: self._pasar(1), ayuda="Página siguiente")
        self.lbl_pagina = etiqueta("", 11, rol="secundario")
        self.lbl_nota = etiqueta("", 11, rol="terciario", envolver=True)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)
        arriba = fila(self.lbl_titulo, self.b_antes, self.lbl_pagina, self.b_despues, espacio=6)
        arriba.setStretch(0, 1)
        v.addLayout(arriba)
        v.addWidget(self.vista, 1)
        v.addWidget(self.lbl_nota)

        self._op, self._ruta, self._indice, self._total = None, "", 0, 0
        self._hechas = {}               # pieza -> con qué se dibujó, para no repetir lo que no cambió
        self._logo = (None, None)
        self._ocupado = self._otra = False
        self._medidas = (612.0, 792.0)
        self._caja = (0.0, 0.0)
        self._reloj = QTimer(self)      # al escribir o arrastrar un deslizador se dibuja una vez, no en cada paso
        self._reloj.setSingleShot(True)
        self._reloj.setInterval(80)
        self._reloj.timeout.connect(self._dibujar)
        self.vista.movida.connect(self.movida)
        self.vista.cambio_medidas.connect(lambda: self._op is not None and self._reloj.start())
        self._pintar_pie()

    def pedir(self, op, ruta):
        """Estas opciones sobre este PDF ('' = una hoja en blanco). Lo que tarda va en un hilo."""
        if ruta != self._ruta:
            self._ruta, self._indice = ruta, 0
        self._op = op
        self.vista.fijar_opacidad(op.opacidad)
        self._colocar()
        self._reloj.start()

    def _pasar(self, paso):
        self._indice = max(0, min(self._total - 1, self._indice + paso))
        self._pintar_pie()
        self._reloj.start()

    def _colocar(self):
        c = servicio.centro_marca(servicio.fitz.Rect(0, 0, *self._medidas), self._op, *self._caja)
        self.vista.colocar(c.x / self._medidas[0], c.y / self._medidas[1])

    # --- dibujar en un hilo -----------------------------------------------------------------
    def _dibujar(self):
        if self._op is None:
            return
        if self._ocupado:
            self._otra = True           # al terminar la que está en marcha se hace otra con lo último que se pidió
            return
        self._ocupado = True
        op, ruta, indice, hechas = self._op, self._ruta, self._indice, dict(self._hechas)
        dpr = self.vista.devicePixelRatioF()
        ancho, alto = max(50, round(self.vista.width() * dpr)), max(50, round(self.vista.height() * dpr))
        medidas = self._medidas
        logo_previo = self._logo

        def _trabajo():
            piezas, nota, logo = {}, "", logo_previo
            w, h = medidas
            total = self._total
            try:
                fecha = os.path.getmtime(ruta) if ruta and os.path.exists(ruta) else 0
                clave = (ruta, fecha, indice, ancho, alto)
                if hechas.get("hoja") != clave:
                    try:
                        png, w, h, total = servicio.vista_hoja(ruta, indice, ancho, alto)
                    except ErrorPDF as e:
                        png, w, h, total, nota = None, 612.0, 792.0, 0, str(e)
                    piezas["hoja"] = (None if nota else clave, png)
                escala = min(ancho / w, alto / h)
                try:
                    elegidas = servicio.reparto(op, max(1, total))[0]
                except ErrorPDF as e:
                    elegidas, nota = [], nota or str(e)
                toca = indice in elegidas
                clave = (toca, op.numerar, op.posicion, op.formato, op.empezar_en, op.saltar_primera, op.paginas, indice,
                         total, w, h, escala)
                if hechas.get("numero") != clave:
                    piezas["numero"] = (clave, servicio.vista_numero(op, indice, total, w, h, escala) if toca else None)
                if op.marca == servicio.MARCAS[2] and op.imagen and logo[0] != op.imagen:
                    try:
                        logo = (op.imagen, servicio.imagen_marca(op.imagen, lado=LADO_LOGO))
                    except Exception as e:
                        logo = (op.imagen, None)
                        nota = nota or f"No se pudo leer la imagen: {str(e)[:80]}"
                logo_op = logo[1] if logo[0] == op.imagen else None
                clave = (toca, op.marca, op.texto, op.color, op.direccion, op.imagen, op.escala_texto, op.escala_imagen, w, h,
                         escala)
                if hechas.get("marca") != clave:
                    piezas["marca"] = (clave, servicio.vista_marca(op, w, h, escala, logo_op) if toca else None)
                if not toca and not nota:
                    nota = "A esta página no le toca nada."
            except Exception as e:
                print(f"[PDF] Vista previa: {e}")
                nota = nota or "No se pudo dibujar la vista previa."
            en_ui(self._lista, piezas, (w, h), total, logo, nota, ruta)

        en_hilo(_trabajo, nombre="dmt_previa")

    def _lista(self, piezas, medidas, total, logo, nota, ruta):
        self._ocupado = False
        self._logo = logo
        self._medidas, self._total = medidas, total if ruta == self._ruta else self._total
        for nombre, (clave, contenido) in piezas.items():
            self._hechas[nombre] = clave
            if nombre == "hoja":
                self.vista.fijar_hoja(_pixmap(contenido), *medidas)
            elif nombre == "numero":
                self.vista.fijar_numero(_pixmap(contenido))
            elif contenido is None:
                self._caja = (0.0, 0.0)
                self.vista.fijar_marca(None)
            else:
                self._caja = contenido[1:]
                self.vista.fijar_marca(_pixmap(contenido[0]), *self._caja)
        if self._op is not None:
            self._colocar()
        self._pintar_pie(nota)
        if self._otra:
            self._otra = False
            self._dibujar()

    def _pintar_pie(self, nota=""):
        varias = self._total > 1
        self.lbl_titulo.setText(os.path.basename(self._ruta) if self._ruta else "Vista previa")
        self.lbl_pagina.setText(f"{self._indice + 1} / {self._total}" if varias else "")
        for b, puede in ((self.b_antes, self._indice > 0), (self.b_despues, self._indice < self._total - 1)):
            b.setVisible(varias)
            b.setEnabled(puede)
        if not nota:
            if self._op is not None and self._op.marca != servicio.MARCAS[0]:
                nota = "Arrastra la marca para ponerla donde quieras (o muévela con las flechas)."
            elif not self._ruta:
                nota = "Hoja de ejemplo: agrega un PDF para ver la suya."
        self.lbl_nota.setText(nota)


def _pixmap(png):
    if not png:
        return None
    p = QPixmap()
    p.loadFromData(png, "PNG")
    return p
