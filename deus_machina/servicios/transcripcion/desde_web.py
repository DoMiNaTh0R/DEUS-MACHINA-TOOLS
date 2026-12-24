# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Enlace → texto: baja el mejor audio tal cual (opus/m4a), lo lee a memoria, lo transcribe y lo
borra. Videos sueltos, listas de YouTube y, con spotDL, canciones, álbumes y playlists de Spotify.
Acepta varios enlaces a la vez: se atienden uno tras otro con el modelo cargado una sola vez.
"""
import os
import random
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import uuid
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.carga import WhisperModel, disponible, yt_dlp
from deus_machina.nucleo.deno import asegurar_deno_disponible
from deus_machina.servicios.descargas.cola import _esperar_entre_items, _YtDetenido
from deus_machina.servicios.descargas.formatos import _yt_extraer_bajar, _yt_formato_audio
from deus_machina.servicios.descargas.spotify import _spotdl_listar, asegurar_spotdl_disponible, es_url_spotify
from deus_machina.servicios.descargas.ytdlp import _yt_opts_robustos
from deus_machina.servicios.transcripcion.modelo import whisper
from deus_machina.servicios.transcripcion.whisper import (FORMATOS, MODELO_DEFECTO, WHISPER_SR, Ajustes, decodificar, extension_de,
                                                          guardar_segmentos, medidas_de_corte, preparar_segmentos, tarea_real,
                                                          transcribir_audio)

CARPETA_DEFECTO = os.path.join(os.path.expanduser("~"), "Downloads", "Transcripciones_YT")
COMPLETAR_CADA = 25         # en listas largas, cada cuántas se pregunta si se sigue
CANCELADO = "Cancelado por el usuario"
ROJO, NARANJA, VERDE = "#e74c3c", "#f39c12", "#2ecc71"
_PROHIBIDOS = '<>:"/\\|?*\n\r\t'


def texto_modo(rapido):
    """Línea del registro que dice si se transcribe en Modo rápido o en el normal."""
    return ("⚡ Modo rápido: ACTIVADO (transcribe varios trozos a la vez)" if rapido
            else "🐢 Modo rápido: desactivado (modo normal)")


@dataclass
class OpcionesEnlace:
    modelo: str = MODELO_DEFECTO
    usar_gpu: bool = False
    formato: str = FORMATOS[0]
    idioma: object = None
    tarea: str = "transcribe"
    rapido: bool = False
    carpeta: str = CARPETA_DEFECTO
    unir: object = None                 # ArchivoUnico: todo en un solo archivo del formato elegido
    ajustes: Ajustes = field(default_factory=Ajustes)      # vocabulario y corte de los subtítulos


def _localizar_audio(info, carpeta, tmp_id):
    """Ruta del audio que bajó yt-dlp (en su formato original: opus, m4a...)."""
    try:
        for d in (info or {}).get("requested_downloads") or []:
            ruta = d.get("filepath") or d.get("_filename")
            if ruta and os.path.isfile(ruta):
                return ruta
    except Exception:
        pass
    try:
        for nombre in sorted(os.listdir(carpeta)):
            if nombre.startswith(f"yt_trans_{tmp_id}.") and not nombre.endswith((".part", ".ytdl", ".temp")):
                ruta = os.path.join(carpeta, nombre)
                if os.path.isfile(ruta):
                    return ruta
    except OSError:
        pass
    return None


def _borrar_temporales(tmp_id, *rutas):
    """El audio descargado y los restos de una descarga cortada."""
    encontrados = {os.path.abspath(r) for r in rutas if r and os.path.isfile(r)}
    if tmp_id:
        carpeta = tempfile.gettempdir()
        try:
            for nombre in os.listdir(carpeta):
                ruta = os.path.join(carpeta, nombre)
                if nombre.startswith(f"yt_trans_{tmp_id}") and os.path.isfile(ruta):
                    encontrados.add(os.path.abspath(ruta))
        except OSError:
            pass
    for f in sorted(encontrados):
        try:
            os.remove(f)
            print(f"🗑 Temporal eliminado: {f}")
        except OSError:
            pass


def _clasificar_enlace(url):
    """(id de lista a usar o '', ¿es un mix?). Un mix de YouTube es infinito: se usa solo el video."""
    lista = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("list", [""])[0]
    es_mix = bool(lista.startswith("RD") or "start_radio=1" in url)
    return ("" if es_mix else lista), es_mix


class TrabajoEnlace:
    """
    Uno o varios enlaces de principio a fin; correr() va en un hilo. log(texto, color) escribe en el
    registro, estado(texto, color, fraccion) es lo de la barra y preguntar(titulo, texto) -> bool espera
    al usuario. url: un enlace o una lista de enlaces.
    """

    def __init__(self, url, op, log, estado, preguntar):
        self.urls = [url] if isinstance(url, str) else [u for u in url if u]
        self.url = self.urls[0] if self.urls else ""
        self.guardados = 0              # transcripciones que quedaron guardadas
        self.op = op
        self._log = log
        self._estado = estado
        self._preguntar = preguntar
        self.cancelado = False
        self.carpeta_salida = None
        self._proceso = None

    def cancelar(self):
        self.cancelado = True
        proceso = self._proceso
        if proceso:
            try:
                proceso.kill()
            except Exception:
                pass

    def _al_proceso(self, proceso):
        self._proceso = proceso

    def _debe_parar(self):
        return self.cancelado

    def _bajar_audio(self, url):
        """(ruta del audio, id temporal, info). Sin postprocesador: el mejor audio tal cual, nada de WAV pesado."""
        carpeta = tempfile.gettempdir()
        tmp_id = uuid.uuid4().hex[:10]
        opts = {"format": _yt_formato_audio(url), "quiet": True, "no_warnings": True, "noplaylist": True,
                "outtmpl": os.path.join(carpeta, f"yt_trans_{tmp_id}.%(ext)s"),
                "subprocess_creationflags": subprocess.CREATE_NO_WINDOW}
        opts.update(_yt_opts_robustos())        # Deno para los retos de YouTube
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = _yt_extraer_bajar(ydl, url, solo_audio=True)
        return _localizar_audio(info, carpeta, tmp_id), tmp_id, info

    def correr(self):
        try:
            if not disponible(yt_dlp):
                self._estado("yt-dlp no está disponible", ROJO, 0)
                self._log("❌ Instala o actualiza yt-dlp desde Descargas antes de usar esta función.", ROJO)
                return
            if not disponible(WhisperModel):
                self._estado("Whisper no está disponible", ROJO, 0)
                self._log("❌ faster-whisper no disponible. Verifica la instalación.", ROJO)
                return
            if len(self.urls) > 1:
                self._varios()
            else:
                self._principal(self.url)
        except Exception as e:
            self._error(e)

    def _varios(self):
        """Cada enlace de la lista, uno tras otro. Si uno falla se sigue con el siguiente."""
        total = len(self.urls)
        estado = self._estado
        sin_nada = []
        self._log(f"📋 {total} enlaces en la lista  |  {texto_modo(self.op.rapido)}")
        try:
            for i, url in enumerate(self.urls):
                if self.cancelado:
                    break
                self._log(f"\n━━━ Enlace {i + 1}/{total}: {url}")

                def _estado_item(t, c=None, f=None, i=i):
                    estado(f"({i + 1}/{total}) {t}", c, None if f is None else (i + max(0.0, min(1.0, f))) / total)
                self._estado = _estado_item
                antes = self.guardados
                try:
                    self._principal(url)
                except Exception as e:
                    self._error(e)
                if self.guardados == antes and not self.cancelado:
                    sin_nada.append(i + 1)
                if (i + 1) < total and not self.cancelado:
                    # Espera entre enlaces: menos probabilidad de bloqueos anti-bot
                    _esperar_entre_items(random.uniform(2, 5), self._debe_parar,
                                         on_tick=lambda seg: estado(f"Esperando {seg}s antes del enlace siguiente...", "#888888"))
        finally:
            self._estado = estado
        if self.cancelado:
            self._cancelado()
            return
        listos = total - len(sin_nada)
        self._log(f"\n✅ Lista terminada: {listos} de {total} enlaces con transcripción guardada.",
                  VERDE if not sin_nada else NARANJA)
        if sin_nada:
            self._log(f"⚠️  Sin transcripción: enlace{'s' if len(sin_nada) != 1 else ''} {', '.join(map(str, sin_nada))}.", NARANJA)
        if self.op.unir is not None and self.op.unir.ruta:
            self._log(f"💾 Todo quedó en: {self.op.unir.ruta}")
        estado(f"Terminado: {listos} de {total} enlaces", VERDE if not sin_nada else NARANJA, 1.0)

    def _transcribir(self, audio):
        """Whisper con lo elegido en pantalla (el modelo turbo no traduce: con él siempre se transcribe)."""
        op = self.op
        return transcribir_audio(whisper.modelo, audio, op.idioma, tarea_real(op.modelo, op.tarea), op.rapido,
                                 op.ajustes.vocabulario, medidas_de_corte(op.formato, op.ajustes) is not None)

    def _guardar(self, carpeta, titulo, resultado, duracion, respaldo, nombre=None):
        """
        Guarda una transcripción: suelta en su archivo o agregada al archivo único (con el título tal cual).
        nombre: el nombre de archivo, si no es el título. Devuelve la ruta.
        """
        if self.op.unir is not None:
            salida = self.op.unir.agregar_segmentos(self.op.carpeta, titulo,
                                                    preparar_segmentos(resultado, self.op.formato, self.op.ajustes), duracion)
            self.carpeta_salida = os.path.dirname(salida)
        else:
            seguro = "".join(c for c in (nombre or titulo)[:80] if c not in _PROHIBIDOS).strip(". ") or respaldo
            os.makedirs(carpeta, exist_ok=True)
            salida = _ruta_unica(os.path.join(carpeta, f"{seguro}{extension_de(self.op.formato)}"))
            guardar_segmentos(resultado, self.op.formato, salida, self.op.ajustes)
        self.guardados += 1
        return salida

    def _error(self, e):
        err = str(e)
        self._log(f"❌ Error: {err[:120]}", ROJO)
        self._estado(f"Error: {err[:50]}", ROJO, 0)
        print(f"[YT-Transcribe] Error: {e}")

    def _principal(self, url, titulo_forzado=None):
        """titulo_forzado: nombre de salida (Spotify llega aquí con el enlace de YouTube que encontró spotDL)."""
        tmp_audio = tmp_id = audio = None
        try:
            # Deno: yt-dlp lo necesita para los retos de YouTube. Si falta se baja UNA vez.
            if titulo_forzado is None:
                try:
                    asegurar_deno_disponible(status_cb=lambda m: (self._estado(m, "#aaaaff"), self._log(f"🦕 {m}")))
                except Exception as e:
                    print(f"[YT-Texto] asegurar_deno_disponible no crítico: {e}")
                # yt-dlp no puede con Spotify (DRM): spotDL busca cada canción en YouTube
                if es_url_spotify(url):
                    self._spotify(url)
                    return

            self._estado("Analizando URL...", "#4dd0e1", 0.02)
            self._log("📡 Analizando URL...")
            lista, es_mix = _clasificar_enlace(url)
            if lista and self._intentar_lista(url, lista):
                return
            if es_mix:
                self._log("🎲 Mix detectado — se transcribirá solo este video.")

            self._estado("Descargando audio...", "#4dd0e1", 0.05)
            self._log("📡 Conectando con la URL...")
            tmp_audio, tmp_id, info = self._bajar_audio(url)
            titulo = (titulo_forzado or (info or {}).get("title") or "Sin título")[:60]
            self._log(f"✅ Descargado: {titulo}")
            self._estado("Preparando audio para Whisper...", "#3498db", 0.30)
            if not tmp_audio:
                raise FileNotFoundError("No se encontró el audio descargado.")

            ext = os.path.splitext(tmp_audio)[1].lstrip(".").upper() or "?"
            audio = decodificar(tmp_audio, None, self._debe_parar, self._al_proceso)
            if audio is not None:
                self._log(f"⚡ Audio {ext} leído a memoria ({audio.shape[0] / WHISPER_SR:.0f} s) — sin WAV intermedio.")
            if self.cancelado or audio is None:
                self._cancelado()
                return

            tamano, disp, ya = whisper.asegurar(self.op.modelo, self.op.usar_gpu, self._estado, (0.35, 0.54), self._debe_parar)
            self._log(f"⚡ Modelo '{tamano}' ya en memoria." if ya else f"✅ Modelo '{tamano}' listo en {disp}.")

            self._estado("Transcribiendo...", "#2cc985", 0.55)
            self._log("🎙️  Iniciando Whisper...")
            self._log(texto_modo(self.op.rapido))
            total = (audio.shape[0] / WHISPER_SR) or 1
            segmentos, info_w = self._transcribir(audio)
            resultado = []
            for seg in segmentos:
                if self.cancelado:
                    self._cancelado()
                    return
                resultado.append(seg)
                self._estado(f"Transcribiendo... {int((seg.end / total) * 100)}%", "#2cc985",
                             0.55 + min(seg.end / total, 1.0) * 0.35)
            self._log(f"✅ Idioma detectado: {info_w.language.upper() if info_w else '??'}  |  Segmentos: {len(resultado)}")

            self._estado("Guardando resultado...", "#9b59b6", 0.93)
            self.carpeta_salida = self.op.carpeta
            # Como antes: los caracteres prohibidos en Windows pasan a "_"
            seguro = re.sub(r'[<>:"/\\|?*]', "_", titulo)
            salida = self._guardar(self.op.carpeta, titulo, resultado, total, "transcripcion", nombre=seguro)
            self._log(f"💾 Agregado a: {salida}" if self.op.unir is not None else f"💾 Guardado en: {salida}")
            self._estado("¡Transcripción completada!", VERDE, 1.0)
        except InterruptedError:
            self._cancelado()
        finally:
            audio = None
            _borrar_temporales(tmp_id, tmp_audio)

    def _cancelado(self):
        self._estado(CANCELADO, ROJO, 0)
        self._log("🚫 Cancelado por el usuario.", NARANJA)

    def _intentar_lista(self, url, lista):
        """True si era una lista y ya se atendió. Si no se puede leer, se sigue con el video suelto."""
        opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "socket_timeout": 15,
                "subprocess_creationflags": subprocess.CREATE_NO_WINDOW}
        opts.update(_yt_opts_robustos())
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/playlist?list={lista}", download=False)
            entradas = [e for e in info.get("entries", []) if e]
            titulo = info.get("title", "Playlist")
        except Exception as e:
            print(f"[Trans] Error extrayendo playlist: {e}")
            return False
        self._lista(entradas, titulo)
        return True

    def _spotify(self, url):
        """Una canción = transcripción suelta; álbum o playlist = igual que una lista de YouTube."""
        self._estado("Preparando spotDL...", "#4dd0e1", 0.02)
        self._log("🎵 Enlace de Spotify: spotDL busca cada canción en YouTube...")
        if not asegurar_spotdl_disponible(status_cb=lambda m: self._log(f"   {m}")):
            self._estado("spotDL no disponible", ROJO, 0)
            self._log("❌ spotDL no está disponible en esta instalación.", ROJO)
            return
        self._estado("Buscando las canciones en YouTube...", "#4dd0e1", 0.04)
        args = ["--audio", "youtube", "--max-retries", "1", "--simple-tui", "--log-level", "INFO"]
        carpeta_tmp = tempfile.mkdtemp(prefix="sp_trans_")
        try:
            canciones = _spotdl_listar(url, args, debe_parar=self._debe_parar, carpeta_tmp=carpeta_tmp,
                                       extra=["--preload"], on_proceso=self._al_proceso)
        except _YtDetenido:
            self._cancelado()
            return
        finally:
            shutil.rmtree(carpeta_tmp, ignore_errors=True)

        def _nombre(c):
            artista = c.get("artist") or (c.get("artists") or [""])[0] or ""
            return f"{artista} - {c.get('name') or c.get('title') or 'Canción'}".strip(" -")

        if not canciones:
            self._estado("No se pudo leer el enlace de Spotify", ROJO, 0)
            self._log("❌ spotDL no pudo leer el enlace (¿es de una canción, álbum o playlist? ¿hay conexión?).", ROJO)
            return
        entradas = [{"url": c["download_url"], "title": _nombre(c)} for c in canciones if c.get("download_url")]
        if not entradas:
            self._estado("No se encontró en YouTube", ROJO, 0)
            self._log("❌ spotDL no encontró esas canciones en YouTube.", ROJO)
            return
        sin_coincidencia = len(canciones) - len(entradas)
        if sin_coincidencia:
            self._log(f"⚠️  {sin_coincidencia} canción(es) sin coincidencia en YouTube: se omiten.")
        if len(entradas) == 1:
            self._log(f"🎵 {entradas[0]['title']}  →  {entradas[0]['url']}")
            self._principal(entradas[0]["url"], titulo_forzado=entradas[0]["title"])
            return
        tipo = "Álbum" if "/album/" in url.lower() else "Playlist"
        nombre = canciones[0].get("list_name") or canciones[0].get("album_name") or "Spotify"
        self._lista(entradas, f"{tipo} - {nombre}")

    def _lista(self, entradas, titulo):
        """Cada video de una lista, con el modelo cargado una sola vez."""
        total = len(entradas)
        if not self._preguntar("Playlist detectada",
                               f"Se detectó una playlist de {total} video(s):\n\n\"{titulo[:80]}\"\n\n"
                               "Se transcribirá cada video con el modelo seleccionado.\n¿Deseas continuar?"):
            self._estado("Cancelado por usuario.", NARANJA, 0)
            self._log("🚫 Transcripción de playlist cancelada.")
            return
        seguro = "".join(c for c in titulo[:80] if c not in _PROHIBIDOS).strip(". ") or "Playlist_Trans"
        # Con "un solo archivo" no hace falta la subcarpeta de la lista: todo va al archivo único
        carpeta = self.op.carpeta if self.op.unir is not None else os.path.join(self.op.carpeta, seguro)
        os.makedirs(carpeta, exist_ok=True)
        self.carpeta_salida = carpeta

        tamano, disp, ya = whisper.asegurar(self.op.modelo, self.op.usar_gpu, self._estado, (0.05, 0.18), self._debe_parar)
        self._log(f"⚡ Modelo '{tamano}' ya en memoria." if ya else f"✅ Modelo '{tamano}' listo en {disp}.")

        hechos = 0
        self._log(f"\n📋 Iniciando transcripción de playlist: {seguro}")
        self._log(f"   {texto_modo(self.op.rapido)}")
        self._log(f"   Total: {total} videos  |  Destino: {carpeta}\n")
        for i, entrada in enumerate(entradas):
            if self.cancelado:
                self._estado(f"Detenido en {hechos}/{total}", NARANJA, 0)
                self._log(f"🚫 Cancelado por usuario en item {i}.")
                break
            url = entrada.get("webpage_url") or entrada.get("url") or (
                f"https://www.youtube.com/watch?v={entrada['id']}" if entrada.get("id") else None)
            if not url:
                self._log(f"⚠️  Item {i + 1}: sin URL, omitiendo.")
                continue
            nombre = entrada.get("title") or f"Video_{i + 1}"
            corto = nombre[:50] + "..." if len(nombre) > 50 else nombre
            self._estado(f"({i + 1}/{total}) {corto}", None, i / total * 0.9 + 0.1)
            self._log(f"─── [{i + 1}/{total}] {corto}")
            if self._un_item(url, nombre, i + 1, carpeta):
                hechos += 1
            self._estado(f"({i + 1}/{total}) {corto}", None, (i + 1) / total)

            if hechos > 0 and hechos % COMPLETAR_CADA == 0 and (i + 1) < total:
                if not self._preguntar("Continuar transcripción",
                                       f"Van {hechos} transcripciones completadas.\nQuedan {total - (i + 1)} video(s).\n\n"
                                       "¿Deseas continuar?"):
                    self._estado(f"Detenido ({hechos}/{total})", NARANJA, 0)
                    self._log(f"⏹ Detenido por usuario tras {hechos} transcripciones.")
                    return

            # Espera entre elementos: menos probabilidad de bloqueos anti-bot
            if (i + 1) < total:
                _esperar_entre_items(random.uniform(2, 5), self._debe_parar,
                                     on_tick=lambda s: self._estado(f"Esperando {s}s antes del siguiente...", "#888888"))

        if not self.cancelado:
            self._estado(f"Playlist terminada: {hechos}/{total} transcritos", VERDE, 1.0)
            self._log(f"\n✅ Playlist completada: {hechos}/{total} archivos")
            self._log(f"   Guardados en: {carpeta}")

    def _un_item(self, url, titulo, indice, carpeta):
        """Un video de la lista con el modelo ya cargado. True si quedó guardado."""
        tmp_audio = tmp_id = audio = None
        try:
            tmp_audio, tmp_id, _info = self._bajar_audio(url)
            if not tmp_audio:
                self._log(f"   ⚠️  Audio no encontrado para item {indice}, omitiendo.")
                return False
            try:
                audio = decodificar(tmp_audio, None, self._debe_parar, self._al_proceso)
            except RuntimeError as e:
                self._log(f"   ⚠️  Item {indice}: {str(e)[:70]}, omitiendo.")
                return False
            if self.cancelado or audio is None:
                return False
            segmentos, info = self._transcribir(audio)
            resultado = []
            for seg in segmentos:
                if self.cancelado:
                    return False
                resultado.append(seg)
            self._log(f"   ✅ {len(resultado)} segmentos  |  Idioma: {info.language.upper() if info else '??'}")
            salida = self._guardar(carpeta, titulo, resultado, audio.shape[0] / WHISPER_SR, f"item_{indice}")
            self._log(f"   💾 Agregado a: {os.path.basename(salida)}" if self.op.unir is not None
                      else f"   💾 Guardado: {os.path.basename(salida)}")
            return True
        except Exception as e:
            self._log(f"   ❌ Error item {indice}: {str(e)[:80]}")
            print(f"[Trans-Item {indice}] Error: {e}")
            return False
        finally:
            audio = None
            _borrar_temporales(tmp_id, tmp_audio)
