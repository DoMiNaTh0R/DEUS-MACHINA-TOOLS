# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Actualizaciones de la app. Se revisa en segundo plano como máximo una vez al día (y con el botón de
Acerca de); sin red, no hace nada. Si hay versión nueva: aviso discreto en la barra lateral y UN diálogo
por versión. El instalador se descarga (reanudable), se comprueban tamaño, SHA-256 de GitHub, firma
Authenticode con el certificado de la app y que sea más nuevo; solo entonces se ejecuta.
"""
import datetime
import shutil
import sys
import threading
import time
import webbrowser

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from deus_machina import __version__
from deus_machina.nucleo import actualizador, config
from deus_machina.nucleo.deno import _deno_actualizar_si_hace_falta
from deus_machina.nucleo.rutas import _is_frozen_build
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.tokens import MARCA, ROJO_TEXTO
from deus_machina.ui.widgets.avisos import informar, preguntar
from deus_machina.ui.widgets.base import (Ventanita, ajustar_alto, barra, boton, boton_primario, color_etiqueta, etiqueta, etiqueta_marca,
                                          fijar_barra)
from deus_machina.ui.widgets.tarjeta_opcion import TarjetaOpcion

SILENCIOSA = "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RELANZAR=1"
ANCHO_DIALOGO = 500


class _Estado(QObject):
    cambio = Signal()

    def __init__(self):
        super().__init__()
        self.ventana = None
        self.info = None
        self.revisado = 0.0
        self.error = False
        self.deno = None
        self.firma = "pendiente"    # "pendiente" | None (desde el código) | dict de la firma
        self.revisando = False
        self.descargando = False
        self.dialogo = None

    def es_nueva(self, info=None):
        info = info if info is not None else self.info
        return bool(info) and actualizador._dmt_version_tupla(info.get("version")) > actualizador._dmt_version_tupla(__version__)

    def omitida(self):
        return self.es_nueva() and config.leer().get("upd_omitir") == self.info.get("version")

    def ocupado(self):
        return self.revisando or self.descargando

    def texto(self):
        """(lo que dice la sección de actualizaciones, color)."""
        if self.revisando:
            return "Buscando actualizaciones...", None
        if self.es_nueva():
            return f"Nueva versión {self.info['version']} disponible" + (" (omitida)" if self.omitida() else ""), MARCA
        if self.revisado:
            cuando = datetime.datetime.fromtimestamp(self.revisado)
            dia = "hoy" if cuando.date() == datetime.date.today() else cuando.strftime("%d/%m/%Y")
            texto = f"Estás al día · revisado {dia} {cuando.strftime('%H:%M')}"
            return texto + ("\n(la última búsqueda no pudo conectar con GitHub)" if self.error else ""), None
        if self.error:
            return "No se pudo conectar con GitHub para buscar actualizaciones.", None
        return "Las actualizaciones se buscan solas una vez al día.", None

    def extra(self):
        """La firma del ejecutable y la versión de Deno."""
        partes = []
        if self.firma == "pendiente":
            pass
        elif self.firma is None:
            partes.append("Ejecución desde el código (.py): sin firma")
        elif actualizador._dmt_firma_es_nuestra(self.firma):
            partes.append(f"Ejecutable firmado ✓ {self.firma.get('nombre') or ''}".strip())
        else:
            partes.append(f"Firma del ejecutable: {self.firma.get('estado', 'error')}")
        if self.deno:
            partes.append(f"Deno {self.deno}")
        return " · ".join(partes)

    def texto_boton(self):
        return "Descargar e instalar..." if self.es_nueva() else "Buscar actualizaciones"

    def trabajos(self):
        return ["Descarga de la actualización"] if self.descargando else []


estado = _Estado()


def _avisar():
    estado.cambio.emit()


def medir_firma():
    """Firma del .exe que está corriendo (se muestra en Acerca de)."""
    if not _is_frozen_build():
        estado.firma = None
    else:
        try:
            estado.firma = actualizador._dmt_firma_authenticode(sys.executable)
        except Exception as e:
            estado.firma = {"estado": "error", "huella": "", "nombre": str(e)}
    en_ui(_avisar)


def _terminar_pendiente(pendiente):
    """Primer arranque tras instalar una actualización: borra el instalador y avisa una vez."""
    if actualizador._dmt_version_tupla(__version__) < actualizador._dmt_version_tupla(pendiente.get("version")):
        return      # no se llegó a instalar: el instalador se conserva para reintentar
    shutil.rmtree(actualizador.carpeta_actualizaciones(), ignore_errors=True)
    config.guardar(upd_pendiente=None)
    medir_firma()
    if not _is_frozen_build():
        texto_firma = ""
    elif actualizador._dmt_firma_es_nuestra(estado.firma or {}):
        texto_firma = f"\n\nFirma digital del programa verificada: {estado.firma.get('nombre') or 'Kevin González'}."
    else:
        texto_firma = (f"\n\nLa firma digital del programa instalado no es válida ({(estado.firma or {}).get('estado', 'error')}). "
                       "Reinstálalo desde la página oficial de GitHub.")

    def _mostrar():
        QTimer.singleShot(2500, lambda: informar(estado.ventana, "Actualización completada",
                                                 f"DEUS MACHINA | TOOLS se actualizó a la versión {__version__}.{texto_firma}", "ok"))
    en_ui(_mostrar)


def preparar(ventana):
    """Al crear la ventana: lo guardado de la última revisión, para que Acerca de y Ajustes ya lo tengan."""
    cfg = config.leer()
    estado.ventana = ventana
    estado.info = cfg.get("upd_info") if isinstance(cfg.get("upd_info"), dict) else None
    estado.revisado = float(cfg.get("upd_revisado") or 0)
    estado.deno = cfg.get("deno_version")


def _tarea_inicio():
    pendiente = config.leer().get("upd_pendiente")
    if isinstance(pendiente, dict):
        _terminar_pendiente(pendiente)
    if time.time() - estado.revisado >= actualizador._DMT_UPDATE_INTERVALO:
        revisar(manual=False)


def revisar_al_arrancar():
    en_hilo(_tarea_inicio, nombre="dmt_actualizaciones")


def revisar(manual=False):
    """Hilo: consulta GitHub (app) y pone al día Deno. manual=True: botón de Acerca de."""
    if estado.revisando:
        return
    estado.revisando = True
    try:
        if manual:
            en_ui(_avisar)
        ok = False
        info = None
        try:
            info = actualizador._dmt_release_app()
            ahora = time.time()
            estado.info, estado.revisado, estado.error = info, ahora, False
            config.guardar(upd_info=info, upd_revisado=ahora)
            ok = True
        except Exception as e:
            print(f"[Actualizaciones] No se pudo consultar GitHub: {e}")
            estado.error = True
        try:
            deno = _deno_actualizar_si_hace_falta()
            if deno:
                estado.deno = deno["version"]
                config.guardar(deno_version=deno["version"])
        except Exception as e:
            print(f"[Deno] No se pudo revisar o actualizar: {e}")
        if ok and estado.es_nueva(info):
            cfg = config.leer()
            if manual or (cfg.get("upd_omitir") != info["version"] and cfg.get("upd_aviso_mostrado") != info["version"]):
                config.guardar(upd_aviso_mostrado=info["version"])
                en_ui(ofrecer, info)
        elif ok and not estado.descargando:
            # Al día: no hace falta guardar instaladores a medias de versiones viejas
            shutil.rmtree(actualizador.carpeta_actualizaciones(), ignore_errors=True)
    finally:
        estado.revisando = False
        en_ui(_avisar)


def boton_pulsado():
    if estado.es_nueva():
        ofrecer(estado.info)
    else:
        en_hilo(revisar, True, nombre="dmt_actualizaciones")


def ofrecer(info):
    if estado.dialogo is None:
        estado.dialogo = _DialogoActualizacion(estado.ventana, info)
    estado.dialogo.show()
    estado.dialogo.raise_()
    estado.dialogo.activateWindow()


class _DialogoActualizacion(Ventanita):
    """Versión nueva, modo de instalación y descarga verificada. Cerrarlo deja la descarga en pausa."""

    def __init__(self, parent, info):
        super().__init__(parent)
        self.info = info
        self.cancelar = threading.Event()
        self.setWindowTitle("Actualización disponible")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.modo = config.leer().get("upd_modo") or "silenciosa"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(6)
        lay.addWidget(etiqueta_marca(f"Nueva versión {info['version']}", 20, color=MARCA))
        tam = f" · descarga de {info['tamano'] / 1048576:,.0f} MB" if info.get("tamano") else ""
        lay.addWidget(etiqueta(f"Tienes la versión {__version__}{tam}.", 12, rol="secundario"))
        pagina = info.get("pagina") or f"https://github.com/{actualizador._DMT_REPO_GITHUB}/releases"
        lay.addWidget(boton("Ver las novedades en GitHub", "ghost", "externo", alto=28, al_pulsar=lambda: webbrowser.open(pagina)))
        lay.addSpacing(6)
        self.t_silenciosa = TarjetaOpcion("silenciosa", "Silenciosa", "Sin preguntas: solo se ve el avance y la app vuelve a abrirse sola",
                                          "#1c7a55", MARCA, "rayo")
        self.t_normal = TarjetaOpcion("normal", "Normal", "El asistente del instalador de siempre", "#1c7a55", MARCA, "capas")
        for t in (self.t_silenciosa, self.t_normal):
            t.elegida.connect(self._elegir)
            lay.addWidget(t)
        self._elegir(self.modo)
        lay.addSpacing(4)
        lay.addWidget(etiqueta("Antes de instalar se comprueban la huella SHA-256 que publica GitHub y la firma digital "
                               "del instalador (la misma que la de este programa).", 11, rol="terciario", envolver=True))
        self.barra = barra(0, 6)
        self.barra.hide()
        lay.addWidget(self.barra)
        self.lbl = etiqueta("", 12, rol="secundario", envolver=True)
        lay.addWidget(self.lbl)
        lay.addSpacing(4)
        pie = QHBoxLayout()
        pie.setSpacing(8)
        self.b_omitir = boton("Omitir esta versión", "ghost", alto=34, al_pulsar=self._omitir)
        self.b_no = boton("Ahora no", "normal", alto=34, al_pulsar=self.close)
        self.b_si = boton_primario("Descargar e instalar", alto=34, al_pulsar=self._empezar)
        pie.addWidget(self.b_omitir)
        pie.addStretch(1)
        pie.addWidget(self.b_no)
        pie.addWidget(self.b_si)
        lay.addLayout(pie)
        ajustar_alto(self, ANCHO_DIALOGO)

    def _elegir(self, modo):
        self.modo = modo
        self.t_silenciosa.fijar(seleccionada=modo == "silenciosa")
        self.t_normal.fijar(seleccionada=modo == "normal")

    def closeEvent(self, ev):
        self.cancelar.set()
        estado.dialogo = None
        self.deleteLater()
        super().closeEvent(ev)

    def _omitir(self):
        config.guardar(upd_omitir=self.info["version"])
        _avisar()
        self.close()

    def _espera(self, descargando):
        for w in (self.t_silenciosa, self.t_normal):
            w.fijar(atenuada=descargando and not w.seleccionada())
        self.b_si.setEnabled(not descargando)
        self.b_omitir.setEnabled(not descargando)
        self.b_no.setText("Cancelar" if descargando else "Ahora no")

    def _estado(self, texto, color=None):
        self.lbl.setText(texto)
        color_etiqueta(self.lbl, color)
        ajustar_alto(self, ANCHO_DIALOGO)     # un error largo ocupa más líneas

    def _empezar(self):
        if estado.descargando:
            return
        config.guardar(upd_modo=self.modo)
        self.cancelar.clear()
        self.barra.show()
        self._estado("Preparando la descarga...")
        self._espera(True)
        estado.descargando = True
        _avisar()
        en_hilo(self._descargar, self.modo, nombre="dmt_actualizacion")

    def _descargar(self, modo):
        """Hilo. No ejecuta nada si algo falla."""
        firma_propia = estado.firma if isinstance(estado.firma, dict) else None
        try:
            final, firma = actualizador.descargar_y_verificar(
                self.info, self.cancelar, lambda t, c=None: en_ui(self._seguro, self._estado, t, c),
                lambda f: en_ui(self._seguro, fijar_barra, self.barra, f), firma_propia)
            en_ui(self._seguro, self._estado, f"Verificado: firmado por {firma.get('nombre') or 'Kevin González'}.", MARCA)
            en_ui(self._seguro, self._instalar, final, modo)
        except actualizador.DescargaEnPausa:
            print("[Actualizaciones] Descarga en pausa; se reanuda donde quedó.")
        except Exception as e:
            print(f"[Actualizaciones] {e}")
            en_ui(self._seguro, self._fallo, str(e))
        finally:
            estado.descargando = False
            en_ui(_avisar)

    def _seguro(self, fn, *args):
        """El diálogo puede cerrarse mientras el hilo sigue."""
        if estado.dialogo is self:
            fn(*args)

    def _fallo(self, texto):
        self.barra.hide()
        self._estado(texto, ROJO_TEXTO)
        self._espera(False)
        self.b_si.setText("Reintentar")

    def _instalar(self, instalador, modo):
        """Confirma si hay trabajos en curso y lanza el instalador."""
        ventana = estado.ventana
        activos = ventana.trabajos_en_curso() if ventana is not None else []
        if activos:
            lista = "\n".join(f"• {a}" for a in activos)
            if not preguntar(self, "Instalar actualización", f"Para instalar se cerrará la app y se cancelará:\n\n{lista}\n\n¿Instalar ahora?",
                             si="Instalar", no="Todavía no", no_por_defecto=True):
                self._espera(False)
                self.b_si.setText("Instalar")
                self._estado("Listo para instalar cuando quieras (ya está verificado).", None)
                return
        self._estado("Esperando el permiso de administrador de Windows...", "#f1c40f")
        en_hilo(self._lanzar, instalador, SILENCIOSA if modo == "silenciosa" else "", nombre="dmt_instalador")

    def _lanzar(self, instalador, parametros):
        """Si arranca, la app se cierra para que se pueda instalar."""
        problema = actualizador.lanzar_instalador(instalador, parametros)
        if problema:
            en_ui(self._seguro, self._fallo, problema)
            return
        config.guardar(upd_pendiente={"version": self.info["version"], "archivo": instalador})
        print(f"[Actualizaciones] Instalador {self.info['version']} lanzado ({parametros or 'normal'}); cerrando la app.")
        en_ui(_cerrar_app)


def _cerrar_app():
    if estado.ventana is not None:
        estado.ventana._cierre_forzado = True
        estado.ventana.close()
