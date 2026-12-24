# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Configuración de descargas: vive en config.json y se aplica a lo que se agregue desde ahora."""
from dataclasses import dataclass

from deus_machina.nucleo import config
from deus_machina.servicios.descargas.avanzadas import SPONSORBLOCK
from deus_machina.servicios.descargas.formatos import YT_PISTAS_AUDIO
from deus_machina.servicios.descargas.subtitulos import YT_SUBS_IDIOMAS
from deus_machina.servicios.descargas.ytdlp import YT_CODECS, _yt_codec_valido


@dataclass
class Preferencias:
    codec: str = "h264"             # "h264" | "h265"
    pistas: str = "original"        # YT_PISTAS_AUDIO
    subs: str = "no"                # YT_SUBS_IDIOMAS
    letras: bool = False            # letra dentro del archivo (solo YouTube Music)
    avisar_spotify: bool = True
    metadatos: bool = False
    sponsorblock: str = "no"        # avanzadas.SPONSORBLOCK
    capitulos: bool = False         # los capítulos del video, dentro del archivo

    def subs_cfg(self):
        """None si no se incrustan subtítulos; si no, 'es', 'en', 'ambos' o 'preguntar'."""
        return None if self.subs == "no" else self.subs

    def resumen(self):
        codec = {"h264": "H.264", "h265": "H.265"}.get(self.codec, "H.264")
        audio = {"original": "audio original", "en": "audio en inglés", "es": "audio en español",
                 "ambas": "audio ES + EN", "preguntar": "audio: preguntar"}.get(self.pistas, "audio original")
        subs = {"es": "subtítulos ES", "en": "subtítulos EN", "ambos": "subtítulos ES + EN",
                "preguntar": "subtítulos: preguntar"}.get(self.subs, "sin subtítulos")
        avanzadas = ({"quitar": " · sin patrocinios", "quitar_todo": " · sin patrocinios ni intros",
                      "marcar": " · patrocinios marcados"}.get(self.sponsorblock, "")
                     + (" · con capítulos" if self.capitulos else ""))
        return f"Ahora: {codec} · {audio} · {subs}" + (" · con letra" if self.letras else "") + avanzadas


def leer():
    cfg = config.leer()
    pistas = {"todas": "original"}.get(cfg.get("yt_audio_pistas"), cfg.get("yt_audio_pistas"))
    idiomas = cfg.get("yt_subs_idiomas")
    return Preferencias(codec=_yt_codec_valido(cfg.get("yt_codec")),
                        pistas=pistas if pistas in YT_PISTAS_AUDIO else "original",
                        subs=(idiomas if idiomas in YT_SUBS_IDIOMAS and idiomas != "no" else "ambos") if cfg.get("yt_subs") else "no",
                        letras=bool(cfg.get("yt_letras", False)),
                        avisar_spotify=not cfg.get("ocultar_aviso_spotify", False),
                        metadatos=bool(cfg.get("yt_metadatos", False)),
                        sponsorblock=cfg.get("yt_sponsorblock") if cfg.get("yt_sponsorblock") in SPONSORBLOCK else "no",
                        capitulos=bool(cfg.get("yt_capitulos", False)))


def guardar(p):
    """Si los subtítulos están apagados se conserva el último idioma, para cuando se vuelvan a encender."""
    extra = {"yt_subs_idiomas": p.subs} if p.subs != "no" else {}
    config.guardar(yt_codec=p.codec if p.codec in YT_CODECS else "h264", yt_audio_pistas=p.pistas, yt_subs=p.subs != "no",
                   yt_letras=bool(p.letras), ocultar_aviso_spotify=not p.avisar_spotify,
                   yt_sponsorblock=p.sponsorblock if p.sponsorblock in SPONSORBLOCK else "no", yt_capitulos=bool(p.capitulos), **extra)
