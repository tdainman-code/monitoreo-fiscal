"""Web del Monitoreo fiscal."""
# 14/12/2026 (F.399: «No module named pypdf» en el servidor): si la web no tiene pypdf instalado, usa la copia que viene
# con el programa (robots_web/_vendor/pypdf, licencia BSD). Así completar el F.399 y leer PDF no depende de pip.
import os as _os
import sys as _sys

try:
    import pypdf as _pypdf  # noqa: F401
except ImportError:
    _sys.path.append(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "_vendor"))
