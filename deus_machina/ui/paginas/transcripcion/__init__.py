# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Transcripción con Whisper: archivos, enlaces, subtítulos y letras, y en vivo."""
from PySide6.QtWidgets import QStackedWidget

from deus_machina.nucleo import config
from deus_machina.nucleo.gpu import analizar_gpu
from deus_machina.servicios.transcripcion.whisper import MODELO_VIVO_DEFECTO, MODELOS_VIVO
from deus_machina.ui.dialogos import ayuda_modelos
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.paginas.transcripcion.archivos import EXTENSIONES, PestanaArchivos
from deus_machina.ui.paginas.transcripcion.comun import OpcionesWhisper
from deus_machina.ui.paginas.transcripcion.enlaces import PestanaEnlaces
from deus_machina.ui.paginas.transcripcion.subtitulos import PestanaSubtitulos
from deus_machina.ui.paginas.transcripcion.vivo import PestanaVivo
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.widgets.base import alto_fijo
from deus_machina.ui.widgets.liberar_ia import BotonLiberarIA
from deus_machina.ui.widgets.panel_accion import ALTO_PANEL
from deus_machina.ui.widgets.segmentado import Segmentado

PESTANAS = ["Archivos", "YouTube → Texto", "Subtítulos y Letras", "En Vivo"]


class Pagina(PaginaBase):
    clave = "transcripcion"
    extensiones = frozenset(EXTENSIONES)

    def __init__(self, ventana):
        super().__init__(ventana)
        self._gpu_medida = False
        self.tabs = Segmentado(PESTANAS, alto=36, al_cambiar=self._cambio_pestana)
        cuerpo = self.armar(extras=(BotonLiberarIA(alto=36), ))

        ayuda = self.ayuda_modelos
        self.op_archivos = OpcionesWhisper(self.m, al_ayuda=ayuda, al_rapido=self._rapido_cambiado, clave_unir="trans_unir", clave_modelo="trans_modelo",
                                           nota_orden="Se unen en el orden de la lista: mueve las filas o usa Ordenar.")
        self.op_enlaces = OpcionesWhisper(self.m, al_ayuda=ayuda, al_rapido=self._rapido_cambiado, clave_unir="yt_trans_unir", clave_modelo="yt_trans_modelo",
                                          nota_orden="Se unen en el orden en que pegas los enlaces en «Varios enlaces».")
        self.op_vivo = OpcionesWhisper(self.m, MODELOS_VIVO, MODELO_VIVO_DEFECTO, al_ayuda=ayuda, con_salida=False,
                                       clave_modelo="vivo_modelo")
        self._formularios = (self.op_archivos, self.op_enlaces, self.op_vivo)
        # El Modo rápido es uno solo en Archivos y YouTube → Texto, y se guarda en config.json
        rapido = bool(config.leer().get("trans_rapido", False))
        for f in (self.op_archivos, self.op_enlaces):
            f.chk_rapido.blockSignals(True)
            f.chk_rapido.setChecked(rapido)
            f.chk_rapido.blockSignals(False)

        self.archivos = PestanaArchivos(self, self.op_archivos)
        self.enlaces = PestanaEnlaces(self, self.op_enlaces)
        self.subtitulos = PestanaSubtitulos(self)
        self.vivo = PestanaVivo(self, self.op_vivo)
        self.pestanas = (self.archivos, self.enlaces, self.subtitulos, self.vivo)

        cuerpo.addWidget(self.tabs, 0)
        self.pila = QStackedWidget()
        self.pila_paneles = QStackedWidget()
        alto_fijo(self.pila_paneles, ALTO_PANEL)
        for p in self.pestanas:
            self.pila.addWidget(p)
            self.pila_paneles.addWidget(p.panel.widget)
        cuerpo.addWidget(self.pila, 1)
        self._raiz.addWidget(self.pila_paneles)

    def _cambio_pestana(self, valor):
        i = PESTANAS.index(valor)
        self.pila.setCurrentIndex(i)
        self.pila_paneles.setCurrentIndex(i)
        if self.pestanas[i] is self.vivo:
            self.vivo.al_mostrar()

    def _rapido_cambiado(self, valor):
        for f in (self.op_archivos, self.op_enlaces):
            if f.chk_rapido.isChecked() != valor:
                f.chk_rapido.blockSignals(True)
                f.chk_rapido.setChecked(valor)
                f.chk_rapido.blockSignals(False)
        config.guardar(trans_rapido=bool(valor))

    def ayuda_modelos(self):
        ayuda_modelos.abrir(self.window())

    # --- lo que la ventana le pide a cada página ---------------------------------
    def al_entrar(self):
        if not self._gpu_medida:
            self._gpu_medida = True
            en_hilo(self._medir_gpu, nombre="dmt_gpu_whisper")

    def _medir_gpu(self):
        """Sin cargar CUDA: eso se hace en el hilo del trabajo, si de verdad se va a usar la GPU."""
        try:
            activa, texto, color = analizar_gpu(is_video=False, ligero=True)
        except Exception as e:
            print(f"[Transcripción] No se pudo evaluar la GPU: {e}")
            activa, texto, color = False, "GPU no disponible", "gray"
        en_ui(self._poner_gpu, activa, texto, color)

    def _poner_gpu(self, activa, texto, color):
        for f in self._formularios:
            f.fijar_gpu(activa, texto, color)

    def recibir_archivos(self, rutas):
        self.tabs.fijar(PESTANAS[0], emitir=True)
        self.archivos.lista.agregar(rutas)

    def buscar_archivos(self):
        self.tabs.fijar(PESTANAS[0], emitir=True)
        self.archivos.lista.buscar()

    def trabajos_en_curso(self):
        activos = self.archivos.control.trabajos_en_curso()
        for p in (self.enlaces, self.subtitulos, self.vivo):
            activos.extend(p.trabajos_en_curso())
        return activos

    def detener_todo(self):
        self.archivos.control.detener()
        self.enlaces.detener()
        self.subtitulos.detener()
        self.vivo.parar()
