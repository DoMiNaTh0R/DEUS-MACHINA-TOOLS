# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Pestaña En Vivo: transcribe lo que se dice al micrófono mientras se graba."""
import importlib.util
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QPlainTextEdit, QVBoxLayout, QWidget

from deus_machina.nucleo.trabajos import _TrabajoDetenido
from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.servicios.transcripcion import vivo as servicio
from deus_machina.ui.actividad import actividad
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.tokens import GRIS_ICONO, NARANJA, ROJO_TEXTO
from deus_machina.ui.widgets.avisos import aviso, error, informar
from deus_machina.ui.widgets.base import (Ventanita, ancho_fijo, boton, boton_primario, columna, combo, escalar_arbol, etiqueta,
                                          etiqueta_marca, fila)
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones

CHEQUEO_S = 300             # cada 5 minutos se pregunta si sigues ahí
ESPERA_RESPUESTA_S = 120
TEXTO_INICIAR, TEXTO_DETENER = "INICIAR GRABACIÓN", "DETENER"
DETECTANDO = "Detectando micrófonos…"


class _DialogoInactividad(Ventanita):
    """No roba el foco: queda por encima y, si nadie responde, la grabación se detiene sola."""

    def __init__(self, parent, al_seguir, al_agotar):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("¿Sigues ahí?")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        ancho_fijo(self, 400)
        self._al_agotar = al_agotar
        self._quedan = ESPERA_RESPUESTA_S
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(8)
        lay.addWidget(etiqueta_marca("Control de inactividad", 16, color=NARANJA))
        lay.addWidget(etiqueta("Llevas 5 minutos grabando.\n¿Deseas continuar?", 13, envolver=True))
        self.lbl = etiqueta("", 12, color=ROJO_TEXTO)
        lay.addWidget(self.lbl)
        lay.addSpacing(6)

        def _seguir():
            self._timer.stop()
            al_seguir()
            self.accept()

        lay.addWidget(boton_primario("Sí, sigo aquí (Extender 5 min)", alto=38, al_pulsar=_seguir))
        escalar_arbol(self)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tic)
        self._pintar()
        self._timer.start()

    def _pintar(self):
        self.lbl.setText(f"Cierre automático en: {self._quedan}s")

    def _tic(self):
        self._quedan -= 1
        self._pintar()
        if self._quedan <= 0:
            self._timer.stop()
            self.accept()
            self._al_agotar()


class PestanaVivo(QWidget):
    def __init__(self, pagina, opciones):
        super().__init__()
        self.pagina = pagina
        self.opciones = opciones
        self.grabacion = None
        self._mics = {}
        self._mics_detectados = False
        self._aid = None
        self._t0 = None
        self._ultimo_chequeo = 0
        self._dialogo = None
        self._por_inactividad = False
        self.panel = PanelAccion(TEXTO_INICIAR, self.alternar)
        self.panel.btn_iniciar.setProperty("tipo", "corte")
        self.lbl_reloj = etiqueta_marca("00:00:00", 30)
        self.texto = QPlainTextEdit()
        self.texto.setAcceptDrops(False)
        self.texto.setPlaceholderText("Aquí aparece lo que se transcribe mientras grabas.")
        self.c_mic = combo([DETECTANDO])
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tic)

        izq = QVBoxLayout()
        izq.setSpacing(10)
        izq.addWidget(self.lbl_reloj)
        izq.addWidget(self.texto, 1)
        izq.addLayout(fila(boton("Copiar todo", "normal", "copiar", GRIS_ICONO, al_pulsar=self.copiar), None,
                           boton("Guardar como TXT", "normal", "carpeta", GRIS_ICONO, al_pulsar=self.guardar)))
        panel = PanelOpciones("Opciones", "ajustes", pagina.m.brillante)
        self.b_refrescar = boton("", "ghost", "refrescar", GRIS_ICONO, ancho=32, al_pulsar=self.detectar_microfonos,
                                 ayuda="Volver a buscar micrófonos")
        panel.agregar(columna(etiqueta("Entrada de audio", 12, rol="secundario"), fila(self.c_mic, self.b_refrescar, espacio=6), espacio=4),
                      opciones)
        self.setLayout(dos_columnas(izq, panel))

    # --- micrófonos ----------------------------------------------------------------------
    def al_mostrar(self):
        """Listarlos tarda ~0.2 s: se hace en un hilo y solo la primera vez que se abre la pestaña."""
        if not self._mics_detectados:
            self.detectar_microfonos()

    def detectar_microfonos(self):
        self._mics_detectados = True
        en_hilo(lambda: en_ui(self._poner_microfonos, servicio.listar_microfonos()), nombre="dmt_microfonos")

    def _poner_microfonos(self, mics):
        actual = self.c_mic.currentText()
        self._mics = mics
        self.c_mic.clear()
        self.c_mic.addItems(list(mics) or ["No detectado"])
        if actual in mics:
            self.c_mic.setCurrentText(actual)

    # --- grabar --------------------------------------------------------------------------
    def alternar(self):
        if self.grabacion is None:
            self.iniciar()
        else:
            self.detener()

    def iniciar(self):
        if importlib.util.find_spec("pyaudio") is None:
            error(self.window(), "Falta Librería", "Necesitas instalar PyAudio para grabar.\nEjecuta: pip install pyaudio")
            return
        o = self.opciones
        g = servicio.GrabacionEnVivo(o.modelo(), o.usar_gpu(), self._mics.get(self.c_mic.currentText()), o.idioma(),
                                     al_estado=lambda t, c=None: en_ui(self.panel.estado, t, c),
                                     al_texto=lambda t: en_ui(self._agregar, t + " "),
                                     al_empezar=lambda: en_ui(self._empezo),
                                     al_sistema=lambda t: en_ui(self._agregar, t),
                                     al_modelo=lambda _raw: en_ui(self._modelo_cambiado))
        self.grabacion = g
        self._por_inactividad = False
        self.texto.clear()
        self.lbl_reloj.setText("00:00:00")
        self.panel.estado("Cargando modelo…", NARANJA)
        self.panel.btn_iniciar.setText(TEXTO_DETENER)
        self._bloquear(True)
        self._aid = actividad.iniciar(self.pagina.clave, "Transcripción en vivo", "Grabando", cancelar=self.detener)
        en_hilo(self._hilo, g, nombre="dmt_vivo")

    def _hilo(self, g):
        """Pide turno en el carril de IA: si otro módulo usa un modelo, espera y avisa a quién."""
        try:
            with carril_ia.turno("whisper", "Transcripción en vivo",
                                 on_espera=lambda quien: en_ui(self.panel.estado, f"Esperando a que termine {quien}…", "#d4ac0d"),
                                 debe_cortar=lambda: not g.activa):
                with gestor_ia.en_uso("whisper"):
                    g.correr()
        except _TrabajoDetenido:
            en_ui(self.panel.estado, "Cancelado antes de empezar")
        except Exception as e:
            print(f"[En vivo] Error: {e}")
            g.error = str(e)[:120]
        en_ui(self._terminada, g)

    def _modelo_cambiado(self):
        c = self.opciones.c_modelo
        c.setCurrentIndex(next((i for i in range(c.count()) if c.itemText(i).startswith("small")), c.currentIndex()))

    def _empezo(self):
        """El reloj corre desde que el micrófono está abierto: la carga del modelo no cuenta."""
        self._t0 = self._ultimo_chequeo = time.time()
        self._timer.start()

    def _tic(self):
        if self._t0 is None:
            return
        s = int(time.time() - self._t0)
        self.lbl_reloj.setText(f"{s // 3600:02}:{(s % 3600) // 60:02}:{s % 60:02}")
        if time.time() - self._ultimo_chequeo > CHEQUEO_S and self._dialogo is None:
            self._preguntar_si_sigue()

    def _preguntar_si_sigue(self):
        def _seguir():
            self._ultimo_chequeo = time.time()
            self._dialogo = None

        def _agotado():
            self._dialogo = None
            self._por_inactividad = True
            self.detener()

        self._dialogo = _DialogoInactividad(self.window(), _seguir, _agotado)
        self._dialogo.show()

    def detener(self):
        g = self.grabacion
        if g is None or not g.activa:
            return
        g.detener()
        self._timer.stop()
        self.panel.estado("Finalizando…")
        self.panel.btn_iniciar.setEnabled(False)
        self._cerrar_dialogo()

    def _cerrar_dialogo(self):
        if self._dialogo is not None:
            self._dialogo.close()
            self._dialogo = None

    def _terminada(self, g):
        self.grabacion = None
        self._t0 = None
        self._timer.stop()
        self._cerrar_dialogo()
        self.panel.btn_iniciar.setText(TEXTO_INICIAR)
        self.panel.btn_iniciar.setEnabled(True)
        self._bloquear(False)
        if g.error:
            self.panel.estado(g.error, ROJO_TEXTO)
        else:
            # El modelo queda cargado: volver a grabar es instantáneo. El gestor lo libera solo
            # cuando otro módulo necesita la memoria o tras 20 minutos sin usarse.
            self.panel.estado("Listo (modelo en memoria)")
        actividad.terminar(self._aid, "error" if g.error else "ok", g.error)
        self._aid = None
        if self._por_inactividad:
            informar(self.window(), "Tiempo agotado", "La grabación se detuvo por inactividad.")

    def _bloquear(self, bloquear):
        self.opciones.setEnabled(not bloquear)
        self.c_mic.setEnabled(not bloquear)
        self.b_refrescar.setEnabled(not bloquear)

    # --- el texto ------------------------------------------------------------------------
    def _agregar(self, texto):
        self.texto.moveCursor(self.texto.textCursor().MoveOperation.End)
        self.texto.insertPlainText(texto)
        self.texto.verticalScrollBar().setValue(self.texto.verticalScrollBar().maximum())

    def copiar(self):
        QApplication.clipboard().setText(self.texto.toPlainText())
        aviso("Texto copiado.", "ok", self)

    def guardar(self):
        contenido = self.texto.toPlainText().strip()
        if not contenido:
            return
        ruta, _ = QFileDialog.getSaveFileName(self.window(), "Guardar transcripción", "transcripcion.txt", "Texto (*.txt)")
        if not ruta:
            return
        try:
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(contenido)
        except OSError as e:
            error(self.window(), "No se pudo guardar", f"{ruta}\n\n{e}")
            return
        aviso("Transcripción guardada correctamente.", "ok", self)

    def trabajos_en_curso(self):
        return ["Transcripción en vivo (grabando)"] if self.grabacion is not None else []

    def parar(self):
        if self.grabacion is not None:
            self.grabacion.detener()
