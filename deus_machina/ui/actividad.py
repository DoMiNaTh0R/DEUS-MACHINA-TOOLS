# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Registro de todo lo que la app está haciendo, de todos los módulos a la vez: de aquí
salen los contadores de la barra lateral, "En curso" y "Terminado hace poco".
Todos los métodos se llaman en el hilo de la interfaz (desde un hilo: con en_ui).
"""
import itertools
import time

from PySide6.QtCore import QObject, Signal

MAX_RECIENTES = 30


class _Actividad(QObject):
    cambio = Signal()               # cualquier cambio: se repinta lo que la muestra
    terminado = Signal(dict)        # un trabajo acaba de terminar

    def __init__(self):
        super().__init__()
        self._ids = itertools.count(1)
        self.activos = {}           # id -> trabajo
        self.recientes = []         # los últimos terminados, el más nuevo primero

    def iniciar(self, modulo, titulo, detalle="", cancelar=None):
        i = next(self._ids)
        self.activos[i] = {"id": i, "modulo": modulo, "titulo": titulo, "detalle": detalle, "fraccion": 0.0,
                           "inicio": time.time(), "cancelar": cancelar}
        self.cambio.emit()
        return i

    def actualizar(self, i, fraccion=None, detalle=None, titulo=None):
        t = self.activos.get(i)
        if t is None:
            return
        if fraccion is not None:
            t["fraccion"] = fraccion
        if detalle is not None:
            t["detalle"] = detalle
        if titulo is not None:
            t["titulo"] = titulo
        self.cambio.emit()

    def terminar(self, i, estado="ok", detalle=None, carpeta=None):
        """estado: 'ok', 'error' o 'cancelado'."""
        t = self.activos.pop(i, None)
        if t is None:
            return
        t.update(estado=estado, fin=time.time(), carpeta=carpeta, cancelar=None)
        if detalle is not None:
            t["detalle"] = detalle
        self.recientes.insert(0, t)
        del self.recientes[MAX_RECIENTES:]
        self.cambio.emit()
        self.terminado.emit(t)

    def limpiar_recientes(self):
        self.recientes.clear()
        self.cambio.emit()

    def por_modulo(self):
        conteo = {}
        for t in self.activos.values():
            conteo[t["modulo"]] = conteo.get(t["modulo"], 0) + 1
        return conteo


actividad = _Actividad()


def hace_cuanto(momento):
    s = int(time.time() - momento)
    if s < 60:
        return "ahora"
    if s < 3600:
        return f"hace {s // 60} min"
    if s < 86400:
        return f"hace {s // 3600} h"
    return f"hace {s // 86400} d"
