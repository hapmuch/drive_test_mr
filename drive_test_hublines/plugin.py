"""Plugin entry point for Drive Test Link Tools."""

from __future__ import annotations

import os
import traceback
from datetime import datetime

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QApplication, QMessageBox

from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsProject

from .core.analysis import analyse, format_weight
from .core.compat import CURSOR_WAIT, DOCK_WIDGET_AREA_RIGHT, QAction, is_deleted
from .core.focus_tool import FocusAreaTool
from .core.hotspot_tool import HotspotPickTool
from .core.progress import ProgressReporter
from .core.processor import HubLineProcessor
from .core.route_tool import RouteCaptureTool
from .core.scratch_store import ScratchStore, make_date_group
from .core.utils import choose_auto_utm_crs, transform_geometry
from .ui.dock_widget import HubLinesDockWidget


PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(PLUGIN_DIR, "icon.svg")


class DriveTestHubLinesPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.project = QgsProject.instance()

        self.dock = None
        self.action = None
        self.route_tool = None
        self.hotspot_tool = None
        self.focus_tool = None
        self.previous_map_tool = None
        self.previous_hotspot_tool = None
        self.previous_focus_tool = None
        self.focus_geometry = None
        self.focus_crs = None

        self.store = None
        self.processor = None
        self.last_route_uid = None
        self.last_route_name = None
        self._busy = False

    # ------------------------------------------------------------------
    # QGIS plugin lifecycle
    # ------------------------------------------------------------------
    def initGui(self):
        icon = QIcon(ICON_PATH)
        self.dock = HubLinesDockWidget(self.iface.mainWindow())
        self.dock.set_map_canvas(self.canvas)
        self.dock.setWindowTitle("Drive Test Link Tools")
        self.dock.setWindowIcon(icon)

        self.action = QAction(
            icon, "Drive Test Link Tools", self.iface.mainWindow()
        )
        self.action.setObjectName("DriveTestLinkTools")
        self.action.setToolTip("Drive Test Link Tools")
        self.action.triggered.connect(self.toggle_dock)
        self.iface.addPluginToMenu("&Drive Test Link Tools", self.action)
        self.iface.addToolBarIcon(self.action)
        self.iface.addDockWidget(DOCK_WIDGET_AREA_RIGHT, self.dock)

        self.dock.on_new_route = self.start_route
        self.dock.on_finish_route = self.finish_route
        self.dock.on_undo_vertex = self.undo_vertex
        self.dock.on_cancel_route = self.cancel_route
        self.dock.on_run_last = self.run_last_route
        self.dock.on_refresh = self.refresh
        self.dock.on_crs_changed = self.preview_crs
        self.dock.on_pick_hotspot = self.start_hotspot_pick
        self.dock.on_cancel_hotspot_pick = self.cancel_hotspot_pick
        self.dock.on_create_hotspot = self.create_hotspot
        self.dock.on_recalculate_analysis = self.recalculate_analysis
        self.dock.on_focus_rectangle = self.start_focus_rectangle
        self.dock.on_focus_polygon = self.start_focus_polygon
        self.dock.on_clear_focus = self.clear_focus_area

        self.route_tool = RouteCaptureTool(self.canvas)
        self.route_tool.vertexChanged.connect(self.dock.set_vertex_count)
        self.route_tool.routeFinished.connect(self.route_finished)

        self.hotspot_tool = HotspotPickTool(self.canvas)
        self.hotspot_tool.pointPicked.connect(self.hotspot_picked)

        self.focus_tool = FocusAreaTool(self.canvas)
        self.focus_tool.areaFinished.connect(self.focus_area_finished)
        self.focus_tool.cancelled.connect(self.focus_drawing_cancelled)

        self.refresh(silent=True)
        self.dock.log_message("Plugin ready. Select layers and draw a route.")
        self.dock.show()
        self.dock.raise_()

    def unload(self):
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

        if self.action is not None:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginMenu("&Drive Test Link Tools", self.action)
            self.action.deleteLater()
            self.action = None

        if self.previous_map_tool is not None:
            self.canvas.setMapTool(self.previous_map_tool)
            self.previous_map_tool = None
        if self.previous_hotspot_tool is not None:
            self.canvas.setMapTool(self.previous_hotspot_tool)
            self.previous_hotspot_tool = None
        if self.previous_focus_tool is not None:
            self.canvas.setMapTool(self.previous_focus_tool)
            self.previous_focus_tool = None

        self.route_tool = None
        self.hotspot_tool = None
        self.focus_tool = None

    def toggle_dock(self, checked=None):
        """Show and focus the dock (menu clicks must never hide it)."""
        if self.dock is None:
            return
        self.dock.show()
        self.dock.raise_()
        self.dock.activateWindow()

    def _schedule_refresh(self):
        """Refresh now and again after queued layer-tree/canvas updates."""
        if self.canvas is None or is_deleted(self.canvas):
            return
        self.canvas.refresh()
        QTimer.singleShot(0, self._deferred_refresh)

    def _deferred_refresh(self):
        if self.canvas is None or is_deleted(self.canvas):
            return
        if self.store is not None:
            self.store.refresh_all_layers()
        self.canvas.refresh()

    # ------------------------------------------------------------------
    # UI callbacks
    # ------------------------------------------------------------------
    def refresh(self, silent=False):
        if self.dock is None:
            return
        self.dock.refresh_layers()
        self.ensure_store()
        self.preview_crs()
        if not silent:
            self.dock.log_message("Layer list refreshed.")

    def ensure_store(self):
        """Create the session-only scratch layers once."""
        if self.store is not None and self.processor is not None:
            return
        self.store = ScratchStore(
            self.project, self.canvas.mapSettings().destinationCrs()
        )
        self.processor = HubLineProcessor(self.store, self.project)
        self.dock.set_next_route_name(self.store.normalized_route_name(""))
        self.dock.set_next_hotspot_name(
            "Hotspot {}".format(self.store.next_hotspot_number())
        )
        self.dock.log_message(
            "Using temporary scratch layers. Nothing is written to disk."
        )
        self.populate_runs()

    def preview_crs(self):
        if self.dock is None:
            return
        values = self.dock.values()
        mode = values.get("crs_mode", "Auto UTM")
        try:
            if str(mode).lower().startswith("auto"):
                crs = choose_auto_utm_crs(
                    None, QgsCoordinateReferenceSystem("EPSG:4326"), None
                )
            elif str(mode).lower().startswith("project"):
                crs = QgsCoordinateReferenceSystem(self.canvas.mapSettings().destinationCrs())
            else:
                crs = QgsCoordinateReferenceSystem.fromEpsgId(
                    int(values.get("custom_epsg") or 0)
                )
            label = crs.authid() if crs.isValid() else "invalid CRS"
        except Exception:
            label = "invalid CRS"
        self.dock.set_resolved_crs(label)

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------
    def populate_runs(self):
        if self.store is None or self.dock is None:
            return
        rows = []
        for feature in self.store.layer("RunLog").getFeatures():
            try:
                run_id = int(feature["run_id"])
            except (TypeError, ValueError):
                continue
            rows.append((run_id, str(feature["route_name"] or "")))
        rows.sort(reverse=True)
        self.dock.populate_runs(rows)

    def recalculate_analysis(self):
        if self.store is None or self.dock is None:
            return
        try:
            settings = self.dock.analysis_settings()
            scope = settings.get("scope", "All runs")
            run_id = settings.get("run_id")
            if scope == "Current run" and run_id is None:
                run_id = -1

            selected_fids = None
            if settings.get("use_selection"):
                try:
                    selected_fids = [
                        int(feature["mr_fid"])
                        for feature in self.store.layer("MR_Selected").getSelectedFeatures()
                        if feature["mr_fid"] is not None
                    ]
                except Exception:
                    selected_fids = []
                if not selected_fids:
                    self.dock.log_message(
                        "No MR_Selected features are selected; ignoring "
                        "the selection filter."
                    )
                    selected_fids = None

            result = analyse(
                self.store,
                settings=settings,
                project=self.project,
                scope=scope,
                run_id=run_id,
                focus_geometry=self.focus_geometry,
                focus_crs=self.focus_crs,
                selected_fids=selected_fids,
            )

            features = []
            for item in result["bad_spots"]:
                feature = self.store.new_feature("BadSpots", item["values"])
                feature.setGeometry(item["geometry"])
                features.append(feature)
            self.store.replace_features("BadSpots", features)

            self.dock.set_analysis_results(result)
            summary = result["summary"]
            self.dock.set_analysis_status(
                "{} hub lines | {} MR weight | {} bad ({:.1f}%) | "
                "{} bad-spot cells".format(
                    summary["lines"],
                    format_weight(summary["mr_weight"]),
                    format_weight(summary["bad_weight"]),
                    summary["bad_pct"],
                    len(features),
                )
            )
            self._schedule_refresh()
        except Exception as error:
            self.dock.log_message("Analysis failed: {}".format(error))

    def start_focus_rectangle(self):
        self._start_focus_area("rectangle")

    def start_focus_polygon(self):
        self._start_focus_area("polygon")

    def _start_focus_area(self, shape):
        if self._busy or self.focus_tool is None or self.canvas is None:
            return
        self.ensure_store()
        self.previous_focus_tool = self.canvas.mapTool()
        self.focus_tool.set_shape(shape)
        self.canvas.setMapTool(self.focus_tool)
        self.dock.set_focus_active(True)
        self.dock.set_focus_info(
            "Drawing {}. Left-click and drag for a rectangle; for a polygon "
            "click vertices and right-click or double-click to finish. "
            "Escape cancels.".format(shape)
        )
        self.dock.log_message(
            "Focus area: draw a {} over the MR points.".format(shape)
        )

    def focus_area_finished(self, geometry, source_crs):
        self._restore_focus_tool()
        if self.dock is None or self.store is None:
            return
        self.dock.set_focus_active(False)
        self.focus_geometry = QgsGeometry(geometry)
        self.focus_crs = source_crs

        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        feature = self.store.new_feature(
            "FocusArea", ["Focus area", "Focus area", created_at]
        )
        feature.setGeometry(
            transform_geometry(
                self.focus_geometry, source_crs, self.store.crs, self.project
            )
        )
        self.store.replace_features("FocusArea", [feature])

        self.dock.set_scope("Focus area")
        bounds = geometry.boundingBox()
        self.dock.set_focus_info(
            "Focus area active.\nBBox: {:.3f}, {:.3f} to {:.3f}, {:.3f}\n"
            "CRS: {}".format(
                bounds.xMinimum(),
                bounds.yMinimum(),
                bounds.xMaximum(),
                bounds.yMaximum(),
                source_crs.authid(),
            )
        )
        self.dock.log_message("Focus area set. Analysis now uses the focused MR area.")
        self._schedule_refresh()
        self.recalculate_analysis()

    def _restore_focus_tool(self):
        if self.previous_focus_tool is not None and self.canvas is not None:
            self.canvas.setMapTool(self.previous_focus_tool)
            self.previous_focus_tool = None

    def focus_drawing_cancelled(self):
        self._restore_focus_tool()
        if self.dock is not None:
            self.dock.set_focus_active(False)
            self.dock.set_focus_info(
                "Focus drawing cancelled. Existing focus area is unchanged."
            )
            self.dock.log_message("Focus area drawing cancelled.")

    def clear_focus_area(self):
        if self.store is not None:
            self.store.replace_features("FocusArea", [])
        self.focus_geometry = None
        self.focus_crs = None
        self._restore_focus_tool()
        if self.dock is not None:
            self.dock.set_focus_active(False)
            self.dock.set_scope("All runs")
            self.dock.set_focus_info("No focus area. Analysis uses all MR results.")
            self.dock.log_message("Focus area cleared.")
        self._schedule_refresh()
        self.recalculate_analysis()

    # ------------------------------------------------------------------
    # Route capture
    # ------------------------------------------------------------------
    def start_route(self):
        if self._busy or self.route_tool is None:
            return
        values = self.dock.values()
        if values.get("site_layer") is None or values.get("mr_layer") is None:
            QMessageBox.warning(
                self.dock, "Missing layers", "Select both SITE and MR layers first."
            )
            return

        self.ensure_store()

        route_name = self.store.normalized_route_name(values.get("route_name"))
        values["route_name"] = route_name
        self.dock.set_next_route_name(route_name)

        self.previous_map_tool = self.canvas.mapTool()
        self.canvas.setMapTool(self.route_tool)
        self.dock.set_capture_active(True)
        self.dock.set_vertex_count(0)
        self.dock.log_message(
            "Digitising {}. Click vertices; pan with middle mouse; right-click, "
            "double-click, or press Finish && run.".format(route_name)
        )

    def finish_route(self):
        if self.route_tool is None:
            return
        if not self.route_tool.finish():
            self.dock.log_message("Add at least two vertices before finishing.")

    def undo_vertex(self):
        if self.route_tool is not None:
            self.route_tool.undo_vertex()

    def cancel_route(self):
        if self.route_tool is None:
            return
        self.route_tool.cancel()
        self.dock.set_capture_active(False)
        if self.previous_map_tool is not None:
            self.canvas.setMapTool(self.previous_map_tool)
            self.previous_map_tool = None
        self.dock.log_message("Route cancelled.")

    def route_finished(self, geometry, source_crs):
        was_frozen = self.canvas.isFrozen()
        if not was_frozen:
            self.canvas.freeze(True)
        try:
            self.dock.set_capture_active(False)
            if self.previous_map_tool is not None:
                self.canvas.setMapTool(self.previous_map_tool)
                self.previous_map_tool = None

            values = self.dock.values()
            self.ensure_store()

            route_name = self.store.normalized_route_name(values.get("route_name"))
            values["route_name"] = route_name
            route_uid = self.store.new_route_uid()
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                self.store.add_route(
                    route_uid, route_name, geometry, source_crs, created_at
                )
            except Exception as error:
                self._show_error("Could not store route", error)
                return

            self.last_route_uid = route_uid
            self.last_route_name = route_name
            self.dock.set_next_route_name(
                self.store.next_route_name_after(route_name)
            )

            if values.get("run_immediately", True):
                self._run_route(route_uid, geometry, source_crs, values)
            else:
                self.dock.log_message(
                    "Route {} stored (run {} pending).".format(
                        route_name, self.store.next_run_id()
                    )
                )
        finally:
            if not was_frozen:
                self.canvas.freeze(False)
                self._schedule_refresh()

    # ------------------------------------------------------------------
    # Hotspot picking and processing
    # ------------------------------------------------------------------
    def start_hotspot_pick(self):
        if self._busy or self.dock is None or self.hotspot_tool is None:
            return
        if self.dock.site_layer() is None or self.dock.mr_layer() is None:
            QMessageBox.warning(
                self.dock, "Missing layers", "Select both SITE and MR layers first."
            )
            return

        self.ensure_store()
        self.previous_hotspot_tool = self.canvas.mapTool()
        self.canvas.setMapTool(self.hotspot_tool)
        self.dock.set_hotspot_picking(True)
        self.dock.log_message(
            "Pick hotspot: click once on the map to fill the coordinate field."
        )

    def hotspot_picked(self, lat, lon):
        if self.dock is None:
            return
        self.dock.set_hotspot_coordinates(lat, lon)
        self._restore_hotspot_tool()
        self.dock.set_hotspot_picking(False)
        self.dock.log_message(
            "Hotspot coordinate set: lat={:.7f}, lon={:.7f}. Press Create "
            "hotspot circle.".format(lat, lon)
        )

    def cancel_hotspot_pick(self):
        if self.hotspot_tool is None or self.dock is None:
            return
        self._restore_hotspot_tool()
        self.dock.set_hotspot_picking(False)
        self.dock.log_message("Hotspot pick cancelled.")

    def _restore_hotspot_tool(self):
        if self.previous_hotspot_tool is not None:
            self.canvas.setMapTool(self.previous_hotspot_tool)
            self.previous_hotspot_tool = None

    def create_hotspot(self):
        if self._busy or self.dock is None:
            return
        if self.dock.site_layer() is None or self.dock.mr_layer() is None:
            QMessageBox.warning(
                self.dock, "Missing layers", "Select both SITE and MR layers first."
            )
            return

        try:
            lat, lon = self.dock.parsed_hotspot_coordinates()
        except ValueError as error:
            QMessageBox.warning(
                self.dock, "Invalid hotspot coordinate", str(error)
            )
            return

        self.ensure_store()
        values = self.dock.values()
        values["hotspot_lat"] = lat
        values["hotspot_lon"] = lon
        hotspot_uid = self.store.new_route_uid()
        hotspot_name = values.get("hotspot_name") or "Hotspot {}".format(
            self.store.next_hotspot_number()
        )
        self._run_hotspot(hotspot_uid, hotspot_name, values)

    def _run_hotspot(self, hotspot_uid, hotspot_name, values):
        if self._busy:
            self.dock.log_message("A run is already in progress; click ignored.")
            return
        if self.store is None or self.processor is None:
            self.ensure_store()
        if self.store is None or self.processor is None:
            return

        self._busy = True
        self.dock.set_busy(True)
        self.dock.log_message("Processing… please wait.")
        self.dock.start_progress()
        reporter = ProgressReporter(self.dock.set_progress)
        reporter.report(stage="Preparing", detail="hotspot run", force=True)
        self.dock.repaint()

        canvas_frozen = self.canvas.isFrozen()
        if not canvas_frozen:
            self.canvas.freeze(True)
        QApplication.processEvents()

        cursor_set = False
        try:
            params = dict(values)
            params.update(
                {"hotspot_uid": hotspot_uid, "hotspot_name": hotspot_name}
            )

            QApplication.setOverrideCursor(CURSOR_WAIT)
            cursor_set = True
            QApplication.processEvents()

            summary = self.processor.run_hotspot(
                params,
                progress_callback=QApplication.processEvents,
                progress_reporter=reporter,
            )
            if cursor_set:
                QApplication.restoreOverrideCursor()
                cursor_set = False

            reporter.report(
                stage="Registering results and recalculating",
                detail="hotspot run",
                force=True,
            )
            self._register_results(summary)
            QApplication.processEvents()
            self.dock.log_message(
                "Run {run_id} | {route_name} | hotspot "
                "{hotspot_lat:.7f},{hotspot_lon:.7f} | {working_epsg} | "
                "{buffer_m:.3f} m | MR in circle={mr_in_corridor} | "
                "lines={lines_created}".format(**summary)
            )
            self.dock.set_next_hotspot_name(
                "Hotspot {}".format(self.store.next_hotspot_number())
            )
        except Exception as error:
            if cursor_set:
                QApplication.restoreOverrideCursor()
                cursor_set = False
            self._show_error("Hotspot processing failed", error)
        finally:
            if cursor_set:
                QApplication.restoreOverrideCursor()
            if not canvas_frozen:
                self.canvas.freeze(False)
                self._schedule_refresh()
            self.dock.end_progress()
            self._busy = False
            self.dock.set_busy(False)
            QApplication.processEvents()

    # ------------------------------------------------------------------
    # Processing
    # ------------------------------------------------------------------
    def run_last_route(self):
        if self.last_route_uid is None or self.store is None:
            QMessageBox.warning(self.dock, "No route", "No previous route to re-run.")
            return
        geometry, source_crs, route_name = self.store.route_by_uid(self.last_route_uid)
        if geometry is None:
            QMessageBox.warning(self.dock, "No route", "The stored route was not found.")
            return
        values = self.dock.values()
        values["route_name"] = route_name
        self._run_route(self.last_route_uid, geometry, source_crs, values)

    def _run_route(self, route_uid, geometry, source_crs, values):
        if self._busy:
            self.dock.log_message("A run is already in progress; click ignored.")
            return
        if self.store is None or self.processor is None:
            self.ensure_store()
        if self.store is None or self.processor is None:
            return

        self._busy = True
        self.dock.set_busy(True)
        self.dock.log_message("Processing… please wait.")
        self.dock.start_progress()
        reporter = ProgressReporter(self.dock.set_progress)
        reporter.report(stage="Preparing", detail="route run", force=True)
        self.dock.repaint()

        # Suppress canvas redraws while layers are appended and registered.
        # Rendering thousands of new features mid-run was the main reason the
        # whole QGIS window appeared to hang after a route finished.
        canvas_frozen = self.canvas.isFrozen()
        if not canvas_frozen:
            self.canvas.freeze(True)
        QApplication.processEvents()

        cursor_set = False
        try:
            params = dict(values)
            params.update(
                {
                    "route_geometry": geometry,
                    "route_crs": source_crs,
                    "route_uid": route_uid,
                    "route_name": values.get("route_name") or self.last_route_name,
                }
            )

            QApplication.setOverrideCursor(CURSOR_WAIT)
            cursor_set = True
            QApplication.processEvents()

            # The core pumps the event queue periodically so Qt can repaint
            # the dock instead of appearing permanently unresponsive.
            summary = self.processor.run(
                params,
                progress_callback=QApplication.processEvents,
                progress_reporter=reporter,
            )

            if cursor_set:
                QApplication.restoreOverrideCursor()
                cursor_set = False

            reporter.report(
                stage="Registering results and recalculating",
                detail="route run",
                force=True,
            )
            self._register_results(summary)
            QApplication.processEvents()
            self.dock.log_message(
                "Run {run_id} | {route_name} | {working_epsg} | "
                "{buffer_m:.3f} m | MR in corridor={mr_in_corridor} | "
                "lines={lines_created} | unmatched={unmatched_mr}".format(**summary)
            )
        except Exception as error:
            if cursor_set:
                QApplication.restoreOverrideCursor()
                cursor_set = False
            self._show_error("Hub line processing failed", error)
        finally:
            if cursor_set:
                QApplication.restoreOverrideCursor()
            if not canvas_frozen:
                self.canvas.freeze(False)
                self._schedule_refresh()
            self.dock.end_progress()
            self._busy = False
            self.dock.set_busy(False)
            QApplication.processEvents()

    def _register_results(self, summary):
        date_iso = summary.get("run_date") or datetime.now().strftime("%Y-%m-%d")
        date_obj = datetime.strptime(date_iso, "%Y-%m-%d")
        group_label = "Drive test " + date_obj.strftime("%d-%b-%Y")
        group = make_date_group(self.project, group_label)
        self.store.register_project_layers(self.project, group)
        self._add_filtered_route_layer(
            group,
            summary.get("route_name") or self.last_route_name or "Route",
            date_iso,
        )
        self.populate_runs()
        self.recalculate_analysis()

    def _add_filtered_route_layer(self, group, route_name, date_iso):
        safe_name = str(route_name or "").replace("'", "''")
        expression = "route_name = '{}' AND run_date = '{}'".format(
            safe_name, date_iso
        )
        existing_ids = set()
        for child in group.children():
            if is_deleted(child):
                continue
            get_layer = getattr(child, "layer", None)
            layer = get_layer() if callable(get_layer) else get_layer
            if layer is not None and not is_deleted(layer):
                existing_ids.add(layer.id())

        route_layer = self.store.filtered_layer(route_name or "Route", expression)
        if route_layer.id() in existing_ids:
            return
        self.project.addMapLayer(route_layer, False)
        group.addLayer(route_layer)

    @staticmethod
    def _show_error(title, error):
        detail = "{}: {}".format(type(error).__name__, error)
        trace = traceback.format_exc()
        QMessageBox.critical(None, title, detail + "\n\n" + trace)
