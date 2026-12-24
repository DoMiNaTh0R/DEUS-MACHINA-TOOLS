# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Piezas que comparten las pestañas de Transcripción."""
from PySide6.QtWidgets import QVBoxLayout, QWidget

from deus_machina.nucleo import config
from deus_machina.servicios.archivo_unico import ArchivoUnico
from deus_machina.servicios.transcripcion.modelo import tamano_de
from deus_machina.servicios.transcripcion.whisper import (CORTE_ORIGINAL, CORTES, FORMATOS, MODELO_DEFECTO, MODELOS, TRANS_IDIOMA_AUTO,
                                                          TRANS_IDIOMAS, Ajustes, es_turbo, extension_de)
from deus_machina.ui.tema.tokens import GRIS_ICONO
from deus_machina.ui.widgets.base import (boton, campo, casilla, color_etiqueta, columna, combo, etiqueta, fila, icono, rotulado,
                                          separador)
from deus_machina.ui.widgets.segmentado import Interruptor

COLORES_RECOMENDADA = ("#2cc985", "#f1c40f")    # la GPU se enciende sola; con otra hay que pedirla


def selector_idioma():
    c = combo(list(TRANS_IDIOMAS), TRANS_IDIOMA_AUTO)
    c.setMaxVisibleItems(10)                    # son 19 idiomas: la lista se desplaza
    c.setStyleSheet("QComboBox { combobox-popup: 0; }")
    return c


class OpcionesWhisper(QWidget):
    """Modelo, idioma, GPU, formato, traducir y modo rápido: lo mismo en cada pestaña que usa Whisper."""

    def __init__(self, m, modelos=MODELOS, defecto=MODELO_DEFECTO, al_ayuda=None, con_salida=True, al_rapido=None,
                 clave_unir=None, nota_orden="", clave_modelo=None):
        super().__init__()
        # El último modelo elegido se recuerda por pestaña en config.json (solo «turbo», «large»…: el resto es explicación)
        guardado = config.leer()
        anterior = guardado.get(clave_modelo) if clave_modelo else None
        self.c_modelo = combo(modelos, next((x for x in modelos if tamano_de(x) == anterior), defecto))
        if clave_modelo:
            # textActivated: solo lo que elige la persona; si En Vivo baja a «small» por falta de GPU, no se guarda
            self.c_modelo.textActivated.connect(lambda v: config.guardar(**{clave_modelo: tamano_de(v)}))
        self.c_idioma = selector_idioma()
        self.sw_gpu = Interruptor(False, m.relleno)
        self.sw_gpu.setEnabled(False)
        self.lbl_gpu = etiqueta("Detectando tarjeta gráfica…", 11, rol="secundario", envolver=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        ayuda = boton("", "ghost", "info", GRIS_ICONO, ancho=24, alto=22, al_pulsar=al_ayuda, ayuda="¿Cuál modelo elegir?")
        lay.addLayout(columna(fila(etiqueta("Modelo IA", 12, rol="secundario"), None, ayuda), self.c_modelo, espacio=4))
        lay.addLayout(rotulado("Idioma del audio", self.c_idioma))
        self.c_formato = self.chk_traducir = self.chk_rapido = self.chk_unir = self.c_corte = self.e_vocabulario = None
        if con_salida:
            self.c_formato = combo(FORMATOS, al_cambiar=self._cambio_formato)
            lay.addLayout(rotulado("Formato", self.c_formato))
            # Corte de los subtítulos (solo .srt y .vtt): se recuerda
            self.c_corte = combo(list(CORTES), guardado.get("trans_corte") if guardado.get("trans_corte") in CORTES else CORTE_ORIGINAL,
                                 al_cambiar=lambda v: config.guardar(trans_corte=v))
            self.c_corte.setToolTip("Reparte el texto en renglones cómodos de leer: corta al terminar una frase, en una pausa "
                                    "o en una coma, y deja cada renglón en una o dos líneas parejas.\n"
                                    "Pide a Whisper el tiempo de cada palabra: tarda un poco más.")
            self.caja_corte = QWidget()
            self.caja_corte.setLayout(rotulado("Renglones de los subtítulos", self.c_corte))
            lay.addWidget(self.caja_corte)
            self.caja_corte.setVisible(False)       # ya en su lugar: suelta sería una ventana
            self.e_vocabulario = campo(str(guardado.get("trans_vocabulario") or ""), "Nombres y términos, separados por comas", alto=30)
            self.e_vocabulario.setToolTip("Palabras que Whisper suele escribir mal: nombres propios, marcas, términos técnicos.\n"
                                          "Se le dan como pista; no cambian nada si no aparecen en el audio.")
            self.e_vocabulario.editingFinished.connect(lambda: config.guardar(trans_vocabulario=self.e_vocabulario.text().strip()))
            lay.addLayout(rotulado("Vocabulario (opcional)", self.e_vocabulario))
            self.chk_traducir = casilla("Traducir al inglés")
            self.chk_traducir.setToolTip("Whisper escribe el resultado en inglés, sea cual sea el idioma del audio.")
            self.c_modelo.currentTextChanged.connect(self._cambio_modelo)
            self.chk_rapido = casilla("Modo rápido", al_cambiar=al_rapido)
            self.chk_rapido.setToolTip("Por lotes: varios trozos a la vez. 2 a 4 veces más rápido en archivos largos con GPU.")
            lay.addLayout(fila(self.chk_traducir, None, self.chk_rapido))
            self._cambio_modelo(self.modelo())
            if clave_unir:
                # Se recuerda por pestaña en config.json
                self.chk_unir = casilla("Unir todo en un solo archivo", bool(guardado.get(clave_unir, False)),
                                        al_cambiar=lambda v: config.guardar(**{clave_unir: bool(v)}))
                self.chk_unir.setToolTip("Todo el lote queda en un único archivo del formato elegido, uno tras otro y con su nombre.\n"
                                         "En .srt y .vtt los tiempos siguen de un archivo al siguiente, como si sonaran seguidos.")
                lay.addWidget(self.chk_unir)
                if nota_orden:
                    self.lbl_orden = etiqueta(nota_orden, 11, rol="terciario", envolver=True)
                    self.chk_unir.toggled.connect(self.lbl_orden.setVisible)
                    lay.addWidget(self.lbl_orden)
                    self.lbl_orden.setVisible(self.chk_unir.isChecked())   # ya en su lugar: suelta sería una ventana
        lay.addWidget(separador())
        lay.addLayout(fila(icono("tarjeta_grafica", m.brillante, 16), etiqueta("Uso de GPU (CUDA)", 13, 600), None, self.sw_gpu, espacio=7))
        lay.addWidget(self.lbl_gpu)

    def _cambio_formato(self, formato):
        """El corte por líneas solo tiene sentido en subtítulos (.lrc ya va siempre en renglones cortos)."""
        self.caja_corte.setVisible(".srt" in formato or ".vtt" in formato)

    def _cambio_modelo(self, modelo):
        """El modelo turbo no sabe traducir: la casilla se apaga mientras esté elegido."""
        turbo = es_turbo(modelo)
        if turbo:
            self.chk_traducir.setChecked(False)
        self.chk_traducir.setEnabled(not turbo)
        self.chk_traducir.setToolTip("El modelo turbo no traduce: elige otro modelo para traducir al inglés." if turbo else
                                     "Whisper escribe el resultado en inglés, sea cual sea el idioma del audio.")

    def ajustes(self):
        """Vocabulario y corte de los subtítulos, como los quiere el servicio."""
        if self.e_vocabulario is None:
            return Ajustes()
        return Ajustes(vocabulario=self.e_vocabulario.text().strip(), corte=self.c_corte.currentText())

    def fijar_gpu(self, activa, texto, color):
        self.sw_gpu.setEnabled(bool(activa))
        self.sw_gpu.setChecked(bool(activa) and color in COLORES_RECOMENDADA)
        self.lbl_gpu.setText(texto)
        color_etiqueta(self.lbl_gpu, color if color != "gray" else None)

    def modelo(self):
        return self.c_modelo.currentText()

    def idioma(self):
        return TRANS_IDIOMAS.get(self.c_idioma.currentText())

    def usar_gpu(self):
        return self.sw_gpu.isChecked()

    def formato(self):
        return self.c_formato.currentText()

    def tarea(self):
        return "translate" if self.chk_traducir.isChecked() else "transcribe"

    def rapido(self):
        return self.chk_rapido.isChecked()

    def archivo_unico(self, nombre_base):
        """ArchivoUnico para el lote si la casilla está marcada; None si cada uno va en su archivo."""
        if self.chk_unir is None or not self.chk_unir.isChecked():
            return None
        return ArchivoUnico(nombre_base, extension_de(self.formato()))
