# =============================================================================
#  DEUS MACHINA | TOOLS
#  Copyright (C) 2026  Kevin González (DoMiNaTh0R)
#
#  Este programa es software libre: puedes redistribuirlo y/o modificarlo bajo
#  los términos de la Licencia Pública General Affero de GNU publicada por la
#  Free Software Foundation, ya sea la versión 3 de la Licencia o (a tu
#  elección) cualquier versión posterior.
#
#  Este programa se distribuye con la esperanza de que sea útil, pero SIN
#  NINGUNA GARANTÍA; ni siquiera la garantía implícita de COMERCIABILIDAD o
#  IDONEIDAD PARA UN PROPÓSITO PARTICULAR. Consulta la Licencia Pública General
#  Affero de GNU para más detalles.
#
#  Deberías haber recibido una copia de la Licencia Pública General Affero de
#  GNU junto con este programa (archivo LICENSE). Si no, visita
#  <https://www.gnu.org/licenses/>.
#
#  Código fuente: https://github.com/DoMiNaTh0R/DEUS-MACHINA-TOOLS
#
#  PERMISO ADICIONAL CONFORME A LA SECCIÓN 7 DE LA GNU AGPL v3:
#  Se concede permiso para enlazar o combinar este programa con las bibliotecas
#  propietarias de NVIDIA que forman los runtimes de CUDA (12.9.79: cublas64_12,
#  cublasLt64_12, cudart64_12) y cuDNN (9.10.2.21: cudnn64_9 y sus módulos), y
#  para distribuir la combinación resultante.
#
#  NOTA SOBRE LOS COMPONENTES DE NVIDIA:
#  La distribución de las bibliotecas de NVIDIA (CUDA / cuDNN) que acompañan a
#  este programa se realiza exclusivamente en calidad de componentes
#  redistribuibles autorizados por los términos de licencia de NVIDIA
#  aplicables a la versión correspondiente de CUDA/cuDNN. Dichos componentes
#  permanecen sujetos a sus respectivas licencias de NVIDIA y no forman parte
#  de la licencia AGPLv3 aplicable al código original de DEUS MACHINA | TOOLS:
#  NVIDIA Corporation conserva el control de la licencia de CUDA y cuDNN.
#  Texto completo del permiso: archivo LICENSE-EXCEPTION.txt.
# =============================================================================

# Única fuente de la versión: apoyo\build_pyinstaller.py la lee de aquí para los
# metadatos del .exe, y el instalador de Inno Setup la toma del .exe.
__version__ = "4.0"
