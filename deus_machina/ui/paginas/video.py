# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Convertidor de Videos: convertir formato, reducir tamaño y extraer audio, con sus opciones avanzadas."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QStackedWidget, QWidget
from shiboken6 import isValid

from deus_machina.nucleo.archivos import VALID_VIDEO_EXT
from deus_machina.nucleo.ffmpeg import VID_RES_OPCIONES, ffmpeg_capacidades, vid_info
from deus_machina.nucleo.gpu import analizar_gpu
from deus_machina.servicios import video as servicio
from deus_machina.ui.paginas.base import PaginaLote, dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA
from deus_machina.ui.widgets.avisos import aviso, informar, preguntar
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.base import (boton, casilla, color_etiqueta, combo, en_widget, etiqueta, fila, icono, rotulado,
                                          separador)
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.plegable import CampoTiempo, Plegable, subtitulo
from deus_machina.ui.widgets.segmentado import Interruptor, Segmentado

PESTANAS = {"Convertir formato": "convert", "Reducir tamaño": "compress", "Extraer audio": "extract"}
HERRAMIENTAS = [(p, VALID_VIDEO_EXT) for p in PESTANAS]      # para elegirla al soltar archivos desde otra pantalla
TEXTO_INICIAR = {"convert": "INICIAR CONVERSIÓN", "compress": "INICIAR COMPRESIÓN", "extract": "EXTRAER AUDIO"}
TITULO_VACIO = {"convert": "Agrega los videos que quieres convertir", "compress": "Agrega los videos que quieres reducir",
                "extract": "Agrega los videos para extraer su audio"}
SUBCARPETA = {"convert": "VIDEO_CONV", "compress": "VIDEO_REDUCIDO", "extract": "VIDEO_AUDIO"}
SUBS_MISMO_NOMBRE = "El que se llama igual que el video"


def detalle_video(ruta):
    """'1920×1080 · H264 · 12:34' para la fila del archivo."""
    info = vid_info(ruta)
    if not info.get("ok"):
        return ""
    partes = []
    if info.get("w") and info.get("h"):
        partes.append(f"{info['w']}×{info['h']}")
    if info.get("vcodec"):
        partes.append(str(info["vcodec"]).upper())
    if (info.get("bits") or 8) >= 10:
        partes.append(f"{info['bits']} bits")
    dur = info.get("dur")
    if dur:
        s = int(dur)
        partes.append(f"{s // 3600}:{(s % 3600) // 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60:02}:{s % 60:02}")
    return " · ".join(partes)


class Avanzadas:
    """
    Las opciones avanzadas de una pestaña, dentro de su bloque plegable: recortar y, donde hay imagen, girar,
    voltear, cuadros por segundo, subtítulos de un archivo aparte y unir. Tal como vienen no cambian nada.
    """

    def __init__(self, color, sub, al_unir=None):
        self.sub = sub
        self._al_unir = al_unir
        self._subs_archivo = ""
        con_imagen = sub != "extract"
        self.tramo = CampoTiempo(self._contar)
        piezas = [subtitulo("Recortar", "solo un tramo"), *self.tramo.piezas()]
        self.exacto = self.girar = self.voltear = self.fps = self.subs = self.unir = self.recodificar_todo = None
        self.bloque_unir = []
        self.caja_anim = None
        if sub == "convert":
            self.exacto = casilla("Corte exacto (recodifica)", False, al_cambiar=self._contar)
            self.exacto.setToolTip("Sin marcar, si el video no cambia de códec se corta sin recodificar: al instante y sin "
                                   "pérdida, pero empieza en el cuadro clave anterior (puede ser un par de segundos antes).\n"
                                   "Marcada, corta en el cuadro exacto y recodifica el video.")
            piezas.append(self.exacto)
        if con_imagen:
            self.girar = combo(servicio.GIROS, al_cambiar=self._contar)
            self.voltear = combo(servicio.VOLTEOS, al_cambiar=self._contar)
            self.fps = combo(servicio.FPS_OPCIONES, al_cambiar=self._contar)
            self.fps.setToolTip("Solo baja los cuadros por segundo: si el video ya tiene menos, no se cambian.")
            piezas += [4, subtitulo("Imagen"), rotulado("Girar", self.girar), rotulado("Voltear", self.voltear),
                       rotulado("Cuadros por segundo", self.fps)]

            self.subs = combo(servicio.SUBS_MODOS, al_cambiar=self._cambio_subs)
            self.lbl_subs = etiqueta(SUBS_MISMO_NOMBRE, 11, rol="secundario", recortar=Qt.TextElideMode.ElideMiddle)
            self.b_subs = boton("Elegir…", "ghost", alto=28, al_pulsar=self._elegir_subs,
                                ayuda="Usar un archivo de subtítulos concreto para todos los videos de la lista")
            self.b_subs_x = boton("", "ghost", "x", GRIS_ICONO, 28, 28, al_pulsar=self._quitar_subs,
                                  ayuda="Volver a usar el que se llama igual que el video")
            self.b_subs_x.setVisible(False)
            self.caja_subs = en_widget(fila(self.lbl_subs, self.b_subs, self.b_subs_x, espacio=6))
            self.caja_subs.setVisible(False)
            self.nota_subs = etiqueta("", 11, rol="terciario", envolver=True)
            self.nota_subs.setVisible(False)
            piezas += [4, subtitulo("Subtítulos de un archivo", ".srt · .vtt · .ass"), self.subs, self.caja_subs, self.nota_subs]

            # Unir va a la vista, arriba del panel (bloque_unir); en las avanzadas queda solo "recodificar todo"
            self.unir = casilla("Unir todos en un solo video", False, al_cambiar=self._cambio_unir)
            self.nota_unir = etiqueta("En el orden de la lista. Con resolución «Original», el video unido queda del tamaño "
                                      "del más grande y con los cuadros por segundo del más fluido; los demás se igualan "
                                      "(con franjas si su forma es otra). Los que ya están así se pegan sin recodificar. "
                                      "El recorte y los subtítulos no se aplican al unir.", 11, rol="terciario", envolver=True)
            self.nota_unir.setVisible(False)
            self.bloque_unir = [self.unir, self.nota_unir]
            self.recodificar_todo = casilla("Al unir, recodificar todos los videos", False, al_cambiar=self._contar)
            self.recodificar_todo.setToolTip("Más lento: todos los videos pasan por el codificador, aunque ya tengan el "
                                             "formato de salida.\nEl video unido queda con una sola configuración interna, "
                                             "la que mejor se reproduce en cualquier equipo.")
            self.recodificar_todo.setEnabled(False)
            piezas += [4, subtitulo("Unir"), self.recodificar_todo]
        if sub == "convert":
            self.anim_fps = combo(servicio.ANIM_FPS, "12", ancho=74)
            self.anim_ancho = combo(servicio.ANIM_ANCHOS, "480 px", ancho=104)
            self.caja_anim = en_widget(fila(etiqueta("Cuadros/s", 12, rol="secundario"), self.anim_fps, None,
                                            etiqueta("Ancho", 12, rol="secundario"), self.anim_ancho, espacio=6))
            self.nota_anim = etiqueta("Sin sonido. Recorta un tramo corto: un GIF de varios minutos pesa cientos de MB.",
                                      11, rol="terciario", envolver=True)
            self.titulo_anim = en_widget(subtitulo("Animación", "GIF / WebP"))
            for w in (self.titulo_anim, self.caja_anim, self.nota_anim):
                w.setVisible(False)
            piezas += [self.titulo_anim, self.caja_anim, self.nota_anim]
        self.plegable = Plegable("Opciones avanzadas", color, *piezas)
        self._contar()

    # --- lo que cambia al tocar algo ---
    def _contar(self, *_):
        n = int(self.tramo.activo())
        if self.exacto is not None:
            n += int(self.exacto.isChecked() and self.tramo.activo())
        for c in (self.girar, self.voltear, self.fps, self.subs):
            if c is not None:
                n += int(c.currentIndex() != 0)
        if self.recodificar_todo is not None:
            n += int(self.recodificar_todo.isChecked() and self.unir.isChecked())
        self.plegable.fijar_activas(n)

    def _cambio_subs(self, *_):
        activo = self.subs.currentIndex() != 0
        self.caja_subs.setVisible(activo)
        self.nota_subs.setVisible(activo)
        self.nota_subs.setText("Quedan como una pista que se enciende en el reproductor. AVI y WMV no las guardan."
                               if self.subs.currentText() == servicio.SUBS_MODOS[1] else
                               "Quedan dibujados en la imagen para siempre: el video se recodifica.")
        self._contar()

    def _elegir_subs(self):
        ruta, _ = QFileDialog.getOpenFileName(self.plegable.window(), "Elegir subtítulos", "",
                                              "Subtítulos (*.srt *.vtt *.ass *.ssa);;Todos los archivos (*.*)")
        if ruta:
            self._subs_archivo = os.path.normpath(ruta)
            self.lbl_subs.setText(os.path.basename(ruta))
            self.b_subs_x.setVisible(True)

    def _quitar_subs(self):
        self._subs_archivo = ""
        self.lbl_subs.setText(SUBS_MISMO_NOMBRE)
        self.b_subs_x.setVisible(False)

    def _cambio_unir(self, marcada):
        self.nota_unir.setVisible(marcada)
        self.recodificar_todo.setEnabled(marcada)
        self.tramo.habilitar(not marcada)
        self.subs.setEnabled(not marcada)
        if self.exacto is not None:
            self.exacto.setEnabled(not marcada)
        self._contar()
        if self._al_unir:
            self._al_unir(marcada)

    def mostrar_animacion(self, si):
        """Con GIF o WebP animado aparecen sus opciones, y el bloque se abre para que se vean."""
        if self.caja_anim is None:
            return
        for w in (self.titulo_anim, self.caja_anim, self.nota_anim):
            w.setVisible(si)
        if si:
            self.plegable.abrir()

    # --- lo que la página necesita ---
    def quiere_unir(self):
        return self.unir is not None and self.unir.isChecked()

    def aplicar(self, op):
        """Pone en las opciones del trabajo lo elegido aquí. ValueError si el tramo está mal escrito."""
        if not self.quiere_unir():
            op.desde, op.hasta = self.tramo.valores()
        if self.exacto is not None:
            op.corte_exacto = self.exacto.isChecked()
        if self.girar is not None:
            op.girar, op.voltear, op.fps = self.girar.currentText(), self.voltear.currentText(), self.fps.currentText()
            op.subs_modo, op.subs_archivo = self.subs.currentText(), self._subs_archivo
        if self.caja_anim is not None:
            op.anim_fps, op.anim_ancho = self.anim_fps.currentText(), self.anim_ancho.currentText()
        if self.recodificar_todo is not None:
            op.unir_recodificar_todo = self.recodificar_todo.isChecked()
        return op

    def bloquear(self, bloquear):
        self.plegable.cuerpo.setEnabled(not bloquear)
        if self.unir is not None:
            self.unir.setEnabled(not bloquear)


class Pagina(PaginaLote):
    clave = "video"
    modo_lote = "video"
    extensiones = frozenset(VALID_VIDEO_EXT)

    def __init__(self, ventana):
        super().__init__(ventana)
        self.tabs = Segmentado(list(PESTANAS), alto=36, al_cambiar=self._cambio_pestana)
        cuerpo = self.esqueleto(TEXTO_INICIAR["convert"], self.iniciar, extras_cabecera=(self.tabs,))
        self.pila = QStackedWidget()
        self._listas, self._destinos, self._avanzadas = {}, {}, {}
        self._switches_gpu, self._lbls_gpu = [], []
        self._gpu_medida = False
        self.pila.addWidget(self._pestana("convert", self._opciones_convertir()))
        self.pila.addWidget(self._pestana("compress", self._opciones_reducir()))
        self.pila.addWidget(self._pestana("extract", self._opciones_extraer()))
        cuerpo.addWidget(self.pila, 1)

    @property
    def submodo(self):
        return PESTANAS[self.tabs.valor()]

    # --- armado -----------------------------------------------------------------------
    def _pestana(self, sub, opciones):
        m = self.m
        lista = ListaArchivos(m.icono, m.relleno, m.brillante, detalle_fn=detalle_video,
                              sufijo_vacio="Ningún archivo válido seleccionado", extensiones=VALID_VIDEO_EXT, nombre_filtro="Videos",
                              titulo_vacio=TITULO_VACIO[sub], reordenable=(sub != "extract"),
                              detalle_vacio="Suéltalos en cualquier parte de la ventana o elígelos aquí · MP4, MKV, MOV, AVI, WEBM y más",
                              no_es="un video admitido")
        lista.mostrar_orden(False)      # el orden solo importa al unir
        avanzadas = Avanzadas(m.brillante, sub, al_unir=lambda si, s=sub: self._cambio_unir(s, si))
        panel = PanelOpciones("Salida", "ajustes", m.brillante)
        # Unir, a la vista y arriba de todo (antes estaba escondido en las avanzadas)
        arriba = [*avanzadas.bloque_unir, separador()] if avanzadas.bloque_unir else []
        panel.agregar(*arriba, *opciones, avanzadas.plegable)
        destino = BarraDestino(SUBCARPETA[sub], lista.rutas)
        panel.al_pie(destino)
        self._listas[sub], self._destinos[sub], self._avanzadas[sub] = lista, destino, avanzadas
        w = QWidget()
        w.setLayout(dos_columnas(lista, panel))
        return w

    def _bloque_gpu(self):
        sw = Interruptor(False, self.m.relleno)
        sw.setEnabled(False)
        lbl = etiqueta("Detectando tarjeta gráfica…", 11, rol="secundario", envolver=True)
        self._switches_gpu.append(sw)
        self._lbls_gpu.append(lbl)
        return [fila(icono("tarjeta_grafica", self.m.brillante, 16), etiqueta("Aceleración GPU", 13, 600), None, sw, espacio=7), lbl]

    def _opciones_convertir(self):
        self.c_formato = combo(servicio.FORMATOS_VIDEO, al_cambiar=self._cambio_formato)
        self.c_res = combo(VID_RES_OPCIONES)
        self.btn_redetectar = boton("Re-detectar GPU", "ghost", "refrescar", GRIS_ICONO, alto=28, al_pulsar=self.redetectar_gpu)
        return [rotulado("Formato", self.c_formato), rotulado("Resolución", self.c_res),
                separador(), *self._bloque_gpu(), self.btn_redetectar]

    def _opciones_reducir(self):
        self.r_codec = combo(servicio.CODECS_COMPRESION)
        self.r_nivel = combo(servicio.NIVELES_COMPRESION, servicio.NIVELES_COMPRESION[2])
        self.r_res = combo(VID_RES_OPCIONES)
        self.r_audio = Interruptor(True, self.m.relleno)
        return [rotulado("Códec", self.r_codec), rotulado("Nivel", self.r_nivel), rotulado("Resolución", self.r_res),
                fila(etiqueta("Mantener audio", 13, 600), None, self.r_audio), separador(), *self._bloque_gpu()]

    def _opciones_extraer(self):
        self.e_formato = combo(servicio.FORMATOS_AUDIO, "mp3")
        return [rotulado("Formato de audio", self.e_formato),
                etiqueta("Si el video trae varias pistas, eliges cuáles: se guarda un archivo por pista.",
                         11, rol="terciario", envolver=True)]

    # --- comportamiento ------------------------------------------------------------------
    def _cambio_pestana(self, valor):
        sub = PESTANAS[valor]
        self.pila.setCurrentIndex(list(PESTANAS.values()).index(sub))
        self._texto_iniciar()

    def _texto_iniciar(self):
        sub = self.submodo
        self.panel.btn_iniciar.setText("UNIR VIDEOS" if self._avanzadas[sub].quiere_unir() else TEXTO_INICIAR[sub])

    def _cambio_formato(self, formato):
        """GIF y WebP animado no usan la resolución (tienen su ancho) ni la tarjeta gráfica."""
        animado = formato in servicio.ANIMADOS
        self.c_res.setEnabled(not animado)
        self._avanzadas["convert"].mostrar_animacion(animado)

    def _cambio_unir(self, sub, marcada):
        self._listas[sub].mostrar_orden(marcada)
        self._texto_iniciar()

    def al_entrar(self):
        if not self._gpu_medida:
            self._gpu_medida = True
            en_hilo(self._medir_gpu, False, nombre="dmt_ffmpeg_caps")

    def _medir_gpu(self, forzar):
        """
        Las capacidades reales de FFmpeg/NVENC se miden la PRIMERA vez que entras al módulo
        (unos segundos, en segundo plano) y quedan guardadas: abrir la app no paga ese costo.
        """
        try:
            activa, texto, color = analizar_gpu(is_video=True, ligero=True)
        except Exception as e:
            activa, texto, color = False, f"Error: {e}", "#c92c2c"
        en_ui(self._poner_gpu, activa, texto, color, None)
        resumen = None
        try:
            caps = ffmpeg_capacidades(forzar=forzar)
            cods = [n for n, e in (("H.264", "h264_nvenc"), ("H.265", "hevc_nvenc"), ("AV1", "av1_nvenc"))
                    if caps["nvenc"].get(e) is not None]
            resumen = ("NVENC " + " / ".join(cods)) if cods else "sin NVENC utilizable"
        except Exception as e:
            print(f"[FFmpeg] No se pudieron medir las capacidades: {e}")
        en_ui(self._poner_gpu, activa, texto, color, resumen)
        return resumen

    def _poner_gpu(self, activa, texto, color, resumen):
        # La medición tarda unos segundos: si mientras tanto cerraron la ventana, ya no hay dónde ponerla
        if not all(isValid(w) for w in (self, *self._switches_gpu, *self._lbls_gpu)):
            return
        # Solo ON si es verde o amarillo; las demás vienen en OFF pero se pueden activar
        por_defecto = activa and color in (MARCA, "#2cc985", "#f1c40f")
        nombre = texto.split(" (")[0].replace("NVIDIA ", "").replace("GEFORCE ", "")
        linea = f"{nombre} · {resumen}" if resumen and activa else texto
        for sw, lbl in zip(self._switches_gpu, self._lbls_gpu):
            if not sw.isEnabled() and resumen is None:
                sw.setChecked(por_defecto)
            sw.setEnabled(activa)
            lbl.setText(linea)
            color_etiqueta(lbl, None if color == "gray" else color)

    def redetectar_gpu(self):
        """Vuelve a medir (si cambiaste de tarjeta, de driver o de FFmpeg se mide solo)."""
        self.btn_redetectar.setEnabled(False)
        self.btn_redetectar.setText("  Midiendo…")
        for lbl in self._lbls_gpu:
            lbl.setText("Midiendo la GPU (unos segundos)…")

        def _trabajo():
            resumen = self._medir_gpu(True)

            def _fin():
                self.btn_redetectar.setEnabled(True)
                self.btn_redetectar.setText("  Re-detectar GPU")
                informar(self.window(), "Detección de GPU",
                         f"Listo. Resultado de la medición:\n\n{resumen or 'error al medir'}\n\n"
                         "Queda guardada para los próximos arranques.")
            en_ui(_fin)
        en_hilo(_trabajo, nombre="dmt_redetectar_gpu")

    def buscar_archivos(self):
        self._listas[self.submodo].buscar()

    def recibir_archivos(self, rutas):
        self._listas[self.submodo].agregar(rutas)

    def bloquear_opciones(self, bloquear):
        self.tabs.setEnabled(not bloquear)
        for a in self._avanzadas.values():
            a.bloquear(bloquear)

    def opciones(self, sub=None):
        """Las opciones del trabajo según lo que hay en pantalla. ValueError si el tramo está mal escrito."""
        sub = sub or self.submodo
        op = servicio.OpcionesVideo(submodo=sub, destino=self._destinos[sub].destino())
        if sub == "convert":
            op.formato = self.c_formato.currentText()
            op.resolucion = self.c_res.currentText()
            op.gpu = self._switches_gpu[0].isChecked()
        elif sub == "compress":
            op.codec = self.r_codec.currentText()
            op.nivel = self.r_nivel.currentText()
            op.resolucion = self.r_res.currentText()
            op.conservar_audio = self.r_audio.isChecked()
            op.gpu = self._switches_gpu[1].isChecked()
        else:
            op.formato_audio = self.e_formato.currentText()
        return self._avanzadas[sub].aplicar(op)

    def iniciar(self):
        sub = self.submodo
        destino, lista = self._destinos[sub], self._listas[sub]
        try:
            op = self.opciones(sub)
        except ValueError as e:
            self._avanzadas[sub].plegable.abrir()
            aviso(str(e), "aviso", self)
            return
        rutas = lista.rutas()
        if self._avanzadas[sub].quiere_unir():
            self._unir(rutas, op, lista, destino)
            return
        self.arrancar_lote(rutas, lambda ruta, ctx: servicio.convertir(ruta, op, ctx),
                           lista=lista, barra_destino=destino, detallar_ok=True)

    def _unir(self, rutas, op, lista, destino):
        """Todos los de la lista en un solo video: para el lote es UN trabajo, el del primer archivo."""
        if len(rutas) < 2:
            aviso("Para unir agrega al menos dos videos.", "aviso", self)
            return
        if op.submodo == "convert" and op.formato in servicio.ANIMADOS:
            aviso("Unir no aplica a GIF ni a WebP animado: elige un formato de video.", "aviso", self)
            return

        op.confirmar_ampliar = lambda texto: en_ui_espera(
            preguntar, self, "Ningún video tiene esa resolución", texto, "Continuar", "Cancelar")

        def _trabajo(_primero, ctx):
            for r in rutas[1:]:
                ctx.estado_archivo(r, "Uniendo…")
            ok, msg = servicio.unir(rutas, op, ctx)
            for r in rutas[1:]:
                ctx.estado_archivo(r, "Unido" if ok else "", "#2cc985" if ok else None, 1 if ok else 0)
            return ok, msg

        def _fin(report, cancelado):
            bien = not cancelado and any("✅" in r for r in report)
            self.panel.estado("Completado" if bien else ("Cancelado" if cancelado else "No se pudo unir"),
                              MARCA if bien else "#e67e22")
            if bien:
                self.panel.contador(f"¡Finalizado! ({len(rutas)} videos unidos)")

        self.arrancar_lote(rutas[:1], _trabajo, lista=lista, barra_destino=destino, detallar_ok=True,
                           titulo="Unir videos", al_terminar=_fin)
