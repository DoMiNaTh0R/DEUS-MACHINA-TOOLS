# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Lotes por módulo, carril exclusivo de IA y gestor de modelos en memoria."""
import contextlib
import threading
import time

from deus_machina.nucleo.registro import _dmt_registrar_dlls


# ==============================================================================
#  GESTOR DE MODELOS DE IA (Whisper · OCR · Quitar fondo)
# ==============================================================================
class GestorModelosIA:
    """
    Mantiene UN solo modelo pesado de IA en memoria a la vez:
      · antes de cargar un modelo se libera el de los OTROS módulos; si alguno
        está trabajando en ese momento no se le interrumpe: se libera en
        cuanto termina;
      · un modelo que no se usa durante 20 minutos se descarga solo.
    Cada módulo registra su función 'liberar' (debe ser segura desde cualquier hilo).
    """
    INACTIVIDAD_S = 20 * 60
    REVISION_S = 30

    def __init__(self):
        self._cond = threading.Condition(threading.RLock())
        self._mods = {}
        self._vigilante = None
        # Botón "Liberar modelo de IA" pedido mientras algo trabajaba
        self._liberar_todo = False
        self._hay_mas_trabajo = None

    def registrar(self, nombre, liberar):
        with self._cond:
            self._mods[nombre] = {"liberar": liberar, "cargado": False, "en_uso": 0,
                                  "ultimo": time.time(), "pendiente": False, "liberando": False}
        self._asegurar_vigilante()

    def antes_de_cargar(self, nombre):
        """Libera los modelos de los demás módulos (o los marca para liberarlos al terminar)."""
        _dmt_registrar_dlls(f"antes de cargar '{nombre}'")
        a_liberar = []
        with self._cond:
            for otro, m in self._mods.items():
                if otro == nombre or not m["cargado"]:
                    continue
                if m["en_uso"] > 0:
                    m["pendiente"] = True
                else:
                    a_liberar.append(otro)
        for otro in a_liberar:
            self._liberar(otro, f"se va a cargar el modelo de '{nombre}'")

    def marcar_cargado(self, nombre):
        with self._cond:
            m = self._mods.get(nombre)
            if m:
                m["cargado"] = True
                m["pendiente"] = False
                m["ultimo"] = time.time()

    def marcar_descargado(self, nombre):
        with self._cond:
            m = self._mods.get(nombre)
            if m:
                m["cargado"] = False
                m["pendiente"] = False

    def cargado(self, nombre):
        with self._cond:
            m = self._mods.get(nombre)
            return bool(m and m["cargado"])

    @contextlib.contextmanager
    def en_uso(self, nombre):
        """Mientras dure el bloque, el modelo de 'nombre' no se libera."""
        with self._cond:
            m = self._mods.get(nombre)
            if m is not None:
                while m["liberando"]:
                    self._cond.wait(0.5)
                m["en_uso"] += 1
        try:
            yield
        finally:
            liberar_ahora = False
            with self._cond:
                if m is not None:
                    m["en_uso"] = max(0, m["en_uso"] - 1)
                    m["ultimo"] = time.time()
                    liberar_ahora = m["en_uso"] == 0 and m["pendiente"] and m["cargado"]
                # Botón "Liberar modelo de IA" pendiente: ¿era el último trabajando?
                revisar_todo = (self._liberar_todo
                                and not any(x["en_uso"] > 0 for x in self._mods.values()))
            if liberar_ahora:
                self._liberar(nombre, "otro módulo cargó su modelo mientras trabajaba")
            if revisar_todo:
                self._liberar_todo_si_no_queda_trabajo()

    def liberar_todo_al_terminar(self, hay_mas_trabajo=None):
        """
        Botón "Liberar modelo de IA" (el modelo que sea: Whisper, OCR o Quitar
        fondo). Si ningún módulo de IA está trabajando ni esperando turno, libera
        YA todo lo cargado; si no, queda pedido y se libera en cuanto termine el
        último trabajo. hay_mas_trabajo(): True si alguien espera turno de IA.
        Devuelve "ahora", "al_terminar" o "nada" (no había modelo cargado).
        """
        with self._cond:
            ocupado = any(m["en_uso"] > 0 for m in self._mods.values())
            hay_cargado = any(m["cargado"] for m in self._mods.values())
        if not ocupado and hay_mas_trabajo is not None:
            try:
                ocupado = bool(hay_mas_trabajo())
            except Exception:
                pass
        if ocupado:
            with self._cond:
                self._liberar_todo = True
                self._hay_mas_trabajo = hay_mas_trabajo
            # Por si justo terminó entre la revisión y el pedido
            self._liberar_todo_si_no_queda_trabajo()
            return "al_terminar"
        if not hay_cargado:
            return "nada"
        self._liberar_cargados("lo pidió el usuario")
        return "ahora"

    def liberacion_pendiente(self):
        """True mientras el botón "Liberar modelo de IA" espera a que termine un trabajo."""
        with self._cond:
            return self._liberar_todo

    def _liberar_todo_si_no_queda_trabajo(self):
        hay_mas = self._hay_mas_trabajo
        try:
            if hay_mas is not None and hay_mas():
                return              # otro espera turno: se libera cuando termine ese
        except Exception:
            pass
        with self._cond:
            if not self._liberar_todo or any(x["en_uso"] > 0 for x in self._mods.values()):
                return
            self._liberar_todo = False
        self._liberar_cargados("lo pidió el usuario (terminó el trabajo en curso)")

    def _liberar_cargados(self, motivo):
        with self._cond:
            nombres = [n for n, m in self._mods.items() if m["cargado"]]
        for n in nombres:
            self._liberar(n, motivo)

    def _liberar(self, nombre, motivo):
        with self._cond:
            m = self._mods.get(nombre)
            if not m or not m["cargado"] or m["en_uso"] > 0 or m["liberando"]:
                return
            m["liberando"] = True
            m["pendiente"] = False
            fn = m["liberar"]
        print(f"[Modelos IA] Liberando '{nombre}' ({motivo}).")
        try:
            fn()
        except Exception as e:
            print(f"[Modelos IA] Error liberando '{nombre}': {e}")
        finally:
            with self._cond:
                m["cargado"] = False
                m["liberando"] = False
                self._cond.notify_all()

    def _asegurar_vigilante(self):
        with self._cond:
            if self._vigilante is not None:
                return
            self._vigilante = threading.Thread(target=self._vigilar, name="dmt_modelos_ia", daemon=True)
            self._vigilante.start()

    def _vigilar(self):
        while True:
            time.sleep(self.REVISION_S)
            ahora = time.time()
            with self._cond:
                vencidos = [n for n, m in self._mods.items()
                            if m["cargado"] and m["en_uso"] == 0 and not m["liberando"]
                            and ahora - m["ultimo"] >= self.INACTIVIDAD_S]
            for n in vencidos:
                self._liberar(n, "20 minutos sin uso")
            # Liberación pedida con el botón cuyo trabajo terminó sin avisar
            # (p. ej. se canceló mientras esperaba turno)
            if self.liberacion_pendiente():
                self._liberar_todo_si_no_queda_trabajo()


class _TrabajoDetenido(Exception):
    """Se canceló el trabajo mientras esperaba su turno."""


class LoteTrabajo:
    """
    Un lote de archivos en curso de UN módulo. Cada módulo tiene el suyo, así
    pueden trabajar VARIOS A LA VEZ (convertir video mientras se comprimen
    imágenes, por ejemplo) sin pisarse las banderas de cancelar, los procesos
    externos (FFmpeg, Ghostscript) ni el resumen final.
    """
    NOMBRES = {
        "video": "Conversión de video",
        "image": "Conversión de imágenes",
        "audio": "Conversión de audio",
        "ocr": "Extracción de texto (OCR)",
        "transcribe": "Transcripción",
        "rembg": "Quitar fondo",
    }

    def __init__(self, modo, cola=()):
        self.modo = modo
        self.cola = list(cola)
        self.saltar = False        # SALTAR: salta el archivo en curso
        self.cortar = False        # CANCELAR: termina el actual y corta la cola
        self.proceso = None        # proceso externo en curso (FFmpeg, Ghostscript...)
        self.hilo = None
        self.inicio = time.time()
        self.pistas_audio = {}     # pistas de audio elegidas para usar en los demás archivos

    @property
    def nombre(self):
        return self.NOMBRES.get(self.modo, self.modo)


class CarrilIA:
    """
    Carril EXCLUSIVO para lo que carga modelos de IA (OCR, Transcripción,
    Quitar fondo): dos modelos grandes a la vez saturan la RAM/VRAM y terminan
    más lento (o revientan). Aquí trabaja uno y los demás esperan turno en
    orden de llegada, avisando en pantalla a quién esperan.

    Lo que NO usa IA (video, audio, imágenes, PDF, descargas) no pasa por aquí:
    eso sí corre en paralelo.
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._dueno = None          # (clave, etiqueta)
        self._hilo = None           # hilo dueño (para permitir anidar)
        self._veces = 0
        self._cola = []

    def hay_en_espera(self):
        """True si algún módulo de IA está esperando su turno."""
        with self._cond:
            return bool(self._cola)

    def ocupado_por(self, salvo=None):
        """Etiqueta de quien está trabajando ahora (None si está libre)."""
        with self._cond:
            if self._dueno and self._dueno[0] != salvo:
                return self._dueno[1]
            return None

    @contextlib.contextmanager
    def turno(self, clave, etiqueta, on_espera=None, debe_cortar=None):
        """
        Reserva el carril mientras dure el bloque.
          · on_espera(quien): se llama UNA vez si hay que esperar.
          · debe_cortar(): si se vuelve True mientras espera, lanza _TrabajoDetenido.
        """
        yo = threading.current_thread()
        with self._cond:
            if self._dueno and self._dueno[0] == clave and self._hilo is yo:
                self._veces += 1            # mismo módulo y mismo hilo: no se bloquea
            else:
                turno = object()
                self._cola.append(turno)
                avisado = False
                try:
                    while self._dueno is not None or self._cola[0] is not turno:
                        if debe_cortar and debe_cortar():
                            raise _TrabajoDetenido(self._dueno[1] if self._dueno else "")
                        if not avisado and on_espera and self._dueno:
                            avisado = True
                            try:
                                on_espera(self._dueno[1])
                            except Exception:
                                pass
                        self._cond.wait(0.3)
                    self._cola.remove(turno)
                except BaseException:
                    if turno in self._cola:
                        self._cola.remove(turno)
                    self._cond.notify_all()
                    raise
                self._dueno = (clave, etiqueta)
                self._hilo = yo
                self._veces = 1
        try:
            yield
        finally:
            with self._cond:
                self._veces -= 1
                if self._veces <= 0:
                    self._dueno = None
                    self._hilo = None
                    self._veces = 0
                self._cond.notify_all()
