"""Compatibility shims for Qt5/PyQt5 (QGIS 3.x) and Qt6/PyQt6 (QGIS 4.x).

Everything in the plugin that touches a Qt or QGIS enum goes through this
module.  It prefers the scoped enum forms used by Qt6 / QGIS 4 and falls back
to the legacy unscoped forms used by older QGIS 3 releases.
"""

from __future__ import annotations

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QSizePolicy
from qgis.core import (
    Qgis,
    QgsFeatureRequest,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsWkbTypes,
)

# QAction moved from QtWidgets to QtGui in Qt6.
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # Qt5 / PyQt5
    from qgis.PyQt.QtWidgets import QAction


try:
    from qgis.PyQt.QtCore import QVariant
except ImportError:  # Qt6 may not expose QVariant at all
    QVariant = None

try:
    from qgis.PyQt.QtCore import QMetaType
except ImportError:
    QMetaType = None

# sip tells us whether a wrapped C/C++ object is still alive.  QGIS can delete
# layers it owns when a project is cleared or reloaded, leaving stale wrappers.
try:
    from qgis.PyQt import sip
except ImportError:  # pragma: no cover - fallback for unusual builds
    try:
        from PyQt5 import sip
    except ImportError:
        try:
            from PyQt6 import sip
        except ImportError:
            sip = None


def is_deleted(obj) -> bool:
    """True when a Qt/QGIS wrapper no longer owns a live C++ object."""
    if obj is None or sip is None:
        return False
    try:
        return sip.isdeleted(obj)
    except Exception:
        return False


# QgsField accepted QVariant types in old QGIS and QMetaType types from 3.38.
# Qt6 removes the QVariant enum values, so detect the available API at import.
if QVariant is not None and all(
    hasattr(QVariant, name) for name in ("Int", "String", "Double", "LongLong")
):
    FIELD_INT = QVariant.Int
    FIELD_STRING = QVariant.String
    FIELD_DOUBLE = QVariant.Double
    FIELD_LONGLONG = QVariant.LongLong
else:
    _meta_type = getattr(QMetaType, "Type", QMetaType)
    FIELD_INT = getattr(_meta_type, "Int")
    FIELD_STRING = getattr(_meta_type, "QString")
    FIELD_DOUBLE = getattr(_meta_type, "Double")
    FIELD_LONGLONG = getattr(_meta_type, "LongLong")


def qt_enum(type_name: str, member_name: str, legacy_name: str):
    """Return a Qt enum value, preferring the Qt6 scoped form."""
    enum_class = getattr(Qt, type_name, None)
    if enum_class is not None:
        value = getattr(enum_class, member_name, None)
        if value is not None:
            return value
    return getattr(Qt, legacy_name)


def enum_value(owner, enum_name, member_name, legacy_owner=None, legacy_name=None):
    """Return a QGIS enum value, preferring the newer scoped class form."""
    enum_class = getattr(owner, enum_name, None)
    if enum_class is not None:
        value = getattr(enum_class, member_name, None)
        if value is not None:
            return value
    target = owner if legacy_owner is None else legacy_owner
    return getattr(target, legacy_name or member_name)


# Qt enums (scoped in Qt6).
DOCK_WIDGET_AREA_RIGHT = qt_enum(
    "DockWidgetArea", "RightDockWidgetArea", "RightDockWidgetArea"
)
DOCK_WIDGET_AREA_LEFT = qt_enum(
    "DockWidgetArea", "LeftDockWidgetArea", "LeftDockWidgetArea"
)
DOCK_ALLOWED_SIDES = DOCK_WIDGET_AREA_LEFT | DOCK_WIDGET_AREA_RIGHT
TOOL_WINDOW = qt_enum("WindowType", "Tool", "Tool")
CURSOR_WAIT = qt_enum("CursorShape", "WaitCursor", "WaitCursor")
MOUSE_LEFT_BUTTON = qt_enum("MouseButton", "LeftButton", "LeftButton")
MOUSE_RIGHT_BUTTON = qt_enum("MouseButton", "RightButton", "RightButton")
KEY_ESCAPE = qt_enum("Key", "Key_Escape", "Key_Escape")
KEY_BACKSPACE = qt_enum("Key", "Key_Backspace", "Key_Backspace")
KEY_DELETE = qt_enum("Key", "Key_Delete", "Key_Delete")
PEN_SOLID_LINE = qt_enum("PenStyle", "SolidLine", "SolidLine")
SORT_ASCENDING = qt_enum("SortOrder", "AscendingOrder", "AscendingOrder")
SCROLLBAR_ALWAYS_OFF = qt_enum(
    "ScrollBarPolicy", "ScrollBarAlwaysOff", "ScrollBarAlwaysOff"
)
ORIENTATION_VERTICAL = qt_enum("Orientation", "Vertical", "Vertical")
SIZE_POLICY_IGNORED = enum_value(
    QSizePolicy, "Policy", "Ignored", QSizePolicy, "Ignored"
)
SIZE_POLICY_FIXED = enum_value(
    QSizePolicy, "Policy", "Fixed", QSizePolicy, "Fixed"
)
SIZE_POLICY_EXPANDING = enum_value(
    QSizePolicy, "Policy", "Expanding", QSizePolicy, "Expanding"
)

# QGIS enums (many moved from Qgs* classes to Qgis in 3.30+ / QGIS 4).
DISTANCE_METERS = enum_value(
    Qgis, "DistanceUnit", "Meters", QgsUnitTypes, "DistanceMeters"
)
DISTANCE_UNKNOWN = enum_value(
    Qgis, "DistanceUnit", "Unknown", QgsUnitTypes, "DistanceUnknownUnit"
)
GEOMETRY_POINT = enum_value(
    Qgis, "GeometryType", "Point", QgsWkbTypes, "PointGeometry"
)
GEOMETRY_LINE = enum_value(
    Qgis, "GeometryType", "Line", QgsWkbTypes, "LineGeometry"
)
GEOMETRY_POLYGON = enum_value(
    Qgis, "GeometryType", "Polygon", QgsWkbTypes, "PolygonGeometry"
)
WRITER_NO_ERROR = enum_value(
    QgsVectorFileWriter, "WriterError", "NoError", QgsVectorFileWriter, "NoError"
)
WRITER_OVERWRITE_FILE = enum_value(
    QgsVectorFileWriter,
    "ActionOnExistingFile",
    "CreateOrOverwriteFile",
    QgsVectorFileWriter,
    "CreateOrOverwriteFile",
)
WRITER_OVERWRITE_LAYER = enum_value(
    QgsVectorFileWriter,
    "ActionOnExistingFile",
    "CreateOrOverwriteLayer",
    QgsVectorFileWriter,
    "CreateOrOverwriteLayer",
)
NO_GEOMETRY_FLAG = enum_value(
    QgsFeatureRequest, "Flag", "NoGeometry", QgsFeatureRequest, "NoGeometry"
)


def set_request_fields(request, indices):
    """Limit a feature request to the given field indexes across QGIS versions."""
    setter = getattr(request, "setSubsetOfFields", None)
    if setter is None:
        setter = request.setSubsetOfAttributes
    setter(indices)
