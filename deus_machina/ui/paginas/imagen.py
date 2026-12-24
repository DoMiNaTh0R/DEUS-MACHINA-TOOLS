# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Convertidor de Imágenes: convertir formato, comprimir, redimensionar y quitar fondo."""
import os
import tempfile
import threading
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QFileDialog, QFrame, QStackedWidget, QWidget

from deus_machina.nucleo.archivos import VALID_IMAGE_EXT
from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.servicios.imagen import convertir as servicio
from deus_machina.servicios.imagen import redimensionar as servicio_tam
from deus_machina.servicios.lotes import Contexto, Destino
from deus_machina.ui.paginas.base import PaginaLote, dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.tema.tokens import GRIS_ICONO, MARCA, NARANJA
from deus_machina.ui.widgets.agregar import filtro_dialogo
from deus_machina.ui.widgets.avisos import aviso
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.base import (ancho_fijo, boton, campo, casilla, columna, combo, en_widget, estilo, etiqueta, fila, rotulado,
                                          separador, tam_fijo)
from deus_machina.ui.widgets.liberar_ia import BotonLiberarIA
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_accion import PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.plegable import Plegable, subtitulo
from deus_machina.ui.widgets.segmentado import Interruptor, Segmentado

PESTANAS = {"Convertir formato": "convert", "Comprimir": "compress", "Redimensionar": "resize", "Quitar fondo": "rembg"}
HERRAMIENTAS = [(p, VALID_IMAGE_EXT) for p in PESTANAS]      # para elegirla al soltar archivos desde otra pantalla
TEXTO_INICIAR = {"convert": "CONVERTIR IMÁGENES", "compress": "COMPRIMIR AHORA", "resize": "REDIMENSIONAR", "rembg": "ELIMINAR FONDO"}
TITULO_VACIO = {"convert": "Agrega las imágenes que quieres convertir", "compress": "Agrega las imágenes que quieres comprimir",
                "resize": "Agrega las imágenes que quieres redimensionar", "rembg": "Agrega las imágenes para quitarles el fondo"}
SUBCARPETA = {"convert": "IMG_CONV", "compress": "IMG_MINI", "resize": "IMG_TAMAÑO", "rembg": "SIN_FONDO"}
MANTIENE_FORMATO = "Mantiene formato original"
TAMANO_A_MANO = "Tamaños comunes…"
UPSCAYL = "https://github.com/upscayl/upscayl"


def _entero(campo_texto, nombre, minimo=1, maximo=30000):
    """El número de un campo; ValueError con un mensaje claro si no lo es o se sale de lo razonable."""
    try:
        valor = int(float(campo_texto.text().strip().replace(",", ".")))
    except ValueError:
        raise ValueError(f"Escribe un número en «{nombre}»") from None
    if not minimo <= valor <= maximo:
        raise ValueError(f"«{nombre}» tiene que estar entre {minimo} y {maximo}")
    return valor


class BloqueMarca:
    """
    «Opciones avanzadas» de una pestaña de Imágenes: la marca de agua (texto o logo). Apagada no cambia nada;
    cerrada dice si está encendida. Cada pestaña tiene la suya.
    """

    def __init__(self, m):
        from deus_machina.servicios.imagen import marca as sm
        self._sm = sm
        self._imagen = ""
        self.sw = Interruptor(False, m.relleno, al_cambiar=self._cambio)
        self.tipo = Segmentado(sm.TIPOS, compacto=True, expandir=True, al_cambiar=self._cambio)
        self.texto = campo("", "Ej: © Kevin González 2026", alto=30)
        self.lbl_img = etiqueta("Ninguna imagen elegida", 11, rol="secundario", recortar=Qt.TextElideMode.ElideMiddle)
        self.caja_img = en_widget(fila(self.lbl_img, boton("Elegir…", "ghost", alto=28, al_pulsar=self._elegir), espacio=6))
        self.posicion = combo(sm.POSICIONES)
        self.tamano = combo(list(sm.TAMANOS))
        self.color = combo(list(sm.COLORES))
        self.opacidad = combo(sm.OPACIDADES, "60 %")
        self.caja_color = en_widget(rotulado("Color del texto", self.color))
        self.cuerpo = en_widget(columna(self.tipo, self.texto, self.caja_img, rotulado("Dónde", self.posicion),
                                        rotulado("Tamaño", self.tamano), self.caja_color,
                                        rotulado("Transparencia (cuánto se ve)", self.opacidad), espacio=8))
        self.plegable = Plegable("Opciones avanzadas", m.brillante, subtitulo("Marca de agua", "texto o logo"),
                                 fila(etiqueta("Poner marca de agua", 13, 600), None, self.sw), self.cuerpo,
                                 etiqueta("Se pone en cada imagen, medida contra su tamaño. Las animaciones no se marcan.",
                                          11, rol="terciario", envolver=True))
        self._cambio()

    def _cambio(self, *_):
        activa = self.sw.isChecked()
        self.cuerpo.setEnabled(activa)
        es_texto = self.tipo.valor() == self._sm.TIPOS[0]
        self.texto.setVisible(es_texto)
        self.caja_color.setVisible(es_texto)
        self.caja_img.setVisible(not es_texto)
        self.plegable.fijar_activas(int(activa))

    def _elegir(self):
        ruta, _ = QFileDialog.getOpenFileName(self.plegable.window(), "Elegir el logo", "",
                                              "Imágenes (*.png *.webp *.jpg *.jpeg *.svg *.ico)")
        if ruta:
            self._imagen = os.path.normpath(ruta)
            self.lbl_img.setText(os.path.basename(ruta))

    def opciones(self):
        """OpcionesMarca, o None si está apagada. ValueError si está encendida pero le falta el texto o la imagen."""
        if not self.sw.isChecked():
            return None
        op = self._sm.OpcionesMarca(activa=True, tipo=self.tipo.valor(), texto=self.texto.text(), imagen=self._imagen,
                                    posicion=self.posicion.currentText(), tamano=self.tamano.currentText(),
                                    color=self.color.currentText(), opacidad=int(self.opacidad.currentText().split()[0]) / 100)
        if not op.lista():
            raise ValueError("Escribe el texto de la marca de agua" if op.tipo == self._sm.TIPOS[0]
                             else "Elige la imagen (logo) de la marca de agua")
        return op


class Pagina(PaginaLote):
    clave = "imagen"
    modo_lote = "image"
    extensiones = frozenset(VALID_IMAGE_EXT)

    def __init__(self, ventana):
        super().__init__(ventana)
        self.tabs = Segmentado(list(PESTANAS), alto=36, al_cambiar=self._cambio_pestana)
        # CANCELAR: deja terminar lo que ya empezó y no sigue con la cola
        cuerpo = self.esqueleto(TEXTO_INICIAR["convert"], self.iniciar, extras_cabecera=(self.tabs,),
                                texto_saltar="Cancelar", al_saltar=lambda: self.control.cancelar_cola())
        # Quitar fondo tiene su propio lote: puede correr a la vez que se convierte
        self.panel_fondo = PanelAccion(TEXTO_INICIAR["rembg"], self.iniciar_fondo, texto_saltar="Cancelar",
                                       al_saltar=lambda: self.control_fondo.cancelar_cola(),
                                       extra=(BotonLiberarIA(alto=44), ))
        self.panel_fondo.widget.setVisible(False)
        self._raiz.addWidget(self.panel_fondo.widget)
        self.control_fondo = self.nuevo_control("rembg", self.panel_fondo)
        self.control_fondo.al_bloquear = None
        self._precargado = False
        self._peso_real = None          # el texto con el peso real del último lote de Comprimir
        self._medidas = {}              # ruta -> (ancho, alto), para el ejemplo de Redimensionar
        self._color_fondo = "#ffffff"
        self._imagen_fondo = ""

        self.pila = QStackedWidget()
        self._listas, self._destinos = {}, {}
        self.marcas = {sub: BloqueMarca(self.m) for sub in ("convert", "compress", "resize")}
        self.pila.addWidget(self._pestana("convert", self._opciones_convertir()))
        self.pila.addWidget(self._pestana("compress", self._opciones_comprimir()))
        self.pila.addWidget(self._pestana("resize", self._opciones_tamano()))
        self.pila.addWidget(self._pestana("rembg", self._opciones_fondo()))
        cuerpo.addWidget(self.pila, 1)
        self._listas["compress"].cambio.connect(self._cambio_lista_comprimir)
        self._listas["resize"].cambio.connect(self._actualizar_ejemplo)
        self._cambio_modo_tamano(self.t_modo.currentText())

    @property
    def submodo(self):
        return PESTANAS[self.tabs.valor()]

    def _pestana(self, sub, opciones):
        m = self.m
        lista = ListaArchivos(m.icono, m.relleno, m.brillante, sufijo_vacio="Ninguna imagen seleccionada",
                              extensiones=VALID_IMAGE_EXT, nombre_filtro="Imágenes", titulo_vacio=TITULO_VACIO[sub],
                              detalle_vacio="Suéltalas en cualquier parte de la ventana o elígelas aquí · JPG, PNG, WEBP, AVIF, ICO, SVG, HEIC y más",
                              no_es="una imagen admitida")
        panel = PanelOpciones("Salida", "ajustes", m.brillante)
        panel.agregar(*opciones)
        destino = BarraDestino(SUBCARPETA[sub], lista.rutas)
        panel.al_pie(destino)
        self._listas[sub], self._destinos[sub] = lista, destino
        w = QWidget()
        w.setLayout(dos_columnas(lista, panel))
        return w

    # --- Convertir -----------------------------------------------------------------------
    def _opciones_convertir(self):
        self.c_formato = combo(servicio.FORMATOS, "jpg", al_cambiar=self._cambio_formato)
        self.c_ico_tam = combo(servicio.TAMANOS_ICO, "256", ancho=92)
        self.c_ico_sub = casilla("Incluir subtamaños", True)
        self.caja_ico = en_widget(fila(etiqueta("Tamaño", 12, rol="secundario"), self.c_ico_tam, etiqueta("px", 12, rol="secundario"),
                                       None, self.c_ico_sub))
        self.caja_ico.setVisible(False)
        self.nota_formato = etiqueta("", 11, rol="terciario", envolver=True)
        self.nota_formato.setVisible(False)
        return [rotulado("Formato de salida", self.c_formato), self.caja_ico, self.nota_formato, self.marcas["convert"].plegable]

    def _cambio_formato(self, valor):
        self.caja_ico.setVisible(valor == "ico")
        nota = {"avif": "AVIF: misma calidad que un JPG con cerca de la mitad del peso, y guarda transparencia. "
                        "Lo abren los navegadores y Windows 11; algunos programas antiguos, no.",
                "jxl": "JPEG XL: calidad muy alta con menos peso que PNG, ideal para archivar. "
                       "Todavía lo abren pocos programas: pruébalo antes de convertir todo."}.get(valor, "")
        self.nota_formato.setText(nota)
        self.nota_formato.setVisible(bool(nota))

    # --- Comprimir -----------------------------------------------------------------------
    def _opciones_comprimir(self):
        self.r_nivel = combo(servicio.NIVELES, "Equilibrado", al_cambiar=self._cambio_nivel)
        self.r_formato = combo(servicio.FORMATOS_COMPRESION, al_cambiar=self._cambio_opcion_comprimir)
        self.lbl_estimacion = etiqueta("Estimación: --", 12, 600, color=MARCA, envolver=True)
        self.b_comparar = boton("Comparar antes y después", "ghost", "ojo", GRIS_ICONO, alto=30, al_pulsar=self.comparar,
                                ayuda="Comprime la imagen elegida (o la primera) con este nivel y la muestra junto al "
                                      "original, con su peso real. No guarda nada.")
        return [rotulado("Nivel de compresión", self.r_nivel), rotulado("Formato final", self.r_formato), self.lbl_estimacion,
                self.b_comparar,
                etiqueta("Antes de comprimir se muestra un peso estimado; al terminar, el real.", 11, rol="terciario", envolver=True),
                self.marcas["compress"].plegable]

    def _cambio_nivel(self, valor):
        # Solo resolución: se conserva el formato original del archivo, a la mitad de medidas
        solo = valor == servicio.SOLO_RESOLUCION
        if solo:
            if self.r_formato.findText(MANTIENE_FORMATO) < 0:
                self.r_formato.addItem(MANTIENE_FORMATO)
            self.r_formato.setCurrentText(MANTIENE_FORMATO)
            self.r_formato.setToolTip("Se mantendrá el formato original del archivo, reduciendo sus dimensiones a la mitad.")
        else:
            i = self.r_formato.findText(MANTIENE_FORMATO)
            if i >= 0:
                self.r_formato.removeItem(i)
            self.r_formato.setToolTip("")
        self.r_formato.setEnabled(not solo)
        self._cambio_opcion_comprimir()

    def _cambio_opcion_comprimir(self, *_):
        self._peso_real = None          # cambió lo que se va a hacer: el peso real de antes ya no aplica
        self._actualizar_estimacion()

    def _cambio_lista_comprimir(self):
        if self.control.lote is None:
            self._peso_real = None
        self._actualizar_estimacion()

    def _actualizar_estimacion(self, *_):
        if self._peso_real:
            self.lbl_estimacion.setText(self._peso_real)
            return
        rutas = self._listas["compress"].rutas()
        self.lbl_estimacion.setText(
            servicio.estimar_compresion(rutas, self.r_nivel.currentText(), self.r_formato.currentText())
            if rutas else "Estimación: --")

    def _opciones_de_comprimir(self, destino):
        op = servicio.OpcionesImagen(submodo="compress", destino=destino)
        op.nivel = self.r_nivel.currentText()
        op.formato_comp = self.r_formato.currentText()
        op.marca = self.marcas["compress"].opciones()
        return op

    def comparar(self):
        """Comprime UNA imagen a una carpeta temporal y la enseña junto al original: no toca nada del usuario."""
        lista = self._listas["compress"]
        rutas = lista.rutas()
        if not rutas:
            aviso("Agrega una imagen para comparar.", "aviso", self)
            return
        elegida = lista._fila_elegida()
        ruta = rutas[elegida] if elegida is not None and elegida < len(rutas) else rutas[0]
        try:
            op = self._opciones_de_comprimir(Destino("otra", ruta=tempfile.mkdtemp(prefix="dmt_comparar_")))
        except ValueError as e:
            aviso(str(e), "aviso", self)
            return
        self.b_comparar.setEnabled(False)
        self.b_comparar.setText("  Preparando…")

        def _trabajo():
            salidas = []
            ctx = Contexto(extra={"al_resultado": lambda _o, s: salidas.append(s)})
            try:
                ok, msg = servicio.convertir(ruta, op, ctx)
            except Exception as e:
                ok, msg = False, str(e)
            en_ui(self._mostrar_comparacion, ruta, salidas[0] if (ok and salidas) else None, msg)
        en_hilo(_trabajo, nombre="dmt_comparar")

    def _mostrar_comparacion(self, original, resultado, mensaje):
        self.b_comparar.setEnabled(True)
        self.b_comparar.setText("  Comparar antes y después")
        if not resultado:
            aviso(f"No se pudo preparar la comparación: {str(mensaje)[:120]}", "error", self)
            return
        from deus_machina.ui.dialogos.comparar import mostrar_comparacion
        mostrar_comparacion(self.window(), original, resultado, self.m.brillante,
                            f"Antes y después · {self.r_nivel.currentText()}")

    # --- Redimensionar -------------------------------------------------------------------
    def _opciones_tamano(self):
        self.t_modo = combo(servicio_tam.MODOS, al_cambiar=self._cambio_modo_tamano)
        self.t_lado = ancho_fijo(campo("1920", "1920", alto=30, al_cambiar=self._actualizar_ejemplo), 76)
        self.t_comunes = combo([TAMANO_A_MANO, *servicio_tam.TAMANOS_COMUNES], al_cambiar=self._tamano_comun)
        self.t_pct = ancho_fijo(campo("50", "50", alto=30, al_cambiar=self._actualizar_ejemplo), 76)
        self.t_ancho = ancho_fijo(campo("1920", "1920", alto=30, al_cambiar=self._actualizar_ejemplo), 76)
        self.t_alto = ancho_fijo(campo("1080", "1080", alto=30, al_cambiar=self._actualizar_ejemplo), 76)
        self.t_ajuste = combo(servicio_tam.AJUSTES, al_cambiar=self._actualizar_ejemplo)
        px_ = lambda: etiqueta("px", 12, rol="secundario")
        self.caja_lado = en_widget(fila(self.t_lado, px_(), self.t_comunes, espacio=6))
        self.caja_pct = en_widget(fila(self.t_pct, etiqueta("% del tamaño original", 12, rol="secundario"), None, espacio=6))
        self.caja_ancho = en_widget(fila(etiqueta("Ancho", 12, rol="secundario"), self.t_ancho, px_(), None, espacio=6))
        self.caja_alto = en_widget(fila(etiqueta("Alto", 12, rol="secundario"), self.t_alto, px_(), None, espacio=6))
        self.t_no_ampliar = casilla("No ampliar las que ya son más pequeñas", True, al_cambiar=self._actualizar_ejemplo)
        self.t_formato = combo(servicio_tam.FORMATOS_SALIDA)
        self.lbl_ejemplo = etiqueta("", 12, 600, color=MARCA, envolver=True)
        self.lbl_ejemplo.setVisible(False)
        nota = etiqueta("Se reduce con Lanczos en luz lineal (lo más nítido sin IA) y se conservan el perfil de color y los "
                        "datos de la foto.", 11, rol="terciario", envolver=True)
        consejo = etiqueta("¿Quieres AMPLIAR una foto pequeña? Aquí se amplía sin inventar detalle y queda suave. "
                           "Para ampliar con IA usa Upscayl: es gratis, de código abierto y tiene .exe para Windows.",
                           11, rol="secundario", envolver=True)
        self.b_upscayl = boton("Abrir Upscayl en GitHub", "ghost", "externo", GRIS_ICONO, alto=28,
                               al_pulsar=lambda: webbrowser.open(UPSCAYL), ayuda=UPSCAYL)
        return [rotulado("Cambiar por", self.t_modo), self.caja_lado, self.caja_pct, self.caja_ancho, self.caja_alto,
                self.t_ajuste, self.t_no_ampliar, rotulado("Formato de salida", self.t_formato), self.lbl_ejemplo, nota,
                separador(), consejo, self.b_upscayl, self.marcas["resize"].plegable]

    def _cambio_modo_tamano(self, modo):
        self.caja_lado.setVisible(modo == "Lado mayor")
        self.caja_pct.setVisible(modo == "Porcentaje")
        self.caja_ancho.setVisible(modo in ("Ancho", "Ancho × alto"))
        self.caja_alto.setVisible(modo in ("Alto", "Ancho × alto"))
        self.t_ajuste.setVisible(modo == "Ancho × alto")
        self._actualizar_ejemplo()

    def _tamano_comun(self, nombre):
        lado = servicio_tam.TAMANOS_COMUNES.get(nombre)
        if lado:
            self.t_lado.setText(str(lado))
            self.t_comunes.setCurrentIndex(0)

    def opciones_tamano(self):
        """Las opciones de Redimensionar. ValueError si un número está mal escrito."""
        op = servicio_tam.OpcionesRedimension(modo=self.t_modo.currentText(), ajuste=self.t_ajuste.currentText(),
                                              no_ampliar=self.t_no_ampliar.isChecked(), formato=self.t_formato.currentText(),
                                              destino=self._destinos["resize"].destino(), marca=self.marcas["resize"].opciones())
        if op.modo == "Lado mayor":
            op.lado = _entero(self.t_lado, "Lado mayor")
        elif op.modo == "Porcentaje":
            try:
                op.porcentaje = float(self.t_pct.text().strip().replace(",", "."))
            except ValueError:
                raise ValueError("Escribe un número en «Porcentaje»") from None
            if not 1 <= op.porcentaje <= 1000:
                raise ValueError("«Porcentaje» tiene que estar entre 1 y 1000")
        if op.modo in ("Ancho", "Ancho × alto"):
            op.ancho = _entero(self.t_ancho, "Ancho")
        if op.modo in ("Alto", "Ancho × alto"):
            op.alto = _entero(self.t_alto, "Alto")
        return op

    def _actualizar_ejemplo(self, *_):
        """'foto.jpg: 4000×3000 → 1920×1440' con la primera de la lista, para ver el efecto antes de empezar."""
        rutas = self._listas["resize"].rutas()
        texto = ""
        if rutas:
            ruta = rutas[0]
            if ruta not in self._medidas:
                try:
                    from PIL import Image
                    with Image.open(ruta) as im:        # solo lee la cabecera: no carga la imagen
                        acostada = im.getexif().get(0x0112, 1) > 4      # foto de celular girada: se verá de pie
                        self._medidas[ruta] = (im.height, im.width) if acostada else im.size
                except Exception:
                    self._medidas[ruta] = None
            medidas = self._medidas[ruta]
            if medidas:
                try:
                    plan = servicio_tam.calcular(*medidas, self.opciones_tamano())
                except ValueError:
                    plan = None
                nombre = os.path.basename(ruta)
                nombre = nombre if len(nombre) <= 26 else nombre[:23] + "…"
                texto = (f"{nombre}: {medidas[0]}×{medidas[1]} → {plan[0]}×{plan[1]}" if plan
                         else f"{nombre}: {medidas[0]}×{medidas[1]} se queda igual")
        self.lbl_ejemplo.setText(texto)
        self.lbl_ejemplo.setVisible(bool(texto))

    # --- Quitar fondo --------------------------------------------------------------------
    def _opciones_fondo(self):
        from deus_machina.servicios.imagen import quitar_fondo as qf
        self.f_modelo = combo(list(qf.MODELOS), qf.MODELO_DEFECTO, al_cambiar=self._cambio_modelo)
        self.nota_modelo = etiqueta("", 11, rol="terciario", envolver=True)
        self.f_fondo = combo(qf.FONDOS, al_cambiar=self._cambio_fondo)
        self.muestra_color = QFrame()
        tam_fijo(self.muestra_color, 26, 26)
        self.b_color = boton("Elegir color", "ghost", "paleta", GRIS_ICONO, alto=28, al_pulsar=self._elegir_color)
        self.lbl_color = etiqueta(self._color_fondo, 12, rol="secundario")
        self.caja_color = en_widget(fila(self.muestra_color, self.lbl_color, None, self.b_color, espacio=8))
        self.lbl_imagen = etiqueta("Ninguna imagen elegida", 11, rol="secundario", recortar=Qt.TextElideMode.ElideMiddle)
        self.b_imagen = boton("Elegir…", "ghost", alto=28, al_pulsar=self._elegir_imagen_fondo)
        self.caja_imagen = en_widget(fila(self.lbl_imagen, self.b_imagen, espacio=6))
        self.f_sujeto = casilla("Recortar al sujeto", False)
        self.f_sujeto.setToolTip("Quita lo que sobra alrededor: la imagen queda del tamaño de lo que se recortó.")
        self.f_formato = combo(qf.FORMATOS_FONDO, "png", al_cambiar=self._cambio_fondo)
        self.nota_formato_fondo = etiqueta("", 11, rol="terciario", envolver=True)
        for w in (self.caja_color, self.caja_imagen):
            w.setVisible(False)
        self._pintar_color()
        self._cambio_modelo(self.f_modelo.currentText())
        self._cambio_fondo()
        return [rotulado("Modelo", self.f_modelo), self.nota_modelo, rotulado("Fondo", self.f_fondo), self.caja_color,
                self.caja_imagen, self.f_sujeto, rotulado("Guardar como", self.f_formato), self.nota_formato_fondo]

    def _pintar_color(self):
        estilo(self.muestra_color, f"background:{self._color_fondo}; border:1px solid rgba(128,128,128,0.6); border-radius:6px;")
        self.lbl_color.setText(self._color_fondo)

    def _cambio_modelo(self, modelo):
        from deus_machina.servicios.imagen import quitar_fondo as qf
        spec = qf.MODELOS[modelo]
        if modelo == qf.MODELO_FINO:
            falta = "" if qf.modelo_descargado(modelo) else f" Se descarga la primera vez ({spec['mb']} MB)."
            self.nota_modelo.setText("Bordes más limpios en pelo, pelaje y objetos delgados. Tarda varias veces más por "
                                     "imagen que el rápido." + falta)
        else:
            self.nota_modelo.setText("El de siempre: rápido y suficiente para la mayoría de las fotos.")

    def _cambio_fondo(self, *_):
        from deus_machina.servicios.imagen import quitar_fondo as qf
        fondo, formato = self.f_fondo.currentText(), self.f_formato.currentText()
        self.caja_color.setVisible(fondo == qf.FONDOS[1])
        self.caja_imagen.setVisible(fondo == qf.FONDOS[2])
        if formato == "jpg" and fondo == qf.FONDOS[0]:
            nota = "JPG no guarda transparencia: sin fondo, el resultado se guarda en PNG."
        elif formato == "png":
            nota = "PNG: sin pérdida. Es el que conserva mejor la transparencia."
        elif formato == "webp":
            nota = "WEBP: pesa mucho menos que PNG y también guarda la transparencia."
        else:
            nota = "JPG: el más ligero cuando la imagen lleva fondo."
        self.nota_formato_fondo.setText(nota)

    def _elegir_color(self):
        color = QColorDialog.getColor(QColor(self._color_fondo), self, "Color de fondo")
        if color.isValid():
            self._color_fondo = color.name()
            self._pintar_color()

    def _elegir_imagen_fondo(self):
        ruta, _ = QFileDialog.getOpenFileName(self.window(), "Elegir la imagen de fondo", "",
                                              filtro_dialogo("Imágenes", VALID_IMAGE_EXT))
        if ruta:
            self._imagen_fondo = os.path.normpath(ruta)
            self.lbl_imagen.setText(os.path.basename(ruta))

    def opciones_fondo(self):
        from deus_machina.servicios.imagen import quitar_fondo as qf
        op = qf.OpcionesFondo(destino=self._destinos["rembg"].destino(), modelo=self.f_modelo.currentText(),
                              fondo=self.f_fondo.currentText(), color=self._color_fondo, imagen=self._imagen_fondo,
                              al_sujeto=self.f_sujeto.isChecked(), formato=self.f_formato.currentText())
        if op.fondo == qf.FONDOS[2] and not os.path.isfile(op.imagen):
            raise ValueError("Elige la imagen que irá de fondo")
        return op

    # --- comportamiento ------------------------------------------------------------------
    def _cambio_pestana(self, valor):
        sub = PESTANAS[valor]
        self.pila.setCurrentIndex(list(PESTANAS.values()).index(sub))
        es_fondo = sub == "rembg"
        self.panel.widget.setVisible(not es_fondo)
        self.panel_fondo.widget.setVisible(es_fondo)
        if not es_fondo:
            self.panel.btn_iniciar.setText(TEXTO_INICIAR[sub])
        elif not self._precargado:
            # Al abrir la pestaña se precargan sus librerías (el modelo, al procesar)
            self._precargado = True
            from deus_machina.servicios.imagen import quitar_fondo
            quitar_fondo.precargar()

    def buscar_archivos(self):
        self._listas[self.submodo].buscar()

    def recibir_archivos(self, rutas):
        self._listas[self.submodo].agregar(rutas)

    def iniciar(self):
        sub = self.submodo
        destino = self._destinos[sub]
        rutas = self._listas[sub].rutas()
        extra = {"reservadas": set(), "reservadas_lock": threading.Lock()} if len(rutas) > 1 else {}
        try:
            self.marcas[sub].opciones()          # avisa antes de empezar si a la marca le falta algo
        except ValueError as e:
            self.marcas[sub].plegable.abrir()
            aviso(str(e), "aviso", self)
            return
        if sub == "resize":
            try:
                op = self.opciones_tamano()
            except ValueError as e:
                aviso(str(e), "aviso", self)
                return
            self.arrancar_lote(rutas, lambda ruta, ctx: servicio_tam.redimensionar(ruta, op, ctx), lista=self._listas[sub],
                               barra_destino=destino, en_paralelo=True, extra=extra, detallar_ok=True)
            return
        al_terminar = None
        if sub == "convert":
            op = servicio.OpcionesImagen(submodo=sub, destino=destino.destino())
            op.formato = self.c_formato.currentText()
            op.ico_tam = self.c_ico_tam.currentText()
            op.ico_subtamanos = self.c_ico_sub.isChecked()
            op.marca = self.marcas["convert"].opciones()
        else:
            op = self._opciones_de_comprimir(destino.destino())
            # El peso real: se suma conforme sale cada imagen (los archivos pueden moverse después)
            pesos, candado = {"origen": 0, "salida": 0}, threading.Lock()

            def _sumar(origen, salida):
                try:
                    o, s = os.path.getsize(origen), os.path.getsize(salida)
                except OSError:
                    return
                with candado:
                    pesos["origen"] += o
                    pesos["salida"] += s
            extra["al_resultado"] = _sumar

            def al_terminar(_report, cancelado):
                self.panel.estado("Cancelado" if cancelado else "Completado", NARANJA if cancelado else MARCA)
                if pesos["origen"]:
                    self._peso_real = servicio.peso_real(pesos["origen"], pesos["salida"])
                    self._actualizar_estimacion()
        self.arrancar_lote(rutas, lambda ruta, ctx: servicio.convertir(ruta, op, ctx), lista=self._listas[sub],
                           barra_destino=destino, en_paralelo=True, extra=extra, al_terminar=al_terminar)

    def iniciar_fondo(self):
        from deus_machina.servicios.imagen import quitar_fondo
        try:
            op = self.opciones_fondo()
        except ValueError as e:
            aviso(str(e), "aviso", self)
            return
        def _fin(_report, cancelado):
            self.panel_fondo.estado("Cancelado" if cancelado else "Completado", NARANJA if cancelado else MARCA)
            self._cambio_modelo(self.f_modelo.currentText())     # si se acaba de descargar el modelo, ya no lo anuncia

        self.control_fondo.arrancar(self._listas["rembg"].rutas(), lambda ruta, ctx: quitar_fondo.recortar(ruta, op, ctx),
                                    lista=self._listas["rembg"], barra_destino=self._destinos["rembg"], carril=carril_ia,
                                    clave_ia="rembg", uso_modelo=gestor_ia.en_uso("rembg"), al_terminar=_fin)
