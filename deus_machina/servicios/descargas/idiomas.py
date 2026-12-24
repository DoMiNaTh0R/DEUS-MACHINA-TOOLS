# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Nombres y códigos de idioma de las pistas."""


# Idiomas: ISO 639-1 -> (ISO 639-2, nombre). MP4/MKV guardan el de 3 letras.
_IDIOMAS = {
    "es": ("spa", "Español"), "en": ("eng", "Inglés"), "pt": ("por", "Portugués"),
    "fr": ("fra", "Francés"), "de": ("deu", "Alemán"), "it": ("ita", "Italiano"),
    "ja": ("jpn", "Japonés"), "ko": ("kor", "Coreano"), "zh": ("zho", "Chino"),
    "ru": ("rus", "Ruso"), "ar": ("ara", "Árabe"), "hi": ("hin", "Hindi"),
    "id": ("ind", "Indonesio"), "tr": ("tur", "Turco"), "pl": ("pol", "Polaco"),
    "nl": ("nld", "Neerlandés"), "uk": ("ukr", "Ucraniano"), "vi": ("vie", "Vietnamita"),
    "th": ("tha", "Tailandés"), "bn": ("ben", "Bengalí"), "ta": ("tam", "Tamil"),
    "te": ("tel", "Telugu"), "ml": ("mal", "Malayalam"), "mr": ("mar", "Maratí"),
    "pa": ("pan", "Panyabí"), "sv": ("swe", "Sueco"), "no": ("nor", "Noruego"),
    "da": ("dan", "Danés"), "fi": ("fin", "Finés"), "el": ("ell", "Griego"),
    "he": ("heb", "Hebreo"), "cs": ("ces", "Checo"), "ro": ("ron", "Rumano"),
    "hu": ("hun", "Húngaro"), "ms": ("msa", "Malayo"), "ca": ("cat", "Catalán"),
    "gl": ("glg", "Gallego"), "eu": ("eus", "Euskera"), "fa": ("fas", "Persa"),
    "ur": ("urd", "Urdu"), "fil": ("fil", "Filipino"), "la": ("lat", "Latín"),
}


_IDIOMAS_ISO3 = {v[0]: k for k, v in _IDIOMAS.items()}


_IDIOMAS_ISO3.update({"ger": "de", "fre": "fr", "chi": "zh", "dut": "nl", "gre": "el",
                      "cze": "cs", "rum": "ro", "per": "fa", "may": "ms", "baq": "eu",
                      "tgl": "fil"})


_IDIOMAS_REGION = {"419": "Latinoamérica", "us": "EE. UU.", "mx": "México", "es": "España",
                   "br": "Brasil", "pt": "Portugal", "gb": "Reino Unido", "ca": "Canadá",
                   "fr": "Francia", "hans": "simplificado", "hant": "tradicional"}


def _idioma_iso3(codigo):
    """'es-419' -> 'spa'; 'eng' -> 'eng'; desconocido -> None."""
    base = str(codigo or "").lower().replace("_", "-").split("-")[0]
    if len(base) == 3 and base.isalpha():
        return base if base != "und" else None
    return _IDIOMAS.get(base, (None,))[0]


def _idioma_nombre(codigo):
    """'es-419' -> 'Español (Latinoamérica)'; 'eng' -> 'Inglés'; 'und'/vacío -> 'sin idioma'."""
    c = str(codigo or "").strip().lower().replace("_", "-")
    if not c or c == "und":
        return "sin idioma"
    base, _, region = c.partition("-")
    base = _IDIOMAS_ISO3.get(base, base)
    nombre = _IDIOMAS.get(base, (None, None))[1]
    if not nombre:
        return str(codigo)
    extra = _IDIOMAS_REGION.get(region)
    return f"{nombre} ({extra})" if extra else nombre
