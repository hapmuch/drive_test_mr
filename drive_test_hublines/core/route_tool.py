"""Interactive line capture tool that allows panning mid-route."""

from __future__ import annotations

from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.core import QgsGeometry, QgsPointXY
from qgis.gui import QgsMapTool, QgsRubberBand

from .compat import (
    GEOMETRY_LINE,
    GEOMETRY_POINT,
    KEY_BACKSPACE,
    KEY_DELETE,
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

PREVIEW_COLOR = QColor("red")


class RouteCaptureTool(QgsMapTool):
    """Capture a LineString by clicking; pan with middle mouse or arrow keys.

    Finish with the plugin button, right-click, or double-click. Undo the last
    vertex with Backspace; cancel with Escape.
    """

    routeFinished = pyqtSignal(QgsGeometry, object)  # geometry, source CRS
    vertexChanged = pyqtSignal(int)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.points = []
        self.active = False
        self.rubber = QgsRubberBand(canvas, GEOMETRY_LINE)
        self.rubber.setColor(PREVIEW_COLOR)
        self.rubber.setWidth(4)
        self.rubber.setLineStyle(PEN_SOLID_LINE)

        self.vertex_rubber = QgsRubberBand(canvas, GEOMETRY_POINT)
        self.vertex_rubber.setColor(PREVIEW_COLOR)
        self.vertex_rubber.setFillColor(PREVIEW_COLOR)
        self.vertex_rubber.setWidth(2)
        self.vertex_rubber.setIcon(RUBBER_ICON_CIRCLE)
        self.vertex_rubber.setIconSize(7)

    def activate(self):
        super().activate()
        self.active = True
        self.rubber.show()
        self.vertex_rubber.show()
        self._redraw()

    def deactivate(self):
        self.active = False
        self.rubber.reset(GEOMETRY_LINE)
        self.vertex_rubber.reset(GEOMETRY_POINT)
        super().deactivate()

    def canvasReleaseEvent(self, event):
        if not self.active or event.button() != MOUSE_LEFT_BUTTON:
            event.ignore()
            return
        point = self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        self.points.append(QgsPointXY(point))
        self._redraw()
        self.vertexChanged.emit(len(self.points))
        event.accept()

    def canvasMoveEvent(self, event):
        if not self.active or not self.points:
            return
        point = self.canvas.getCoordinateTransform().toMapCoordinates(event.pos())
        self._redraw(QgsPointXY(point))

    def canvasPressEvent(self, event):
        if not self.active:
            return
        if event.button() == MOUSE_RIGHT_BUTTON:
            self.finish()
            event.accept()
        else:
            event.ignore()

    def canvasDoubleClickEvent(self, event):
        if self.active:
            self.finish()
            event.accept()

    def keyPressEvent(self, event):
        if not self.active:
            return
        if event.key() == KEY_ESCAPE:
            self.cancel()
            event.accept()
        elif event.key() in (KEY_BACKSPACE, KEY_DELETE):
            self.undo_vertex()
            event.accept()

    def undo_vertex(self):
        if not self.points:
            return
        self.points.pop()
        self._redraw()
        self.vertexChanged.emit(len(self.points))

    def cancel(self):
        self.points = []
        self._redraw()
        self.vertexChanged.emit(0)

    def finish(self):
        if len(self.points) < 2:
            self.vertexChanged.emit(len(self.points))
            return False
        geometry = QgsGeometry.fromPolylineXY(list(self.points))
        source_crs = self.canvas.mapSettings().destinationCrs()
        self.points = []
        self._redraw()
        self.vertexChanged.emit(0)
        self.routeFinished.emit(geometry, source_crs)
        return True

    def _redraw(self, temporary_point=None):
        self.rubber.reset(GEOMETRY_LINE)
        self.vertex_rubber.reset(GEOMETRY_POINT)
        for point in self.points:
            self.rubber.addPoint(point)
            self.vertex_rubber.addPoint(point)
        if temporary_point is not None and self.points:
            self.rubber.addPoint(temporary_point)
        self.rubber.show()
        self.vertex_rubber.show()
        self.canvas.refresh()
