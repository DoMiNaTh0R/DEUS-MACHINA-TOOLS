# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Cada descarga de la cola y el gestor que las arranca, pausa y cancela. Sin interfaz."""
import os
import shutil
import threading
import uuid
from dataclasses import dataclass, field

from deus_machina.nucleo.procesos import _proc_matar_arbol
from deus_machina.servicios.descargas.cola import CARPETA_DEFECTO, ColaDescargas
from deus_machina.servicios.descargas.spotify import es_url_spotify

VERDE, AMARILLO, NARANJA, ROJO, CIAN, LILA = "#2ecc71", "#f1c40f", "#f39c12", "#e74c3c", "#4dd0e1", "#aaaaff"
PROHIBIDOS = '<>:"/\\|?*\n\r\t'
EN_CURSO, PAUSADA, CANCELADA, TERMINADA, CON_ERROR, OMITIDA = "active", "paused", "cancelled", "finished", "error", "skipped"


def nombre_seguro(texto, defecto, limite=100):
    limpio = "".join(c for c in str(texto or "")[:limite] if c not in PROHIBIDOS).strip(". ")
    return limpio or defecto


@dataclass
class ConfigDescarga:
    """Se congela al presionar AGREGAR: no cambia aunque el usuario mueva los controles."""
    url: str = ""
    modo: str = "Video"             # "Video" | "Audio"
    calidad: str = "Max 4K"
    contenedor: str = "MP4"
    carpeta: str = CARPETA_DEFECTO
    metadatos: bool = False
    codec: str = "h264"
    subs: object = None             # None | "es" | "en" | "ambos" | "preguntar"
    letras: bool = False
    pistas: str = "original"
    # --- avanzadas (servicios/descargas/avanzadas.py): apagadas no cambian nada ---
    desde: float = None             # solo un tramo, en segundos (None = desde el principio)
    hasta: float = None             # None = hasta el final
    sponsorblock: str = "no"        # "no" | "quitar" | "quitar_todo" | "marcar"
    capitulos: bool = False


@dataclass
class AvisosTarea:
    """Lo que la interfaz quiere saber de una descarga. Todos se llaman desde el hilo de la tarea."""
    titulo: object = None           # f(texto)
    estado_: object = None          # f(texto, color)
    progreso_: object = None        # f(fraccion)
    convirtiendo: object = None     # f(bool): la barra cambia de color mientras convierte
    pausable: object = None         # f(bool): si el botón de pausa sirve ahora
    decision: object = None         # f(mensaje | None): pregunta en la fila si se reemplaza un archivo
    cambio: object = None           # f(): cambió el estado general de la tarea

    def nombre(self, texto):
        if self.titulo:
            self.titulo(texto)

    def estado(self, texto, color=None):
        if self.estado_:
            self.estado_(texto, color)

    def progreso(self, fraccion):
        if self.progreso_:
            self.progreso_(fraccion)

    def naranja(self, si):
        if self.convirtiendo:
            self.convirtiendo(si)

    def pausa(self, si):
        if self.pausable:
            self.pausable(si)

    def preguntar(self, mensaje):
        if self.decision:
            self.decision(mensaje)

    def avisar_cambio(self):
        if self.cambio:
            self.cambio()


class Tarea:
    def __init__(self, cfg, gestor, av=None):
        self.id = str(uuid.uuid4())
        self.cfg = cfg
        self.gestor = gestor
        self.av = av or AvisosTarea()
        self.es_spotify = es_url_spotify(cfg.url)
        self.status = EN_CURSO
        self.cancel_flag = False
        self.user_response = None
        self.thread = None
        self.process_handle = None
        self.turno = None
        self.nota_final = ""
        self.reintentos = 0
        self.ult_pct = None
        self.eleccion_audio = None      # lo elegido en "Preguntarme", para el resto de la lista
        self.eleccion_subs = None
        self.hay_eleccion_subs = False

    def vigente(self, hilo=None):
        """False si la tarea ya la tomó otro hilo (se pausó y se reanudó mientras tanto)."""
        return self.thread is None or self.thread is (hilo or threading.current_thread())

    def detenida(self, hilo=None):
        """Cancelada, pausada o reanudada en otro hilo: esta ya no sigue."""
        return self.cancel_flag or self.status in (CANCELADA, PAUSADA) or not self.vigente(hilo)

    def nota(self, texto):
        """Suma una nota al estado final de la descarga ('Terminado · …')."""
        self.nota_final += texto

    def terminar(self, status=TERMINADA):
        self.status = status
        self.av.pausa(False)
        self.av.avisar_cambio()

    def omitir(self, mensaje):
        self.status = OMITIDA
        self.av.estado(mensaje, NARANJA)
        self.av.progreso(1)
        self.av.avisar_cambio()

    def arrancar(self):
        from deus_machina.servicios.descargas.bajar_spotify import correr_spotify
        from deus_machina.servicios.descargas.bajar_video import correr_video
        self.thread = threading.Thread(target=correr_spotify if self.es_spotify else correr_video, args=(self,),
                                       name=f"dmt_descarga_{self.id[:8]}", daemon=True)
        self.thread.start()

    def responder(self, respuesta):
        self.user_response = respuesta


@dataclass
class GestorDescargas:
    """preguntar(titulo, texto) -> bool y elegir_opciones(...) esperan al usuario desde el hilo de una tarea."""
    preguntar: object = lambda *_a: True
    elegir_opciones: object = None
    tareas: dict = field(default_factory=dict)
    cola: ColaDescargas = field(default_factory=ColaDescargas)
    temporales: list = field(default_factory=list)      # carpetas de lo que está a medias
    subs_ultimos: set = field(default_factory=set)
    actualizador: object = None

    def crear(self, cfg, av=None):
        t = Tarea(cfg, self, av)
        self.tareas[t.id] = t
        return t

    def agregar(self, cfg, av=None):
        t = self.crear(cfg, av)
        t.arrancar()
        return t

    def pausar_o_reanudar(self, tarea_id):
        t = self.tareas.get(tarea_id)
        if t is None:
            return
        if t.status == EN_CURSO:
            t.status = PAUSADA
            t.cancel_flag = True
            t.av.estado("Pausado", NARANJA)
            self.cola.soltar(t.turno)       # su lugar pasa a la siguiente ya
            self.cola.despertar()           # si estaba en cola, sale de la fila ya
        elif t.status == PAUSADA:
            t.status = EN_CURSO
            t.cancel_flag = False
            t.av.estado("Reanudando...", AMARILLO)
            t.arrancar()
        t.av.avisar_cambio()

    def _matar_proceso(self, t):
        proceso = t.process_handle
        if proceso:
            threading.Thread(target=_proc_matar_arbol, args=(proceso,), daemon=True).start()

    def cancelar(self, tarea_id):
        """La saca de la cola: si su hilo sigue cortando algo, termina solo y lo suyo ya no se muestra."""
        t = self.tareas.pop(tarea_id, None)
        if t is None:
            return
        estaba = t.status
        t.status = CANCELADA
        t.cancel_flag = True
        # Su lugar en la cola se libera YA: si no, seguía ocupado hasta que el hilo terminaba de analizar
        self.cola.soltar(t.turno)
        self._matar_proceso(t)
        if estaba == PAUSADA:
            self._borrar_temporal_pausada(t)
        self.cola.despertar()

    def _borrar_temporal_pausada(self, t):
        """Su hilo ya terminó y había dejado la carpeta temporal para reanudar."""
        carpeta = carpeta_temporal(t)

        def _borrar():
            shutil.rmtree(carpeta, ignore_errors=True)
            if carpeta in self.temporales:
                self.temporales.remove(carpeta)
        threading.Thread(target=_borrar, daemon=True).start()

    def quitar_terminadas(self):
        """Quita las terminadas, con error u omitidas. Devuelve los ids."""
        ids = [i for i, t in self.tareas.items() if t.status in (TERMINADA, CON_ERROR, OMITIDA)]
        for i in ids:
            self.tareas.pop(i, None)
        return ids

    def cancelar_todo(self):
        for i in list(self.tareas):
            self.cancelar(i)

    def activas(self):
        return sum(1 for t in self.tareas.values() if t.status == EN_CURSO)

    def detener_todo(self):
        """La app se cierra: nada sigue trabajando solo y no quedan descargas a medias en la carpeta."""
        for t in self.tareas.values():
            t.cancel_flag = True
            t.status = CANCELADA
            proceso = t.process_handle
            if proceso:
                try:
                    proceso.kill()
                except Exception:
                    pass
        for carpeta in list(self.temporales):
            shutil.rmtree(carpeta, ignore_errors=True)


def carpeta_temporal(t):
    return os.path.join(t.cfg.carpeta, f"temp_{t.id}")
