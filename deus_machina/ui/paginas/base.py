# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Plantillas de las pantallas: cabecera común y, para los módulos por lotes, el trabajo completo."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from deus_machina.nucleo.trabajos import LoteTrabajo
from deus_machina.servicios.lotes import Contexto, correr_lote, resumen_final
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos.pistas import elegir_pistas_audio, elegir_pistas_subs_video
from deus_machina.ui.dialogos.resumen import mostrar_resumen
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.motor import t
from deus_machina.ui.tema.escala import px
from deus_machina.ui.tema.tokens import MARCA, MODULOS, NARANJA, mezcla, para_blanco
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.base import alto_fijo, cuadro_icono, etiqueta, etiqueta_marca, poner_acento, poner_tema
from deus_machina.ui.widgets.panel_accion import PanelAccion


class BandaCabecera(QFrame):
    """
    La parte de arriba de cada pantalla: su color, su icono y su título, de lado a lado.

    En los temas oscuros el color va translúcido sobre el fondo. En los claros eso lo ensuciaba (azul sobre durazno da
    gris) y el título se perdía: ahí el color va puro, con el icono y las letras en blanco, y pasando el texto se funde
    con el tema por debajo de los botones de la derecha.
    """

    def __init__(self, m, titulo, subtitulo, extras=()):
        super().__init__()
        self._relleno = m.relleno
        self._puro = para_blanco(m.relleno)
        self._extras = tuple(extras)
        alto_fijo(self, 78)
        h = QHBoxLayout(self)
        h.setContentsMargins(28, 0, 28, 0)
        h.setSpacing(14)
        h.addWidget(cuadro_icono(m.icono, m.relleno, m.brillante, 48, 13, en_claro="velo"))
        tx = QVBoxLayout()
        tx.setSpacing(1)
        tx.addStretch(1)
        self.lbl_titulo = etiqueta_marca(titulo, 22, color=lambda: "#ffffff" if t().claro else m.brillante,
                                         recortar=Qt.TextElideMode.ElideRight)
        self.lbl_subtitulo = etiqueta(subtitulo, 12, rol="secundario", color=lambda: "#ffffff" if t().claro else None,
                                      recortar=Qt.TextElideMode.ElideRight)
        tx.addWidget(self.lbl_titulo)
        tx.addWidget(self.lbl_subtitulo)
        tx.addStretch(1)
        h.addLayout(tx, 1)
        for e in extras:
            h.addWidget(e, alignment=Qt.AlignmentFlag.AlignVCenter)

    def event(self, ev):
        # Al cambiar un texto, Qt solo repinta ese pedazo; el color depende de dónde acaban todos: se repinta entera
        if ev.type() == QEvent.Type.LayoutRequest:
            self.update()
        return super().event(ev)

    def paintEvent(self, _ev):
        tk = t()
        p = QPainter(self)
        degradado = QLinearGradient(0, 0, self.width(), 0)
        for parada, color, opacidad in (self._paradas_claro() if tk.claro else
                                        ((0.0, self._relleno, 0.46), (0.55, self._relleno, 0.14), (1.0, self._relleno, 0.0))):
            c = QColor(color)
            c.setAlphaF(opacidad)
            degradado.setColorAt(parada, c)
        p.fillRect(self.rect(), degradado)
        p.setPen(QColor(tk.borde))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        p.end()

    def _paradas_claro(self):
        """Color puro hasta donde acaba el texto (también el suelto de la derecha, que va en blanco) y de ahí se desvanece."""
        ancho = max(1, self.width())
        extras = [e for e in self._extras if not e.isHidden()]
        sueltos = [e for e in extras if isinstance(e, QLabel)]
        texto = max(l.x() + min(l.width(), l.sizeHint().width()) for l in (self.lbl_titulo, self.lbl_subtitulo, *sueltos))
        texto = min(texto + px(10), ancho)
        # Con botones a la derecha el color se apaga un poco antes de la orilla; sin ellos, llega hasta el final
        fin = ancho if sueltos or not extras else texto + (ancho - texto) * 0.85
        yield 0.0, mezcla(self._puro, "#000000", 0.10), 1.0
        for avance, opacidad in ((0.0, 1.0), (0.25, 0.80), (0.5, 0.44), (0.75, 0.15), (1.0, 0.0)):      # se apaga suave, sin orilla
            yield min(1.0, (texto + (fin - texto) * avance) / ancho), self._puro, opacidad


class Pagina(QWidget):
    clave = ""                  # módulo (ui/tema/tokens.py)
    extensiones = frozenset()   # lo que acepta la herramienta que está en pantalla

    @property
    def extensiones_soltar(self):
        """Lo que se puede soltar aquí sin que la ventana pregunte a dónde va (la página puede acomodarse sola)."""
        return self.extensiones

    def elegir_herramienta(self, nombre):
        """
        Pone en pantalla esa herramienta del módulo (las de HERRAMIENTAS en el archivo de cada página: nombre y qué
        archivos acepta). False si ahora no se puede cambiar porque está trabajando.
        """
        if not self.tabs.isEnabled():
            return False
        self.tabs.fijar(nombre, emitir=True)
        return True

    def __init__(self, ventana):
        super().__init__()
        self.ventana = ventana
        self.m = MODULOS.get(self.clave)
        poner_tema(self)
        if self.m:
            poner_acento(self, self.m.relleno, self.m.brillante)

    # --- lo que la ventana le pide a cada página ---------------------------------
    def al_entrar(self):
        """Se muestra en pantalla: buen momento para adelantar lo que va a necesitar."""

    def recibir_archivos(self, rutas):
        """Soltaron archivos en la ventana o se eligió este módulo para ellos."""

    def buscar_archivos(self):
        """Ctrl+O."""

    def trabajos_en_curso(self):
        """Para avisar antes de cerrar la app."""
        return []

    def detener_todo(self):
        """La app se cierra: que no quede nada corriendo."""

    espera_al_cerrar = 2.5      # segundos que la ventana espera a hilos_en_curso() antes de salir

    def hilos_en_curso(self):
        """Los hilos que, ya detenidos, necesitan un momento para borrar lo que dejaron a medias."""
        return []

    # --- piezas comunes ----------------------------------------------------------
    def armar(self, subtitulo=None, extras=(), titulo=None, margenes=(28, 16, 28, 14), espacio=12):
        """La banda de arriba y el espacio para el contenido; lo que va fijo abajo se agrega a self._raiz."""
        self._raiz = QVBoxLayout(self)
        self._raiz.setContentsMargins(0, 0, 0, 0)
        self._raiz.setSpacing(0)
        self.banda = BandaCabecera(self.m, titulo or self.m.titulo, subtitulo or self.m.descripcion, extras)
        self.lbl_subtitulo = self.banda.lbl_subtitulo
        self._raiz.addWidget(self.banda)
        cuerpo = QVBoxLayout()
        cuerpo.setContentsMargins(*margenes)
        cuerpo.setSpacing(espacio)
        self._raiz.addLayout(cuerpo, 1)
        return cuerpo


def dos_columnas(izquierda, panel):
    """El área principal y, a su derecha, el panel de opciones."""
    h = QHBoxLayout()
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(16)
    if isinstance(izquierda, QWidget):
        h.addWidget(izquierda, 1)
    else:
        h.addLayout(izquierda, 1)
    h.addWidget(panel)
    return h


class ControlLote:
    """
    Marcha de UN lote de archivos con su barra de acción. Un módulo tiene normalmente uno;
    el mismo no arranca dos veces, pero otros módulos sí pueden trabajar al mismo tiempo.
    """

    def __init__(self, pagina, modo, panel, al_bloquear=None):
        self.pagina = pagina
        self.modo = modo
        self.panel = panel
        self.al_bloquear = al_bloquear
        self.lote = None
        self._aid = None
        self._lista = None
        self._ruta = None
        self._indice = 0
        self._barra_destino = None
        self._ultima_carpeta = None
        self._paralelo = False

    def arrancar(self, rutas, trabajar, *, lista, barra_destino=None, en_paralelo=False, carril=None, clave_ia=None,
                 uso_modelo=None, detallar_ok=False, al_esperar=None, al_iniciar_archivo=None, extra=None,
                 al_terminar=None, titulo=None, mostrar_reporte=True):
        if self.lote is not None:
            return False
        if not rutas:
            aviso("Agrega archivos primero.", "aviso", self.pagina)
            return False
        m = self.pagina.m
        lote = LoteTrabajo(self.modo, rutas)
        self.lote = lote
        self._lista = lista
        self._barra_destino = barra_destino
        self._ruta = None
        self._indice = 0
        self._ultima_carpeta = None
        self._paralelo = bool(en_paralelo and len(rutas) > 1)
        lista.limpiar_estados()
        lista.bloquear(True)
        if barra_destino:
            barra_destino.bloquear(True)
        self.panel.trabajando(True)
        self.panel.progreso(0)
        self.panel.contador("")
        self.panel.estado("Preparando…")
        if self.al_bloquear:
            self.al_bloquear(True)
        n = len(rutas)
        self._aid = actividad.iniciar(self.pagina.clave, titulo or lote.nombre, f"{n} archivo{'s' if n != 1 else ''}",
                                      cancelar=self.detener)

        ventana = self.pagina.window
        extras = {"elegir_pistas_audio": lambda *a: elegir_pistas_audio(ventana(), m.relleno, *a),
                  "elegir_pistas_subs": lambda *a: elegir_pistas_subs_video(ventana(), m.relleno, *a),
                  "paralelo": self._paralelo}
        extras.update(extra or {})
        panel = self.panel
        ctx = Contexto(lote=lote,
                       al_estado=lambda t, c=None: en_ui(panel.estado, t, c),
                       al_progreso=lambda f: en_ui(self._ui_progreso, f),
                       al_contador=lambda t: en_ui(panel.contador, t),
                       al_archivo=lambda i, r: en_ui(self._ui_archivo, i, r),
                       al_estado_archivo=lambda r, t, c=None, f=None: en_ui(lista.estado, r, t, c, f),
                       al_salida=lambda c: en_ui(self._ui_salida, c),
                       al_ocupado=lambda si: en_ui(panel.ocupado, si),
                       en_ui_espera=en_ui_espera,
                       extra=extras)

        def _hilo():
            report = []
            try:
                report = correr_lote(lote, trabajar, ctx, carril=carril, clave_ia=clave_ia, uso_modelo=uso_modelo,
                                     en_paralelo=en_paralelo, al_esperar=al_esperar, detallar_ok=detallar_ok,
                                     al_iniciar_archivo=al_iniciar_archivo)
            except Exception as e:
                print(f"[Lote {lote.modo}] Error inesperado: {e}")
                report.append(f"❌ Error inesperado: {e}")
            en_ui(self._terminado, lote, report, al_terminar, mostrar_reporte)

        lote.hilo = en_hilo(_hilo, nombre=f"dmt_lote_{lote.modo}")
        return True

    def _ui_archivo(self, i, ruta):
        self._indice = i
        self._ruta = ruta

    def _ui_progreso(self, fraccion):
        """La barra de abajo es del lote completo; la de la fila, del archivo en curso."""
        lote = self.lote
        if lote is None:
            return
        total = max(1, len(lote.cola))
        if self._paralelo:
            global_ = fraccion
        else:
            global_ = (self._indice + (fraccion or 0)) / total
            if self._ruta and self._lista and fraccion:
                self._lista.avance(self._ruta, fraccion)
        self.panel.progreso(global_)
        if self._aid is not None:
            actividad.actualizar(self._aid, fraccion=global_)

    def _ui_salida(self, carpeta):
        self._ultima_carpeta = carpeta
        if self._barra_destino:
            self._barra_destino.registrar_salida(carpeta)

    def _terminado(self, lote, report, al_terminar, mostrar_reporte):
        cancelado = bool(lote.cortar)
        total = len(lote.cola)
        self.lote = None
        self.panel.trabajando(False)
        self.panel.ocupado(False)
        if self.al_bloquear:
            self.al_bloquear(False)
        if self._lista:
            self._lista.bloquear(False)
        if self._barra_destino:
            self._barra_destino.bloquear(False)
        texto, _hechos = resumen_final(report, total, cancelado)
        self.panel.progreso(1)
        self.panel.contador(texto)
        errores = sum(1 for r in report if "❌" in r)
        if al_terminar:
            al_terminar(report, cancelado)
        elif cancelado:
            self.panel.estado("Cancelado", NARANJA)
        else:
            self.panel.estado("Completado", MARCA)
        if self._aid is not None:
            actividad.terminar(self._aid, "cancelado" if cancelado else ("error" if errores else "ok"), texto,
                               carpeta=self._ultima_carpeta)
            self._aid = None
        if mostrar_reporte:
            mostrar_resumen(self.pagina.window(), report, lote.nombre, self._ultima_carpeta)

    def saltar(self):
        """SALTAR: salta el archivo en curso de este lote (los demás módulos siguen)."""
        lote = self.lote
        if lote is None:
            return
        lote.saltar = True
        if lote.proceso:
            try:
                lote.proceso.kill()
            except Exception:
                pass

    def cancelar_cola(self):
        """CANCELAR: deja terminar el archivo actual y no procesa el resto de la cola."""
        if self.lote is not None:
            self.lote.cortar = True
            self.panel.estado("Cancelando: termina el archivo actual…", NARANJA)
            if self.panel.btn_saltar:
                self.panel.btn_saltar.setEnabled(False)

    def trabajos_en_curso(self):
        if self.lote is None:
            return []
        n = len(self.lote.cola)
        return [f"{self.lote.nombre} ({n} archivo{'s' if n != 1 else ''})"]

    def detener(self):
        if self.lote is not None:
            self.lote.cortar = True
            self.lote.saltar = True
            if self.lote.proceso:
                try:
                    self.lote.proceso.kill()
                except Exception:
                    pass


class PaginaLote(Pagina):
    """Módulo que procesa una lista de archivos, con su barra de acción abajo."""
    modo_lote = ""              # 'video', 'image', 'audio', 'ocr', 'transcribe'

    def __init__(self, ventana):
        super().__init__(ventana)
        self.control = None
        self.controles = []

    def esqueleto(self, texto_primario, al_iniciar, *, extras_cabecera=(), con_reloj=False, texto_saltar="Saltar",
                  al_saltar=None, subtitulo=None, extra_panel=()):
        """Devuelve el layout donde la página pone su contenido; abajo queda la barra de acción."""
        cuerpo = self.armar(subtitulo, extras_cabecera)
        self.panel = PanelAccion(texto_primario, al_iniciar, al_saltar=al_saltar or self._saltar_actual,
                                 texto_saltar=texto_saltar, con_reloj=con_reloj, extra=extra_panel)
        self._raiz.addWidget(self.panel.widget)
        self.control = self.nuevo_control(self.modo_lote, self.panel)
        return cuerpo

    def nuevo_control(self, modo, panel):
        c = ControlLote(self, modo, panel, al_bloquear=self.bloquear_opciones)
        self.controles.append(c)
        return c

    def _saltar_actual(self):
        self.control.saltar()

    def arrancar_lote(self, rutas, trabajar, **opciones):
        return self.control.arrancar(rutas, trabajar, **opciones)

    @property
    def lote(self):
        return self.control.lote if self.control else None

    def bloquear_opciones(self, bloquear):
        """Las páginas desactivan aquí sus controles mientras trabaja."""

    def trabajos_en_curso(self):
        activos = []
        for c in self.controles:
            activos.extend(c.trabajos_en_curso())
        return activos

    def detener_todo(self):
        for c in self.controles:
            c.detener()

    def hilos_en_curso(self):
        return [c.lote.hilo for c in self.controles if c.lote is not None and getattr(c.lote, "hilo", None) is not None]
