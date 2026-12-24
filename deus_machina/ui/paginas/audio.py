# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Convertidor de Audio: formato y calidad, y la edición (recortar, silencios, partir, unir, normalizar)."""
from deus_machina.nucleo.archivos import VALID_AUDIO_EXT
from deus_machina.servicios import audio as servicio
from deus_machina.ui.paginas.base import PaginaLote, dos_columnas
from deus_machina.ui.tema.tokens import MARCA, NARANJA
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.base import ancho_fijo, campo, casilla, color_etiqueta, combo, en_widget, etiqueta, fila, rotulado
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.plegable import CampoTiempo, Plegable, subtitulo
from deus_machina.ui.widgets.segmentado import Interruptor

PAUSAS = ["1 s", "1.5 s", "2 s", "3 s", "5 s"]


class Pagina(PaginaLote):
    clave = "audio"
    modo_lote = "audio"
    extensiones = frozenset(VALID_AUDIO_EXT)

    def __init__(self, ventana):
        super().__init__(ventana)
        cuerpo = self.esqueleto("CONVERTIR AUDIOS", self.iniciar)
        m = self.m
        self.lista = ListaArchivos(m.icono, m.relleno, m.brillante, sufijo_vacio="Ningún audio seleccionado",
                                   extensiones=VALID_AUDIO_EXT, nombre_filtro="Audios soportados", reordenable=True,
                                   titulo_vacio="Agrega los audios que quieres convertir",
                                   detalle_vacio="Suéltalos en cualquier parte de la ventana o elígelos aquí · MP3, WAV, M4A, FLAC, OGG…",
                                   no_es="un audio admitido")
        self.lista.mostrar_orden(False)     # el orden solo importa al unir

        panel = PanelOpciones("Salida", "ajustes", m.brillante)
        self.formato = combo(servicio.FORMATOS, "mp3", al_cambiar=self._actualizar_aviso)
        self.calidad = combo(servicio.CALIDADES, servicio.CALIDADES[0], al_cambiar=self._actualizar_aviso)
        self.lbl_aviso = etiqueta("", 11, envolver=True)
        panel.agregar(rotulado("Formato de salida", self.formato), rotulado("Calidad / Peso", self.calidad), self.lbl_aviso,
                      self._bloque_editar(), self._bloque_avanzadas())
        self.destino = BarraDestino("AUDIO_CONV", self.lista.rutas)
        panel.al_pie(self.destino)
        cuerpo.addLayout(dos_columnas(self.lista, panel), 1)
        self._actualizar_aviso()
        self._contar()

    # --- armado -----------------------------------------------------------------------
    def _bloque_editar(self):
        """Recortar, silencios, partir y unir."""
        self.tramo = CampoTiempo(self._contar)
        self.silencios = combo(servicio.SILENCIOS, al_cambiar=self._contar)
        self.silencios.setToolTip(f"Las pausas de más de {servicio.PAUSA_LARGA:g} s se acortan a "
                                  f"{servicio.PAUSA_QUE_QUEDA:g} s; las más cortas no se tocan.")
        self.partir = combo(servicio.PARTIR, al_cambiar=self._cambio_partir)
        self.minutos = ancho_fijo(campo("10", "10", alto=30), 64)
        self.caja_minutos = en_widget(fila(etiqueta("Cada", 12, rol="secundario"), self.minutos,
                                           etiqueta("minutos", 12, rol="secundario"), None, espacio=6))
        self.pausa = combo(PAUSAS, "2 s", ancho=84)
        self.caja_pausa = en_widget(fila(etiqueta("Silencios de al menos", 12, rol="secundario"), self.pausa, None, espacio=6))
        for w in (self.caja_minutos, self.caja_pausa):
            w.setVisible(False)
        self.unir = casilla("Unir todos en un solo audio", False, al_cambiar=self._cambio_unir)
        self.nota_unir = etiqueta("En el orden de la lista. Recortar, silencios y partir no se aplican al unir.",
                                  11, rol="terciario", envolver=True)
        self.nota_unir.setVisible(False)
        self.editar = Plegable("Editar el audio", self.m.brillante,
                               subtitulo("Recortar", "solo un tramo"), *self.tramo.piezas(),
                               4, subtitulo("Silencios"), self.silencios,
                               4, subtitulo("Partir en varios archivos"), self.partir, self.caja_minutos, self.caja_pausa,
                               4, subtitulo("Unir"), self.unir, self.nota_unir)
        return self.editar

    def _bloque_avanzadas(self):
        self.normalizar = Interruptor(False, self.m.relleno, al_cambiar=self._contar)
        self.canales = combo(servicio.CANALES, al_cambiar=self._contar)
        self.frecuencia = combo(servicio.FRECUENCIAS, al_cambiar=self._contar)
        self.nota_frecuencia = etiqueta("", 11, rol="terciario", envolver=True)
        self.nota_frecuencia.setVisible(False)
        self.avanzadas = Plegable(
            "Opciones avanzadas", self.m.brillante,
            fila(etiqueta("Normalizar volumen", 13, 600), None, self.normalizar),
            etiqueta("Deja todos los audios a un volumen parecido (el de los podcasts), sin distorsionar. "
                     "Mide cada archivo antes de ajustarlo, así que tarda un poco más.", 11, rol="terciario", envolver=True),
            rotulado("Canales", self.canales), rotulado("Frecuencia de muestreo", self.frecuencia), self.nota_frecuencia)
        return self.avanzadas

    # --- comportamiento ------------------------------------------------------------------
    def _actualizar_aviso(self, *_):
        texto, tipo = servicio.aviso_calidad(self.formato.currentText(), self.calidad.currentText())
        self.lbl_aviso.setText(texto)
        self.lbl_aviso.setVisible(bool(texto))
        color_etiqueta(self.lbl_aviso, {"info": "#5dade2", "aviso": NARANJA}.get(tipo))
        self._actualizar_frecuencia()

    def _actualizar_frecuencia(self):
        """OPUS y AC3 no admiten todas las frecuencias: se dice antes de convertir, no después."""
        nota = servicio.aviso_frecuencia(self.formato.currentText(), self.frecuencia.currentText())
        self.nota_frecuencia.setText(nota)
        self.nota_frecuencia.setVisible(bool(nota))

    def _contar(self, *_):
        self.editar.fijar_activas(int(self.tramo.activo()) + int(self.silencios.currentIndex() != 0)
                                  + int(self.partir.currentIndex() != 0) + int(self.unir.isChecked()))
        self.avanzadas.fijar_activas(int(self.normalizar.isChecked()) + int(self.canales.currentIndex() != 0)
                                     + int(self.frecuencia.currentIndex() != 0))
        self._actualizar_frecuencia()

    def _cambio_partir(self, valor):
        self.caja_minutos.setVisible(valor == servicio.PARTIR[1])
        self.caja_pausa.setVisible(valor == servicio.PARTIR[2])
        self._contar()

    def _cambio_unir(self, marcada):
        self.nota_unir.setVisible(marcada)
        self.tramo.habilitar(not marcada)
        for w in (self.silencios, self.partir, self.caja_minutos, self.caja_pausa):
            w.setEnabled(not marcada)
        self.lista.mostrar_orden(marcada)
        self.panel.btn_iniciar.setText("UNIR AUDIOS" if marcada else "CONVERTIR AUDIOS")
        self._contar()

    def buscar_archivos(self):
        self.lista.buscar()

    def recibir_archivos(self, rutas):
        self.lista.agregar(rutas)

    def bloquear_opciones(self, bloquear):
        for w in (self.formato, self.calidad, self.editar.cuerpo, self.avanzadas.cuerpo):
            w.setEnabled(not bloquear)

    def opciones(self):
        """Las opciones del trabajo según lo que hay en pantalla. ValueError si algo está mal escrito."""
        op = servicio.OpcionesAudio(self.formato.currentText(), self.calidad.currentText(), self.destino.destino())
        op.normalizar = self.normalizar.isChecked()
        op.canales, op.frecuencia = self.canales.currentText(), self.frecuencia.currentText()
        if self.unir.isChecked():
            return op
        op.desde, op.hasta = self.tramo.valores()
        op.silencios, op.partir = self.silencios.currentText(), self.partir.currentText()
        if op.partir == servicio.PARTIR[1]:
            try:
                op.partir_minutos = float(self.minutos.text().strip().replace(",", "."))
            except ValueError:
                op.partir_minutos = 0
            if op.partir_minutos <= 0:
                raise ValueError("Escribe cada cuántos minutos partir el audio (por ejemplo 10)")
        op.partir_pausa = float(self.pausa.currentText().split()[0])
        return op

    def iniciar(self):
        try:
            op = self.opciones()
        except ValueError as e:
            self.editar.abrir()
            aviso(str(e), "aviso", self)
            return
        rutas = self.lista.rutas()
        if self.unir.isChecked():
            self._unir(rutas, op)
            return
        self.arrancar_lote(rutas, lambda ruta, ctx: servicio.convertir(ruta, op, ctx),
                           lista=self.lista, barra_destino=self.destino, detallar_ok=True)

    def _unir(self, rutas, op):
        """Todos los de la lista en un solo audio: para el lote es UN trabajo, el del primer archivo."""
        if len(rutas) < 2:
            aviso("Para unir agrega al menos dos audios.", "aviso", self)
            return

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
                              MARCA if bien else NARANJA)
            if bien:
                self.panel.contador(f"¡Finalizado! ({len(rutas)} audios unidos)")

        self.arrancar_lote(rutas[:1], _trabajo, lista=self.lista, barra_destino=self.destino, detallar_ok=True,
                           titulo="Unir audios", al_terminar=_fin)
