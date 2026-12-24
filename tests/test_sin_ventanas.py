"""Nada aparece y desaparece: ni ventanitas al abrir los módulos, ni consolas negras, ni cierres por el recolector."""
import gc
import os
import subprocess
import sys
import threading
import time
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


# --- ventanitas al abrir los módulos ---------------------------------------------------
@pytest.mark.parametrize("ajustes", [{}, {"ocr_unir": True, "trans_unir": True, "yt_trans_unir": True,
                                          "ocr_formato": "PDF buscable", "meta_copia": False, "trans_rapido": True}])
def test_abrir_cada_modulo_no_muestra_ventanas_sueltas(qtbot, qapp, monkeypatch, ajustes):
    """
    Un control suelto (sin padre) que se hace visible es una ventana propia: se veía aparecer y desaparecer una
    ventanita cada vez que se abría un módulo (los botones "Carpeta" se mostraban antes de colocarse).
    """
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    from deus_machina.nucleo import config
    from deus_machina.ui import puente
    from deus_machina.ui import ventana as mod
    from deus_machina.ui.tema import motor
    datos = dict(ajustes)
    monkeypatch.setattr(mod.QTimer, "singleShot", lambda *_a: None)
    monkeypatch.setattr(mod, "salir_ya", lambda _c=0: None)        # al cerrarla, la app termina el proceso
    monkeypatch.setattr(config, "leer", lambda: dict(datos))
    monkeypatch.setattr(config, "guardar", lambda **k: datos.update(k))
    puente.instalar()
    motor.instalar(qapp)
    sueltas = []
    principal = []

    class Vigia(QObject):
        def eventFilter(self, obj, ev):
            if (ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow()
                    and obj not in principal):
                sueltas.append(f"{type(obj).__name__} {getattr(obj, 'text', lambda: '')()!r}")
            return False

    vigia = Vigia()
    qapp.installEventFilter(vigia)
    v = mod.VentanaPrincipal()
    v._cierre_forzado = True
    principal.append(v)
    try:
        v.show()
        for clave in mod.PAGINAS:
            v.ir_a(clave)
            qtbot.wait(5)
        assert sueltas == []
    finally:
        qapp.removeEventFilter(vigia)
        from deus_machina.servicios.ocr import extraer
        from deus_machina.ui import actualizaciones
        actualizaciones.estado.ventana = None
        extraer.motor.on_estado = None
        v.close()
        v.deleteLater()


# --- consolas negras ---------------------------------------------------------------------
def test_sin_consola_ningun_programa_abre_ventana(monkeypatch):
    from deus_machina.nucleo import sin_ventana
    vistos = []

    def _popen_falso(self, *args, **kwargs):
        vistos.append(kwargs.get("creationflags", 0))
        raise RuntimeError("no se lanza de verdad")

    monkeypatch.setattr(subprocess.Popen, "__init__", _popen_falso)
    monkeypatch.setattr(os, "system", os.system)
    monkeypatch.setattr(sin_ventana, "_dmt_sin_consola", lambda: True)
    sin_ventana.evitar_consolas()
    for llamada in (lambda: subprocess.run(["where", "ccache"]),             # lo que corre PaddlePaddle al cargarse
                    lambda: subprocess.Popen(["ffmpeg"], creationflags=0x200),
                    lambda: subprocess.Popen(["algo"], creationflags=subprocess.CREATE_NEW_CONSOLE)):
        with pytest.raises(RuntimeError):
            llamada()
    assert vistos[0] & subprocess.CREATE_NO_WINDOW and vistos[1] == 0x200 | subprocess.CREATE_NO_WINDOW
    assert vistos[2] == subprocess.CREATE_NEW_CONSOLE            # quien pide su propia consola, la tiene
    with pytest.raises(RuntimeError):
        os.system("ver")                                        # también os.system pasa por aquí
    assert vistos[3] & subprocess.CREATE_NO_WINDOW


def test_con_consola_no_se_toca_nada(monkeypatch):
    from deus_machina.nucleo import sin_ventana
    original = subprocess.Popen.__init__
    monkeypatch.setattr(subprocess.Popen, "__init__", original)
    monkeypatch.setattr(sin_ventana, "_dmt_sin_consola", lambda: False)
    sin_ventana.evitar_consolas()
    assert subprocess.Popen.__init__ is original


def test_el_motor_de_ocr_lo_pide_al_arrancar(monkeypatch):
    """El motor corre en un proceso aparte que nunca carga la ventana: ahí PaddlePaddle abría la consola negra."""
    from deus_machina.servicios.ocr import motor
    llamadas = []
    monkeypatch.setattr(motor, "evitar_consolas", lambda: llamadas.append(1))
    conexion = types.SimpleNamespace(poll=lambda _t: (_ for _ in ()).throw(EOFError()))
    motor._ocr_proceso_principal(conexion)
    assert llamadas == [1]


def test_el_lanzador_lo_pide_en_todo_proceso():
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "Deus_machina_tools.py"), encoding="utf-8") as f:
        codigo = f.read()
    antes = codigo.split('if __name__ == "__main__":')[0]
    assert "evitar_consolas()" in antes          # fuera del if: también en el motor de OCR y en spotDL


# --- el lanzador con otro Python -----------------------------------------------------------
def test_con_otro_python_se_abre_con_el_del_proyecto(monkeypatch, tmp_path):
    import importlib.util
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location("lanzador_prueba", os.path.join(raiz, "Deus_machina_tools.py"))
    lanzador = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lanzador)
    entorno = tmp_path / lanzador.ENTORNO / "Scripts"
    entorno.mkdir(parents=True)
    (entorno / "python.exe").write_bytes(b"")
    monkeypatch.setattr(lanzador, "__file__", str(tmp_path / "Deus_machina_tools.py"))
    monkeypatch.delenv("DMT_SIN_RELANZAR", raising=False)
    pedidos = []
    monkeypatch.setattr(lanzador.subprocess, "call", lambda cmd, env=None: pedidos.append((cmd, env)) or 7)
    monkeypatch.setattr(sys, "argv", ["Deus_machina_tools.py", "--x"])
    assert lanzador._usar_entorno_del_proyecto() == 7
    cmd, env = pedidos[0]
    assert cmd[0] == str(entorno / "python.exe") and cmd[2:] == ["--x"] and env["DMT_SIN_RELANZAR"] == "1"
    monkeypatch.setenv("DMT_SIN_RELANZAR", "1")              # el relanzado no se vuelve a relanzar
    assert lanzador._usar_entorno_del_proyecto() is None
    monkeypatch.delenv("DMT_SIN_RELANZAR")
    monkeypatch.setattr(sys, "prefix", str(tmp_path / lanzador.ENTORNO))   # ya es el del proyecto
    assert lanzador._usar_entorno_del_proyecto() is None and len(pedidos) == 1


def test_typing_se_carga_antes_de_cualquier_hilo():
    """Con Python 3.14 la app no abría: un hilo estaba a medio importar 'typing' mientras otro definía una dataclass."""
    codigo = ("import sys, threading\n"
              "antes = set(threading.enumerate())\n"
              "import deus_machina.__main__\n"
              "print('typing' in sys.modules and 'dataclasses' in sys.modules, set(threading.enumerate()) == antes)\n")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))), timeout=120)
    assert r.stdout.split() == ["True", "True"], r.stderr


# --- el recolector de basura, siempre en el hilo de la interfaz ------------------------------
def test_el_recolector_corre_en_el_hilo_de_la_interfaz(qtbot, qapp):
    from deus_machina.nucleo import carga
    from deus_machina.ui import puente
    puente.instalar()
    assert not gc.isenabled()                       # el automático correría en cualquier hilo
    hilos = []

    def _anotar(fase, _info):
        if fase == "start":
            hilos.append(threading.current_thread() is threading.main_thread())
    gc.callbacks.append(_anotar)
    try:
        trabajo = threading.Thread(target=carga.recolectar)
        trabajo.start()
        trabajo.join(10)
        assert hilos == []                          # el hilo de trabajo no recolectó: lo pidió
        qtbot.waitUntil(lambda: bool(hilos), timeout=5000)
        assert all(hilos)
    finally:
        gc.callbacks.remove(_anotar)


def test_si_un_pdf_esta_ocupado_no_se_traba_la_ventana(qapp):
    from deus_machina.nucleo import carga
    from deus_machina.ui import puente
    puente.instalar()
    ocupado, soltar = threading.Event(), threading.Event()

    def _leyendo_un_pdf():
        with carga.candado_pdf:
            ocupado.set()
            soltar.wait(10)

    hilo = threading.Thread(target=_leyendo_un_pdf)
    hilo.start()
    ocupado.wait(5)
    try:
        inicio = time.monotonic()
        assert puente.recolectar_aqui() is False and time.monotonic() - inicio < 0.5
    finally:
        soltar.set()
        hilo.join(10)
    assert puente.recolectar_aqui() is True
