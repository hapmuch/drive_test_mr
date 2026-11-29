"""Fast, append-only hub-line generation for large drive-test datasets.

The spatial core uses QGIS/GEOS geometries directly.  MR features are filtered
by the data provider before they are read, so a 4 GB point layer is not loaded
into memory just to discover a 10 m corridor around a short route.
"""

from __future__ import annotations

import math
from datetime import datetime

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsProject,
    QgsWkbTypes,
)

from .compat import GEOMETRY_POINT, NO_GEOMETRY_FLAG, set_request_fields
from .utils import (
    GEO_CRS,
    choose_auto_utm_crs,
    find_field,
    find_field_containing,
    make_point_geometry,
    normalise_key,
    point_xy_from_geometry,
    to_crs_units,
    to_metres,
    transform_geometry_with,
    transform_rectangle,
)


class ProcessingError(Exception):
    """Raised for invalid user input or failed spatial processing."""


class HubLineProcessor:
    BATCH_SIZE = 1000

    def __init__(self, store, project=None):
        self.store = store
        self.project = project or QgsProject.instance()

    # ------------------------------------------------------------------
    # CRS handling
    # ------------------------------------------------------------------
    def resolve_working_crs(self, mode, custom_epsg, route_geometry, route_crs, mr_layer):
        label = str(mode or "Auto UTM").strip()
        if label.lower().startswith("auto"):
            # Use the route, not the full MR extent.  For a very wide MR layer
            # the full extent can pick a UTM zone far from the actual route.
            crs = choose_auto_utm_crs(
                route_geometry, route_crs, None, self.project
            )
        elif label.lower().startswith("project"):
            crs = QgsCoordinateReferenceSystem(self.project.crs())
        else:
            try:
                epsg = int(str(custom_epsg).strip())
            except (TypeError, ValueError):
                raise ProcessingError("Custom EPSG must be an integer code.")
            crs = QgsCoordinateReferenceSystem.fromEpsgId(epsg)

        if not crs or not crs.isValid():
            raise ProcessingError("The selected working CRS is invalid.")
        if crs.isGeographic():
            raise ProcessingError(
                "The working CRS is geographic (degrees). Choose Auto UTM or a "
                "projected EPSG so buffer widths in metres/yards are meaningful."
            )
        return crs

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------
    def run(self, params: dict, progress_callback=None, progress_reporter=None) -> dict:
        site_layer = params["site_layer"]
        mr_layer = params["mr_layer"]
        route_geometry = params["route_geometry"]
        route_crs = params["route_crs"]
        route_uid = params["route_uid"]
        route_name = params["route_name"]
        buffer_value = float(params["buffer_value"])
        buffer_unit = str(params["buffer_unit"] or "m")
        crs_mode = params.get("crs_mode", "Auto UTM")
        custom_epsg = params.get("custom_epsg", "")

        if progress_reporter:
            progress_reporter.report(
                stage="Preparing CRS and buffer",
                detail="{} · {} {}".format(route_name, buffer_value, buffer_unit),
                force=True,
            )

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        run_date = datetime.now().strftime("%Y-%m-%d")

        if site_layer is None or mr_layer is None:
            raise ProcessingError("SITE and MR layers must be selected.")
        if route_geometry is None or route_geometry.isEmpty():
            raise ProcessingError("The route is empty.")
        if buffer_value <= 0:
            raise ProcessingError("Buffer width must be greater than zero.")

        # Avoid QGIS Processing' global "selected features only" behaviour.
        site_layer.removeSelection()
        mr_layer.removeSelection()

        site_cell_field = params["site_cell_field"]
        mr_cell_field = params["mr_cell_field"]
        site_id_field = params["site_id_field"]
        site_lon_field = params["site_lon_field"]
        site_lat_field = params["site_lat_field"]
        band_field = find_field_containing(site_layer, ["band"])
        sector_field = find_field(site_layer, ["Sector"])

        mr_lon_field = params.get("mr_lon_field", "")
        mr_lat_field = params.get("mr_lat_field", "")

        rsrp_field = find_field_containing(mr_layer, ["RSRP"])
        rsrq_field = find_field_containing(mr_layer, ["RSRQ"])
        count_field = find_field_containing(mr_layer, ["MR Count", "Count"])

        for label, field in (
            ("SITE cell", site_cell_field),
            ("MR cell", mr_cell_field),
            ("SITE longitude", site_lon_field),
            ("SITE latitude", site_lat_field),
        ):
            if not field:
                raise ProcessingError("Missing required field: {}".format(label))

        working_crs = self.resolve_working_crs(
            crs_mode, custom_epsg, route_geometry, route_crs, mr_layer
        )
        working_epsg = working_crs.authid() or "USER:custom"
        distance = to_crs_units(buffer_value, buffer_unit, working_crs)
        buffer_m = to_metres(buffer_value, buffer_unit)
        if progress_reporter:
            progress_reporter.report(
                stage="Preparing CRS and buffer",
                detail="{} · {} {} · buffer {:.3f} m".format(
                    working_epsg, buffer_value, buffer_unit, buffer_m
                ),
                force=True,
            )

        storage_crs = self.store.storage_crs
        self.store.set_storage_crs(storage_crs)
        storage_authid = storage_crs.authid() or "EPSG:4326"

        run_id = self.store.next_run_id()

        # Build each transform once. Rebuilding QgsCoordinateTransform inside
        # the feature loops was the dominant cost before the first optimisation.
        transform_route = QgsCoordinateTransform(route_crs, working_crs, self.project)
        transform_geo = QgsCoordinateTransform(GEO_CRS, working_crs, self.project)
        transform_mr = QgsCoordinateTransform(mr_layer.crs(), working_crs, self.project)
        transform_storage = QgsCoordinateTransform(
            working_crs, storage_crs, self.project
        )

        # --------------------------------------------------------------
        # Route corridor
        # --------------------------------------------------------------
        route_working = transform_geometry_with(route_geometry, transform_route)
        corridor = route_working.buffer(distance, 8)
        if corridor.isEmpty():
            raise ProcessingError("Buffer produced an empty corridor.")
        corridor_bbox = corridor.boundingBox()

        common = [
            run_id,
            route_uid,
            route_name,
            run_date,
            buffer_value,
            buffer_unit,
            working_epsg,
            storage_authid,
        ]

        # --------------------------------------------------------------
        # Hub points from SITE longitude/latitude
        # --------------------------------------------------------------
        site_request = QgsFeatureRequest()
        site_request.setFlags(NO_GEOMETRY_FLAG)
        site_field_names = (
            site_cell_field,
            site_id_field,
            site_lon_field,
            site_lat_field,
            band_field,
            sector_field,
        )
        site_indices = self._field_indices(site_layer, site_field_names)
        if site_indices:
            set_request_fields(site_request, site_indices)

        hubs = {}
        duplicate_hub_keys = 0
        site_scanned = 0
        for site_feature in site_layer.getFeatures(site_request):
            site_scanned += 1
            if progress_reporter and site_scanned % 500 == 0:
                progress_reporter.report(
                    stage="Loading SITE hubs",
                    detail="{:,} sites read · {:,} hubs built".format(
                        site_scanned, len(hubs)
                    ),
                )
            point_4326 = make_point_geometry(
                site_feature[site_lon_field], site_feature[site_lat_field]
            )
            if point_4326.isEmpty():
                continue
            point_working = transform_geometry_with(point_4326, transform_geo)
            xy = point_xy_from_geometry(point_working)
            if xy is None:
                continue
            storage_xy = point_xy_from_geometry(
                transform_geometry_with(
                    QgsGeometry.fromPointXY(xy), transform_storage
                )
            )
            if storage_xy is None:
                continue

            key = normalise_key(site_feature[site_cell_field])
            if not key or key in hubs:
                if key:
                    duplicate_hub_keys += 1
                continue

            hubs[key] = {
                "xy": xy,
                "storage_xy": storage_xy,
                "site_id": str(site_feature[site_id_field] or "")
                if site_id_field
                else "",
                "site_cell": str(site_feature[site_cell_field] or ""),
                "band": str(site_feature[band_field] or "") if band_field else "",
                "sector": str(site_feature[sector_field] or "")
                if sector_field
                else "",
            }

        if progress_reporter:
            progress_reporter.report(
                stage="Loading SITE hubs",
                detail="{:,} sites read · {:,} hubs built".format(
                    site_scanned, len(hubs)
                ),
                force=True,
            )

        if not hubs:
            raise ProcessingError("No usable SITE hub points were built.")

        # --------------------------------------------------------------
        # MR points, provider-filtered before feature iteration
        # --------------------------------------------------------------
        mr_request = QgsFeatureRequest()
        mr_field_names = (
            mr_cell_field,
            mr_lon_field,
            mr_lat_field,
            rsrp_field,
            rsrq_field,
            count_field,
        )
        mr_indices = self._field_indices(mr_layer, mr_field_names)
        if mr_indices:
            set_request_fields(mr_request, mr_indices)

        mr_has_point_geometry = (
            QgsWkbTypes.geometryType(mr_layer.wkbType()) == GEOMETRY_POINT
        )
        if mr_has_point_geometry:
            # GeoPackage point provider applies this in SQL before reading blobs.
            filter_rect = transform_rectangle(
                corridor_bbox, working_crs, mr_layer.crs(), self.project
            )
            if filter_rect is not None and not filter_rect.isEmpty():
                mr_request.setFilterRect(filter_rect)
        elif mr_lon_field and mr_lat_field:
            geo_rect = transform_rectangle(
                corridor_bbox, working_crs, GEO_CRS, self.project
            )
            expression = self._bbox_expression(
                mr_lon_field, mr_lat_field, geo_rect
            )
            if expression:
                mr_request.setFilterExpression(expression)

        hubline_batch = []
        mr_batch = []
        lines_created = 0
        mr_in_corridor = 0
        unmatched_mr = 0
        mr_scanned = 0

        for mr_feature in mr_layer.getFeatures(mr_request):
            mr_scanned += 1
            if progress_callback and mr_scanned % 1000 == 0:
                progress_callback()
            if progress_reporter and mr_scanned % 1000 == 0:
                progress_reporter.report(
                    stage="Scanning MR candidates",
                    detail="{:,} scanned · {:,} in corridor · {:,} lines".format(
                        mr_scanned, mr_in_corridor, lines_created
                    ),
                )

            use_geo_transform = False
            if mr_has_point_geometry:
                source_geometry = mr_feature.geometry()
                if source_geometry is None or source_geometry.isEmpty():
                    geometry = QgsGeometry()
                    use_geo_transform = True
                else:
                    geometry = source_geometry
            else:
                geometry = QgsGeometry()
                use_geo_transform = True

            if geometry.isEmpty() and mr_lon_field and mr_lat_field:
                geometry = make_point_geometry(
                    mr_feature[mr_lon_field], mr_feature[mr_lat_field]
                )
                use_geo_transform = True

            if geometry.isEmpty():
                continue

            geometry = transform_geometry_with(
                geometry, transform_geo if use_geo_transform else transform_mr
            )
            xy = point_xy_from_geometry(geometry)
            if xy is None:
                continue

            point_working = QgsGeometry.fromPointXY(xy)
            if not corridor.intersects(point_working):
                continue

            mr_in_corridor += 1
            cell_key = normalise_key(mr_feature[mr_cell_field])
            hub = hubs.get(cell_key)
            if hub is None:
                unmatched_mr += 1
                continue

            fid = int(mr_feature.id())
            mr_storage_xy = point_xy_from_geometry(
                transform_geometry_with(point_working, transform_storage)
            )
            if mr_storage_xy is None:
                continue

            distance_m = math.hypot(
                xy.x() - hub["xy"].x(), xy.y() - hub["xy"].y()
            )

            line_storage = QgsGeometry.fromPolylineXY(
                [hub["storage_xy"], mr_storage_xy]
            )

            hubline_batch.append(
                self.store.new_feature(
                    "HubLines",
                    common
                    + [
                        hub["site_id"],
                        hub["site_cell"],
                        cell_key,
                        str(mr_feature[mr_cell_field] or ""),
                        fid,
                        hub["band"],
                        hub["sector"],
                        self._as_float(mr_feature[rsrp_field])
                        if rsrp_field
                        else None,
                        self._as_float(mr_feature[rsrq_field])
                        if rsrq_field
                        else None,
                        self._as_int(mr_feature[count_field])
                        if count_field
                        else None,
                        distance_m,
                    ],
                )
            )
            hubline_batch[-1].setGeometry(line_storage)

            point_storage = QgsGeometry.fromPointXY(mr_storage_xy)
            mr_batch.append(
                self.store.new_feature(
                    "MR_Selected",
                    common
                    + [
                        fid,
                        str(mr_feature[mr_cell_field] or ""),
                        self._as_float(mr_feature[rsrp_field])
                        if rsrp_field
                        else None,
                        self._as_float(mr_feature[rsrq_field])
                        if rsrq_field
                        else None,
                        self._as_int(mr_feature[count_field])
                        if count_field
                        else None,
                        distance_m,
                    ],
                )
            )
            mr_batch[-1].setGeometry(point_storage)

            lines_created += 1

            if len(hubline_batch) >= self.BATCH_SIZE:
                self.store.append_features(
                    "MR_Selected", mr_batch, progress_callback=progress_callback
                )
                self.store.append_features(
                    "HubLines", hubline_batch, progress_callback=progress_callback
                )
                mr_batch = []
                hubline_batch = []
                if progress_reporter:
                    progress_reporter.report(
                        stage="Writing scratch layers",
                        detail="{:,} lines written".format(lines_created),
                        value=lines_created,
                    )

        if progress_reporter:
            progress_reporter.report(
                stage="Scanning MR candidates",
                detail="{:,} scanned · {:,} in corridor · {:,} lines".format(
                    mr_scanned, mr_in_corridor, lines_created
                ),
                force=True,
            )

        if hubline_batch:
            self.store.append_features(
                "MR_Selected", mr_batch, progress_callback=progress_callback
            )
            self.store.append_features(
                "HubLines", hubline_batch, progress_callback=progress_callback
            )
            if progress_reporter:
                progress_reporter.report(
                    stage="Writing scratch layers",
                    detail="{:,} lines written".format(lines_created),
                    value=lines_created,
                    force=True,
                )

        corridor_storage = transform_geometry_with(corridor, transform_storage)
        corridor_feature = self.store.new_feature(
            "Corridors", common + [buffer_m]
        )
        corridor_feature.setGeometry(corridor_storage)
        self.store.append_features(
            "Corridors", [corridor_feature], progress_callback=progress_callback
        )
        if progress_reporter:
            progress_reporter.report(
                stage="Writing scratch layers",
                detail="corridor written · {:,} lines".format(lines_created),
                force=True,
            )

        notes = []
        if unmatched_mr:
            notes.append("{} MR points had no SITE cell match".format(unmatched_mr))
        if duplicate_hub_keys:
            notes.append(
                "{} duplicate SITE cell keys were ignored".format(duplicate_hub_keys)
            )
        note_text = "; ".join(notes) or "ok"

        self.store.log_run(
            [
                run_id,
                route_uid,
                route_name,
                run_date,
                created_at,
                buffer_value,
                buffer_unit,
                buffer_m,
                working_epsg,
                storage_authid,
                mr_in_corridor,
                lines_created,
                unmatched_mr,
                duplicate_hub_keys,
                "done",
                note_text,
            ]
        )

        if progress_reporter:
            progress_reporter.report(
                stage="Finalizing run",
                detail="run {} · {:,} lines".format(run_id, lines_created),
                force=True,
            )
        return {
            "run_id": run_id,
            "run_date": run_date,
            "route_name": route_name,
            "working_epsg": working_epsg,
            "buffer_m": buffer_m,
            "mr_in_corridor": mr_in_corridor,
            "lines_created": lines_created,
            "unmatched_mr": unmatched_mr,
            "duplicate_hub_keys": duplicate_hub_keys,
            "notes": note_text,
        }

    # ------------------------------------------------------------------
    # Hotspot run
    # ------------------------------------------------------------------
    def run_hotspot(self, params: dict, progress_callback=None, progress_reporter=None) -> dict:
        """Create a hotspot circle and SITE-to-MR hub lines for MR inside it."""
        site_layer = params["site_layer"]
        mr_layer = params["mr_layer"]
        route_uid = params.get("hotspot_uid") or self.store.new_route_uid()
        route_name = params.get("hotspot_name") or "Hotspot 1"
        hotspot_lat = float(params["hotspot_lat"])
        hotspot_lon = float(params["hotspot_lon"])
        buffer_value = float(params["buffer_value"])
        buffer_unit = str(params["buffer_unit"] or "m")
        crs_mode = params.get("crs_mode", "Auto UTM")
        custom_epsg = params.get("custom_epsg", "")
        if progress_reporter:
            progress_reporter.report(
                stage="Preparing CRS and buffer",
                detail="{:.7f},{:.7f} · {} {}".format(
                    hotspot_lat, hotspot_lon, buffer_value, buffer_unit
                ),
                force=True,
            )
        site_cell_field = params["site_cell_field"]
        mr_cell_field = params["mr_cell_field"]
        site_id_field = params["site_id_field"]
        site_lon_field = params["site_lon_field"]
        site_lat_field = params["site_lat_field"]
        mr_lon_field = params.get("mr_lon_field", "")
        mr_lat_field = params.get("mr_lat_field", "")

        if site_layer is None or mr_layer is None:
            raise ProcessingError("SITE and MR layers must be selected.")
        if not -90.0 <= hotspot_lat <= 90.0:
            raise ProcessingError("Hotspot latitude must be between -90 and 90.")
        if not -180.0 <= hotspot_lon <= 180.0:
            raise ProcessingError("Hotspot longitude must be between -180 and 180.")
        if buffer_value <= 0:
            raise ProcessingError("Buffer width must be greater than zero.")

        for label, field in (
            ("SITE cell", site_cell_field),
            ("MR cell", mr_cell_field),
            ("SITE longitude", site_lon_field),
            ("SITE latitude", site_lat_field),
        ):
            if not field:
                raise ProcessingError("Missing required field: {}".format(label))

        site_layer.removeSelection()
        mr_layer.removeSelection()

        band_field = find_field_containing(site_layer, ["band"])
        sector_field = find_field(site_layer, ["Sector"])
        rsrp_field = find_field_containing(mr_layer, ["RSRP"])
        rsrq_field = find_field_containing(mr_layer, ["RSRQ"])
        count_field = find_field_containing(mr_layer, ["MR Count", "Count"])

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        run_date = datetime.now().strftime("%Y-%m-%d")

        hotspot_geo = make_point_geometry(hotspot_lon, hotspot_lat)
        if hotspot_geo.isEmpty():
            raise ProcessingError("The hotspot coordinate is invalid.")

        working_crs = self.resolve_working_crs(
            crs_mode, custom_epsg, hotspot_geo, GEO_CRS, None
        )
        working_epsg = working_crs.authid() or "USER:custom"
        distance = to_crs_units(buffer_value, buffer_unit, working_crs)
        buffer_m = to_metres(buffer_value, buffer_unit)
        if progress_reporter:
            progress_reporter.report(
                stage="Preparing CRS and buffer",
                detail="{} · {} {} · buffer {:.3f} m".format(
                    working_epsg, buffer_value, buffer_unit, buffer_m
                ),
                force=True,
            )

        storage_crs = self.store.storage_crs
        self.store.set_storage_crs(storage_crs)
        storage_authid = storage_crs.authid() or "EPSG:4326"
        run_id = self.store.next_run_id()

        transform_geo = QgsCoordinateTransform(GEO_CRS, working_crs, self.project)
        transform_mr = QgsCoordinateTransform(mr_layer.crs(), working_crs, self.project)
        transform_storage = QgsCoordinateTransform(
            working_crs, storage_crs, self.project
        )

        hotspot_working = transform_geometry_with(hotspot_geo, transform_geo)
        circle = hotspot_working.buffer(distance, 8)
        if circle.isEmpty():
            raise ProcessingError("Buffer produced an empty hotspot circle.")
        circle_bbox = circle.boundingBox()

        common = [
            run_id,
            route_uid,
            route_name,
            run_date,
            buffer_value,
            buffer_unit,
            working_epsg,
            storage_authid,
        ]

        # SITE hubs come from longitude/latitude fields; polygon geometry is
        # deliberately skipped so the huge SITE layer stays cheap to read.
        site_request = QgsFeatureRequest()
        site_request.setFlags(NO_GEOMETRY_FLAG)
        site_field_names = (
            site_cell_field,
            site_id_field,
            site_lon_field,
            site_lat_field,
            band_field,
            sector_field,
        )
        site_indices = self._field_indices(site_layer, site_field_names)
        if site_indices:
            set_request_fields(site_request, site_indices)

        hubs = {}
        duplicate_hub_keys = 0
        site_scanned = 0
        for site_feature in site_layer.getFeatures(site_request):
            site_scanned += 1
            if progress_reporter and site_scanned % 500 == 0:
                progress_reporter.report(
                    stage="Loading SITE hubs",
                    detail="{:,} sites read · {:,} hubs built".format(
                        site_scanned, len(hubs)
                    ),
                )
            point_4326 = make_point_geometry(
                site_feature[site_lon_field], site_feature[site_lat_field]
            )
            if point_4326.isEmpty():
                continue
            point_working = transform_geometry_with(point_4326, transform_geo)
            xy = point_xy_from_geometry(point_working)
            if xy is None:
                continue
            storage_xy = point_xy_from_geometry(
                transform_geometry_with(
                    QgsGeometry.fromPointXY(xy), transform_storage
                )
            )
            if storage_xy is None:
                continue

            key = normalise_key(site_feature[site_cell_field])
            if not key or key in hubs:
                if key:
                    duplicate_hub_keys += 1
                continue

            hubs[key] = {
                "xy": xy,
                "storage_xy": storage_xy,
                "site_id": str(site_feature[site_id_field] or "")
                if site_id_field
                else "",
                "site_cell": str(site_feature[site_cell_field] or ""),
                "band": str(site_feature[band_field] or "") if band_field else "",
                "sector": str(site_feature[sector_field] or "")
                if sector_field
                else "",
            }

        if progress_reporter:
            progress_reporter.report(
                stage="Loading SITE hubs",
                detail="{:,} sites read · {:,} hubs built".format(
                    site_scanned, len(hubs)
                ),
                force=True,
            )

        if not hubs:
            raise ProcessingError("No usable SITE hub points were built.")

        mr_request = QgsFeatureRequest()
        mr_field_names = (
            mr_cell_field,
            mr_lon_field,
            mr_lat_field,
            rsrp_field,
            rsrq_field,
            count_field,
        )
        mr_indices = self._field_indices(mr_layer, mr_field_names)
        if mr_indices:
            set_request_fields(mr_request, mr_indices)

        mr_has_point_geometry = (
            QgsWkbTypes.geometryType(mr_layer.wkbType()) == GEOMETRY_POINT
        )
        if mr_has_point_geometry:
            filter_rect = transform_rectangle(
                circle_bbox, working_crs, mr_layer.crs(), self.project
            )
            if filter_rect is not None and not filter_rect.isEmpty():
                mr_request.setFilterRect(filter_rect)
        elif mr_lon_field and mr_lat_field:
            geo_rect = transform_rectangle(circle_bbox, working_crs, GEO_CRS, self.project)
            expression = self._bbox_expression(mr_lon_field, mr_lat_field, geo_rect)
            if expression:
                mr_request.setFilterExpression(expression)

        hubline_batch = []
        mr_batch = []
        lines_created = 0
        mr_in_corridor = 0
        unmatched_mr = 0
        mr_scanned = 0

        for mr_feature in mr_layer.getFeatures(mr_request):
            mr_scanned += 1
            if progress_callback and mr_scanned % 1000 == 0:
                progress_callback()
            if progress_reporter and mr_scanned % 1000 == 0:
                progress_reporter.report(
                    stage="Scanning MR candidates",
                    detail="{:,} scanned · {:,} in corridor · {:,} lines".format(
                        mr_scanned, mr_in_corridor, lines_created
                    ),
                )

            use_geo_transform = False
            if mr_has_point_geometry:
                source_geometry = mr_feature.geometry()
                if source_geometry is None or source_geometry.isEmpty():
                    geometry = QgsGeometry()
                    use_geo_transform = True
                else:
                    geometry = source_geometry
            else:
                geometry = QgsGeometry()
                use_geo_transform = True

            if geometry.isEmpty() and mr_lon_field and mr_lat_field:
                geometry = make_point_geometry(
                    mr_feature[mr_lon_field], mr_feature[mr_lat_field]
                )
                use_geo_transform = True

            if geometry.isEmpty():
                continue

            geometry = transform_geometry_with(
                geometry, transform_geo if use_geo_transform else transform_mr
            )
            xy = point_xy_from_geometry(geometry)
            if xy is None:
                continue

            point_working = QgsGeometry.fromPointXY(xy)
            if not circle.intersects(point_working):
                continue

            mr_in_corridor += 1
            cell_key = normalise_key(mr_feature[mr_cell_field])
            hub = hubs.get(cell_key)
            if hub is None:
                unmatched_mr += 1
                continue

            fid = int(mr_feature.id())
            mr_storage_xy = point_xy_from_geometry(
                transform_geometry_with(point_working, transform_storage)
            )
            if mr_storage_xy is None:
                continue

            distance_m = math.hypot(
                xy.x() - hub["xy"].x(), xy.y() - hub["xy"].y()
            )

            line_storage = QgsGeometry.fromPolylineXY(
                [hub["storage_xy"], mr_storage_xy]
            )
            hubline_batch.append(
                self.store.new_feature(
                    "HubLines",
                    common
                    + [
                        hub["site_id"],
                        hub["site_cell"],
                        cell_key,
                        str(mr_feature[mr_cell_field] or ""),
                        fid,
                        hub["band"],
                        hub["sector"],
                        self._as_float(mr_feature[rsrp_field])
                        if rsrp_field
                        else None,
                        self._as_float(mr_feature[rsrq_field])
                        if rsrq_field
                        else None,
                        self._as_int(mr_feature[count_field])
                        if count_field
                        else None,
                        distance_m,
                    ],
                )
            )
            hubline_batch[-1].setGeometry(line_storage)

            mr_batch.append(
                self.store.new_feature(
                    "MR_Selected",
                    common
                    + [
                        fid,
                        str(mr_feature[mr_cell_field] or ""),
                        self._as_float(mr_feature[rsrp_field])
                        if rsrp_field
                        else None,
                        self._as_float(mr_feature[rsrq_field])
                        if rsrq_field
                        else None,
                        self._as_int(mr_feature[count_field])
                        if count_field
                        else None,
                        distance_m,
                    ],
                )
            )
            mr_batch[-1].setGeometry(QgsGeometry.fromPointXY(mr_storage_xy))
            lines_created += 1

            if len(hubline_batch) >= self.BATCH_SIZE:
                self.store.append_features(
                    "MR_Selected", mr_batch, progress_callback=progress_callback
                )
                self.store.append_features(
                    "HubLines", hubline_batch, progress_callback=progress_callback
                )
                mr_batch = []
                hubline_batch = []
                if progress_reporter:
                    progress_reporter.report(
                        stage="Writing scratch layers",
                        detail="{:,} lines written".format(lines_created),
                        value=lines_created,
                    )

        if progress_reporter:
            progress_reporter.report(
                stage="Scanning MR candidates",
                detail="{:,} scanned · {:,} in corridor · {:,} lines".format(
                    mr_scanned, mr_in_corridor, lines_created
                ),
                force=True,
            )

        if hubline_batch:
            self.store.append_features(
                "MR_Selected", mr_batch, progress_callback=progress_callback
            )
            self.store.append_features(
                "HubLines", hubline_batch, progress_callback=progress_callback
            )
            if progress_reporter:
                progress_reporter.report(
                    stage="Writing scratch layers",
                    detail="{:,} lines written".format(lines_created),
                    value=lines_created,
                    force=True,
                )

        circle_storage = transform_geometry_with(circle, transform_storage)
        hotspot_feature = self.store.new_feature(
            "Hotspots", common + [hotspot_lat, hotspot_lon, buffer_m]
        )
        hotspot_feature.setGeometry(circle_storage)
        self.store.append_features(
            "Hotspots", [hotspot_feature], progress_callback=progress_callback
        )
        if progress_reporter:
            progress_reporter.report(
                stage="Writing scratch layers",
                detail="hotspot circle written · {:,} lines".format(lines_created),
                force=True,
            )

        notes = [
            "hotspot lat={}, lon={}; MR scanned={}".format(
                hotspot_lat, hotspot_lon, mr_scanned
            )
        ]
        if unmatched_mr:
            notes.append("{} MR points had no SITE cell match".format(unmatched_mr))
        if duplicate_hub_keys:
            notes.append(
                "{} duplicate SITE cell keys were ignored".format(duplicate_hub_keys)
            )
        note_text = "; ".join(notes)

        self.store.log_run(
            [
                run_id,
                route_uid,
                route_name,
                run_date,
                created_at,
                buffer_value,
                buffer_unit,
                buffer_m,
                working_epsg,
                storage_authid,
                mr_in_corridor,
                lines_created,
                unmatched_mr,
                duplicate_hub_keys,
                "done",
                note_text,
            ]
        )

        if progress_reporter:
            progress_reporter.report(
                stage="Finalizing run",
                detail="run {} · {:,} lines".format(run_id, lines_created),
                force=True,
            )
        return {
            "run_id": run_id,
            "run_date": run_date,
            "route_uid": route_uid,
            "route_name": route_name,
            "hotspot_lat": hotspot_lat,
            "hotspot_lon": hotspot_lon,
            "working_epsg": working_epsg,
            "buffer_m": buffer_m,
            "mr_in_corridor": mr_in_corridor,
            "lines_created": lines_created,
            "unmatched_mr": unmatched_mr,
            "duplicate_hub_keys": duplicate_hub_keys,
            "notes": note_text,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _field_indices(layer, names):
        fields = layer.fields()
        indices = []
        for name in names:
            if not name:
                continue
            index = fields.indexFromName(name)
            if index >= 0 and index not in indices:
                indices.append(index)
        return indices

    @staticmethod
    def _bbox_expression(lon_field, lat_field, rectangle):
        if rectangle is None or rectangle.isEmpty():
            return ""

        def quote(name):
            return '"{}"'.format(str(name).replace('"', '""'))

        return (
            "{lon} >= {xmin} AND {lon} <= {xmax} AND "
            "{lat} >= {ymin} AND {lat} <= {ymax}"
        ).format(
            lon=quote(lon_field),
            lat=quote(lat_field),
            xmin=rectangle.xMinimum(),
            xmax=rectangle.xMaximum(),
            ymin=rectangle.yMinimum(),
            ymax=rectangle.yMaximum(),
        )

    @staticmethod
    def _as_float(value):
        if value is None or value == "":
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _as_int(value):
        if value is None or value == "":
            return None
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None
