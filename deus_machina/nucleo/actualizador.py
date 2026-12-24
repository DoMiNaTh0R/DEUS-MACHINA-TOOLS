# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Actualizaciones de la app: consulta a GitHub, huella SHA-256 y firma Authenticode."""
import ctypes
import json
import os
import re
import time
import urllib.request

from deus_machina import __version__
from deus_machina.nucleo.registro import _dmt_version_archivo
from deus_machina.nucleo.rutas import _dmt_base_dir


# ------------------------------------------------------------------------------
#   ACTUALIZACIONES: de la app (release de GitHub) y de Deno
# ------------------------------------------------------------------------------
#   Se consultan en segundo plano como máximo una vez al día (App._upd_*).
#   Todo lo que se descarga se verifica antes de usarse: tamaño y SHA-256 que
#   publica GitHub y, en el instalador de la app, además la firma Authenticode
#   con el mismo certificado que el .exe que está corriendo.
_DMT_REPO_GITHUB = "DoMiNaTh0R/DEUS-MACHINA-TOOLS"


_DMT_PATRON_INSTALADOR = re.compile(r"^DeusMachinaTools_Setup_v(\d+(?:\.\d+)*)\.exe$", re.IGNORECASE)


# Huella (SHA-1) del certificado con el que Kevin González firma el .exe y el
# instalador. Es autofirmado: en otros equipos Windows lo marca como "raíz no
# confiable", así que la confianza se basa en esta huella, no en el almacén.
_DMT_FIRMAS_CONFIABLES = {"8965B395B96AA141A432BEB4A5FFA54578E311EE"}


_DMT_UPDATE_INTERVALO = 24 * 3600


_DMT_USER_AGENT = f"DEUS MACHINA TOOLS/{__version__} (https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS)"


def _dmt_version_tupla(texto):
    """'v3.1' -> (3, 1); '3.1.0.0' -> (3, 1). Los ceros finales no cuentan."""
    t = [int(n) for n in re.findall(r"\d+", str(texto or ""))[:4]]
    while len(t) > 1 and t[-1] == 0:
        t.pop()
    return tuple(t) or (0,)


def _dmt_github_json(url, timeout=10):
    import urllib.request as _req
    peticion = _req.Request(url, headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": f"DeusMachinaTools/{__version__}"})
    with _req.urlopen(peticion, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _dmt_sha256_de_digest(digest):
    digest = str(digest or "").strip().lower()
    return digest.split(":", 1)[1] if digest.startswith("sha256:") else ""


def _dmt_sha256_archivo(ruta, avance=None):
    import hashlib as _hl
    h = _hl.sha256()
    hecho = 0
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(4 << 20), b""):
            h.update(bloque)
            hecho += len(bloque)
            if avance:
                avance(hecho)
    return h.hexdigest().lower()


def _dmt_release_app():
    """
    Último release publicado de la app (sin borradores ni pre-releases):
    {version, nombre, url, tamano, sha256, pagina, notas} o None si no trae instalador.
    """
    datos = _dmt_github_json(f"https://api.github.com/repos/{_DMT_REPO_GITHUB}/releases/latest")
    if datos.get("draft") or datos.get("prerelease"):
        return None
    for a in datos.get("assets") or []:
        m = _DMT_PATRON_INSTALADOR.match(a.get("name") or "")
        if not m or not a.get("browser_download_url"):
            continue
        return {
            "version": str(datos.get("tag_name") or m.group(1)).strip().lstrip("vV") or m.group(1),
            "nombre": a["name"],
            "url": a["browser_download_url"],
            "tamano": int(a.get("size") or 0),
            "sha256": _dmt_sha256_de_digest(a.get("digest")),
            "pagina": datos.get("html_url") or f"https://github.com/{_DMT_REPO_GITHUB}/releases",
            "notas": str(datos.get("body") or "")[:4000],
        }
    return None


def _dmt_firma_authenticode(ruta):
    """
    Firma Authenticode de un .exe con las API de Windows (WinVerifyTrust), sin
    PowerShell (el antivirus de algunos equipos lo bloquea). Devuelve
    {"estado", "huella", "nombre", "codigo"}; estado es:
      "valida"            firmado, intacto y con certificado de confianza en este equipo
      "raiz_no_confiable" firmado e intacto, pero el certificado no está en los de
                          confianza de este equipo (lo normal con un certificado propio)
      "sin_firma" | "alterada" | "error"
    huella: SHA-1 en hexadecimal del certificado del firmante ("" si no hay).
    """
    resultado = {"estado": "error", "huella": "", "nombre": "", "codigo": 0}
    if os.name != "nt":
        return resultado
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pcwszFilePath", wintypes.LPCWSTR),
                    ("hFile", wintypes.HANDLE), ("pgKnownSubject", ctypes.c_void_p)]

    class WINTRUST_DATA(ctypes.Structure):
        _fields_ = [("cbStruct", wintypes.DWORD), ("pPolicyCallbackData", ctypes.c_void_p),
                    ("pSIPClientData", ctypes.c_void_p), ("dwUIChoice", wintypes.DWORD),
                    ("fdwRevocationChecks", wintypes.DWORD), ("dwUnionChoice", wintypes.DWORD),
                    ("pFile", ctypes.POINTER(WINTRUST_FILE_INFO)), ("dwStateAction", wintypes.DWORD),
                    ("hWVTStateData", wintypes.HANDLE), ("pwszURLReference", wintypes.LPCWSTR),
                    ("dwProvFlags", wintypes.DWORD), ("dwUIContext", wintypes.DWORD),
                    ("pSignatureSettings", ctypes.c_void_p)]

    class CRYPT_PROVIDER_CERT(ctypes.Structure):      # solo los campos que se usan
        _fields_ = [("cbStruct", wintypes.DWORD), ("pCert", ctypes.c_void_p)]

    class CRYPT_PROVIDER_SGNR(ctypes.Structure):      # solo los campos que se usan
        _fields_ = [("cbStruct", wintypes.DWORD), ("sftVerifyAsOf", wintypes.FILETIME),
                    ("csCertChain", wintypes.DWORD),
                    ("pasCertChain", ctypes.POINTER(CRYPT_PROVIDER_CERT))]

    # WINTRUST_ACTION_GENERIC_VERIFY_V2 {00AAC56B-CD44-11d0-8CC2-00C04FC295EE}
    accion = GUID(0x00AAC56B, 0xCD44, 0x11D0,
                  (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE))
    info = WINTRUST_FILE_INFO(ctypes.sizeof(WINTRUST_FILE_INFO), os.path.abspath(ruta), None, None)
    datos = WINTRUST_DATA()
    datos.cbStruct = ctypes.sizeof(WINTRUST_DATA)
    datos.dwUIChoice = 2                    # WTD_UI_NONE
    datos.fdwRevocationChecks = 0           # WTD_REVOKE_NONE
    datos.dwUnionChoice = 1                 # WTD_CHOICE_FILE
    datos.pFile = ctypes.pointer(info)
    datos.dwStateAction = 1                 # WTD_STATEACTION_VERIFY
    datos.dwProvFlags = 0x1000 | 0x10       # solo caché de red, sin revocación

    wintrust = ctypes.WinDLL("wintrust")
    crypt32 = ctypes.WinDLL("crypt32")
    wintrust.WinVerifyTrust.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.c_void_p]
    wintrust.WinVerifyTrust.restype = ctypes.c_long
    wintrust.WTHelperProvDataFromStateData.argtypes = [wintypes.HANDLE]
    wintrust.WTHelperProvDataFromStateData.restype = ctypes.c_void_p
    wintrust.WTHelperGetProvSignerFromChain.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                                        wintypes.BOOL, wintypes.DWORD]
    wintrust.WTHelperGetProvSignerFromChain.restype = ctypes.POINTER(CRYPT_PROVIDER_SGNR)
    crypt32.CertGetCertificateContextProperty.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                                          ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    crypt32.CertGetCertificateContextProperty.restype = wintypes.BOOL
    crypt32.CertGetNameStringW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                           ctypes.c_void_p, wintypes.LPWSTR, wintypes.DWORD]
    crypt32.CertGetNameStringW.restype = wintypes.DWORD

    codigo = wintrust.WinVerifyTrust(None, ctypes.byref(accion), ctypes.byref(datos)) & 0xFFFFFFFF
    resultado["codigo"] = codigo
    try:
        if codigo == 0:
            resultado["estado"] = "valida"
        elif codigo in (0x800B0109, 0x800B010A):   # CERT_E_UNTRUSTEDROOT / CERT_E_CHAINING
            # El contenido ya se comprobó (si estuviera alterado daría BAD_DIGEST);
            # solo falta confianza en el certificado, que aquí se fija por huella
            resultado["estado"] = "raiz_no_confiable"
        elif codigo == 0x800B0100:          # TRUST_E_NOSIGNATURE
            resultado["estado"] = "sin_firma"
        elif codigo in (0x80096010, 0x80096011, 0x800B0004):  # BAD_DIGEST / NO_SIGNER_CERT / SUBJECT_NOT_TRUSTED
            resultado["estado"] = "alterada"
        if resultado["estado"] in ("valida", "raiz_no_confiable"):
            prov = wintrust.WTHelperProvDataFromStateData(datos.hWVTStateData)
            sgnr = wintrust.WTHelperGetProvSignerFromChain(prov, 0, False, 0) if prov else None
            if sgnr and sgnr.contents.csCertChain and sgnr.contents.pasCertChain:
                cert = sgnr.contents.pasCertChain[0].pCert
                buf = (ctypes.c_ubyte * 20)()
                tam = wintypes.DWORD(20)
                if crypt32.CertGetCertificateContextProperty(cert, 3, buf, ctypes.byref(tam)):  # CERT_SHA1_HASH_PROP_ID
                    resultado["huella"] = bytes(buf[:tam.value]).hex().upper()
                nombre = ctypes.create_unicode_buffer(256)
                if crypt32.CertGetNameStringW(cert, 4, 0, None, nombre, 256) > 1:  # SIMPLE_DISPLAY
                    resultado["nombre"] = nombre.value
            if not resultado["huella"]:
                resultado["estado"] = "error"
    finally:
        datos.dwStateAction = 2             # WTD_STATEACTION_CLOSE
        wintrust.WinVerifyTrust(None, ctypes.byref(accion), ctypes.byref(datos))
    return resultado


def _dmt_firma_es_nuestra(firma):
    """Firmado, intacto y con el certificado de la app."""
    return (firma.get("estado") in ("valida", "raiz_no_confiable")
            and firma.get("huella", "").upper() in _DMT_FIRMAS_CONFIABLES)


class DescargaEnPausa(Exception):
    """Se cerró la ventana: lo bajado se conserva y la próxima vez sigue donde quedó."""


def carpeta_actualizaciones():
    return os.path.join(_dmt_base_dir(), "actualizaciones")


def _bajar_instalador(info, final, cancelar, al_estado, al_avance):
    """Descarga reanudable: lo que falta va a un .part y solo al completarse toma su nombre."""
    parcial = final + ".part"
    total = int(info.get("tamano") or 0)
    hecho = os.path.getsize(parcial) if os.path.isfile(parcial) else 0
    if total and hecho > total:
        hecho = 0
    if not total or hecho < total:
        peticion = urllib.request.Request(info["url"], headers={"User-Agent": f"DeusMachinaTools/{__version__}"})
        if hecho:
            peticion.add_header("Range", f"bytes={hecho}-")
        al_estado("Conectando con GitHub...", None)
        with urllib.request.urlopen(peticion, timeout=30) as resp:
            if hecho and getattr(resp, "status", 200) != 206:
                hecho = 0                    # el servidor no reanuda: desde cero
            with open(parcial, "ab" if hecho else "wb") as f:
                t0, inicio, ultimo = time.monotonic(), hecho, 0.0
                while True:
                    if cancelar.is_set():
                        raise DescargaEnPausa()
                    bloque = resp.read(1 << 20)
                    if not bloque:
                        break
                    f.write(bloque)
                    hecho += len(bloque)
                    ahora = time.monotonic()
                    if ahora - ultimo > 0.25:
                        ultimo = ahora
                        velocidad = (hecho - inicio) / max(ahora - t0, 0.001) / 1048576
                        if total:
                            al_avance(hecho / total)
                        al_estado(f"Descargando {hecho / 1048576:,.0f} de {total / 1048576:,.0f} MB · {velocidad:.1f} MB/s", None)
    if total and os.path.getsize(parcial) != total:
        raise RuntimeError("La descarga quedó incompleta. Pulsa Reintentar: sigue donde quedó.")
    os.replace(parcial, final)


def descargar_y_verificar(info, cancelar, al_estado, al_avance, firma_propia=None):
    """
    Baja el instalador y comprueba tamaño, SHA-256 de GitHub, firma Authenticode y que sea más nuevo.
    Devuelve (ruta, firma). Si algo falla lanza RuntimeError: se borra la descarga y no se ejecuta nada.
    """
    carpeta = carpeta_actualizaciones()
    final = os.path.join(carpeta, info["nombre"])
    total = int(info.get("tamano") or 0)
    os.makedirs(carpeta, exist_ok=True)
    for nombre in os.listdir(carpeta):          # restos de otras versiones
        if nombre not in (info["nombre"], info["nombre"] + ".part"):
            try:
                os.remove(os.path.join(carpeta, nombre))
            except OSError:
                pass
    if not (os.path.isfile(final) and (not total or os.path.getsize(final) == total)):
        _bajar_instalador(info, final, cancelar, al_estado, al_avance)

    def _rechazar(motivo):
        try:
            os.remove(final)
        except OSError:
            pass
        raise RuntimeError(f"{motivo} Se borró la descarga y no se instaló nada.")

    if info.get("sha256"):
        al_estado("Verificando la huella SHA-256...", "#f1c40f")
        al_avance(0)
        if _dmt_sha256_archivo(final, (lambda n: al_avance(n / total)) if total else None) != info["sha256"]:
            _rechazar("La huella SHA-256 no coincide con la que publica GitHub.")

    al_estado("Verificando la firma digital...", "#f1c40f")
    firma = _dmt_firma_authenticode(final)
    confiables = set(_DMT_FIRMAS_CONFIABLES)
    if isinstance(firma_propia, dict) and firma_propia.get("estado") in ("valida", "raiz_no_confiable") and firma_propia.get("huella"):
        confiables.add(firma_propia["huella"].upper())
    if firma.get("estado") not in ("valida", "raiz_no_confiable") or firma.get("huella") not in confiables:
        _rechazar(f"El instalador no tiene la firma digital de la app ({firma.get('estado')}).")
    if _dmt_version_tupla(_dmt_version_archivo(final)) <= _dmt_version_tupla(__version__):
        _rechazar("El instalador no es más nuevo que la versión instalada.")
    al_avance(1)
    return final, firma


def lanzar_instalador(instalador, parametros):
    """ShellExecute (pide UAC). Devuelve None si arrancó; si no, el texto del problema."""
    from ctypes import wintypes
    shell32 = ctypes.WinDLL("shell32")
    shell32.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, ctypes.c_int]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    r = shell32.ShellExecuteW(None, "open", instalador, parametros or None, os.path.dirname(instalador), 1) or 0
    if r > 32:
        return None
    if r == 5:          # SE_ERR_ACCESSDENIED: se canceló el UAC
        return "Cancelaste el permiso de administrador: no se instaló nada."
    return f"No se pudo abrir el instalador (código {r})."
