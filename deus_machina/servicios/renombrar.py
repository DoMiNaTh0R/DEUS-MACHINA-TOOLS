# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Renombrador masivo: calcular nombres, renombrar en dos fases y deshacer el último lote."""
import datetime
import json
import os
import re
import time
import uuid
from dataclasses import dataclass

from deus_machina.nucleo.archivos import _ruta_unica
from deus_machina.nucleo.rutas import _dmt_base_dir

# Caracteres prohibidos en nombres de archivo (Windows + POSIX)
PROHIBIDOS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
CRITERIOS_ORDEN = ["Nombre Original", "Peso de Archivo", "Fecha Creación", "Fecha Modificación"]
INFO_EXTRA = ["Ninguno", "Fecha Creación", "Fecha Modificación", "Formato/Extensión"]
TIPOS_SECUENCIA = ["Números (1, 2, 3...)", "Letras (A, B, C...)"]
ESTILOS = ["Normal", "MAYÚSCULAS", "minúsculas", "Primera Letra Mayúscula"]
AL_INICIO, AL_FINAL = "Al Inicio", "Al Final"


@dataclass
class OpcionesNombre:
    base: str = ""
    prefijo: str = ""
    sufijo: str = ""
    ignorar_original: bool = False
    espacio: bool = True
    meta: str = "Ninguno"
    meta_pos: str = AL_FINAL
    secuencia: bool = True
    seq_pos: str = AL_FINAL
    seq_tipo: str = TIPOS_SECUENCIA[0]
    estilo: str = "Normal"


def limpiar(texto):
    """Quita lo que Windows no admite en un nombre de archivo. Un tabulador o un renglón nuevo (al pegar) queda en espacio."""
    return PROHIBIDOS.sub("", re.sub(r"[\t\r\n\v\f\u2028\u2029]+", " ", texto))


def number_to_alpha(n):
    texto = ""
    while n >= 0:
        texto = chr(n % 26 + 65) + texto
        n = n // 26 - 1
    return texto


def aplicar_estilo(text, style):
    """
    Estilo de mayúsculas sobre el nombre completo, afectando solo las letras: números y
    símbolos no cuentan como "letra inicial de palabra" (evita "video2024final" ->
    "Video2024Final" del str.title() normal de Python).
    """
    if style == "MAYÚSCULAS":
        return text.upper()
    if style == "minúsculas":
        return text.lower()
    if style == "Primera Letra Mayúscula":
        return re.sub(r'[^\W\d_]+', lambda m: m.group(0).capitalize(), text)
    return text


def calcular_nombres(filas, op):
    """Rellena 'new_name' y 'dup' de cada fila ({'path': ...}). Devuelve cuántos nombres se repiten."""
    total = len(filas)
    sep = " " if op.espacio else ""
    for i, item in enumerate(filas):
        ruta = item['path']
        name_no_ext, ext = os.path.splitext(os.path.basename(ruta))
        core = op.base if op.ignorar_original else (op.base if op.base else name_no_ext)
        full_core = f"{op.prefijo}{core}{op.sufijo}"

        meta_str = ""
        if op.meta != "Ninguno":
            try:
                if "Creación" in op.meta:
                    meta_str = datetime.datetime.fromtimestamp(os.path.getctime(ruta)).strftime("%d-%m-%Y")
                elif "Modificación" in op.meta:
                    meta_str = datetime.datetime.fromtimestamp(os.path.getmtime(ruta)).strftime("%d-%m-%Y")
                elif "Formato" in op.meta:
                    meta_str = ext.replace(".", "").upper()
            except OSError:
                meta_str = ""

        seq_str = ""
        if op.secuencia:
            if "Letras" in op.seq_tipo:
                seq_str = number_to_alpha(i)
            else:
                seq_str = str(i + 1).zfill(max(2, len(str(total))))

        partes = []
        if op.secuencia and op.seq_pos == AL_INICIO:
            partes.append(seq_str)
        if op.meta != "Ninguno" and op.meta_pos == AL_INICIO:
            partes.append(meta_str)
        if full_core:
            partes.append(full_core)
        if op.meta != "Ninguno" and op.meta_pos == AL_FINAL:
            partes.append(meta_str)
        if op.secuencia and op.seq_pos == AL_FINAL:
            partes.append(seq_str)

        final = sep.join(p for p in partes if p).strip() or "archivo"
        item['new_name'] = f"{aplicar_estilo(final, op.estilo)}{ext}"

    # Nombres repetidos en la misma carpeta: se marcan y no se deja renombrar
    conteo = {}
    for item in filas:
        k = os.path.normcase(os.path.join(os.path.dirname(item['path']), item['new_name']))
        item['_k'] = k
        conteo[k] = conteo.get(k, 0) + 1
    repetidos = 0
    for item in filas:
        item['dup'] = conteo[item.pop('_k')] > 1
        repetidos += item['dup']
    return repetidos


def clave_orden(criterio):
    if criterio == "Peso de Archivo":
        return lambda x: os.path.getsize(x['path']) if os.path.exists(x['path']) else 0
    if criterio == "Fecha Creación":
        return lambda x: os.path.getctime(x['path']) if os.path.exists(x['path']) else 0
    if criterio == "Fecha Modificación":
        return lambda x: os.path.getmtime(x['path']) if os.path.exists(x['path']) else 0
    return lambda x: os.path.basename(x['path']).lower()


def _clave(ruta):
    return os.path.normcase(os.path.abspath(ruta))


def renombrar_lote(plan, progreso=None, con_diario=False):
    """
    Renombra en DOS FASES para que un nombre nuevo nunca choque con otro archivo del mismo
    lote (p. ej. renumerar 01, 02, 03 en otro orden): cada archivo pasa a un nombre temporal
    único en su carpeta y de ahí a su nombre final. Nunca se pisa un archivo existente.
    con_diario: antes de tocar nada se anota qué temporal es de quién; si la app se cierra o se
    va la luz a la mitad, recuperar_pendiente() les devuelve su nombre al volver a abrir.
    plan: [(ruta_actual, ruta_nueva)]
    Devuelve (hechos, errores): hechos=[(ruta_actual, ruta_nueva)], errores=[(ruta, motivo)].
    """
    errores = []
    # Lo que ya tiene su nombre final no se toca (pero sigue ocupando su nombre)
    plan = [(s, d) for s, d in plan if s != d]
    fuentes = {_clave(s) for s, _ in plan}

    validos, destinos = [], set()
    for s, d in plan:
        k = _clave(d)
        if not os.path.exists(s):
            errores.append((s, "el archivo ya no existe"))
        elif k in destinos:
            errores.append((s, f"otro archivo del lote también quedaría como «{os.path.basename(d)}»"))
        elif os.path.exists(d) and k not in fuentes:
            errores.append((s, f"ya existe un archivo llamado «{os.path.basename(d)}»"))
        else:
            destinos.add(k)
            validos.append((s, d))

    # Si un archivo del lote no se va a mover, su nombre sigue ocupado
    cambio = True
    while cambio:
        cambio = False
        quietos = fuentes - {_clave(s) for s, _ in validos}
        siguen = []
        for s, d in validos:
            if _clave(d) in quietos and _clave(d) != _clave(s):
                errores.append((s, f"«{os.path.basename(d)}» es de otro archivo que no se pudo renombrar"))
                cambio = True
            else:
                siguen.append((s, d))
        validos = siguen

    total = max(1, len(validos) * 2)
    paso = 0

    def _avance():
        nonlocal paso
        paso += 1
        if progreso and (paso % 20 == 0 or paso == total):
            progreso(paso / total)

    # Fase 1: a nombres temporales
    pasos = [(s, os.path.join(os.path.dirname(s), f".dmt_ren_{uuid.uuid4().hex[:12]}.tmp"), d) for s, d in validos]
    if con_diario and pasos:
        _guardar_diario(pasos)
    temporales = []
    for s, tmp, d in pasos:
        try:
            os.rename(s, tmp)
            temporales.append((s, tmp, d))
        except OSError as e:
            errores.append((s, f"no se pudo renombrar ({e.strerror or e})"))
        _avance()

    # Fase 2: a los nombres finales
    hechos = []
    for s, tmp, d in temporales:
        try:
            if os.path.exists(d):
                raise FileExistsError(f"ya existe «{os.path.basename(d)}»")
            os.rename(tmp, d)
            hechos.append((s, d))
        except OSError as e:
            motivo = e.strerror or str(e)
            # Vuelve a su nombre original (o a uno libre, si ese ya se ocupó)
            try:
                os.rename(tmp, s)
            except OSError:
                alterno = _ruta_unica(s)
                try:
                    os.rename(tmp, alterno)
                    motivo += f"; quedó como «{os.path.basename(alterno)}»"
                except OSError:
                    motivo += f"; quedó con el nombre temporal «{os.path.basename(tmp)}»"
            errores.append((s, motivo))
        _avance()
    if con_diario:
        _borrar_diario()
    return hechos, errores


# --- Diario: si el renombrado se corta a la mitad, nada se queda con nombre temporal -----------
def _ruta_diario():
    return os.path.join(_dmt_base_dir(), "renombrado_en_curso.json")


def _guardar_diario(pasos):
    ruta = _ruta_diario()
    try:
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"fecha": time.strftime("%d/%m/%Y %H:%M"), "pasos": [list(p) for p in pasos]}, fh, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, ruta)
    except Exception as e:
        print(f"[Renombrador] No se pudo guardar el diario de recuperación: {e}")


def _borrar_diario():
    try:
        if os.path.exists(_ruta_diario()):
            os.remove(_ruta_diario())
    except OSError as e:
        print(f"[Renombrador] No se pudo borrar el diario: {e}")


def recuperar_pendiente():
    """
    Al abrir la app: si el último renombrado se cortó a la mitad, lo que quedó con nombre temporal
    vuelve a su nombre original (o a uno libre, si ese ya se ocupó) y lo que sí alcanzó a renombrarse
    queda anotado para poder deshacerlo. Devuelve (recuperados, ya_renombrados).
    """
    try:
        with open(_ruta_diario(), "r", encoding="utf-8") as fh:
            pasos = json.load(fh).get("pasos") or []
    except Exception:
        return 0, 0
    recuperados, renombrados = 0, []
    for paso in pasos:
        try:
            s, tmp, d = paso
            if os.path.exists(tmp):
                os.rename(tmp, s if not os.path.exists(s) else _ruta_unica(s))
                recuperados += 1
            elif os.path.exists(d) and not os.path.exists(s):
                renombrados.append((d, s))
        except Exception as e:
            print(f"[Renombrador] No se pudo recuperar {paso}: {e}")
    if renombrados:
        guardar_deshacer(renombrados)
    _borrar_diario()
    if recuperados or renombrados:
        print(f"[Renombrador] Renombrado interrumpido: {recuperados} archivo(s) volvieron a su nombre; "
              f"{len(renombrados)} ya renombrado(s) quedan para Deshacer.")
    return recuperados, len(renombrados)


# --- Deshacer: sobrevive a cerrar la app -------------------------------------------
def _ruta_deshacer():
    return os.path.join(_dmt_base_dir(), "renombrado_ultimo.json")


def leer_deshacer():
    try:
        with open(_ruta_deshacer(), "r", encoding="utf-8") as fh:
            datos = json.load(fh)
        if isinstance(datos, dict) and datos.get("pares"):
            return datos
    except Exception:
        pass
    return None


def guardar_deshacer(pares, fecha=None):
    """pares = [(ruta_actual, ruta_original)]. Lista vacía = borrar el registro."""
    ruta = _ruta_deshacer()
    try:
        if not pares:
            if os.path.exists(ruta):
                os.remove(ruta)
            return
        datos = {"fecha": fecha or time.strftime("%d/%m/%Y %H:%M"), "pares": [[a, o] for a, o in pares]}
        tmp = ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(datos, fh, ensure_ascii=False)
        os.replace(tmp, ruta)
    except Exception as e:
        print(f"[Renombrador] No se pudo guardar el registro para deshacer: {e}")


def renombrar(plan, progreso=None):
    """Renombra y deja el registro para poder deshacerlo. Devuelve (hechos, errores)."""
    hechos, errores = renombrar_lote(plan, progreso, con_diario=True)
    if hechos:
        guardar_deshacer([(nuevo, orig) for orig, nuevo in hechos])
    return hechos, errores


def deshacer(datos, progreso=None):
    """Devuelve su nombre original a los archivos del último renombrado. (hechos, errores)."""
    pares = [(a, o) for a, o in datos["pares"]]
    hechos, errores = renombrar_lote(pares, progreso, con_diario=True)
    # Lo que no se pudo deshacer pero sigue existiendo queda para reintentar
    con_error = {s for s, _ in errores}
    guardar_deshacer([(a, o) for a, o in pares if a in con_error and os.path.exists(a)], fecha=datos.get("fecha"))
    return hechos, errores
