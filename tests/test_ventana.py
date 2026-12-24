"""La ventana principal de principio a fin, en un proceso aparte y sin mostrarla."""
import os
import subprocess
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_PROGRAMA = r"""
import faulthandler, os, sys, tempfile, time
faulthandler.enable()
datos = tempfile.mkdtemp(prefix="dmt_test_")
os.environ.update(LOCALAPPDATA=datos, APPDATA=datos)
from PySide6.QtWidgets import QApplication
from deus_machina.nucleo.temporales import _dmt_iniciar_temporales
from deus_machina.ui import puente
from deus_machina.ui.tema import motor
_dmt_iniciar_temporales()
app = QApplication([])
puente.instalar()
motor.instalar(app)
from deus_machina.ui.ventana import PAGINAS, VentanaPrincipal
v = VentanaPrincipal()
for clave in PAGINAS_A_VISITAR or PAGINAS:
    v.ir_a(clave)
    app.processEvents()
print("cerrando", flush=True)
v.close()
print("no debió llegar aquí", flush=True)
"""


def _correr(paginas, plataforma):
    codigo = _PROGRAMA.replace("PAGINAS_A_VISITAR", repr(paginas))
    entorno = dict(os.environ, QT_QPA_PLATFORM=plataforma, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=RAIZ, env=entorno, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)


def test_cerrar_la_ventana_termina_limpio():
    r = _correr(["inicio", "video", "ocr", "transcripcion"], "offscreen")
    assert "cerrando" in r.stdout and "no debió llegar" not in r.stdout, r.stdout + r.stderr
    assert r.returncode == 0 and "fatal exception" not in r.stderr, r.stderr


def test_cerrar_en_la_plataforma_real_de_windows():
    """Sin mostrar nada: con os._exit, aquí se caía al descargar las DLL de Qt."""
    r = _correr(["inicio"], "windows" if os.name == "nt" else "offscreen")
    assert r.returncode == 0 and "fatal exception" not in r.stderr, r.stderr
