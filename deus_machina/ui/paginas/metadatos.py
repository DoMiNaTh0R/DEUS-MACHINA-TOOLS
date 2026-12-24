# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Metadata Lab: analizar, editar y sanitizar sin recomprimir."""
import os

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QScrollArea,
                               QStackedWidget, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget)

from deus_machina.nucleo import config
from deus_machina.servicios.metadatos.api import (mlab_addable_fields, mlab_analyze, mlab_copia_editable, mlab_read, mlab_sanitize,
                                                  mlab_write)
from deus_machina.servicios.metadatos.audio import _audio_cover, _audio_set_cover
from deus_machina.servicios.metadatos.base import MLAB_VALID_EXT, mlab_caps
from deus_machina.ui.actividad import actividad
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import t
from deus_machina.ui.tema.tokens import AMARILLO, FUENTE_MARCA, GRIS_ICONO, MARCA, NARANJA, ROJO_TEXTO
from deus_machina.ui.widgets.agregar import BotonesAgregar, EstadoVacio
from deus_machina.ui.widgets.avisos import advertir, error, informar, preguntar
from deus_machina.ui.widgets.base import (Ventanita, VistaLista, ancho_fijo, boton, boton_primario, campo, casilla, color_etiqueta, combo,
                                          en_widget, escalar_arbol, etiqueta, fila, fuente, separador, tam_fijo, tarjeta)
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones

ALTO_FILA = 56
ORDENES = ["Orden: Llegada", "Orden: Tipo (Extensión)", "Orden: Estado (Editables)"]
SENSIBLE = "#e59866"
FILTROS = (("Imágenes", "*.jpg *.jpeg *.png *.webp *.tif *.tiff *.heic *.cr2 *.nef *.dng"),
           ("Audio", "*.mp3 *.flac *.wav *.m4a *.aac *.ogg *.opus"),
           ("Video", "*.mp4 *.mov *.mkv *.webm *.avi *.wmv"),
           ("Documentos Office", "*.docx *.xlsx *.xlsm *.pptx *.ppsx"),
           ("Documentos PDF", "*.pdf"))


def _tam_mb(ruta):
    try:
        return round(os.path.getsize(ruta) / (1024 * 1024), 2)
    except OSError:
        return 0


class _Modelo(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.filas = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        return self.filas[index.row()] if index.isValid() and role == Qt.ItemDataRole.UserRole else None

    def rehacer(self, filas):
        self.beginResetModel()
        self.filas = filas
        self.endResetModel()


class _Delegado(QStyledItemDelegate):
    """Cada fila con sus acciones dibujadas: una lista larga no crea widgets por fila."""
    ACCIONES = (("editar", "rename", "Editar", MARCA), ("limpiar", "borrador", "Sanitizar", ROJO_TEXTO),
                ("analizar", "buscar", "Analizar", "#62b0f0"), ("quitar", "x", "Quitar", GRIS_ICONO))

    def __init__(self, pagina):
        super().__init__()
        self.pagina = pagina

    def sizeHint(self, _o, _i):
        return QSize(100, px(ALTO_FILA))

    def _zonas(self, rect, d):
        x = rect.right() - px(12)
        lado = px(30)
        zonas = []
        for clave, nombre, ayuda, color in reversed(self.ACCIONES):
            activa = {"editar": d.get("editable"), "limpiar": d.get("clean")}.get(clave, True)
            x -= px(34)
            zonas.append((clave, QRect(x, rect.top() + (rect.height() - lado) // 2, lado, lado), nombre, color, bool(activa), ayuda))
            x -= px(4)
        return zonas

    def paint(self, p, opt, idx):
        tk = t()
        d = idx.data(Qt.ItemDataRole.UserRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        p.setPen(QColor(tk.borde2 if hover else tk.borde))
        p.setBrush(QColor(tk.sup2 if hover else tk.sup1))
        p.drawRoundedRect(QRectF(opt.rect).adjusted(0.5, px(3) + 0.5, -0.5, -px(3) - 0.5), px(10), px(10))
        zonas = self._zonas(opt.rect, d)
        centro = opt.rect.top() + opt.rect.height() // 2
        ancho = zonas[-1][1].left() - opt.rect.left() - px(28)
        f1, f2 = fuente(13, 600), fuente(11)
        p.setFont(f1)
        p.setPen(QColor(tk.txt))
        p.drawText(QRect(opt.rect.left() + px(14), centro - px(20), ancho, px(20)), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f1).elidedText(os.path.basename(d["path"]), Qt.TextElideMode.ElideMiddle, ancho))
        p.setFont(f2)
        p.setPen(QColor(tk.txt2))
        detalle = d.get("label", "") + ("" if d.get("clean") else " · solo análisis")
        p.drawText(QRect(opt.rect.left() + px(14), centro + px(1), ancho, px(17)), Qt.AlignmentFlag.AlignVCenter, detalle)
        for _clave, r, nombre, color, activa, _ayuda in zonas:
            p.setPen(QColor(tk.borde2 if activa else tk.borde))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), px(7), px(7))
            lado = px(16)
            p.drawPixmap(r.left() + (r.width() - lado) // 2, r.top() + (r.height() - lado) // 2,
                         pix(nombre, color if activa else tk.borde2, 16))
        p.restore()

    def editorEvent(self, ev, model, opt, idx):
        if ev.type() != QEvent.Type.MouseButtonRelease or ev.button() != Qt.MouseButton.LeftButton:
            return False
        d = idx.data(Qt.ItemDataRole.UserRole)
        pos = ev.position().toPoint()
        zonas = self._zonas(opt.rect, d)
        for clave, r, _n, _c, activa, _a in zonas:
            if activa and r.contains(pos):
                self.pagina.accion_fila(clave, d["path"])
                return True
        # Clic en el nombre: lo mismo que su acción principal
        if pos.x() < zonas[-1][1].left():
            self.pagina.accion_fila("editar" if d.get("editable") else "analizar", d["path"])
            return True
        return False

    def helpEvent(self, ev, vista, opt, idx):
        d = idx.data(Qt.ItemDataRole.UserRole)
        if d is None:
            return False
        texto = next((z[5] for z in self._zonas(opt.rect, d) if z[1].contains(ev.pos())), d["path"])
        QToolTip.showText(ev.globalPos(), texto, vista)
        return True


class Pagina(PaginaBase):
    clave = "metadatos"
    extensiones = frozenset(MLAB_VALID_EXT)

    def __init__(self, ventana):
        super().__init__(ventana)
        self._ocupado = False
        self._cola = []
        self._ruta_edicion = None
        self._campos = {}
        self._caratula_pendiente = None     # None=sin cambios, ""=borrar, ruta=poner
        m = self.m
        cuerpo = self.armar(subtitulo="METADATA LAB · Sanitizer & Editor")
        self.c_orden = combo(ORDENES, ancho=170, al_cambiar=lambda _=None: self._refrescar())

        todos = " ".join(sorted("*" + e for e in MLAB_VALID_EXT))
        filtros = ";;".join(f"{n} ({p})" for n, p in (("Todos los soportados", todos), *FILTROS))
        self.b_agregar = BotonesAgregar(m.brillante, MLAB_VALID_EXT, "Agregar archivos", filtros=filtros, alto=30, corto=True)
        self.b_agregar_vacio = BotonesAgregar(m.brillante, MLAB_VALID_EXT, "Agregar archivos", filtros=filtros, alto=38)
        for b in (self.b_agregar, self.b_agregar_vacio):
            b.archivos.connect(self.recibir_archivos)
            b.rechazados.connect(self._rechazados)
        self.b_limpiar = boton("Limpiar", "ghost", "papelera", ROJO_TEXTO, alto=30, al_pulsar=self._limpiar_cola)

        self.pila = QStackedWidget()
        # A) Lista
        vista_lista = tarjeta("pozo")
        vl = QVBoxLayout(vista_lista)
        vl.setContentsMargins(10, 10, 10, 8)
        vl.setSpacing(6)
        self._herramientas = en_widget(fila(self.b_agregar, None, self.c_orden, self.b_limpiar, espacio=6))
        self._herramientas.setVisible(False)
        vl.addWidget(self._herramientas)
        self.modelo = _Modelo()
        self.vista = VistaLista(self.modelo, _Delegado(self))
        self.vacio = EstadoVacio(m.icono, m.relleno, m.brillante, "Agrega los archivos que quieres revisar o limpiar",
                                 "Suéltalos en cualquier parte de la ventana o elígelos aquí · imágenes, audio, video, PDF y Office",
                                 botones=self.b_agregar_vacio)
        self.pila_cola = QStackedWidget()
        self.pila_cola.addWidget(self.vacio)
        self.pila_cola.addWidget(self.vista)
        vl.addWidget(self.pila_cola, 1)
        self.pila.addWidget(vista_lista)
        # B) Editor
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.pila.addWidget(self.area)

        # Panel derecho
        panel = PanelOpciones("Panel de control", "tag", m.brillante, ancho=300)
        self.lbl_info = etiqueta("Esperando archivos...", 12, rol="secundario", envolver=True)
        self.lbl_error = etiqueta("", 11, color=NARANJA, envolver=True)
        self.b_guardar = boton("Guardar cambios", "normal", "check", MARCA, alto=36, al_pulsar=self.guardar)
        self.b_volver = boton("Cancelar / Volver", "ghost", "izquierda", GRIS_ICONO, al_pulsar=self._pintar_lista)
        self.b_guardar.setEnabled(False)
        self.b_volver.setEnabled(False)
        self.b_formatos = boton("Formatos soportados", "ghost", "info", GRIS_ICONO, al_pulsar=lambda: _DialogoFormatos(self.window()).exec())
        # Activada por defecto: el original no se toca. Se recuerda en config.json
        self.chk_copia = casilla("Guardar como copia", bool(config.leer().get("meta_copia", True)),
                                 al_cambiar=lambda v: config.guardar(meta_copia=bool(v)))
        self.chk_copia.setToolTip("Activada: los cambios se guardan en una copia «_editado» y tu archivo original queda intacto.\n"
                                  "Desactivada: se escribe sobre el archivo original (en video siempre se crea una copia).")
        self._leyendo = None
        panel.agregar(self.lbl_info, self.lbl_error, separador(), self.chk_copia, self.b_guardar, self.b_volver)
        panel.al_pie(self.b_formatos)
        cuerpo.addLayout(dos_columnas(self.pila, panel), 1)
        self.panel = PanelAccion("SANITIZAR TODO", self.sanitizar_todo)
        self.panel.btn_iniciar.setEnabled(False)
        self._raiz.addWidget(self.panel.widget)

    # --- cola --------------------------------------------------------------------------
    def buscar_archivos(self):
        self.b_agregar.buscar()

    def _rechazados(self, n):
        self.lbl_error.setText(f"Se ignoraron {n} archivos no soportados.")

    def recibir_archivos(self, rutas):
        """Agrega a la cola existente, sin ventanas de aviso."""
        actuales = {f["path"] for f in self._cola}
        agregados = invalidos = 0
        for r in rutas:
            if not os.path.isfile(r):
                continue
            caps = mlab_caps(r)
            if not caps["kind"]:
                invalidos += 1
                continue
            if r in actuales:
                continue
            actuales.add(r)
            self._cola.append({"path": r, "editable": caps["edit"], "clean": caps["clean"], "label": caps["label"]})
            agregados += 1
        self.lbl_error.setText(f"Se ignoraron {invalidos} archivos no soportados." if invalidos else "")
        if agregados:
            self._refrescar()
        elif not self._cola:
            self.lbl_info.setText("No se cargaron archivos válidos.")

    def _ordenada(self):
        orden = self.c_orden.currentText()
        if "Tipo" in orden:
            return sorted(self._cola, key=lambda f: (os.path.splitext(f["path"])[1].lower(), os.path.basename(f["path"])))
        if "Estado" in orden:
            return sorted(self._cola, key=lambda f: (not f.get("editable"), os.path.basename(f["path"])))
        return list(self._cola)

    def _pintar_lista(self):
        """Vuelve a la lista y la actualiza."""
        self.pila.setCurrentIndex(0)
        self.b_guardar.setEnabled(False)
        self.b_volver.setEnabled(False)
        self._ruta_edicion = None
        self._campos = {}
        self._caratula_pendiente = None
        self._refrescar()

    def _refrescar(self):
        """Actualiza la cola y el panel. Con un archivo en edición, el editor sigue abierto: no se pierde lo escrito."""
        self.modelo.rehacer(self._ordenada())
        n = len(self._cola)
        self._herramientas.setVisible(n > 0)
        self.pila_cola.setCurrentIndex(1 if n else 0)
        if self._ruta_edicion:
            return
        if n == 0:
            self.lbl_info.setText("Esperando archivos...")
            self.panel.btn_iniciar.setEnabled(False)
            self.panel.btn_iniciar.setText("SANITIZAR TODO")
            return
        limpiables = sum(1 for f in self._cola if f.get("clean"))
        self.panel.btn_iniciar.setEnabled(bool(limpiables) and not self._ocupado)
        self.panel.btn_iniciar.setText(f"SANITIZAR {limpiables} ARCHIVOS" if limpiables else "SANITIZAR TODO")
        solo = n - limpiables
        self.lbl_info.setText(f"Lista: {n} archivos." + (f"\n({solo} solo analizables)" if solo else ""))

    def _limpiar_cola(self):
        self._cola = []
        self.lbl_error.setText("")
        self._pintar_lista()

    def _quitar_de_cola(self, ruta):
        self._cola = [f for f in self._cola if f["path"] != ruta]
        self._pintar_lista()

    def accion_fila(self, clave, ruta):
        if clave == "quitar":
            self._quitar_de_cola(ruta)
        elif clave == "analizar":
            self.analizar(ruta)
        elif self._ocupado:
            return
        elif clave == "editar":
            self.editar(ruta)
        elif clave == "limpiar":
            self.sanitizar_uno(ruta)

    def _ocupar(self, si, estado=None, volver=True):
        self._ocupado = si
        for b in (self.b_agregar, self.b_agregar_vacio, self.b_limpiar, self.b_formatos):
            b.setEnabled(not si)
        self.panel.trabajando(si)
        if estado is not None:
            self.panel.estado(estado)
        if si:
            self.b_guardar.setEnabled(False)
            self.b_volver.setEnabled(False)
            return
        self.panel.progreso(0)
        if volver:
            self._pintar_lista()
        else:
            self.b_guardar.setEnabled(True)
            self.b_volver.setEnabled(True)
            self.panel.btn_iniciar.setEnabled(False)

    # --- analizar ------------------------------------------------------------------------
    def analizar(self, ruta):
        if not os.path.isfile(ruta):
            advertir(self.window(), "Analizar", "El archivo ya no existe.")
            return
        self.panel.estado("Analizando…")

        def _trabajo():     # leer un video grande o una unidad lenta no debe congelar la ventana
            try:
                en_ui(self._mostrar_informe, mlab_analyze(ruta), None)
            except Exception as e:
                en_ui(self._mostrar_informe, None, str(e))
        en_hilo(_trabajo, nombre="dmt_meta_analizar")

    def _mostrar_informe(self, rep, fallo):
        if not self._ocupado:
            self.panel.estado("Listo")
        if fallo is not None:
            error(self.window(), "Analizar", f"No se pudo analizar el archivo:\n{fallo}")
            return
        _DialogoInforme(self.window(), rep).exec()

    # --- editor --------------------------------------------------------------------------
    def editar(self, ruta):
        if not os.path.isfile(ruta):
            advertir(self.window(), "Editar", "El archivo ya no existe.")
            self._quitar_de_cola(ruta)
            return
        self._leyendo = ruta
        self.panel.estado("Leyendo metadatos…")

        def _trabajo():     # la lectura va en segundo plano; el editor se arma al volver
            try:
                caps = mlab_caps(ruta)
                res = mlab_read(ruta)
                cover = None
                if caps["kind"] == "audio":
                    try:
                        cover = _audio_cover(ruta)
                    except Exception:
                        cover = None
                anadibles = bool(mlab_addable_fields(ruta))
            except Exception as e:
                caps, res, cover, anadibles = {"copy": False, "kind": None}, {"error": str(e)}, None, False
            en_ui(self._abrir_editor, ruta, caps, res, cover, anadibles)
        en_hilo(_trabajo, nombre="dmt_meta_leer")

    def _abrir_editor(self, ruta, caps, res, cover, anadibles):
        if self._leyendo != ruta or self._ocupado:
            return          # pidieron otro archivo o empezó un trabajo mientras se leía
        self._leyendo = None
        self.panel.estado("Listo")
        self._ruta_edicion = ruta
        self._campos = {}
        self._caratula_pendiente = None
        nombre = os.path.basename(ruta)
        self.lbl_info.setText(f"Editando:\n{nombre[:34]}\n{_tam_mb(ruta)} MB")
        contenedor = QWidget()
        self._lay_editor = QVBoxLayout(contenedor)
        self._lay_editor.setContentsMargins(4, 0, 12, 12)
        self._lay_editor.setSpacing(8)
        self._lay_editor.addWidget(etiqueta(f"Editando: {nombre}", 13, 700, color=MARCA))
        self.b_guardar.setEnabled(True)
        self.b_volver.setEnabled(True)
        self.panel.btn_iniciar.setEnabled(False)
        self._cargar_campos(ruta, caps, res, cover, anadibles)
        self._lay_editor.addStretch(1)
        escalar_arbol(contenedor)
        self.area.setWidget(contenedor)
        self.pila.setCurrentIndex(1)

    def _cargar_campos(self, ruta, caps, res, cover, anadibles):
        """Solo los campos que ya tienen datos, agrupados y marcando los sensibles."""
        campos = res.get("fields", [])
        if res.get("error"):
            self._lay_editor.addWidget(etiqueta(f"No se pudo leer la metadata:\n{res['error']}", 12, rol="secundario", envolver=True))
            self.b_guardar.setEnabled(False)
            return
        if caps["copy"]:
            self._lay_editor.addWidget(_caja("Al guardar se creará una copia «_editado» con stream copy. "
                                             "El video original no se modifica ni se recodifica.", AMARILLO))
        sensibles = [f for f in campos if f["sensitive"]]
        if sensibles:
            self._lay_editor.addWidget(_caja("INFORMACIÓN SENSIBLE: " + " · ".join(f["label"] for f in sensibles), ROJO_TEXTO))
        if not campos:
            self._lay_editor.addWidget(etiqueta("Este archivo no contiene metadatos editables.", 13, color=MARCA))
            self._lay_editor.addWidget(etiqueta("Puedes añadir campos manualmente si lo necesitas.", 11, rol="secundario"))
        grupos = {}
        for f in campos:
            if f["type"] != "readonly":
                grupos.setdefault(f["group"], []).append(f)
        for grupo, lista in grupos.items():
            self._lay_editor.addWidget(etiqueta(grupo.upper(), 11, 700, color=self.m.brillante))
            for f in lista:
                self._fila_campo(f["label"], f["value"], f["key"], f["sensitive"], f["type"])
        solo_lectura = [f for f in campos if f["type"] == "readonly"]
        if solo_lectura:
            self._lay_editor.addWidget(etiqueta("SOLO LECTURA", 11, 700, rol="terciario"))
            for f in solo_lectura:
                fila_w = QWidget()
                fila_w.setLayout(fila(ancho_fijo(etiqueta(f["label"], 12, rol="secundario"), 160),
                                      etiqueta(str(f["value"])[:80], 12, rol="terciario", envolver=True)))
                self._lay_editor.addWidget(fila_w)
        if caps["kind"] == "audio":
            self._seccion_caratula(cover)
        self._lay_editor.addWidget(separador())
        if anadibles:
            b = boton("Añadir campo", "ghost", "mas", self.m.brillante, al_pulsar=lambda r=ruta: self._anadir_campo(r))
            self._btn_anadir = b
            contenedor_b = QWidget()
            contenedor_b.setLayout(fila(b, None))
            self._lay_editor.addWidget(contenedor_b)

    def _fila_campo(self, texto, valor, clave, sensible=False, tipo="text", antes_de=None):
        titulo = etiqueta(("⚠ " if sensible else "") + str(texto), 12, color=SENSIBLE if sensible else None)
        e = campo(str(valor) if valor else "", alto=30)
        piezas = [ancho_fijo(titulo, 160), e]
        if tipo in ("gps", "date"):
            piezas.append(etiqueta("lat, lon" if tipo == "gps" else "fecha", 10, rol="terciario"))
        w = QWidget()
        w.setLayout(fila(*piezas))
        if antes_de is None:
            self._lay_editor.addWidget(w)
        else:
            self._lay_editor.insertWidget(antes_de, w)
        self._campos[clave] = e
        return e

    def _anadir_campo(self, ruta):
        disponibles = [c for c in mlab_addable_fields(ruta) if c[0] not in self._campos]
        if not disponibles:
            informar(self.window(), "Añadir campo", "Ya están todos los campos disponibles.")
            return
        menu = QMenu(self)
        for clave, texto, tipo, _grupo, sensible in disponibles:
            menu.addAction(texto).setData((clave, texto, tipo, sensible))
        elegida = menu.exec(self._btn_anadir.mapToGlobal(self._btn_anadir.rect().bottomLeft()))
        if elegida is not None and elegida.data():
            clave, texto, tipo, sensible = elegida.data()
            # Justo antes del separador final
            pos = self._lay_editor.indexOf(self._btn_anadir.parentWidget()) - 1
            self._fila_campo(texto, "", clave, sensible, tipo, antes_de=pos).setFocus()

    def _seccion_caratula(self, cover):
        """Carátula de audio: ver, cambiar o eliminar. Es metadata, no audio."""
        caja = tarjeta("fila")
        h = QHBoxLayout(caja)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(12)
        lbl = QLabel()
        tam_fijo(lbl, 96, 96)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        def _pintar(datos):
            pm = QPixmap()
            if datos and pm.loadFromData(datos):
                lbl.setPixmap(pm.scaled(px(96), px(96), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                lbl.setPixmap(QPixmap())
                lbl.setText("sin\ncarátula")

        _pintar(cover[1] if cover else None)

        def _cambiar():
            f, _ = QFileDialog.getOpenFileName(self.window(), "Carátula", "", "Imágenes (*.jpg *.jpeg *.png)")
            if not f:
                return
            self._caratula_pendiente = f
            try:
                with open(f, "rb") as fh:
                    _pintar(fh.read())
            except OSError:
                pass

        def _quitar():
            self._caratula_pendiente = ""
            _pintar(None)

        h.addWidget(lbl)
        col = QVBoxLayout()
        col.addWidget(etiqueta("CARÁTULA", 11, 700, color=self.m.brillante))
        col.addWidget(boton("Cambiar", "normal", al_pulsar=_cambiar))
        col.addWidget(boton("Eliminar", "ghost", al_pulsar=_quitar))
        col.addStretch(1)
        h.addLayout(col)
        h.addStretch(1)
        self._lay_editor.addWidget(caja)

    def guardar(self):
        """Guarda los campos editados: en una copia «_editado» (por defecto) o sobre el original. En video, siempre copia."""
        if not self._ruta_edicion or self._ocupado:
            return
        ruta = self._ruta_edicion
        valores = {k: e.text() for k, e in self._campos.items()}
        caratula = self._caratula_pendiente
        if not valores and caratula is None:
            informar(self.window(), "Guardar", "No hay campos que guardar.")
            return
        como_copia = self.chk_copia.isChecked()
        self._ocupar(True, "Guardando metadata...")

        def _trabajo():
            ok, err, out, destino = True, None, ruta, ruta
            try:
                if como_copia:
                    destino = out = mlab_copia_editable(ruta)
                if valores:
                    ok, err, out = mlab_write(destino, valores)
                if ok and caratula is not None:
                    _audio_set_cover(out or destino, caratula or None)
            except Exception as e:
                ok, err = False, str(e)
            if not ok and destino != ruta:      # la copia a medias no se deja
                try:
                    os.remove(destino)
                except OSError:
                    pass
            en_ui(self._guardado, ok, err, out, ruta)
        en_hilo(_trabajo, nombre="dmt_meta_guardar")

    def _guardado(self, ok, err, out, ruta):
        if not ok:
            self._ocupar(False, "Listo", volver=False)
            error(self.window(), "Error guardando", f"{os.path.basename(ruta)}\n\n{err}")
            return
        self._ocupar(False, "Listo")
        if out and out != ruta:
            informar(self.window(), "Guardado", "Se creó una copia con la metadata nueva:\n\n"
                                                f"{os.path.basename(out)}\n\nEl archivo original no se modificó.")
        else:
            informar(self.window(), "Guardado", "Metadatos actualizados correctamente.", "ok")
        self._quitar_de_cola(ruta)

    # --- sanitizar -------------------------------------------------------------------------
    def sanitizar_uno(self, ruta):
        if not os.path.isfile(ruta):
            advertir(self.window(), "Sanitizar", "El archivo ya no existe.")
            self._quitar_de_cola(ruta)
            return
        self._ocupar(True, f"Sanitizando {os.path.basename(ruta)[:30]}...")
        self.panel.ocupado(True)

        def _trabajo():
            res = mlab_sanitize(ruta)
            en_ui(self._sanitizado, ruta, res)
        en_hilo(_trabajo, nombre="dmt_meta_limpiar")

    def _sanitizado(self, ruta, res):
        self.panel.ocupado(False)
        self._ocupar(False, "Listo")
        if not res["ok"]:
            advertir(self.window(), "No se pudo sanitizar", f"{os.path.basename(ruta)}\n\n{res['error']}")
            return
        extra = ""
        if res["residual"]:
            extra = "\n\nQuedó metadata no eliminable:\n" + ", ".join(res["residual"])
        informar(self.window(), "Sanitizado",
                 f"Se creó: {os.path.basename(res['dst'])}\n\nVerificación: {res['verify']}\n"
                 f"Metadata restante: {len(res['residual'])}{extra}", "ok")
        self._quitar_de_cola(ruta)

    def sanitizar_todo(self):
        """Sanitiza toda la cola (omite los formatos de solo análisis)."""
        if self._ocupado:
            return
        rutas = [f["path"] for f in self._cola if f.get("clean") and os.path.isfile(f["path"])]
        omitidos = len(self._cola) - len(rutas)
        if not rutas:
            informar(self.window(), "Sanitizar", "Ninguno de los archivos de la cola se puede sanitizar.")
            return
        msg = f"Se crearán {len(rutas)} copias '_CLEAN' sin metadatos.\nLos originales no se modifican."
        if omitidos:
            msg += f"\n\nSe omitirán {omitidos} archivo(s) de solo análisis."
        if not preguntar(self.window(), "Confirmar Sanitización", msg + "\n\n¿Continuar?", si="Continuar", no="Cancelar"):
            return
        self._ocupar(True, "Iniciando...")
        aid = actividad.iniciar("metadatos", "Sanitización", f"{len(rutas)} archivos")

        def _trabajo():
            resultados = []
            total = len(rutas)
            for i, p in enumerate(rutas):
                corto = os.path.basename(p)
                corto = corto[:27] + "..." if len(corto) > 30 else corto
                en_ui(self.panel.estado, f"Procesando {i + 1}/{total}: {corto}")
                en_ui(self.panel.progreso, i / total)
                en_ui(actividad.actualizar, aid, i / total)
                try:
                    res = mlab_sanitize(p)
                    resultados.append((p, res["ok"], res.get("error"), res.get("residual", []), res.get("dst")))
                except Exception as e:
                    resultados.append((p, False, f"Excepción: {e}", [], None))
            en_ui(self._lote_listo, resultados, aid)
        en_hilo(_trabajo, nombre="dmt_meta_lote")

    def _lote_listo(self, resultados, aid):
        total = len(resultados)
        bien = sum(1 for r in resultados if r[1])
        fallidos = [(os.path.basename(r[0]), r[2]) for r in resultados if not r[1]]
        con_restos = [os.path.basename(r[0]) for r in resultados if r[1] and r[3]]
        procesados = {r[0] for r in resultados if r[1]}
        self._cola = [f for f in self._cola if f["path"] not in procesados]
        carpeta = next((os.path.dirname(r[4]) for r in resultados if r[1] and r[4]), None)
        actividad.terminar(aid, "error" if fallidos else "ok", f"{bien}/{total} limpiados", carpeta=carpeta)
        self._ocupar(False, "Listo")
        if not fallidos:
            msg = f"Se limpiaron los {total} archivos correctamente."
            if con_restos:
                msg += "\n\nCon metadata no eliminable:\n" + ", ".join(con_restos[:5])
            informar(self.window(), "Sanitización Completa", msg, "ok")
        else:
            msg = f"{bien}/{total} archivos limpiados.\n\nErrores ({len(fallidos)}):\n"
            for nombre, err in fallidos[:5]:
                msg += f"- {nombre}: {str(err)[:120]}\n"
            if len(fallidos) > 5:
                msg += "... y más."
            advertir(self.window(), "Proceso con errores", msg)

    def trabajos_en_curso(self):
        return ["Editor de metadatos (guardando o sanitizando)"] if self._ocupado else []


def _caja(texto, color):
    f = tarjeta("fila")
    h = QHBoxLayout(f)
    h.setContentsMargins(12, 8, 12, 8)
    l = etiqueta(texto, 11, envolver=True)
    color_etiqueta(l, color)
    h.addWidget(l)
    return f


class _DialogoInforme(Ventanita):
    def __init__(self, parent, rep):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Informe de metadatos")
        self.resize(px(600), px(640))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.addWidget(etiqueta("METADATA REPORT", 20, 700, fam=FUENTE_MARCA))
        lay.addWidget(etiqueta(rep["name"], 12, rol="secundario", envolver=True))
        area = QScrollArea()
        area.setWidgetResizable(True)
        cuerpo = QWidget()
        v = QVBoxLayout(cuerpo)
        v.setSpacing(6)
        caps = rep["caps"]
        v.addWidget(_caja(f"Tipo: {rep['label']}      Tamaño: {rep['size_mb']} MB\n"
                          f"Campos detectados: {len(rep['fields'])}      Sensibles: {len(rep['sensitive'])}\n"
                          f"Editar: {'sí' if caps['edit'] else 'no'}      Sanitizar: {'sí' if caps['clean'] else 'no'}", None))
        if rep["error"]:
            v.addWidget(_caja(rep["error"], NARANJA))
        if rep["sensitive"]:
            v.addWidget(_caja("INFORMACIÓN SENSIBLE\n" + "\n".join(f"• {f['label']}: {f['value'][:70]}" for f in rep["sensitive"]), ROJO_TEXTO))
        if rep["fields"]:
            grupos = {}
            for f in rep["fields"]:
                grupos.setdefault(f["group"], []).append(f)
            for grupo, campos in grupos.items():
                v.addWidget(etiqueta(grupo.upper(), 11, 700, color="#62b0f0"))
                form = QFormLayout()
                for f in campos:
                    form.addRow(etiqueta(f["label"], 11, rol="secundario"), etiqueta(f["value"][:90], 11, envolver=True))
                v.addLayout(form)
        else:
            v.addWidget(etiqueta("Este archivo no contiene metadatos detectables.", 13, color=MARCA))
        v.addStretch(1)
        area.setWidget(cuerpo)
        lay.addWidget(area, 1)
        pie = QHBoxLayout()
        pie.addStretch(1)
        pie.addWidget(boton_primario("CERRAR", alto=36, al_pulsar=self.accept))
        lay.addLayout(pie)
        escalar_arbol(self)


class _DialogoFormatos(Ventanita):
    TARJETAS = (("IMÁGENES", "#3498db", "JPG · PNG · TIFF", True, True, "Se eliminan los segmentos EXIF/XMP/IPTC sin recomprimir la imagen."),
                ("WEBP", "#5dade2", "WEBP", False, True, "Sanitización por contenedor. Sin edición manual."),
                ("AUDIO", "#27ae60", "MP3 · FLAC · M4A · OGG · OPUS · WAV", True, True, "Incluye carátula (ver, cambiar, eliminar). AAC: solo sanitizar."),
                ("VIDEO", "#8e44ad", "MP4 · M4V · MOV · MKV · WEBM", True, True, "Remux con stream copy. Al editar se crea una copia «_editado»."),
                ("OFFICE", "#e67e22", "DOCX · XLSX · XLSM · PPTX · PPSX", True, True, "Se edita el paquete directamente: no se pierden fórmulas, gráficos ni macros."),
                ("PDF", "#c0392b", "PDF", True, True, "Elimina el diccionario Info y el bloque XMP."),
                ("OTROS VIDEOS", "#7f8c8d", "AVI · WMV · FLV", False, True, "Sanitización sí; sus tags no se escriben de forma fiable."),
                ("SOLO ANALIZAR", "#95a5a6", "CR2 · CR3 · NEF · ARW · DNG · HEIC", False, False, "Lectura sin riesgo. Modificarlos podría inutilizar el archivo."))

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Capacidades Metadata Lab")
        self.resize(px(640), px(720))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.addWidget(etiqueta("Formatos Soportados", 22, 700, fam=FUENTE_MARCA))
        lay.addWidget(etiqueta("Edición y sanitización sin recodificar", 12, rol="secundario"))
        area = QScrollArea()
        area.setWidgetResizable(True)
        cuerpo = QWidget()
        g = QGridLayout(cuerpo)
        g.setSpacing(10)
        for i, (titulo, color, formatos, editar, limpiar, nota) in enumerate(self.TARJETAS):
            c = QFrame()
            c.setProperty("clase", "tarjeta")
            v = QVBoxLayout(c)
            v.setContentsMargins(12, 10, 12, 10)
            v.setSpacing(4)
            v.addWidget(etiqueta(titulo, 12, 700, color=color))
            v.addWidget(etiqueta(formatos, 11, 600, envolver=True))
            v.addWidget(separador())
            v.addLayout(fila(etiqueta("Editar campos", 11, rol="secundario"), None,
                             etiqueta("SÍ" if editar else "NO", 11, 700, color=MARCA if editar else ROJO_TEXTO)))
            v.addLayout(fila(etiqueta("Sanitizar", 11, rol="secundario"), None,
                             etiqueta("SÍ" if limpiar else "NO", 11, 700, color=MARCA if limpiar else ROJO_TEXTO)))
            v.addWidget(etiqueta(nota, 10, rol="terciario", envolver=True))
            v.addStretch(1)
            g.addWidget(c, i // 2, i % 2)
        area.setWidget(cuerpo)
        lay.addWidget(area, 1)
        lay.addWidget(etiqueta("Sanitizar crea siempre una copia «_CLEAN» y verifica el resultado antes de darlo por bueno. "
                               "El archivo original nunca se modifica.", 11, rol="secundario", envolver=True))
        pie = QHBoxLayout()
        pie.addStretch(1)
        pie.addWidget(boton_primario("ENTENDIDO", alto=36, al_pulsar=self.accept))
        lay.addLayout(pie)
        escalar_arbol(self)
