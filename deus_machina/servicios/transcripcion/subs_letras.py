# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""
Subtítulos de un video (sin bajar el audio ni usar IA) y letras de canciones: de YouTube,
YouTube Music, Spotify y otras plataformas, de un video suelto o de una lista completa.
"""
import copy
import os
import random
import re
import shutil
import tempfile
import time
import urllib.parse
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.carga import disponible, yt_dlp
from deus_machina.servicios.descargas.cola import _esperar_entre_items
from deus_machina.servicios.descargas.letras import _buscar_letra, _cancion_desde_info, _letra_texto_final
from deus_machina.servicios.descargas.spotify import _spotdl_listar, asegurar_spotdl_disponible, es_url_spotify
from deus_machina.servicios.descargas.subtitulos import (_SUBS_EXTS, _subs_colores, _subs_escribir, _subs_idioma_base,
                                                         _subs_leer, _subs_opciones_de)
from deus_machina.servicios.descargas.ytdlp import _yt_opts_robustos

CARPETA_DEFECTO = os.path.join(os.path.expanduser("~"), "Downloads", "Subtitulos_y_Letras")
TANDA = 25                  # listas largas: se procesan de a 25 y en cada tanda se pregunta si se sigue
VIGENCIA_ANALISIS_S = 1200
CIAN, NARANJA, ROJO, VERDE, AMARILLO, GRIS = "#4dd0e1", "#f39c12", "#e74c3c", "#2ecc71", "#f1c40f", "#888888"


def nombre_archivo(texto, defecto="subtitulos"):
    limpio = "".join(c for c in str(texto or "") if c not in '<>:"/\\|?*' and ord(c) >= 32)
    return limpio.strip(" .")[:90] or defecto


def texto_error(e):
    texto = (str(e).strip().splitlines() or [type(e).__name__])[0]
    texto = re.sub(r"^(ERROR:\s*)+", "", texto).strip() or type(e).__name__
    if "429" in texto:
        texto = "YouTube está limitando las descargas (HTTP 429). Espera unos minutos e intenta de nuevo."
    return texto


def lista_de_url(url):
    """(id de la lista, id del video o None) si es un enlace de YouTube con lista (no un mix)."""
    try:
        partes = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return None, None
    host = (partes.netloc or "").lower()
    if "youtube.com" not in host and "youtu.be" not in host:
        return None, None
    q = urllib.parse.parse_qs(partes.query)
    lista = (q.get("list") or [""])[0]
    if not lista or lista.startswith("RD") or "start_radio=1" in str(url):
        return None, None
    video = (q.get("v") or [""])[0] or (partes.path.strip("/") if "youtu.be" in host else "")
    return lista, (video or None)


def equivalentes_lista(eleccion, opciones):
    """Los idiomas elegidos en el primer video, aplicados a otro: el mismo o su variante (es / es-419)."""
    def _base(lang):
        return _subs_idioma_base(lang) or str(lang).lower().split("-")[0]
    salida = []
    for lang, dic in eleccion:
        igual = next((o for o in opciones if o[1] == lang and o[2] == dic and o not in salida), None)
        igual = igual or next((o for o in opciones if o[2] == dic and o not in salida and _base(o[1]) == _base(lang)), None)
        if igual:
            salida.append(igual)
    return salida


def marcados_de_entrada(opciones, previos):
    """Los idiomas de la última vez; si no, español, inglés o el primero."""
    marcar = {lang for _, lang, _, _ in opciones if lang in previos}
    if marcar:
        return marcar
    for base in ("es", "en"):
        lang = next((l for _, l, _, auto in opciones if not auto and _subs_idioma_base(l) == base), None)
        if lang:
            return {lang}
    return {opciones[0][1]}


def filas_de_idiomas(opciones, previos):
    """Filas para la ventana de idiomas: un título por grupo y cada opción con su marca inicial."""
    marcar = marcados_de_entrada(opciones, previos)
    filas, grupo = [], None
    for op in opciones:
        etiqueta, lang, dic, auto = op
        titulo = ("Automáticos (idioma original del video)" if dic == "automatic_captions"
                  else "Automáticos de TikTok" if auto else "Subidos por el autor")
        if titulo != grupo:
            grupo = titulo
            filas.append((grupo, None, None))
        filas.append((etiqueta.split(" · ")[0], op, lang in marcar))
    return filas


def analizar_video(url, sin_listas=False):
    """Un solo video (con noplaylist). sin_listas=True: nunca devuelve una lista."""
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True, "socket_timeout": 20}
    opts.update(_yt_opts_robustos())
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False, process=False)
        if info and info.get("_type") in ("url", "url_transparent"):
            info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("No se pudo leer el enlace.")
    if info.get("_type") == "playlist":
        a = None if sin_listas else analizar_lista(url)
        if not a:
            raise RuntimeError("Es una lista de reproducción vacía o que no se pudo leer.")
        return a
    cancion = _cancion_desde_info(info)
    return {"url": url, "spotify": False, "info": info, "opciones": _subs_opciones_de(info),
            "canciones": [cancion], "titulo": info.get("title") or cancion.get("titulo") or ""}


def analizar_lista(url):
    """Los elementos de una lista (lectura rápida: un pedido, sin analizar cada video)."""
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": "in_playlist", "socket_timeout": 20}
    opts.update(_yt_opts_robustos())
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    entradas = []
    for e in (info or {}).get("entries") or []:
        if not isinstance(e, dict) or e.get("_type") == "playlist":
            continue
        titulo = str(e.get("title") or "")
        if titulo in ("[Private video]", "[Deleted video]"):
            continue                        # videos privados o borrados de la lista
        enlace = e.get("url") or e.get("webpage_url")
        if not enlace and e.get("id") and "youtube" in str(e.get("ie_key") or "").lower():
            enlace = f"https://www.youtube.com/watch?v={e['id']}"
        if enlace:
            entradas.append({"url": enlace, "titulo": titulo or enlace, "plana": e})
    if not entradas:
        return None
    titulo = str(info.get("title") or "Lista")
    # Álbum de YouTube Music: la lista se llama "Album - <nombre>" (ayuda a hallar la letra exacta)
    album = titulo.split(" - ", 1)[1].strip() if titulo.lower().startswith(("album - ", "álbum - ")) else None
    canciones = []
    for x in entradas:
        e = dict(x["plana"])
        e.setdefault("extractor_key", e.get("ie_key") or info.get("extractor_key"))
        c = _cancion_desde_info(e)
        if album and not c.get("album"):
            c["album"] = album
        c["lista"] = album or titulo
        canciones.append(c)
    return {"url": url, "spotify": False, "playlist": True, "info": None, "opciones": [],
            "entradas": entradas, "canciones": canciones, "titulo": album or titulo}


def _analizar_spotify(url, log):
    if not asegurar_spotdl_disponible(status_cb=lambda m: log(f"   · {m}")):
        raise RuntimeError("spotDL no está disponible en esta instalación.")
    carpeta_tmp = tempfile.mkdtemp(prefix="letras_sp_")
    try:
        canciones = _spotdl_listar(url, ["--simple-tui", "--log-level", "INFO"], carpeta_tmp=carpeta_tmp)
    finally:
        shutil.rmtree(carpeta_tmp, ignore_errors=True)
    if not canciones:
        raise RuntimeError("No se pudo leer el enlace de Spotify (¿es de una canción, álbum o playlist? ¿hay conexión?).")
    lista = [{"titulo": c.get("name") or "", "artista": ((c.get("artists") or [c.get("artist") or ""])[0] or ""),
              "album": c.get("album_name"), "duracion": c.get("duration"), "video_id": None,
              "lista": c.get("list_name") or c.get("album_name")} for c in canciones]
    return {"url": url, "spotify": True, "info": None, "opciones": [], "canciones": lista,
            "titulo": (lista[0].get("lista") or lista[0]["titulo"]) if len(lista) > 1 else lista[0]["titulo"],
            "playlist": len(lista) > 1}


def analizar(url, log=print):
    """
    Qué subtítulos tiene el enlace y qué canción es. Si es una lista (playlist o álbum de
    YouTube / YouTube Music, de otro sitio o de Spotify), sus elementos.
    """
    if es_url_spotify(url):
        return _analizar_spotify(url, log)
    # YouTube con ?list= (sin ser un mix): la lista, como en Descargas
    lista_id, video_id = lista_de_url(url)
    if lista_id:
        host = (urllib.parse.urlparse(url).netloc or "").lower()
        host = "www.youtube.com" if (not host or "youtu.be" in host) else host
        try:
            a = analizar_lista(f"https://{host}/playlist?list={lista_id}")
        except Exception as e:
            if not video_id:
                raise
            a = None
            log(f"   ⚠️ No se pudo leer la lista ({texto_error(e)[:80]}): se usa solo el video.")
        if a:
            a["url"] = url
            a["video_suelto"] = url if video_id else None
            return a
    return analizar_video(url)


def bajar_un_subtitulo(a, p, lang, dic, auto):
    """Baja UN idioma de subtítulos y lo guarda en el formato elegido. Devuelve (ruta, líneas)."""
    carpeta_tmp = tempfile.mkdtemp(prefix="subs_")
    try:
        opts = {"skip_download": True, "quiet": True, "no_warnings": True, "noplaylist": True,
                "ignore_no_formats_error": True, "format": "bv*+ba/b/bv/ba/best",
                "writesubtitles": dic == "subtitles", "writeautomaticsub": dic == "automatic_captions",
                "subtitleslangs": [re.escape(lang)], "subtitlesformat": "srv1/vtt/srt/ttml/best",
                "outtmpl": os.path.join(carpeta_tmp, "sub.%(ext)s"), "socket_timeout": 20}
        opts.update(_yt_opts_robustos())
        with yt_dlp.YoutubeDL(opts) as ydl:
            if a.get("info") is not None:
                ydl.process_ie_result(copy.deepcopy(a["info"]), download=True)
            else:
                ydl.download([a["url"]])
        archivos = sorted(os.path.join(carpeta_tmp, f) for f in os.listdir(carpeta_tmp)
                          if f.startswith("sub.") and os.path.splitext(f)[1].lower() in _SUBS_EXTS)
        if not archivos:
            raise RuntimeError("El sitio no entregó el archivo de subtítulos (prueba de nuevo en un rato).")
        cues = _subs_leer(archivos[0])
        if not cues:
            raise RuntimeError("El archivo de subtítulos vino vacío.")
        cues = _subs_colores(cues, p.colores, continuo=p.formato == ".txt")
        os.makedirs(p.destino, exist_ok=True)
        nombre = f"{nombre_archivo(a['titulo'])} [{lang.replace('-orig', '')}]"
        ruta = _ruta_unica(os.path.join(p.destino, nombre + p.formato))
        return ruta, _subs_escribir(cues, p.formato, ruta, automaticos=auto)
    finally:
        shutil.rmtree(carpeta_tmp, ignore_errors=True)


@dataclass
class OpcionesSubs:
    url: str = ""
    modo: str = "subs"                  # "subs" | "letra"
    formato: str = ".srt"
    colores: str = "texto"              # "texto" | "persona" | "original"
    con_tiempos: bool = False           # letra en .lrc
    destino: str = CARPETA_DEFECTO


@dataclass
class Memoria:
    """Lo que sobrevive entre un trabajo y otro de la misma pestaña."""
    analisis: dict = None
    idiomas: set = field(default_factory=set)


class TrabajoSubs:
    """
    correr() va en un hilo. log(texto, color) escribe en el registro y estado(texto, color) es lo de la
    barra. preguntar(titulo, texto) -> bool y preguntar_lista(titulo, texto) -> True (toda la lista),
    False (solo el video) o None esperan al usuario. elegir_idiomas(titulo, nota, filas) -> opciones
    marcadas, [] si cancela o "letra".
    """

    def __init__(self, p, memoria, log, estado, preguntar, preguntar_lista, elegir_idiomas):
        self.p = p
        self.memoria = memoria
        self._log = log
        self._estado = estado
        self._preguntar = preguntar
        self._preguntar_lista = preguntar_lista
        self._elegir = elegir_idiomas
        self.detener = False
        self.carpeta_salida = None

    def pedir_detener(self):
        self.detener = True
        self._estado("Deteniendo después del archivo actual…", NARANJA)

    def correr(self):
        p = self.p
        try:
            if not disponible(yt_dlp) and not es_url_spotify(p.url):
                self._estado("yt-dlp no está disponible: actualízalo desde Descargas.", NARANJA)
                return
            a = self.memoria.analisis
            if not a or a.get("url") != p.url or time.time() - a.get("t", 0) > VIGENCIA_ANALISIS_S:
                self._estado("Analizando enlace...", CIAN)
                self._log(f"📡 {p.url}")
                a = analizar(p.url, self._log)
                a["t"] = time.time()
                self.memoria.analisis = a
            else:
                self._log(f"📡 {p.url}")
            modo = p.modo
            if a["spotify"] and modo == "subs":
                self._log("⚠️ Spotify no tiene subtítulos: se descarga la letra.")
                modo = "letra"
            if a.get("playlist"):
                a = self._confirmar_lista(a, modo)
                if a is None:
                    self._log("⏹ Cancelado: no se descargó la lista.")
                    self._estado("Cancelado", NARANJA)
                    return
            if modo == "subs" and a.get("playlist"):
                if self._subtitulos_lista(a) != "letra":
                    return
                self._log("🎵 Se busca la letra de las canciones de la lista en su lugar.")
                modo = "letra"
            elif modo == "subs":
                self._resumen_video(a)
                if not a["opciones"]:
                    self._estado("Sin subtítulos. Si es una canción, usa «Letra de canción».", NARANJA)
                    return
                self._estado("Elige los idiomas en la ventana…", CIAN)
                elegidos = self._elegir_idiomas(a)
                if elegidos == "letra":
                    self._log("🎵 Se busca la letra de la canción en su lugar.")
                    modo = "letra"
                elif not elegidos:
                    self._log("⏹ Cancelado: no se eligió ningún idioma.")
                    self._estado("Cancelado", NARANJA)
                    return
                else:
                    self._subtitulos(a, elegidos)
            if modo == "letra":
                self._letras(a)
        except Exception as e:
            import traceback
            traceback.print_exc()
            texto = texto_error(e)
            self._log(f"❌ {texto}")
            self._estado(texto[:95], ROJO)

    def _elegir_idiomas(self, a):
        elegidos = self._elegir(a.get("titulo") or "", a.get("nota"), filas_de_idiomas(a["opciones"], self.memoria.idiomas))
        if elegidos == "letra":
            return "letra"
        if elegidos:
            self.memoria.idiomas = {op[1] for op in elegidos}
        return elegidos or []

    def _confirmar_lista(self, a, modo):
        """Avisa que es una lista. Si el enlace era de un video DENTRO de una lista, se puede elegir solo ese."""
        n = len(a.get("entradas") or a.get("canciones") or [])
        que = "canciones" if (modo == "letra" or a.get("spotify")) else "videos"
        texto = f"Se detectó una lista de {n} {que}:\n\n\"{str(a.get('titulo') or '')[:80]}\""
        if n > TANDA:
            texto += f"\n\nSon más de {TANDA}: se procesan de {TANDA} en {TANDA} y al terminar cada tanda te pregunto si sigues."
        self._estado("¿Descargar la lista? Responde en la ventana…", CIAN)
        if a.get("video_suelto"):
            r = self._preguntar_lista("Lista detectada", texto + "\n\n¿Descargar toda la lista o solo este video?")
            if r is None:
                return None
            if r is False:
                self._log("   · Solo este video (sin el resto de la lista).")
                return analizar_video(a["video_suelto"], sin_listas=True)
        elif not self._preguntar("Lista detectada", texto + "\n\n¿Deseas continuar?"):
            return None
        self._log(f"📋 Lista: {a.get('titulo')} ({n} {que})")
        return a

    def _seguir_tanda(self, hechos, total, que):
        """Listas de más de 25: al completar cada tanda de 25 pregunta si se sigue."""
        if total <= TANDA or hechos <= 0 or hechos % TANDA:
            return True
        falta = total - hechos
        self._estado(f"Van {hechos} de {total}: ¿seguir? Responde en la ventana…", CIAN)
        return bool(self._preguntar("Continuar lista",
                                    f"Van {hechos} de {total} {que}.\n\n¿Seguir con los siguientes {min(TANDA, falta)}?"
                                    f"\n(Quedan {falta}.)"))

    def _pausa_lista(self, minimo, maximo):
        """Pausa entre elementos de una lista (sin saturar al sitio: evita bloqueos y el HTTP 429)."""
        _esperar_entre_items(random.uniform(minimo, maximo), lambda: self.detener,
                             on_tick=lambda s: self._estado(f"Esperando {s}s antes del siguiente…", GRIS))

    def _fin(self, msg, color, todo_bien):
        self._log(msg, color)
        self._estado(msg.replace("🏁 ", ""), color or (VERDE if todo_bien else AMARILLO))

    def _subtitulos_lista(self, a):
        """
        Subtítulos de cada video de una lista. Los idiomas se eligen en el primer video que tenga y
        se usan en todos. Pausa de 2 a 5 s entre videos y, con más de 25, se pregunta en cada tanda.
        Devuelve "letra" si en la ventana se pidió bajar las letras en su lugar.
        """
        entradas = a["entradas"]
        total = len(entradas)
        destino = os.path.join(self.p.destino, nombre_archivo(f"Subtítulos - {a['titulo']}"))
        p2 = OpcionesSubs(**{**self.p.__dict__, "destino": destino})
        eleccion = None
        videos_ok = archivos = sin_subs = errores = 0
        detenido = False
        for i, e in enumerate(entradas, start=1):
            if self.detener or not self._seguir_tanda(i - 1, total, "videos"):
                detenido = True
                break
            if i > 1:
                self._pausa_lista(2, 5)
                if self.detener:
                    detenido = True
                    break
            self._estado(f"({i}/{total}) {e['titulo'][:70]}", CIAN)
            self._log(f"🎬 [{i}/{total}] {e['titulo']}")
            try:
                v = analizar_video(e["url"], sin_listas=True)
            except Exception as ex:
                errores += 1
                self._log(f"   ❌ {texto_error(ex)}")
                continue
            if not v["opciones"]:
                sin_subs += 1
                self._log("   ⚠️ Este video no tiene subtítulos.")
                continue
            if eleccion is None:
                v["nota"] = (f"Video {i} de {total} de la lista. Lo que marques se usa en todos los "
                             f"videos (el mismo idioma o su variante).")
                self._estado("Elige los idiomas en la ventana…", CIAN)
                elegidos = self._elegir_idiomas(v)
                if elegidos == "letra":
                    return "letra"
                if not elegidos:
                    self._log("⏹ Cancelado: no se eligió ningún idioma.")
                    self._estado("Cancelado", NARANJA)
                    return None
                eleccion = [(lang, dic) for _, lang, dic, _ in elegidos]
                self._log("   · Para toda la lista: " + ", ".join(et.split(" · ")[0] for et, *_ in elegidos))
            else:
                elegidos = equivalentes_lista(eleccion, v["opciones"])
                if not elegidos:
                    sin_subs += 1
                    self._log("   ⚠️ No tiene subtítulos en esos idiomas.")
                    continue
            hechos = 0
            for j, (etiqueta, lang, dic, auto) in enumerate(elegidos):
                if self.detener:
                    break
                try:
                    ruta, n = bajar_un_subtitulo(v, p2, lang, dic, auto)
                except Exception as ex:
                    self._log(f"   ❌ {etiqueta.split(' · ')[0]}: {texto_error(ex)}")
                    continue
                hechos += 1
                self._log(f"   ✅ {os.path.basename(ruta)}  ({n} líneas)")
                if j + 1 < len(elegidos):
                    time.sleep(0.4)
            archivos += hechos
            if hechos:
                videos_ok += 1
            else:
                errores += 1
        self.carpeta_salida = destino
        partes = [f"{videos_ok}/{total} videos con subtítulos ({archivos} archivo{'s' if archivos != 1 else ''})"]
        if sin_subs:
            partes.append(f"{sin_subs} sin subtítulos")
        if errores:
            partes.append(f"{errores} con error")
        if detenido:
            msg, color = "⏹ Detenido: " + " · ".join(partes) + ".", NARANJA
        elif videos_ok == total:
            msg, color = "🏁 Terminado: " + " · ".join(partes) + ".", None
        elif videos_ok:
            msg, color = "🏁 Terminado: " + " · ".join(partes) + ".", AMARILLO
        else:
            msg, color = "🏁 Terminado: no se guardó ningún subtítulo (" + " · ".join(partes[1:] or ["0"]) + ").", ROJO
        self._fin(msg, color, videos_ok == total)
        return None

    def _resumen_video(self, a):
        """Qué subtítulos tiene el video; los idiomas se eligen en la ventana."""
        self._log(f"🎬 {a['titulo']}")
        opciones = a["opciones"]
        if not opciones:
            self._log("   ⚠️ Este video no tiene subtítulos (ni automáticos).")
            c = (a.get("canciones") or [{}])[0]
            if c.get("titulo"):
                self._log(f"   · Si es una canción ({c.get('artista') or '?'} — {c['titulo']}), usa «Letra de canción».")
            return
        subidos = sum(1 for *_, auto in opciones if not auto)
        automaticos = len(opciones) - subidos
        partes = []
        if subidos:
            partes.append(f"{subidos} subido{'s' if subidos != 1 else ''} por el autor")
        if automaticos:
            partes.append(f"{automaticos} automático{'s' if automaticos != 1 else ''}")
        self._log("   · Subtítulos: " + ", ".join(partes))

    def _subtitulos(self, a, elegidos):
        total, guardados, detenido = len(elegidos), 0, False
        for i, (etiqueta, lang, dic, auto) in enumerate(elegidos, start=1):
            if self.detener:
                detenido = True
                break
            self._estado(f"({i}/{total}) Subtítulos: {etiqueta[:70]}", CIAN)
            self._log(f"💬 [{i}/{total}] {etiqueta}")
            try:
                ruta, n = bajar_un_subtitulo(a, self.p, lang, dic, auto)
            except Exception as e:
                self._log(f"   ❌ {texto_error(e)}")
                continue
            guardados += 1
            self._log(f"   ✅ {os.path.basename(ruta)}  ({n} líneas)")
            if i < total:
                time.sleep(0.4)             # sin apurar a YouTube (evita el HTTP 429)
        self.carpeta_salida = self.p.destino
        s = "s" if total != 1 else ""
        if detenido:
            msg, color = f"⏹ Detenido por el usuario: {guardados}/{total} subtítulo{s} guardado{s}.", NARANJA
        elif guardados == total:
            msg, color = f"🏁 Terminado: {guardados}/{total} subtítulo{s} guardado{s} con éxito.", None
        elif guardados:
            msg, color = f"🏁 Terminado: {guardados}/{total} subtítulos guardados ({total - guardados} con error).", AMARILLO
        else:
            msg, color = f"🏁 Terminado: no se pudo guardar ningún subtítulo (0/{total}).", ROJO
        self._fin(msg, color, guardados == total)

    def _letras(self, a):
        canciones = [c for c in a["canciones"] if c.get("titulo")]
        if not canciones:
            raise RuntimeError("No se pudo saber qué canción es (falta el título).")
        total = len(canciones)
        if a["spotify"] or total > 1:
            origen = "Spotify" if a["spotify"] else "Lista"
            self._log(f"🎵 {origen}: {total} canci{'ones' if total != 1 else 'ón'}")
            for c in canciones[:10]:
                dur = f" ({int(c['duracion']) // 60}:{int(c['duracion']) % 60:02})" if c.get("duracion") else ""
                self._log(f"   · {c['artista']} — {c['titulo']}{dur}")
            if total > 10:
                self._log(f"   · … y {total - 10} más")
        elif a.get("titulo"):
            self._log(f"🎬 {a['titulo']}")
        destino = self.p.destino
        if total > 1:
            lista = canciones[0].get("lista") or "Spotify"
            destino = os.path.join(destino, nombre_archivo(f"Letras - {lista}"))
        os.makedirs(destino, exist_ok=True)
        guardadas, sin_tiempos, detenido = 0, 0, False
        for i, c in enumerate(canciones, start=1):
            if self.detener or not self._seguir_tanda(i - 1, total, "canciones"):
                detenido = True
                break
            if i > 1:
                self._pausa_lista(1, 2.5)      # sin saturar a los proveedores de letras
                if self.detener:
                    detenido = True
                    break
            nombre = f"{c['artista']} - {c['titulo']}" if c.get("artista") else c["titulo"]
            self._estado(f"({i}/{total}) Buscando letra: {nombre[:60]}", CIAN)
            self._log(f"🎵 [{i}/{total}] {nombre}")
            r = _buscar_letra(c, self.p.con_tiempos, log=self._log)
            if not r:
                self._log("   ⚠️ No se encontró la letra en ninguna fuente.")
                continue
            texto, ext, con_tiempos = _letra_texto_final(r, c, self.p.con_tiempos)
            ruta = _ruta_unica(os.path.join(destino, nombre_archivo(nombre, "letra") + ext))
            with open(ruta, "w", encoding="utf-8") as fh:
                fh.write(texto)
            guardadas += 1
            nota = ""
            if self.p.con_tiempos and not con_tiempos:
                sin_tiempos += 1
                nota = " — no hay versión con tiempos: se guardó solo la letra"
            self._log(f"   ✅ {os.path.basename(ruta)}  (fuente: {r.get('fuente')}){nota}")
        self.carpeta_salida = destino
        s = "s" if total != 1 else ""
        if detenido:
            msg, color = f"⏹ Detenido: {guardadas}/{total} letra{s} guardada{'s' if guardadas != 1 else ''}.", NARANJA
        elif guardadas == total:
            msg, color = f"🏁 Terminado: {guardadas}/{total} letra{s} guardada{s} con éxito.", None
        elif guardadas:
            msg, color = f"🏁 Terminado: {guardadas}/{total} letras guardadas ({total - guardadas} sin letra).", AMARILLO
        else:
            msg, color = f"🏁 Terminado: no se encontró la letra (0/{total}).", NARANJA
        if sin_tiempos and guardadas:
            msg += f" {sin_tiempos} sin versión con tiempos (solo la letra)."
        self._fin(msg, color, guardadas == total)
