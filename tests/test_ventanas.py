"""Actualizador (sin red), Acerca de, Licencias, Documentación, Actividad, Ajustes e Inicio."""
import hashlib
import os
import threading
import time
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QPoint, Qt

from deus_machina import __version__
from deus_machina.nucleo import actualizador, config
from deus_machina.nucleo.datos_licencias import libs_by_group

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

CONTENIDO = b"instalador de prueba " * 1000
NUEVA = "99.0"
FIRMA_NUESTRA = {"estado": "raiz_no_confiable", "huella": next(iter(actualizador._DMT_FIRMAS_CONFIABLES)), "nombre": "Kevin González"}


def _info(contenido=CONTENIDO, **cambios):
    return {"version": NUEVA, "nombre": f"DeusMachinaTools_Setup_v{NUEVA}.exe", "url": "https://ejemplo.invalid/setup.exe",
            "tamano": len(contenido), "sha256": hashlib.sha256(contenido).hexdigest(), "pagina": "https://ejemplo.invalid", **cambios}


class _Respuesta:
    """Lo que devuelve urllib: se lee por bloques y sabe si el servidor aceptó reanudar."""

    def __init__(self, datos, status=200):
        self._datos, self._pos, self.status = datos, 0, status

    def read(self, n):
        bloque = self._datos[self._pos:self._pos + n]
        self._pos += len(bloque)
        return bloque

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def servidor(monkeypatch):
    """urlopen falso: sirve el contenido y respeta Range como GitHub, salvo que se le diga lo contrario."""
    class Servidor:
        contenido = CONTENIDO
        reanuda = True
        peticiones = []

        def urlopen(self, peticion, timeout=None):
            rango = peticion.get_header("Range")
            self.peticiones.append(rango)
            if rango and self.reanuda:
                return _Respuesta(self.contenido[int(rango.split("=")[1].rstrip("-")):], 206)
            return _Respuesta(self.contenido)
    s = Servidor()
    s.peticiones = []
    monkeypatch.setattr(actualizador.urllib.request, "urlopen", s.urlopen)
    return s


@pytest.fixture
def carpeta(monkeypatch, tmp_path):
    destino = tmp_path / "actualizaciones"
    monkeypatch.setattr(actualizador, "carpeta_actualizaciones", lambda: str(destino))
    return destino


def _verificar(info=None, cancelar=None):
    estados = []
    r = actualizador.descargar_y_verificar(info or _info(), cancelar or threading.Event(), lambda t, c=None: estados.append(t), lambda f: None)
    return r, estados


# --- el instalador se descarga y se verifica -----------------------------------------------
def test_version_tupla_ignora_ceros_finales():
    assert actualizador._dmt_version_tupla("v3.1") == (3, 1)
    assert actualizador._dmt_version_tupla("3.1.0.0") == (3, 1)
    assert actualizador._dmt_version_tupla("4.0") > actualizador._dmt_version_tupla("3.9.9")
    assert actualizador._dmt_version_tupla(None) == (0,)


def test_descarga_completa_verificada(servidor, carpeta, monkeypatch):
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: FIRMA_NUESTRA)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: NUEVA)
    (ruta, firma), estados = _verificar()
    with open(ruta, "rb") as f:
        assert f.read() == CONTENIDO
    assert firma is FIRMA_NUESTRA
    assert os.listdir(carpeta) == [os.path.basename(ruta)]      # el .part ya tomó su nombre
    assert "Verificando la firma digital..." in estados


def test_descarga_sigue_donde_quedo(servidor, carpeta, monkeypatch):
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: FIRMA_NUESTRA)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: NUEVA)
    info = _info()
    os.makedirs(carpeta)
    (carpeta / (info["nombre"] + ".part")).write_bytes(CONTENIDO[:5000])
    (ruta, _f), _e = _verificar(info)
    assert servidor.peticiones == ["bytes=5000-"]
    with open(ruta, "rb") as f:
        assert f.read() == CONTENIDO


def test_si_el_servidor_no_reanuda_empieza_de_cero(servidor, carpeta, monkeypatch):
    servidor.reanuda = False
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: FIRMA_NUESTRA)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: NUEVA)
    info = _info()
    os.makedirs(carpeta)
    (carpeta / (info["nombre"] + ".part")).write_bytes(b"x" * 5000)
    (ruta, _f), _e = _verificar(info)
    with open(ruta, "rb") as f:
        assert f.read() == CONTENIDO


def test_cerrar_la_ventana_deja_la_descarga_en_pausa(servidor, carpeta):
    cancelar = threading.Event()
    cancelar.set()
    info = _info()
    with pytest.raises(actualizador.DescargaEnPausa):
        _verificar(info, cancelar)
    assert (carpeta / (info["nombre"] + ".part")).exists()
    assert not (carpeta / info["nombre"]).exists()


def test_descarga_incompleta_no_se_da_por_buena(servidor, carpeta):
    servidor.contenido = CONTENIDO[:1000]
    info = _info()      # dice pesar más de lo que llega
    with pytest.raises(RuntimeError, match="incompleta"):
        _verificar(info)
    assert not (carpeta / info["nombre"]).exists()


def test_huella_distinta_borra_y_no_instala(servidor, carpeta):
    info = _info(sha256="0" * 64)
    with pytest.raises(RuntimeError, match="SHA-256"):
        _verificar(info)
    assert not (carpeta / info["nombre"]).exists()


def test_archivo_sin_firma_real_se_rechaza(servidor, carpeta):
    """Con WinVerifyTrust de verdad: un archivo cualquiera no pasa, aunque su SHA-256 coincida."""
    info = _info()
    with pytest.raises(RuntimeError, match="firma digital"):
        _verificar(info)
    assert not (carpeta / info["nombre"]).exists()


def test_firma_de_otro_certificado_se_rechaza(servidor, carpeta, monkeypatch):
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: {"estado": "valida", "huella": "ABC123", "nombre": "Otro"})
    with pytest.raises(RuntimeError, match="firma digital"):
        _verificar()


def test_firma_del_exe_que_corre_tambien_vale(servidor, carpeta, monkeypatch):
    """Por si el certificado cambia: la huella del .exe instalado cuenta como confiable."""
    otra = {"estado": "valida", "huella": "ABC123", "nombre": "Kevin"}
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: otra)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: NUEVA)
    ruta, firma = actualizador.descargar_y_verificar(_info(), threading.Event(), lambda t, c=None: None, lambda f: None, {"estado": "valida", "huella": "abc123"})
    assert firma is otra and os.path.exists(ruta)


def test_instalador_que_no_es_mas_nuevo_se_rechaza(servidor, carpeta, monkeypatch):
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: FIRMA_NUESTRA)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: __version__)
    info = _info()
    with pytest.raises(RuntimeError, match="no es más nuevo"):
        _verificar(info)
    assert not (carpeta / info["nombre"]).exists()


def test_restos_de_otras_versiones_se_borran(servidor, carpeta, monkeypatch):
    monkeypatch.setattr(actualizador, "_dmt_firma_authenticode", lambda r: FIRMA_NUESTRA)
    monkeypatch.setattr(actualizador, "_dmt_version_archivo", lambda r: NUEVA)
    os.makedirs(carpeta)
    (carpeta / "DeusMachinaTools_Setup_v3.9.exe").write_bytes(b"viejo")
    (carpeta / "DeusMachinaTools_Setup_v3.9.exe.part").write_bytes(b"viejo")
    (ruta, _f), _e = _verificar()
    assert os.listdir(carpeta) == [os.path.basename(ruta)]


def test_firma_real_de_un_ejecutable_ajeno_no_es_nuestra():
    import sys
    base = getattr(sys, "_base_executable", sys.executable)
    firma = actualizador._dmt_firma_authenticode(base)
    assert not actualizador._dmt_firma_es_nuestra(firma)


# --- lo que dice la interfaz y cuándo ofrece la versión nueva ---------------------------------
@pytest.fixture
def ui(qapp, qtbot):
    from deus_machina.ui import puente
    from deus_machina.ui.tema import motor
    puente.instalar()
    motor.instalar(qapp)
    return qtbot


@pytest.fixture
def estado(ui, monkeypatch):
    """El estado es uno solo en toda la app: cada prueba lo deja como al arrancar."""
    from deus_machina.ui import actualizaciones as a
    e = a.estado
    e.ventana, e.info, e.revisado, e.error, e.deno, e.firma = None, None, 0.0, False, None, "pendiente"
    e.revisando, e.descargando, e.dialogo = False, False, None
    config.guardar(upd_info=None, upd_revisado=0, upd_omitir=None, upd_aviso_mostrado=None, upd_pendiente=None, upd_modo=None)
    monkeypatch.setattr(a, "_deno_actualizar_si_hace_falta", lambda: None)
    yield e
    if e.dialogo is not None:
        e.dialogo.close()


def test_estado_textos(estado):
    assert "una vez al día" in estado.texto()[0]
    estado.error = True
    assert "No se pudo conectar" in estado.texto()[0]
    estado.revisado, estado.error = 1_700_000_000.0, False
    assert estado.texto()[0].startswith("Estás al día")
    assert not estado.es_nueva()
    assert estado.texto_boton() == "Buscar actualizaciones"
    estado.info = _info()
    assert estado.es_nueva() and "Nueva versión 99.0" in estado.texto()[0]
    assert estado.texto_boton() == "Descargar e instalar..."
    estado.info = _info(version="1.0")
    assert not estado.es_nueva()


def test_estado_omitida_se_lee_de_la_config(estado):
    estado.info = _info()
    assert not estado.omitida()
    config.guardar(upd_omitir=NUEVA)
    assert estado.omitida() and "(omitida)" in estado.texto()[0]


def test_estado_extra_firma_y_deno(estado):
    assert estado.extra() == ""
    estado.firma, estado.deno = None, "2.1"
    assert estado.extra() == "Ejecución desde el código (.py): sin firma · Deno 2.1"
    estado.firma = FIRMA_NUESTRA
    assert "Ejecutable firmado" in estado.extra()
    estado.firma = {"estado": "alterada", "huella": ""}
    assert "alterada" in estado.extra()


def test_revisar_guarda_y_ofrece_una_sola_vez_por_version(estado, monkeypatch, qtbot):
    from deus_machina.ui import actualizaciones as a
    ofrecidas = []
    monkeypatch.setattr(a, "ofrecer", ofrecidas.append)
    monkeypatch.setattr(a.actualizador, "_dmt_release_app", lambda: _info())
    a.revisar()
    qtbot.waitUntil(lambda: len(ofrecidas) == 1)
    assert config.leer()["upd_info"]["version"] == NUEVA and config.leer()["upd_revisado"] > 0
    a.revisar()
    qtbot.wait(50)
    assert len(ofrecidas) == 1          # el aviso automático no se repite
    a.revisar(manual=True)
    qtbot.waitUntil(lambda: len(ofrecidas) == 2)


def test_revisar_no_ofrece_la_version_omitida(estado, monkeypatch, qtbot):
    from deus_machina.ui import actualizaciones as a
    ofrecidas = []
    monkeypatch.setattr(a, "ofrecer", ofrecidas.append)
    monkeypatch.setattr(a.actualizador, "_dmt_release_app", lambda: _info())
    config.guardar(upd_omitir=NUEVA)
    a.revisar()
    qtbot.wait(50)
    assert not ofrecidas


def test_revisar_sin_red_no_molesta(estado, monkeypatch, qtbot):
    from deus_machina.ui import actualizaciones as a
    ofrecidas = []

    def _falla():
        raise OSError("sin red")
    monkeypatch.setattr(a, "ofrecer", ofrecidas.append)
    monkeypatch.setattr(a.actualizador, "_dmt_release_app", _falla)
    a.revisar()
    qtbot.wait(50)
    assert estado.error and not ofrecidas and not estado.revisando
    assert not config.leer().get("upd_revisado")


def test_revisar_al_dia_borra_instaladores_viejos(estado, monkeypatch, carpeta):
    from deus_machina.ui import actualizaciones as a
    monkeypatch.setattr(a.actualizador, "_dmt_release_app", lambda: _info(version=__version__))
    os.makedirs(carpeta)
    (carpeta / "DeusMachinaTools_Setup_v3.9.exe").write_bytes(b"viejo")
    a.revisar()
    assert not carpeta.exists()


def test_arranque_tras_instalar_limpia_y_avisa(estado, monkeypatch, carpeta, qtbot):
    from deus_machina.ui import actualizaciones as a
    avisos = []
    monkeypatch.setattr(a, "informar", lambda *args: avisos.append(args))
    monkeypatch.setattr(a.QTimer, "singleShot", lambda _ms, fn: fn())
    os.makedirs(carpeta)
    (carpeta / "instalador.exe").write_bytes(b"x")
    config.guardar(upd_pendiente={"version": __version__, "archivo": "instalador.exe"}, upd_revisado=4_000_000_000)
    a.preparar(None)
    a._tarea_inicio()
    qtbot.waitUntil(lambda: bool(avisos))
    assert not carpeta.exists() and config.leer().get("upd_pendiente") is None
    assert __version__ in avisos[0][2]


def test_arranque_sin_instalar_conserva_el_instalador(estado, carpeta):
    from deus_machina.ui import actualizaciones as a
    os.makedirs(carpeta)
    (carpeta / "instalador.exe").write_bytes(b"x")
    config.guardar(upd_pendiente={"version": NUEVA, "archivo": "instalador.exe"}, upd_revisado=4_000_000_000)
    a.preparar(None)
    a._tarea_inicio()
    assert (carpeta / "instalador.exe").exists() and config.leer()["upd_pendiente"]["version"] == NUEVA


def test_preparar_trae_lo_guardado(estado):
    from deus_machina.ui import actualizaciones as a
    config.guardar(upd_info=_info(), upd_revisado=123.0, deno_version="2.5")
    a.preparar(None)
    assert estado.es_nueva() and estado.revisado == 123.0 and estado.deno == "2.5"


# --- el diálogo de actualización ---------------------------------------------------------------
@pytest.fixture
def dialogo(estado, ui, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    estado.info = _info()
    a.ofrecer(estado.info)
    return estado.dialogo       # al cerrarse se destruye solo: lo cierra la limpieza de 'estado'


def test_dialogo_una_sola_ventana_y_recuerda_el_modo(dialogo, estado):
    from deus_machina.ui import actualizaciones as a
    a.ofrecer(estado.info)
    assert estado.dialogo is dialogo and dialogo.isVisible()
    assert dialogo.t_silenciosa.seleccionada() and not dialogo.t_normal.seleccionada()
    dialogo.t_normal.click()
    assert dialogo.modo == "normal" and dialogo.t_normal.seleccionada()


def test_dialogo_omitir(dialogo, estado):
    dialogo._omitir()
    assert config.leer()["upd_omitir"] == NUEVA
    assert estado.dialogo is None


def test_dialogo_textos_largos_no_se_cortan(dialogo):
    alto = dialogo.height()
    dialogo._estado("La huella SHA-256 no coincide con la que publica GitHub. Se borró la descarga y no se instaló nada. " * 3)
    assert dialogo.height() > alto


def test_dialogo_flujo_completo_instala_y_cierra(dialogo, estado, ui, monkeypatch, tmp_path):
    from deus_machina.ui import actualizaciones as a
    instalador = str(tmp_path / "setup.exe")
    lanzados, cierres = [], []
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", lambda *x: (instalador, FIRMA_NUESTRA))
    monkeypatch.setattr(a.actualizador, "lanzar_instalador", lambda *x: lanzados.append(x))
    monkeypatch.setattr(a, "_cerrar_app", lambda: cierres.append(True))
    dialogo.b_si.click()
    ui.waitUntil(lambda: bool(cierres))
    assert lanzados == [(instalador, a.SILENCIOSA)]
    assert config.leer()["upd_pendiente"] == {"version": NUEVA, "archivo": instalador}
    assert config.leer()["upd_modo"] == "silenciosa"
    assert not estado.descargando


def test_dialogo_modo_normal_abre_el_asistente(dialogo, ui, monkeypatch, tmp_path):
    from deus_machina.ui import actualizaciones as a
    lanzados = []
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", lambda *x: (str(tmp_path / "s.exe"), FIRMA_NUESTRA))
    monkeypatch.setattr(a.actualizador, "lanzar_instalador", lambda *x: lanzados.append(x))
    monkeypatch.setattr(a, "_cerrar_app", lambda: None)
    dialogo.t_normal.click()
    dialogo.b_si.click()
    ui.waitUntil(lambda: bool(lanzados))
    assert lanzados[0][1] == ""


def test_dialogo_error_no_instala_y_permite_reintentar(dialogo, estado, ui, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    lanzados = []

    def _falla(*_):
        raise RuntimeError("La huella no coincide.")
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", _falla)
    monkeypatch.setattr(a.actualizador, "lanzar_instalador", lambda *x: lanzados.append(x))
    dialogo.b_si.click()
    ui.waitUntil(lambda: dialogo.b_si.text() == "Reintentar")
    assert "huella" in dialogo.lbl.text() and dialogo.b_si.isEnabled() and not lanzados
    assert not estado.descargando and not config.leer().get("upd_pendiente")


def test_dialogo_uac_cancelado(dialogo, ui, monkeypatch, tmp_path):
    from deus_machina.ui import actualizaciones as a
    cierres = []
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", lambda *x: (str(tmp_path / "s.exe"), FIRMA_NUESTRA))
    monkeypatch.setattr(a.actualizador, "lanzar_instalador", lambda *x: "Cancelaste el permiso de administrador: no se instaló nada.")
    monkeypatch.setattr(a, "_cerrar_app", lambda: cierres.append(True))
    dialogo.b_si.click()
    ui.waitUntil(lambda: dialogo.b_si.text() == "Reintentar")
    assert "Cancelaste" in dialogo.lbl.text() and not cierres and not config.leer().get("upd_pendiente")


def test_dialogo_con_trabajos_en_curso_pregunta_antes(dialogo, estado, ui, monkeypatch, tmp_path):
    from deus_machina.ui import actualizaciones as a

    class Ventana:
        def trabajos_en_curso(self):
            return ["Conversión (3 archivos)"]
    estado.ventana = Ventana()
    preguntas, lanzados = [], []

    def _preguntar(_p, _t, texto, **_k):
        preguntas.append(texto)
        return False
    monkeypatch.setattr(a, "preguntar", _preguntar)
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", lambda *x: (str(tmp_path / "s.exe"), FIRMA_NUESTRA))
    monkeypatch.setattr(a.actualizador, "lanzar_instalador", lambda *x: lanzados.append(x))
    dialogo.b_si.click()
    ui.waitUntil(lambda: dialogo.b_si.text() == "Instalar")
    assert "Conversión (3 archivos)" in preguntas[0] and not lanzados


def test_dialogo_cerrado_durante_la_descarga_la_pausa(dialogo, estado, ui, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    empezo = threading.Event()

    def _descarga(_info, cancelar, *_r):
        empezo.set()
        assert cancelar.wait(5)
        raise actualizador.DescargaEnPausa()
    monkeypatch.setattr(a.actualizador, "descargar_y_verificar", _descarga)
    dialogo.b_si.click()
    assert empezo.wait(5)
    assert estado.trabajos() == ["Descarga de la actualización"]
    assert dialogo.b_no.text() == "Cancelar"
    dialogo.close()
    ui.waitUntil(lambda: not estado.descargando)
    assert estado.dialogo is None and estado.trabajos() == []


# --- Acerca de, Documentación, Licencias -----------------------------------------------------------
@pytest.fixture
def ventana_falsa(ui):
    from PySide6.QtWidgets import QWidget
    w = QWidget()
    ui.addWidget(w)
    return w


def test_acerca_de_muestra_version_y_reacciona(estado, ventana_falsa, ui, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    from deus_machina.ui.dialogos import acerca_de
    monkeypatch.setattr(a, "medir_firma", lambda: None)
    acerca_de.abrir(ventana_falsa)
    d = ventana_falsa._dlg_acerca
    ui.addWidget(d)
    assert d.b_actualizar.text() == "Buscar actualizaciones" and d.isVisible()
    alto = d.height()
    estado.info = _info()
    estado.firma = None
    estado.deno = "2.1"
    a._avisar()
    assert "Nueva versión 99.0" in d.lbl_estado.text() and d.b_actualizar.text() == "Descargar e instalar..."
    assert "Deno 2.1" in d.lbl_extra.text() and d.height() >= alto
    acerca_de.abrir(ventana_falsa)
    assert ventana_falsa._dlg_acerca is d
    d.close()


def test_acerca_de_boton_ocupado_mientras_busca(estado, ventana_falsa, ui, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    from deus_machina.ui.dialogos import acerca_de
    monkeypatch.setattr(a, "medir_firma", lambda: None)
    acerca_de.abrir(ventana_falsa)
    d = ventana_falsa._dlg_acerca
    ui.addWidget(d)
    estado.revisando = True
    a._avisar()
    assert not d.b_actualizar.isEnabled() and d.lbl_estado.text() == "Buscando actualizaciones..."
    estado.revisando = False
    a._avisar()
    assert d.b_actualizar.isEnabled()
    d.close()


def test_documentos_lee_cada_pestana(ui, ventana_falsa):
    from deus_machina.ui.dialogos import documentos
    for pestana in documentos.ARCHIVOS:
        assert "Archivo no encontrado" not in documentos.leer(pestana), pestana
    documentos.abrir(ventana_falsa)
    d = ventana_falsa._dlg_documentos
    ui.addWidget(d)
    assert d.texto.toPlainText() == documentos.leer("Léeme")
    d.tabs.fijar("Términos", emitir=True)
    assert d.texto.toPlainText() == documentos.leer("Términos")
    d.close()


def test_documentos_avisa_si_falta_el_archivo(monkeypatch, tmp_path):
    from deus_machina.ui.dialogos import documentos
    monkeypatch.setattr(documentos, "_ruta", lambda p: str(tmp_path / "no_existe.txt"))
    assert documentos.leer("Léeme").startswith("Archivo no encontrado")


def test_los_documentos_llevan_la_version_de_la_app():
    from deus_machina.nucleo.rutas import resource_path
    from deus_machina.servicios.imagen.quitar_fondo import MODELOS
    textos = {}
    for nombre in ("EULA.txt", "README.txt", "README.md", "THIRD_PARTY_NOTICES.txt"):
        with open(resource_path(os.path.join("imgtype", nombre)), encoding="utf-8") as f:
            textos[nombre] = f.read()
    assert f"\nVERSIÓN: {__version__}\n" in textos["EULA.txt"] and f"\nVERSION: {__version__}\n" in textos["EULA.txt"]
    for nombre in ("README.txt", "README.md"):
        assert f"Versión {__version__}\n" in textos[nombre] and f"Version {__version__}\n" in textos[nombre], nombre
    for modelo in MODELOS.values():             # los modelos que se descargan, nombrados en todos
        clave = modelo["nombre"].split("-")[0]
        assert all(clave in t.lower() for t in textos.values()), clave


def test_licencias_sin_las_librerias_viejas():
    claves = [lib["key"] for libs in libs_by_group.values() for lib in libs]
    assert "pyside6" in claves and "lucide" in claves
    assert "customtkinter" not in claves and "tkinterdnd2" not in claves


def test_licencias_muestra_la_ficha_al_pasar_el_cursor(ui, ventana_falsa):
    from deus_machina.ui.dialogos import licencias
    licencias.abrir(ventana_falsa)
    d = ventana_falsa._dlg_licencias
    ui.addWidget(d)
    assert d.lbl_nombre.text() == "PySide6 (Qt for Python)" and "LGPLv3" in d.ins_licencia.text()
    # La cabecera de un grupo no es elegible; una librería sí
    cabecera = d.lista.item(0)
    assert cabecera.flags() == Qt.ItemFlag.NoItemFlags
    d._entro(cabecera)
    assert d.lista.currentItem() is not cabecera
    otro = next(d.lista.item(i) for i in range(d.lista.count()) if d.lista.item(i).text().strip() == "FFmpeg")
    d._entro(otro)
    assert d.lbl_nombre.text() == "FFmpeg" and d.b_web.isVisibleTo(d)
    d.close()


# --- Actividad ----------------------------------------------------------------------------------------
@pytest.fixture
def actividad_limpia(ui):
    from deus_machina.ui.actividad import actividad
    actividad.activos.clear()
    actividad.recientes.clear()
    yield actividad
    actividad.activos.clear()
    actividad.recientes.clear()


@pytest.fixture
def pag_actividad(actividad_limpia, ui):
    from deus_machina.ui.paginas.actividad import Pagina
    p = Pagina(None)
    ui.addWidget(p)
    p.resize(900, 640)
    p.show()
    ui.waitUntil(p.isVisible)
    return p


def test_actividad_muestra_y_pasa_a_terminado(pag_actividad, actividad_limpia, ui):
    p = pag_actividad
    assert p.pila_curso.currentIndex() == 0 and p.pila_fin.currentIndex() == 0 and not p.b_limpiar.isEnabled()
    i = actividad_limpia.iniciar("video", "Conversión", "3 archivos")
    ui.waitUntil(lambda: p.pila_curso.currentIndex() == 1)
    assert p.m_curso.rowCount() == 1
    actividad_limpia.terminar(i, "ok", "Listo")
    ui.waitUntil(lambda: p.pila_fin.currentIndex() == 1)
    assert p.pila_curso.currentIndex() == 0 and p.m_fin.rowCount() == 1 and p.b_limpiar.isEnabled()
    p.grab()        # se dibuja sin errores con filas de los dos tipos


def test_actividad_avances_seguidos_se_pintan_agrupados(pag_actividad, actividad_limpia, ui):
    p = pag_actividad
    i = actividad_limpia.iniciar("descargas", "Video", "Descarga")
    ui.waitUntil(lambda: p.m_curso.rowCount() == 1)
    reinicios = []
    p.m_curso.modelReset.connect(lambda: reinicios.append(True))
    for k in range(50):
        actividad_limpia.actualizar(i, fraccion=k / 50)
    assert p.m_curso.filas[0]["fraccion"] == 49 / 50      # es la misma fila: el modelo no se reconstruye
    ui.wait(350)
    assert not reinicios


def test_actividad_cancelar_desde_la_fila(pag_actividad, actividad_limpia, ui):
    p = pag_actividad
    cancelados = []
    actividad_limpia.iniciar("video", "Conversión", cancelar=lambda: cancelados.append(True))
    ui.waitUntil(lambda: p.m_curso.rowCount() == 1)
    p.v_curso.doItemsLayout()
    fila = p.v_curso.visualRect(p.m_curso.index(0))
    ui.mouseClick(p.v_curso.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(fila.right() - 30, fila.center().y()))
    assert cancelados == [True]


def test_actividad_clic_fuera_del_boton_no_cancela(pag_actividad, actividad_limpia, ui):
    p = pag_actividad
    cancelados = []
    actividad_limpia.iniciar("video", "Conversión", cancelar=lambda: cancelados.append(True))
    ui.waitUntil(lambda: p.m_curso.rowCount() == 1)
    fila = p.v_curso.visualRect(p.m_curso.index(0))
    ui.mouseClick(p.v_curso.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(fila.left() + 100, fila.center().y()))
    assert not cancelados


def test_actividad_abrir_carpeta_de_lo_terminado(pag_actividad, actividad_limpia, ui, monkeypatch, tmp_path):
    from deus_machina.ui.paginas import actividad as mod
    abiertas = []
    monkeypatch.setattr(mod, "abrir_en_explorador", lambda c, _p=None: abiertas.append(c))
    p = pag_actividad
    i = actividad_limpia.iniciar("audio", "Conversión")
    actividad_limpia.terminar(i, "ok", "Listo", carpeta=str(tmp_path))
    ui.waitUntil(lambda: p.m_fin.rowCount() == 1)
    fila = p.v_fin.visualRect(p.m_fin.index(0))
    ui.mouseClick(p.v_fin.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(fila.right() - 30, fila.center().y()))
    assert abiertas == [str(tmp_path)]


def test_actividad_limpiar(pag_actividad, actividad_limpia, ui):
    p = pag_actividad
    actividad_limpia.terminar(actividad_limpia.iniciar("audio", "Conversión"))
    ui.waitUntil(lambda: p.m_fin.rowCount() == 1)
    p.b_limpiar.click()
    assert p.m_fin.rowCount() == 0 and p.pila_fin.currentIndex() == 0 and not actividad_limpia.recientes


def test_actividad_oculta_no_gasta_y_se_pone_al_dia(actividad_limpia, ui):
    from deus_machina.ui.paginas.actividad import Pagina
    p = Pagina(None)
    ui.addWidget(p)
    actividad_limpia.iniciar("video", "Conversión")
    ui.wait(350)
    assert p.m_curso.rowCount() == 0        # no está a la vista
    p.al_entrar()
    assert p.m_curso.rowCount() == 1


def test_la_x_de_actividad_detiene_todo_el_lote(actividad_limpia, ui):
    """No salta un archivo: el trabajo se detiene y los que seguían ya no se procesan."""
    from deus_machina.ui.paginas.base import ControlLote
    from deus_machina.ui.tema.tokens import MODULOS
    vistos = []
    empezo = threading.Event()

    def trabajar(ruta, ctx):
        vistos.append(ruta)
        empezo.set()
        fin = time.time() + 10
        while not (ctx.saltar or ctx.cortar) and time.time() < fin:
            time.sleep(0.01)
        return False, "Cancelado"

    pagina = MagicMock(clave="video", m=MODULOS["video"])
    c = ControlLote(pagina, "video", MagicMock(btn_saltar=None))
    assert c.arrancar(["a.mp4", "b.mp4", "c.mp4"], trabajar, lista=MagicMock(), mostrar_reporte=False)
    assert empezo.wait(5)
    next(iter(actividad_limpia.activos.values()))["cancelar"]()
    ui.waitUntil(lambda: not actividad_limpia.activos, timeout=8000)
    assert vistos == ["a.mp4"] and actividad_limpia.recientes[0]["estado"] == "cancelado"


# --- Inicio ------------------------------------------------------------------------------------------
class _VentanaInicio:
    def __init__(self):
        self.visitadas = []

    def ir_a(self, clave):
        self.visitadas.append(clave)


@pytest.fixture
def inicio(actividad_limpia, ui):
    from deus_machina.ui.paginas.inicio import Pagina
    p = Pagina(_VentanaInicio())
    ui.addWidget(p)
    p.resize(792, 680)
    p.show()
    ui.waitUntil(p.isVisible)
    return p


def _textos(lay):
    from PySide6.QtWidgets import QLabel
    return [w.text() for w in lay.parentWidget().findChildren(QLabel) if w.text()]


def test_inicio_lo_terminado_y_lo_que_corre(inicio, actividad_limpia, ui):
    assert "Nada trabajando ahora mismo." in _textos(inicio._lay_curso)
    i = actividad_limpia.iniciar("video", "Conversión", "3 archivos")
    ui.waitUntil(lambda: bool(inicio._filas_curso))
    actividad_limpia.terminar(i)
    ui.waitUntil(lambda: bool(inicio._ids_fin))
    assert "Conversión" in _textos(inicio._lay_fin)
    assert not inicio._filas_curso


def test_inicio_avanza_sin_reconstruir_la_fila(inicio, actividad_limpia, ui):
    i = actividad_limpia.iniciar("descargas", "Video", "Descarga")
    ui.waitUntil(lambda: bool(inicio._filas_curso))
    barra_antes, detalle_antes = inicio._filas_curso[i]
    actividad_limpia.actualizar(i, fraccion=0.5, detalle="50 %")
    ui.waitUntil(lambda: barra_antes.value() == 500)
    assert inicio._filas_curso[i][0] is barra_antes and detalle_antes.text() == "50 %"


def test_inicio_un_titulo_larguisimo_no_ensancha_la_pagina(inicio, actividad_limpia, ui):
    minimo = inicio.minimumSizeHint().width()
    i = actividad_limpia.iniciar("descargas", "Título larguísimo de un video de YouTube " * 8, "Detalle también muy largo " * 8)
    ui.waitUntil(lambda: bool(inicio._filas_curso))
    assert inicio.minimumSizeHint().width() <= minimo
    actividad_limpia.terminar(i)
    ui.waitUntil(lambda: bool(inicio._ids_fin))
    assert inicio.minimumSizeHint().width() <= minimo


def test_inicio_oculto_no_gasta(actividad_limpia, ui):
    from deus_machina.ui.paginas.inicio import Pagina
    p = Pagina(_VentanaInicio())
    ui.addWidget(p)
    actividad_limpia.iniciar("video", "Conversión")
    ui.wait(350)
    assert not p._filas_curso
    p.al_entrar()
    assert p._filas_curso


def test_inicio_tarjeta_lleva_a_su_modulo(inicio, ui):
    from deus_machina.ui.paginas.inicio import _TarjetaModulo
    t = inicio.findChildren(_TarjetaModulo)[0]
    ui.mouseClick(t, Qt.MouseButton.LeftButton)
    assert inicio.ventana.visitadas == ["video"]


# --- Ajustes ---------------------------------------------------------------------------------------------
@pytest.fixture
def ajustes(estado, ui, monkeypatch):
    from deus_machina.ui.paginas import ajustes as mod
    monkeypatch.setattr(mod.actualizaciones, "medir_firma", lambda: None)
    p = mod.Pagina(None)
    ui.addWidget(p)
    return p


def test_ajustes_cambiar_tema(ajustes):
    from deus_machina.ui.tema import motor
    ajustes.elegir_tema("Forest Mist")
    assert motor.tema.nombre == "Forest Mist" and config.leer()["theme"] == "Forest Mist"
    ajustes.temas["Deep Ember"].click()
    assert motor.tema.nombre == "Deep Ember"
    ajustes.grab()
    motor.aplicar("Cyberpunk City")


def test_ajustes_estan_todos_los_temas(ajustes):
    from deus_machina.ui.tema.tokens import TEMAS
    assert set(ajustes.temas) == set(TEMAS) and len(TEMAS) == 19


def test_ajustes_gpu_en_segundo_plano(ajustes, ui, monkeypatch):
    from deus_machina.ui.paginas import ajustes as mod
    monkeypatch.setattr(mod, "analizar_gpu", lambda **_: (True, "RTX 4060 (DETECTADA)", "#2cc985"))
    monkeypatch.setattr(mod, "_nvml_info", lambda: ("RTX 4060", (8, 9)))
    monkeypatch.setattr(mod, "cuda_del_driver", lambda: (12, 9))
    ajustes.al_entrar()
    ui.waitUntil(lambda: "RTX 4060" in ajustes.lbl_gpu.text())
    assert ajustes.lbl_gpu_detalle.text() == "El driver admite hasta CUDA 12.9 · capacidad de cómputo 8.9"


def test_ajustes_sin_gpu(ajustes, ui, monkeypatch):
    from deus_machina.ui.paginas import ajustes as mod
    monkeypatch.setattr(mod, "analizar_gpu", lambda **_: (False, "NO DETECTADA", "#c92c2c"))
    monkeypatch.setattr(mod, "_nvml_info", lambda: (None, None))
    monkeypatch.setattr(mod, "cuda_del_driver", lambda: None)
    ajustes.al_entrar()
    ui.waitUntil(lambda: ajustes.lbl_gpu.text() == "NO DETECTADA")
    assert "usan la CPU" in ajustes.lbl_gpu_detalle.text()


def test_ajustes_actualizaciones_reaccionan(ajustes, estado):
    from deus_machina.ui import actualizaciones as a
    assert ajustes.b_upd.text().strip() == "Buscar actualizaciones"
    estado.info = _info()
    a._avisar()
    assert "Nueva versión 99.0" in ajustes.lbl_upd.text() and ajustes.b_upd.text().strip() == "Descargar e instalar..."
    estado.descargando = True
    a._avisar()
    assert not ajustes.b_upd.isEnabled()


def test_ajustes_carpetas(ajustes, monkeypatch, tmp_path):
    from deus_machina.ui.paginas import ajustes as mod
    abiertas = []
    monkeypatch.setattr(mod, "abrir_en_explorador", lambda c, _p=None: abiertas.append(c))
    ajustes.carpeta_datos = str(tmp_path / "datos")
    ajustes.abrir_datos()
    ajustes.abrir_registros()
    assert abiertas == [str(tmp_path / "datos"), str(tmp_path / "datos" / "logs")]
    assert os.path.isdir(abiertas[1])


def test_ajustes_descargas_se_guardan_y_se_recargan(ajustes):
    from deus_machina.servicios.descargas import preferencias
    from deus_machina.servicios.descargas.ytdlp import YT_CODECS
    panel = ajustes.config_descargas
    h265 = YT_CODECS["h265"]
    panel.codec._pulsado(h265)
    assert preferencias.leer().codec == "h265"
    # Cambia desde otra ventana mientras esta no se ve
    p = preferencias.leer()
    p.codec, p.letras, p.avisar_spotify = "h264", True, False
    preferencias.guardar(p)
    guardado = dict(config.leer())
    panel.recargar()
    assert panel.codec.valor() == YT_CODECS["h264"]
    assert panel.letras.isChecked() and not panel.spotify.isChecked()
    assert panel.letras._pos == 1.0 and panel.spotify._pos == 0.0
    assert config.leer() == guardado        # recargar no escribe nada
    assert p.resumen() == panel.lbl_resumen.text()


# --- la ventana completa ---------------------------------------------------------------------------------
@pytest.fixture
def ventana(estado, actividad_limpia, ui, monkeypatch):
    from deus_machina.ui import ventana as mod
    monkeypatch.setattr(mod.QTimer, "singleShot", lambda *_a: None)     # sin revisar GitHub de verdad
    monkeypatch.setattr(mod, "salir_ya", lambda _c=0: None)
    v = mod.VentanaPrincipal()
    v._cierre_forzado = True        # al limpiar no debe preguntar nada
    ui.addWidget(v)
    yield v
    estado.ventana = None


def test_ventana_sin_paginas_pendientes(ventana):
    from deus_machina.ui.ventana import PAGINAS
    for clave in PAGINAS:
        ventana.ir_a(clave)
        assert ventana.pila.currentWidget().clave == clave
        assert ventana._actual == clave


def _atajo(ventana, tecla):
    from PySide6.QtGui import QKeySequence, QShortcut
    return next(a for a in ventana.findChildren(QShortcut) if a.key() == QKeySequence(tecla))


def test_ventana_atajos(ventana):
    ventana.ir_a("ajustes")
    _atajo(ventana, "Esc").activated.emit()
    assert ventana._actual == "inicio"
    _atajo(ventana, "Ctrl+1").activated.emit()
    assert ventana._actual == "video"
    _atajo(ventana, "Ctrl+9").activated.emit()
    assert ventana._actual == "descargas"
    _atajo(ventana, "Ctrl+0").activated.emit()
    assert ventana._actual == "inicio"


def test_ventana_acerca_de_avisa_si_hay_version_nueva(ventana, estado, monkeypatch):
    from deus_machina.ui import actualizaciones as a
    assert estado.ventana is ventana
    assert ventana.lateral.b_acerca.toolTip() == "Acerca de…"
    estado.info = _info()
    a._avisar()
    assert "versión nueva" in ventana.lateral.b_acerca.toolTip()
    config.guardar(upd_omitir=NUEVA)        # omitida: ya no insiste
    a._avisar()
    assert ventana.lateral.b_acerca.toolTip() == "Acerca de…"


def test_ventana_cuenta_la_descarga_de_la_actualizacion(ventana, estado):
    assert ventana.trabajos_en_curso() == []
    estado.descargando = True
    assert ventana.trabajos_en_curso() == ["Descarga de la actualización"]


def test_ventana_gpu_en_el_chip(ventana):
    ventana.lateral.fijar_gpu("NVIDIA GeForce RTX 4060", (12, 9))
    assert ventana.lateral.lbl_gpu.text() == "RTX 4060"
    assert ventana.lateral.lbl_gpu.toolTip() == "NVIDIA GeForce RTX 4060 · el driver admite hasta CUDA 12.9"
    ventana.lateral.fijar_gpu("NVIDIA GeForce RTX 4060", None)
    assert ventana.lateral.lbl_gpu.toolTip() == "NVIDIA GeForce RTX 4060"
    ventana.lateral.fijar_gpu(None)
    assert ventana.lateral.lbl_gpu.text() == "Sin GPU NVIDIA"


def test_menus_de_qt_en_espanol(qapp):
    """El clic derecho de los campos de texto lo dibuja Qt: sin esto saldría en inglés."""
    from PySide6.QtCore import QCoreApplication

    from deus_machina.ui.app import qt_en_espanol
    traductor = qt_en_espanol(qapp)
    assert traductor is not None
    assert QCoreApplication.translate("QLineEdit", "&Copy") == "&Copiar"
    qapp.removeTranslator(traductor)


def test_ventana_contadores_de_la_barra(ventana, actividad_limpia):
    i = actividad_limpia.iniciar("video", "Conversión")
    actividad_limpia.iniciar("video", "Otra")
    actividad_limpia.iniciar("ocr", "Extracción")
    assert ventana.lateral._items["video"]._badge == 2
    assert ventana.lateral._items["ocr"]._badge == 1
    assert ventana.lateral._items["actividad"]._badge == 3
    actividad_limpia.terminar(i)
    assert ventana.lateral._items["video"]._badge == 1
