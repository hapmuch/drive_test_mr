"""Map tools for drawing a focused MR analysis area."""

from __future__ import annotations

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle
from qgis.gui import QgsMapTool, QgsRubberBand

from .compat import (
    GEOMETRY_POINT,
    GEOMETRY_POLYGON,
    KEY_ESCAPE,
    MOUSE_LEFT_BUTTON,
    MOUSE_RIGHT_BUTTON,
    PEN_SOLID_LINE,
    enum_value,
)

RUBBER_ICON_CIRCLE = enum_value(
    QgsRubberBand,
    "IconType",
    "ICON_CIRCLE",
    QgsRubberBand,
    "ICON_CIRCLE",
)

AREA_COLOR = QColor(42, 127, 255)
AREA_FILL = QColor(42, 127, 255, 45)


class FocusAreaTool(QgsMapTool):
    """Draw a rectangle or polygon around MR points for focused analysis."""

    areaFinished = pyqtSignal(QgsGeometry, object)  # geometry, source CRS
    captureChanged = pyqtSignal(int)
    cancelled = pyqtSignal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.shape = "rectangle"
        self.active = False
        self.points = []
        self.start = None
        self.current = None

        self.rubber = QgsRubberBand(canvas, GEOMETRY_POLYGON)
        self.rubber.setColor(AREA_COLOR)
        self.rubber.setFillColor(AREA_FILL)
        self.rubber.setWidth(3)
        self.rubber.setLineStyle(PEN_SOLID_LINE)

        self.vertex_rubber = QgsRubberBand(canvas, GEOMETRY_POINT)
        self.vertex_rubber.setColor(AREA_COLOR)
        self.vertex_rubber.setFillColor(AREA_COLOR)
        self.vertex_rubber.setWidth(2)
        self.vertex_rubber.setIcon(RUBBER_ICON_CIRCLE)
        self.vertex_rubber.setIconSize(6)

    def set_shape(self, shape):
        self.shape = "polygon" if str(shape or "").lower().startswith("poly") else "rectangle"
        self.cancel()

    def activate(self):
        super().activate()
        self.active = True
        self.rubber.show()
        self.vertex_rubber.show()
        self._redraw()

    def deactivate(self):
        self.active = False
        self.rubber.reset(GEOMETRY_POLYGON)
        self.vertex_rubber.reset(GEOMETRY_POINT)
        self.rubber.hide()
        self.vertex_rubber.hide()
        super().deactivate()

    def canvasPressEvent(self, event):
        if not self.active:
            return
        point = QgsPointXY(
            self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        )
        if self.shape == "rectangle":
            if event.button() == MOUSE_RIGHT_BUTTON:
                self.cancel()
                self.cancelled.emit()
                event.accept()
                return
            if event.button() != MOUSE_LEFT_BUTTON:
                event.ignore()
                return
            self.start = point
            self.current = point
            self._redraw()
            event.accept()
        elif event.button() == MOUSE_RIGHT_BUTTON:
            self.finish_polygon()
            event.accept()
        elif event.button() == MOUSE_LEFT_BUTTON:
            self.points.append(point)
            self._redraw()
            self.captureChanged.emit(len(self.points))
            event.accept()

    def canvasReleaseEvent(self, event):
        if (
            not self.active
            or self.shape != "rectangle"
            or event.button() != MOUSE_LEFT_BUTTON
            or self.start is None
        ):
            return
        end = QgsPointXY(
            self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        )
        rect = QgsRectangle(self.start, end)
        self.start = None
        self.current = None
        self._redraw()
        if rect.isEmpty():
            event.ignore()
            return
        geometry = QgsGeometry.fromRect(rect)
        source_crs = self.canvas.mapSettings().destinationCrs()
        self.areaFinished.emit(geometry, source_crs)
        event.accept()

    def canvasMoveEvent(self, event):
        if not self.active:
            return
        point = QgsPointXY(
            self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        )
        if self.shape == "rectangle":
            if self.start is None:
                return
            self.current = point
            self._redraw()
        elif self.points:
            self.current = point
            self._redraw()

    def canvasDoubleClickEvent(self, event):
        if self.active and self.shape == "polygon":
            self.finish_polygon()
            event.accept()

    def keyPressEvent(self, event):
        if self.active and event.key() == KEY_ESCAPE:
            self.cancel()
            self.cancelled.emit()
            event.accept()

    def finish_polygon(self):
        if len(self.points) < 3:
            self.captureChanged.emit(len(self.points))
            return False
        ring = list(self.points)
        ring.append(self.points[0])
        geometry = QgsGeometry.fromPolygonXY([ring])
        source_crs = self.canvas.mapSettings().destinationCrs()
        self.points = []
        self.current = None
        self._redraw()
        self.captureChanged.emit(0)
        self.areaFinished.emit(geometry, source_crs)
        return True

    def cancel(self):
        self.points = []
        self.start = None
        self.current = None
        self._redraw()
        self.captureChanged.emit(0)

    def _redraw(self):
        self.rubber.reset(GEOMETRY_POLYGON)
        self.vertex_rubber.reset(GEOMETRY_POINT)

        if self.shape == "rectangle":
            if self.start is not None and self.current is not None:
                rect = QgsRectangle(self.start, self.current)
                if not rect.isEmpty():
                    self.rubber.setToGeometry(QgsGeometry.fromRect(rect), None)
            return

        points = list(self.points)
        if self.current is not None and points:
            points.append(self.current)
        for point in points:
            self.rubber.addPoint(point, True)
        for point in self.points:
            self.vertex_rubber.addPoint(point, True)
