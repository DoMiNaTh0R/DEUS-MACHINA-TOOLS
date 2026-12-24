# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Gestor del motor de OCR (lado de la app): arranca, vigila y habla con el proceso."""
import multiprocessing
import os
import threading
import time

from deus_machina.servicios.ocr.constantes import OCR_NOMBRES
from deus_machina.servicios.ocr.motor import _ocr_proceso_principal


class GestorMotorOCR:
    """
    Dueño único del motor OCR. El motor corre en un PROCESO aparte:
      · la interfaz ya no se congela ("No responde"): PaddlePaddle retiene el
        GIL de Python al importarse, al crear el predictor y al inferir;
      · descargar = cerrar el proceso -> se libera el 100 % de RAM y VRAM;
      · si Paddle GPU revienta, la app sigue viva y se pasa a RapidOCR.
    Un proceso por motor: cambiar de motor cierra el anterior.
    """
    TIEMPO_CARGA_MAX = 3600      # incluye la descarga de modelos la primera vez

    def __init__(self, on_estado=None, gestor_ia=None):
        self.on_estado = on_estado      # callback(texto, color, evento, modo) desde cualquier hilo
        self.gestor_ia = gestor_ia
        self.modo = None                # motor cargado ahora
        self.cargando = None            # motor que se está cargando
        self.gpu_fallida = False        # Paddle GPU falló en esta sesión
        self._proc = None
        self._conn = None
        self._lock = threading.RLock()

    def _avisar(self, texto, color, evento=None, modo=None):
        """evento: "cargando" | "listo" | "error" | "descargado" | "aviso" (del proceso)."""
        if self.on_estado:
            try:
                self.on_estado(texto, color, evento, modo)
            except Exception:
                pass

    def _vivo(self):
        try:
            return self._proc is not None and self._proc.is_alive()
        except Exception:
            return False

    def _error_proceso_caido(self):
        codigo = None
        try:
            if self._proc is not None:
                self._proc.join(3)
                codigo = self._proc.exitcode
        except Exception:
            pass
        if isinstance(codigo, int) and codigo < 0 and os.name != "nt":
            texto = f"señal {-codigo}"
        elif isinstance(codigo, int) and (codigo < 0 or codigo > 255):
            texto = f"0x{codigo & 0xFFFFFFFF:08X}"
        else:
            texto = str(codigo)
        return RuntimeError(
            f"El motor OCR se cerró inesperadamente (código {texto}). "
            f"Detalle en %LOCALAPPDATA%\\DEUS MACHINA\\DeusMachinaTools\\logs\\motor_ocr.log")

    def _esperar(self, timeout, on_espera=None):
        """Espera la respuesta del proceso reenviando sus mensajes de estado."""
        inicio = time.time()
        while True:
            try:
                hay = self._conn.poll(0.2)
            except (EOFError, OSError) as e:
                raise self._error_proceso_caido() from e
            if hay:
                try:
                    msg = self._conn.recv()
                except (EOFError, OSError) as e:
                    raise self._error_proceso_caido() from e
                if msg[0] == "estado":
                    self._avisar(msg[1], msg[2], "aviso", self.cargando or self.modo)
                    continue
                if msg[0] == "ok":
                    return msg[1]
                if msg[0] == "error":
                    if len(msg) > 2:
                        print(msg[2])
                    raise RuntimeError(msg[1])
                continue
            if not self._vivo():
                raise self._error_proceso_caido()
            transcurrido = time.time() - inicio
            if on_espera:
                try:
                    on_espera(transcurrido)
                except Exception:
                    pass
            if transcurrido > timeout:
                raise TimeoutError("El motor OCR no respondió a tiempo.")

    def _iniciar_proceso(self):
        ctx = multiprocessing.get_context("spawn")
        conn_padre, conn_hijo = ctx.Pipe(duplex=True)
        proc = ctx.Process(target=_ocr_proceso_principal, args=(conn_hijo,),
                           name="dmt_ocr_motor", daemon=True)
        proc.start()
        conn_hijo.close()
        self._proc, self._conn = proc, conn_padre

    def _cerrar_proceso(self, forzar=False):
        proc, conn = self._proc, self._conn
        habia_motor = self.modo is not None or proc is not None
        self._proc = self._conn = None
        self.modo = None
        if proc is not None:
            try:
                if not forzar and proc.is_alive() and conn is not None:
                    conn.send(("salir",))
                    proc.join(5)
            except Exception:
                pass
            try:
                if proc.is_alive():
                    proc.terminate()
                    proc.join(3)
                if proc.is_alive():
                    proc.kill()
                    proc.join(2)
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if habia_motor:
            if self.gestor_ia is not None:
                self.gestor_ia.marcar_descargado("ocr")
            self._avisar("Motor: sin cargar (se carga al extraer)", "gray", "descargado")

    # ---------------- API pública (cualquier hilo) ----------------
    def esta_listo(self, modo):
        """True si 'modo' ya está cargado en su proceso (no hará falta cargarlo)."""
        return self._vivo() and self.modo == modo

    def asegurar(self, modo, timeout=None, on_espera=None):
        """Deja listo el motor 'modo' (lo carga en su proceso si hace falta)."""
        with self._lock:
            if self._vivo() and self.modo == modo:
                return True
            self._cerrar_proceso()                   # otro motor (o proceso muerto)
            if self.gestor_ia is not None:
                self.gestor_ia.antes_de_cargar("ocr")
            self.cargando = modo
            self._avisar(f"Motor: cargando {OCR_NOMBRES[modo]}…", "orange", "cargando", modo)
            try:
                self._iniciar_proceso()
                self._conn.send(("cargar", modo))
                self._esperar(timeout or self.TIEMPO_CARGA_MAX, on_espera)
                self.modo = modo
                if self.gestor_ia is not None:
                    self.gestor_ia.marcar_cargado("ocr")
                self._avisar(f"Motor: {OCR_NOMBRES[modo]} ✅ (en memoria)", "#2cc985", "listo", modo)
                return True
            except BaseException:
                self._cerrar_proceso(forzar=True)
                self._avisar(f"Motor: error al cargar {OCR_NOMBRES[modo]}", "#c92c2c", "error", modo)
                raise
            finally:
                self.cargando = None

    def predecir(self, img_bgr, timeout=1800, on_espera=None, cajas=False):
        """
        Las líneas de texto de la imagen. cajas=True: [(texto, polígono, [(palabra, polígono), ...], confianza), ...]
        con las posiciones en píxeles (para el PDF buscable).
        """
        with self._lock:
            if not self._vivo():
                raise RuntimeError("No hay motor OCR cargado")
            self._conn.send(("predecir", img_bgr, bool(cajas)))
            return self._esperar(timeout, on_espera)

    def vaciar_cache(self):
        with self._lock:
            if self._vivo() and (self.modo or "") == "paddle_gpu":
                try:
                    self._conn.send(("vaciar_cache",))
                    self._esperar(60)
                except Exception as e:
                    print(f"[OCR] No se pudo vaciar la caché de Paddle: {e}")

    def descargar(self, timeout=None):
        """Cierra el proceso del motor (libera toda su RAM/VRAM)."""
        with self._lock:
            self._cerrar_proceso()

    def cerrar(self):
        """Al salir de la app: termina el proceso sin esperar a nadie."""
        proc = self._proc
        if proc is not None:
            try:
                if proc.is_alive():
                    proc.kill()
            except Exception:
                pass
