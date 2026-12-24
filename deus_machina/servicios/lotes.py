# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Motor común de los lotes de archivos (Video, Imagen, Audio, OCR y Transcripción), sin
interfaz. Cada trabajo recibe un Contexto: por ahí avisa su avance, sabe si debe parar
y pregunta lo que haga falta. Sin interfaz conectada, los avisos no hacen nada, así que
los mismos trabajos se pueden probar directamente.
"""
import concurrent.futures
import contextlib
import os
import threading
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.carga import recolectar
from deus_machina.nucleo.trabajos import LoteTrabajo, _TrabajoDetenido

CANCELADO_NO_PROCESADO = "⏹ CANCELADO (no se procesó)"

# El lote del hilo actual: 'saltar' y 'proceso' son de CADA módulo. Si conviertes video
# mientras comprimes imágenes, cancelar uno no toca al otro.
_lote_hilo = threading.local()


def lote_del_hilo():
    return getattr(_lote_hilo, "actual", None)


@dataclass
class Destino:
    """A dónde va la salida de un trabajo. Se copia al iniciar: no depende de la pantalla."""
    modo: str = "misma"                 # "misma" | "sub" | "otra"
    subcarpeta: str = ""
    ruta: str = ""

    def carpeta_para(self, archivo, crear=True):
        carpeta = os.path.dirname(archivo)
        if self.modo == "sub" and self.subcarpeta:
            carpeta = os.path.join(carpeta, self.subcarpeta)
            if crear:
                os.makedirs(carpeta, exist_ok=True)
        elif self.modo == "otra" and self.ruta:
            carpeta = self.ruta
        return carpeta


@dataclass
class Contexto:
    """Lo que un trabajo necesita del exterior. Todos los avisos son seguros desde un hilo."""
    lote: LoteTrabajo = None
    al_estado: object = None            # f(texto, color)
    al_progreso: object = None          # f(fraccion 0..1)
    al_contador: object = None          # f(texto)
    al_archivo: object = None           # f(indice, ruta): empieza este archivo
    al_estado_archivo: object = None    # f(ruta, texto, color, fraccion | None)
    al_salida: object = None            # f(carpeta): aquí se guardó algo
    en_ui_espera: object = None         # f(fn, *args, **kwargs): corre fn en la interfaz y espera
    al_ocupado: object = None           # f(bool): trabajando sin saber cuánto falta (cargar un modelo)
    extra: dict = field(default_factory=dict)

    # --- avisos -----------------------------------------------------------------
    def estado(self, texto, color=None):
        if self.al_estado:
            self.al_estado(texto, color)

    def progreso(self, fraccion):
        if self.al_progreso:
            self.al_progreso(fraccion)

    def contador(self, texto):
        if self.al_contador:
            self.al_contador(texto)

    def archivo(self, indice, ruta):
        if self.al_archivo:
            self.al_archivo(indice, ruta)

    def estado_archivo(self, ruta, texto, color=None, fraccion=None):
        if self.al_estado_archivo:
            self.al_estado_archivo(ruta, texto, color, fraccion)

    def salida(self, carpeta):
        if self.al_salida and carpeta:
            self.al_salida(carpeta)

    def ocupado(self, si):
        if self.al_ocupado:
            self.al_ocupado(si)

    def preguntar(self, fn, *args, **kwargs):
        """Corre fn en el hilo de la interfaz y espera su respuesta."""
        if self.en_ui_espera:
            return self.en_ui_espera(fn, *args, **kwargs)
        return fn(*args, **kwargs)

    # --- cancelación ------------------------------------------------------------
    @property
    def saltar(self):
        """SALTAR: se salta el archivo en curso."""
        return bool(self.lote and self.lote.saltar)

    @property
    def cortar(self):
        """CANCELAR: termina el archivo actual y no sigue con la cola."""
        return bool(self.lote and self.lote.cortar)

    @property
    def proceso(self):
        return self.lote.proceso if self.lote else None

    @proceso.setter
    def proceso(self, valor):
        if self.lote:
            self.lote.proceso = valor


def _imagenes_en_paralelo(lote, cola, trabajar, ctx, report):
    """
    Convertir / comprimir imágenes: 2 o 3 a la vez según los núcleos del equipo.
    CANCELAR deja terminar las que ya empezaron y no arranca las demás. El resumen
    queda en el orden de la lista.
    """
    total = len(cola)
    hilos = min(total, 3 if (os.cpu_count() or 2) >= 6 else 2)
    resultados = [None] * total
    hechos = [0]
    candado = threading.Lock()

    def _marcar(path, r):
        """El estado de la fila apenas termina ESA imagen (no al final de todas)."""
        if r is None:
            ctx.estado_archivo(path, "Cancelado", "orange", 0)
        elif r[0]:
            ctx.estado_archivo(path, "Listo", "#2cc985", 1)
        elif str(r[1]).startswith("⏭"):
            ctx.estado_archivo(path, "Omitido", "#e6b800", 0)
        else:
            ctx.estado_archivo(path, "Error", "#e74c3c", 0)

    def _una(i, path):
        _lote_hilo.actual = lote
        r = None
        try:
            if lote.cortar:
                return i, None
            ctx.estado_archivo(path, "Procesando…")
            try:
                r = trabajar(path, ctx)
            except Exception as e:
                r = (False, f"Excepción Crítica: {str(e)}")
            return i, r
        finally:
            _lote_hilo.actual = None
            _marcar(path, r)
            with candado:
                hechos[0] += 1
                n = hechos[0]
            ctx.progreso(n / total)
            ctx.contador(f"{n}/{total}  —  {hilos} a la vez")

    ctx.estado(f"Procesando {hilos} imágenes a la vez…")
    with concurrent.futures.ThreadPoolExecutor(max_workers=hilos, thread_name_prefix="dmt_img") as pool:
        for fut in concurrent.futures.as_completed([pool.submit(_una, i, p) for i, p in enumerate(cola)]):
            i, r = fut.result()
            resultados[i] = r

    # El resumen, en el orden de la lista (los estados de cada fila ya se pusieron al terminar cada una)
    for path, r in zip(cola, resultados):
        name = os.path.basename(path)
        if r is None:
            report.append(f"{name}: {CANCELADO_NO_PROCESADO}")
        elif r[0]:
            report.append(f"{name}: ✅ OK")
        elif str(r[1]).startswith("⏭"):
            report.append(f"{name}: {r[1]}")         # omitido a propósito, no es un error
        else:
            report.append(f"{name}: ❌ {r[1]}")
            print(f"Error en {name}: {r[1]}")


def correr_lote(lote, trabajar, ctx, *, carril=None, clave_ia=None, uso_modelo=None, en_paralelo=False,
                al_esperar=None, detallar_ok=False, al_iniciar_archivo=None):
    """
    Procesa la cola de 'lote' con trabajar(ruta, ctx) -> (ok, mensaje[, tiempo]).
    Devuelve el reporte (una línea por archivo). Corre en el hilo del lote.
      · carril / clave_ia: turno exclusivo para lo que carga modelos de IA.
      · uso_modelo: gestor_ia.en_uso(...) para que el modelo no se libere a mitad.
      · en_paralelo: imágenes, varias a la vez.
      · detallar_ok: el reporte conserva el detalle (qué motor se usó).
    """
    _lote_hilo.actual = lote
    modo = lote.modo
    cola = list(lote.cola)
    total = len(cola)
    report = []

    def _avisar_espera(quien):
        if al_esperar:
            al_esperar(quien)
        else:
            ctx.estado(f"⏳ Esperando a que termine {quien}…", "#d4ac0d")
        print(f"[Carril IA] {LoteTrabajo.NOMBRES.get(modo, modo)} espera a {quien}.")

    turno = (carril.turno(clave_ia, LoteTrabajo.NOMBRES.get(modo, modo), on_espera=_avisar_espera,
                          debe_cortar=lambda: lote.cortar)
             if carril and clave_ia else contextlib.nullcontext())
    try:
        with turno, (uso_modelo or contextlib.nullcontext()):
            if en_paralelo and total > 1:
                _imagenes_en_paralelo(lote, cola, trabajar, ctx, report)
            else:
                for i, path in enumerate(cola):
                    if lote.cortar:
                        # CANCELAR: el archivo anterior ya terminó; el resto no se procesa
                        for resto in cola[i:]:
                            report.append(f"{os.path.basename(resto)}: {CANCELADO_NO_PROCESADO}")
                            ctx.estado_archivo(resto, "Cancelado", "orange", 0)
                        break

                    name = os.path.basename(path)
                    corto = (name[:28] + "…") if len(name) > 29 else name
                    ctx.archivo(i, path)
                    ctx.progreso(0)
                    ctx.contador(f"{i + 1}/{total}  —  {corto}")
                    if al_iniciar_archivo:
                        al_iniciar_archivo(i, path)
                    elif not lote.cortar:
                        ctx.estado(f"Procesando: {corto}")
                    ctx.estado_archivo(path, "Procesando…", None, 0)

                    # Limpieza de RAM cada 25 archivos
                    if i % 25 == 0:
                        recolectar()
                        time.sleep(0.02)

                    success, msg = False, "Error desconocido"
                    try:
                        res = trabajar(path, ctx)
                        if len(res) == 3:
                            success, msg, tiempo = res
                            if success and tiempo:
                                msg = f"{msg} ({tiempo})"
                        else:
                            success, msg = res
                    except Exception as e:
                        success, msg = False, f"Excepción Crítica: {str(e)}"

                    # SALTAR: se salta este archivo, sigue la cola
                    if lote.saltar:
                        detalle = (msg or "").strip()
                        if detalle.upper().startswith("CANCELADO"):
                            detalle = detalle[len("CANCELADO"):].strip(" :·")
                        else:
                            detalle = ""
                        report.append(f"{name}: SALTADO" + (f" ({detalle})" if detalle else ""))
                        ctx.estado("Saltado", "orange")
                        ctx.estado_archivo(path, "Saltado", "orange", 0)
                        lote.saltar = False
                        time.sleep(0.5)
                        continue

                    if success:
                        detalle = (msg or "").strip().lstrip("✅").strip()
                        if detallar_ok and detalle and "COMPLETADO" not in detalle:
                            report.append(f"{name}: ✅ {detalle}")
                        else:
                            report.append(f"{name}: ✅ OK")
                        ctx.estado_archivo(path, "Listo", "#2cc985", 1)
                    elif str(msg).startswith("⏭"):
                        report.append(f"{name}: {msg}")     # omitido a propósito, no es un error
                        ctx.estado_archivo(path, "Omitido", "#e6b800", 0)
                    else:
                        report.append(f"{name}: ❌ {msg}")
                        ctx.estado_archivo(path, "Error", "#e74c3c", 0)
                        print(f"Error en {name}: {msg}")
    except _TrabajoDetenido:
        # Se canceló mientras esperaba turno en el carril de IA
        for resto in cola:
            report.append(f"{os.path.basename(resto)}: {CANCELADO_NO_PROCESADO}")
            ctx.estado_archivo(resto, "Cancelado", "orange", 0)
    finally:
        _lote_hilo.actual = None
    recolectar()
    return report


def resumen_final(report, total, cancelado):
    """(texto del contador, cuántos se procesaron)."""
    hechos = sum(1 for r in report if "CANCELADO (no se procesó)" not in r)
    plural = "s" if total != 1 else ""
    if cancelado:
        return f"Cancelado ({hechos} de {total} archivo{plural})", hechos
    return f"¡Finalizado! ({total} archivo{plural})", hechos
