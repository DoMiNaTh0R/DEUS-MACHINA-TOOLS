# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Pestaña YouTube → Texto: el audio de un enlace se baja temporal, Whisper lo transcribe y se borra solo."""
from PySide6.QtWidgets import QVBoxLayout, QWidget

from deus_machina.nucleo.trabajos import _TrabajoDetenido
from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.servicios.transcripcion import desde_web as servicio
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos.varios_enlaces import pedir_enlaces
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.tokens import GRIS_ICONO, NARANJA
from deus_machina.ui.widgets.avisos import advertir, preguntar
from deus_machina.ui.widgets.barra_destino import BarraCarpeta
from deus_machina.ui.widgets.base import boton, etiqueta, fila
from deus_machina.ui.widgets.campo_enlace import CampoEnlace
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.registro import Registro


class PestanaEnlaces(QWidget):
    def __init__(self, pagina, opciones):
        super().__init__()
        self.pagina = pagina
        self.opciones = opciones
        self.trabajo = None
        self._aid = None
        self._hubo_error = False
        self.panel = PanelAccion("DESCARGAR Y TRANSCRIBIR", self.iniciar, al_saltar=self.cancelar, texto_saltar="Cancelar",
                                 con_reloj=True)
        self.enlace = CampoEnlace("Pega el link aquí (YouTube, Spotify, TikTok, IG, etc)...")
        self.enlace.enviar.connect(self.iniciar)
        self.b_varios = boton("Varios enlaces", "normal", "lista", GRIS_ICONO, alto=38, al_pulsar=self.iniciar_varios,
                              ayuda="Pega muchos enlaces y se transcriben uno tras otro con estas opciones")
        self.registro = Registro()
        self.destino = BarraCarpeta("Transcripciones YT", servicio.CARPETA_DEFECTO)

        izq = QVBoxLayout()
        izq.setSpacing(10)
        izq.addLayout(fila(self.enlace, self.b_varios))
        izq.addWidget(etiqueta("YouTube, Spotify, TikTok… el audio se baja temporal, Whisper lo transcribe y se borra solo.",
                               12, rol="secundario", envolver=True))
        izq.addWidget(self.registro, 1)
        panel = PanelOpciones("Opciones", "ajustes", pagina.m.brillante)
        panel.agregar(opciones)
        panel.al_pie(self.destino)
        self.setLayout(dos_columnas(izq, panel))

    def iniciar(self):
        url = self.enlace.texto()
        if self.trabajo is not None:
            advertir(self.window(), "Ocupado", "Ya hay una transcripción de YouTube en marcha.")
            return
        if not url:
            advertir(self.window(), "URL vacía", "Pega un enlace antes de continuar.")
            return
        self._arrancar(url)

    def iniciar_varios(self):
        """Ventana para pegar muchos enlaces: se transcriben uno tras otro con las opciones de la derecha."""
        if self.trabajo is not None:
            advertir(self.window(), "Ocupado", "Ya hay una transcripción de YouTube en marcha.")
            return
        urls = pedir_enlaces(self.window(), titulo="Transcribir varios enlaces",
                             detalle="Pega un enlace por línea (YouTube, Spotify, TikTok…). Se transcriben uno tras otro con "
                                     "el modelo, idioma y formato que elegiste, y si uno falla se sigue con el siguiente.",
                             texto_aceptar="TRANSCRIBIR", color=self.pagina.m.relleno)
        if urls:
            self._arrancar(urls[0] if len(urls) == 1 else urls)

    def _arrancar(self, url):
        o = self.opciones
        op = servicio.OpcionesEnlace(o.modelo(), o.usar_gpu(), o.formato(), o.idioma(), o.tarea(), o.rapido(),
                                     self.destino.carpeta(), unir=o.archivo_unico("Transcripciones YT unidas"),
                                     ajustes=o.ajustes())
        varios = not isinstance(url, str)
        trabajo = servicio.TrabajoEnlace(url, op, log=lambda t, c=None: en_ui(self.registro.agregar, t, c),
                                         estado=lambda t, c=None, f=None: en_ui(self._estado, t, c, f),
                                         preguntar=self._preguntar)
        self.trabajo = trabajo
        self._hubo_error = False
        self.enlace.limpiar()               # ya se pasó al hilo
        self.registro.limpiar()
        self.panel.trabajando(True)
        self.panel.progreso(0)
        self.panel.estado("Preparando…")
        self.panel.reloj_iniciar()
        self.bloquear(True)
        detalle = f"{len(url)} enlaces" if varios else url[:70]
        self._aid = actividad.iniciar(self.pagina.clave, "Transcripción de enlaces" if varios else "Transcripción de enlace",
                                      detalle, cancelar=trabajo.cancelar)
        en_hilo(self._hilo, trabajo, nombre="dmt_trans_enlace")

    def _hilo(self, trabajo):
        """Pide turno en el carril de IA: si otro módulo usa un modelo, espera en vez de saturar la memoria."""
        try:
            with carril_ia.turno("whisper", "Transcripción de YouTube",
                                 on_espera=lambda quien: en_ui(self._estado, f"Esperando a que termine {quien}…", "#d4ac0d"),
                                 debe_cortar=lambda: trabajo.cancelado):
                with gestor_ia.en_uso("whisper"):
                    trabajo.correr()
        except _TrabajoDetenido:
            en_ui(self._estado, "Cancelado antes de empezar", NARANJA)
        except Exception as e:
            print(f"[YT-Texto] Error inesperado: {e}")
        en_ui(self._terminado, trabajo)

    def _preguntar(self, titulo, texto):
        return en_ui_espera(preguntar, self.window(), titulo, texto, tipo="info")

    def _estado(self, texto, color=None, fraccion=None):
        if self.trabajo is None:
            return
        self.panel.estado(texto, color)
        if color == servicio.ROJO:
            self._hubo_error = True
        if fraccion is not None:
            self.panel.progreso(fraccion)
            if self._aid is not None:
                actividad.actualizar(self._aid, fraccion=fraccion)

    def _terminado(self, trabajo):
        self.trabajo = None
        self.panel.trabajando(False)
        self.panel.reloj_parar(total=True)
        self.bloquear(False)
        self.destino.registrar_salida(trabajo.carpeta_salida)
        estado = "cancelado" if trabajo.cancelado else ("error" if self._hubo_error else "ok")
        actividad.terminar(self._aid, estado, carpeta=trabajo.carpeta_salida)
        self._aid = None

    def cancelar(self):
        if self.trabajo is not None:
            self.panel.estado("Cancelando…", NARANJA)
            self.trabajo.cancelar()

    def bloquear(self, bloquear):
        self.opciones.setEnabled(not bloquear)
        self.destino.bloquear(bloquear)
        self.b_varios.setEnabled(not bloquear)

    def trabajos_en_curso(self):
        return ["Transcripción de YouTube"] if self.trabajo is not None else []

    def detener(self):
        if self.trabajo is not None:
            self.trabajo.cancelar()
