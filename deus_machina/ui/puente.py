# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Hilos e interfaz: los widgets solo se tocan desde el hilo principal.

Un trabajo en segundo plano pide un cambio con en_ui(fn, ...): la señal lo lleva al hilo
de la interfaz sin sondeos (en la 3.x una cola se revisaba cada 30 ms, trabajara o no).
"""
import gc
import threading
import traceback
from functools import partial

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from deus_machina.nucleo import carga

CADA_MS = 2000          # cada 2 s se recolecta lo joven; cada 15 vueltas (30 s), todo


class _Puente(QObject):
    _pedido = Signal(object)

    def __init__(self):
        super().__init__()
        self._pedido.connect(self._ejecutar, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _ejecutar(self, fn):
        try:
            fn()
        except Exception:
            print(f"[UI] Error aplicando un cambio diferido:\n{traceback.format_exc()}")


_puente = None
_vueltas = [0]


def recolectar_aqui(generacion=2):
    """
    Recolecta en el hilo de la interfaz, con el candado de PDF. Si un trabajo lo tiene (está leyendo un PDF),
    no se espera: se deja para la siguiente vuelta y la ventana no se traba.
    """
    if not carga.candado_pdf.acquire(blocking=False):
        return False
    try:
        gc.collect(generacion)
    finally:
        carga.candado_pdf.release()
    return True


def _vuelta():
    _vueltas[0] += 1
    recolectar_aqui(2 if _vueltas[0] % 15 == 0 else 0)


def instalar():
    """Se llama una vez, en el hilo principal, después de crear la QApplication."""
    global _puente
    if _puente is None:
        _puente = _Puente()
        # El recolector de basura de Python corre en el hilo que esté pidiendo memoria en ese momento. Si es un
        # hilo de trabajo y libera objetos de la interfaz (Qt) o de un PDF que otro hilo está leyendo, la app se
        # cae de golpe. Se apaga el automático y se recolecta aquí, en el hilo de la interfaz.
        gc.disable()
        _puente.reloj_gc = QTimer(_puente)
        _puente.reloj_gc.setInterval(CADA_MS)
        _puente.reloj_gc.timeout.connect(_vuelta)
        _puente.reloj_gc.start()
        carga.usar_recolector(lambda: en_ui(recolectar_aqui))


def en_ui(fn, *args, **kwargs):
    """Ejecuta fn(*args) en el hilo de la interfaz. Seguro desde cualquier hilo."""
    _puente._pedido.emit(partial(fn, *args, **kwargs))


def en_ui_espera(fn, *args, **kwargs):
    """Como en_ui, pero espera el resultado (para diálogos que preguntan algo desde un hilo)."""
    if threading.current_thread() is threading.main_thread():
        return fn(*args, **kwargs)
    listo = threading.Event()
    caja = {}

    def _correr():
        try:
            caja["r"] = fn(*args, **kwargs)
        except Exception as e:
            caja["e"] = e
        finally:
            listo.set()

    _puente._pedido.emit(_correr)
    listo.wait()
    if "e" in caja:
        raise caja["e"]
    return caja.get("r")


def en_hilo(fn, *args, nombre=None, **kwargs):
    """Lanza fn en un hilo en segundo plano (muere con la app)."""
    hilo = threading.Thread(target=fn, args=args, kwargs=kwargs, name=nombre or "dmt_tarea", daemon=True)
    hilo.start()
    return hilo
