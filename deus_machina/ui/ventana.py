# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Ventana principal. Cada pantalla se crea la primera vez que se visita, o un poco antes si no estás
tocando nada (ver preparador.py). Ninguna ventana se crea por adelantado: en la 3.x eso, y que CustomTkinter
oculte y muestre cada ventana, era lo que le quitaba el primer plano a lo que estuvieras usando.
"""
import importlib
import os
import sys
import time

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QMainWindow, QMenu, QStackedWidget, QSystemTrayIcon, QWidget

from deus_machina.nucleo import config, temporales
from deus_machina.nucleo.archivos import EXT_OFFICE, VALID_AUDIO_EXT, VALID_IMAGE_EXT, VALID_PDF_EXT, VALID_VIDEO_EXT
from deus_machina.nucleo.gpu import cuda_del_driver, nombre_gpu_rapido
from deus_machina.nucleo.procesos import salir_ya
from deus_machina.nucleo.rutas import resource_path
from deus_machina.ui import actualizaciones
from deus_machina.ui.actividad import actividad
from deus_machina.ui.barra_lateral import BarraLateral
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.escala import BASE_ALTO, BASE_ANCHO, MINIMO_ALTO, MINIMO_ANCHO, escala, factor_para, piso_de_pantalla, px
from deus_machina.ui.tema.iconos import pix
from deus_machina.ui.tema.motor import legible, t, tema
from deus_machina.ui.tema.tokens import FUENTE_MARCA, MARCA, MARCA_RELLENO, MODULOS, ORDEN_MENU
from deus_machina.ui.widgets.agregar import aviso_carpeta_cortada, expandir_en_hilo, rutas_de_soltar, separar_validas
from deus_machina.ui.widgets.avisos import aviso, preguntar
from deus_machina.ui.widgets.base import escalar_arbol, fuente, poner_al_dia, poner_tema

# Pantalla -> módulo con su clase Pagina
PAGINAS = {"inicio": "inicio", "actividad": "actividad", "ajustes": "ajustes", **{k: k for k in MODULOS}}
CON_HERRAMIENTAS = {"video", "imagen", "pdf"}      # los que tienen varias: al soltarles archivos se elige también cuál
SEGUNDOS_AVISO_WINDOWS = 30     # lo que tarda un trabajo para merecer aviso si la app no está al frente


class CapaSoltar(QWidget):
    """Lo que se ve al arrastrar archivos sobre la ventana: con el color y el icono del módulo que los va a recibir."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._m = None
        self._cuantos = 0
        self.hide()

    def fijar(self, m, cuantos):
        """m: el módulo que los recibe, o None si al soltar se pregunta a dónde van."""
        self._m, self._cuantos = m, cuantos
        self.update()

    def textos(self):
        n = self._cuantos
        cosa = "este archivo" if n == 1 else (f"estos {n} archivos" if n else "los archivos")
        if self._m is not None:
            return f"Suelta para agregar a {self._m.corto}", f"Se agregará{'' if n == 1 else 'n'} {cosa} a {self._m.titulo}"
        return "Suelta los archivos aquí", f"Te preguntamos a dónde quieres llevar {cosa}"

    def paintEvent(self, _ev):
        tk = t()
        relleno, brillante, nombre_icono = ((self._m.relleno, self._m.brillante, self._m.icono) if self._m
                                            else (MARCA_RELLENO, MARCA, "soltar"))
        brillante = legible(brillante)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        velo = QColor(tk.fondo)
        velo.setAlphaF(0.9)
        p.fillRect(self.rect(), velo)
        tinte = QColor(relleno)
        tinte.setAlphaF(0.30)
        p.fillRect(self.rect(), tinte)
        caja = QRectF(self.rect()).adjusted(px(22), px(22), -px(22), -px(22))
        lapiz = QPen(QColor(brillante))
        lapiz.setWidthF(px(2.5))
        lapiz.setStyle(Qt.PenStyle.CustomDashLine)
        lapiz.setDashPattern([6, 5])
        p.setPen(lapiz)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(caja, px(18), px(18))

        lado = px(104)
        centro_x, centro_y = caja.center().x(), caja.center().y() - px(44)
        cuadro = QRectF(centro_x - lado / 2, centro_y - lado / 2, lado, lado)
        ruta = QPainterPath()
        ruta.addRoundedRect(cuadro, px(26), px(26))
        fondo = QColor(relleno)
        fondo.setAlphaF(0.55)
        p.fillPath(ruta, fondo)
        p.setPen(QPen(QColor(brillante), px(1.5)))
        p.drawPath(ruta)
        ico = pix(nombre_icono, brillante, 52, 1.7)
        lado_ico = px(52)
        p.drawPixmap(int(centro_x - lado_ico / 2), int(centro_y - lado_ico / 2), ico)

        titulo, detalle = self.textos()
        ancho = int(caja.width())
        y = int(cuadro.bottom()) + px(20)
        p.setPen(QColor(tk.txt))
        p.setFont(fuente(24, 700, FUENTE_MARCA))
        p.drawText(QRect(int(caja.left()), y, ancho, px(38)), Qt.AlignmentFlag.AlignCenter, titulo)
        p.setPen(QColor(tk.txt2))
        p.setFont(fuente(14))
        p.drawText(QRect(int(caja.left()), y + px(40), ancho, px(26)), Qt.AlignmentFlag.AlignCenter, detalle)
        p.end()


class Fondo(QWidget):
    """El color del tema detrás de todo. Lo pinta él mismo: con una hoja de estilo, cambiarla repasaba todas las pantallas."""

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(ev.rect(), QColor(t().fondo))
        p.end()


class Pila(QStackedWidget):
    """
    Pide el espacio de la pantalla que se ve, no el de la más grande de todas: las que no se ven pueden traer todavía
    las medidas de antes (se ponen al día al entrar) y empujarían a la que sí se ve.
    """

    def minimumSizeHint(self):
        p = self.currentWidget()
        return p.minimumSizeHint() if p is not None else super().minimumSizeHint()


class VentanaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setObjectName("ventana_principal")
        self.setWindowTitle("D E U S   M A C H I N A  |  T O O L S")
        self.setWindowIcon(QIcon(resource_path(os.path.join("imgtype", "1.ico"))))
        self.setAcceptDrops(True)
        self._paginas = {}
        self._armadas = {}          # pantallas a medio preparar: creadas, pero todavía sin meter en la pila
        self._actual = None
        self._tray = None
        self._t_escala = QTimer(self)
        self._t_escala.setSingleShot(True)
        self._t_escala.setInterval(80)
        self._t_escala.timeout.connect(self._medir_escala)
        self._restaurar_tamano()    # antes de armar nada: así todo nace con la escala que le toca

        tema.por_partes(self)       # desde aquí cada pantalla y cada diálogo llevan su estilo
        central = Fondo()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.lateral = BarraLateral()
        self.lateral.ir_a.connect(self.ir_a)
        self.lateral.abrir_acerca.connect(self.abrir_acerca)
        self.lateral.abrir_licencias.connect(self.abrir_licencias)
        h.addWidget(self.lateral)
        self.pila = Pila()
        h.addWidget(self.pila, 1)
        self.setCentralWidget(central)
        self.capa = CapaSoltar(self)
        self.ir_a("inicio")

        actividad.cambio.connect(self._al_cambiar_actividad)
        actividad.terminado.connect(self._al_terminar_trabajo)
        self._atajos()
        en_hilo(self._detectar_gpu, nombre="dmt_gpu_rapida")
        tema.registrar_ventana(self)
        actualizaciones.preparar(self)
        actualizaciones.estado.cambio.connect(self._al_cambiar_actualizacion)
        self._al_cambiar_actualizacion()
        # Revisión de actualizaciones: en segundo plano, sin estorbar el arranque
        QTimer.singleShot(8000, actualizaciones.revisar_al_arrancar)

    # --- tamaño ---------------------------------------------------------------------
    def _alto_pantalla(self):
        pantalla = self.screen()
        return pantalla.geometry().height() if pantalla else 0

    def _restaurar_tamano(self):
        pantalla = self.screen().availableGeometry()
        piso = piso_de_pantalla(self._alto_pantalla())
        self.setMinimumSize(int(MINIMO_ANCHO * piso), int(MINIMO_ALTO * piso))
        # Sin tamaño guardado, en proporción a la pantalla: en 1440p o 4K la de 1240 x 800 se vería pequeña
        ancho, alto = max(BASE_ANCHO, int(pantalla.width() * 0.72)), max(BASE_ALTO, int(pantalla.height() * 0.78))
        geo = config.leer().get("ventana")
        if isinstance(geo, dict):
            ancho, alto = int(geo.get("w", ancho)), int(geo.get("h", alto))
        ancho, alto = min(ancho, pantalla.width()), min(alto, pantalla.height() - 40)
        self.resize(max(ancho, self.minimumWidth()), max(alto, self.minimumHeight()))
        if isinstance(geo, dict) and "x" in geo and pantalla.contains(int(geo["x"]) + 60, int(geo["y"]) + 20):
            self.move(int(geo["x"]), int(geo["y"]))
        else:
            self.move(pantalla.center() - self.rect().center())
        maximizada = isinstance(geo, dict) and geo.get("max")
        if maximizada:
            self.setWindowState(Qt.WindowState.WindowMaximized)
        tam = pantalla.size() if maximizada else self.size()
        escala.fijar(factor_para(tam.width(), tam.height(), self._alto_pantalla()), self.devicePixelRatioF())

    def _guardar_tamano(self):
        g = self.normalGeometry()
        config.guardar(ventana={"x": g.x(), "y": g.y(), "w": g.width(), "h": g.height(), "max": self.isMaximized()})

    def _medir_escala(self):
        """Letras y controles crecen un poco con la ventana."""
        escala.fijar(factor_para(self.width(), self.height(), self._alto_pantalla()), self.devicePixelRatioF())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.capa.setGeometry(self.rect())
        nuevo = factor_para(self.width(), self.height(), self._alto_pantalla())
        if abs(nuevo - escala.f) >= 0.1:
            self._medir_escala()        # maximizar o restaurar: de una vez, sin un paso intermedio
        elif abs(nuevo - escala.f) > 0.001 and not self._t_escala.isActive():
            self._t_escala.start()      # arrastrando el borde: a lo mucho unas veces por segundo

    def event(self, ev):
        if ev.type() == QEvent.Type.DevicePixelRatioChange:
            self._medir_escala()        # la ventana pasó a una pantalla con otra escala de Windows
        return super().event(ev)

    # --- navegación -----------------------------------------------------------------
    def pagina(self, clave):
        """La pantalla de ese módulo (la crea la primera vez)."""
        p = self._paginas.get(clave)
        if p is not None:
            return p
        p = self._armadas.pop(clave, None) or self._armar(clave)
        self._paginas[clave] = p
        self.pila.addWidget(p)
        return p

    def _armar(self, clave):
        p = importlib.import_module(f"deus_machina.ui.paginas.{PAGINAS[clave]}").Pagina(self)
        escalar_arbol(p)
        return p

    def adelantar(self, clave):
        """Un paso corto para tener lista esa pantalla sin mostrarla (ver preparador.py). True cuando ya no falta nada."""
        if clave in self._paginas:
            return True
        modulo = f"deus_machina.ui.paginas.{PAGINAS[clave]}"
        if modulo not in sys.modules:
            importlib.import_module(modulo)
        elif clave not in self._armadas:
            self._armadas[clave] = self._armar(clave)
        else:
            self.pagina(clave)
            return True
        return False

    def ir_a(self, clave):
        p = self.pagina(clave)
        poner_al_dia(p)
        self.pila.setCurrentWidget(p)
        self.pila.updateGeometry()
        self._actual = clave
        self.lateral.marcar(clave)
        p.al_entrar()

    def _atajos(self):
        for i, clave in enumerate(ORDEN_MENU, start=1):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self, activated=lambda c=clave: self.ir_a(c))
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self.ir_a("inicio"))
        QShortcut(QKeySequence("Esc"), self, activated=lambda: self.ir_a("inicio"))
        QShortcut(QKeySequence("Ctrl+O"), self, activated=lambda: self.pagina(self._actual).buscar_archivos())

    # --- soltar archivos en cualquier parte -------------------------------------------
    def _modulo_que_recibe(self, rutas):
        """El módulo actual si admite algo de lo que traen (una carpeta se revisa al soltarla); si no, None."""
        m = MODULOS.get(self._actual)
        if m is None:
            return None
        if self._actual == "renombrar":
            return m
        extensiones = self.pagina(self._actual).extensiones_soltar
        if extensiones and any(os.path.isdir(r) or os.path.splitext(r)[1].lower() in extensiones for r in rutas):
            return m
        return None

    def dragEnterEvent(self, ev):
        rutas = rutas_de_soltar(ev.mimeData())
        if rutas:
            ev.acceptProposedAction()
            self.capa.fijar(self._modulo_que_recibe(rutas), len(rutas))
            self.capa.setGeometry(self.rect())
            self.capa.show()
            self.capa.raise_()

    def dragLeaveEvent(self, _ev):
        self.capa.hide()

    def dropEvent(self, ev):
        self.capa.hide()
        rutas = rutas_de_soltar(ev.mimeData())
        ev.acceptProposedAction()
        if rutas:
            # Fuera del evento de soltar: el explorador no se queda esperando al menú
            QTimer.singleShot(0, lambda: self._distribuir(rutas))

    @staticmethod
    def _modulos_para(rutas):
        """Qué módulos admiten estos archivos, de más a menos probable."""
        exts = {os.path.splitext(r)[1].lower() for r in rutas}
        opciones = []
        if exts & VALID_VIDEO_EXT:
            opciones += ["video", "transcripcion", "metadatos"]
        if exts & VALID_AUDIO_EXT:
            opciones += ["audio", "transcripcion", "metadatos"]
        if exts & VALID_IMAGE_EXT:
            opciones += ["imagen", "ocr", "pdf", "metadatos"]
        if exts & VALID_PDF_EXT:
            opciones += ["pdf", "ocr", "metadatos"]
        if exts & EXT_OFFICE:
            opciones.append("pdf")
        opciones.append("renombrar")
        return list(dict.fromkeys(opciones))

    @staticmethod
    def _herramientas_para(clave, rutas):
        """De un módulo con varias herramientas, las que admiten alguno de estos archivos."""
        if clave not in CON_HERRAMIENTAS:
            return []
        exts = {os.path.splitext(r)[1].lower() for r in rutas}
        modulo = importlib.import_module(f"deus_machina.ui.paginas.{PAGINAS[clave]}")
        return [nombre for nombre, admite in modulo.HERRAMIENTAS if exts & admite]

    def _distribuir(self, rutas):
        """Las carpetas se recorren en segundo plano; lo encontrado se reparte al volver."""
        clave = self._actual
        expandir_en_hilo(rutas, self.pagina(clave).extensiones_soltar, lambda r, cortado: self._repartir(r, cortado, clave), self)

    def _repartir(self, rutas, cortado, clave):
        actual = self.pagina(clave)
        if not rutas:
            aviso("En esa carpeta no hay archivos que este módulo admita.", "aviso", self)
            return
        if cortado:
            aviso_carpeta_cortada(len(rutas), self)
        if actual.extensiones_soltar or clave == "renombrar":
            buenas, _malas = separar_validas(rutas, actual.extensiones_soltar)
            if buenas:
                actual.recibir_archivos(buenas)
                if len(buenas) < len(rutas):
                    n = len(rutas) - len(buenas)
                    aviso(f"{n} archivo{'s' if n != 1 else ''} no es de este módulo.", "aviso", self)
                return
        opciones = self._modulos_para(rutas)
        menu = poner_tema(QMenu(self))
        n = len(rutas)
        titulo = QAction(f"¿A dónde van {'estos ' + str(n) + ' archivos' if n != 1 else 'este archivo'}?", menu)
        titulo.setEnabled(False)
        menu.addAction(titulo)
        menu.addSeparator()
        for k in opciones:
            herramientas = self._herramientas_para(k, rutas)
            if not herramientas:
                menu.addAction(MODULOS[k].titulo).setData(k)
                continue
            # Con varias herramientas, también se elige cuál: el módulo se abre ya en ella
            sub = menu.addMenu(MODULOS[k].titulo)
            sub.menuAction().setData(k)
            for h in herramientas:
                sub.addAction(h).setData(f"{k}|{h}")
        elegida = menu.exec(QCursor.pos())
        if elegida is not None and elegida.data():
            modulo, _, herramienta = elegida.data().partition("|")
            self.ir_a(modulo)
            destino = self.pagina(modulo)
            if herramienta and not destino.elegir_herramienta(herramienta):
                aviso(f"{MODULOS[modulo].titulo} está trabajando: cuando termine podrás pasar a «{herramienta}».", "aviso", self)
                return
            # Solo lo que ese módulo admite: un PDF no entra a la lista de Videos
            buenas, malas = separar_validas(rutas, destino.extensiones)
            if buenas:
                destino.recibir_archivos(buenas)
            if malas:
                aviso(f"{malas} archivo{'s' if malas != 1 else ''} no es de ese módulo.", "aviso", self)

    # --- trabajo en curso ---------------------------------------------------------------
    def _al_cambiar_actividad(self):
        self.lateral.fijar_contadores(actividad.por_modulo())

    def _al_terminar_trabajo(self, t):
        """Aviso de Windows: solo para trabajos largos y con la app en segundo plano."""
        if self.isActiveWindow() or t.get("fin", 0) - t.get("inicio", 0) < SEGUNDOS_AVISO_WINDOWS:
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        if self._tray is None:
            self._tray = QSystemTrayIcon(self.windowIcon(), self)
            self._tray.messageClicked.connect(self._traer_al_frente)
        self._tray.show()
        texto = {"ok": "Terminó", "error": "Terminó con errores", "cancelado": "Se canceló"}.get(t.get("estado"), "Terminó")
        self._tray.showMessage("DEUS MACHINA | TOOLS", f"{texto}: {t.get('titulo')}", self.windowIcon(), 6000)
        QTimer.singleShot(9000, self._tray.hide)

    def _traer_al_frente(self):
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()

    def _detectar_gpu(self):
        en_ui(self.lateral.fijar_gpu, nombre_gpu_rapido(), cuda_del_driver())

    def _al_cambiar_actualizacion(self):
        e = actualizaciones.estado
        self.lateral.fijar_actualizacion(e.es_nueva() and not e.omitida())

    def abrir_acerca(self):
        from deus_machina.ui.dialogos.acerca_de import abrir
        abrir(self)

    def abrir_licencias(self):
        from deus_machina.ui.dialogos.licencias import abrir
        abrir(self)

    # --- cerrar --------------------------------------------------------------------------
    def trabajos_en_curso(self):
        activos = list(actualizaciones.estado.trabajos())
        for p in self._paginas.values():
            activos.extend(p.trabajos_en_curso())
        return activos

    def _esperar_hilos(self):
        """
        Un momento para que cada trabajo detenido borre lo que dejó a medias (y para que el Renombrador
        termine: cortarlo dejaría archivos con nombre temporal). salir_ya no espera a nadie.
        """
        for p in self._paginas.values():
            fin = time.monotonic() + p.espera_al_cerrar
            try:
                for h in p.hilos_en_curso():
                    h.join(max(0.0, fin - time.monotonic()))
            except Exception as e:
                print(f"[Cierre] {type(p).__name__}: {e}")

    def closeEvent(self, ev):
        activos = self.trabajos_en_curso()
        if activos and not getattr(self, "_cierre_forzado", False):
            lista = "\n".join(f"• {a}" for a in activos)
            if not preguntar(self, "Cerrar DEUS MACHINA | TOOLS",
                             f"Todavía hay trabajo en curso:\n\n{lista}\n\n"
                             "Si cierras ahora se cancelará y lo que esté a medias se descartará.\n\n"
                             "¿Cerrar de todos modos?", si="Cerrar", no="Seguir trabajando", no_por_defecto=True):
                ev.ignore()
                return
        print("Cerrando aplicación...")
        self._guardar_tamano()
        for p in self._paginas.values():
            try:
                p.detener_todo()
            except Exception as e:
                print(f"[Cierre] {type(p).__name__}: {e}")
        self._esperar_hilos()
        try:
            temporales._dmt_borrar_temporales_sesion()
        except Exception:
            pass
        ev.accept()
        salir_ya(0)

