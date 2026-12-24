# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""HTTPS con el almacén de certificados de Windows."""
import os
import sys
import tempfile


def _dmt_usar_certificados_del_sistema():
    """
    Hace que las conexiones HTTPS de Python (requests, yt-dlp, spotDL, Hugging
    Face...) validen con el almacén de certificados de Windows, no solo con la
    lista de certifi. Así funcionan también en equipos con un antivirus que
    inspecciona HTTPS (Avast presenta su propio certificado) o con proxy de
    empresa, y se respetan los bloqueos que publica Microsoft. La verificación
    sigue activa: un certificado vencido, falso o de otro sitio se rechaza igual.
    Si algo falla, se sigue con certifi.
    """
    try:
        _dmt_certificados_para_curl()
    except Exception as e:
        print(f"[Red] curl_cffi usará solo la lista de certifi: {e}")
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception as e:
        print(f"[Red] Se usará la lista de certificados incluida (certifi): {e}")


def _dmt_certificados_para_curl():
    """
    curl_cffi (spotDL con Spotify, TikTok...) trae su propio motor TLS y no pasa
    por truststore. Se le da certifi más las raíces instaladas en este equipo
    para servidores (la del antivirus o la del proxy de empresa), SIN las del
    programa público de Microsoft (AuthRoot): esas no se pueden fijar aquí con sus
    bloqueos, y las públicas que hacen falta ya vienen en certifi.
    Los procesos hijos (spotDL, motor OCR) heredan la variable de entorno.
    """
    if os.name != "nt" or any(os.environ.get(v) for v in
                              ("SSL_CERT_FILE", "CURL_CA_BUNDLE", "REQUESTS_CA_BUNDLE")):
        return
    import certifi
    import ssl
    del_programa = {der for der, codif, _ in ssl.enum_certificates("AUTHROOT") if codif == "x509_asn"}
    locales = [ssl.DER_cert_to_PEM_cert(der)
               for der, codif, usos in ssl.enum_certificates("ROOT")
               if codif == "x509_asn" and der not in del_programa
               and (usos is True or "1.3.6.1.5.5.7.3.1" in usos)]   # autenticación de servidor
    with open(certifi.where(), encoding="utf-8") as f:
        contenido = f.read().rstrip() + "\n" + "".join(locales)
    ruta = os.path.join(tempfile.gettempdir(), "dmt_cacert.pem")
    temporal = f"{ruta}.{os.getpid()}"
    with open(temporal, "w", encoding="utf-8", newline="\n") as f:
        f.write(contenido)
    os.replace(temporal, ruta)
    # Primero la variable: si curl_cffi se está importando en otro hilo, la lee al terminar
    os.environ["CURL_CA_BUNDLE"] = ruta
    curl = sys.modules.get("curl_cffi.curl")
    if curl is not None:
        curl.DEFAULT_CACERT = ruta
