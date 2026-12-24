# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Configuración de descargas (se guarda sola) y el aviso de Spotify."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from deus_machina.nucleo import config
from deus_machina.servicios.descargas import preferencias
from deus_machina.servicios.descargas.avanzadas import SPONSORBLOCK
from deus_machina.servicios.descargas.formatos import YT_PISTAS_AUDIO
from deus_machina.servicios.descargas.subtitulos import YT_SUBS_IDIOMAS
from deus_machina.servicios.descargas.ytdlp import YT_CODECS
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import MODULOS
from deus_machina.ui.widgets.base import (Ventanita, ajustar_alto, boton, boton_primario, casilla, combo, escalar_arbol, etiqueta,
                                          etiqueta_marca, fila, poner_acento, tarjeta)
from deus_machina.ui.widgets.plegable import Plegable, subtitulo
from deus_machina.ui.widgets.segmentado import Interruptor, Segmentado

VERDE_SPOTIFY = "#1DB954"


def _clave(diccionario, valor, defecto):
    return next((k for k, v in diccionario.items() if v == valor), defecto)


class PanelConfigDescargas(QWidget):
    """Lo mismo en la ventana de Descargas y en Ajustes: todo se guarda al momento."""

    def __init__(self):
        super().__init__()
        p = preferencias.leer()
        rojo = MODULOS["descargas"].relleno
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        def _seccion(titulo, control, nota=None):
            t = tarjeta()
            v = QVBoxLayout(t)
            v.setContentsMargins(14, 10, 14, 10)
            v.setSpacing(5)
            v.addWidget(etiqueta(titulo, 13, 600))
            if isinstance(control, QWidget):
                v.addWidget(control)
            else:
                v.addLayout(control)
            if nota:
                v.addWidget(etiqueta(nota, 11, rol="secundario", envolver=True))
            lay.addWidget(t)

        self.codec = Segmentado(list(YT_CODECS.values()), YT_CODECS.get(p.codec), al_cambiar=self._guardar)
        _seccion("Códec de video preferido", fila(self.codec, None),
                 "VP9.2, AV1 y VP9 van primero cuando el video los tiene (mejor calidad por el mismo peso); esto decide "
                 "entre H.264 y H.265: H.264 se reproduce en cualquier equipo y H.265 pesa menos. Nunca baja la resolución elegida.")
        self.pistas = Segmentado(list(YT_PISTAS_AUDIO.values()), YT_PISTAS_AUDIO.get(p.pistas), al_cambiar=self._guardar)
        _seccion("Pista de audio (videos doblados)", fila(self.pistas, None),
                 "Muchos videos de YouTube traen el audio doblado a otros idiomas. Si el elegido no está, queda el original. "
                 "Ambas = español + inglés; Preguntarme = al descargar se abre una ventana con las pistas del video. "
                 "En modo Audio se guarda una sola.")
        self.subs = Segmentado(list(YT_SUBS_IDIOMAS.values()), YT_SUBS_IDIOMAS.get(p.subs), al_cambiar=self._guardar)
        _seccion("Subtítulos dentro del video (modo Video)", fila(self.subs, None),
                 "Solo los que subió el autor (nunca los automáticos); quedan como pista que se activa en el reproductor. "
                 "Preguntarme = al descargar se abre una ventana con los idiomas del video. Si el video no tiene, se descarga "
                 "igual, sin subtítulos.")
        self.letras = Interruptor(p.letras, rojo, al_cambiar=self._guardar)
        _seccion("Letra de la canción (YouTube Music, modo Video)",
                 fila(etiqueta("Incluir la letra", 12), None, self.letras),
                 "Solo enlaces de music.youtube.com (Spotify no) y en modo Video: la letra va como pista «Letra» (si tiene "
                 "tiempos) y en la etiqueta de letra del video. La busca en LRCLIB, YouTube Music y otros; si no aparece, se "
                 "descarga igual, sin letra.")
        self.spotify = Interruptor(p.avisar_spotify, VERDE_SPOTIFY, al_cambiar=self._guardar)
        _seccion("Spotify", fila(etiqueta("Avisar al descargar de Spotify", 12), None, self.spotify))

        # --- Opciones avanzadas: apagadas de fábrica, en un bloque que se abre ---
        self.sponsorblock = combo(list(SPONSORBLOCK.values()), SPONSORBLOCK.get(p.sponsorblock), al_cambiar=self._guardar)
        self.capitulos = Interruptor(p.capitulos, rojo, al_cambiar=self._guardar)
        self.avanzadas = Plegable(
            "Opciones avanzadas", MODULOS["descargas"].brillante,
            subtitulo("SponsorBlock (beta)", "solo YouTube"), self.sponsorblock,
            etiqueta("Una base de datos hecha por usuarios marca en qué segundo están los patrocinios, las intros y los "
                     "«suscríbete» de cada video. Se pueden quitar del archivo o solo dejarlos marcados como capítulos. "
                     "En canales grandes suele estar todo marcado; si nadie ha marcado el video, no se quita nada. Al "
                     "quitar, los cortes caen en el cuadro clave más cercano (puede variar un segundo). Es lo único que "
                     "consulta un servicio aparte (sponsor.ajay.app), y solo mientras está encendido.",
                     11, rol="secundario", envolver=True),
            6, subtitulo("Capítulos"), fila(etiqueta("Guardar los capítulos dentro del archivo", 12), None, self.capitulos),
            etiqueta("Si el video tiene capítulos, quedan en el archivo para saltar entre ellos en el reproductor. "
                     "No cambia la imagen ni el sonido.", 11, rol="secundario", envolver=True),
            6, subtitulo("Solo un tramo"),
            etiqueta("Bajar solo un trozo de un video (de 1:20 a 3:45) se elige en cada descarga: marca «Solo un tramo» "
                     "junto al enlace, en YouTube Downloader. Se apaga sola después de agregar.", 11, rol="secundario", envolver=True))
        self._contar_avanzadas(p)
        lay.addWidget(self.avanzadas)
        self.lbl_resumen = etiqueta(p.resumen(), 11, rol="secundario", envolver=True)
        lay.addWidget(self.lbl_resumen)

    def _contar_avanzadas(self, p):
        self.avanzadas.fijar_activas(int(p.sponsorblock != "no") + int(p.capitulos))

    def recargar(self):
        """Lo guardado: pudo cambiar desde otra ventana mientras esta estaba oculta."""
        p = preferencias.leer()
        self.codec.fijar(YT_CODECS.get(p.codec))
        self.pistas.fijar(YT_PISTAS_AUDIO.get(p.pistas))
        self.subs.fijar(YT_SUBS_IDIOMAS.get(p.subs))
        self.letras.fijar(p.letras)
        self.spotify.fijar(p.avisar_spotify)
        self.sponsorblock.blockSignals(True)
        self.sponsorblock.setCurrentText(SPONSORBLOCK.get(p.sponsorblock, SPONSORBLOCK["no"]))
        self.sponsorblock.blockSignals(False)
        self.capitulos.fijar(p.capitulos)
        self._contar_avanzadas(p)
        self.lbl_resumen.setText(p.resumen())

    def preferencias(self):
        p = preferencias.leer()
        p.codec = _clave(YT_CODECS, self.codec.valor(), "h264")
        p.pistas = _clave(YT_PISTAS_AUDIO, self.pistas.valor(), "original")
        p.subs = _clave(YT_SUBS_IDIOMAS, self.subs.valor(), "no")
        p.letras = self.letras.isChecked()
        p.avisar_spotify = self.spotify.isChecked()
        p.sponsorblock = _clave(SPONSORBLOCK, self.sponsorblock.currentText(), "no")
        p.capitulos = self.capitulos.isChecked()
        return p

    def _guardar(self, *_):
        p = self.preferencias()
        preferencias.guardar(p)
        self._contar_avanzadas(p)
        self.lbl_resumen.setText(p.resumen())


def abrir(parent):
    d = Ventanita(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    d.setWindowTitle("Configuración de descargas")
    d.setFixedWidth(px(600))
    rojo = MODULOS["descargas"]
    poner_acento(d, rojo.relleno, rojo.brillante)
    lay = QVBoxLayout(d)
    lay.setContentsMargins(20, 16, 20, 14)
    lay.setSpacing(6)
    lay.addWidget(etiqueta_marca("Configuración de descargas", 17, color=MODULOS["descargas"].brillante))
    lay.addWidget(etiqueta("Se guarda sola y se aplica a las descargas que agregues desde ahora.", 12, rol="secundario"))
    lay.addSpacing(4)
    # En un área con desplazamiento: con las avanzadas abiertas, en una pantalla baja la ventana no cabría entera
    panel = PanelConfigDescargas()
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(panel)
    lay.addWidget(area, 1)
    pie = QHBoxLayout()
    pie.addStretch(1)
    pie.addWidget(boton("Cerrar", "normal", alto=34, ancho=110, al_pulsar=d.accept))
    lay.addLayout(pie)
    escalar_arbol(d)

    def _ajustar(*_):
        """El alto justo para lo que hay (abiertas o cerradas las avanzadas), sin pasarse de la pantalla."""
        ancho_panel = d.width() - px(40) - area.verticalScrollBar().sizeHint().width()
        contenido = panel.layout().totalHeightForWidth(ancho_panel) if panel.layout().hasHeightForWidth() else panel.sizeHint().height()
        pantalla = d.screen().availableGeometry().height() if d.screen() else 900
        d.setFixedHeight(min(contenido + px(150), int(pantalla * 0.92)))

    panel.avanzadas.cambio.connect(lambda *_: QTimer.singleShot(0, _ajustar))
    _ajustar()
    d.exec()


def aviso_spotify(parent):
    """Spotify es lento y no conviene para playlists. True = continuar."""
    if not preferencias.leer().avisar_spotify:
        return True
    d = Ventanita(parent)
    d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)       # exec() lo borra al volver: nada se lee después
    d.setWindowTitle("Descarga desde Spotify")
    lay = QVBoxLayout(d)
    lay.setContentsMargins(22, 16, 22, 14)
    lay.setSpacing(8)
    lay.addWidget(etiqueta_marca("Descarga desde Spotify", 17, color=VERDE_SPOTIFY))
    lay.addWidget(etiqueta("Spotify no deja descargar su audio: cada canción se busca en YouTube y se descarga desde ahí, "
                           "por eso el proceso es MÁS LENTO que una descarga normal.\n\n"
                           "No se recomienda para playlists o álbumes grandes: las canciones se buscan y descargan una por una.",
                           13, envolver=True))
    no_mostrar = casilla("No volver a mostrar este aviso")
    lay.addWidget(no_mostrar)
    lay.addWidget(etiqueta("Se puede volver a activar en Descargas → Configuración.", 11, rol="terciario"))
    lay.addSpacing(6)
    resultado = []

    def _cerrar(seguir):
        resultado.append((seguir, no_mostrar.isChecked()))     # la casilla se lee aquí, con el diálogo todavía vivo
        d.accept()

    pie = QHBoxLayout()
    pie.addStretch(1)
    pie.addWidget(boton("Cancelar", "normal", alto=36, al_pulsar=lambda: _cerrar(False)))
    continuar = boton_primario("Continuar", alto=36, al_pulsar=lambda: _cerrar(True))
    continuar.setStyleSheet(f"QPushButton {{ background: {VERDE_SPOTIFY}; color: #000000; border-radius: {px(9)}px; padding: 0 22px; }}")
    pie.addWidget(continuar)
    lay.addLayout(pie)
    d.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    ajustar_alto(d, 480)
    escalar_arbol(d)
    d.exec()
    seguir, ocultar = resultado[0] if resultado else (False, False)
    if ocultar:
        config.guardar(ocultar_aviso_spotify=True)
    return bool(seguir)
