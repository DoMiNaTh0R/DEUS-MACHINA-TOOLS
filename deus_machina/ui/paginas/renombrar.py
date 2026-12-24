# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Renombrador Masivo: vista previa en vivo, sin importar cuántos archivos sean."""
import os

from PySide6.QtCore import QAbstractListModel, QEvent, QFileInfo, QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from deus_machina.nucleo.archivos import VALID_AUDIO_EXT, VALID_IMAGE_EXT, VALID_PDF_EXT, VALID_VIDEO_EXT
from deus_machina.servicios import renombrar as servicio
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos.resumen import mostrar_resumen
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible, t
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA, NARANJA, ROJO_TEXTO
from deus_machina.ui.widgets.agregar import BotonesAgregar, EstadoVacio
from deus_machina.ui.widgets.avisos import advertir, aviso, informar, preguntar
from deus_machina.ui.widgets.base import (VistaLista, alto_fijo, ancho_minimo, boton, campo, combo, en_widget, etiqueta, fila, fuente,
                                          rotulado, separador, tarjeta)
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones, grupo
from deus_machina.ui.widgets.segmentado import Interruptor, Segmentado

ALTO_FILA = 42


def _icono_de(ruta):
    ext = os.path.splitext(ruta)[1].lower()
    if ext in VALID_IMAGE_EXT:
        return "image"
    if ext in VALID_VIDEO_EXT:
        return "film"
    if ext in VALID_AUDIO_EXT:
        return "music"
    if ext in VALID_PDF_EXT:
        return "pdf"
    return "archivo"


def _columnas(ancho):
    """(x del número, x del icono, nombre actual, flecha, nombre nuevo): lo mismo para la cabecera y las filas."""
    num, ico, flecha, quitar = px(34), px(26), px(30), px(34)
    resto = max(px(60), ancho - num - ico - flecha - quitar - px(12))
    actual = int(resto * 0.46)
    x_actual = num + ico + px(6)
    x_flecha = x_actual + actual
    x_nuevo = x_flecha + flecha
    return x_actual, actual, x_flecha, flecha, x_nuevo, resto - actual


class _Modelo(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.filas = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.UserRole:
            return self.filas[index.row()]
        return None

    def refrescar(self):
        """Nombres nuevos: la cantidad de filas no cambió (sin parpadeo ni salto de la vista)."""
        if self.filas:
            self.dataChanged.emit(self.index(0), self.index(len(self.filas) - 1))

    def rehacer(self, filas):
        self.beginResetModel()
        self.filas = filas
        self.endResetModel()


class _Delegado(QStyledItemDelegate):
    """Número, tipo de archivo, cómo se llama ahora → cómo se va a llamar."""

    def __init__(self, pagina):
        super().__init__()
        self.pagina = pagina

    def sizeHint(self, _o, _i):
        return QSize(100, px(ALTO_FILA))

    @staticmethod
    def _rect_x(rect):
        lado = px(26)
        return QRect(rect.right() - px(32), rect.top() + (rect.height() - lado) // 2, lado, lado)

    def paint(self, p, opt, idx):
        tk = t()
        m = self.pagina.m
        d = idx.data(Qt.ItemDataRole.UserRole)
        r = opt.rect
        elegida = bool(opt.state & QStyle.StateFlag.State_Selected)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        repetido = bool(d.get("dup"))
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(r).adjusted(0.5, px(2) + 0.5, -0.5, -px(2) - 0.5)
        if elegida:
            fondo = QColor(m.relleno)
            fondo.setAlphaF(0.24)
            p.setBrush(fondo)
            p.setPen(QColor(legible(m.brillante)))
        else:
            p.setBrush(QColor(tk.sup2 if hover else tk.sup1))
            p.setPen(QColor(legible(ROJO_TEXTO) if repetido else (tk.borde2 if hover else tk.borde)))
        p.drawRoundedRect(caja, px(8), px(8))

        ancho = r.width()
        izq = r.left()
        centro = Qt.AlignmentFlag.AlignVCenter
        x_actual, ancho_actual, x_flecha, ancho_flecha, x_nuevo, ancho_nuevo = _columnas(ancho)
        # Número
        f_num = fuente(11, 600)
        p.setFont(f_num)
        p.setPen(QColor(tk.txt3))
        p.drawText(QRect(izq + px(6), r.top(), px(28), r.height()), Qt.AlignmentFlag.AlignCenter, str(idx.row() + 1))
        # Tipo de archivo
        lado = px(16)
        p.drawPixmap(izq + px(36), r.top() + (r.height() - lado) // 2, pix(_icono_de(d["path"]), m.brillante, 16))
        # Cómo se llama ahora
        f_actual, f_nuevo = fuente(12), fuente(13, 600)
        p.setFont(f_actual)
        p.setPen(QColor(tk.txt2))
        nombre = os.path.basename(d["path"])
        p.drawText(QRect(izq + x_actual, r.top(), ancho_actual - px(6), r.height()), centro,
                   QFontMetrics(f_actual).elidedText(nombre, Qt.TextElideMode.ElideMiddle, ancho_actual - px(6)))
        # La flecha
        nuevo = d.get("new_name") or ""
        cambia = bool(nuevo) and nuevo != nombre
        color_flecha = ROJO_TEXTO if repetido else (m.brillante if cambia else tk.txt3)
        lado = px(15)
        p.drawPixmap(izq + x_flecha + (ancho_flecha - lado) // 2, r.top() + (r.height() - lado) // 2,
                     pix("alerta" if repetido else "flecha_derecha", color_flecha, 15, 2.1))
        # Cómo se va a llamar
        hay_x = (hover or elegida) and self.pagina.se_puede_quitar()
        ancho_texto = ancho_nuevo - (px(6) if not hay_x else px(10))
        p.setFont(f_nuevo)
        p.setPen(QColor(legible(ROJO_TEXTO) if repetido else tk.txt))
        p.drawText(QRect(izq + x_nuevo, r.top(), ancho_texto, r.height()), centro,
                   QFontMetrics(f_nuevo).elidedText(nuevo, Qt.TextElideMode.ElideMiddle, ancho_texto))
        if hay_x:
            rx = self._rect_x(r)
            lado = px(14)
            p.drawPixmap(rx.left() + (rx.width() - lado) // 2, rx.top() + (rx.height() - lado) // 2, pix("x", tk.txt2, 14))
        p.restore()

    def editorEvent(self, ev, _model, opt, idx):
        if (ev.type() == QEvent.Type.MouseButtonRelease and self.pagina.se_puede_quitar()
                and self._rect_x(opt.rect).contains(ev.position().toPoint())):
            self.pagina.quitar_fila(idx.row())
            return True
        return False


class _CabeceraColumnas(QWidget):
    """Los títulos de las columnas, alineados con las filas."""

    def __init__(self, vista):
        super().__init__()
        self._vista = vista
        alto_fijo(self, 22)

    def paintEvent(self, _ev):
        tk = t()
        p = QPainter(self)
        f = fuente(10, 700, espaciado=0.8)
        p.setFont(f)
        p.setPen(QColor(tk.txt3))
        x_actual, ancho_actual, _xf, _af, x_nuevo, ancho_nuevo = _columnas(self._vista.viewport().width())
        centro = Qt.AlignmentFlag.AlignVCenter
        p.drawText(QRect(px(6), 0, px(28), self.height()), Qt.AlignmentFlag.AlignCenter, "#")
        p.drawText(QRect(x_actual, 0, ancho_actual, self.height()), centro, "NOMBRE ACTUAL")
        p.drawText(QRect(x_nuevo, 0, ancho_nuevo, self.height()), centro, "NOMBRE NUEVO")
        p.end()


class Pagina(PaginaBase):
    clave = "renombrar"
    extensiones = frozenset()   # admite cualquier archivo

    def __init__(self, ventana):
        super().__init__(ventana)
        self._ocupado = False
        self._hilo = None
        self._hay_aviso = False
        self._descendente = False
        self._ajustando = False
        m = self.m
        cuerpo = self.armar()

        # === Los archivos ===
        self.botones = BotonesAgregar(m.brillante, nombre_filtro="Archivos para renombrar", alto=30, corto=True)
        self.botones_vacio = BotonesAgregar(m.brillante, nombre_filtro="Archivos para renombrar", alto=38)
        for b in (self.botones, self.botones_vacio):
            b.archivos.connect(self.recibir_archivos)
        self.lbl_cuenta = etiqueta("0 archivos", 12, 600, color=m.brillante, recortar=Qt.TextElideMode.ElideRight)
        self.c_orden = combo(servicio.CRITERIOS_ORDEN, al_cambiar=lambda _=None: self._ordenar())
        self.c_orden.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)   # con espacio, se lee completo
        ancho_minimo(self.c_orden, 96)                                                  # en ventana angosta, cede
        self.b_dir = boton("A-Z", "normal", "ordenar", GRIS_ICONO, alto=32, al_pulsar=self._cambiar_direccion)

        self.modelo = _Modelo()
        self.vista = VistaLista(self.modelo, _Delegado(self))
        self.vista.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cabecera_columnas = _CabeceraColumnas(self.vista)
        # Si aparece la barra de desplazamiento cambian las columnas: que los títulos sigan alineados
        self.vista.verticalScrollBar().rangeChanged.connect(lambda *_: self.cabecera_columnas.update())
        self.vacio = EstadoVacio(m.icono, m.relleno, m.brillante, "Agrega los archivos que quieres renombrar",
                                 "Suéltalos en cualquier parte de la ventana o elígelos aquí: la vista previa es en vivo.",
                                 botones=self.botones_vacio)

        herramientas = en_widget(fila(
            etiqueta("Ordenar por", 12, rol="secundario"), self.c_orden, self.b_dir, None,
            boton("", "ghost", "arriba", GRIS_ICONO, 32, 32, al_pulsar=lambda: self._mover(-1), ayuda="Subir"),
            boton("", "ghost", "abajo", GRIS_ICONO, 32, 32, al_pulsar=lambda: self._mover(1), ayuda="Bajar"),
            boton("", "ghost", "x", ROJO_TEXTO, 32, 32, al_pulsar=self._quitar, ayuda="Quitar lo elegido"),
            boton("", "ghost", "papelera", ROJO_TEXTO, 32, 32, al_pulsar=self._limpiar, ayuda="Limpiar la lista"), espacio=6))
        self._cabecera = en_widget(fila(self.botones, 6, self.lbl_cuenta, None, espacio=6))
        self._herramientas = herramientas
        pagina_lista = QWidget()
        lay_lista = QVBoxLayout(pagina_lista)
        lay_lista.setContentsMargins(0, 0, 0, 0)
        lay_lista.setSpacing(2)
        lay_lista.addWidget(self.cabecera_columnas)
        lay_lista.addWidget(self.vista, 1)
        self._pila = QStackedWidget()
        self._pila.addWidget(self.vacio)
        self._pila.addWidget(pagina_lista)
        pozo = tarjeta("pozo")
        interno = QVBoxLayout(pozo)
        interno.setContentsMargins(10, 10, 10, 8)
        interno.setSpacing(6)
        interno.addWidget(self._cabecera)
        interno.addWidget(herramientas)
        interno.addWidget(self._pila, 1)
        self._cabecera.setVisible(False)
        herramientas.setVisible(False)

        # === Las reglas ===
        panel = PanelOpciones("Reglas del nombre", "ajustes", m.brillante)
        self.e_base = campo("", "Vacío = Original", al_cambiar=lambda _=None: self._reglas("entry"))
        self.i_ignorar = Interruptor(False, "#c0392b", al_cambiar=lambda _=False: self._reglas("ignore"))
        self.e_prefijo = campo(al_cambiar=lambda _=None: self._vista_previa())
        self.e_sufijo = campo(al_cambiar=lambda _=None: self._vista_previa())
        for e in (self.e_base, self.e_prefijo, self.e_sufijo):
            self._blindar(e)
        self.c_meta = combo(servicio.INFO_EXTRA, al_cambiar=lambda _=None: self._vista_previa())
        self.s_meta_pos = Segmentado([servicio.AL_INICIO, servicio.AL_FINAL], servicio.AL_FINAL, expandir=True, compacto=True,
                                     al_cambiar=lambda _=None: self._vista_previa())
        self.i_seq = Interruptor(True, m.relleno, al_cambiar=lambda _=False: self._reglas())
        self.lbl_aviso_seq = etiqueta("", 11, color=NARANJA)
        self.s_seq_pos = Segmentado([servicio.AL_INICIO, servicio.AL_FINAL], servicio.AL_FINAL, expandir=True, compacto=True,
                                    al_cambiar=lambda _=None: self._vista_previa())
        self.c_seq_tipo = combo(servicio.TIPOS_SECUENCIA, al_cambiar=lambda _=None: self._vista_previa())
        self.i_espacio = Interruptor(True, m.relleno, al_cambiar=lambda _=False: self._vista_previa())
        self.c_estilo = combo(servicio.ESTILOS, al_cambiar=lambda _=None: self._vista_previa())

        b = m.brillante
        panel.agregar(
            grupo("Nombre", "rename", b, rotulado("Texto base", self.e_base),
                  fila(etiqueta("Ignorar nombre original", 12), None, self.i_ignorar),
                  fila(rotulado("Prefijo", self.e_prefijo), rotulado("Sufijo", self.e_sufijo))),
            separador(),
            grupo("Información extra", "tag", b, self.c_meta, self.s_meta_pos),
            separador(),
            grupo("Numeración", "hash", b, self.lbl_aviso_seq, self.s_seq_pos, self.c_seq_tipo,
                  fila(etiqueta("Usar espacio separador", 12), None, self.i_espacio), extra=self.i_seq),
            separador(),
            grupo("Estilo de texto", "texto", b, self.c_estilo))
        cuerpo.addLayout(dos_columnas(pozo, panel), 1)

        self.b_deshacer = boton("Deshacer último", "normal", "deshacer", alto=44, al_pulsar=self.deshacer)
        self.panel = PanelAccion("RENOMBRAR AHORA", self.iniciar, extra=(self.b_deshacer,))
        self.panel.estado("Esperando...")
        self._raiz.addWidget(self.panel.widget)
        self.panel.btn_iniciar.setEnabled(False)
        self._actualizar_deshacer()
        self._reglas()

    # --- campos ------------------------------------------------------------------------
    def _blindar(self, e):
        """Quita al vuelo los caracteres prohibidos, sin alertas y sin que salte el cursor."""
        def _limpiar_texto(texto):
            limpio = servicio.limpiar(texto)
            if limpio != texto:
                pos = e.cursorPosition() - (len(texto) - len(limpio))
                e.blockSignals(True)
                e.setText(limpio)
                e.setCursorPosition(max(0, pos))
                e.blockSignals(False)
        e.textChanged.connect(_limpiar_texto)

    def _opciones(self):
        return servicio.OpcionesNombre(
            base=self.e_base.text(), prefijo=self.e_prefijo.text(), sufijo=self.e_sufijo.text(),
            ignorar_original=self.i_ignorar.isChecked(), espacio=self.i_espacio.isChecked(),
            meta=self.c_meta.currentText(), meta_pos=self.s_meta_pos.valor(), secuencia=self.i_seq.isChecked(),
            seq_pos=self.s_seq_pos.valor(), seq_tipo=self.c_seq_tipo.currentText(), estilo=self.c_estilo.currentText())

    def _reglas(self, origen=None):
        """
        Reglas de oro:
        1. Ignorar nombre ON -> fuerza numeración ON y bloquea el interruptor.
        2. Texto base con contenido -> fuerza numeración ON y bloquea el interruptor.
        3. Numeración OFF -> espacio bloqueado.
        """
        if self._ajustando:
            return
        self._ajustando = True
        hay_base = bool(self.e_base.text().strip())
        # El texto base sobrescribe todo: 'Ignorar nombre' se apaga
        if origen == "entry" and hay_base and self.i_ignorar.isChecked():
            self.i_ignorar.setChecked(False)
        ignorar = self.i_ignorar.isChecked()
        if ignorar or hay_base:
            self.i_seq.setChecked(True)
            self.i_seq.setEnabled(False)
            self.lbl_aviso_seq.setText("Requerido por 'Ignorar original'" if ignorar else "Requerido por 'Texto base'")
        else:
            self.i_seq.setEnabled(True)
            self.lbl_aviso_seq.setText("")
        self.lbl_aviso_seq.setVisible(bool(self.lbl_aviso_seq.text()))
        seq = self.i_seq.isChecked()
        self.i_espacio.setEnabled(seq)
        self.s_seq_pos.setEnabled(seq)
        self.c_seq_tipo.setEnabled(seq)
        self._ajustando = False
        self._vista_previa()

    # --- lista ----------------------------------------------------------------------------
    def buscar_archivos(self):
        self.botones.buscar()

    def se_puede_quitar(self):
        return not self._ocupado

    def quitar_fila(self, i):
        self.modelo.rehacer(self.modelo.filas[:i] + self.modelo.filas[i + 1:])
        self._vista_previa()

    def recibir_archivos(self, rutas):
        if self._ocupado:       # al terminar se vacía la lista: lo que entrara ahora se perdería
            aviso("Espera a que termine el renombrado para agregar más archivos.", "aviso", self)
            return
        existentes = {f['path'] for f in self.modelo.filas}
        nuevas = [{'path': r, 'new_name': ''} for r in rutas
                  if QFileInfo(r).isFile() and r not in existentes]
        if nuevas:
            self.modelo.rehacer(self.modelo.filas + nuevas)
            self._vista_previa()

    def _vista_previa(self):
        filas = self.modelo.filas
        n = len(filas)
        self.lbl_cuenta.setText(f"{n} archivo{'s' if n != 1 else ''}")
        self._cabecera.setVisible(n > 0)
        self._herramientas.setVisible(n > 0)
        self._pila.setCurrentIndex(1 if n else 0)
        repetidos = servicio.calcular_nombres(filas, self._opciones()) if filas else 0
        self.modelo.refrescar()
        self._aviso_repetidos(repetidos)

    def _aviso_repetidos(self, n):
        """Con nombres repetidos no se deja renombrar (se ven en rojo en la lista)."""
        if n:
            self.panel.btn_iniciar.setEnabled(False)
            self.panel.estado(f"{n} nombres repetidos (en rojo): cámbialos antes de renombrar", ROJO_TEXTO)
            self._hay_aviso = True
            return
        if not self._ocupado:
            self.panel.btn_iniciar.setEnabled(bool(self.modelo.filas))
        if self._hay_aviso:
            self._hay_aviso = False
            self.panel.estado("Esperando...")

    def _elegida(self):
        marcadas = self.vista.selectionModel().selectedIndexes()
        return marcadas[0].row() if marcadas else None

    def _mover(self, paso):
        i = self._elegida()
        if i is None:
            return
        j = i + paso
        filas = self.modelo.filas
        if 0 <= j < len(filas):
            filas[i], filas[j] = filas[j], filas[i]
            self._vista_previa()
            self.vista.setCurrentIndex(self.modelo.index(j))

    def _quitar(self):
        i = self._elegida()
        if i is not None:
            self.quitar_fila(i)

    def _limpiar(self):
        self.modelo.rehacer([])
        for e in (self.e_base, self.e_prefijo, self.e_sufijo):
            e.clear()
        self._vista_previa()

    def _cambiar_direccion(self):
        self._descendente = not self._descendente
        self.b_dir.setText("  Z-A" if self._descendente else "  A-Z")
        self._ordenar()

    def _ordenar(self):
        """Ordena la lista y la selección sigue al archivo."""
        filas = self.modelo.filas
        if not filas:
            return
        i = self._elegida()
        ruta = filas[i]['path'] if i is not None else None
        filas.sort(key=servicio.clave_orden(self.c_orden.currentText()), reverse=self._descendente)
        self._vista_previa()
        if ruta:
            j = next((k for k, f in enumerate(filas) if f['path'] == ruta), None)
            if j is not None:
                self.vista.setCurrentIndex(self.modelo.index(j))

    # --- renombrar --------------------------------------------------------------------------
    def _actualizar_deshacer(self):
        datos = servicio.leer_deshacer()
        if datos and not self._ocupado:
            self.b_deshacer.setEnabled(True)
            self.b_deshacer.setText(f"  Deshacer último ({len(datos['pares'])})")
        else:
            self.b_deshacer.setEnabled(False)
            self.b_deshacer.setText("  Deshacer último")

    def iniciar(self):
        filas = self.modelo.filas
        if not filas or self._ocupado:
            return
        if any(f.get('dup') for f in filas):
            advertir(self.window(), "Nombres repetidos",
                     "Hay archivos que quedarían con el mismo nombre (en rojo).\nCámbialos antes de renombrar.")
            return
        plan = [(f['path'], os.path.join(os.path.dirname(f['path']), f['new_name'])) for f in filas]
        self._correr(lambda prog: servicio.renombrar(plan, prog), "renombrar", "Renombrado de archivos", "Procesando...")

    def deshacer(self):
        if self._ocupado:
            return
        datos = servicio.leer_deshacer()
        if not datos:
            informar(self.window(), "Deshacer", "No hay ningún renombrado para deshacer.")
            self._actualizar_deshacer()
            return
        pares = datos["pares"]
        ejemplo = ""
        if pares:
            a0, o0 = pares[0]
            ejemplo = f"\nPor ejemplo:\n   {os.path.basename(a0)}\n   →   {os.path.basename(o0)}\n"
        # A prueba de clics accidentales: lo seguro queda como botón principal
        if not preguntar(self.window(), "Deshacer último renombrado",
                         f"¿Seguro que quieres deshacer el último renombrado?\n\n"
                         f"Se les devolverá su nombre original a {len(pares)} archivo(s), "
                         f"renombrados el {datos.get('fecha', '?')}.\n{ejemplo}\n"
                         "Los que ya no existan o se hayan movido de carpeta se omitirán.\n\n"
                         "Esta acción no se puede deshacer a su vez.", si="Deshacer", no="No", no_por_defecto=True):
            return
        self._correr(lambda prog: servicio.deshacer(datos, prog), "deshacer", "Deshacer renombrado", "Deshaciendo...")

    espera_al_cerrar = 60       # se le deja terminar: un renombrado cortado deja nombres temporales

    def hilos_en_curso(self):
        return [self._hilo] if self._ocupado and self._hilo is not None else []

    def _correr(self, fn, accion, titulo, texto):
        self._ocupado = True
        for b in (self.botones, self.botones_vacio):
            b.setEnabled(False)
        self.panel.trabajando(True)
        self.b_deshacer.setEnabled(False)
        self.panel.estado(texto, self.m.brillante)
        aid = actividad.iniciar("renombrar", titulo)

        def _prog(f):
            en_ui(self.panel.progreso, f)
            en_ui(actividad.actualizar, aid, f)

        def _hilo():
            hechos, errores = [], []
            try:
                hechos, errores = fn(_prog)
            except Exception as e:
                errores.append(("(renombrador)", str(e)))
            en_ui(self._fin, hechos, errores, accion, aid)
        self._hilo = en_hilo(_hilo, nombre="dmt_renombrar")

    def _fin(self, hechos, errores, accion, aid):
        self._ocupado = False
        for b in (self.botones, self.botones_vacio):
            b.setEnabled(True)
        self.panel.trabajando(False)
        verbo = "renombrados" if accion == "renombrar" else "con su nombre original"
        texto = f"{len(hechos)} {verbo}"
        if errores:
            self.panel.estado(f"{texto} | {len(errores)} con error", ROJO_TEXTO)
        else:
            self.panel.estado(texto, MARCA)
        self._hay_aviso = False
        self.modelo.rehacer([])
        self._vista_previa()
        self.panel.progreso(0)
        self._actualizar_deshacer()
        carpeta = os.path.dirname(hechos[0][1]) if hechos else None
        actividad.terminar(aid, "error" if errores else "ok", texto, carpeta=carpeta)
        if errores:
            reporte = [f"✅ {len(hechos)} archivo(s) {verbo} correctamente."]
            reporte += [f"{os.path.basename(s)}: ❌ {motivo}" for s, motivo in errores]
            mostrar_resumen(self.window(), reporte, "Renombrador")

    def trabajos_en_curso(self):
        return ["Renombrador"] if self._ocupado else []


