# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Extractor de Texto: PDF e imágenes con PaddleOCR o RapidOCR. Saca un .txt, un Word o un Markdown, o deja el PDF
buscable. También lee una zona de la pantalla o una imagen pegada con Ctrl+V.
"""
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from deus_machina.nucleo import config
from deus_machina.nucleo.archivos import VALID_IMAGE_EXT, VALID_PDF_EXT
from deus_machina.servicios.archivo_unico import ArchivoUnico
from deus_machina.servicios.ia import carril_ia, gestor_ia
from deus_machina.servicios.ocr import buscable
from deus_machina.servicios.ocr import extraer as servicio
from deus_machina.servicios.ocr.constantes import OCR_TARJETAS
from deus_machina.ui.paginas.base import PaginaLote, dos_columnas
from deus_machina.ui.puente import en_hilo, en_ui
from deus_machina.ui.widgets.avisos import advertir, aviso, error
from deus_machina.ui.widgets.barra_destino import BarraDestino
from deus_machina.ui.widgets.base import boton, campo, casilla, etiqueta
from deus_machina.ui.widgets.liberar_ia import BotonLiberarIA
from deus_machina.ui.widgets.lista_archivos import ListaArchivos
from deus_machina.ui.widgets.panel_opciones import PanelOpciones
from deus_machina.ui.widgets.segmentado import Segmentado
from deus_machina.ui.widgets.tarjeta_opcion import TarjetaOpcion

ICONOS = {"paddle_gpu": "gpu", "paddle_cpu": "buscar", "rapid_cpu": "rayo"}
EXTENSIONES = VALID_IMAGE_EXT | VALID_PDF_EXT
GRIS = "#8a8a8a"
TXT, WORD, MD, BUSCABLE = ".txt", "Word", "Markdown", "PDF buscable"
# (texto del botón, explicación) de cada formato de salida
FORMATOS = {TXT: ("EXTRAER TEXTO", "Un archivo de texto con lo que dice cada página."),
            WORD: ("PASAR A WORD", "Un .docx editable con el texto ya ordenado: títulos, párrafos completos, listas y tablas. "
                                   "Si quieres que se vea igual que el PDF, usa «PDF a Word»."),
            MD: ("PASAR A MARKDOWN", "Un .md con títulos (#), párrafos, listas y tablas: para notas, wikis o pegar en un chat."),
            BUSCABLE: ("HACER BUSCABLE", "Una copia «_buscable.pdf» que se ve igual, con texto invisible encima para buscar, "
                                         "seleccionar y copiar. Las páginas que ya traen texto no se tocan.")}
# Lo que dice cada tarjeta mientras su motor se prepara o está en memoria
ESTADOS_MOTOR = {"cargando": ("Cargando…", "#f1c40f"), "descargando": ("Descargando modelos…", "#5dade2"),
                 "copiando": ("Copiando modelos…", "#5dade2"), "listo": ("En memoria ✓", "#2cc985")}


class Pagina(PaginaLote):
    clave = "ocr"
    modo_lote = "ocr"
    extensiones = frozenset(EXTENSIONES)

    def __init__(self, ventana):
        super().__init__(ventana)
        self._elegido = "rapid_cpu"
        self._usuario_toco = False
        self._estado_motor = {}     # clave -> 'cargando', 'descargando', 'copiando', 'listo' o 'error'
        self._gpu = None            # None: todavía se está detectando
        self._midiendo = False
        self._bloqueado = False
        self._op = None             # opciones del lote en curso
        servicio.motor.on_estado = lambda *a: en_ui(self._al_motor, *a)

        self._captura_en_curso = False
        self.b_captura = boton("Capturar pantalla", "normal", "buscar", alto=36, al_pulsar=self.capturar,
                               ayuda="Elige una zona de la pantalla y copia su texto")
        self.b_pegar = boton("Pegar imagen", "normal", "pegar", alto=36, al_pulsar=self.pegar_imagen,
                             ayuda="Lee el texto de la imagen que tengas copiada (también con Ctrl+V)")
        cuerpo = self.esqueleto("EXTRAER TEXTO", self.iniciar, con_reloj=True, al_saltar=self.saltar,
                                extras_cabecera=(self.b_captura, self.b_pegar, BotonLiberarIA(alto=36)))
        QShortcut(QKeySequence.StandardKey.Paste, self, activated=self.pegar_imagen)
        m = self.m
        self.lista = ListaArchivos(m.icono, m.relleno, m.brillante, detalle_fn=servicio.detalle_archivo, extensiones=EXTENSIONES,
                                   nombre_filtro="PDF / Imágenes", titulo_vacio="Agrega los PDF o imágenes de donde sacar el texto",
                                   detalle_vacio="Suéltalos en cualquier parte de la ventana o elígelos aquí · PDF, JPG, PNG, WEBP, TIFF y más",
                                   no_es="un PDF ni una imagen admitida", reordenable=True)
        self.lista.cambio.connect(self._reiniciar_estado)

        panel = PanelOpciones("Motor", "ocr", m.brillante)
        self.tarjetas = {}
        for clave, titulo, descripcion in OCR_TARJETAS:
            opcion = TarjetaOpcion(clave, titulo, descripcion, m.relleno, m.brillante, ICONOS[clave])
            opcion.elegida.connect(self._elegir)
            panel.agregar(opcion)
            self.tarjetas[clave] = opcion
        guardado = config.leer().get("ocr_formato")
        self.s_formato = Segmentado(list(FORMATOS), guardado if guardado in FORMATOS else TXT, expandir=True, compacto=True,
                                    al_cambiar=self._cambio_formato)
        self.lbl_formato = etiqueta("", 11, rol="terciario", envolver=True)
        panel.agregar(etiqueta("Salida", 12, rol="secundario"), self.s_formato, self.lbl_formato)
        self.e_paginas = campo("", "Todas · por ejemplo 1-5, 8", alto=30)
        self.e_paginas.setToolTip("Solo para PDF: lee nada más esas páginas. Vacío = todas.")
        self.lbl_paginas = etiqueta("Páginas (opcional)", 12, rol="secundario")
        panel.agregar(self.lbl_paginas, self.e_paginas)
        self.chk_unir = casilla("Unir todo en un solo .txt", bool(config.leer().get("ocr_unir", False)),
                                al_cambiar=lambda v: config.guardar(ocr_unir=bool(v)))
        self.chk_unir.setToolTip("Todos los archivos del lote quedan en un único bloc de notas, uno tras otro y con su nombre.\n"
                                 "Se guarda en la carpeta de destino del primer archivo.")
        self.lbl_orden = etiqueta("Se unen en el orden de la lista: mueve las filas o usa Ordenar.", 11, rol="terciario",
                                  envolver=True)
        self.chk_unir.toggled.connect(lambda v: self.lbl_orden.setVisible(v and self.s_formato.valor() in (TXT, MD)))
        panel.agregar(self.chk_unir, self.lbl_orden)
        self.lbl_orden.setVisible(self.chk_unir.isChecked())       # ya en su lugar: suelta sería una ventana
        self.destino = BarraDestino("OCR_OUTPUT", self.lista.rutas)
        panel.al_pie(self.destino)
        cuerpo.addLayout(dos_columnas(self.lista, panel), 1)
        self._pintar_tarjetas()
        self._cambio_formato(self.s_formato.valor(), guardar=False)

    def _cambio_formato(self, valor, guardar=True):
        """.txt o PDF buscable: cambia el botón, la explicación y si aplica lo de unir todo en un .txt."""
        texto_boton, explicacion = FORMATOS[valor]
        self.panel.btn_iniciar.setText(texto_boton)
        self.lbl_formato.setText(explicacion)
        se_une = valor in (TXT, MD)        # un Word por archivo; el PDF buscable es siempre uno por archivo
        self.chk_unir.setVisible(se_une)
        self.chk_unir.setText("Unir todo en un solo .md" if valor == MD else "Unir todo en un solo .txt")
        self.lbl_orden.setVisible(se_une and self.chk_unir.isChecked())
        self.e_paginas.setVisible(valor != BUSCABLE)
        self.lbl_paginas.setVisible(valor != BUSCABLE)
        if guardar:
            config.guardar(ocr_formato=valor)

    # --- GPU y tarjetas ------------------------------------------------------------------
    def al_entrar(self):
        if self._gpu is None and not self._midiendo:
            self._midiendo = True
            en_hilo(self._medir_gpu, nombre="dmt_gpu_ocr")

    def _medir_gpu(self):
        try:
            estado = servicio.evaluar_gpu()
        except Exception as e:
            print(f"[OCR] No se pudo evaluar la GPU: {e}")
            estado = servicio.EstadoGPU()
        en_ui(self._gpu_medida, estado)

    def _gpu_medida(self, estado):
        """La tarjeta GPU queda elegida sola si es recomendada, salvo que ya hayan elegido otra."""
        self._gpu = estado
        if not self._usuario_toco and self.lote is None:
            self._elegido = "paddle_gpu" if estado.recomendada else "rapid_cpu"
        self._pintar_tarjetas()

    def _disponible(self, clave):
        return clave != "paddle_gpu" or bool(self._gpu and self._gpu.apta)

    def _estado_tarjeta(self, clave):
        est = self._estado_motor.get(clave)
        if est in ESTADOS_MOTOR:
            return ESTADOS_MOTOR[est]
        if clave == "paddle_gpu":
            if self._gpu is None:
                return "Detectando GPU…", GRIS
            if not self._gpu.apta:
                return self._gpu.motivo, "#b35c5c"
            if servicio.motor.gpu_fallida:
                return "Falló · clic para reintentar", "#e67e22"
            if est != "error":
                return self._gpu.linea
        return ("Error al cargar", "#e74c3c") if est == "error" else ("", GRIS)

    def _pintar_tarjetas(self):
        for clave, opcion in self.tarjetas.items():
            opcion.fijar(seleccionada=clave == self._elegido, habilitada=self._disponible(clave),
                         atenuada=self._bloqueado and clave != self._elegido)
            opcion.fijar_estado(*self._estado_tarjeta(clave))

    def _elegir(self, clave):
        if self._bloqueado or not self._disponible(clave):
            return
        reintento = clave == "paddle_gpu" and servicio.motor.gpu_fallida
        if reintento:
            servicio.motor.gpu_fallida = False      # elegirla de nuevo = reintentar
        if clave == self._elegido and not reintento:
            return
        self._usuario_toco = True
        self._elegido = clave
        self._pintar_tarjetas()

    def _al_motor(self, texto, _color, evento=None, modo=None):
        """Aviso del motor: actualiza su tarjeta y, si se está cargando, el estado de abajo."""
        est = self._estado_motor
        bajo = (texto or "").lower()
        if evento == "cargando" and modo:
            est[modo] = "cargando"
        elif evento == "listo" and modo:
            for k in [k for k, v in est.items() if v == "listo"]:
                est.pop(k)
            est[modo] = "listo"
        elif evento == "error" and modo:
            est[modo] = "error"
        elif evento == "descargado":
            for k in [k for k, v in est.items() if v != "error"]:
                est.pop(k)
        elif evento == "aviso" and modo:
            if "descargando" in bajo:
                est[modo] = "descargando"
            elif "copiando" in bajo:
                est[modo] = "copiando"
        self._pintar_tarjetas()

        if evento == "aviso" and self._op is not None and self._op.fase == "cargando":
            if "descargando" in bajo:
                self.panel.estado(*servicio.estado_fase("cargando", "Descargando modelos (1ª vez)…"))
            elif "copiando" in bajo:
                self.panel.estado(*servicio.estado_fase("cargando", "Copiando modelos…"))

    # --- archivos ------------------------------------------------------------------------
    def _reiniciar_estado(self):
        """Cambió la lista: lo del trabajo anterior ya no aplica."""
        if self.lote is None:
            self.panel.estado(*servicio.estado_fase("inactivo"))
            self.panel.reloj_texto("--:--:--")
            self.panel.progreso(0)
            self.panel.contador("")

    def buscar_archivos(self):
        self.lista.buscar()

    def recibir_archivos(self, rutas):
        self.lista.agregar(rutas)

    def bloquear_opciones(self, bloquear):
        self._bloqueado = bloquear
        self.chk_unir.setEnabled(not bloquear)
        self.s_formato.setEnabled(not bloquear)
        self.e_paginas.setEnabled(not bloquear)
        self._pintar_tarjetas()

    # --- el trabajo ----------------------------------------------------------------------
    def iniciar(self):
        valor = self.s_formato.valor()
        a_pdf = valor == BUSCABLE
        formato = {WORD: "docx", MD: "md"}.get(valor, "txt")
        unir = None
        if self.chk_unir.isChecked() and valor in (TXT, MD):
            unir = (ArchivoUnico("Texto unido OCR", ".md") if valor == MD
                    else ArchivoUnico("Texto unido OCR", ".txt", ["Generado por DEUS MACHINA | TOOLS"]))
        trabajo = buscable.hacer_buscable if a_pdf else servicio.extraer
        op = servicio.OpcionesOCR(self.destino.destino(), self._elegido, self._disponible("paddle_gpu"),
                                  al_fallback=lambda e: en_ui(self._fallback, e),
                                  al_sin_motor=lambda n, msg: en_ui(self._sin_motor, n, msg), unir=unir,
                                  formato=formato, paginas="" if a_pdf else self.e_paginas.text().strip())
        arranco = self.arrancar_lote(self.lista.rutas(), lambda ruta, ctx: trabajo(ruta, op, ctx),
                                     lista=self.lista, barra_destino=self.destino, carril=carril_ia, clave_ia="ocr",
                                     uso_modelo=gestor_ia.en_uso("ocr"), detallar_ok=True,
                                     al_esperar=lambda quien: en_ui(self._esperando, quien),
                                     al_iniciar_archivo=lambda *_: None, al_terminar=self._terminado)
        if arranco:
            self._op = op
            self.panel.reloj_iniciar()

    def _esperando(self, quien):
        if self._op is not None:
            self._op.fase = "esperando"
        self.panel.estado(*servicio.estado_fase("esperando", quien))

    def saltar(self):
        """La página que ya se está leyendo se termina: cortar el motor a media página lo dejaría inestable."""
        if self.lote is not None:
            a_media = self._op is not None and self._op.fase == "escaneando"
            self.panel.estado(*servicio.estado_fase("saltando", "pagina" if a_media else ""))
            self.control.saltar()

    def _fallback(self, exc):
        self._elegido = "rapid_cpu"
        self._pintar_tarjetas()
        advertir(self.window(), "OCR: GPU no disponible",
                 "PaddleOCR en GPU falló y se cambió a RapidOCR (CPU).\n\n"
                 f"Detalle: {str(exc)[:300]}\n\n"
                 f"Puedes volver a elegir '{OCR_TARJETAS[0][1]}' para reintentar.")

    def _sin_motor(self, nombre, mensaje):
        error(self.window(), "Motor OCR", f"No se pudo cargar {nombre}:\n\n{mensaje[:400]}")

    def _terminado(self, report, _cancelado):
        errores = sum(1 for r in report if "❌" in r)
        self.panel.reloj_parar(total=True)
        self.panel.estado(*servicio.estado_fase("con_errores" if errores else "listo"))
        self._op = None
        en_hilo(servicio.motor.vaciar_cache, nombre="dmt_ocr_cache")   # la VRAM que Paddle dejó en caché

    # --- texto de una captura o de una imagen pegada -------------------------------------
    def capturar(self):
        if self._ocupado_para_captura():
            return
        from deus_machina.ui.dialogos.captura import capturar_zona
        capturar_zona(self.window(), self.m.brillante, self._leer_captura)

    def pegar_imagen(self):
        imagen = QApplication.clipboard().image()
        if imagen.isNull():
            aviso("No hay ninguna imagen copiada. Copia una (por ejemplo con Win+Shift+S) y vuelve a pegar.", "info", self)
            return
        if not self._ocupado_para_captura():
            self._leer_captura(imagen)

    def _ocupado_para_captura(self):
        if self.lote is not None or self._captura_en_curso:
            aviso("Espera a que termine lo que se está leyendo.", "aviso", self)
            return True
        return False

    def _leer_captura(self, qimagen):
        from deus_machina.servicios.lotes import Contexto
        from deus_machina.ui.dialogos.captura import imagen_a_bgr
        img = imagen_a_bgr(qimagen)
        if img is None:
            return
        self._captura_en_curso = True
        for b in (self.b_captura, self.b_pegar):
            b.setEnabled(False)
        op = servicio.OpcionesOCR(elegido=self._elegido, gpu_apta=self._disponible("paddle_gpu"),
                                  al_fallback=lambda e: en_ui(self._fallback, e),
                                  al_sin_motor=lambda n, msg: en_ui(self._sin_motor, n, msg))
        ctx = Contexto(al_estado=lambda t, c=None: en_ui(self.panel.estado, t, c),
                       al_ocupado=lambda si: en_ui(self.panel.ocupado, si))

        def _hilo():
            texto, falla = "", None
            try:
                with carril_ia.turno("ocr", "Extractor de texto",
                                     on_espera=lambda quien: en_ui(self.panel.estado, *servicio.estado_fase("esperando", quien))):
                    with gestor_ia.en_uso("ocr"):
                        texto = servicio.leer_imagen(img, op, ctx)
            except Exception as e:
                falla = e
            en_ui(self._captura_leida, texto, falla)
        en_hilo(_hilo, nombre="dmt_ocr_captura")

    def _captura_leida(self, texto, falla):
        self._captura_en_curso = False
        for b in (self.b_captura, self.b_pegar):
            b.setEnabled(True)
        self.panel.ocupado(False)
        if falla is not None:
            self.panel.estado(*servicio.estado_fase("con_errores"))
            if not isinstance(falla, servicio._OcrSinMotor):
                error(self.window(), "Texto de la captura", f"No se pudo leer la imagen:\n\n{str(falla)[:300]}")
            return
        self.panel.estado(*servicio.estado_fase("listo"))
        if not texto:
            aviso("No se encontró texto en esa zona.", "aviso", self)
            return
        from deus_machina.ui.dialogos.captura import mostrar_texto
        mostrar_texto(self.window(), texto, servicio.OCR_NOMBRES.get(servicio.motor.modo or "", ""))
        aviso("Texto copiado.", "ok", self)

    def detener_todo(self):
        super().detener_todo()
        servicio.motor.cerrar()
