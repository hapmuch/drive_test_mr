"""On-demand KPI analysis over the session-only HubLines layer.

Nothing here writes to disk and no derived "bad" flag is stored, so changing
the thresholds simply recomputes the analysis from the source hub lines.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsGeometry,
    QgsPointXY,
    QgsRectangle,
)

from .utils import transform_geometry

YARDS_PER_METRE = 1.0 / 0.9144
YARDS_PER_MILE = 1760.0

DEFAULT_SETTINGS = {
    "exclude_mr_count": 0,
    "rsrp_bad": -110.0,
    "rsrq_bad": -16.0,
    "display_unit": "Auto",
    "grid_size_m": 20.0,
    "min_bad_weight": 1,
}

RSRP_BINS = [
    (-120.0, -110.0, "-120 to -110"),
    (-110.0, -105.0, "-110 to -105"),
    (-105.0, -100.0, "-105 to -100"),
    (-100.0, -95.0, "-100 to -95"),
    (-95.0, 0.0, "-95 to 0"),
]

RSRQ_BINS = [
    (-40.0, -18.0, "-40 to -18"),
    (-18.0, -16.0, "-18 to -16"),
    (-16.0, -13.0, "-16 to -13"),
    (-13.0, -10.0, "-13 to -10"),
    (-10.0, -3.0, "-10 to -3"),
]

DISTANCE_BINS = [
    (0.0, 50.0, "0 to 50 m"),
    (50.0, 100.0, "50 to 100 m"),
    (100.0, 250.0, "100 to 250 m"),
    (250.0, 500.0, "250 to 500 m"),
    (500.0, 1000.0, "500 to 1000 m"),
    (1000.0, float("inf"), ">= 1000 m"),
]

# Exact RGB values from the QML category ramps supplied with the drive-test data.
RSRP_COLORS = [
    (239, 7, 50),
    (231, 194, 8),
    (227, 231, 4),
    (73, 231, 15),
    (40, 26, 231),
]

RSRQ_COLORS = [
    (255, 13, 0),
    (252, 171, 0),
    (251, 255, 0),
    (0, 255, 0),
    (0, 0, 255),
]


def resolved_display_unit(setting):
    """Resolve 'Auto' from the buffer unit chosen in section 2."""
    text = str(setting or "Auto").strip().lower()
    if text.startswith("yd") or text.startswith("mi"):
        return "yd/mi"
    if text.startswith("m") or text.startswith("km"):
        return "m/km"
    return "auto"


def format_distance(metres, unit_mode):
    """Format a metre distance with automatic unit escalation."""
    if metres is None:
        return "--"
    try:
        metres = float(metres)
    except (TypeError, ValueError):
        return "--"
    if not math.isfinite(metres):
        return "--"

    mode = resolved_display_unit(unit_mode)
    if mode == "yd/mi":
        yards = metres * YARDS_PER_METRE
        if yards < YARDS_PER_MILE:
            return "{:.0f} yd".format(yards)
        return "{:.2f} mi".format(yards / YARDS_PER_MILE)

    if metres < 1000.0:
        return "{:.0f} m".format(metres)
    return "{:.2f} km".format(metres / 1000.0)


def format_weight(value):
    """Render a possibly fractional MR weight compactly."""
    if value is None:
        return "0"
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return "{:.1f}".format(number)


def category_color(kind, value):
    """Return the QML category RGB tuple for an RSRP/RSRQ value."""
    is_rsrp = str(kind or "").strip().lower().startswith("rsrp")
    bins = RSRP_BINS if is_rsrp else RSRQ_BINS
    colors = RSRP_COLORS if is_rsrp else RSRQ_COLORS
    index = _bin_index(value, bins)
    return colors[index] if index is not None else None


def _as_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_int(value, default=0):
    number = _as_float(value)
    return default if number is None else int(number)


def _weighted_stats(pairs):
    valid = []
    for value, weight in pairs:
        if value is None or weight <= 0:
            continue
        valid.append((float(value), float(weight)))
    if not valid:
        return {
            "avg": None,
            "min": None,
            "max": None,
            "p50": None,
            "p90": None,
            "weight": 0.0,
        }
    total = sum(weight for _, weight in valid)
    ordered = sorted(valid)

    def percentile(fraction):
        target = fraction * total
        running = 0.0
        for value, weight in ordered:
            running += weight
            if running >= target:
                return value
        return ordered[-1][0]

    return {
        "avg": sum(value * weight for value, weight in valid) / total,
        "min": ordered[0][0],
        "max": ordered[-1][0],
        "p50": percentile(0.5),
        "p90": percentile(0.9),
        "weight": total,
    }


def _bin_index(value, bins):
    if value is None:
        return None
    if value < bins[0][0]:
        return 0
    if value >= bins[-1][1]:
        return len(bins) - 1
    for index, (lower, upper, _) in enumerate(bins):
        if lower <= value < upper:
            return index
    return None


def _bin_rows(bins, rows, key):
    counts = [0.0] * len(bins)
    for row in rows:
        index = _bin_index(row[key], bins)
        if index is not None:
            counts[index] += row["weight"]
    return [
        {
            "label": label,
            "lower": lower,
            "upper": upper,
            "weight": counts[index],
        }
        for index, (lower, upper, label) in enumerate(bins)
    ]


def _mr_point(feature):
    geometry = feature.geometry()
    if geometry is None or geometry.isEmpty():
        return None
    line = geometry.asPolyline()
    if not line:
        return None
    return QgsGeometry.fromPointXY(QgsPointXY(line[-1]))


def _load_rows(
    store,
    settings,
    project,
    scope,
    run_id,
    focus_geometry,
    focus_crs,
    selected_fids,
):
    hub_layer = store.layer("HubLines")
    focus_geom = None
    focus_box = None
    if focus_geometry is not None and not focus_geometry.isEmpty():
        focus_geom = transform_geometry(
            focus_geometry, focus_crs, hub_layer.crs(), project
        )
        if focus_geom.isEmpty():
            focus_geom = None
        else:
            focus_box = focus_geom.boundingBox()

    selected = None
    if selected_fids:
        selected = set(int(value) for value in selected_fids)

    rows = []
    for feature in hub_layer.getFeatures():
        if scope == "Current run" and run_id is not None:
            if _as_int(feature["run_id"], -1) != int(run_id):
                continue

        weight = _as_float(feature["mr_count"]) or 0.0
        if weight <= float(settings["exclude_mr_count"]):
            continue

        if selected is not None and _as_int(feature["mr_fid"], -1) not in selected:
            continue

        point = _mr_point(feature)
        if point is None:
            continue
        if focus_geom is not None:
            if not focus_box.intersects(point.boundingBox()):
                continue
            if not focus_geom.intersects(point):
                continue

        rsrp = _as_float(feature["rsrp"])
        rsrq = _as_float(feature["rsrq"])
        distance = _as_float(feature["distance_m"])
        rsrp_bad = rsrp is not None and rsrp < float(settings["rsrp_bad"])
        rsrq_bad = rsrq is not None and rsrq < float(settings["rsrq_bad"])
        bad = rsrp_bad or rsrq_bad
        if rsrp_bad and rsrq_bad:
            trigger = "RSRP & RSRQ"
        elif rsrp_bad:
            trigger = "RSRP"
        elif rsrq_bad:
            trigger = "RSRQ"
        else:
            trigger = ""

        rows.append(
            {
                "run_id": _as_int(feature["run_id"], 0),
                "route_name": str(feature["route_name"] or ""),
                "run_date": str(feature["run_date"] or ""),
                "site_id": str(feature["site_id"] or "") or "(blank)",
                "working_epsg": str(feature["working_epsg"] or ""),
                "mr_fid": _as_int(feature["mr_fid"], -1),
                "mr_cell": str(feature["mr_cell"] or "") or "(blank)",
                "rsrp": rsrp,
                "rsrq": rsrq,
                "distance_m": distance,
                "weight": weight,
                "bad": bool(bad),
                "bad_rsrp": rsrp_bad,
                "bad_rsrq": rsrq_bad,
                "trigger": trigger,
                "point": point,
            }
        )
    return rows, focus_geom


def _summary(rows, bad_spots=None):
    total = sum(row["weight"] for row in rows)
    bad = sum(row["weight"] for row in rows if row["bad"])
    spots = bad_spots or []
    good_cells = 0
    all_bad_cells = 0
    for spot in spots:
        values = spot["values"]
        cell_total = values[5] if len(values) > 5 else 0.0
        cell_bad = values[6] if len(values) > 6 else 0.0
        if cell_total > cell_bad:
            good_cells += 1
        elif cell_total > 0 and cell_total == cell_bad:
            all_bad_cells += 1
    return {
        "lines": len(rows),
        "site_ids": len({row["site_id"] for row in rows}),
        "mr_weight": total,
        "bad_weight": bad,
        "bad_pct": (100.0 * bad / total) if total else 0.0,
        "good_cells": good_cells,
        "all_bad_cells": all_bad_cells,
        "rsrp": _weighted_stats([(row["rsrp"], row["weight"]) for row in rows]),
        "rsrq": _weighted_stats([(row["rsrq"], row["weight"]) for row in rows]),
        "distance": _weighted_stats(
            [(row["distance_m"], row["weight"]) for row in rows]
        ),
    }


def _dominant_cells(rows):
    total = sum(row["weight"] for row in rows)
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["site_id"], row["mr_cell"])].append(row)

    cells = []
    for (site_id, cell), group in grouped.items():
        weight = sum(row["weight"] for row in group)
        bad = sum(row["weight"] for row in group if row["bad"])
        cells.append(
            {
                "site_id": site_id,
                "mr_cell": cell,
                "weight": weight,
                "share_pct": (100.0 * weight / total) if total else 0.0,
                "bad_weight": bad,
                "bad_pct": (100.0 * bad / weight) if weight else 0.0,
                "rsrp": _weighted_stats(
                    [(row["rsrp"], row["weight"]) for row in group]
                ),
                "rsrq": _weighted_stats(
                    [(row["rsrq"], row["weight"]) for row in group]
                ),
                "distance": _weighted_stats(
                    [(row["distance_m"], row["weight"]) for row in group]
                ),
            }
        )
    cells.sort(key=lambda item: (-item["weight"], item["site_id"], item["mr_cell"]))
    return cells


def _bad_spots(store, rows, settings, project, scope, focus_geom):
    size = float(settings["grid_size_m"])
    if size <= 0:
        return []

    hub_crs = store.layer("HubLines").crs()
    grouped = defaultdict(list)
    for row in rows:
        working_crs = QgsCoordinateReferenceSystem(row["working_epsg"])
        if not working_crs.isValid():
            continue
        point = transform_geometry(row["point"], hub_crs, working_crs, project)
        if point.isEmpty():
            continue
        xy = point.asPoint()
        ix = int(math.floor(xy.x() / size))
        iy = int(math.floor(xy.y() / size))
        grouped[(row["run_id"], row["working_epsg"], ix, iy)].append(row)

    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    candidates = []
    for (run_id, epsg, ix, iy), group in grouped.items():
        bad_rows = [row for row in group if row["bad"]]
        bad_weight = sum(row["weight"] for row in bad_rows)
        if bad_weight < float(settings["min_bad_weight"]):
            continue

        working_crs = QgsCoordinateReferenceSystem(epsg)
        if not working_crs.isValid():
            continue
        rect = QgsRectangle(ix * size, iy * size, (ix + 1) * size, (iy + 1) * size)
        geometry = transform_geometry(
            QgsGeometry.fromRect(rect), working_crs, store.crs, project
        )
        if geometry.isEmpty():
            continue
        if focus_geom is not None:
            geometry = geometry.intersection(focus_geom)
            if geometry.isEmpty() or geometry.isNull():
                continue

        total_weight = sum(row["weight"] for row in group)
        by_cell = defaultdict(float)
        by_site = defaultdict(float)
        for row in bad_rows:
            by_cell[row["mr_cell"]] += row["weight"]
            by_site[row["site_id"]] += row["weight"]
        dominant = sorted(by_cell.items(), key=lambda item: (-item[1], item[0]))[0][0]
        dominant_site = sorted(
            by_site.items(), key=lambda item: (-item[1], item[0])
        )[0][0]

        trigger_rsrp = any(row["bad_rsrp"] for row in bad_rows)
        trigger_rsrq = any(row["bad_rsrq"] for row in bad_rows)
        if trigger_rsrp and trigger_rsrq:
            bad_trigger = "RSRP & RSRQ"
        elif trigger_rsrp:
            bad_trigger = "RSRP"
        elif trigger_rsrq:
            bad_trigger = "RSRQ"
        else:
            bad_trigger = ""

        rsrp_stats = _weighted_stats(
            [(row["rsrp"], row["weight"]) for row in bad_rows]
        )
        rsrq_stats = _weighted_stats(
            [(row["rsrq"], row["weight"]) for row in bad_rows]
        )
        distance_stats = _weighted_stats(
            [(row["distance_m"], row["weight"]) for row in bad_rows]
        )

        candidates.append(
            {
                "geometry": geometry,
                "run_id": run_id,
                "epsg": epsg,
                "ix": ix,
                "iy": iy,
                "route_name": group[0]["route_name"],
                "run_date": group[0]["run_date"],
                "total_weight": total_weight,
                "bad_weight": bad_weight,
                "worst_rsrp": rsrp_stats["min"],
                "worst_rsrq": rsrq_stats["min"],
                "dominant": dominant,
                "avg_distance": distance_stats["avg"],
                "dominant_site": dominant_site,
                "bad_trigger": bad_trigger,
            }
        )

    run_bad_totals = defaultdict(float)
    scope_bad_total = 0.0
    for candidate in candidates:
        run_bad_totals[candidate["run_id"]] += candidate["bad_weight"]
        scope_bad_total += candidate["bad_weight"]

    features = []
    for candidate in candidates:
        bad_weight = candidate["bad_weight"]
        values = [
            candidate["run_id"],
            candidate["route_name"],
            candidate["run_date"],
            scope,
            size,
            candidate["total_weight"],
            bad_weight,
            (100.0 * bad_weight / candidate["total_weight"])
            if candidate["total_weight"]
            else 0.0,
            candidate["worst_rsrp"],
            candidate["worst_rsrq"],
            candidate["dominant"],
            candidate["avg_distance"],
            created_at,
            candidate["dominant_site"],
            candidate["bad_trigger"],
            (100.0 * bad_weight / run_bad_totals[candidate["run_id"]])
            if run_bad_totals[candidate["run_id"]]
            else 0.0,
            (100.0 * bad_weight / scope_bad_total) if scope_bad_total else 0.0,
        ]
        features.append({"geometry": candidate["geometry"], "values": values})

    features.sort(
        key=lambda item: (
            item["values"][0],
            item["values"][4],
            item["values"][5],
        )
    )
    return features


def analyse(
    store,
    settings=None,
    project=None,
    scope="All runs",
    run_id=None,
    focus_geometry=None,
    focus_crs=None,
    selected_fids=None,
    make_bad_spots=True,
):
    """Recompute all analysis tables from the current HubLines features."""
    config = dict(DEFAULT_SETTINGS)
    config.update(settings or {})
    rows, focus_geom = _load_rows(
        store,
        config,
        project,
        scope,
        run_id,
        focus_geometry,
        focus_crs,
        selected_fids,
    )
    bad_spots = (
        _bad_spots(store, rows, config, project, scope, focus_geom)
        if make_bad_spots
        else []
    )
    return {
        "scope": scope,
        "settings": config,
        "summary": _summary(rows, bad_spots),
        "rsrp_bins": _bin_rows(RSRP_BINS, rows, "rsrp"),
        "rsrq_bins": _bin_rows(RSRQ_BINS, rows, "rsrq"),
        "distance_bins": _bin_rows(DISTANCE_BINS, rows, "distance_m"),
        "cells": _dominant_cells(rows),
        "bad_spots": bad_spots,
    }
