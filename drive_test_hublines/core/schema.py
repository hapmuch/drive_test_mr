"""Shared field schemas for the scratch result layers."""

from __future__ import annotations

from qgis.core import QgsProject

from .compat import (
    FIELD_DOUBLE,
    FIELD_INT,
    FIELD_LONGLONG,
    FIELD_STRING,
)

COMMON_FIELDS = [
    ("run_id", FIELD_INT),
    ("route_uid", FIELD_STRING),
    ("route_name", FIELD_STRING),
    ("run_date", FIELD_STRING),
    ("buffer_value", FIELD_DOUBLE),
    ("buffer_unit", FIELD_STRING),
    ("working_epsg", FIELD_STRING),
    ("storage_crs", FIELD_STRING),
]

SCHEMAS = {
    "Routes": {
        "geometry": "LineString",
        "fields": [
            ("route_uid", FIELD_STRING),
            ("route_name", FIELD_STRING),
            ("created_at", FIELD_STRING),
            ("source_crs", FIELD_STRING),
        ],
    },
    "HubLines": {
        "geometry": "LineString",
        "fields": COMMON_FIELDS
        + [
            ("site_id", FIELD_STRING),
            ("site_cell", FIELD_STRING),
            ("cell_key", FIELD_STRING),
            ("mr_cell", FIELD_STRING),
            ("mr_fid", FIELD_LONGLONG),
            ("band", FIELD_STRING),
            ("sector", FIELD_STRING),
            ("rsrp", FIELD_DOUBLE),
            ("rsrq", FIELD_DOUBLE),
            ("mr_count", FIELD_INT),
            ("distance_m", FIELD_DOUBLE),
        ],
    },
    "MR_Selected": {
        "geometry": "Point",
        "fields": COMMON_FIELDS
        + [
            ("mr_fid", FIELD_LONGLONG),
            ("mr_cell", FIELD_STRING),
            ("rsrp", FIELD_DOUBLE),
            ("rsrq", FIELD_DOUBLE),
            ("mr_count", FIELD_INT),
            ("distance_m", FIELD_DOUBLE),
        ],
    },
    "Corridors": {
        "geometry": "Polygon",
        "fields": COMMON_FIELDS + [("buffer_m", FIELD_DOUBLE)],
    },
    "Hotspots": {
        "geometry": "Polygon",
        "fields": COMMON_FIELDS
        + [
            ("hotspot_lat", FIELD_DOUBLE),
            ("hotspot_lon", FIELD_DOUBLE),
            ("buffer_m", FIELD_DOUBLE),
        ],
    },
    "RunLog": {
        "geometry": "None",
        "fields": [
            ("run_id", FIELD_INT),
            ("route_uid", FIELD_STRING),
            ("route_name", FIELD_STRING),
            ("run_date", FIELD_STRING),
            ("created_at", FIELD_STRING),
            ("buffer_value", FIELD_DOUBLE),
            ("buffer_unit", FIELD_STRING),
            ("buffer_m", FIELD_DOUBLE),
            ("working_epsg", FIELD_STRING),
            ("storage_crs", FIELD_STRING),
            ("mr_in_corridor", FIELD_INT),
            ("lines_created", FIELD_INT),
            ("unmatched_mr", FIELD_INT),
            ("duplicate_hub_keys", FIELD_INT),
            ("status", FIELD_STRING),
            ("notes", FIELD_STRING),
        ],
    },
    "BadSpots": {
        "geometry": "Polygon",
        "fields": [
            ("run_id", FIELD_INT),
            ("route_name", FIELD_STRING),
            ("run_date", FIELD_STRING),
            ("scope", FIELD_STRING),
            ("grid_size_m", FIELD_DOUBLE),
            ("total_weight", FIELD_DOUBLE),
            ("bad_weight", FIELD_DOUBLE),
            ("bad_ratio", FIELD_DOUBLE),
            ("worst_rsrp", FIELD_DOUBLE),
            ("worst_rsrq", FIELD_DOUBLE),
            ("dominant_cell", FIELD_STRING),
            ("avg_distance_m", FIELD_DOUBLE),
            ("created_at", FIELD_STRING),
            ("site_id", FIELD_STRING),
            ("bad_trigger", FIELD_STRING),
            ("run_bad_share_pct", FIELD_DOUBLE),
            ("scope_bad_share_pct", FIELD_DOUBLE),
        ],
    },
    "FocusArea": {
        "geometry": "Polygon",
        "fields": [
            ("name", FIELD_STRING),
            ("scope", FIELD_STRING),
            ("created_at", FIELD_STRING),
        ],
    },
}


def make_date_group(project=None, label: str = ""):
    """Create or find a date-named group at the top of the layer tree."""
    project = project or QgsProject.instance()
    root = project.layerTreeRoot()
    group = root.findGroup(label)

    if group is None:
        # addGroup() appends at the bottom; insertGroup() puts results above
        # the user's selected/source layers.
        if hasattr(root, "insertGroup"):
            group = root.insertGroup(0, label)
        else:  # pragma: no cover - older QGIS fallback
            group = root.addGroup(label)
        return group

    # If an older group exists, move it to the top without losing its layers.
    children = root.children()
    if children and children[0] is group:
        return group
    if hasattr(group, "clone") and hasattr(root, "insertChildNode"):
        moved = group.clone()
        root.removeChildNode(group)
        root.insertChildNode(0, moved)
        return moved
    return group
