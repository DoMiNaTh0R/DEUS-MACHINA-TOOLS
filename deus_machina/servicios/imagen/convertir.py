# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Imágenes: convertir formato (también ICO, GIF y SVG) y comprimir por niveles."""
import os
import subprocess
from dataclasses import dataclass, field

from deus_machina.nucleo.archivos import _ruta_unica, _ruta_unica_reservando
from deus_machina.nucleo.carga import Image
from deus_machina.nucleo.ffmpeg import get_startup_info
from deus_machina.servicios.imagen.base import (_IMG_SALIDA_UN_CUADRO, _IMG_SIN_REESCRITURA, _SVG_LADO_POR_DEFECTO, ICO_STANDARD_SIZES,
                                                JXL_FFMPEG, _img_borrar_temporales, _img_entrada_ffmpeg, _img_opciones_webp,
                                                _img_es_animada, _img_tmp_png, guardar_animada, guardar_imagen, ico_build_frames,
                                                img_open_any, img_open_smart)
from deus_machina.servicios.imagen.marca import aplicar as aplicar_marca
from deus_machina.servicios.lotes import Destino


FORMATOS = ["jpg", "png", "webp", "avif", "jxl", "gif", "tiff", "ico"]
TAMANOS_ICO = ["256", "128", "64", "48", "32", "24", "16"]
NIVELES = ["Ligera (Calidad Alta)", "Equilibrado", "Alta Compresión", "Extrema (Web/Email)",
           "Solo Reducir Resolución (50%)"]
SOLO_RESOLUCION = NIVELES[4]
FORMATOS_COMPRESION = ["Convertir a JPG", "Convertir a WEBP", "Convertir a AVIF"]
# Calidad de AVIF en cada nivel de compresión (0-100) y al convertir
_CALIDAD_AVIF = {NIVELES[0]: 75, NIVELES[1]: 55, NIVELES[2]: 40, NIVELES[3]: 30}
CALIDAD_AVIF_CONVERTIR = 85
# GIF solo tiene 256 colores: la paleta se saca de la propia imagen (la de serie de FFmpeg es genérica y deja manchas) y se
# reserva uno para lo transparente
GIF_FFMPEG = ["-lavfi", "split[a][b];[a]palettegen=reserve_transparent=1[p];[b][p]paletteuse=dither=sierra2_4a:alpha_threshold=128"]
# Factores realistas por nivel (jpg, webp, avif): los dos primeros, del comportamiento real de ffmpeg; el de AVIF, medido
_FACTORES = {NIVELES[0]: (0.70, 0.55, 0.42), NIVELES[1]: (0.45, 0.32, 0.22), NIVELES[2]: (0.25, 0.18, 0.13),
             NIVELES[3]: (0.15, 0.10, 0.05), SOLO_RESOLUCION: (0.50, 0.50, 0.50)}


@dataclass
class OpcionesImagen:
    submodo: str = "convert"            # 'convert' o 'compress'
    destino: Destino = field(default_factory=Destino)
    formato: str = "jpg"
    ico_tam: str = "256"
    ico_subtamanos: bool = True
    nivel: str = "Equilibrado"
    formato_comp: str = FORMATOS_COMPRESION[0]
    marca: object = None                # OpcionesMarca (servicios/imagen/marca.py), opcional


def estimar_compresion(rutas, nivel, formato_comp):
    """Texto con la estimación de peso, según nivel y formato de salida real."""
    total = sum(os.path.getsize(f) for f in rutas if os.path.exists(f))
    if total == 0:
        return "Estimación: --"
    terna = _FACTORES.get(nivel, (0.50, 0.50, 0.50))
    factor = terna[2] if "AVIF" in formato_comp else (terna[1] if "WEBP" in formato_comp else terna[0])
    mb_orig, mb_final = total / (1024 * 1024), total * factor / (1024 * 1024)
    pct = int((1 - factor) * 100)
    cola = "solo escala" if nivel == SOLO_RESOLUCION else "estimado"
    return f"Origen: {mb_orig:.1f} MB  ➜  Estimado: ~{mb_final:.1f} MB  (~{pct}% menos, {cola})"


def peso_real(origen_bytes, salida_bytes):
    """El mismo renglón que la estimación, pero con lo que de verdad pesó el resultado."""
    if not origen_bytes:
        return "Real: --"
    mb = 1024 * 1024
    cambio = (1 - salida_bytes / origen_bytes) * 100
    cola = f"{cambio:.0f}% menos" if cambio >= 0 else f"{-cambio:.0f}% más"
    return f"Origen: {origen_bytes / mb:.1f} MB  ➜  Real: {salida_bytes / mb:.1f} MB  ({cola})"


def _avisar_resultado(ctx, origen, salida):
    """Para quien quiera saber qué salió y cuánto pesa (la pantalla suma los pesos reales del lote)."""
    al_resultado = ctx.extra.get("al_resultado")
    if al_resultado:
        try:
            al_resultado(origen, salida)
        except Exception as e:
            print(f"[Imagen] Aviso del resultado: {e}")


def _a_avif(source_path, out_path, calidad, mitad=False):
    """AVIF con Pillow (conserva la transparencia). mitad=True: a la mitad de medidas, como el nivel Extrema."""
    img = img_open_any(source_path)
    if mitad:
        img = img.resize((max(1, img.width // 2), max(1, img.height // 2)), Image.Resampling.LANCZOS)
    guardar_imagen(img, out_path, calidad=calidad, icc=img.info.get("icc_profile"))


def _ruta_libre(ctx, ruta):
    """Nombre de salida libre; con el lote en paralelo, tampoco uno que eligió otro hilo."""
    reservadas = ctx.extra.get("reservadas")
    if reservadas is None:
        return _ruta_unica(ruta)
    return _ruta_unica_reservando(ruta, reservadas, ctx.extra["reservadas_lock"])


def _fix_ico_header(path):
    """
    Reordena las entradas del directorio ICO de MAYOR a MENOR tamaño
    y corrige los offsets internos. Garantiza que Windows use el 256×256
    como imagen principal del icono.
    """
    import struct
    with open(path, 'rb') as f:
        data = bytearray(f.read())
    count = struct.unpack_from('<H', data, 4)[0]
    entries = []
    for i in range(count):
        off = 6 + i * 16
        entry  = bytes(data[off:off + 16])
        size   = struct.unpack_from('<I', data, off + 8)[0]
        offset = struct.unpack_from('<I', data, off + 12)[0]
        w = data[off]; w = 256 if w == 0 else w
        entries.append((w, entry, bytes(data[offset:offset + size])))
    entries.sort(key=lambda x: x[0], reverse=True)
    new_data = bytearray(data[:6])
    cur = 6 + count * 16
    new_dir = bytearray()
    for w, entry, blob in entries:
        e = bytearray(entry)
        struct.pack_into('<I', e, 12, cur)
        new_dir += e
        cur += len(blob)
    new_data += new_dir
    for _, _, blob in entries:
        new_data += blob
    with open(path, 'wb') as f:
        f.write(new_data)


def convertir(source_path, op, ctx):
    """
    Convierte o comprime una imagen. Con marca de agua, primero se le pone (sobre una copia temporal) y lo de
    siempre trabaja con esa copia; el nombre, la carpeta y el peso de referencia siguen siendo los del original.
    Las animaciones (GIF / WebP animados) no se marcan: se perderían sus cuadros.
    """
    marca = getattr(op, "marca", None)
    if marca is None or not marca.lista() or not os.path.exists(source_path):
        return _convertir(source_path, op, ctx, source_path)
    if _img_es_animada(source_path):
        ok, msg = _convertir(source_path, op, ctx, source_path)
        return ok, (msg + " · sin marca de agua (es una animación)") if ok else msg
    tmp = _img_tmp_png()
    try:
        aplicar_marca(img_open_any(source_path), marca).save(tmp, format="PNG", compress_level=1)
        ok, msg = _convertir(tmp, op, ctx, source_path)
        return ok, (msg.rstrip() + " · con marca de agua") if ok else msg
    except Exception as e:
        return False, f"❌ No se pudo poner la marca de agua: {str(e)[:100]}"
    finally:
        _img_borrar_temporales([tmp])


def _convertir(source_path, op, ctx, origen):
    out_path = ""
    temporales = []     # PNG intermedios (PSD, transparencia -> JPG...)
    nota_salida = ""
    if not os.path.exists(source_path):
        return False, "❌ ARCHIVO NO ENCONTRADO"

    try:
        # DETERMINAR LÓGICA (CONVERTIR vs COMPRIMIR)

        # --- CASO 1: CONVERTIR ---
        if op.submodo == "convert":
            tgt_ext = op.formato

            folder = op.destino.carpeta_para(origen)
            ctx.salida(folder)

            # Nunca sobre un archivo existente: convertir al mismo formato en
            # "Misma Carpeta" escribía encima del ORIGINAL (recomprimido y sin EXIF)
            out_path = _ruta_libre(ctx, os.path.join(
                folder, f"{os.path.splitext(os.path.basename(origen))[0]}.{tgt_ext}"))

            # ── CONVERSIÓN A ICO: método PIL (multi-tamaño, sin ffmpeg) ──────
            if tgt_ext == "ico":
                try:
                    # Apertura inteligente (si el origen ya es .ico, toma la mejor capa)
                    base_size = int(op.ico_tam)
                    # img_open_any: también SVG y HEIC (Pillow no los abre)
                    im = img_open_any(source_path, target_px=base_size,
                                      svg_lado=max(_SVG_LADO_POR_DEFECTO, base_size))

                    # Tamaños a generar: el base elegido + estándar menores
                    if op.ico_subtamanos:
                        sizes_to_use = [s for s in ICO_STANDARD_SIZES if s <= base_size]
                        if base_size not in sizes_to_use:
                            sizes_to_use.append(base_size)
                    else:
                        sizes_to_use = [base_size]

                    # ico_build_frames cuadra UNA vez a resolución nativa y
                    # genera cada frame directamente desde ahí:
                    #   - nada de doble escalado (origen -> base -> subtamaño)
                    #   - los tamaños menores salen de la resolución real del
                    #     origen, no de una ampliación inventada
                    frames = ico_build_frames(im, sizes_to_use)
                    if not frames:
                        return False, "❌ No se pudo generar ningún tamaño de icono"

                    frames[0].save(
                        out_path, format="ICO",
                        sizes=[(f.width, f.height) for f in frames],
                        append_images=frames[1:]
                    )
                    _fix_ico_header(out_path)
                    return True, " ✅ COMPLETADO "
                except Exception as e:
                    return False, str(e)
            # ────────────────────────────────────────────────────────────────

            # ── CONVERSIÓN A AVIF: Pillow (FFmpeg no escribe su transparencia) ──
            if tgt_ext == "avif":
                try:
                    _a_avif(source_path, out_path, CALIDAD_AVIF_CONVERTIR)
                    return True, " ✅ COMPLETADO "
                except Exception as e:
                    return False, f"❌ Error →AVIF: {e}"

            # ── CONVERSIÓN DESDE GIF a formato estático: método PIL ──────────
            # ffmpeg falla con GIFs animados → salida única sin patrón %d
            src_ext = os.path.splitext(source_path)[1].lower()
            if src_ext == ".gif" and tgt_ext == "webp" and _img_es_animada(source_path):
                # WebP también se anima: con todos los cuadros, no solo el primero
                try:
                    n = guardar_animada(source_path, out_path)
                    return True, f" ✅ COMPLETADO (animación de {n} cuadros)"
                except Exception as e:
                    return False, f"❌ Error GIF→WEBP: {e}"
            if src_ext == ".gif" and tgt_ext in ("jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp", "jxl"):
                try:
                    with Image.open(source_path) as gif:
                        gif.seek(0)  # Primer frame
                        frame = gif.copy()

                    if tgt_ext in ("jpg", "jpeg", "tiff", "tif", "bmp"):
                        # Estos formatos no admiten canal alfa → convertir a RGB
                        frame = frame.convert("RGBA")
                        bg = Image.new("RGB", frame.size, (255, 255, 255))
                        bg.paste(frame, mask=frame.split()[3])
                        frame = bg
                    else:
                        frame = frame.convert("RGBA")

                    save_kwargs = {}
                    if tgt_ext in ("jpg", "jpeg"):
                        save_kwargs = {"quality": 95, "optimize": True}
                    elif tgt_ext == "png":
                        save_kwargs = {"compress_level": 3}

                    if tgt_ext == "jxl":        # Pillow no escribe JPEG XL
                        guardar_imagen(frame, out_path)
                    else:
                        frame.save(out_path, **save_kwargs)
                    return True, " ✅ COMPLETADO" + (" (solo el primer cuadro)" if _img_es_animada(source_path) else "")
                except Exception as e:
                    return False, f"❌ Error GIF→{tgt_ext.upper()}: {e}"
            # ─────────────────────────────────────────────────────────────────

            # ── CONVERSIÓN DESDE ICO: método PIL (mejor capa disponible) ─────
            # ffmpeg no elige capa: puede sacar el frame de 16x16 y arruinar
            # la salida. PIL nos deja tomar siempre la resolución más alta.
            if src_ext == ".ico" and tgt_ext in ("jpg", "jpeg", "png", "tiff", "tif", "bmp", "webp"):
                try:
                    # target_px=None -> selecciona la MAYOR capa disponible
                    ico_img = img_open_smart(source_path, target_px=None)

                    if tgt_ext in ("jpg", "jpeg", "tiff", "tif", "bmp"):
                        # Sin canal alfa: componer sobre blanco (no sobre negro)
                        fondo = Image.new("RGB", ico_img.size, (255, 255, 255))
                        fondo.paste(ico_img, mask=ico_img.split()[3])
                        ico_img = fondo

                    save_kwargs = {}
                    if tgt_ext in ("jpg", "jpeg"):
                        save_kwargs = {"quality": 95, "optimize": True}
                    elif tgt_ext == "png":
                        save_kwargs = {"compress_level": 3}

                    # Sin resize: se guarda a la resolución nativa de la capa
                    ico_img.save(out_path, **save_kwargs)
                    return True, f" ✅ COMPLETADO ({ico_img.width}×{ico_img.height})"
                except Exception as e:
                    return False, f"❌ Error ICO→{tgt_ext.upper()}: {e}"
            # ─────────────────────────────────────────────────────────────────

            entrada, tmps = _img_entrada_ffmpeg(source_path, opaco=(tgt_ext == "jpg"))
            temporales.extend(tmps)
            cmd = ["ffmpeg", "-y", "-i", entrada]
            # GIF/WebP animados: un solo cuadro para formatos de una sola imagen
            if tgt_ext in _IMG_SALIDA_UN_CUADRO:
                cmd.extend(["-frames:v", "1"])
            # Calidad estándar alta para conversiones
            if tgt_ext == "jpg": cmd.extend(["-q:v", "2"])
            elif tgt_ext == "webp": cmd.extend(_img_opciones_webp(source_path) + ["-q:v", "80"])
            elif tgt_ext == "png": cmd.extend(["-compression_level", "3"])
            elif tgt_ext == "jxl": cmd.extend(JXL_FFMPEG)
            elif tgt_ext == "gif": cmd.extend(GIF_FFMPEG)

            cmd.append(out_path)

        # --- CASO 2: COMPRIMIR (NIVELES) ---
        else:
            level = op.nivel
            fmt_choice = op.formato_comp

            # ── MODO ESPECIAL: Solo escalar resolución al 50% ──────────────
            if level == "Solo Reducir Resolución (50%)":
                src_ext = os.path.splitext(origen)[1].lower()

                # Seguridad: omitir .ico (quedarían inservibles a 16x8)
                if src_ext == ".ico":
                    return False, "⏭️ OMITIDO (.ico no se puede escalar)"

                ext = src_ext.replace(".", "") or "jpg"
                # HEIC/SVG/PSD no se pueden volver a escribir: JPG (fotos) o PNG
                if src_ext in _IMG_SIN_REESCRITURA:
                    ext = _IMG_SIN_REESCRITURA[src_ext]
                    nota_salida = f" (guardado como {ext.upper()}: {src_ext[1:].upper()} no se puede reescribir)"
                folder = op.destino.carpeta_para(origen)
                ctx.salida(folder)

                stem = os.path.splitext(os.path.basename(origen))[0]
                out_path = _ruta_libre(ctx, os.path.join(folder, f"{stem}_mini50.{ext}"))

                entrada, tmps = _img_entrada_ffmpeg(
                    source_path, opaco=(ext in ("jpg", "jpeg", "bmp")), con_filtro=True)
                temporales.extend(tmps)
                cmd = ["ffmpeg", "-y", "-i", entrada, "-vf", "scale=iw/2:-1:flags=lanczos"]
                if ext in _IMG_SALIDA_UN_CUADRO:
                    cmd.extend(["-frames:v", "1"])
                if ext in ("jpg", "jpeg"):
                    cmd.extend(["-q:v", "2"])
                elif ext == "webp":
                    cmd.extend(_img_opciones_webp(source_path))
                elif ext == "jxl":
                    cmd.extend(JXL_FFMPEG)
                cmd.append(out_path)

            # ── MODOS NORMALES: conversión lossy garantizada (JPG o WEBP) ──
            else:
                # Formato de salida — siempre JPG o WEBP (lossy real)
                ext = "avif" if "AVIF" in fmt_choice else ("webp" if "WEBP" in fmt_choice else "jpg")

                folder = op.destino.carpeta_para(origen)
                ctx.salida(folder)

                stem = os.path.splitext(os.path.basename(origen))[0]
                out_path = _ruta_libre(ctx, os.path.join(folder, f"{stem}_mini.{ext}"))

                # AVIF: con Pillow (misma escala de niveles; Extrema también va a la mitad de medidas)
                if ext == "avif":
                    if not ctx.cortar:
                        ctx.estado("Procesando...", "yellow")
                    _a_avif(source_path, out_path, _CALIDAD_AVIF.get(level, 55), mitad=(level == "Extrema (Web/Email)"))
                    if ctx.saltar:
                        os.remove(out_path)
                        return False, "CANCELADO"
                    _avisar_resultado(ctx, origen, out_path)
                    return True, " ✅ COMPLETADO "

                entrada, tmps = _img_entrada_ffmpeg(
                    source_path, opaco=(ext == "jpg"), con_filtro=(level == "Extrema (Web/Email)"))
                temporales.extend(tmps)
                cmd = ["ffmpeg", "-y", "-i", entrada]
                if ext == "jpg":
                    cmd.extend(["-frames:v", "1"])   # GIF/WebP animados -> un cuadro
                else:
                    cmd.extend(_img_opciones_webp(source_path))

                if level == "Ligera (Calidad Alta)":
                    if ext == "jpg":  cmd.extend(["-q:v", "5"])
                    elif ext == "webp": cmd.extend(["-q:v", "75"])

                elif level == "Equilibrado":
                    if ext == "jpg":  cmd.extend(["-q:v", "12"])
                    elif ext == "webp": cmd.extend(["-q:v", "50"])

                elif level == "Alta Compresión":
                    if ext == "jpg":  cmd.extend(["-q:v", "20"])
                    elif ext == "webp": cmd.extend(["-q:v", "30"])

                elif level == "Extrema (Web/Email)":
                    cmd.extend(["-vf", "scale=iw/2:-1:flags=lanczos"])
                    if ext == "jpg":  cmd.extend(["-q:v", "28"])
                    elif ext == "webp": cmd.extend(["-q:v", "15"])

                cmd.append(out_path)

        # --- EJECUCIÓN COMÚN --- (este método corre en el hilo del lote)
        if not ctx.cortar:
            ctx.estado("Procesando...", "yellow")
        if not ctx.extra.get("paralelo"):     # en paralelo la barra es del lote
            ctx.progreso(0.5)

        # encoding='utf-8' + errors='ignore': sin crasheos con tildes/ñ en la salida de FFmpeg
        res = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            startupinfo=get_startup_info(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            text=True,
            encoding='utf-8',
            errors='ignore'
        )

        if ctx.saltar:
            if os.path.exists(out_path):
                try: os.remove(out_path)
                except: pass
            return False, "CANCELADO"

        if res.returncode == 0:
            _avisar_resultado(ctx, origen, out_path)
            return True, " ✅ COMPLETADO " + nota_salida
        else:
            if os.path.exists(out_path):
                os.remove(out_path)         # lo que haya quedado a medias no sirve
            return False, "ERROR FFMPEG"

    except Exception as e: 
        if out_path and os.path.exists(out_path):
            try: os.remove(out_path)
            except: pass
        return False, str(e)
    finally:
        _img_borrar_temporales(temporales)
