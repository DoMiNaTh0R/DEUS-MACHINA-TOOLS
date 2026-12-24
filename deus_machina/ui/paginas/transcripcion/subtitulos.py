# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Pestaña Subtítulos y Letras: sin bajar el audio ni usar IA."""
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from deus_machina.nucleo import config
from deus_machina.servicios.transcripcion import subs_letras as servicio
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos.listas import dialogo_listas
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.tokens import NARANJA
from deus_machina.ui.widgets.avisos import preguntar, preguntar_tres
from deus_machina.ui.widgets.barra_destino import BarraCarpeta
from deus_machina.ui.widgets.base import alto_fijo, columna, combo, en_widget, etiqueta
from deus_machina.ui.widgets.campo_enlace import CampoEnlace
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.registro import Registro
from deus_machina.ui.widgets.segmentado import Segmentado

MODO_SUBS, MODO_LETRA = "Subtítulos", "Letra de canción"
FORMATOS = (".srt (Subtítulos)", ".vtt (Web Video)", ".txt (Texto Plano)")
LETRA_TXT, LETRA_LRC = "Solo letra (.txt)", "Con tiempos (.lrc)"
# Subtítulos que pintan a cada persona de un color (<font color="…">); se recuerda en config.json
COLORES = {"texto": "Solo texto", "persona": "Persona 1, 2…", "original": "Original"}


class PestanaSubtitulos(QWidget):
    def __init__(self, pagina):
        super().__init__()
        self.pagina = pagina
        self.trabajo = None
        self.memoria = servicio.Memoria()
        self._aid = None
        self.panel = PanelAccion("BUSCAR Y DESCARGAR", self.iniciar, al_saltar=self.detener_pedido, texto_saltar="Detener")
        self.enlace = CampoEnlace("Pega el link aquí (YouTube, YT Music, Spotify...)")
        self.enlace.enviar.connect(self.iniciar)
        self.registro = Registro()

        self.modo = Segmentado([MODO_SUBS, MODO_LETRA], expandir=True, al_cambiar=self._cambio_modo)
        self.c_formato = combo(FORMATOS)
        guardado = config.leer().get("subs_colores")
        self.colores = Segmentado(list(COLORES.values()), COLORES.get(guardado, COLORES["texto"]), expandir=True,
                                  compacto=True, al_cambiar=lambda _v: config.guardar(subs_colores=self._colores_clave()))
        self.letra_fmt = Segmentado([LETRA_TXT, LETRA_LRC], expandir=True, compacto=True)
        self.pila = QStackedWidget()
        self.pila.addWidget(en_widget(columna(etiqueta("Formato", 12, rol="secundario"), self.c_formato,
                                              etiqueta("Colores", 12, rol="secundario"), self.colores, None, espacio=6)))
        self.pila.addWidget(en_widget(columna(etiqueta("Formato", 12, rol="secundario"), self.letra_fmt,
                                              etiqueta("Fuentes: LRCLIB, YouTube Music y otros", 11, rol="terciario"),
                                              None, espacio=6)))
        self.destino = BarraCarpeta("Subtítulos y Letras", servicio.CARPETA_DEFECTO)

        izq = QVBoxLayout()
        izq.setSpacing(10)
        izq.addWidget(self.enlace)
        izq.addWidget(etiqueta("Subtítulos de un video (sin bajar el audio ni usar IA) o letra de una canción. "
                               "YouTube, YouTube Music, Spotify y otras plataformas compatibles.",
                               12, rol="secundario", envolver=True))
        izq.addWidget(self.registro, 1)
        panel = PanelOpciones("Descargar", "download", pagina.m.brillante)
        alto_fijo(self.pila, 128)
        panel.agregar(self.modo, self.pila)
        panel.al_pie(self.destino)
        self.setLayout(dos_columnas(izq, panel))

    def _cambio_modo(self, valor):
        self.pila.setCurrentIndex(1 if valor == MODO_LETRA else 0)

    def _colores_clave(self):
        return next((k for k, v in COLORES.items() if v == self.colores.valor()), "texto")

    def iniciar(self):
        if self.trabajo is not None:
            return
        url = self.enlace.texto()
        if not url:
            self.panel.estado("Pega un enlace primero.", NARANJA)
            return
        fmt = self.c_formato.currentText()
        p = servicio.OpcionesSubs(url=url, modo="letra" if self.modo.valor() == MODO_LETRA else "subs",
                                  formato=".txt" if ".txt" in fmt else ".vtt" if ".vtt" in fmt else ".srt",
                                  colores=self._colores_clave(), con_tiempos=self.letra_fmt.valor() == LETRA_LRC,
                                  destino=self.destino.carpeta())
        trabajo = servicio.TrabajoSubs(p, self.memoria, log=self._log, estado=lambda t, c=None: en_ui(self.panel.estado, t, c),
                                       preguntar=lambda t, x: en_ui_espera(preguntar, self.window(), t, x, tipo="info"),
                                       preguntar_lista=lambda t, x: en_ui_espera(preguntar_tres, self.window(), t, x,
                                                                                 "Toda la lista", "Solo este video", tipo="info"),
                                       elegir_idiomas=lambda *a: en_ui_espera(self._elegir_idiomas, *a))
        self.trabajo = trabajo
        self.enlace.limpiar()               # ya se pasó al hilo
        self.panel.trabajando(True)
        self.panel.estado("Preparando…")
        self._aid = actividad.iniciar(self.pagina.clave, "Subtítulos y letras", url[:70], cancelar=trabajo.pedir_detener)
        en_hilo(self._hilo, trabajo, nombre="dmt_subs_letras")

    def _log(self, mensaje, color=None):
        print(f"[Subtítulos/Letras] {mensaje}")
        en_ui(self.registro.agregar, mensaje, color)

    def _hilo(self, trabajo):
        try:
            trabajo.correr()
        finally:
            en_ui(self._terminado, trabajo)

    def _elegir_idiomas(self, titulo, nota, filas):
        """Devuelve las opciones marcadas, [] si cancela o "letra" para bajar la letra."""
        res, _ = dialogo_listas(
            self.window(), titulo_ventana="Elegir subtítulos", titulo="Elige los subtítulos", subtitulo=titulo,
            texto=nota or "Marca uno o varios idiomas: se guarda un archivo por idioma.",
            secciones=[{"filas": filas, "multiple": True, "minimo": 1, "aviso_minimo": "Marca al menos un idioma.",
                        "rapidos": [("Todos", lambda v: True), ("Ninguno", lambda v: False)],
                        "extra": ("Es una canción: bajar la letra", "letra")}],
            texto_aceptar="DESCARGAR", color=self.pagina.m.relleno)
        if res == "letra":
            return "letra"
        return res[0] if isinstance(res, list) else []

    def _terminado(self, trabajo):
        self.trabajo = None
        self.panel.trabajando(False)
        self.destino.registrar_salida(trabajo.carpeta_salida)
        actividad.terminar(self._aid, "cancelado" if trabajo.detener else "ok", carpeta=trabajo.carpeta_salida)
        self._aid = None

    def detener_pedido(self):
        if self.trabajo is not None:
            self.trabajo.pedir_detener()

    def trabajos_en_curso(self):
        return ["Subtítulos y letras"] if self.trabajo is not None else []

    def detener(self):
        if self.trabajo is not None:
            self.trabajo.detener = True
