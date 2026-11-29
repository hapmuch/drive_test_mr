"""Shared QGIS/Qt test bootstrap.

All tests run offscreen and use only in-memory layers. Excel tests write to a
temporary directory and clean up after themselves.
"""

from __future__ import annotations

import atexit
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

DEFAULT_QGIS_PREFIX = r"C:\Program Files\QGIS 3.44.15\apps\qgis-ltr"
_qgs = None


def qgis_prefix():
    return os.environ.get("QGIS_PREFIX_PATH") or DEFAULT_QGIS_PREFIX


def ensure_qgis():
    """Initialise Qt and QGIS once for the whole test process."""
    global _qgs
    if _qgs is not None:
        return _qgs

    from qgis.PyQt.QtWidgets import QApplication
    from qgis.core import QgsApplication

    if QApplication.instance() is None:
        QApplication([])

    prefix = qgis_prefix()
    if prefix and Path(prefix).exists():
        QgsApplication.setPrefixPath(prefix, True)

    _qgs = QgsApplication([], False)
    _qgs.initQgis()
    atexit.register(exit_qgis)
    return _qgs


def exit_qgis():
    global _qgs
    if _qgs is not None:
        _qgs.exitQgis()
        _qgs = None


def reset_project():
    """Clear the QGIS project and return its CRS object."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsProject

    project = QgsProject.instance()
    project.clear()
    crs = QgsCoordinateReferenceSystem("EPSG:32649")
    project.setCrs(crs)
    return project, crs
