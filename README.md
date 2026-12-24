<p align="center">
  <img src="imgtype/logo.png" alt="DEUS MACHINA | TOOLS" width="420">
</p>

<h1 align="center">DEUS MACHINA | TOOLS v4.0</h1>

<p align="center">
  Aplicación de escritorio (Windows) para procesar medios en local: video, audio, imágenes,
  PDF, OCR, transcripción con IA, descargas y metadatos.<br>
  <b>Software libre bajo licencia GNU AGPL-3.0</b>
</p>

<p align="center">
  <img src="docs/captura_inicio.png" alt="Pantalla de inicio de DEUS MACHINA | TOOLS, con todas sus herramientas" width="900">
</p>

---

## Descarga / Download

**Código fuente / Source code:** este repositorio

**Instalador / Installer (~1.7 GB):**

- **[GitHub Releases](https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS/releases/latest)**

---

## Qué hace

| Módulo | Para qué sirve |
|---|---|
| **Video** | Convertir y comprimir con detección real de NVENC/NVDEC (H.264, H.265, AV1, 10 bits), niveles de calidad por códec, extracción de audio, varias pistas de audio y subtítulos (eliges cuáles conservar) |
| **Audio** | Conversión entre MP3, M4A, OPUS, WAV, FLAC… con perfiles de calidad |
| **Imágenes** | Convertir, comprimir y quitar fondo (rembg, con BiRefNet o u2net). SVG, HEIC, PSD e ICO multiescala |
| **PDF** | Comprimir (Ghostscript), unir, dividir, PDF ⇄ imágenes con control de DPI |
| **OCR** | Extraer texto con PaddleOCR (GPU/CPU) o RapidOCR; decide página por página si el texto se extrae directo o se lee con IA |
| **Transcripción** | faster-whisper: archivos, YouTube / Spotify → texto y en vivo, con selector de idioma y modo multilingüe; subtítulos de videos y letras de canciones (solas o con tiempos) sin IA |
| **Descargas** | YouTube y Spotify (yt-dlp / spotDL), cola de 3 a la vez para YouTube (Spotify va aparte), metadatos, carátulas, códec preferido, pista de audio (doblajes), subtítulos dentro del video y letras de YouTube Music |
| **Renombrador** | Renombrado masivo con vista previa y deshacer del último lote |
| **Metadata Lab** | Leer, editar, limpiar y verificar metadatos de imágenes, audio, video, PDF y Office |

Varios módulos pueden trabajar **a la vez**; los que cargan modelos de IA se turnan solos para no saturar la memoria, y un botón (en el menú, Transcripción, OCR y Quitar fondo) libera el modelo cargado cuando termina lo que está en curso.

Desde la 4.0 la interfaz está hecha con **PySide6 (Qt)**: barra lateral siempre visible, ventana redimensionable que se adapta a 1080p, 1440p y 4K (al 100, 125 o 150 % de Windows), 19 temas claros y oscuros que tiñen toda la interfaz, puedes soltar archivos o carpetas en cualquier parte y hay páginas de **Actividad** (lo que está haciendo la app, de todos los módulos) y **Ajustes**.

La app **busca actualizaciones** sola (como máximo una vez al día) y puede instalarlas en modo silencioso o normal, comprobando antes la huella SHA-256 y la firma digital del instalador.

Detalle completo de cambios: **[CHANGELOG](imgtype/CHANGELOG.md)** · Documentación de usuario: **[README de la app](imgtype/README.md)**

---

## Requisitos

- Windows 10/11 de 64 bits
- Python **3.13** (3.13.17 o posterior; solo para compilar desde el código fuente). Python 3.14 todavía no sirve: PaddlePaddle no publica versión para 3.14 en Windows
- GPU NVIDIA opcional: acelera transcripción y OCR (para OCR en GPU se necesita **Turing / RTX 20xx o posterior** y driver compatible con CUDA 12.9)
- FFmpeg y Ghostscript (se descargan aparte, ver abajo)

---

## Compilar desde el código fuente

Guía paso a paso: **[docs/COMPILAR.md](docs/COMPILAR.md)**

Resumen rápido:

```bat
:: 1) Descargar FFmpeg y Ghostscript y dejarlos en:
::    tools\ffmpeg\bin\ffmpeg.exe   y   tools\ghostscript\bin\gswin64c.exe

:: 2) Todo en un paso: crea el entorno si falta (Python 3.13), compila y deja
::    Instalador\DEUS_MACHINA_TOOLS listo para Inno Setup (con tools y documentos)
bats\compilar_dmt.bat

:: O por partes:
bats\crear_venv_dmt.bat
build_env_DMT\Scripts\python.exe Deus_machina_tools.py
build_env_DMT\Scripts\python.exe apoyo\build_pyinstaller.py
```

La versión se escribe una sola vez, en `__version__ = "…"` de `deus_machina\__init__.py`: `apoyo\build_pyinstaller.py` la pone en los metadatos del `.exe` y el script de Inno Setup la lee del `.exe`.

---

## Qué hay en este repositorio

| Archivo / carpeta | Para qué es |
|---|---|
| `Deus_machina_tools.py` | El lanzador: lo que se ejecuta y se compila |
| `deus_machina/nucleo/` | Rutas, configuración, GPU, FFmpeg, procesos, actualizador (sin Qt) |
| `deus_machina/servicios/` | Lo que hace cada herramienta: video, audio, imagen, PDF, OCR, transcripción, metadatos, descargas (sin Qt) |
| `deus_machina/ui/` | La interfaz en PySide6: ventana, páginas, diálogos, widgets y temas |
| `tests/` | Pruebas con pytest y pytest-qt (las que necesitan archivos de muestra se saltan solas) |
| `bats/compilar_dmt.bat` | Compilación completa: entorno (si falta), PyInstaller y carpeta del instalador con `tools` y documentos |
| `bats/crear_venv_dmt.bat` | Crea (o rehace) el entorno virtual `build_env_DMT` con el stack CUDA 12.9 |
| `textos/requirements.txt` · `constraints.txt` | Dependencias exactas y versiones fijadas |
| `textos/requirements-dev.txt` | Lo que hace falta solo para correr las pruebas |
| `textos/cuda_necesarias.txt` | Lista de DLL de NVIDIA que la app necesita y que se empaquetan |
| `apoyo/build_pyinstaller.py` | Compila el ejecutable con PyInstaller (la versión sale del código) |
| `imgtype/` | Recursos de la app (icono, logo, fuentes, iconos) y documentación que la app muestra: README, CHANGELOG, LICENSE, LICENSE-EXCEPTION, EULA y THIRD_PARTY_NOTICES |
| `docs/COMPILAR.md` | Guía de compilación |
| `LICENSE` | Texto completo de la GNU AGPL-3.0 |
| `LICENSE-EXCEPTION.txt` | Permiso adicional (sección 7) para combinar el programa con CUDA/cuDNN |

No se incluyen en el repositorio (se obtienen aparte): el entorno `build_env_DMT`, la carpeta `tools` (FFmpeg, Ghostscript, modelos de OCR) ni los modelos de IA, que se descargan solos la primera vez que se usan.

---

## Licencia

DEUS MACHINA | TOOLS es **software libre** bajo la **GNU Affero General Public License v3 (AGPL-3.0) o posterior**. Ver [LICENSE](LICENSE), el permiso adicional en [LICENSE-EXCEPTION.txt](LICENSE-EXCEPTION.txt) y el resumen en [imgtype/EULA.txt](imgtype/EULA.txt).

La aplicación enlaza **PyMuPDF (fitz)**, publicado bajo AGPL-3.0, dentro de su propio proceso: por eso todo el programa se publica bajo la misma licencia. **FFmpeg** (GPL v3) y **Ghostscript** (AGPL v3) se usan como programas externos independientes (mera agregación). **PySide6 / Qt** (LGPLv3) va sin modificar y como bibliotecas separadas en la carpeta del programa.

Los textos completos de todas las licencias de terceros están en [imgtype/THIRD_PARTY_NOTICES.txt](imgtype/THIRD_PARTY_NOTICES.txt).

### Componentes de NVIDIA

Versiones exactas que se distribuyen con la aplicación:

| Componente | Versión | Archivos |
|---|---|---|
| CUDA | 12.9.79 | `cublas64_12.dll`, `cublasLt64_12.dll`, `cudart64_12.dll` |
| cuDNN | 9.10.2.21 | `cudnn64_9.dll`, `cudnn_adv64_9.dll`, `cudnn_cnn64_9.dll`, `cudnn_engines_precompiled64_9.dll`, `cudnn_engines_runtime_compiled64_9.dll`, `cudnn_graph64_9.dll`, `cudnn_heuristic64_9.dll`, `cudnn_ops64_9.dll` |

> "La distribución de estas bibliotecas se realiza exclusivamente en calidad de componentes redistribuibles autorizados por los términos de licencia de NVIDIA aplicables a la versión correspondiente de CUDA/cuDNN. Dichos componentes permanecen sujetos a sus respectivas licencias de NVIDIA y no forman parte de la licencia AGPLv3 aplicable al código original de DEUS MACHINA | TOOLS."

> "These libraries are distributed solely as redistributable components authorized by the NVIDIA license terms applicable to the corresponding CUDA/cuDNN version. Such components remain subject to their respective NVIDIA licenses and are not part of the AGPLv3 license applicable to the original DEUS MACHINA | TOOLS code."

El archivo [LICENSE-EXCEPTION.txt](LICENSE-EXCEPTION.txt) recoge el **permiso adicional conforme a la sección 7 de la AGPL v3**: autoriza enlazar, combinar y distribuir el programa junto a esas bibliotecas y, a la vez, reconoce expresamente que **NVIDIA Corporation conserva el control y la titularidad de la licencia de CUDA y cuDNN**.

---

## In English

**DEUS MACHINA | TOOLS v4.0** is a Windows desktop app for local media processing: video and audio conversion, image tools (including background removal), PDF utilities, OCR (PaddleOCR / RapidOCR), AI transcription (faster-whisper), YouTube/Spotify downloading, batch renaming and a metadata lab. Everything runs locally; no telemetry. It checks GitHub for updates at most once a day and verifies the installer's SHA-256 hash and digital signature before installing. Since 4.0 the interface is built with PySide6 (Qt), with 19 light and dark themes and a layout that adapts to 1080p, 1440p and 4K, and the code is a package (`deus_machina/`) instead of a single file.

- **Source code:** this repository
- **Installer (~1.7 GB):** [GitHub Releases](https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS/releases/latest)
- **Build from source:** see [docs/COMPILAR.md](docs/COMPILAR.md) — Python 3.13 (3.13.17 or later; not 3.14 yet, PaddlePaddle has no Windows build for it), then `bats\compilar_dmt.bat`
- **License:** GNU AGPL-3.0 or later — the app links PyMuPDF (AGPL-3.0) in-process, so the whole work is AGPL. An [additional permission under section 7](LICENSE-EXCEPTION.txt) covers combining the program with NVIDIA's CUDA/cuDNN runtimes, which remain under NVIDIA's own licenses. Full third-party license texts in [imgtype/THIRD_PARTY_NOTICES.txt](imgtype/THIRD_PARTY_NOTICES.txt).

---

## Autor

**Kevin González (DoMiNaTh0R)** — [soporte y consultas / support and inquiries](https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS/issues)

© 2026 Kevin González. Publicado bajo GNU AGPL-3.0.
