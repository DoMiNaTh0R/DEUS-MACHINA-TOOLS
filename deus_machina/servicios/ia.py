# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Los modelos de IA de toda la app: uno a la vez en memoria y un solo carril de trabajo."""
from deus_machina.nucleo.trabajos import CarrilIA, GestorModelosIA

gestor_ia = GestorModelosIA()
carril_ia = CarrilIA()
