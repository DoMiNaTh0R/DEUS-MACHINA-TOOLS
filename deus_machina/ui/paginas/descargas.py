# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""YouTube Downloader: la cola de descargas de YouTube, Spotify, TikTok, X y más."""
import os

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QStackedWidget, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout

from deus_machina.nucleo import config
from deus_machina.nucleo.carga import precargar, yt_dlp
from deus_machina.servicios.descargas import preferencias
from deus_machina.servicios.descargas.actualizar_ytdlp import ActualizadorYtdlp
from deus_machina.servicios.descargas.cola import CARPETA_DEFECTO
from deus_machina.servicios.descargas.spotify import es_url_spotify, normalizar_enlace
from deus_machina.servicios.descargas.tarea import (CON_ERROR, EN_CURSO, OMITIDA, PAUSADA, TERMINADA, AvisosTarea, ConfigDescarga,
                                                    GestorDescargas)
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos import config_descargas
from deus_machina.ui.dialogos.listas import elegir_opciones
from deus_machina.ui.dialogos.varios_enlaces import pedir_enlaces
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible
from deus_machina.ui.tema.motor import t as tokens_actuales
from deus_machina.ui.tema.tokens import AMARILLO, GRIS_ICONO, MARCA, ROJO_TEXTO
from deus_machina.ui.widgets.agregar import EstadoVacio
from deus_machina.ui.widgets.avisos import aviso, preguntar
from deus_machina.ui.widgets.barra_destino import abrir_en_explorador
from deus_machina.ui.widgets.base import (VistaLista, alto_fijo, ancho_fijo, barra, boton, boton_primario, campo, casilla, color_etiqueta,
                                          combo, en_widget, etiqueta, fijar_barra, fijar_icono, fila, fuente, tarjeta)
from deus_machina.ui.widgets.campo_enlace import CampoEnlace
from deus_machina.ui.widgets.plegable import CampoTiempo
from deus_machina.ui.widgets.panel_accion import ALTO_PANEL
from deus_machina.ui.widgets.segmentado import Segmentado

CALIDADES = {"Video": ("Max 4K", "Max 2K", "Max 1080p", "Max 720p", "Max 480p"),
             "Audio": ("Original", "Optimizado", "Estándar", "Ligero (Solo Voz)")}
CONTENEDORES = {"Video": ("MP4", "MKV"), "Audio": ("MP3", "M4A", "OPUS", "WAV")}
ALTO_FILA = 68
NARANJA_BARRA = "#F39C12"


class _Modelo(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.filas = []
        self._indice = {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.filas)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        return self.filas[index.row()] if index.isValid() and role == Qt.ItemDataRole.UserRole else None

    def _reindexar(self):
        self._indice = {f["id"]: i for i, f in enumerate(self.filas)}

    def fila(self, tarea_id):
        i = self._indice.get(tarea_id)
        return None if i is None else self.filas[i]

    def agregar(self, fila):
        ini = len(self.filas)
        self.beginInsertRows(QModelIndex(), ini, ini)
        self.filas.append(fila)
        self._reindexar()
        self.endInsertRows()

    def quitar(self, tarea_id):
        i = self._indice.get(tarea_id)
        if i is None:
            return
        self.beginRemoveRows(QModelIndex(), i, i)
        self.filas.pop(i)
        self._reindexar()
        self.endRemoveRows()

    def actualizar(self, tarea_id, **campos):
        i = self._indice.get(tarea_id)
        if i is None:
            return
        self.filas[i].update(campos)
        idx = self.index(i)
        self.dataChanged.emit(idx, idx)


class _Delegado(QStyledItemDelegate):
    """Cada descarga es una fila dibujada: una lista larga no crea widgets, y es lo que más se repinta."""

    def __init__(self, pagina):
        super().__init__()
        self.pagina = pagina

    def sizeHint(self, _o, _i):
        return QSize(100, px(ALTO_FILA))

    def _zonas(self, rect, d):
        """(clave, rectángulo, icono o texto, color, activa, ayuda). Las decisiones van en lugar de pausa y cancelar."""
        lado = px(30)
        y = rect.top() + (px(ALTO_FILA) - lado) // 2
        if d.get("decision"):
            return [("si", QRect(rect.right() - px(108), y, px(44), lado), "Sí", MARCA, True, "Sí, reemplazar"),
                    ("no", QRect(rect.right() - px(58), y, px(44), lado), "No", ROJO_TEXTO, True, "No, dejar el que ya está")]
        pausada = d.get("pausada")
        return [("pausa", QRect(rect.right() - px(84), y, lado, lado), "play" if pausada else "pausa",
                 MARCA if pausada else NARANJA_BARRA, d.get("pausable", True), "Reanudar" if pausada else "Pausar"),
                ("cancelar", QRect(rect.right() - px(46), y, lado, lado), "x", ROJO_TEXTO, True, "Cancelar y quitar")]

    def paint(self, p, opt, idx):
        tk = tokens_actuales()
        d = idx.data(Qt.ItemDataRole.UserRole)
        m = self.pagina.m
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        p.setPen(QColor(tk.borde2 if hover else tk.borde))
        p.setBrush(QColor(tk.sup2 if hover else tk.sup1))
        p.drawRoundedRect(QRectF(opt.rect).adjusted(0.5, px(3) + 0.5, -0.5, -px(3) - 0.5), px(10), px(10))

        # Cuadrito según lo que baja
        lado = px(36)
        cuadro = QRectF(opt.rect.left() + px(12), opt.rect.top() + (opt.rect.height() - lado) / 2, lado, lado)
        ruta = QPainterPath()
        ruta.addRoundedRect(cuadro, px(8), px(8))
        c = QColor(m.relleno)
        c.setAlphaF(0.30)
        p.fillPath(ruta, c)
        ico = px(18)
        p.drawPixmap(int(cuadro.left() + (lado - ico) / 2), int(cuadro.top() + (lado - ico) / 2), pix(d["icono"], m.brillante, 18))

        zonas = self._zonas(opt.rect, d)
        izq = opt.rect.left() + px(60)
        der = zonas[0][1].left() - px(12)
        ancho = der - izq
        f1, f2, f3 = fuente(13, 600), fuente(11, 600), fuente(11)

        # Estado a la derecha (hasta la mitad de la fila) y título con lo que quede
        estado = d.get("estado") or ""
        fm_estado = QFontMetrics(f2)
        ancho_estado = min(fm_estado.horizontalAdvance(estado) + px(4), ancho // 2)
        p.setFont(f2)
        p.setPen(QColor(legible(d.get("color")) or tk.txt2))
        p.drawText(QRect(der - ancho_estado, opt.rect.top() + px(12), ancho_estado, px(20)),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   fm_estado.elidedText(estado, Qt.TextElideMode.ElideRight, ancho_estado))
        p.setFont(f1)
        p.setPen(QColor(tk.txt))
        ancho_titulo = ancho - ancho_estado - px(10)
        p.drawText(QRect(izq, opt.rect.top() + px(12), ancho_titulo, px(20)), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetrics(f1).elidedText(d["titulo"], Qt.TextElideMode.ElideRight, ancho_titulo))

        # Abajo: la barra o la pregunta
        if d.get("decision"):
            p.setFont(f3)
            p.setPen(QColor(legible(AMARILLO)))
            p.drawText(QRect(izq, opt.rect.top() + px(36), ancho, px(18)), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f3).elidedText(d["decision"], Qt.TextElideMode.ElideRight, ancho))
        else:
            pista = QRectF(izq, opt.rect.top() + px(42), ancho, px(6))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(tk.sup3))
            p.drawRoundedRect(pista, pista.height() / 2, pista.height() / 2)
            fraccion = max(0.0, min(1.0, d.get("fraccion") or 0))
            if fraccion > 0:
                lleno = QRectF(pista)
                lleno.setWidth(max(pista.height(), ancho * fraccion))
                p.setBrush(QColor(legible(NARANJA_BARRA if d.get("naranja") else m.brillante)))
                p.drawRoundedRect(lleno, pista.height() / 2, pista.height() / 2)

        for _clave, r, marca, color, activa, _ayuda in zonas:
            p.setPen(QColor(tk.borde2 if activa else tk.borde))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), px(7), px(7))
            if d.get("decision"):
                p.setFont(f2)
                p.setPen(QColor(legible(color)))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, marca)
            else:
                lado = px(16)
                p.drawPixmap(r.left() + (r.width() - lado) // 2, r.top() + (r.height() - lado) // 2,
                             pix(marca, color if activa else tk.borde2, 16))
        p.restore()

    def editorEvent(self, ev, _model, opt, idx):
        if ev.type() != QEvent.Type.MouseButtonRelease or ev.button() != Qt.MouseButton.LeftButton:
            return False
        d = idx.data(Qt.ItemDataRole.UserRole)
        pos = ev.position().toPoint()
        for clave, r, _m, _c, activa, _a in self._zonas(opt.rect, d):
            if activa and r.contains(pos):
                self.pagina.accion_fila(clave, d["id"])
                return True
        return False

    def helpEvent(self, ev, vista, opt, idx):
        d = idx.data(Qt.ItemDataRole.UserRole)
        if d is None:
            return False
        texto = next((z[5] for z in self._zonas(opt.rect, d) if z[1].contains(ev.pos())), d["titulo"])
        QToolTip.showText(ev.globalPos(), texto, vista)
        return True


class Pagina(PaginaBase):
    clave = "descargas"

    def __init__(self, ventana):
        super().__init__(ventana)
        self._carpeta = CARPETA_DEFECTO
        self._ultimo_contenedor = {"Video": "MP4", "Audio": "MP3"}
        self._revisado = False
        self.actualizador = ActualizadorYtdlp(al_estado=lambda t, c=None: en_ui(self._version, t, c),
                                              al_ocupado=lambda si: en_ui(self._actualizando, si),
                                              al_disponible=lambda si: en_ui(self._hay_nueva, si))
        self.gestor = GestorDescargas(preguntar=self._preguntar, elegir_opciones=self._elegir_opciones,
                                      actualizador=self.actualizador)
        pref = preferencias.leer()

        self.b_actualizar = boton("Actualizar yt-dlp", "ghost", "refrescar", GRIS_ICONO, alto=32, al_pulsar=self.actualizar_ytdlp)
        self.b_config = boton("Configuración", "normal", "ajustes", GRIS_ICONO, alto=32, al_pulsar=self.abrir_configuracion)
        self.lbl_version = etiqueta("Verificando versión...", 11, rol="secundario", color=lambda: "#ffffff" if tokens_actuales().claro else None,
                                    recortar=Qt.TextElideMode.ElideRight)
        cuerpo = self.armar(subtitulo="YouTube, X/Twitter, Instagram, Facebook, TikTok, Twitch y Spotify",
                            extras=(self.lbl_version, self.b_actualizar, self.b_config))

        # --- controles ---
        controles = tarjeta()
        c = QVBoxLayout(controles)
        c.setContentsMargins(16, 12, 16, 12)
        c.setSpacing(8)
        self.enlace = CampoEnlace("Pega el link aquí (YouTube, FB, IG, etc)...", alto=38)
        self.enlace.enviar.connect(self.agregar)
        self.b_agregar = boton_primario("+ AGREGAR", alto=38, al_pulsar=self.agregar)
        self.b_varios = boton("Varios enlaces", "normal", "lista", GRIS_ICONO, alto=38, al_pulsar=self.agregar_varios,
                              ayuda="Pega muchos enlaces de una vez: todos entran a la cola con la configuración de abajo")
        self._fila_enlace = fila(self.enlace, self.b_varios, self.b_agregar)
        c.addLayout(self._fila_enlace)
        self.modo = Segmentado(list(CALIDADES), "Video", al_cambiar=self._cambio_modo)
        self.c_calidad = combo(CALIDADES["Video"], ancho=170)
        self.contenedor = Segmentado(CONTENEDORES["Video"], "MP4", al_cambiar=self._cambio_contenedor)
        self.chk_meta = casilla("Incluir Metadatos", pref.metadatos,
                                al_cambiar=lambda v: config.guardar(yt_metadatos=bool(v)))
        # Solo un tramo: para un caso puntual. Se elige para el siguiente enlace y se apaga sola al agregarlo.
        self.chk_tramo = casilla("Solo un tramo", False, al_cambiar=self._cambio_tramo)
        self.chk_tramo.setToolTip("Baja solo un trozo del video (por ejemplo de 1:20 a 3:45), sin descargarlo entero.\n"
                                  "Vale para el siguiente enlace que agregues y después se apaga sola.")
        self.tramo = CampoTiempo()
        for e in (self.tramo.desde, self.tramo.hasta):
            ancho_fijo(e, 92)
        self.caja_tramo = en_widget(fila(self.tramo.layout,
                                         etiqueta("· minutos:segundos, como 1:20. Vacío = desde el principio o hasta el final.",
                                                  11, rol="terciario"), None, self.tramo.error, espacio=8))
        self.caja_tramo.setVisible(False)
        # "Incluir Metadatos" va fijo a la derecha: el contenedor cambia de ancho entre Video y Audio y no debe empujarlo
        c.addLayout(fila(self.modo, self.c_calidad, self.contenedor, None, self.chk_meta))
        self._fila_enlace.insertWidget(1, self.chk_tramo)      # va con el enlace: es para el que se pegue ahí
        c.addWidget(self.caja_tramo)
        self.e_carpeta = campo(self._carpeta, alto=30, solo_lectura=True)
        c.addLayout(fila(etiqueta("Guardar en", 12, rol="secundario"), self.e_carpeta,
                         boton("Cambiar", "normal", "carpeta", GRIS_ICONO, alto=30, al_pulsar=self.cambiar_carpeta),
                         boton("Abrir", "normal", "externo", GRIS_ICONO, alto=30, al_pulsar=self.abrir_carpeta),
                         boton("Predeterminada", "ghost", alto=30, al_pulsar=self.carpeta_defecto)))
        cuerpo.addWidget(controles)

        # --- la cola ---
        self.modelo = _Modelo()
        self.vista = VistaLista(self.modelo, _Delegado(self))
        vacio = EstadoVacio(self.m.icono, self.m.relleno, self.m.brillante, "Tu cola de descargas está vacía",
                            "Pega un enlace arriba y pulsa + AGREGAR. Se bajan hasta 3 a la vez; las demás esperan su turno.")
        self.pila = QStackedWidget()
        self.pila.addWidget(vacio)
        self.pila.addWidget(self.vista)
        pozo = tarjeta("pozo")
        interno = QVBoxLayout(pozo)
        interno.setContentsMargins(10, 8, 10, 8)
        interno.addWidget(self.pila)
        cuerpo.addWidget(pozo, 1)

        # --- abajo: el avance de toda la cola ---
        pie = tarjeta("accion")
        alto_fijo(pie, ALTO_PANEL)
        h = QHBoxLayout(pie)
        h.setContentsMargins(28, 12, 28, 12)
        h.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.lbl_resumen = etiqueta("Cola vacía", 12, rol="secundario", recortar=Qt.TextElideMode.ElideRight)
        self.barra_global = barra(0, 7)
        col.addWidget(self.lbl_resumen)
        col.addWidget(self.barra_global)
        h.addLayout(col, 1)
        h.addWidget(boton("Limpiar terminadas", "ghost", "borrador", GRIS_ICONO, alto=44, al_pulsar=self.limpiar_terminadas))
        # El botón grande de siempre: agrega lo que está pegado arriba; con algo en curso, cancela
        self.b_pie_agregar = boton_primario("+ AGREGAR", alto=44, al_pulsar=self._agregar_del_pie)
        self.b_pie_cancelar = boton("CANCELAR TODO", "corte", "stop", "#ffffff", alto=44, al_pulsar=self.cancelar_todo)
        for b in (self.b_pie_agregar, self.b_pie_cancelar):
            ancho_fijo(b, 190)
            h.addWidget(b)
        self.b_pie_cancelar.hide()
        self._raiz.addWidget(pie)

    # --- lo que la ventana le pide a cada página ---------------------------------
    def al_entrar(self):
        """Solo la primera vez: la versión de yt-dlp (carga la librería) y su consulta a PyPI van en un hilo."""
        if not self._revisado:
            self._revisado = True
            precargar(yt_dlp)
            en_hilo(self.actualizador.verificar, nombre="dmt_ytdlp_version")

    def trabajos_en_curso(self):
        activos = []
        n = self.gestor.activas()
        if n:
            activos.append(f"{n} descarga{'s' if n != 1 else ''} en YouTube Downloader")
        if self.actualizador.ocupado:
            activos.append("Actualización de yt-dlp")
        return activos

    def detener_todo(self):
        self.gestor.detener_todo()

    # --- opciones ------------------------------------------------------------------------
    def _cambio_modo(self, modo):
        self.c_calidad.clear()
        self.c_calidad.addItems(list(CALIDADES[modo]))
        # La calidad vuelve siempre a la más alta; el contenedor se recuerda por modo
        self.contenedor.fijar_opciones(CONTENEDORES[modo], self._ultimo_contenedor[modo])

    def _cambio_contenedor(self, valor):
        self._ultimo_contenedor[self.modo.valor()] = valor

    def cambiar_carpeta(self):
        d = QFileDialog.getExistingDirectory(self.window(), "Elegir carpeta de destino", self._carpeta)
        if d:
            self._fijar_carpeta(os.path.normpath(d))

    def carpeta_defecto(self):
        self._fijar_carpeta(CARPETA_DEFECTO)

    def _fijar_carpeta(self, ruta):
        self._carpeta = ruta
        self.e_carpeta.setText(ruta)

    def abrir_carpeta(self):
        os.makedirs(self._carpeta, exist_ok=True)
        abrir_en_explorador(self._carpeta, self.window())

    def abrir_configuracion(self):
        config_descargas.abrir(self.window())

    def actualizar_ytdlp(self):
        en_hilo(self.actualizador.actualizar, True, nombre="dmt_ytdlp_actualizar")

    def _version(self, texto, color=None):
        self.lbl_version.setText(texto)
        color_etiqueta(self.lbl_version, lambda: "#ffffff" if tokens_actuales().claro else color)     # en claro va sobre el color de la banda

    def _hay_nueva(self, si):
        """El botón se pone verde mientras haya una versión que instalar; si no, queda como los demás."""
        b = self.b_actualizar
        b.setProperty("tipo", "novedad" if si else "ghost")
        fijar_icono(b, "refrescar", "#ffffff" if si else GRIS_ICONO, 16)
        b.style().unpolish(b)
        b.style().polish(b)

    def _actualizando(self, si):
        self.b_actualizar.setEnabled(not si)
        self.b_actualizar.setText("  Actualizando..." if si else "  Actualizar yt-dlp")

    # --- la cola -------------------------------------------------------------------------
    def agregar(self):
        texto = self.enlace.texto()
        if not texto:
            return
        url = normalizar_enlace(texto)
        if not url:
            aviso("Eso no parece un enlace: pega la dirección completa (https://…).", "aviso", self)
            return
        tramo = (None, None)
        if self.chk_tramo.isChecked():
            try:
                tramo = self.tramo.valores()
            except ValueError as e:
                aviso(str(e), "aviso", self)
                return
            if tramo == (None, None):
                aviso("Escribe desde dónde o hasta dónde quieres el tramo (por ejemplo 1:20), o desmarca «Solo un tramo».",
                      "aviso", self)
                return
            if es_url_spotify(url):
                aviso("De Spotify no se puede bajar un tramo: se descarga la canción completa.", "aviso", self)
                tramo = (None, None)
        if es_url_spotify(url) and not config_descargas.aviso_spotify(self.window()):
            return
        self.enlace.limpiar()
        self._encolar(url, preferencias.leer(), tramo)
        if self.chk_tramo.isChecked():      # era para este enlace: el siguiente vuelve a bajarse entero
            self.chk_tramo.setChecked(False)
            self.tramo.limpiar()

    def _agregar_del_pie(self):
        if not self.enlace.texto():
            aviso("Primero pega un enlace arriba.", "aviso", self)
            self.enlace.setFocus()
            return
        self.agregar()

    def _boton_del_pie(self, trabajando):
        """AGREGAR sin nada en curso; CANCELAR TODO mientras se baja algo."""
        if trabajando == self.b_pie_agregar.isHidden():
            return
        self.b_pie_agregar.setVisible(not trabajando)
        self.b_pie_cancelar.setVisible(trabajando)
        if trabajando:                  # queda justo donde se acaba de pulsar: un doble clic no debe cancelar lo recién agregado
            self.b_pie_cancelar.setEnabled(False)
            QTimer.singleShot(800, self.b_pie_cancelar, lambda: self.b_pie_cancelar.setEnabled(True))

    def _cambio_tramo(self, marcada):
        self.caja_tramo.setVisible(marcada)
        if marcada:
            self.tramo.desde.setFocus()

    def agregar_varios(self):
        """Ventana para pegar muchos enlaces: todos entran a la cola con la configuración elegida."""
        urls = pedir_enlaces(self.window(), titulo="Descargar varios enlaces",
                             detalle=f"Pega un enlace por línea. Todos se bajan como {self.modo.valor()} · "
                                     f"{self.c_calidad.currentText()} · {self.contenedor.valor()} en la carpeta elegida; "
                                     "van hasta 3 a la vez y los demás esperan su turno.",
                             texto_aceptar="AGREGAR", color=self.m.relleno)
        if not urls:
            return
        # El aviso de Spotify sale una sola vez para toda la lista
        if any(es_url_spotify(u) for u in urls) and not config_descargas.aviso_spotify(self.window()):
            urls = [u for u in urls if not es_url_spotify(u)]
            if not urls:
                return
        p = preferencias.leer()
        for url in urls:
            self._encolar(url, p)
        aviso(f"{len(urls)} enlace{'s' if len(urls) != 1 else ''} en la cola.", "ok", self)

    def _encolar(self, url, p, tramo=(None, None)):
        modo = self.modo.valor()
        cfg = ConfigDescarga(url=url, modo=modo, calidad=self.c_calidad.currentText(), contenedor=self.contenedor.valor(),
                             carpeta=self._carpeta, metadatos=self.chk_meta.isChecked(), codec=p.codec, subs=p.subs_cfg(),
                             letras=p.letras, pistas=p.pistas, desde=tramo[0], hasta=tramo[1],
                             sponsorblock=p.sponsorblock, capitulos=p.capitulos)
        t = self.gestor.crear(cfg)
        t.av = self._avisos(t.id)
        aid = actividad.iniciar(self.clave, url[:70], "Descarga", cancelar=lambda i=t.id: self.accion_fila("cancelar", i))
        self.modelo.agregar({"id": t.id, "titulo": f"Iniciando: {url[:60]}", "estado": "En cola", "color": "gray", "fraccion": 0.0,
                             "naranja": False, "pausable": True, "pausada": False, "decision": None, "aid": aid,
                             "icono": "film" if modo == "Video" and not t.es_spotify else "music", "carpeta": cfg.carpeta})
        self.pila.setCurrentIndex(1)
        self.vista.scrollToBottom()
        self._refrescar_resumen()
        t.arrancar()

    def _avisos(self, tarea_id):
        def _poner(**campos):
            en_ui(self._actualizar_fila, tarea_id, **campos)
        return AvisosTarea(titulo=lambda x: _poner(titulo=x),
                           estado_=lambda x, c=None: _poner(estado=x, color=c),
                           progreso_=lambda f: _poner(fraccion=f),
                           convirtiendo=lambda si: _poner(naranja=si),
                           pausable=lambda si: _poner(pausable=si),
                           decision=lambda msg: _poner(decision=msg),
                           cambio=lambda: en_ui(self._al_cambio, tarea_id))

    def _actualizar_fila(self, tarea_id, **campos):
        self.modelo.actualizar(tarea_id, **campos)
        if "fraccion" in campos:
            fila_ = self.modelo.fila(tarea_id)
            if fila_:
                actividad.actualizar(fila_["aid"], fraccion=campos["fraccion"])
            self._refrescar_resumen()

    def _al_cambio(self, tarea_id):
        """La tarea cambió de estado general: Actividad y el resumen de abajo."""
        t = self.gestor.tareas.get(tarea_id)
        fila_ = self.modelo.fila(tarea_id)
        if t is not None and fila_ is not None:
            self.modelo.actualizar(tarea_id, pausada=t.status == PAUSADA)
            final = {TERMINADA: "ok", OMITIDA: "ok", CON_ERROR: "error"}.get(t.status)
            if final and fila_["aid"] is not None:
                actividad.terminar(fila_["aid"], final, fila_.get("estado"), carpeta=fila_["carpeta"])
                fila_["aid"] = None
        self._refrescar_resumen()

    def _refrescar_resumen(self):
        filas = self.modelo.filas
        if filas:
            fijar_barra(self.barra_global, sum(f.get("fraccion") or 0 for f in filas) / len(filas))
        else:
            fijar_barra(self.barra_global, 0)
        cuenta = {}
        for t in self.gestor.tareas.values():
            cuenta[t.status] = cuenta.get(t.status, 0) + 1
        partes = []
        for status, nombre in ((EN_CURSO, "en curso"), (PAUSADA, "en pausa"), (TERMINADA, "terminadas"),
                               (OMITIDA, "omitidas"), (CON_ERROR, "con error")):
            if cuenta.get(status):
                partes.append(f"{cuenta[status]} {nombre}")
        self.lbl_resumen.setText(" · ".join(partes) or "Cola vacía")
        self._boton_del_pie(bool(cuenta.get(EN_CURSO) or cuenta.get(PAUSADA)))
        self.pila.setCurrentIndex(1 if filas else 0)

    def accion_fila(self, clave, tarea_id):
        if clave == "pausa":
            self.gestor.pausar_o_reanudar(tarea_id)
        elif clave == "cancelar":
            fila_ = self.modelo.fila(tarea_id)
            self.gestor.cancelar(tarea_id)
            if fila_ and fila_["aid"] is not None:
                actividad.terminar(fila_["aid"], "cancelado")
            self.modelo.quitar(tarea_id)
            self._refrescar_resumen()
        elif clave in ("si", "no"):
            t = self.gestor.tareas.get(tarea_id)
            if t is not None:
                t.responder("yes" if clave == "si" else "no")

    def limpiar_terminadas(self):
        for i in self.gestor.quitar_terminadas():
            self.modelo.quitar(i)
        self._refrescar_resumen()

    def cancelar_todo(self):
        for i in list(self.gestor.tareas):
            self.accion_fila("cancelar", i)

    # --- desde los hilos de las descargas ------------------------------------------------
    def _preguntar(self, titulo, texto):
        return en_ui_espera(preguntar, self.window(), titulo, texto, tipo="info")

    def _elegir_opciones(self, *args):
        return en_ui_espera(elegir_opciones, self.window(), *args)
