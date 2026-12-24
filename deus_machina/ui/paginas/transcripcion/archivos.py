# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Pestaña Archivos: audio y video que ya están en el equipo."""
from PySide6.QtWidgets import QWidget

from deus_machina.nucleo.archivos import VALID_AUDIO_EXT, VALID_VIDEO_EXT
from deus_machina.nucleo.ffmpeg import vid_info
from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.servicios.transcripcion import archivos as servicio
from deus_machina.ui.paginas.base import ControlLote, dos_columnas
from deus_machina.ui.tema.tokens import MARCA, NARANJA
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones

EXTENSIONES = VALID_AUDIO_EXT | VALID_VIDEO_EXT


def detalle_medio(ruta):
    """'12:34 · 2 pistas de audio' para la fila del archivo."""
    info = vid_info(ruta)
    if not info.get("ok"):
        return ""
    partes = []
    dur = info.get("dur")
    if dur:
        s = int(dur)
        partes.append(f"{s // 3600}:{(s % 3600) // 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60:02}:{s % 60:02}")
    n = len(info.get("audios") or [])
    if n >= 2:
        partes.append(f"{n} pistas de audio")
    return " · ".join(partes)


class PestanaArchivos(QWidget):
    def __init__(self, pagina, opciones):
        super().__init__()
        self.pagina = pagina
        self.opciones = opciones
        m = pagina.m
        self.panel = PanelAccion("INICIAR TRANSCRIPCIÓN", self.iniciar, al_saltar=self.saltar, con_reloj=True)
        self.control = ControlLote(pagina, "transcribe", self.panel, al_bloquear=self.bloquear)
        self.lista = ListaArchivos(m.icono, m.relleno, m.brillante, detalle_fn=detalle_medio, extensiones=EXTENSIONES,
                                   nombre_filtro="Audio y video", titulo_vacio="Agrega los audios o videos que quieres transcribir",
                                   detalle_vacio="Suéltalos en cualquier parte de la ventana o elígelos aquí · crea archivos .txt, .srt, .vtt o .lrc",
                                   no_es="un audio ni un video admitido", reordenable=True)
        self.lista.cambio.connect(self._reiniciar_estado)
        self.destino = BarraDestino("TRANSCRIPCIONES", self.lista.rutas)
        panel = PanelOpciones("Opciones", "ajustes", m.brillante)
        panel.agregar(opciones)
        panel.al_pie(self.destino)
        self.setLayout(dos_columnas(self.lista, panel))

    def _reiniciar_estado(self):
        if self.control.lote is None:
            self.panel.estado("Listo")
            self.panel.reloj_texto("--:--:--")
            self.panel.progreso(0)
            self.panel.contador("")

    def bloquear(self, bloquear):
        self.opciones.setEnabled(not bloquear)

    def iniciar(self):
        o = self.opciones
        op = servicio.OpcionesTranscripcion(o.modelo(), o.usar_gpu(), o.formato(), o.idioma(), o.tarea(), o.rapido(),
                                            self.destino.destino(), unir=o.archivo_unico("Transcripciones unidas"),
                                            ajustes=o.ajustes())
        arranco = self.control.arrancar(self.lista.rutas(), lambda ruta, ctx: servicio.transcribir(ruta, op, ctx),
                                        lista=self.lista, barra_destino=self.destino, carril=carril_ia, clave_ia="whisper",
                                        uso_modelo=gestor_ia.en_uso("whisper"), al_terminar=self._terminado)
        if arranco:
            self.panel.reloj_iniciar()

    def saltar(self):
        """El modelo no se borra aquí: lo hace el hilo de trabajo, para no tumbar la app."""
        if self.control.lote is not None:
            self.panel.estado("Deteniendo…", NARANJA)
            self.control.saltar()

    def _terminado(self, _report, cancelado):
        self.panel.reloj_parar(total=True)
        if cancelado:
            self.panel.estado("Cancelado", NARANJA)
        else:
            self.panel.estado("Completado", MARCA)
