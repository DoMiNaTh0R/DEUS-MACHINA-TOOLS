"""Librerías bajo demanda: nucleo/carga.py."""
import importlib
import sys
import threading
import time

from deus_machina.nucleo.carga import Perezoso, disponible

NOMBRE = "modulo_lento_dmt"


def _esperar_a_que_empiece():
    fin = time.time() + 5
    while NOMBRE not in sys.modules and time.time() < fin:
        time.sleep(0.002)


def test_no_usa_un_modulo_a_medio_importar(tmp_path, monkeypatch):
    """Al entrar a Descargas se precarga yt-dlp: una descarga inmediata no debe tomarlo a medias."""
    (tmp_path / f"{NOMBRE}.py").write_text("import time\ntime.sleep(0.4)\nvalor = 42\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    hilo = threading.Thread(target=importlib.import_module, args=(NOMBRE,))
    hilo.start()
    _esperar_a_que_empiece()
    assert sys.modules[NOMBRE].__spec__._initializing       # de verdad está a medias
    try:
        assert Perezoso(NOMBRE).valor == 42
    finally:
        hilo.join()
        sys.modules.pop(NOMBRE, None)


def test_atributo_de_un_modulo_a_medio_importar(tmp_path, monkeypatch):
    (tmp_path / f"{NOMBRE}.py").write_text("import time\ntime.sleep(0.4)\ndef doble(x):\n    return x * 2\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    hilo = threading.Thread(target=importlib.import_module, args=(NOMBRE,))
    hilo.start()
    _esperar_a_que_empiece()
    try:
        assert Perezoso(NOMBRE, "doble")(21) == 42
    finally:
        hilo.join()
        sys.modules.pop(NOMBRE, None)


def test_cargador_propio_se_usa_si_no_esta_cargado():
    llamadas = []
    modulo = type(sys)("modulo_con_cargador_dmt")
    modulo.valor = 7

    def cargador():
        llamadas.append(True)
        sys.modules["modulo_con_cargador_dmt"] = modulo
        return modulo
    p = Perezoso("modulo_con_cargador_dmt", cargador=cargador)
    try:
        assert p.valor == 7 and p.valor == 7
        assert llamadas == [True]       # la segunda vez ya está en sys.modules
    finally:
        sys.modules.pop("modulo_con_cargador_dmt", None)


def test_sigue_a_la_copia_nueva_si_se_vuelve_a_importar():
    """yt-dlp actualizado en caliente: todos pasan a usar la copia nueva sin avisarles."""
    viejo, nuevo = type(sys)("modulo_vivo_dmt"), type(sys)("modulo_vivo_dmt")
    viejo.version, nuevo.version = 1, 2
    p = Perezoso("modulo_vivo_dmt")
    sys.modules["modulo_vivo_dmt"] = viejo
    try:
        assert p.version == 1
        sys.modules["modulo_vivo_dmt"] = nuevo
        assert p.version == 2
    finally:
        sys.modules.pop("modulo_vivo_dmt", None)


def test_disponible_no_revienta_si_falta():
    assert not disponible(Perezoso("modulo_que_no_existe_dmt"))
    assert disponible(Perezoso("json"))
