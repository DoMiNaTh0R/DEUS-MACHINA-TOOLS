# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Cuánto crece la interfaz. Windows ya escala por su cuenta (100 %, 125 %, 150 %): lo que hay aquí
encima es que, con la ventana grande o maximizada, letras y controles crezcan un poco en vez de
quedar pequeños en medio de mucho espacio vacío.
"""
from PySide6.QtCore import QObject, Signal

BASE_ANCHO, BASE_ALTO = 1240, 800       # con esta ventana todo mide lo que dice el código
MINIMO_ANCHO, MINIMO_ALTO = 1120, 600   # 1080p al 150 % deja 1280 x 641: tiene que caber
_AMORTIGUAR = 0.4                       # si la ventana crece 100 %, la interfaz crece 40 %: "pero no demasiado"
_TOPE = 1.7
_PASO = 0.05


class _Escala(QObject):
    cambio = Signal()

    def __init__(self):
        super().__init__()
        self.f = 1.0
        self.dpr = 1.0      # píxeles reales por píxel lógico: los iconos se dibujan justo a este tamaño

    def fijar(self, f=None, dpr=None):
        """Avisa solo si cambió algo."""
        cambio = False
        if f is not None and abs(f - self.f) > 0.001:
            self.f = f
            cambio = True
        if dpr is not None and abs(dpr - self.dpr) > 0.001:
            self.dpr = dpr
            cambio = True
        if cambio:
            self.cambio.emit()


escala = _Escala()


def px(n):
    """Un tamaño del código en el tamaño de ahora."""
    return int(round(n * escala.f))


def piso_de_pantalla(alto_pantalla):
    """En 4K al 100 % una ventana pequeña se vería diminuta: hay un mínimo según la pantalla."""
    return 1 + max(0.0, (alto_pantalla - 1440) / 720) * 0.35


def factor_para(ancho, alto, alto_pantalla=0):
    """El factor para una ventana de ese tamaño (lógico), redondeado para no reacomodar a cada píxel."""
    relacion = min(ancho / BASE_ANCHO, alto / BASE_ALTO)
    f = max(1 + max(0.0, relacion - 1) * _AMORTIGUAR, piso_de_pantalla(alto_pantalla))
    return round(min(f, _TOPE) / _PASO) * _PASO
