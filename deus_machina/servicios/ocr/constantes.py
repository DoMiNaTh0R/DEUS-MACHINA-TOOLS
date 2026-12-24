# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Constantes del OCR."""


# ==============================================================================
#  MOTOR OCR: PaddleOCR (GPU / CPU) + RapidOCR (CPU)
# ==============================================================================
OCR_MODELO_DET = "PP-OCRv6_medium_det"


OCR_MODELO_REC = "PP-OCRv6_medium_rec"


# Lado mayor para la DETECCIÓN en Paddle CPU. El propio pipeline de PaddleX solo
# reduce (proporcional) si la imagen lo supera; nunca amplía. El reconocimiento
# siempre recorta de la imagen original. (960 perdía precisión; 1920 quedaba corto
# en fotos grandes frente a GPU, que trabaja a resolución completa hasta 4000 px.)
OCR_LIMITE_CPU = 2560


OCR_CC_MINIMA = (7, 5)         # PaddlePaddle cu129 esta compilado para Turing (7.5) o posterior


OCR_CUDA_MINIMA = (12, 0)      # driver más viejo: CUDA 12.9 ni siquiera detecta la GPU


OCR_NOMBRES = {
    "paddle_gpu": "PaddleOCR GPU",
    "paddle_cpu": "PaddleOCR CPU",
    "rapid_cpu":  "RapidOCR CPU",
}


# Tarjetas del selector de motor: (clave, título, descripción)
OCR_TARJETAS = (
    ("paddle_gpu", "PaddleOCR · GPU", "Máxima precisión, rápido"),
    ("paddle_cpu", "PaddleOCR · CPU", "Máxima precisión, lento"),
    ("rapid_cpu",  "RapidOCR · CPU",  "Rápido y ligero"),
)


# Color del estado bajo la barra en cada fase del trabajo.
# "descargando" y "copiando" son variantes de "cargando" (el motor baja o copia sus modelos).
OCR_FASES = {
    "inactivo":    None,
    "esperando":   "#d4ac0d",
    "preparando":  "#3498db",
    "cargando":    "#4dd0e1",
    "descargando": "#e67e22",
    "copiando":    "#3498db",
    "escaneando":  "#2cc985",
    "nativo":      "#27ae60",
    "ordenando":   "#f0b27a",
    "guardando":   "#f0b27a",
    "saltando":    "#f39c12",
    "saltado":     "#f39c12",
    "error":       "#e74c3c",
    "con_errores": "#f39c12",
    "listo":       "#2cc985",
}


# PDF: cada página se decide por separado. Con al menos estos caracteres de texto
# real se extrae directo; si no (página escaneada), se lee con el motor OCR.
OCR_MIN_CHARS_PAGINA = 50


# Resolución a la que se rasterizan las páginas escaneadas de un PDF para el OCR.
# 200 DPI es el punto óptimo medido (A4 escaneadas a 200/300 DPI, texto de 6 a
# 12 pt): PaddleOCR queda en ~0 % de error, igual que a 300 DPI pero ~45 % más
# rápido; a 144 DPI se pierden letras en texto de 8 pt o menos. RapidOCR reduce
# por dentro a ~2000 px de lado, así que más de ~170 DPI no le cambia nada.
OCR_DPI_PDF = 200


class _OcrSinMotor(Exception):
    """No se pudo cargar ningún motor OCR (el aviso al usuario ya se mostró)."""
