"""Renombrador: nombres, dos fases sin choques y deshacer."""
import os

import pytest

from deus_machina.servicios import renombrar as r


@pytest.fixture
def carpeta(tmp_path):
    for n in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / n).write_text(n, encoding="utf-8")
    return tmp_path


def filas(carpeta):
    return [{'path': str(carpeta / n)} for n in ("a.txt", "b.txt", "c.txt")]


def test_numeracion_al_final(carpeta):
    f = filas(carpeta)
    assert r.calcular_nombres(f, r.OpcionesNombre(base="foto")) == 0
    assert [x['new_name'] for x in f] == ["foto 01.txt", "foto 02.txt", "foto 03.txt"]


def test_letras_al_inicio_sin_espacio(carpeta):
    f = filas(carpeta)
    r.calcular_nombres(f, r.OpcionesNombre(seq_pos=r.AL_INICIO, seq_tipo=r.TIPOS_SECUENCIA[1], espacio=False))
    assert [x['new_name'] for x in f] == ["Aa.txt", "Bb.txt", "Cc.txt"]


def test_sin_numeracion_repite(carpeta):
    f = filas(carpeta)
    assert r.calcular_nombres(f, r.OpcionesNombre(base="igual", secuencia=False)) == 3
    assert all(x['dup'] for x in f)


def test_estilo_no_toca_numeros():
    assert r.aplicar_estilo("video2024final", "Primera Letra Mayúscula") == "Video2024Final"
    assert r.aplicar_estilo("hola MUNDO", "minúsculas") == "hola mundo"


def test_alfa():
    assert [r.number_to_alpha(n) for n in (0, 25, 26, 27)] == ["A", "Z", "AA", "AB"]


def test_limpia_prohibidos():
    assert r.limpiar('a<b>:"/\\|?*c') == "abc"


def test_intercambio_sin_choques(carpeta):
    a, b = str(carpeta / "a.txt"), str(carpeta / "b.txt")
    hechos, errores = r.renombrar_lote([(a, b), (b, a)])
    assert not errores and len(hechos) == 2
    assert (carpeta / "a.txt").read_text(encoding="utf-8") == "b.txt"
    assert (carpeta / "b.txt").read_text(encoding="utf-8") == "a.txt"


def test_nunca_pisa_un_archivo_existente(carpeta):
    a, c = str(carpeta / "a.txt"), str(carpeta / "c.txt")
    hechos, errores = r.renombrar_lote([(a, c)])
    assert not hechos and "ya existe" in errores[0][1]
    assert (carpeta / "a.txt").exists() and (carpeta / "c.txt").read_text(encoding="utf-8") == "c.txt"


def test_renombrar_y_deshacer(carpeta):
    a = str(carpeta / "a.txt")
    nuevo = str(carpeta / "z.txt")
    hechos, errores = r.renombrar([(a, nuevo)])
    assert hechos and not errores and os.path.exists(nuevo)
    datos = r.leer_deshacer()
    assert datos and datos["pares"] == [[nuevo, a]]
    hechos, errores = r.deshacer(datos)
    assert hechos and not errores and os.path.exists(a) and not os.path.exists(nuevo)
    assert r.leer_deshacer() is None


# --- el renombrado que se corta a la mitad -----------------------------------------------------
def test_un_renombrado_cortado_se_recupera_al_abrir(carpeta, monkeypatch):
    """Se va la luz entre la fase 1 y la 2: los archivos quedan con nombre temporal y el diario los devuelve."""
    a, b = str(carpeta / "a.txt"), str(carpeta / "b.txt")
    renombres = []
    real = os.rename

    def _rename(origen, destino):
        if len(renombres) == 3:                 # a y b ya son temporales y a ya llegó a su destino
            raise SystemExit("corte")
        renombres.append((origen, destino))
        real(origen, destino)
    monkeypatch.setattr(r.os, "rename", _rename)
    with pytest.raises(SystemExit):
        r.renombrar([(a, str(carpeta / "uno.txt")), (b, str(carpeta / "dos.txt"))])
    monkeypatch.setattr(r.os, "rename", real)
    assert os.path.exists(r._ruta_diario())
    assert not os.path.exists(b) and any(n.startswith(".dmt_ren_") for n in os.listdir(carpeta))

    recuperados, renombrados = r.recuperar_pendiente()
    assert (recuperados, renombrados) == (1, 1)
    assert os.path.exists(b) and (carpeta / "b.txt").read_text(encoding="utf-8") == "b.txt"
    assert not any(n.startswith(".dmt_ren_") for n in os.listdir(carpeta))
    assert not os.path.exists(r._ruta_diario())
    # El que sí alcanzó a renombrarse se puede deshacer
    datos = r.leer_deshacer()
    assert datos["pares"] == [[str(carpeta / "uno.txt"), a]]
    r.deshacer(datos)
    assert os.path.exists(a)
    assert r.recuperar_pendiente() == (0, 0)


def test_un_renombrado_completo_no_deja_diario(carpeta):
    hechos, errores = r.renombrar([(str(carpeta / "a.txt"), str(carpeta / "z.txt"))])
    assert hechos and not errores and not os.path.exists(r._ruta_diario())
    r.deshacer(r.leer_deshacer())
    assert not os.path.exists(r._ruta_diario())


def test_recuperar_no_pisa_si_el_nombre_original_ya_se_ocupo(carpeta):
    a = str(carpeta / "a.txt")
    tmp = str(carpeta / ".dmt_ren_abc.tmp")
    os.rename(a, tmp)
    (carpeta / "a.txt").write_text("otro", encoding="utf-8")
    r._guardar_diario([(a, tmp, str(carpeta / "z.txt"))])
    assert r.recuperar_pendiente() == (1, 0)
    assert (carpeta / "a.txt").read_text(encoding="utf-8") == "otro"
    assert (carpeta / "a (1).txt").read_text(encoding="utf-8") == "a.txt"


def test_pegar_un_nombre_con_tabuladores_o_renglones(carpeta):
    """Un tabulador (al copiar de Excel) daba un error de Windows que no decía nada."""
    assert r.limpiar("uno\tdos\r\ntres") == "uno dos tres" and r.limpiar("a\x07b<c>") == "abc" and r.limpiar("con espacio ") == "con espacio "
    f = filas(carpeta)[:1]
    r.calcular_nombres(f, r.OpcionesNombre(base=r.limpiar("uno\tdos"), ignorar_original=True, secuencia=False))
    hechos, errores = r.renombrar_lote([(f[0]['path'], str(carpeta / f[0]['new_name']))])
    assert not errores and (carpeta / "uno dos.txt").exists()
