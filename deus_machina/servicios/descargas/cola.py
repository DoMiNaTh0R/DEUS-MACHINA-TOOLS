# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Cola de descargas: límite simultáneo y esperas cancelables."""
import os
import re
import shutil
import threading
import time


# Descargas de YouTube (y demás sitios de yt-dlp) que pueden estar BAJANDO a la
# vez. Las que ya bajaron y solo están convirtiendo o empaquetando no cuentan: al
# llegar a ese paso sueltan su lugar y arranca la siguiente de la cola. Spotify no
# pasa por esta cola: cada canción se busca y se baja aparte (ya es lento de por sí).
YT_MAX_DESCARGAS = 3

CARPETA_DEFECTO = os.path.join(os.path.expanduser("~"), "Downloads", "Descargas_YT")

_PATRON_TEMPORAL = re.compile(r"^(temp_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
                              r"|_tmp_[0-9a-f]{8}_\d+|_sp_tmp_[0-9a-f]{8})$")


class _YtDetenido(Exception):
    """La descarga se pausó o canceló mientras esperaba su turno en la cola."""


def _esperar_entre_items(segundos, debe_parar, on_tick=None):
    """
    Espera 'segundos' (en pasos cortos, para poder cortar antes si
    debe_parar() se vuelve True en pleno espera) entre items de un
    batch/playlist —descargas o transcripción— para no golpear el servidor
    con pedidos muy seguidos (menos probabilidad de bloqueos tipo
    TikTok/YouTube).
    on_tick(segundos_restantes) opcional: se llama para que la UI muestre
    que está esperando A PROPÓSITO, y no dé la impresión de que se quedó
    pegada procesando.
    """
    fin = time.time() + segundos
    while time.time() < fin:
        if debe_parar():
            return
        restantes = fin - time.time()
        if on_tick:
            try: on_tick(max(0, int(round(restantes))))
            except Exception: pass
        time.sleep(min(0.5, max(0.0, restantes)))


class ColaDescargas:
    """Máximo YT_MAX_DESCARGAS bajando a la vez, en orden de llegada."""

    def __init__(self, maximo=YT_MAX_DESCARGAS):
        self.maximo = maximo
        self._cond = threading.Condition()
        self._espera = []       # turnos esperando, en orden
        self._activos = set()   # turnos que están bajando ahora

    def tomar(self, tarea, texto_al_entrar=None):
        """
        Espera turno para BAJAR (análisis + descarga). Devuelve el turno, que se suelta con soltar()
        apenas termina de bajar: convertir o empaquetar no ocupa lugar, así la siguiente de la cola
        arranca sin esperar a FFmpeg. Si la tarea se pausa o se cancela mientras espera, lanza _YtDetenido.
        """
        turno = object()
        hilo = threading.current_thread()
        posicion = None
        with self._cond:
            self._espera.append(turno)
            try:
                while True:
                    if tarea.detenida(hilo):
                        raise _YtDetenido("Detenido por usuario")
                    if self._espera[0] is turno and len(self._activos) < self.maximo:
                        self._espera.pop(0)
                        self._activos.add(turno)
                        tarea.turno = turno     # para soltarlo al instante si se cancela
                        if posicion is not None and texto_al_entrar:
                            tarea.av.estado(texto_al_entrar)
                        return turno
                    pos = self._espera.index(turno) + 1
                    if pos != posicion:
                        posicion = pos
                        tarea.av.estado(f"En cola (#{pos})", "gray")
                    self._cond.wait(0.5)
            except BaseException:
                if turno in self._espera:
                    self._espera.remove(turno)
                self._cond.notify_all()
                raise

    def soltar(self, turno):
        """Libera el cupo de descarga. Llamarlo de más no hace nada."""
        if turno is None:
            return
        with self._cond:
            if turno in self._activos:
                self._activos.discard(turno)
                self._cond.notify_all()

    def despertar(self):
        """Avisa a las tareas en espera (una se pausó o canceló) para que se reacomoden ya."""
        with self._cond:
            self._cond.notify_all()


def limpiar_temporales_viejos(carpeta=None):
    """
    Carpetas temporales de descargas interrumpidas (YouTube, playlists y Spotify) en la carpeta de
    descargas por defecto y sus subcarpetas. Solo nombres exactos de la app y con más de 10 minutos.
    """
    base = carpeta or CARPETA_DEFECTO
    if not os.path.isdir(base):
        return
    ahora = time.time()
    try:
        carpetas = [base] + [os.path.join(base, d) for d in os.listdir(base)
                             if os.path.isdir(os.path.join(base, d)) and not _PATRON_TEMPORAL.match(d)]
        for raiz in carpetas:
            for nombre in os.listdir(raiz):
                ruta = os.path.join(raiz, nombre)
                if os.path.isdir(ruta) and _PATRON_TEMPORAL.match(nombre) and ahora - os.path.getmtime(ruta) > 600:
                    shutil.rmtree(ruta, ignore_errors=True)
                    print(f"Basura vieja eliminada: {nombre}")
    except OSError as e:
        print(f"[Descargas] No se pudieron revisar los temporales viejos: {e}")
