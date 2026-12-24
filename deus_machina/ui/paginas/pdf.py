# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Herramientas PDF: unir, dividir, organizar, convertir (imágenes, Word y Office), comprimir, marcar, proteger y reparar."""
import os

from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import QFileDialog, QLineEdit, QMenu, QStackedWidget, QVBoxLayout, QWidget

from deus_machina.nucleo.archivos import VALID_PDF_EXT
from deus_machina.nucleo.trabajos import LoteTrabajo
from deus_machina.servicios import pdf as servicio
from deus_machina.servicios import pdf_editar, pdf_extra, pdf_word
from deus_machina.servicios.lotes import Contexto
from deus_machina.ui.actividad import actividad
from deus_machina.ui.dialogos.resumen import mostrar_resumen
from deus_machina.ui.paginas.base import Pagina as PaginaBase
from deus_machina.ui.paginas.base import dos_columnas
from deus_machina.ui.paginas.pdf_previa import PreviaMarca
from deus_machina.ui.puente import en_hilo, en_ui, en_ui_espera
from deus_machina.ui.tema.tokens import MARCA, ROJO_TEXTO
from deus_machina.ui.widgets.avisos import advertir, aviso, error, preguntar
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.base import (alto_fijo, alto_maximo, alto_minimo, ancho_fijo, boton, campo, casilla, columna, combo, en_widget,
                                          etiqueta, fila, rotulado, separador, tarjeta)
from deus_machina.ui.widgets.hojas import Hojas
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_accion import ALTO_PANEL, PanelAccion
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.segmentado import Interruptor, Segmentado
from deus_machina.ui.widgets.vista_marca import Deslizador, RejillaPosicion

PESTANAS = ["Unir", "Dividir", "Organizar", "Convertir", "Comprimir", "Marcar", "Proteger", "Reparar"]
UNI, DIV, ORG, CON, COM, MAR, PRO, REP = range(len(PESTANAS))
TEXTO_INICIAR = ["GENERAR UNIÓN", "EXTRAER PÁGINAS", "GUARDAR PDF", "EJECUTAR CONVERSIÓN", "OPTIMIZAR PDF", "MARCAR PDF",
                 "PONER CONTRASEÑA", "REPARAR PDF"]
IMG_A_PDF, PDF_A_IMG, PDF_A_WORD, OFFICE_A_PDF = "Imágenes a PDF", "PDF a imágenes", "PDF a Word", "Word, Excel o PowerPoint a PDF"
# Cada forma de convertir y lo que admite
CONVERSIONES = {IMG_A_PDF: frozenset(servicio.EXT_IMAGENES_PDF), PDF_A_IMG: frozenset(VALID_PDF_EXT),
                PDF_A_WORD: frozenset(VALID_PDF_EXT), OFFICE_A_PDF: frozenset(pdf_editar.EXT_OFFICE)}
# Para elegirla al soltar archivos desde otra pantalla: «Convertir» se abre en sus cuatro
HERRAMIENTAS = [par for p in PESTANAS for par in (CONVERSIONES.items() if p == PESTANAS[CON] else [(p, frozenset(VALID_PDF_EXT))])]
HOJAS, DE_DENTRO = "Cada página", "Las de dentro"
# Qué se le pide escribir en cada forma de dividir: (rótulo, ejemplo)
PIDE_DIVIDIR = {"extraer": ("Páginas (ej: 1-3, 5)", "1-3, 5"), "rangos": ("Rangos, uno por PDF (ej: 1-3, 4-10)", "1-3, 4-10"),
                "cada": ("Cada cuántas páginas", "2"), "paginas": None}


class _Trabajo:
    """Una operación de PDF con su barra de acción (cada pestaña puede trabajar a la vez)."""

    def __init__(self, pagina, titulo, texto_boton, al_iniciar):
        self.pagina = pagina
        self.titulo = titulo
        self.ocupado = False
        self.panel = PanelAccion(texto_boton, al_iniciar)
        self.lote = LoteTrabajo("pdf")
        self.hilo = None
        self._carpeta = None
        self._aid = None

    def correr(self, fn, destino_barra=None):
        """fn(ctx) corre en un hilo: devuelve el texto final o la lista del reporte."""
        if self.ocupado:
            return
        self.ocupado = True
        self.lote.cortar = False
        self.panel.trabajando(True)
        self.panel.progreso(0)
        self.panel.estado("Procesando...")
        self._carpeta = None
        self._aid = actividad.iniciar("pdf", self.titulo)

        def _salida(carpeta):
            self._carpeta = carpeta
            if destino_barra:
                destino_barra.registrar_salida(carpeta)

        def _progreso(f):
            self.panel.progreso(f)
            actividad.actualizar(self._aid, fraccion=f)

        ctx = Contexto(lote=self.lote,
                       al_estado=lambda t, c=None: en_ui(self.panel.estado, t, c),
                       al_progreso=lambda f: en_ui(_progreso, f),
                       al_salida=lambda c: en_ui(_salida, c))

        def _hilo():
            try:
                en_ui(self._fin, fn(ctx), None)
            except servicio.ErrorPDF as e:
                en_ui(self._fin, None, str(e))
            except servicio.FaltaGhostscript:
                en_ui(self._falta_gs)
            except Exception as e:
                print(f"[PDF] {self.titulo}: {e}")
                en_ui(self._fin, None, f"Error: {e}")

        self.hilo = en_hilo(_hilo, nombre="dmt_pdf")

    def _falta_gs(self):
        self._fin(None, "Falta Ghostscript")
        error(self.pagina.window(), "Falta Componente",
              "Para una compresión segura y profesional, necesitas instalar Ghostscript.\n\n"
              "1. Descárgalo de: ghostscript.com/download\n2. Instálalo y reinicia la app.")

    def _fin(self, resultado, fallo):
        self.ocupado = False
        self.panel.trabajando(False)
        if fallo:
            self.panel.estado(fallo, ROJO_TEXTO)
            actividad.terminar(self._aid, "error", fallo)
            return
        self.panel.progreso(1)
        if isinstance(resultado, list):
            self.panel.estado("Terminado", MARCA)
            actividad.terminar(self._aid, "ok", carpeta=self._carpeta)
            mostrar_resumen(self.pagina.window(), resultado, self.titulo, self._carpeta)
        else:
            self.panel.estado(resultado, MARCA)
            actividad.terminar(self._aid, "ok", resultado, carpeta=self._carpeta)


class Pagina(PaginaBase):
    clave = "pdf"

    def __init__(self, ventana):
        super().__init__(ventana)
        # Son ocho: en su versión compacta caben junto al título incluso con la ventana al mínimo
        self.tabs = Segmentado(PESTANAS, alto=36, compacto=True, al_cambiar=self._cambio_pestana)
        cuerpo = self.armar(extras=(self.tabs,))
        self.pila = QStackedWidget()
        cuerpo.addWidget(self.pila, 1)
        self.pila_paneles = QStackedWidget()
        alto_fijo(self.pila_paneles, ALTO_PANEL)
        self._raiz.addWidget(self.pila_paneles)

        titulos = ["Unión de PDFs", "División de PDF", "Organizar PDF", "Conversión de PDF", "Compresión de PDF",
                   "Marcar PDF", "Contraseña de PDF", "Reparación de PDF"]
        acciones = [self.iniciar_union, self.iniciar_division, self.iniciar_organizar, self.iniciar_conversion,
                    self.iniciar_compresion, self.iniciar_marcar, self.iniciar_proteger, self.iniciar_reparacion]
        self.trabajos = [_Trabajo(self, t, TEXTO_INICIAR[i], acciones[i]) for i, t in enumerate(titulos)]
        for trabajo in self.trabajos:
            self.pila_paneles.addWidget(trabajo.panel.widget)
        m = self.m

        def _lista(icono_, titulo, detalle, **kw):
            kw.setdefault("extensiones", VALID_PDF_EXT)
            kw.setdefault("nombre_filtro", "PDF")
            kw.setdefault("no_es", "un PDF")
            kw.setdefault("miniaturas", True)       # la primera página del PDF o la imagen, en cada fila
            return ListaArchivos(icono_, m.relleno, m.brillante, titulo_vacio=titulo, detalle_vacio=detalle, **kw)

        # --- Unir ---
        self.l_unir = _lista(m.icono, "Agrega los PDF que quieres unir", "Quedan en el orden de la lista: luego puedes moverlos.",
                             sufijo_vacio="Ningún PDF agregado", reordenable=True, repetidos=True, detalle_fn=_paginas_de)
        # «Horizontal» es de la hoja A4: encenderlo enciende «Forzar A4», y apagar «Forzar A4» lo apaga
        self.i_a4 = Interruptor(False, m.relleno, al_cambiar=lambda a4: a4 or self.i_hor.setChecked(False))
        self.i_hor = Interruptor(False, m.relleno, al_cambiar=lambda hor: hor and self.i_a4.setChecked(True))
        self.e_nombre = campo("", servicio.NOMBRE_UNIDO)
        self.d_unir = BarraDestino("PDF_UNIDOS", self.l_unir.rutas)
        self.pila.addWidget(self._pestana(self.l_unir, [
            rotulado("Nombre del PDF unido", self.e_nombre),
            fila(etiqueta("Forzar A4", 13, 600), None, self.i_a4), fila(etiqueta("Horizontal", 13, 600), None, self.i_hor),
            etiqueta("Se conservan los marcadores de cada PDF y se agrega uno con el nombre de cada archivo.", 11,
                     rol="terciario", envolver=True)], self.d_unir))

        # --- Dividir ---
        self.l_div = _lista(m.icono, "Elige el PDF que quieres dividir", "Suéltalo en cualquier parte de la ventana o elígelo aquí.",
                            sufijo_vacio="Ningún PDF seleccionado", detalle_fn=_paginas_de, varios=False)
        self.c_modo_div = combo([t for t, _c in servicio.MODOS_DIVIDIR], al_cambiar=self._cambio_modo_div)
        self.lbl_paginas = etiqueta("", 12, rol="secundario")
        self.e_paginas = campo("", "1-3, 5")
        self.d_div = BarraDestino("PDF_SPLIT", self.l_div.rutas)
        self.pila.addWidget(self._pestana(self.l_div, [rotulado("Cómo dividir", self.c_modo_div), self.lbl_paginas,
                                                       self.e_paginas], self.d_div))
        self._cambio_modo_div()

        # --- Organizar: miniaturas para reordenar, girar y quitar páginas ---
        self.hojas = Hojas(m.relleno, m.brillante)
        self.hojas.cambio.connect(self._cambio_hojas)
        self._org_ruta = None
        self._org_lectura = 0          # cuál lectura de miniaturas es la vigente (si se cambia de PDF a media lectura)
        self.lbl_org = etiqueta("Elige un PDF: sus páginas aparecen aquí para acomodarlas.", 13, rol="secundario", envolver=True)
        self.b_org_abrir = boton("Elegir PDF", "normal", "archivo", al_pulsar=self._elegir_pdf_organizar)
        zona_org = QWidget()
        lay_org = QVBoxLayout(zona_org)
        lay_org.setContentsMargins(0, 0, 0, 0)
        lay_org.setSpacing(8)
        lay_org.addLayout(fila(self.b_org_abrir, self.lbl_org, None, espacio=10))
        pozo_org = tarjeta("pozo")
        lay_pozo = QVBoxLayout(pozo_org)
        lay_pozo.setContentsMargins(8, 8, 8, 8)
        lay_pozo.addWidget(self.hojas)
        lay_org.addWidget(pozo_org, 1)
        self.e_org_sel = campo("", "ej: 2-5, 8")
        self.d_org = BarraDestino("PDF_ORGANIZADO", lambda: [self._org_ruta] if self._org_ruta else [])
        self.pila.addWidget(self._pestana(zona_org, [
            etiqueta("Mueve las hojas con el ratón para cambiar el orden. Haz clic en una (Ctrl o Mayús para varias) y usa los botones.",
                     11, rol="terciario", envolver=True),
            fila(boton("Girar ⟲", "normal", alto=32, al_pulsar=lambda: self.hojas.girar(270)),
                 boton("Girar ⟳", "normal", alto=32, al_pulsar=lambda: self.hojas.girar(90)), espacio=6),
            fila(boton("Quitar / devolver", "normal", "papelera", alto=32, al_pulsar=self.hojas.quitar),
                 boton("Todas", "ghost", alto=32, al_pulsar=self.hojas.selectAll), espacio=6),
            rotulado("Elegir por número", fila(self.e_org_sel, boton("Elegir", "ghost", alto=32, al_pulsar=self._elegir_rango), espacio=6)),
            boton("Deshacer todo", "ghost", "deshacer", alto=30, al_pulsar=self.hojas.recuperar_todo),
            etiqueta("Se guarda una copia «_organizado.pdf»: el original no se toca.", 11, rol="terciario", envolver=True)],
            self.d_org))

        # --- Convertir ---
        self.modo_conv = combo([IMG_A_PDF, PDF_A_IMG, PDF_A_WORD, OFFICE_A_PDF], al_cambiar=self._cambio_conv)
        self.pila_conv = QStackedWidget()
        self.l_img = _lista("image", "Agrega las imágenes para el PDF", "Cada imagen será una página, en el orden de la lista.",
                            sufijo_vacio="Ninguna imagen agregada", reordenable=True, repetidos=True,
                            extensiones=servicio.EXT_IMAGENES_PDF, nombre_filtro="Imágenes", no_es="una imagen admitida")
        self.l_p2i = _lista(m.icono, "Elige el PDF que quieres convertir", "Suéltalo en cualquier parte de la ventana o elígelo aquí.",
                            sufijo_vacio="Ningún PDF seleccionado", detalle_fn=_paginas_de, varios=False)
        self.l_office = _lista("pdf", "Agrega los documentos de Word, Excel o PowerPoint",
                               "Cada uno sale como un PDF, como lo imprime su propio programa.",
                               sufijo_vacio="Ningún documento agregado", extensiones=pdf_editar.EXT_OFFICE,
                               nombre_filtro="Documentos de Office", no_es="un documento de Office")
        self.pila_conv.addWidget(self.l_img)
        self.pila_conv.addWidget(self.l_p2i)
        self.pila_conv.addWidget(self.l_office)
        # Sin A4 de fábrica y a 300 DPI: el DPI vale con o sin A4 (sin A4 decide el tamaño de la hoja)
        self.i_img_a4 = Interruptor(False, m.relleno, al_cambiar=self._cambio_a4)
        self.s_dpi = Segmentado(["150 DPI", "300 DPI"], f"{servicio.IMG_PDF_DPI} DPI", compacto=True, expandir=True)
        self.lbl_dpi = etiqueta("", 11, rol="terciario", envolver=True)
        self.i_margen = Interruptor(False, m.relleno)
        self.i_img_hor = Interruptor(False, m.relleno)
        self.c_fmt = combo(["jpg", "png"])
        self.s_que = Segmentado([HOJAS, DE_DENTRO], al_cambiar=self._cambio_que, expandir=True, compacto=True)
        self.c_dpi = combo([f"{d} DPI" for d in servicio.DPIS_IMAGEN], f"{servicio.PDF_IMG_DPI} DPI")
        self.e_pag_conv = campo("", "Todas (o 1-3, 5)")
        self.lbl_que = etiqueta("", 11, rol="terciario", envolver=True)
        self.lbl_word = etiqueta("Sale un Word editable que se parece a la hoja: columnas, tablas, figuras, encabezados y pies. "
                                 "La letra puede cambiar un poco. Si el PDF es un escaneo, hazlo buscable antes en Extractor de texto.",
                                 11, rol="terciario", envolver=True)
        self.caja_i2p = QWidget()
        lay_i2p = QVBoxLayout(self.caja_i2p)
        lay_i2p.setContentsMargins(0, 0, 0, 0)
        lay_i2p.setSpacing(8)
        lay_i2p.addLayout(fila(etiqueta("Forzar A4", 13, 600), None, self.i_img_a4))
        lay_i2p.addWidget(self.s_dpi)
        lay_i2p.addWidget(self.lbl_dpi)
        self.fila_margen = en_widget(fila(etiqueta("Incluir margen", 13, 600), None, self.i_margen))
        self.fila_hor = en_widget(fila(etiqueta("Horizontal", 13, 600), None, self.i_img_hor))
        lay_i2p.addWidget(self.fila_margen)
        lay_i2p.addWidget(self.fila_hor)
        self._cambio_a4(self.i_img_a4.isChecked())
        self.caja_p2i = QWidget()
        lay_p2i = QVBoxLayout(self.caja_p2i)
        lay_p2i.setContentsMargins(0, 0, 0, 0)
        lay_p2i.setSpacing(8)
        lay_p2i.addLayout(rotulado("Imágenes que salen", self.s_que))
        lay_p2i.addWidget(self.lbl_que)
        self.caja_hojas = QWidget()                 # formato y resolución: solo al sacar cada página como imagen
        lay_hojas = QVBoxLayout(self.caja_hojas)
        lay_hojas.setContentsMargins(0, 0, 0, 0)
        lay_hojas.setSpacing(8)
        lay_hojas.addLayout(fila(rotulado("Formato", self.c_fmt), rotulado("Resolución", self.c_dpi)))
        lay_p2i.addWidget(self.caja_hojas)
        self.caja_p2i.setVisible(False)
        self.caja_pag_conv = QWidget()              # qué páginas: para PDF a imágenes y PDF a Word
        lay_pag = QVBoxLayout(self.caja_pag_conv)
        lay_pag.setContentsMargins(0, 0, 0, 0)
        lay_pag.addLayout(rotulado("Páginas (vacío = todas)", self.e_pag_conv))
        self.caja_pag_conv.setVisible(False)
        self.lbl_word.setVisible(False)
        self.lbl_office = etiqueta("", 11, rol="terciario", envolver=True)
        self.lbl_office.setVisible(False)
        self.d_conv = BarraDestino("PDF_CONV", self._archivos_conversion)
        self.pila.addWidget(self._pestana(self.pila_conv, [rotulado("Qué convertir", self.modo_conv), self.caja_i2p, self.caja_p2i,
                                                           self.caja_pag_conv, self.lbl_word, self.lbl_office], self.d_conv))
        self._cambio_que()

        # --- Comprimir ---
        self.l_comp = _lista(m.icono, "Agrega los PDF que quieres optimizar", "Suéltalos en cualquier parte de la ventana o elígelos aquí.",
                             sufijo_vacio="Ningún PDF seleccionado")
        self.l_comp.cambio.connect(self._estimar)
        self.c_nivel = combo(servicio.NIVELES_COMPRESION, servicio.NIVELES_COMPRESION[1], al_cambiar=self._estimar)
        self.lbl_estim = etiqueta("Peso Actual: --  ➜  Estimado: --", 12, 600, envolver=True)
        self.i_gris = Interruptor(False, m.relleno)
        self.d_comp = BarraDestino("PDF_OPTIMIZADO", self.l_comp.rutas)
        self.pila.addWidget(self._pestana(self.l_comp, [
            rotulado("Nivel de optimización", self.c_nivel),
            etiqueta("Solo comprime imágenes · Mantiene texto vectorial · Anti-corrupción", 11, rol="terciario", envolver=True),
            self.lbl_estim,
            fila(etiqueta("Escala de grises", 13, 600), None, self.i_gris),
            etiqueta("Deja todo el PDF en blanco y negro con grises (sale como «_gris.pdf»). Útil para imprimir o pesar menos.",
                     11, rol="terciario", envolver=True)], self.d_comp))

        # --- Marcar: números de página y marca de agua ---
        self.l_marcar = _lista(m.icono, "Agrega los PDF que quieres marcar", "Suéltalos en cualquier parte de la ventana o elígelos aquí.",
                               sufijo_vacio="Ningún PDF seleccionado", detalle_fn=_paginas_de)
        previa = self._pedir_previa
        self.i_numerar = Interruptor(True, m.relleno, al_cambiar=previa)
        self.c_num_pos = combo(pdf_editar.POSICIONES, al_cambiar=previa)
        self.c_num_fmt = combo(pdf_editar.FORMATOS_NUMERO, al_cambiar=previa)
        self.e_num_ini = campo("1", "1", alto=30, al_cambiar=previa)
        self.chk_portada = casilla("Sin número en la primera página (portada)", al_cambiar=previa)
        self.e_mar_pag = campo("", "Todas · ej: 2-10", alto=30, al_cambiar=previa)
        self.c_marca = combo(pdf_editar.MARCAS, al_cambiar=self._cambio_marca)
        self.e_marca_txt = campo("CONFIDENCIAL", "Texto de la marca de agua", alto=30, al_cambiar=previa)
        self.c_marca_color = combo(list(pdf_editar.COLORES_MARCA), al_cambiar=previa)
        self.c_marca_dir = combo(pdf_editar.DIRECCIONES, al_cambiar=previa)
        # El texto y la imagen recuerdan cada uno su tamaño
        self._marca_tam = {pdf_editar.MARCAS[1]: round(pdf_editar.TAMANO_TEXTO * 100),
                           pdf_editar.MARCAS[2]: round(pdf_editar.TAMANO_IMAGEN * 100)}
        self.d_marca_tam = Deslizador(self._marca_tam[pdf_editar.MARCAS[1]], 5)
        self.d_marca_tam.cambio.connect(self._cambio_marca_tam)
        self.d_marca_opac = Deslizador(25)
        self.d_marca_opac.cambio.connect(previa)
        self.r_marca_pos = RejillaPosicion(pdf_editar.POSICIONES_MARCA, "Al centro", m.relleno, m.brillante)
        self.r_marca_pos.cambio.connect(self._cambio_marca_pos)
        self.lbl_marca_pos = etiqueta("Al centro", 12, 600, envolver=True)
        self._marca_centro = (0.5, 0.5)
        self.previa_marca = PreviaMarca(m.brillante)
        self.previa_marca.movida.connect(self._marca_arrastrada)
        self.l_marcar.cambio.connect(previa)
        self.l_marcar.vista.selectionModel().currentChanged.connect(previa)
        self._marca_imagen = ""
        self.lbl_marca_img = etiqueta("Ninguna imagen elegida", 11, rol="secundario")
        self.caja_marca_txt = en_widget(columna(self.e_marca_txt, rotulado("Color", self.c_marca_color),
                                                rotulado("Dirección", self.c_marca_dir), espacio=6))
        self.caja_marca_img = en_widget(fila(self.lbl_marca_img, None,
                                             boton("Elegir…", "ghost", alto=28, al_pulsar=self._elegir_marca_imagen), espacio=6))
        valores = fila(*[boton(f"{v} %", "ghost", alto=26, al_pulsar=lambda v=v: self.d_marca_opac.fijar(v))
                         for v in (15, 25, 40, 60)], espacio=4)
        self.caja_marca_comun = en_widget(columna(
            rotulado("Dónde", fila(self.r_marca_pos, columna(self.lbl_marca_pos, etiqueta(
                "O arrástrala en la vista previa.", 11, rol="terciario", envolver=True), None, espacio=2), espacio=12)),
            rotulado("Tamaño", self.d_marca_tam),
            rotulado("Transparencia (cuánto se ve)", self.d_marca_opac), valores, espacio=8))
        self.d_marcar = BarraDestino("PDF_MARCADO", self.l_marcar.rutas)
        zona_marcar = QWidget()
        lay_marcar = QVBoxLayout(zona_marcar)
        lay_marcar.setContentsMargins(0, 0, 0, 0)
        lay_marcar.setSpacing(12)
        lay_marcar.addWidget(alto_maximo(alto_minimo(self.l_marcar, 150), 190))     # en una ventana baja ceden los dos: la lista y la hoja
        lay_marcar.addWidget(self.previa_marca, 1)
        self.pila.addWidget(self._pestana(zona_marcar, [
            fila(etiqueta("Números de página", 13, 600), None, self.i_numerar),
            rotulado("Dónde", self.c_num_pos), rotulado("Cómo se ve", self.c_num_fmt),
            fila(etiqueta("Empezar en", 12, rol="secundario"), ancho_fijo(self.e_num_ini, 64), None, espacio=6),
            self.chk_portada,
            rotulado("Solo en estas páginas (opcional)", self.e_mar_pag),
            separador(),
            rotulado("Marca de agua", self.c_marca), self.caja_marca_txt, self.caja_marca_img, self.caja_marca_comun],
            self.d_marcar))
        self._cambio_marca()

        # --- Proteger: poner o quitar contraseña ---
        self.l_prot = _lista(m.icono, "Agrega los PDF que quieres proteger o desbloquear",
                             "Suéltalos en cualquier parte de la ventana o elígelos aquí.", sufijo_vacio="Ningún PDF seleccionado")
        self.s_prot = Segmentado(["Poner contraseña", "Quitar contraseña"], expandir=True, compacto=True,
                                 al_cambiar=self._cambio_proteger)
        self.e_clave = campo("", "Contraseña", alto=30)
        self.e_clave.setEchoMode(QLineEdit.EchoMode.Password)
        self.e_clave2 = campo("", "Repite la contraseña", alto=30)
        self.e_clave2.setEchoMode(QLineEdit.EchoMode.Password)
        self.chk_ver_clave = casilla("Mostrar", al_cambiar=self._ver_clave)
        self.chk_imprimir = casilla("Permitir imprimir", True)
        self.chk_copiar = casilla("Permitir copiar el texto", False)
        self.caja_permisos = en_widget(columna(self.e_clave2, self.chk_imprimir, self.chk_copiar, espacio=6))
        self.lbl_prot = etiqueta("", 11, rol="terciario", envolver=True)
        self.d_prot = BarraDestino("PDF_PROTEGIDO", self.l_prot.rutas)
        self.pila.addWidget(self._pestana(self.l_prot, [
            self.s_prot, fila(self.e_clave, self.chk_ver_clave, espacio=6), self.caja_permisos, self.lbl_prot], self.d_prot))
        self._cambio_proteger()

        # --- Reparar ---
        self.l_rep = _lista(m.icono, "Agrega los PDF que no abren o dan error", "Suéltalos en cualquier parte de la ventana o elígelos aquí.",
                            sufijo_vacio="Ningún PDF seleccionado")
        self.d_rep = BarraDestino("PDF_REPARADOS", self.l_rep.rutas)
        self.pila.addWidget(self._pestana(self.l_rep, [
            etiqueta("Intenta recuperar PDF dañados: descargas cortadas, archivos que «no se pueden abrir» o con la "
                     "estructura rota.", 12, envolver=True),
            etiqueta("Crea una copia «_reparado.pdf»; tu archivo original no se toca. Si faltan partes del archivo, se "
                     "rescatan las páginas que se puedan leer. Un PDF con contraseña no está dañado: pide su clave. Y si el "
                     "archivo no es un PDF (una foto, una página web…), se dice qué es.",
                     11, rol="terciario", envolver=True)], self.d_rep))

    # --- armado ----------------------------------------------------------------------
    def _pestana(self, izquierda, opciones, destino):
        panel = PanelOpciones("Opciones", "ajustes", self.m.brillante)
        panel.agregar(*opciones)
        panel.al_pie(destino)
        w = QWidget()
        w.setLayout(dos_columnas(izquierda, panel))
        return w

    # --- comportamiento ------------------------------------------------------------------
    @property
    def extensiones(self):
        if PESTANAS.index(self.tabs.valor()) == CON:
            return CONVERSIONES[self.modo_conv.currentText()]
        return frozenset(VALID_PDF_EXT)

    @property
    def extensiones_soltar(self):
        """En Convertir cabe todo lo que se puede convertir: al soltarlo se pone el modo que le toca."""
        if PESTANAS.index(self.tabs.valor()) == CON:
            return frozenset().union(*CONVERSIONES.values())
        return self.extensiones

    def elegir_herramienta(self, nombre):
        if nombre in CONVERSIONES:
            self.tabs.fijar(PESTANAS[CON], emitir=True)
            self.modo_conv.setCurrentText(nombre)
            return True
        return super().elegir_herramienta(nombre)

    def _acomodar_conversion(self, rutas):
        """
        Lo que se suelta en Convertir manda sobre lo que esté elegido en «Qué convertir». Devuelve los archivos que
        entran; con un PDF pregunta si va a imágenes o a Word (vacío si se cancela).
        """
        def _admitidos(modo):
            return [r for r in rutas if os.path.splitext(r)[1].lower() in CONVERSIONES[modo]]

        actual = self.modo_conv.currentText()
        if _admitidos(actual):
            return _admitidos(actual)
        posibles = [m for m in CONVERSIONES if _admitidos(m)]
        if len(posibles) > 1:
            menu = QMenu(self)
            titulo = QAction("¿A qué lo convertimos?", menu)
            titulo.setEnabled(False)
            menu.addAction(titulo)
            menu.addSeparator()
            for m in posibles:
                menu.addAction(m).setData(m)
            elegida = menu.exec(QCursor.pos())
            posibles = [elegida.data()] if elegida is not None and elegida.data() else []
        if not posibles:
            return []
        self.modo_conv.setCurrentText(posibles[0])
        return _admitidos(posibles[0])

    def _cambio_pestana(self, valor):
        i = PESTANAS.index(valor)
        self.pila.setCurrentIndex(i)
        self.pila_paneles.setCurrentIndex(i)
        if i == MAR:
            self._pedir_previa()

    def _cambio_conv(self, *_):
        valor = self.modo_conv.currentText()
        es_img, office = valor == IMG_A_PDF, valor == OFFICE_A_PDF
        self.pila_conv.setCurrentIndex(2 if office else (0 if es_img else 1))
        self.caja_i2p.setVisible(es_img)
        self.caja_p2i.setVisible(valor == PDF_A_IMG)
        self.caja_pag_conv.setVisible(not es_img and not office)
        self.lbl_office.setVisible(office)
        if office:
            hay, lo = pdf_editar.office_instalado(), pdf_editar.buscar_libreoffice()
            self.lbl_office.setText("Se usa el Microsoft Office de esta PC: el PDF sale igual que si lo imprimieras desde Word, "
                                    "Excel o PowerPoint." if hay else ("Se usa LibreOffice." if lo else
                                    "Hace falta Microsoft Office o LibreOffice (gratis) instalado en esta PC."))
        self.lbl_word.setVisible(valor == PDF_A_WORD)

    def _cambio_a4(self, a4, *_):
        """Margen y horizontal son de la hoja A4; el DPI vale siempre, pero dice otra cosa con o sin A4."""
        self.fila_margen.setEnabled(bool(a4))
        self.fila_hor.setEnabled(bool(a4))
        self.lbl_dpi.setText("En la hoja A4, las imágenes más grandes se reducen a esa resolución." if a4 else
                             "Cada hoja mide lo que la imagen impresa a esa resolución, con todos sus píxeles "
                             "(a 300 DPI, una foto de 2480×3508 queda en tamaño A4).")

    def _cambio_que(self, *_):
        """Cada página como imagen (con formato y resolución) o las imágenes que el PDF trae dentro, tal cual."""
        hojas = self.s_que.valor() == HOJAS
        self.caja_hojas.setVisible(hojas)
        self.lbl_que.setText("Una imagen de cada página completa, a la resolución que elijas." if hojas else
                             "Las fotos e ilustraciones que el PDF trae dentro, en su calidad original (sin volver a comprimir).")

    def _cambio_modo_div(self, *_):
        pide = PIDE_DIVIDIR[self._modo_div()]
        self.lbl_paginas.setVisible(pide is not None)
        self.e_paginas.setVisible(pide is not None)
        if pide:
            self.lbl_paginas.setText(pide[0])
            self.e_paginas.setPlaceholderText(pide[1])
        self.trabajos[DIV].panel.btn_iniciar.setText("EXTRAER PÁGINAS" if self._modo_div() == "extraer" else "DIVIDIR PDF")

    def _modo_div(self):
        return servicio.MODOS_DIVIDIR[max(0, self.c_modo_div.currentIndex())][1]

    def _archivos_conversion(self):
        return self._lista_conversion().rutas()

    def _lista_conversion(self):
        modo = self.modo_conv.currentText()
        return self.l_img if modo == IMG_A_PDF else (self.l_office if modo == OFFICE_A_PDF else self.l_p2i)

    def _estimar(self, *_):
        rutas = self.l_comp.rutas()
        self.lbl_estim.setText(servicio.estimar_compresion(rutas, self.c_nivel.currentText()) if rutas
                               else "Peso Actual: --  ➜  Estimado: --")

    def _lista_actual(self):
        i = PESTANAS.index(self.tabs.valor())
        if i == CON:
            return self._lista_conversion()
        return {UNI: self.l_unir, DIV: self.l_div, COM: self.l_comp, MAR: self.l_marcar, PRO: self.l_prot, REP: self.l_rep}.get(i)

    def buscar_archivos(self):
        if PESTANAS.index(self.tabs.valor()) == ORG:
            self._elegir_pdf_organizar()
            return
        self._lista_actual().buscar()

    def recibir_archivos(self, rutas):
        i = PESTANAS.index(self.tabs.valor())
        if i == CON:
            entran = self._acomodar_conversion(rutas)
            if not entran:
                return
            if len(entran) < len(rutas):
                n = len(rutas) - len(entran)
                aviso(f"{n} archivo{'s' if n != 1 else ''} no es para «{self.modo_conv.currentText()}».", "aviso", self)
            rutas = entran
        if i == DIV:
            self.l_div.fijar(rutas[:1])
        elif i == ORG:
            self.abrir_para_organizar(rutas[0])
        elif i == CON and self.modo_conv.currentText() in (PDF_A_IMG, PDF_A_WORD):
            self.l_p2i.fijar(rutas[:1])
        else:
            self._lista_actual().agregar(rutas)

    def trabajos_en_curso(self):
        return [t.titulo for t in self.trabajos if t.ocupado]

    def detener_todo(self):
        """Al cerrar: Ghostscript se corta (si no, seguiría corriendo solo) y su salida a medias se borra."""
        for t in self.trabajos:
            if t.ocupado:
                t.lote.cortar = True

    def hilos_en_curso(self):
        return [t.hilo for t in self.trabajos if t.ocupado and t.hilo is not None]

    # --- Organizar ---------------------------------------------------------------------------
    def _elegir_pdf_organizar(self):
        ruta, _ = QFileDialog.getOpenFileName(self.window(), "Elegir el PDF", "", "PDF (*.pdf)")
        if ruta:
            self.abrir_para_organizar(os.path.normpath(ruta))

    def abrir_para_organizar(self, ruta):
        """Muestra las páginas del PDF; las miniaturas se leen en un hilo y van apareciendo."""
        try:
            total = servicio.revisar_pdf(ruta)
        except servicio.ErrorPDF as e:
            aviso(str(e), "aviso", self)
            return
        self._org_ruta = ruta
        self._org_lectura += 1
        lectura = self._org_lectura
        self.hojas.vaciar()
        self.lbl_org.setText(f"{os.path.basename(ruta)} · {total} págs. · leyendo…")
        def _una(i, png, giro):
            en_ui(self._miniatura, lectura, i, png, giro)
        en_hilo(lambda: pdf_editar.miniaturas(ruta, 220, _una, lambda: lectura != self._org_lectura), nombre="dmt_miniaturas")

    def _miniatura(self, lectura, i, png, giro):
        if lectura == self._org_lectura:
            self.hojas.agregar_hoja(i, png, giro)

    def _cambio_hojas(self):
        if self._org_ruta:
            total = self.hojas.count()
            quedan = len(self.hojas.orden())
            extra = " · sin cambios" if not self.hojas.hay_cambios() else f" · quedan {quedan} de {total}"
            self.lbl_org.setText(f"{os.path.basename(self._org_ruta)}{extra}")

    def _elegir_rango(self):
        if not self.hojas.count():
            return
        try:
            indices = servicio.interpretar_paginas(self.e_org_sel.text(), self.hojas.count())
        except servicio.ErrorPDF as e:
            aviso(str(e), "aviso", self)
            return
        self.hojas.elegir_paginas(set(indices))

    def iniciar_organizar(self):
        if not self._org_ruta or not self.hojas.count():
            aviso("Elige un PDF primero.", "aviso", self)
            return
        if not self.hojas.hay_cambios():
            aviso("No cambiaste nada: mueve, gira o quita alguna página.", "info", self)
            return
        ruta, orden, giros, dest = self._org_ruta, self.hojas.orden(), self.hojas.giros(), self.d_org.destino()
        self.trabajos[ORG].correr(lambda ctx: pdf_editar.organizar(ruta, orden, giros, dest, ctx), self.d_org)

    # --- Marcar -----------------------------------------------------------------------------
    def _cambio_marca(self, *_):
        valor = self.c_marca.currentText()
        self.caja_marca_txt.setVisible(valor == pdf_editar.MARCAS[1])
        self.caja_marca_img.setVisible(valor == pdf_editar.MARCAS[2])
        self.caja_marca_comun.setVisible(valor != pdf_editar.MARCAS[0])
        if valor in self._marca_tam:
            self.d_marca_tam.fijar(self._marca_tam[valor])
        self._pedir_previa()

    def _cambio_marca_tam(self, v):
        self._marca_tam[self.c_marca.currentText()] = v
        self._pedir_previa()

    def _cambio_marca_pos(self, nombre):
        self.lbl_marca_pos.setText(nombre)
        self._pedir_previa()

    def _marca_arrastrada(self, x, y):
        self._marca_centro = (x, y)
        self.r_marca_pos.fijar(pdf_editar.LIBRE)
        self.lbl_marca_pos.setText(pdf_editar.LIBRE)
        self._pedir_previa()

    def _pedir_previa(self, *_):
        """Lo que se ve en la vista previa sigue a las opciones (solo mientras la pestaña está a la vista)."""
        if PESTANAS.index(self.tabs.valor()) != MAR:
            return
        try:
            op = self.opciones_marca()
        except servicio.ErrorPDF:
            return                      # «Empezar en» a medio escribir
        rutas = self.l_marcar.rutas()
        fila_i = self.l_marcar.vista.currentIndex().row()
        self.previa_marca.pedir(op, rutas[fila_i] if 0 <= fila_i < len(rutas) else (rutas[0] if rutas else ""))

    def _elegir_marca_imagen(self):
        ruta, _ = QFileDialog.getOpenFileName(self.window(), "Elegir la imagen de la marca de agua", "",
                                              "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
        if ruta:
            self._marca_imagen = os.path.normpath(ruta)
            self.lbl_marca_img.setText(os.path.basename(ruta))
            self._pedir_previa()

    def opciones_marca(self):
        try:
            inicio = int(self.e_num_ini.text().strip() or "1")
        except ValueError:
            raise servicio.ErrorPDF("«Empezar en» tiene que ser un número.") from None
        return pdf_editar.OpcionesMarca(destino=self.d_marcar.destino(), numerar=self.i_numerar.isChecked(),
                                        posicion=self.c_num_pos.currentText(), formato=self.c_num_fmt.currentText(),
                                        empezar_en=max(0, inicio), saltar_primera=self.chk_portada.isChecked(),
                                        paginas=self.e_mar_pag.text().strip(), marca=self.c_marca.currentText(),
                                        texto=self.e_marca_txt.text(), color=self.c_marca_color.currentText(),
                                        opacidad=self.d_marca_opac.valor() / 100,
                                        direccion=self.c_marca_dir.currentText(), imagen=self._marca_imagen,
                                        escala_texto=self._marca_tam[pdf_editar.MARCAS[1]] / 100,
                                        escala_imagen=self._marca_tam[pdf_editar.MARCAS[2]] / 100,
                                        posicion_marca=self.r_marca_pos.valor(), centro=self._marca_centro)

    def iniciar_marcar(self):
        rutas = self.l_marcar.rutas()
        if not rutas:
            aviso("Agrega un PDF primero.", "aviso", self)
            return
        try:
            op = self.opciones_marca()
        except servicio.ErrorPDF as e:
            aviso(str(e), "aviso", self)
            return
        self.trabajos[MAR].correr(lambda ctx: pdf_editar.marcar(rutas, op, ctx), self.d_marcar)

    # --- Proteger ---------------------------------------------------------------------------
    def _poner_clave(self):
        return self.s_prot.valor() == "Poner contraseña"

    def _cambio_proteger(self, *_):
        poner = self._poner_clave()
        self.caja_permisos.setVisible(poner)
        self.trabajos[PRO].panel.btn_iniciar.setText("PONER CONTRASEÑA" if poner else "QUITAR CONTRASEÑA")
        self.lbl_prot.setText("Sale una copia «_protegido.pdf» que pide la contraseña para abrirse (cifrado AES-256). "
                              "Si la olvidas no hay forma de recuperarla: guárdala bien." if poner else
                              "Sale una copia «_sin_clave.pdf» que se abre sin contraseña. Hace falta saber la contraseña.")

    def _ver_clave(self, ver):
        modo = QLineEdit.EchoMode.Normal if ver else QLineEdit.EchoMode.Password
        self.e_clave.setEchoMode(modo)
        self.e_clave2.setEchoMode(modo)

    def iniciar_proteger(self):
        rutas = self.l_prot.rutas()
        if not rutas:
            aviso("Agrega un PDF primero.", "aviso", self)
            return
        clave, dest = self.e_clave.text(), self.d_prot.destino()
        if not clave:
            aviso("Escribe la contraseña.", "aviso", self)
            return
        if self._poner_clave():
            if clave != self.e_clave2.text():
                aviso("Las dos contraseñas no coinciden.", "aviso", self)
                return
            imprimir, copiar = self.chk_imprimir.isChecked(), self.chk_copiar.isChecked()
            self.trabajos[PRO].correr(lambda ctx: pdf_editar.proteger(rutas, clave, dest, ctx, imprimir, copiar), self.d_prot)
        else:
            self.trabajos[PRO].correr(lambda ctx: pdf_editar.quitar_clave(rutas, clave, dest, ctx), self.d_prot)

    # --- trabajos --------------------------------------------------------------------------
    def iniciar_union(self):
        lista = self.l_unir.rutas()
        if not lista:
            advertir(self.window(), "Alerta", "Añade al menos un PDF.")
            return
        a4, hor, dest, nombre = self.i_a4.isChecked(), self.i_hor.isChecked(), self.d_unir.destino(), self.e_nombre.text()
        self.trabajos[UNI].correr(lambda ctx: servicio.unir(lista, a4, hor, dest, ctx, nombre), self.d_unir)

    def iniciar_division(self):
        rutas = self.l_div.rutas()
        if not rutas:
            aviso("Agrega un PDF primero.", "aviso", self)
            return
        modo = self._modo_div()
        paginas = self.e_paginas.text().strip()
        if PIDE_DIVIDIR[modo] and not paginas:
            error(self.window(), "Error", "Escribe cada cuántas páginas cortar (ej: 2)" if modo == "cada"
                  else "Escribe qué páginas quieres (ej: 1-5)")
            return
        dest = self.d_div.destino()
        self.trabajos[DIV].correr(lambda ctx: servicio.dividir(paginas, rutas[0], dest, ctx, modo, paginas), self.d_div)

    def iniciar_conversion(self):
        dest = self.d_conv.destino()
        modo = self.modo_conv.currentText()
        if modo == OFFICE_A_PDF:
            lista = self.l_office.rutas()
            if not lista:
                aviso("Agrega documentos de Word, Excel o PowerPoint primero.", "aviso", self)
                return
            self.trabajos[CON].correr(lambda ctx: pdf_editar.office_a_pdf(lista, dest, ctx), self.d_conv)
            return
        if modo == IMG_A_PDF:
            lista = self.l_img.rutas()
            if not lista:
                aviso("Agrega imágenes primero.", "aviso", self)
                return
            op = {"a4": self.i_img_a4.isChecked(), "margen": self.i_margen.isChecked(),
                  "horizontal": self.i_img_hor.isChecked(), "dpi": 300 if self.s_dpi.valor().startswith("300") else 150}
            self.trabajos[CON].correr(lambda ctx: servicio.imagenes_a_pdf(lista, op, dest, ctx), self.d_conv)
        else:
            rutas = self.l_p2i.rutas()
            if not rutas:
                aviso("Agrega un PDF primero.", "aviso", self)
                return
            paginas = self.e_pag_conv.text().strip()
            if modo == PDF_A_WORD:
                self.trabajos[CON].correr(lambda ctx: pdf_word.pdf_a_word(rutas[0], dest, ctx, paginas), self.d_conv)
            elif self.s_que.valor() == DE_DENTRO:
                self.trabajos[CON].correr(lambda ctx: pdf_extra.extraer_imagenes(rutas[0], dest, ctx, paginas), self.d_conv)
            else:
                fmt, dpi = self.c_fmt.currentText(), int(self.c_dpi.currentText().split()[0])
                self.trabajos[CON].correr(lambda ctx: servicio.pdf_a_imagenes(rutas[0], fmt, dest, ctx, dpi, paginas), self.d_conv)

    def iniciar_compresion(self):
        rutas = self.l_comp.rutas()
        if not rutas:
            advertir(self.window(), "Vacío", "Selecciona PDFs primero.")
            return
        nivel, dest, grises = self.c_nivel.currentText(), self.d_comp.destino(), self.i_gris.isChecked()
        self.trabajos[COM].correr(lambda ctx: servicio.comprimir(rutas, nivel, dest, ctx, grises), self.d_comp)

    def iniciar_reparacion(self):
        rutas = self.l_rep.rutas()
        if not rutas:
            aviso("Agrega un PDF primero.", "aviso", self)
            return
        dest = self.d_rep.destino()

        def _preguntar_fotos(fotos):
            nombre, que = fotos[0]
            texto = (f"«{nombre}» no es un PDF dañado: es {que} con el nombre cambiado.\n\n¿La convierto a un PDF de verdad?"
                     if len(fotos) == 1 else
                     f"{len(fotos)} archivos no son PDF dañados: son imágenes con el nombre cambiado "
                     f"(«{nombre}» es {que}).\n\n¿Las convierto a PDF de verdad, uno por imagen?")
            return en_ui_espera(preguntar, self.window(), "Es una imagen, no un PDF" if len(fotos) == 1 else "Son imágenes, no PDF",
                                texto, "Convertir a PDF", "No", "info")
        self.trabajos[REP].correr(lambda ctx: pdf_extra.reparar(rutas, dest, ctx, _preguntar_fotos), self.d_rep)


def _paginas_de(ruta):
    """'12 págs.' para la fila del archivo."""
    from deus_machina.nucleo.archivos import _plural_pag
    from deus_machina.nucleo.carga import candado_pdf, fitz
    if not os.path.exists(ruta):
        return ""
    with candado_pdf, fitz.open(ruta) as doc:
        return _plural_pag(doc.page_count)
