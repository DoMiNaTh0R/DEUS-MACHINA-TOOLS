# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Transcribir archivos de audio y video que ya están en el equipo."""
import concurrent.futures
import os
import time
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.carga import WhisperModel, disponible
from deus_machina.nucleo.ffmpeg import vid_info
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.pistas import pistas_para
from deus_machina.servicios.transcripcion.modelo import whisper
from deus_machina.servicios.transcripcion.whisper import (FORMATOS, MODELO_DEFECTO, WHISPER_SR, Ajustes, decodificar, extension_de,
                                                          guardar_segmentos, medidas_de_corte, preparar_segmentos, tarea_real,
                                                          transcribir_audio)


@dataclass
class OpcionesTranscripcion:
    modelo: str = MODELO_DEFECTO
    usar_gpu: bool = False
    formato: str = FORMATOS[0]
    idioma: object = None               # None = detectarlo solo
    tarea: str = "transcribe"           # "translate": el resultado sale en inglés
    rapido: bool = False                # por lotes: 2-4x más rápido en archivos largos con GPU
    destino: Destino = field(default_factory=Destino)
    unir: object = None                 # ArchivoUnico: todo el lote en un solo archivo del formato elegido
    ajustes: Ajustes = field(default_factory=Ajustes)      # vocabulario y corte de los subtítulos


def transcribir(ruta, op, ctx):
    """Genera el .txt/.srt/.vtt/.lrc de un archivo. Devuelve (ok, mensaje, tiempos)."""
    if not disponible(WhisperModel):
        return False, "faster-whisper no disponible. Verifica la instalación.", ""
    t_total = time.time()
    audio = None
    try:
        # Varias pistas de audio (películas, videos doblados): se pregunta cuál transcribir
        pista = None
        audios = vid_info(ruta).get("audios") or []
        if len(audios) >= 2:
            elegidas = pistas_para(ctx, ruta, audios, "transcribe", multiple=False)
            if not elegidas:
                return False, "⏭ Omitido (no se eligió pista de audio)"
            pista = elegidas[0]

        ctx.estado("Leyendo audio (ffmpeg)…", "#3498db")
        ctx.progreso(0.05)

        def _al_proceso(p):
            ctx.proceso = p

        def _aviso(texto, color, fraccion):
            ctx.estado(texto, color)
            ctx.progreso(fraccion)

        # La lectura corre en paralelo mientras se verifica o carga el modelo
        with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="dmt_whisper_audio") as pool:
            futuro = pool.submit(decodificar, ruta, pista, lambda: ctx.saltar, _al_proceso)
            tamano, _disp, ya_estaba = whisper.asegurar(op.modelo, op.usar_gpu, _aviso, debe_parar=lambda: ctx.saltar)
            if ya_estaba:
                ctx.estado(f"Modelo {tamano} ya listo en memoria", "#27ae60")
            ctx.estado("Terminando de leer el audio…", "#3498db")
            try:
                audio = futuro.result()
            except RuntimeError as e:
                # Error del archivo (p. ej. sin pista de audio): el modelo se queda cargado
                return False, str(e)[:60], ""

        if ctx.saltar:
            raise InterruptedError("Cancelado")
        if audio is None or audio.size == 0:
            return False, "No se pudo leer el audio", ""

        total = (audio.shape[0] / WHISPER_SR) or 1
        ctx.estado("Iniciando transcripción Whisper…", "#2cc985")
        ctx.progreso(0.50)
        t_modelo = time.time()
        segmentos, info = transcribir_audio(whisper.modelo, audio, op.idioma, tarea_real(op.modelo, op.tarea), op.rapido,
                                            op.ajustes.vocabulario, medidas_de_corte(op.formato, op.ajustes) is not None)
        resultado = []
        for seg in segmentos:
            if ctx.saltar:
                raise InterruptedError("Cancelado por usuario")
            resultado.append(seg)
            ctx.progreso(0.50 + min(seg.end / total, 1.0) * 0.45)
            ctx.estado(f"Transcribiendo... {int((seg.end / total) * 100)}%", "#2cc985")

        mm, ms = divmod(int(time.time() - t_modelo), 60)
        tm, ts = divmod(int(time.time() - t_total), 60)
        tiempos = f"Total:{tm:02}m:{ts:02}s | Modelo:{mm:02}m:{ms:02}s"

        ctx.estado("Guardando archivo…", "#9b59b6")
        ctx.progreso(0.97)
        carpeta = op.destino.carpeta_para(ruta)
        ctx.salida(carpeta)
        idioma = info.language.upper() if info else '??'
        if op.unir is not None:
            ruta_unica = op.unir.agregar_segmentos(carpeta, os.path.basename(ruta),
                                                   preparar_segmentos(resultado, op.formato, op.ajustes), total)
            ctx.salida(os.path.dirname(ruta_unica))
            return True, f"✅ LISTO ({idioma}) · agregado al archivo único", tiempos
        base = os.path.splitext(os.path.basename(ruta))[0]
        # Nunca sobre un archivo existente (p. ej. los subtítulos .srt que ya traía el video)
        salida = _ruta_unica(os.path.join(carpeta, f"{base}{extension_de(op.formato)}"))
        guardar_segmentos(resultado, op.formato, salida, op.ajustes)
        return True, f"✅ LISTO ({info.language.upper() if info else '??'})", tiempos

    except InterruptedError:
        # El modelo queda listo para el archivo siguiente: se libera al terminar o con el gestor
        print("🚫 Cancelación detectada — modelo conservado en memoria para el siguiente archivo.")
        return False, "SALTADO", ""
    except Exception as e:
        print(f"Error Whisper CRÍTICO: {e}")
        whisper.descargar()
        return False, str(e)[:40], ""
    finally:
        audio = None
