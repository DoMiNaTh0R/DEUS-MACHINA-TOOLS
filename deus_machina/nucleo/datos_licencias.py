# DEUS MACHINA | TOOLS - Copyright (C) 2026 Kevin González (DoMiNaTh0R)
# Licencia GNU AGPL v3 con permiso adicional: ver LICENSE y LICENSE-EXCEPTION.txt
"""Fichas de las librerías que muestra la ventana de Licencias."""


libs_by_group = {
            "Interfaz / GUI": [
                {
                    "key": "pyside6",
                    "name": "PySide6 (Qt for Python)",
                    "role": "Interfaz gráfica",
                    "license": "LGPLv3",
                    "desc": "La interfaz de la app: ventanas, listas, temas, arrastrar y soltar archivos e iconos SVG.",
                    "url": "https://www.qt.io/qt-for-python",
                    "legal": (
                        "Qt for Python y las bibliotecas de Qt se usan bajo LGPLv3. Van sin modificar y como archivos "
                        "separados en la carpeta del programa, así que pueden sustituirse por otra versión compatible."
                    ),
                    "modname": "PySide6",
                    "version": "6.12.1",
                },
                {
                    "key": "lucide",
                    "name": "Lucide",
                    "role": "Iconos",
                    "license": "ISC",
                    "desc": "Los trazos de los iconos de la interfaz, que la app dibuja en el color de cada módulo.",
                    "url": "https://lucide.dev",
                    "legal": "Software bajo licencia ISC. Permite uso comercial, modificación y distribución conservando el aviso de copyright.",
                    "modname": None,
                    "version": "Trazos SVG incluidos en la app",
                },
                {
                    "key": "pillow",
                    "name": "Pillow (PIL)",
                    "role": "Procesamiento de Imágenes",
                    "license": "PIL License / MIT",
                    "desc": "Abre, edita y convierte imágenes en el Convertidor de Imágenes, Quitar fondo, PDF y el Editor de Metadatos.",
                    "url": "https://python-pillow.github.io/",
                    "legal": "Proyecto bajo licencia PIL/MIT. Permite uso comercial, redistribución y modificación.",
                    "modname": "PIL",
                    "version": "13.0.0",
                }
            ],


            "IA / OCR / Audio": [
                {
                    "key": "cuda_runtime",
                    "name": "NVIDIA CUDA / cuDNN (runtime)",
                    "role": "Aceleración por GPU",
                    "license": "NVIDIA CUDA EULA / cuDNN SLA",
                    "desc": (
                        "Bibliotecas de NVIDIA que permiten usar la tarjeta gráfica en la "
                        "transcripción (Whisper) y en el OCR (PaddleOCR). DMT incluye solo las "
                        "necesarias: cuBLAS, cuDNN y el runtime de CUDA."
                    ),
                    "url": "https://developer.nvidia.com/cuda-toolkit",
                    "legal": (
                        "La distribución de estas bibliotecas se realiza exclusivamente en calidad de "
                        "componentes redistribuibles autorizados por los términos de licencia de NVIDIA "
                        "aplicables a la versión correspondiente de CUDA/cuDNN. Dichos componentes "
                        "permanecen sujetos a sus respectivas licencias de NVIDIA y no forman parte de "
                        "la licencia AGPLv3 aplicable al código original de DEUS MACHINA | TOOLS. "
                        "Se obtienen del paquete oficial de PyTorch 2.8.0+cu129."
                    ),
                    "gpu": "Requiere GPU NVIDIA (Turing o posterior) con driver compatible con CUDA 12.9.",
                    "modname": None,
                    "version": "CUDA 12.9 · cuDNN 9.10",
                }
                ,
                {
                    "key": "faster_whisper",
                    "name": "Faster-Whisper (CTranslate2 4.9.4)",
                    "role": "Motor de Speech-To-Text optimizado",
                    "license": "MIT",
                    "desc": (
                        "Implementación optimizada del modelo Whisper usando CTranslate2, "
                        "reducida en memoria y más rápida que Whisper estándar. "
                        "Puede ejecutarse en CPU multihilo y en GPU mediante CUDA."
                    ),
                    "url": "https://github.com/SYSTRAN/faster-whisper",
                    "legal": (
                        "Distribución con licencia MIT. Permite uso comercial sin restricciones "
                        "mientras se mantenga la atribución."
                    ),
                    "gpu": "Si tu sistema tiene CUDA configurado, faster-whisper lo usa automáticamente.",
                    "modname": "faster_whisper",
                    "version": "1.2.1", 
                }
                ,
                {
                    "key": "paddleocr",
                    "name": "PaddleOCR (PaddlePaddle + PaddleX)",
                    "role": "OCR de alta precision (motor principal en GPU)",
                    "license": "Apache 2.0",
                    "desc": (
                        "Sistema OCR de Baidu basado en PaddlePaddle. DEUS MACHINA usa los modelos "
                        "PP-OCRv6 medium (deteccion + reconocimiento), que vienen incluidos en "
                        "tools/paddleocr."
                    ),
                    "url": "https://github.com/PaddlePaddle/PaddleOCR",
                    "legal": (
                        "Apache License 2.0 (PaddleOCR, PaddlePaddle, PaddleX y modelos PP-OCR): uso comercial, "
                        "redistribucion y modificacion permitidos, con concesion de patente. "
                        "Requiere conservar avisos de copyright y licencia."
                    ),
                    "gpu": ("Usa CUDA 12.9 / cuDNN 9 (las mismas librerias que aporta PyTorch) en GPUs NVIDIA "
                            "Turing o posteriores. Versiones incluidas: PaddlePaddle GPU 3.3.1 y PaddleX 3.7.2. "
                            "Corre en un proceso aparte para no congelar la interfaz."),
                    "modname": "paddleocr",
                    "version": "3.7.0",
                }
                ,
                {
                    "key": "rapidocr",
                    "name": "RapidOCR",
                    "role": "OCR rapido en CPU (respaldo)",
                    "license": "Apache 2.0",
                    "desc": (
                        "OCR ligero basado en los modelos PP-OCR exportados a ONNX. Incluye sus modelos "
                        "PP-OCRv6 small, por lo que funciona sin descargas."
                    ),
                    "url": "https://github.com/RapidAI/RapidOCR",
                    "legal": (
                        "Apache License 2.0: uso comercial, redistribucion y modificacion permitidos. "
                        "Requiere conservar copyright."
                    ),
                    "gpu": "En DEUS MACHINA se ejecuta siempre en CPU mediante ONNX Runtime.",
                    "modname": "rapidocr",
                    "version": "3.10.1",
                }
                ,
                {
                    "key": "onnxruntime",
                    "name": "ONNX Runtime",
                    "role": "Motor de inferencia ONNX (RapidOCR, VAD de Whisper, rembg)",
                    "license": "MIT",
                    "desc": (
                        "Motor de inferencia multiplataforma de Microsoft para modelos ONNX. "
                        "Ejecuta RapidOCR, el detector de voz Silero de faster-whisper y rembg."
                    ),
                    "url": "https://onnxruntime.ai/",
                    "legal": "Licencia MIT: uso comercial sin restricciones manteniendo la atribucion.",
                    "gpu": "Se usa la edicion CPU.",
                    "modname": "onnxruntime",
                    "version": "1.32.0",
                }
                ,
                {
                    "key": "rembg",
                    "name": "rembg",
                    "role": "Quitar el fondo de imágenes",
                    "license": "MIT (modelos: BiRefNet MIT · U²-Net Apache 2.0)",
                    "desc": (
                        "Detecta el objeto principal de una foto y vuelve transparente todo lo demás. "
                        "Usa el modelo BiRefNet («Fino», el que viene elegido) o U²-Net («Rápido»); cada uno se "
                        "descarga una sola vez, la primera vez que se usa."
                    ),
                    "url": "https://github.com/danielgatis/rembg",
                    "legal": (
                        "rembg y el modelo BiRefNet se distribuyen con licencia MIT; el modelo U²-Net, con Apache 2.0. "
                        "Ambas permiten uso comercial conservando los avisos de copyright."
                    ),
                    "gpu": "En DEUS MACHINA se ejecuta en CPU mediante ONNX Runtime.",
                    "modname": "rembg",
                    "version": "2.0.93",
                }
                ,
            ],
            "Video / Descargas": [
                {
                    "key": "ffmpeg",
                    "name": "FFmpeg",
                    "role": "Framework multimedia para video y audio",
                    "license": "GPL v3",
                    "desc": (
                        "Herramienta multimedia usada para convertir, procesar y extraer audio y video, "
                        "además de cortar, unir y manejar formatos dentro de la aplicación."
                    ),
                    "url": "https://ffmpeg.org/",
                    "legal": (
                        "Software Libre bajo licencia GPL v3. Se integra como proceso externo (CLI) "
                        "sin vinculación dinámica (linking), cumpliendo el criterio de 'Mera Agregación'. "
                        "Se distribuye con su licencia y oferta de código fuente."
                    ),
                    "modname": None,
                    "version": "9.1-full_build-www.gyan.dev",
                }

                ,
                {
                    "key": "yt_dlp",
                    "name": "yt-dlp",
                    "role": "Descarga de video y audio",
                    "license": "Unlicense",
                    "desc": (
                        "Herramienta que permite descargar videos, audios y metadatos "
                        "desde plataformas en línea. Integrada al programa para obtener "
                        "contenidos multimedia en múltiples formatos."
                    ),
                    "url": "https://github.com/yt-dlp/yt-dlp",
                    "legal": (
                        "Distribuido bajo licencia Unlicense (dominio público). "
                        "Permite uso, modificación y redistribución sin restricciones."
                    ),
                    "modname": "yt_dlp",
                    "version": "Se actualiza dinámicamente...",
                }
                ,
                {
                    "key": "deno",
                    "name": "Deno",
                    "role": "Motor de JavaScript para yt-dlp",
                    "license": "MIT",
                    "desc": (
                        "Programa que ejecuta JavaScript fuera del navegador. YouTube exige resolver "
                        "pequeños retos en JavaScript antes de entregar los videos; yt-dlp usa Deno "
                        "para resolverlos. Se descarga la primera vez que hace falta y se mantiene "
                        "al día solo (con la firma SHA-256 que publica Deno verificada)."
                    ),
                    "url": "https://deno.com/",
                    "legal": (
                        "Licencia MIT: uso comercial, modificación y redistribución permitidos "
                        "conservando el aviso de copyright. Se usa como programa externo."
                    ),
                    "modname": None,
                    "version": "Última estable (descarga y actualización automáticas)",
                }
                ,
                {
                    "key": "yt_dlp_ejs",
                    "name": "yt-dlp-ejs",
                    "role": "Scripts de retos JavaScript de YouTube",
                    "license": "Unlicense + MIT + ISC",
                    "desc": (
                        "Complemento oficial de yt-dlp con los scripts que Deno ejecuta para "
                        "resolver los retos de YouTube."
                    ),
                    "url": "https://github.com/yt-dlp/ejs",
                    "legal": (
                        "El proyecto es Unlicense (dominio público); incluye las librerías meriyah (ISC) "
                        "y astring (MIT). Todas permiten uso comercial."
                    ),
                    "modname": "yt_dlp_ejs",
                    "version": "0.9.0",
                }
                ,
                {
                    "key": "curl_cffi",
                    "name": "curl_cffi",
                    "role": "Conexiones que imitan a un navegador",
                    "license": "MIT",
                    "desc": (
                        "Permite que yt-dlp se conecte como si fuera un navegador real. Algunos sitios "
                        "(por ejemplo TikTok) bloquean las descargas que no lo hacen."
                    ),
                    "url": "https://github.com/lexiforest/curl_cffi",
                    "legal": "Licencia MIT: uso comercial sin restricciones manteniendo la atribución.",
                    "modname": "curl_cffi",
                    "version": "0.17.1",
                }
                ,
                {
                    "key": "spotdl",
                    "name": "spotDL",
                    "role": "Descargas desde enlaces de Spotify",
                    "license": "MIT",
                    "desc": (
                        "Lee los datos de la canción, álbum o playlist en Spotify (título, artista, "
                        "carátula), busca cada canción en YouTube y la descarga con esos datos."
                    ),
                    "url": "https://github.com/spotDL/spotify-downloader",
                    "legal": "Licencia MIT: uso comercial, modificación y redistribución permitidos.",
                    "modname": "spotdl",
                    "version": "4.6.0",
                }
                ,
            ],
            "PDF / Documentos": [
                {
                    "key": "pymupdf",
                    "name": "PyMuPDF",
                    "role": "Motor PDF avanzado",
                    "license": "Dual: AGPL-3.0 / Artifex Commercial",
                    "desc": (
                        "Motor PDF basado en MuPDF. Permite extraer texto, renderizar páginas como imagen, "
                        "crear nuevos PDF desde imágenes y realizar operaciones como unir o dividir."
                    ),
                    "url": "https://pymupdf.readthedocs.io/",
                    "legal": (
                        "PyMuPDF se enlaza DIRECTAMENTE como librería dentro del proceso principal, "
                        "no es un programa aparte. Por eso DEUS MACHINA | TOOLS se publica bajo la "
                        "misma licencia AGPL-3.0, y su código fuente completo está disponible en "
                        "https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS."
                    ),
                    "modname": "pymupdf",
                    "version": "2.3",
                }
                ,
                {
                    "key": "pypdf",
                    "name": "pypdf",
                    "role": "Edición/gestión PDF básica",
                    "license": "BSD-3-Clause",
                    "desc": (
                        "Librería liviana para operaciones de estructura PDF. En DEUS MACHINA se usa "
                        "para extraer páginas (dividir PDF). Es la continuación oficial de PyPDF2, "
                        "que quedó abandonada."
                    ),
                    "url": "https://pypdf.readthedocs.io/",
                    "legal": (
                        "Licencia BSD de 3 cláusulas: uso comercial y privado permitido, "
                        "redistribución libre con atribución mínima."
                    ),
                    "modname": "pypdf",
                    "version": "7.4.2",
                }
                ,
                {
                    "key": "ghostscript",
                    "name": "Ghostscript",
                    "role": "Procesador de PDF y PostScript",
                    "license": "AGPL v3",
                    "desc": (
                        "Intérprete para el lenguaje PostScript y documentos PDF. "
                        "Esencial para tareas de manipulación de PDF, conversión a imágenes "
                        "y compresión de documentos."
                    ),
                    "url": "https://www.ghostscript.com/",
                    "legal": (
                        "Software bajo licencia AGPL v3. Se utiliza estrictamente como "
                        "herramienta externa de línea de comandos (gswin64c.exe) mediante "
                        "'subprocess', sin vinculación a librerías (DLL), constituyendo una "
                        "'Mera Agregación' para mantener la independencia del código fuente."
                    ),
                    "modname": "Ghostscript (Binario CLI)",
                    "version": "10.08.1"
                },
            ],
            "Metadatos / Office": [
                {
                    "key": "mutagen",
                    "name": "Mutagen",
                    "role": "Lectura y edición de metadatos de audio",
                    "license": "GPLv2+ or later",
                    "desc": "Librería para leer, escribir y modificar metadatos en archivos de audio (MP3, FLAC, OGG, etc.).",
                    "url": "https://mutagen.readthedocs.io/",
                    "legal": (
                        "Distribuido bajo GNU GPL v2 o posterior. Permite uso y modificación para uso privado. "
                        "La redistribución binaria o en código derivado exige conservar el texto completo de la licencia GPL."
                    ),
                    "modname": "mutagen",
                    "version": "1.48.1",
                },
                {
                    "key": "piexif",
                    "name": "piexif",
                    "role": "Manipulación de metadatos EXIF",
                    "license": "MIT",
                    "desc": "Herramienta ligera para leer/insertar/editar metadatos EXIF en imágenes JPEG y WebP.",
                    "url": "https://github.com/hMatoba/Piexif",
                    "legal": "Distribuido bajo licencia MIT. Permite uso comercial, modificación y redistribución conservando avisos de copyright.",
                    "modname": "piexif",
                    "version": "1.1.3",
                },
                {
                    "key": "openpyxl",
                    "name": "openpyxl",
                    "role": "Lectura y escritura de Excel (.xlsx)",
                    "license": "MIT",
                    "desc": "Librería para crear, leer y modificar archivos Excel en formato XLSX sin depender de Microsoft Office.",
                    "url": "https://openpyxl.readthedocs.io/",
                    "legal": "Distribuida bajo licencia MIT. Permite uso comercial, redistribución y modificación.",
                    "modname": "openpyxl",
                    "version": "3.1.5",
                },
                {
                    "key": "python-docx",
                    "name": "python-docx",
                    "role": "Generación y edición de documentos Word (.docx)",
                    "license": "MIT",
                    "desc": "Permite crear y modificar documentos Microsoft Word (texto, estilos, tablas, imágenes y estructura).",
                    "url": "https://python-docx.readthedocs.io/",
                    "legal": "Distribuida bajo licencia MIT. Permite uso comercial, modificación y redistribución.",
                    "modname": "docx",
                    "version": "1.2.0",
                },
                {
                    "key": "python-pptx",
                    "name": "python-pptx",
                    "role": "Creación y manipulación de presentaciones (.pptx)",
                    "license": "MIT",
                    "desc": "Librería para generar y editar presentaciones PowerPoint: diapositivas, texto, imágenes y layouts.",
                    "url": "https://python-pptx.readthedocs.io/",
                    "legal": "Distribuida bajo licencia MIT. Permite uso comercial, modificación y redistribución.",
                    "modname": "pptx",
                    "version": "1.0.2",
                },
            ],
            "Visión / Matemáticas": [
                {
                    "key": "opencv",
                    "name": "OpenCV (cv2)",
                    "role": "Visión por computadora",
                    "license": "Apache 2.0",
                    "desc": (
                        "Herramientas para análisis visual y tratamiento de imágenes."
                    ),
                    "url": "https://opencv.org/",
                    "legal": "Licencia Apache 2.0: uso comercial, redistribución y concesión de patente incluidas.",
                    "modname": "cv2",
                    "version": "4.10.0.84",
                },
                {
                    "key": "numpy",
                    "name": "NumPy",
                    "role": "Procesamiento numérico",
                    "license": "BSD-3-Clause",
                    "desc": (
                        "Matrices y operaciones matemáticas fundamentales."
                    ),
                    "url": "https://numpy.org/",
                    "legal": "Licencia BSD-3-Clause: uso comercial permitido.",
                    "modname": "numpy",
                    "version": "2.3.5",
                }
            ]

        }
