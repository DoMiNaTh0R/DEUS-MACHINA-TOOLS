"""Extractor de texto: la decisión por página, el motor con su respaldo y el flujo de la página."""
import glob
import os
import subprocess
import sys
import threading

import pytest

from deus_machina.nucleo.carga import fitz
from deus_machina.servicios.lotes import Destino
from deus_machina.servicios.ocr import extraer as ocr

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # ninguna ventana en pantalla

PDF_TEXTO = "documento con texto.pdf"
IMAGEN = "imagen_con_texto.png"
TEXTO_LARGO = "Esta pagina trae texto real, de sobra para no pasar por el motor de OCR. " * 4


class MotorFalso:
    """En lugar del proceso del motor: anota lo que le piden y falla cuando se le indica."""

    def __init__(self):
        self.modo = None
        self.gpu_fallida = False
        self.on_estado = None
        self.cargas = []
        self.imagenes = []
        self.no_cargan = set()
        self.no_predicen = set()
        self.al_predecir = None

    def esta_listo(self, modo):
        return self.modo == modo

    def asegurar(self, modo, **_):
        self.cargas.append(modo)
        if modo in self.no_cargan:
            raise RuntimeError(f"{modo} no carga")
        self.modo = modo

    def predecir(self, img, cajas=False):
        if self.modo in self.no_predicen:
            raise RuntimeError("sin VRAM")
        self.imagenes.append(img)
        if self.al_predecir:
            self.al_predecir(len(self.imagenes))
        texto = f"Leido con {self.modo}"
        return [(texto, [[10, 10], [300, 10], [300, 30], [10, 30]], [], 0.99)] if cajas else [texto]

    def vaciar_cache(self):
        pass

    def cerrar(self):
        pass


@pytest.fixture
def motor(monkeypatch):
    falso = MotorFalso()
    monkeypatch.setattr(ocr, "motor", falso)
    return falso


@pytest.fixture
def pdf(tmp_path, muestra):
    """PDF de prueba: 't' es una página con texto real, 'e' una escaneada (solo imagen)."""
    def _crear(paginas, nombre="prueba.pdf"):
        ruta = tmp_path / nombre
        with fitz.open() as doc:
            for tipo in paginas:
                pagina = doc.new_page()
                if tipo == "t":
                    pagina.insert_textbox(fitz.Rect(40, 40, 560, 400), TEXTO_LARGO)
                else:
                    pagina.insert_image(fitz.Rect(40, 40, 400, 400), filename=muestra("imagen.jpg"))
            doc.save(ruta)
        return str(ruta)
    return _crear


def leer(ruta, sufijo):
    encontrados = glob.glob(glob.escape(os.path.splitext(ruta)[0]) + sufijo)
    assert len(encontrados) == 1, encontrados
    with open(encontrados[0], encoding="utf-8") as f:
        return f.read()


def salidas(ruta):
    return glob.glob(os.path.join(glob.escape(os.path.dirname(ruta)), "*.txt"))


# --- qué se hace con cada página -----------------------------------------------------
def test_pdf_con_texto_no_carga_el_motor(motor, copia, ctx):
    ruta = copia(PDF_TEXTO)
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
    assert ok and "Nativo PyMuPDF" in msg
    assert motor.cargas == [] and motor.imagenes == []
    texto = leer(ruta, "_OCR_Nativo.txt")
    assert "--- Página 1 ---" in texto
    assert "Generado por DEUS MACHINA | TOOLS" in texto and "Extracción Directa" in texto


def test_pdf_mixto_lee_con_ia_solo_las_escaneadas(motor, pdf, ctx):
    ruta = pdf("tet")
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
    assert ok and "Nativo + RapidOCR CPU" in msg
    assert motor.cargas == ["rapid_cpu"] and len(motor.imagenes) == 1
    assert motor.imagenes[0].ndim == 3 and motor.imagenes[0].shape[2] == 3
    texto = leer(ruta, "_OCR_IA.txt")
    assert "Página 3" in texto and "Leido con rapid_cpu" in texto
    assert "Mixto: extracción directa (PyMuPDF) en 2 págs." in texto and "en 1 pág. escaneada" in texto


def test_imagen(motor, copia, ctx):
    ruta = copia(IMAGEN)
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(elegido="paddle_cpu"), ctx)
    assert ok and "PaddleOCR CPU" in msg
    assert "Inteligencia Artificial (PaddleOCR CPU, modelos PP-OCRv6)" in leer(ruta, "_OCR_IA.txt")


def test_png_con_transparencia_llega_en_tres_canales(motor, copia, ctx):
    ocr.extraer(copia("imagen_sin_fondo.png"), ocr.OpcionesOCR(), ctx)
    assert motor.imagenes[0].shape[2] == 3


def test_el_motor_se_carga_una_vez_por_archivo(motor, pdf, ctx):
    motor.modo = "rapid_cpu"
    ocr.extraer(pdf("ee"), ocr.OpcionesOCR(), ctx)
    assert motor.cargas == ["rapid_cpu"] and len(motor.imagenes) == 2


def test_no_pisa_una_salida_que_ya_existe(motor, copia, ctx):
    ruta = copia(PDF_TEXTO)
    ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
    ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
    assert len(salidas(ruta)) == 2


def test_destino_subcarpeta_y_otra(motor, copia, ctx, tmp_path):
    ruta = copia(PDF_TEXTO)
    ocr.extraer(ruta, ocr.OpcionesOCR(Destino("sub", "OCR_OUTPUT")), ctx)
    assert len(os.listdir(tmp_path / "OCR_OUTPUT")) == 1
    otra = tmp_path / "otra"
    otra.mkdir()
    ocr.extraer(ruta, ocr.OpcionesOCR(Destino("otra", "OCR_OUTPUT", str(otra))), ctx)
    assert len(os.listdir(otra)) == 1


def test_archivo_que_ya_no_existe(motor, ctx, tmp_path):
    assert ocr.extraer(str(tmp_path / "x.pdf"), ocr.OpcionesOCR(), ctx) == (False, "Archivo movido o no existe")


def test_pdf_danado_no_deja_salida(motor, ctx, tmp_path):
    ruta = tmp_path / "x.pdf"
    ruta.write_bytes(b"esto no es un pdf")
    ok, msg = ocr.extraer(str(ruta), ocr.OpcionesOCR(), ctx)
    assert not ok and msg.startswith("Error") and salidas(str(ruta)) == []


# --- SALTAR ---------------------------------------------------------------------------
def test_saltar_termina_la_pagina_y_no_guarda(motor, pdf, ctx):
    ruta = pdf("eee")
    motor.al_predecir = lambda _n: setattr(ctx.lote, "saltar", True)
    ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
    assert not ok and msg == "CANCELADO: se detuvo en la pág. 2 de 3"
    assert len(motor.imagenes) == 1 and salidas(ruta) == []


def test_saltar_en_la_ultima_pagina_tampoco_guarda(motor, pdf, ctx):
    ruta = pdf("e")
    motor.al_predecir = lambda _n: setattr(ctx.lote, "saltar", True)
    assert ocr.extraer(ruta, ocr.OpcionesOCR(), ctx) == (False, "CANCELADO")
    assert salidas(ruta) == []


def test_saltar_una_imagen_tampoco_guarda(motor, copia, ctx):
    ruta = copia(IMAGEN)
    motor.al_predecir = lambda _n: setattr(ctx.lote, "saltar", True)
    assert ocr.extraer(ruta, ocr.OpcionesOCR(), ctx) == (False, "CANCELADO")
    assert salidas(ruta) == []


# --- el motor de respaldo --------------------------------------------------------------
def test_si_paddle_gpu_no_carga_sigue_con_rapid(motor, copia, ctx):
    fallos = []
    motor.no_cargan = {"paddle_gpu"}
    op = ocr.OpcionesOCR(elegido="paddle_gpu", gpu_apta=True, al_fallback=fallos.append)
    ruta = copia(IMAGEN)
    ok, msg = ocr.extraer(ruta, op, ctx)
    assert ok and "RapidOCR CPU" in msg
    assert motor.cargas == ["paddle_gpu", "rapid_cpu"] and motor.gpu_fallida and len(fallos) == 1


def test_si_paddle_gpu_falla_a_media_pagina_la_repite_con_rapid(motor, pdf, ctx):
    fallos = []
    motor.no_predicen = {"paddle_gpu"}
    op = ocr.OpcionesOCR(elegido="paddle_gpu", gpu_apta=True, al_fallback=fallos.append)
    ruta = pdf("ee")
    ok, msg = ocr.extraer(ruta, op, ctx)
    assert ok and "RapidOCR CPU" in msg and "Paddle" not in msg
    assert len(motor.imagenes) == 2 and len(fallos) == 1
    assert "Leido con paddle_gpu" not in leer(ruta, "_OCR_IA.txt")


def test_el_archivo_siguiente_ya_no_reintenta_la_gpu(motor, copia, ctx):
    motor.gpu_fallida = True
    op = ocr.OpcionesOCR(elegido="paddle_gpu", gpu_apta=True)
    ocr.extraer(copia(IMAGEN), op, ctx)
    assert motor.cargas == ["rapid_cpu"]


def test_paddle_cpu_que_falla_no_cambia_de_motor(motor, copia, ctx):
    motor.no_predicen = {"paddle_cpu"}
    ok, msg = ocr.extraer(copia(IMAGEN), ocr.OpcionesOCR(elegido="paddle_cpu"), ctx)
    assert not ok and "sin VRAM" in msg and motor.cargas == ["paddle_cpu"]


def test_sin_ningun_motor(motor, copia, ctx):
    avisos = []
    motor.no_cargan = {"paddle_gpu", "rapid_cpu"}
    op = ocr.OpcionesOCR(elegido="paddle_gpu", gpu_apta=True, al_sin_motor=lambda n, m: avisos.append((n, m)))
    ruta = copia(IMAGEN)
    assert ocr.extraer(ruta, op, ctx) == (False, "Error Carga Motor OCR")
    assert avisos == [("RapidOCR CPU", "rapid_cpu no carga")] and salidas(ruta) == []


@pytest.mark.parametrize("elegido,apta,fallida,esperado", [
    ("paddle_gpu", True, False, "paddle_gpu"),
    ("paddle_gpu", False, False, "paddle_cpu"),
    ("paddle_gpu", True, True, "rapid_cpu"),
    ("paddle_cpu", False, True, "paddle_cpu"),
    ("rapid_cpu", True, False, "rapid_cpu"),
    ("otro", True, False, "rapid_cpu"),
])
def test_modo_objetivo(motor, elegido, apta, fallida, esperado):
    motor.gpu_fallida = fallida
    assert ocr.modo_objetivo(elegido, apta) == esperado


@pytest.mark.parametrize("gpu,info,driver,apta,recomendada,texto", [
    ((True, "NVIDIA GEFORCE RTX 4060 (DETECTADA)", "#2cc985"), ("NVIDIA GeForce RTX 4060", (8, 9)), (12, 9), True, True, "RTX 4060 ✓"),
    ((True, "NVIDIA GEFORCE RTX 3060 (DETECTADA - Compatible)", "#f1c40f"), ("NVIDIA GeForce RTX 3060", (8, 6)), (12, 4), True, True, "RTX 3060 ✓"),
    ((True, "NVIDIA RTX A4000 (No probado - Manual)", "gray"), ("NVIDIA RTX A4000", (8, 6)), None, True, False, "RTX A4000 · sin garantía"),
    ((True, "NVIDIA GEFORCE GTX 1060 (Legacy - Manual)", "#c92c2c"), ("NVIDIA GeForce GTX 1060", (6, 1)), (12, 9), False, False, "GPU sin soporte (CC 6.1)"),
    ((True, "NVIDIA GEFORCE RTX 2060 (DETECTADA - Compatible)", "#f1c40f"), ("NVIDIA GeForce RTX 2060", (7, 5)), (11, 8), False, False, "Driver de NVIDIA muy antiguo"),
    ((False, "NO DETECTADA (Probablemente AMD/Intel o Drivers faltantes)", "#c92c2c"), (None, None), None, False, False, "Sin GPU NVIDIA compatible"),
    ((False, "GEFORCE 940 (Antigua/No soportada)", "#c92c2c"), ("GeForce 940", (5, 0)), None, False, False, "GPU antigua (no soportada)"),
    ((False, "RARA (Genérica/No probada)", "gray"), ("Rara", None), None, False, False, "GPU no compatible"),
])
def test_evaluar_gpu(monkeypatch, gpu, info, driver, apta, recomendada, texto):
    monkeypatch.setattr(ocr, "analizar_gpu", lambda **_: gpu)
    monkeypatch.setattr(ocr, "_nvml_info", lambda: info)
    monkeypatch.setattr(ocr, "cuda_del_driver", lambda: driver)
    e = ocr.evaluar_gpu()
    assert (e.apta, e.recomendada) == (apta, recomendada)
    assert (e.linea[0] if e.apta else e.motivo) == texto


def test_detalle_de_la_fila(copia, pdf, muestra):
    assert "Con texto, extracción directa" in ocr.detalle_archivo(copia(PDF_TEXTO))
    assert ocr.detalle_archivo(pdf("e")) == "1 pág. · Escaneado, se lee con IA"
    assert ocr.detalle_archivo(muestra(IMAGEN)) == ""


def test_el_estado_de_cada_fase():
    assert ocr.estado_fase("escaneando", "pág 2/9") == ("Escaneando · pág 2/9", "#2cc985")
    assert ocr.estado_fase("cargando", "RapidOCR CPU")[0] == "Cargando RapidOCR CPU…"
    assert ocr.estado_fase("cargando", "Descargando modelos (1ª vez)…") == ("Descargando modelos (1ª vez)…", "#e67e22")
    assert ocr.estado_fase("saltando", "pagina")[0] == "Saltando al terminar esta página…"
    assert ocr.estado_fase("inactivo") == ("Listo", None)


# --- con el motor de verdad, en su proceso ---------------------------------------------
def _modulos_al_importar(modulo):
    """Lo que queda cargado en un proceso nuevo después de importar 'modulo'."""
    codigo = f"import sys; import {modulo}; print(' '.join(sorted(sys.modules)))"
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", codigo], cwd=raiz, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stderr
    return set(r.stdout.split())


def test_el_proceso_del_motor_no_carga_la_interfaz():
    cargados = _modulos_al_importar("deus_machina.servicios.ocr.motor")
    assert not {m for m in cargados if m.split(".")[0] in ("PySide6", "shiboken6", "numpy", "paddle", "rapidocr")}


def test_abrir_la_pagina_no_carga_librerias_pesadas():
    cargados = _modulos_al_importar("deus_machina.ui.paginas.ocr")
    assert "PySide6" in cargados
    assert not {m for m in cargados if m.split(".")[0] in ("numpy", "cv2", "pymupdf", "paddle", "rapidocr", "PIL")}


def test_rapidocr_de_verdad(copia, ctx):
    from deus_machina.servicios.ia import gestor_ia
    ruta = copia(IMAGEN)
    try:
        ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
        assert ok and "RapidOCR CPU" in msg, msg
        assert ocr.motor.esta_listo("rapid_cpu") and gestor_ia.cargado("ocr")
        texto = leer(ruta, "_OCR_IA.txt")
        assert "Book 6 First Day (Saturday)" in texto, texto
    finally:
        ocr.motor.descargar()
    assert not ocr.motor.esta_listo("rapid_cpu") and not gestor_ia.cargado("ocr")


def test_si_el_proceso_del_motor_muere_el_siguiente_archivo_lo_vuelve_a_cargar(copia, ctx):
    ruta = copia(IMAGEN)
    try:
        ocr.motor.asegurar("rapid_cpu")
        ocr.motor._proc.kill()
        ocr.motor._proc.join(5)
        assert not ocr.motor.esta_listo("rapid_cpu")
        ok, msg = ocr.extraer(ruta, ocr.OpcionesOCR(), ctx)
        assert ok and "RapidOCR CPU" in msg, msg
        assert "Book 6 First Day (Saturday)" in leer(ruta, "_OCR_IA.txt")
    finally:
        ocr.motor.descargar()


# --- la página, sin mostrar ventanas -------------------------------------------------
@pytest.fixture
def pagina(qtbot, qapp, monkeypatch, motor):
    from deus_machina.ui import puente
    from deus_machina.ui.paginas import base
    from deus_machina.ui.paginas import ocr as m
    from deus_machina.ui.tema import motor as tema
    puente.instalar()
    tema.instalar(qapp)
    p = m.Pagina(None)
    qtbot.addWidget(p)
    p.avisos = []
    p.reportes = []
    for nombre in ("advertir", "error"):
        monkeypatch.setattr(m, nombre, lambda _v, titulo, texto, n=nombre: p.avisos.append((n, titulo, texto)))
    monkeypatch.setattr(base, "mostrar_resumen", lambda _v, report, *_a: p.reportes.append(report))
    return p


def correr(pagina, qtbot, rutas):
    pagina.recibir_archivos(rutas)
    pagina.iniciar()
    assert pagina.lote is not None
    qtbot.waitUntil(lambda: pagina.lote is None, timeout=30000)


def test_empieza_con_rapid_y_elige_la_gpu_si_es_recomendada(pagina):
    assert pagina._elegido == "rapid_cpu"
    assert not pagina.tarjetas["paddle_gpu"].isEnabled() and pagina.tarjetas["paddle_gpu"].estado() == "Detectando GPU…"
    pagina._gpu_medida(ocr.EstadoGPU(True, True, ("RTX 4060 ✓", "#2cc985")))
    assert pagina._elegido == "paddle_gpu" and pagina.tarjetas["paddle_gpu"].seleccionada()
    assert pagina.tarjetas["paddle_gpu"].estado() == "RTX 4060 ✓"


def test_gpu_sin_garantia_se_puede_usar_pero_no_se_elige_sola(pagina):
    pagina._gpu_medida(ocr.EstadoGPU(True, False, ("A4000 · sin garantía", "#f1c40f")))
    assert pagina._elegido == "rapid_cpu" and pagina.tarjetas["paddle_gpu"].isEnabled()
    pagina._elegir("paddle_gpu")
    assert pagina._elegido == "paddle_gpu"


def test_sin_gpu_la_tarjeta_no_responde(pagina):
    pagina._gpu_medida(ocr.EstadoGPU(motivo="Sin GPU NVIDIA compatible"))
    pagina._elegir("paddle_gpu")
    assert pagina._elegido == "rapid_cpu" and not pagina.tarjetas["paddle_gpu"].isEnabled()
    assert pagina.tarjetas["paddle_gpu"].estado() == "Sin GPU NVIDIA compatible"


def test_respeta_lo_que_ya_se_eligio_si_la_gpu_tarda(pagina):
    pagina._elegir("paddle_cpu")
    pagina._gpu_medida(ocr.EstadoGPU(True, True, ("RTX 4060 ✓", "#2cc985")))
    assert pagina._elegido == "paddle_cpu"


def test_lote_con_reloj_y_detalle_del_motor(pagina, motor, qtbot, copia):
    pdf_texto, imagen = copia(PDF_TEXTO), copia(IMAGEN)
    correr(pagina, qtbot, [pdf_texto, imagen])
    assert pagina.panel.lbl_estado.text() == "COMPLETADO"
    assert pagina.panel.lbl_reloj.text().startswith("Total: ")
    assert pagina.panel.barra.value() == pagina.panel.barra.maximum()
    assert any("TXT (Motor: Nativo PyMuPDF)" in r for r in pagina.reportes[0])
    assert any("TXT (Motor: RapidOCR CPU)" in r for r in pagina.reportes[0])
    assert motor.cargas == ["rapid_cpu"]
    assert not pagina._bloqueado and pagina.lista.botones.isEnabled() and pagina.panel.btn_iniciar.isEnabled()


def test_con_errores_lo_dice_al_terminar(pagina, qtbot, copia, tmp_path):
    danado = tmp_path / "x.pdf"
    danado.write_bytes(b"no es pdf")
    correr(pagina, qtbot, [str(danado), copia(PDF_TEXTO)])
    assert pagina.panel.lbl_estado.text() == "Terminado con errores"
    assert sum("❌" in r for r in pagina.reportes[0]) == 1


def test_cambiar_la_lista_borra_lo_del_trabajo_anterior(pagina, qtbot, copia):
    correr(pagina, qtbot, [copia(PDF_TEXTO)])
    pagina.lista.limpiar()
    assert pagina.panel.lbl_estado.text() == "Listo" and pagina.panel.lbl_reloj.text() == "--:--:--"
    assert pagina.panel.barra.value() == 0 and not pagina.panel.lbl_contador.text()


def test_durante_el_trabajo_no_se_cambia_de_motor(pagina, qtbot, copia, motor):
    pagina._gpu_medida(ocr.EstadoGPU(True, False, ("X", "#f1c40f")))
    vistos = []

    def _mirar(_n):
        vistos.append((pagina._bloqueado, pagina.tarjetas["paddle_cpu"].isEnabled()))
    motor.al_predecir = _mirar
    correr(pagina, qtbot, [copia(IMAGEN)])
    assert vistos and vistos[0][0]
    assert pagina.tarjetas["paddle_cpu"].isEnabled()
    pagina.bloquear_opciones(True)
    pagina._elegir("paddle_cpu")
    assert pagina._elegido == "rapid_cpu" and not pagina.tarjetas["paddle_cpu"].isEnabled()
    assert pagina.tarjetas["rapid_cpu"].seleccionada()
    pagina.bloquear_opciones(False)


def test_saltar_a_media_pagina_avisa_y_el_reporte_lo_explica(pagina, qtbot, pdf, motor):
    textos = []

    def _saltar(_n):
        from deus_machina.ui.puente import en_ui_espera
        en_ui_espera(pagina.saltar)
        textos.append(pagina.panel.lbl_estado.text())
    motor.al_predecir = _saltar
    correr(pagina, qtbot, [pdf("eee")])
    assert textos == ["Saltando al terminar esta página…"]
    assert pagina.reportes[0] == ["prueba.pdf: SALTADO (se detuvo en la pág. 2 de 3)"]


def test_si_la_gpu_falla_cambia_de_tarjeta_y_se_puede_reintentar(pagina, qtbot, copia, motor):
    motor.no_cargan = {"paddle_gpu"}
    pagina._gpu_medida(ocr.EstadoGPU(True, True, ("RTX 4060 ✓", "#2cc985")))
    correr(pagina, qtbot, [copia(IMAGEN)])
    qtbot.waitUntil(lambda: bool(pagina.avisos), timeout=5000)
    assert pagina.avisos[0][:2] == ("advertir", "OCR: GPU no disponible")
    assert pagina._elegido == "rapid_cpu" and pagina.tarjetas["rapid_cpu"].seleccionada()
    assert pagina.tarjetas["paddle_gpu"].estado() == "Falló · clic para reintentar"
    pagina._elegir("paddle_gpu")
    assert pagina._elegido == "paddle_gpu" and not motor.gpu_fallida
    assert pagina.tarjetas["paddle_gpu"].estado() == "RTX 4060 ✓"


def test_sin_motor_lo_explica(pagina, qtbot, copia, motor):
    motor.no_cargan = {"rapid_cpu"}
    correr(pagina, qtbot, [copia(IMAGEN)])
    qtbot.waitUntil(lambda: bool(pagina.avisos), timeout=5000)
    assert pagina.avisos[0][0] == "error" and "No se pudo cargar RapidOCR CPU" in pagina.avisos[0][2]
    assert pagina.panel.lbl_estado.text() == "Terminado con errores"


def test_las_tarjetas_siguen_al_motor(pagina):
    pagina._al_motor("Motor: cargando…", "orange", "cargando", "rapid_cpu")
    assert pagina.tarjetas["rapid_cpu"].estado() == "Cargando…"
    pagina._al_motor("Motor: descargando modelos PP-OCRv6 en tools…", "#3498db", "aviso", "rapid_cpu")
    assert pagina.tarjetas["rapid_cpu"].estado() == "Descargando modelos…"
    pagina._al_motor("Motor: listo", "#2cc985", "listo", "rapid_cpu")
    assert pagina.tarjetas["rapid_cpu"].estado() == "En memoria ✓"
    pagina._al_motor("Motor: listo", "#2cc985", "listo", "paddle_cpu")
    assert pagina.tarjetas["rapid_cpu"].estado() == "" and pagina.tarjetas["paddle_cpu"].estado() == "En memoria ✓"
    pagina._al_motor("Motor: sin cargar", "gray", "descargado")
    assert pagina.tarjetas["paddle_cpu"].estado() == ""


def test_al_cargar_el_motor_el_estado_dice_que_descarga(pagina, qtbot, copia, motor):
    from deus_machina.ui.puente import en_ui_espera
    textos = []

    def _asegurar(modo, **_):
        motor.modo = modo
        en_ui_espera(pagina._al_motor, "Motor: descargando modelos…", "#3498db", "aviso", modo)
        textos.append(pagina.panel.lbl_estado.text())
    motor.asegurar = _asegurar
    correr(pagina, qtbot, [copia(IMAGEN)])
    assert textos == ["Descargando modelos (1ª vez)…"]


def test_espera_su_turno_si_otro_modulo_de_ia_esta_trabajando(pagina, qtbot, copia):
    from deus_machina.servicios.ia import carril_ia
    tomado, soltar = threading.Event(), threading.Event()

    def _otro():
        with carril_ia.turno("rembg", "Quitar fondo"):
            tomado.set()
            soltar.wait(20)

    hilo = threading.Thread(target=_otro, daemon=True)
    hilo.start()
    assert tomado.wait(5)
    try:
        pagina.recibir_archivos([copia(IMAGEN)])
        pagina.iniciar()
        qtbot.waitUntil(lambda: pagina.panel.lbl_estado.text() == "Esperando a que termine Quitar fondo…", timeout=5000)
    finally:
        soltar.set()
    qtbot.waitUntil(lambda: pagina.lote is None, timeout=15000)
    assert pagina.panel.lbl_estado.text() == "COMPLETADO"


def test_reporta_archivos_rechazados_sin_romperse(pagina):
    pagina.lista._rechazados(2)      # sin ventana visible el aviso solo se imprime


# --- todo el lote en un solo .txt -----------------------------------------------------
def test_unir_junta_el_lote_en_un_solo_txt(motor, pdf, copia, ctx, tmp_path):
    from deus_machina.servicios.archivo_unico import ArchivoUnico
    unir = ArchivoUnico("Texto unido OCR", ".txt", ["Generado por DEUS MACHINA | TOOLS"])
    op = ocr.OpcionesOCR(unir=unir)
    ruta_pdf, imagen = pdf("t"), copia(IMAGEN)
    assert ocr.extraer(ruta_pdf, op, ctx) == (True, " ✅ Agregado al TXT único (Motor: Nativo PyMuPDF)")
    ok, msg = ocr.extraer(imagen, op, ctx)
    assert ok and "TXT único" in msg
    assert [os.path.basename(r) for r in salidas(ruta_pdf)] == [os.path.basename(unir.ruta)]   # ningún .txt suelto
    texto = open(unir.ruta, encoding="utf-8").read()
    assert texto.startswith("Generado por DEUS MACHINA | TOOLS")
    assert "prueba.pdf  ·  Motor: Extracción Directa" in texto and "Esta pagina trae texto real" in texto
    assert os.path.basename(imagen) in texto and "Leido con rapid_cpu" in texto
    assert texto.index("prueba.pdf") < texto.index(os.path.basename(imagen)) and unir.partes == 2


def test_unir_un_archivo_saltado_no_agrega_nada(motor, pdf, ctx):
    from deus_machina.servicios.archivo_unico import ArchivoUnico
    unir = ArchivoUnico("Texto unido OCR")
    ctx.lote.saltar = True
    assert ocr.extraer(pdf("e"), ocr.OpcionesOCR(unir=unir), ctx)[0] is False
    assert unir.ruta is None


def test_la_casilla_se_recuerda_y_arma_el_lote_unido(pagina, motor, qtbot, copia, monkeypatch):
    from deus_machina.nucleo import config
    guardado = {}
    monkeypatch.setattr(config, "guardar", lambda **k: guardado.update(k))
    pagina.chk_unir.setChecked(True)
    assert guardado == {"ocr_unir": True}
    a, b = copia(PDF_TEXTO), copia(IMAGEN)
    correr(pagina, qtbot, [a, b])
    unidos = [r for r in salidas(a) if os.path.basename(r).startswith("Texto unido OCR")]
    assert len(salidas(a)) == 1 and len(unidos) == 1
    assert all("TXT único" in r for r in pagina.reportes[0]) and pagina.chk_unir.isEnabled()
