"""Small, dependency-light helpers shared by the plugin."""

from __future__ import annotations

import math

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsUnitTypes,
    QgsWkbTypes,
)

from .compat import DISTANCE_METERS, DISTANCE_UNKNOWN, GEOMETRY_POINT

GEO_CRS = QgsCoordinateReferenceSystem("EPSG:4326")

_FACTOR_TO_METRES = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "metre": 1.0,
    "metres": 1.0,
    "yd": 0.9144,
    "yard": 0.9144,
    "yards": 0.9144,
}


def normalise_key(value) -> str:
    """Return a stable join key from an arbitrary field value."""
    if value is None:
        return ""
    return str(value).strip().upper()


def clean_field_name(name: str) -> str:
    """Field names in the UI are compared case-insensitively and without padding."""
    return str(name or "").strip().lower()


def find_field(layer, candidates, fallback: str = "") -> str:
    """Return the first existing field name matching any candidate."""
    if layer is None:
        return fallback
    by_lower = {clean_field_name(f.name()): f.name() for f in layer.fields()}
    for candidate in candidates or []:
        if not candidate:
            continue
        found = by_lower.get(clean_field_name(candidate))
        if found:
            return found
    return fallback


def find_field_containing(layer, fragments, fallback: str = "") -> str:
    """Return the first field whose name contains one of the supplied fragments."""
    if layer is None:
        return fallback
    fields = [f.name() for f in layer.fields()]
    lower_fields = [(n.lower(), n) for n in fields]
    for fragment in fragments or []:
        frag = str(fragment or "").lower()
        if not frag:
            continue
        for lower_name, original in lower_fields:
            if frag in lower_name:
                return original
    return fallback


def transform_geometry(geometry, source_crs, target_crs, project=None):
    """Copy and reproject a geometry. Never mutates the input geometry."""
    if geometry is None or geometry.isEmpty() or source_crs == target_crs:
        return QgsGeometry(geometry) if geometry is not None else QgsGeometry()
    project = project or QgsProject.instance()
    transform = QgsCoordinateTransform(source_crs, target_crs, project)
    result = QgsGeometry(geometry)
    result.transform(transform)
    return result


def transform_geometry_with(geometry, transform):
    """Reproject a geometry using an existing transform (hot-path helper)."""
    if geometry is None or geometry.isEmpty():
        return QgsGeometry()
    if transform is None:
        return QgsGeometry(geometry)
    result = QgsGeometry(geometry)
    result.transform(transform)
    return result


def transform_rectangle(rectangle, source_crs, target_crs, project=None):
    """Reproject a bounding box."""
    if rectangle is None or rectangle.isEmpty() or source_crs == target_crs:
        return QgsRectangle(rectangle) if rectangle is not None else QgsRectangle()
    project = project or QgsProject.instance()
    transform = QgsCoordinateTransform(source_crs, target_crs, project)
    return transform.transformBoundingBox(rectangle)


def crs_distance_unit(crs):
    """Return a metric/non-geographic distance unit for a CRS, or None."""
    if crs is None or not crs.isValid() or crs.isGeographic():
        return None
    unit = crs.mapUnits()
    if unit == DISTANCE_UNKNOWN:
        return DISTANCE_METERS
    return unit


def to_crs_units(value, unit_name, crs) -> float:
    """Convert a user-supplied width in metres/yards into working-CRS units."""
    factor = _FACTOR_TO_METRES.get(str(unit_name or "m").strip().lower(), 1.0)
    metres = float(value) * factor
    unit = crs_distance_unit(crs)
    if unit is None:
        raise ValueError("The working CRS must be projected with metric units.")
    return metres * QgsUnitTypes.fromUnitToUnitFactor(DISTANCE_METERS, unit)


def to_metres(value, unit_name) -> float:
    """Convert a user-supplied width to metres for logging."""
    factor = _FACTOR_TO_METRES.get(str(unit_name or "m").strip().lower(), 1.0)
    return float(value) * factor


def utm_crs_for_lonlat(longitude: float, latitude: float):
    """Pick the UTM CRS for a geographic coordinate."""
    zone = int(math.floor((float(longitude) + 180.0) / 6.0)) + 1
    zone = max(1, min(60, zone))
    epsg = (32600 if float(latitude) >= 0 else 32700) + zone
    return QgsCoordinateReferenceSystem.fromEpsgId(epsg)


def choose_auto_utm_crs(route_geometry, route_crs, mr_layer, project=None):
    """Choose a UTM CRS from the route, falling back to the MR extent.

    The MR extent is deliberately ignored when a route exists: a very wide
    drive-test dataset can span many UTM zones and would pick a zone far from
    the actual route being buffered.
    """
    project = project or QgsProject.instance()
    box = None

    if route_geometry is not None and not route_geometry.isEmpty():
        box = transform_rectangle(route_geometry.boundingBox(), route_crs, GEO_CRS, project)

    if (box is None or box.isEmpty()) and mr_layer is not None and mr_layer.crs().isValid():
        box = transform_rectangle(mr_layer.extent(), mr_layer.crs(), GEO_CRS, project)

    if box is None or box.isEmpty():
        return QgsCoordinateReferenceSystem("EPSG:32749")

    centre = box.center()
    return utm_crs_for_lonlat(centre.x(), centre.y())


def point_xy_from_geometry(geometry):
    """Return a QgsPointXY for point geometries, or a point-on-surface fallback."""
    if geometry is None or geometry.isEmpty():
        return None
    if QgsWkbTypes.geometryType(geometry.wkbType()) == GEOMETRY_POINT:
        return geometry.asPoint()
    surface = geometry.pointOnSurface()
    if surface.isEmpty():
        return None
    return surface.asPoint()


def is_point_geometry(geometry) -> bool:
    """True when a geometry belongs to the point geometry family."""
    if geometry is None:
        return False
    return QgsWkbTypes.geometryType(geometry.wkbType()) == GEOMETRY_POINT


def make_point_geometry(longitude, latitude):
    """Create a point from WGS84 longitude/latitude fields."""
    if longitude is None or latitude is None or longitude == "" or latitude == "":
        return QgsGeometry()
    try:
        lon = float(longitude)
        lat = float(latitude)
    except (TypeError, ValueError):
        return QgsGeometry()
    return QgsGeometry.fromPointXY(QgsPointXY(lon, lat))
