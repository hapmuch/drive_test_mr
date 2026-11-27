"""One-click map tool that picks a WGS84 hotspot coordinate."""

from __future__ import annotations

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsPointXY,
    QgsProject,
)
from qgis.gui import QgsMapTool, QgsRubberBand

from .compat import GEOMETRY_POINT, MOUSE_LEFT_BUTTON


class HotspotPickTool(QgsMapTool):
    """Pick one map point and emit it as latitude/longitude.

    After one left click the plugin restores the previous tool.  Panning and
    zooming keep working while the tool is active because QGIS handles those
    interactions at canvas level.
    """

    pointPicked = pyqtSignal(float, float)  # latitude, longitude

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.active = False
        self.marker = QgsRubberBand(canvas, GEOMETRY_POINT)
        self.marker.setColor(QColor(0, 170, 255, 230))
        self.marker.setWidth(8)

    def activate(self):
        super().activate()
        self.active = True
        self.marker.reset(GEOMETRY_POINT)
        self.canvas.refresh()

    def deactivate(self):
        self.active = False
        self.marker.reset(GEOMETRY_POINT)
        super().deactivate()

    def canvasReleaseEvent(self, event):
        if not self.active or event.button() != MOUSE_LEFT_BUTTON:
            event.ignore()
            return

        source_crs = self.canvas.mapSettings().destinationCrs()
        target_crs = QgsCoordinateReferenceSystem("EPSG:4326")
        transform = QgsCoordinateTransform(source_crs, target_crs, QgsProject.instance())
        map_point = self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        geo_point = QgsPointXY(transform.transform(QgsPointXY(map_point)))

        self.marker.reset(GEOMETRY_POINT)
        self.marker.addPoint(QgsPointXY(map_point))
        self.marker.show()
        self.canvas.refresh()

        # Emit lat, lon to match the default dock order.
        self.pointPicked.emit(float(geo_point.y()), float(geo_point.x()))
        event.accept()
