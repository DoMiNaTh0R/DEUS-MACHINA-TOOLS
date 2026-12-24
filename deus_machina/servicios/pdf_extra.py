# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Más herramientas PDF: sacar las imágenes que trae dentro y reparar archivos dañados."""
import os
import shutil
import subprocess
import tempfile

from deus_machina.nucleo.archivos import _plural_pag, _ruta_unica
from deus_machina.nucleo.carga import candado_pdf, fitz
from deus_machina.nucleo.ffmpeg import get_startup_info
from deus_machina.nucleo.procesos import _correr_cancelable
from deus_machina.servicios import pdf_rescate
from deus_machina.servicios.pdf import ErrorPDF, _Cortado, find_ghostscript, interpretar_paginas, revisar_pdf


def extraer_imagenes(pdf_path, destino, ctx, paginas=""):
    """
    Saca las imágenes que el PDF trae dentro, tal como están guardadas (sin volver a dibujar la página ni
    recomprimir): una foto JPG sale como el mismo JPG. paginas: "1-3, 5" o vacío para todas.
    Devuelve el mensaje final o lanza ErrorPDF.
    """
    total_doc = revisar_pdf(pdf_path)
    elegidas = interpretar_paginas(paginas, total_doc) if (paginas or "").strip() else list(range(total_doc))
    doc = None
    try:
        ctx.estado("Buscando imágenes...", "yellow")
        with candado_pdf:
            doc = fitz.open(pdf_path)
        folder = destino.carpeta_para(pdf_path)
        ctx.salida(folder)
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        vistas, guardadas = set(), 0
        for n, i in enumerate(elegidas, start=1):
            with candado_pdf:
                imagenes = doc.get_page_images(i, full=True)
            for datos in imagenes:
                xref, mascara = datos[0], datos[1]
                if xref in vistas:
                    continue                    # la misma imagen repetida en varias páginas (un logo) sale una vez
                vistas.add(xref)
                with candado_pdf:
                    try:
                        if mascara:             # con transparencia: se junta con su máscara y sale PNG
                            pix = fitz.Pixmap(fitz.Pixmap(doc, xref), fitz.Pixmap(doc, mascara))
                            contenido, ext = pix.tobytes("png"), "png"
                        else:
                            info = doc.extract_image(xref)
                            contenido, ext = info["image"], (info.get("ext") or "png").lower().replace("jpeg", "jpg")
                            if ext not in ("jpg", "jpeg", "png"):
                                # formatos que casi nada abre (JBIG2, JPX, CCITT): se pasan a PNG sin pérdida
                                pix = fitz.Pixmap(doc, xref)
                                if pix.colorspace and pix.colorspace.n > 3:
                                    pix = fitz.Pixmap(fitz.csRGB, pix)
                                contenido, ext = pix.tobytes("png"), "png"
                    except Exception as e:
                        print(f"[PDF] Imagen {xref} de la pág. {i + 1} no se pudo sacar: {e}")
                        continue
                guardadas += 1
                out_path = _ruta_unica(os.path.join(folder, f"{base_name}_pag{i + 1:03d}_img{guardadas:03d}.{ext}"))
                with open(out_path, "wb") as f:
                    f.write(contenido)
            ctx.estado(f"Buscando imágenes... (pág. {n}/{len(elegidas)})", "yellow")
            ctx.progreso(n / len(elegidas))
        if not guardadas:
            raise ErrorPDF("Este PDF no trae imágenes dentro (su contenido es texto o dibujo). "
                           "Usa «Páginas como imagen» para sacar cada hoja completa.")
        return f"¡Listo! {guardadas} {'imágenes sacadas' if guardadas != 1 else 'imagen sacada'} en su calidad original."
    finally:
        if doc is not None:
            try:
                with candado_pdf:
                    doc.close()
            except Exception:
                pass


# ------------------------------------------------------------------------------
#   Reparar
# ------------------------------------------------------------------------------
def _gs_reescribir(gs_exe, entrada, salida, debe_parar=None):
    """Ghostscript lee lo que pueda de un PDF dañado y lo escribe de nuevo. Devuelve True si dejó un archivo."""
    tmp_dir = tempfile.mkdtemp(prefix="gs_")          # rutas cortas: Ghostscript no abre las de más de 260 caracteres
    try:
        ent, sal = os.path.join(tmp_dir, "e.pdf"), os.path.join(tmp_dir, "s.pdf")
        shutil.copy2(entrada, ent)
        _correr_cancelable([gs_exe, "-sDEVICE=pdfwrite", "-dNOPAUSE", "-dQUIET", "-dBATCH", "-dSAFER",
                            "-dPDFSTOPONERROR=false", "-sOutputFile=" + sal, ent],
                           debe_parar=debe_parar, startupinfo=get_startup_info(),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           text=True, encoding="utf-8", errors="replace")
        if not os.path.isfile(sal) or os.path.getsize(sal) < 200:
            return False
        shutil.move(sal, salida)
        return True
    except Exception as e:
        if debe_parar and debe_parar():
            raise _Cortado() from e
        print(f"[PDF] Ghostscript no pudo reescribirlo: {e}")
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _paginas_legibles(ruta):
    """
    (páginas que se pueden abrir de verdad, cuántas de ellas traen algo: texto, imágenes o dibujos).
    (0, 0) si el archivo no sirve.
    """
    try:
        with candado_pdf, fitz.open(ruta) as doc:
            if doc.needs_pass:
                return 0, 0
            buenas = con_algo = 0
            for i in range(doc.page_count):
                try:
                    page = doc.load_page(i)
                    tiene = bool(page.get_text("text").strip() or page.get_images() or page.get_drawings())
                    buenas += 1
                    con_algo += tiene
                except Exception:
                    pass
            return buenas, con_algo
    except Exception:
        return 0, 0


def _imagen_a_pdf(ruta, ext, salida):
    """La foto que se llamaba .pdf, ahora dentro de un PDF de verdad (a 300 DPI, con todos sus píxeles)."""
    from deus_machina.servicios.imagen.base import img_open_any
    from deus_machina.servicios.pdf import _pdf_insertar_imagen
    tmp_dir = tempfile.mkdtemp(prefix="dmt_rep_")
    try:
        entrada = os.path.join(tmp_dir, "imagen" + ext)
        shutil.copy2(ruta, entrada)
        if ext not in (".jpg", ".png", ".gif", ".bmp", ".webp", ".tif"):      # HEIC, SVG, PSD, JXL...
            png = os.path.join(tmp_dir, "imagen_lista.png")
            img_open_any(entrada).save(png, compress_level=1)
            entrada = png
        with candado_pdf, fitz.open() as doc:
            _pdf_insertar_imagen(doc, entrada, {"a4": False, "dpi": 300})
            doc.save(salida, garbage=3, deflate=True)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _lista_pags(numeros):
    """'la pág. 3', 'las págs. 3, 5 y 8'."""
    textos = [str(n) for n in numeros[:8]] + ([f"otras {len(numeros) - 8}"] if len(numeros) > 8 else [])
    if len(textos) == 1:
        return f"la pág. {textos[0]}"
    return f"las págs. {', '.join(textos[:-1])} y {textos[-1]}"


def reparar(archivos, destino, ctx, convertir_imagenes=None):
    """
    Intenta recuperar PDF dañados (descargas cortadas, tabla interna rota). Primero con PyMuPDF, que
    reconstruye la tabla de objetos; si al archivo le falta el final, se buscan sus páginas una por una
    (pdf_rescate); y si nada de eso sirve, con Ghostscript. Crea <nombre>_reparado.pdf: el original no se toca.
    Lo que no es un PDF se dice (y qué es), sin crear nada; si son imágenes, convertir_imagenes([(nombre, "una imagen
    JPG"), ...]) decide si se pasan a PDF. Devuelve el reporte (una línea por archivo).
    """
    gs_exe = find_ghostscript()
    total = len(archivos)
    reporte = []
    que_son = {}
    for r in archivos:
        try:
            que_son[r] = pdf_rescate.que_es(r)
        except OSError:
            pass                            # ya no está o no se deja leer: se dice en su turno
    fotos = [(os.path.basename(r), texto) for r, (tipo, texto, _e) in que_son.items() if tipo == pdf_rescate.IMAGEN]
    pasar_fotos = bool(fotos and convertir_imagenes and convertir_imagenes(fotos))

    def cortar():
        return bool(getattr(ctx.lote, "cortar", False))

    for n, pdf_path in enumerate(archivos, start=1):
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        ctx.estado(f"Reparando… ({n}/{total})", "yellow")
        out_path = None
        try:
            if cortar():
                reporte.append(f"{base_name}: CANCELADO")
                continue
            if not os.path.exists(pdf_path):
                reporte.append(f"{base_name}: ❌ El archivo ya no existe")
                continue
            tipo, es, ext = que_son.get(pdf_path) or pdf_rescate.que_es(pdf_path)
            if tipo == pdf_rescate.OTRO and es:
                reporte.append(f"{base_name}: ❌ No es un PDF: es {es}. No hay nada que reparar")
                continue
            if tipo == pdf_rescate.IMAGEN and not pasar_fotos:
                reporte.append(f"{base_name}: ❌ No es un PDF: es {es} con el nombre cambiado. No se creó ninguna copia")
                continue
            folder = destino.carpeta_para(pdf_path)
            ctx.salida(folder)
            if tipo == pdf_rescate.IMAGEN:
                out_path = _ruta_unica(os.path.join(folder, f"{base_name}_convertido.pdf"))
                _imagen_a_pdf(pdf_path, ext, out_path)
                reporte.append(f"{base_name}: ✅  Era {es}: se convirtió a PDF ({os.path.basename(out_path)})")
                continue
            out_path = _ruta_unica(os.path.join(folder, f"{base_name}_reparado.pdf"))
            con, estaba_roto, hecho, malas, tenia, abiertas = "", True, False, [], 0, 0

            def _avance(f, n=n):
                ctx.progreso((n - 1 + f * 0.9) / total)
            try:
                with candado_pdf, fitz.open(pdf_path) as doc:
                    if doc.needs_pass:
                        reporte.append(f"{base_name}: ❌ Tiene contraseña: no está dañado, pide la clave para abrirse")
                        continue
                    abiertas = doc.page_count
                    if abiertas:
                        malas = pdf_rescate.danos(doc, _avance, cortar)
                        if cortar():
                            raise _Cortado()
                        estaba_roto = bool(doc.is_repaired)
                        doc.save(out_path, garbage=4, clean=True, deflate=True)
                        con, hecho = "PyMuPDF", True
            except _Cortado:
                raise
            except Exception as e:
                print(f"[PDF] PyMuPDF no pudo abrir {base_name}: {e}")
            if estaba_roto and not cortar():
                # ¿Hay más páginas en el archivo que las que quedaron en su lista? (la descarga cortada pierde la lista)
                aparte = out_path + ".tmp"
                try:
                    encontradas, de = pdf_rescate.guardar_rearmado(pdf_path, aparte)
                    # La lista de páginas puede haberse salvado y las páginas no: esas saldrían en blanco
                    if encontradas != abiertas and encontradas >= (_paginas_legibles(out_path)[1] if hecho else 0):
                        os.replace(aparte, out_path)
                        con, hecho, malas, tenia = "rescate", True, [], max(de, abiertas)
                except Exception as e:
                    print(f"[PDF] No se pudieron buscar las páginas de {base_name}: {e}")
                finally:
                    _quitar_archivo(aparte)
            if not hecho and gs_exe:
                hecho = _gs_reescribir(gs_exe, pdf_path, out_path, cortar)
                con = "Ghostscript"
            paginas, con_algo = _paginas_legibles(out_path) if hecho else (0, 0)
            if con == "Ghostscript" and not con_algo:
                paginas = 0         # de un archivo ilegible Ghostscript saca una hoja en blanco: eso no es rescatar nada
            if not paginas:
                _quitar_archivo(out_path)
                reporte.append(f"{base_name}: ❌ No se pudo recuperar ninguna página"
                               + ("" if gs_exe else " (sin Ghostscript no se pudo intentar el rescate)"))
            elif con == "rescate":
                faltan = f" de las {tenia} que tenía" if tenia > paginas else ""
                reporte.append(f"{base_name}: ✅  Al archivo le falta una parte: se rescat{'aron' if paginas != 1 else 'ó'} "
                               f"{_plural_pag(paginas)}{faltan}")
            elif estaba_roto:
                reporte.append(f"{base_name}: ✅  Reparado con {con}: {_plural_pag(paginas)} recuperada{'s' if paginas != 1 else ''}"
                               + (f"; hay partes que ya no se pueden leer en {_lista_pags(malas)}" if malas else ""))
            elif malas:
                reporte.append(f"{base_name}: ⚠️  Tiene partes dañadas que ya no se pueden leer en {_lista_pags(malas)}; se guardó "
                               f"una copia con todo lo demás ({_plural_pag(paginas)})")
            else:
                reporte.append(f"{base_name}: ✅  No tenía daños en su estructura; se guardó una copia limpia ({_plural_pag(paginas)})")
        except _Cortado:
            _quitar_archivo(out_path)
            reporte.append(f"{base_name}: CANCELADO")
        except Exception as e:
            _quitar_archivo(out_path)
            print(f"Error reparando PDF: {e}")
            reporte.append(f"{base_name}: ❌ Error: {str(e)[:80]}")
        finally:
            ctx.progreso(n / total)
    return reporte


def _quitar_archivo(ruta):
    try:
        if ruta and os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass
