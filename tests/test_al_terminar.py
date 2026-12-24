"""Actividad · "Al terminar todo": apagar o suspender la PC, con un minuto para cancelar. Nunca se apaga de verdad aquí."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla


@pytest.fixture
def pagina(qtbot, qapp, monkeypatch):
    from deus_machina.nucleo import energia
    from deus_machina.ui.actividad import actividad
    from deus_machina.ui.paginas import actividad as m
    from deus_machina.ui.tema import motor as tema
    tema.instalar(qapp)
    hechas = []
    monkeypatch.setattr(energia, "ejecutar", hechas.append)            # NUNCA apaga la PC de las pruebas
    monkeypatch.setattr(m, "aviso", lambda texto, *_a, **_k: hechas.append(f"aviso: {texto}"))
    for i in list(actividad.activos):
        actividad.terminar(i)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.hechas = hechas
    yield p
    for i in list(actividad.activos):
        actividad.terminar(i)
    actividad.cambio.disconnect(p._vigilar)
    actividad.cambio.disconnect(p._programar)


def test_sin_nada_trabajando_no_se_puede_pedir(pagina):
    pagina.s_final.fijar("Apagar", emitir=True)
    assert pagina.s_final.valor() == "Nada" and pagina._al_terminar is None and "No hay nada trabajando" in pagina.hechas[-1]


def test_apaga_cuando_termina_todo_despues_de_la_cuenta(pagina, qtbot):
    from deus_machina.nucleo import energia
    from deus_machina.ui.actividad import actividad
    a, b = actividad.iniciar("video", "Uno"), actividad.iniciar("audio", "Dos")
    pagina.s_final.fijar("Apagar", emitir=True)
    assert pagina._al_terminar == energia.APAGAR and not pagina.lbl_final.isHidden()
    actividad.terminar(a)
    assert pagina._cuenta is None                      # todavía queda uno trabajando
    actividad.terminar(b)
    assert pagina._cuenta is not None and "se apagará en 60 s" in pagina._cuenta.lbl.text()
    pagina._cuenta._quedan = 1
    pagina._cuenta._tic()
    assert pagina.hechas == [energia.APAGAR]
    assert pagina.s_final.valor() == "Nada" and pagina._al_terminar is None      # vale una sola vez


def test_cancelar_la_cuenta_no_hace_nada(pagina):
    from deus_machina.ui.actividad import actividad
    a = actividad.iniciar("pdf", "Uno")
    pagina.s_final.fijar("Suspender", emitir=True)
    actividad.terminar(a)
    assert "se suspenderá" in pagina._cuenta.lbl.text()
    pagina._cuenta.cancelar()
    assert pagina.hechas == [] and pagina._al_terminar is None and pagina._cuenta is None
    b = actividad.iniciar("pdf", "Otro")
    actividad.terminar(b)
    assert pagina._cuenta is None                      # ya no estaba pedido


def test_las_funciones_de_energia_existen():
    from deus_machina.nucleo import energia
    assert callable(energia.apagar) and callable(energia.suspender)
    with pytest.raises(KeyError):
        energia.ejecutar("reiniciar")
