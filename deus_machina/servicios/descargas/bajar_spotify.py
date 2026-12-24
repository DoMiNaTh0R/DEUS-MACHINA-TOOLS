# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Descargas de Spotify con spotDL (canción, álbum o playlist). La carátula la incrusta el propio
spotDL con el arte oficial. Spotify NO pasa por la cola: cada canción se busca y se baja aparte
(ya es lento de por sí) y no debe esperar ni frenar a las de YouTube.
"""
import os
import re
import shutil
import subprocess
import threading

from deus_machina.nucleo.deno import asegurar_deno_disponible
from deus_machina.nucleo.ffmpeg import get_startup_info
from deus_machina.nucleo.procesos import _cmd_modulo_python, _env_subproceso_utf8, _proc_matar_arbol
from deus_machina.servicios.descargas.cola import _YtDetenido
from deus_machina.servicios.descargas.spotify import _spotdl_listar, asegurar_spotdl_disponible
from deus_machina.servicios.descargas.tarea import (AMARILLO, CANCELADA, CIAN, CON_ERROR, LILA, NARANJA, PAUSADA, ROJO, VERDE,
                                                    nombre_seguro)

COMPLETAR_CADA = 50     # cada lote es UN proceso de spotDL; entre lotes se pregunta si se sigue
_ACCIONES = {"Searching": "Buscando", "Getting": "Obteniendo info", "Downloading": "Descargando",
             "Embedding": "Incrustando datos", "Done": "Listo"}
_FORMATOS = {"MP3": "mp3", "M4A": "m4a", "OPUS": "opus", "WAV": "wav", "MP4": "m4a", "MKV": "m4a"}  # spotDL es solo audio
# spotDL cuenta como "complete" también las que fallaron: estas no llegaron a bajarse
_ERRORES = ("audioprovidererror", "downloaderror", "ffmpegerror")


def _nombre_de(c):
    artista = c.get("artist") or (c.get("artists") or [""])[0] or ""
    return f"{artista} - {c.get('name') or c.get('title') or 'Canción'}".strip(" -")


def _bitrate_de(contenedor, calidad):
    # Modo Video: spotDL solo baja audio, así que el M4A de YouTube tal cual (sin recomprimir)
    if contenedor in ("MP4", "MKV"):
        return "disable"
    if "Optimizado" in calidad:
        return "192k"
    if "Estándar" in calidad:
        return "128k"
    if "Ligero" in calidad:
        return "64k"
    return "disable"


def tipo_y_nombre(url, canciones):
    """El tipo sale de la URL, que es 100% confiable; el nombre, de la metadata de spotDL."""
    url = url.lower()
    if "/playlist/" in url:
        tipo, nombre = "Playlist", canciones[0].get("list_name") or ""
    elif "/album/" in url:
        tipo, nombre = "Album", canciones[0].get("album_name") or ""
    else:
        tipo, nombre = "Playlist", canciones[0].get("list_name") or canciones[0].get("album_name") or ""    # /artist/...
    return tipo, nombre or "Spotify"


def _correr_spotdl(t, consultas, carpeta, total, args, offset=0):
    """
    UNA sola instancia de spotDL para varias canciones: lanzar un proceso por canción costaba 3-5 s de
    arranque cada vez. Lee el avance real ("N/M complete") y la canción en curso ("Título: acción") para
    mostrar el estado en español. Devuelve (completadas, sin coincidencia, errores).
    """
    hechas, sin_coincidencia, errores = 0, [], []
    plantilla = os.path.join(carpeta, "{artists} - {title}.{output-ext}")
    # Varias a la vez (spotDL las busca y baja en paralelo): de a una, un álbum tardaba muchísimo
    hilos = max(1, min(3, len(consultas)))
    proceso = subprocess.Popen(_cmd_modulo_python("spotdl") + ["download"] + list(consultas) +
                               ["--output", plantilla, "--threads", str(hilos)] + args,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8",
                               errors="ignore", startupinfo=get_startup_info(), env=_env_subproceso_utf8())
    t.process_handle = proceso
    try:
        for linea in proceso.stdout:
            if t.status in (CANCELADA, PAUSADA) or t.cancel_flag:
                _proc_matar_arbol(proceso)
                break
            linea = linea.rstrip()
            print(f"[spotDL] {linea}")
            bajo = linea.lower()
            # OJO: "YouTube Music returned no usable results" NO es un fallo: solo pasó al siguiente
            # proveedor. El fallo real es "no match could be found".
            if "no match could be found" in bajo or "lookuperror" in bajo or ("skipping" in bajo and "exist" not in bajo):
                sin_coincidencia.append(linea)
            elif any(e in bajo for e in _ERRORES):
                errores.append(linea)
            m = re.search(r"(\d+)\s*/\s*(\d+)\s+complete", bajo)
            if m:
                hechas = int(m.group(1))
                t.av.progreso(min(1.0, (offset + hechas) / max(1, total)))
                continue
            m = re.match(r"^(.*?):\s*(Searching|Getting|Downloading|Embedding|Done)", linea)
            if m:
                n = min(offset + hechas + 1, total)
                t.av.estado(f"({n}/{total}) {_ACCIONES.get(m.group(2), 'Procesando')}: {m.group(1)[:45]}")
        proceso.wait()
    finally:
        t.process_handle = None
    return hechas, sin_coincidencia, errores


def _final(t, hechas, total, sin_match, errores):
    """El estado al terminar, con lo que de verdad quedó descargado."""
    reales = max(0, hechas - len(sin_match) - len(errores))
    t.av.progreso(1.0)
    if errores and not reales:
        t.av.estado(f"No se pudo descargar: {errores[0][:70]}", ROJO)
        t.terminar(CON_ERROR)
        return
    if sin_match and not reales:
        t.av.estado("No se encontró match en YouTube", NARANJA)
    elif sin_match or errores:
        t.av.estado(f"{reales}/{total} descargadas  (sin match: {len(sin_match) + len(errores)})", AMARILLO)
    else:
        t.av.estado(f"{reales}/{total} descargadas", VERDE)
    t.terminar()


def correr_spotify(t):
    cfg = t.cfg
    url, carpeta, contenedor = cfg.url, cfg.carpeta, cfg.contenedor
    hilo = threading.current_thread()
    temp_dir = None

    def _detenido():
        return t.detenida(hilo)

    def _proceso(p):
        t.process_handle = p

    def _fin_detenido(hechas, total):
        t.av.estado(f"Detenido en {hechas}/{total}", NARANJA)

    try:
        os.makedirs(carpeta, exist_ok=True)
        t.av.estado("Preparando spotDL...", CIAN)
        listo = asegurar_spotdl_disponible(status_cb=lambda m: t.av.estado(m, CIAN))
        # spotDL descarga desde YouTube con yt-dlp: Deno resuelve los retos JS
        try:
            asegurar_deno_disponible(status_cb=lambda m: t.av.estado(m, LILA))
        except Exception as e:
            print(f"[Spotify] asegurar_deno_disponible no crítico: {e}")
        if not listo:
            t.av.estado("spotDL no disponible (revisa consola)", ROJO)
            t.terminar(CON_ERROR)
            return

        args = ["--audio", "youtube", "--format", _FORMATOS.get(contenedor, "mp3"),
                "--bitrate", _bitrate_de(contenedor, cfg.calidad),
                "--max-retries", "1",   # de la API de Spotify (no tiene que ver con YouTube Music)
                "--simple-tui", "--log-level", "INFO"]

        if _detenido():
            raise _YtDetenido("Detenido por usuario")
        t.av.estado("Analizando enlace de Spotify...", CIAN)
        temp_dir = os.path.join(carpeta, f"_sp_tmp_{t.id[:8]}")
        os.makedirs(temp_dir, exist_ok=True)
        canciones = []
        try:
            # Se puede cancelar mientras dice "Analizando"
            canciones = _spotdl_listar(url, args, debe_parar=_detenido, carpeta_tmp=temp_dir, on_proceso=_proceso)
        except _YtDetenido:
            raise
        except Exception as e:
            print(f"[Spotify] No se pudo resolver la lista: {e}")

        if not canciones:
            # Link raro, canción suelta...: en vez de morir, se le pasa la URL tal cual a spotDL
            print("[Spotify] Sin lista previa; descargando la URL directamente.")
            t.av.estado("Descargando desde Spotify...")
            hechas, sin_m, errores = _correr_spotdl(t, [url], carpeta, 1, args)
            if t.status not in (CANCELADA, PAUSADA):
                _final(t, max(1, hechas), 1, sin_m, errores)
            return

        total = len(canciones)
        if total > 1:
            tipo, nombre = tipo_y_nombre(url, canciones)
            if not t.gestor.preguntar(f"{tipo} de Spotify detectada",
                                      f"Se detectó un(a) {tipo.lower()} de {total} canción(es):\n\n\"{nombre[:80]}\"\n\n"
                                      f"Se descargarán en una subcarpeta \"{tipo} - {nombre[:60]}\",\n"
                                      f"preguntando cada {COMPLETAR_CADA} canciones si deseas continuar.\n\n¿Deseas continuar?"):
                t.av.estado("Cancelado por usuario.", NARANJA)
                t.terminar()
                return
            subcarpeta = nombre_seguro(f"{tipo} - {nombre[:70]}", f"{tipo} - Spotify")
            destino = os.path.join(carpeta, subcarpeta)
            os.makedirs(destino, exist_ok=True)
            t.av.nombre(f"{subcarpeta}  (0/{total})")
        else:
            subcarpeta = ""
            destino = carpeta
            t.av.nombre(_nombre_de(canciones[0])[:60])

        hechas_total = 0
        sin_match, errores_total = [], []
        t.av.progreso(0)
        for inicio in range(0, total, COMPLETAR_CADA):
            if t.status in (CANCELADA, PAUSADA) or t.cancel_flag:
                _fin_detenido(hechas_total, total)
                break
            consultas = []
            for c in canciones[inicio:inicio + COMPLETAR_CADA]:
                su = c.get("url") or (c.get("external_urls") or {}).get("spotify") or ""
                consultas.append(su or _nombre_de(c))
            if total > 1:
                t.av.nombre(f"{subcarpeta}  ({inicio + 1}/{total})")
            if not t.vigente(hilo):
                return
            t.av.estado("Descargando desde Spotify...")
            try:
                hechas, sin_m, errores = _correr_spotdl(t, consultas, destino, total, args, offset=inicio)
                hechas_total += hechas
                sin_match.extend(sin_m)
                errores_total.extend(errores)
            except Exception as e:
                print(f"[Spotify] Error en el lote desde {inicio + 1}: {e}")
            t.av.avisar_cambio()
            if t.status in (CANCELADA, PAUSADA) or t.cancel_flag:
                _fin_detenido(hechas_total, total)
                break
            siguiente = inicio + COMPLETAR_CADA
            if siguiente < total:
                # Sin pausa entre lotes: cada lote ya es un solo proceso de spotDL para varias canciones
                if not t.gestor.preguntar("Continuar descarga de Spotify",
                                          f"Van {hechas_total} canciones descargadas.\nQuedan {total - siguiente} canción(es).\n\n"
                                          "¿Deseas continuar con la descarga?"):
                    t.av.estado(f"Detenido por usuario ({hechas_total}/{total})", NARANJA)
                    t.terminar()
                    return

        if t.status not in (CANCELADA, PAUSADA):
            _final(t, hechas_total, total, sin_match, errores_total)

    except Exception as e:
        # Se pausó y se reanudó mientras este hilo seguía: la tarea ya es de otro hilo
        if not t.vigente(hilo) or isinstance(e, _YtDetenido) or t.status in (CANCELADA, PAUSADA):
            return
        print(f"[Spotify] Error: {e}")
        t.av.estado(f"Error: {str(e)[:50]}", ROJO)
        t.terminar(CON_ERROR)
    finally:
        if temp_dir and t.vigente(hilo):
            shutil.rmtree(temp_dir, ignore_errors=True)
        t.av.avisar_cambio()
