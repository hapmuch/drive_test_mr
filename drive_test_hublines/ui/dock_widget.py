"""Dockable control panel for the plugin."""

from __future__ import annotations

from datetime import datetime

from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from qgis.core import QgsProject, QgsVectorLayer

from ..core.compat import DOCK_ALLOWED_SIDES
from ..core.utils import find_field


class HubLinesDockWidget(QDockWidget):
    """Right-side dock panel with its own vertical scroll area.

    The scroll area keeps the panel compact enough that QGIS's bottom status
    bar, including the CRS/EPSG widget, stays visible.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DriveTestHubLinesDock")
        self.setAllowedAreas(DOCK_ALLOWED_SIDES)
        self.setMinimumWidth(360)

        self.container = QWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.container)
        self.setWidget(self.scroll)

        self.on_new_route = None
        self.on_finish_route = None
        self.on_undo_vertex = None
        self.on_cancel_route = None
        self.on_run_last = None
        self.on_refresh = None
        self.on_crs_changed = None
        self.on_pick_hotspot = None
        self.on_cancel_hotspot_pick = None
        self.on_create_hotspot = None
        self._capturing = False
        self._picking_hotspot = False
        self._busy = False
        self._hotspot_order = "Lat, Lon"

        self._build_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QVBoxLayout(self.container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ---------------- Sources ----------------
        source_box = QGroupBox("1. Source layers and join fields")
        source_form = QFormLayout(source_box)

        self.site_layer_combo = QComboBox()
        self.mr_layer_combo = QComboBox()
        source_form.addRow("SITE layer", self.site_layer_combo)
        source_form.addRow("MR layer", self.mr_layer_combo)

        self.site_cell_combo = QComboBox()
        self.mr_cell_combo = QComboBox()
        self.site_id_combo = QComboBox()
        self.site_lon_combo = QComboBox()
        self.site_lat_combo = QComboBox()
        self.mr_lon_combo = QComboBox()
        self.mr_lat_combo = QComboBox()

        source_form.addRow("SITE cell field", self.site_cell_combo)
        source_form.addRow("MR cell field", self.mr_cell_combo)
        source_form.addRow("SITE ID field", self.site_id_combo)
        source_form.addRow("SITE lon field", self.site_lon_combo)
        source_form.addRow("SITE lat field", self.site_lat_combo)
        source_form.addRow("MR lon field (fallback)", self.mr_lon_combo)
        source_form.addRow("MR lat field (fallback)", self.mr_lat_combo)

        self.refresh_button = QPushButton("Refresh loaded layers")
        source_form.addRow(self.refresh_button)
        root.addWidget(source_box)

        # ---------------- Buffer / CRS ----------------
        buffer_box = QGroupBox("2. Buffer and coordinate system")
        buffer_form = QFormLayout(buffer_box)

        self.buffer_spin = QDoubleSpinBox()
        self.buffer_spin.setDecimals(3)
        self.buffer_spin.setRange(0.001, 100000.0)
        self.buffer_spin.setValue(15.0)
        self.buffer_spin.setSuffix("")

        self.unit_combo = QComboBox()
        self.unit_combo.addItems(["m", "yd"])

        self.crs_combo = QComboBox()
        self.crs_combo.addItems(["Auto UTM", "Project CRS", "Custom EPSG"])
        self.custom_epsg_edit = QLineEdit("32749")
        self.custom_epsg_edit.setEnabled(False)

        self.resolved_crs_label = QLabel("Resolved: --")

        width_row = QHBoxLayout()
        width_row.addWidget(self.buffer_spin)
        width_row.addWidget(self.unit_combo)
        width_wrap = QWidget()
        width_wrap.setLayout(width_row)

        buffer_form.addRow("Buffer width", width_wrap)
        buffer_form.addRow("Working CRS", self.crs_combo)
        buffer_form.addRow("Custom EPSG", self.custom_epsg_edit)
        buffer_form.addRow(self.resolved_crs_label)
        root.addWidget(buffer_box)

        # ---------------- Routes ----------------
        route_box = QGroupBox("3. Route capture")
        route_form = QFormLayout(route_box)

        self.route_name_edit = QLineEdit("Route 1")
        route_form.addRow("Route name", self.route_name_edit)

        buttons_row = QHBoxLayout()
        self.new_route_button = QPushButton("New route")
        self.finish_button = QPushButton("Finish && run")
        self.undo_button = QPushButton("Undo vertex")
        self.cancel_button = QPushButton("Cancel")

        self.finish_button.setEnabled(False)
        self.undo_button.setEnabled(False)
        self.cancel_button.setEnabled(False)

        buttons_row.addWidget(self.new_route_button)
        buttons_row.addWidget(self.finish_button)
        buttons_row.addWidget(self.undo_button)
        buttons_row.addWidget(self.cancel_button)
        buttons_wrap = QWidget()
        buttons_wrap.setLayout(buttons_row)

        self.immediate_check = QCheckBox("Run immediately on finish")
        self.immediate_check.setChecked(True)
        self.vertex_label = QLabel("Vertices: 0")
        self.run_last_button = QPushButton("Re-run last route (new run)")

        route_form.addRow(buttons_wrap)
        route_form.addRow(self.immediate_check)
        route_form.addRow(self.vertex_label)
        route_form.addRow(self.run_last_button)
        root.addWidget(route_box)

        # ---------------- Hotspot ----------------
        hotspot_box = QGroupBox("4. Hotspot circle")
        hotspot_form = QFormLayout(hotspot_box)

        self.hotspot_name_edit = QLineEdit("Hotspot 1")
        hotspot_form.addRow("Hotspot name", self.hotspot_name_edit)

        self.hotspot_order_combo = QComboBox()
        self.hotspot_order_combo.addItems(["Lat, Lon", "Lon, Lat"])
        hotspot_form.addRow("Coordinate order", self.hotspot_order_combo)

        self.hotspot_coord_label = QLabel("Lat, Lon")
        self.hotspot_coord_edit = QLineEdit()
        self._apply_hotspot_placeholder("Lat, Lon")
        hotspot_form.addRow(self.hotspot_coord_label, self.hotspot_coord_edit)

        hotspot_buttons_row = QHBoxLayout()
        self.pick_hotspot_button = QPushButton("Pick on map")
        self.cancel_hotspot_pick_button = QPushButton("Cancel pick")
        self.create_hotspot_button = QPushButton("Create hotspot circle")
        self.pick_hotspot_button.setToolTip(
            "Click once on the map to fill the coordinate field. The previous "
            "map tool is restored automatically."
        )
        self.create_hotspot_button.setToolTip(
            "Create a buffer circle, select MR points inside it, and create "
            "SITE-to-MR hub lines."
        )
        self.cancel_hotspot_pick_button.setEnabled(False)
        hotspot_buttons_row.addWidget(self.pick_hotspot_button)
        hotspot_buttons_row.addWidget(self.cancel_hotspot_pick_button)
        hotspot_buttons_row.addWidget(self.create_hotspot_button)
        hotspot_buttons_wrap = QWidget()
        hotspot_buttons_wrap.setLayout(hotspot_buttons_row)
        hotspot_form.addRow(hotspot_buttons_wrap)
        hotspot_form.addRow(
            QLabel("Uses buffer width/unit and working CRS from section 2.")
        )
        root.addWidget(hotspot_box)

        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(110)
        self.log.setMaximumHeight(180)
        root.addWidget(QLabel("Run log"))
        root.addWidget(self.log)

    def _connect_signals(self):
        self.site_layer_combo.currentIndexChanged.connect(self._layers_changed)
        self.mr_layer_combo.currentIndexChanged.connect(self._layers_changed)
        self.refresh_button.clicked.connect(self._refresh_requested)
        self.crs_combo.currentIndexChanged.connect(self._crs_combo_changed)
        self.custom_epsg_edit.textChanged.connect(self._crs_value_changed)

        self.new_route_button.clicked.connect(self._new_route)
        self.finish_button.clicked.connect(self._finish_route)
        self.undo_button.clicked.connect(self._undo_vertex)
        self.cancel_button.clicked.connect(self._cancel_route)
        self.run_last_button.clicked.connect(self._run_last)

        self.hotspot_order_combo.currentTextChanged.connect(
            self._hotspot_order_changed
        )
        self.pick_hotspot_button.clicked.connect(self._pick_hotspot_clicked)
        self.cancel_hotspot_pick_button.clicked.connect(
            self._cancel_hotspot_pick_clicked
        )
        self.create_hotspot_button.clicked.connect(self._create_hotspot_clicked)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def refresh_layers(self):
        """Repopulate layer combos from the current QGIS project."""
        old_site = self.site_layer_combo.currentData()
        old_mr = self.mr_layer_combo.currentData()

        self.site_layer_combo.clear()
        self.mr_layer_combo.clear()

        project = QgsProject.instance()
        loaded = []
        for layer in project.mapLayers().values():
            if not isinstance(layer, QgsVectorLayer):
                continue
            provider = layer.dataProvider()
            if provider is None or provider.name() != "ogr":
                continue
            source = str(layer.source() or "").lower()
            if ".gpkg" not in source:
                continue
            loaded.append(layer)

        loaded.sort(key=lambda item: item.name().lower())
        for layer in loaded:
            self.site_layer_combo.addItem(layer.name(), layer.id())
            self.mr_layer_combo.addItem(layer.name(), layer.id())

        self._select_by_id(self.site_layer_combo, old_site)
        self._select_by_id(self.mr_layer_combo, old_mr)
        self._populate_fields()

    def site_layer(self):
        return self._selected_layer(self.site_layer_combo)

    def mr_layer(self):
        return self._selected_layer(self.mr_layer_combo)

    def set_next_route_name(self, name):
        self.route_name_edit.setText(str(name))

    def set_next_hotspot_name(self, name):
        self.hotspot_name_edit.setText(str(name))

    def set_capture_active(self, active):
        self._capturing = bool(active)
        self._apply_button_state()

    def set_hotspot_picking(self, active):
        self._picking_hotspot = bool(active)
        self._apply_button_state()

    def set_hotspot_coordinates(self, lat, lon):
        lat = float(lat)
        lon = float(lon)
        if self.hotspot_order_combo.currentText() == "Lat, Lon":
            text = "{:.7f}, {:.7f}".format(lat, lon)
        else:
            text = "{:.7f}, {:.7f}".format(lon, lat)
        self.hotspot_coord_edit.setText(text)

    @staticmethod
    def _parse_hotspot_pair(text, order):
        raw = str(text or "").replace("°", "").strip()
        parts = [part.strip() for part in raw.split(",")]
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise ValueError(
                "Enter two comma-separated numbers, e.g. "
                "'-6.9555000, 108.5765000'."
            )
        try:
            first = float(parts[0])
            second = float(parts[1])
        except ValueError:
            raise ValueError("Coordinate values must be numbers.")

        if order == "Lat, Lon":
            lat, lon = first, second
        else:
            lon, lat = first, second
        if not -90.0 <= lat <= 90.0:
            raise ValueError("Latitude must be between -90 and 90.")
        if not -180.0 <= lon <= 180.0:
            raise ValueError("Longitude must be between -180 and 180.")
        return lat, lon

    def parsed_hotspot_coordinates(self):
        return self._parse_hotspot_pair(
            self.hotspot_coord_edit.text(),
            self.hotspot_order_combo.currentText(),
        )

    def hotspot_values(self):
        order = self.hotspot_order_combo.currentText()
        try:
            lat, lon = self.parsed_hotspot_coordinates()
        except ValueError:
            lat, lon = None, None
        return {
            "hotspot_name": self.hotspot_name_edit.text().strip(),
            "hotspot_order": order,
            "hotspot_text": self.hotspot_coord_edit.text().strip(),
            "hotspot_lat": lat,
            "hotspot_lon": lon,
        }

    def set_vertex_count(self, count):
        self.vertex_label.setText("Vertices: {}".format(count))

    def set_busy(self, busy):
        """Prevent re-entrant clicks while a run is being processed."""
        self._busy = bool(busy)
        self._apply_button_state()

    def _apply_button_state(self):
        available = not self._busy
        route_idle = available and not self._capturing and not self._picking_hotspot
        hotspot_idle = available and not self._capturing and not self._picking_hotspot

        self.new_route_button.setEnabled(route_idle)
        self.finish_button.setEnabled(available and self._capturing)
        self.undo_button.setEnabled(available and self._capturing)
        self.cancel_button.setEnabled(available and self._capturing)
        self.run_last_button.setEnabled(route_idle)

        self.pick_hotspot_button.setEnabled(hotspot_idle)
        self.cancel_hotspot_pick_button.setEnabled(
            available and self._picking_hotspot
        )
        self.create_hotspot_button.setEnabled(hotspot_idle)

    def set_resolved_crs(self, text):
        self.resolved_crs_label.setText("Resolved: {}".format(text))

    def log_message(self, message):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append("[{}] {}".format(stamp, message))

    def values(self):
        values = {
            "site_layer": self.site_layer(),
            "mr_layer": self.mr_layer(),
            "site_cell_field": self.site_cell_combo.currentText(),
            "mr_cell_field": self.mr_cell_combo.currentText(),
            "site_id_field": self.site_id_combo.currentText(),
            "site_lon_field": self.site_lon_combo.currentText(),
            "site_lat_field": self.site_lat_combo.currentText(),
            "mr_lon_field": self.mr_lon_combo.currentText(),
            "mr_lat_field": self.mr_lat_combo.currentText(),
            "buffer_value": self.buffer_spin.value(),
            "buffer_unit": self.unit_combo.currentText(),
            "crs_mode": self.crs_combo.currentText(),
            "custom_epsg": self.custom_epsg_edit.text(),
            "route_name": self.route_name_edit.text().strip(),
            "run_immediately": self.immediate_check.isChecked(),
        }
        values.update(self.hotspot_values())
        return values

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _selected_layer(combo):
        layer_id = combo.currentData()
        if not layer_id:
            return None
        return QgsProject.instance().mapLayer(layer_id)

    @staticmethod
    def _select_by_id(combo, layer_id):
        if not layer_id:
            return
        for index in range(combo.count()):
            if combo.itemData(index) == layer_id:
                combo.setCurrentIndex(index)
                return

    def _apply_hotspot_placeholder(self, order):
        if order == "Lat, Lon":
            self.hotspot_coord_label.setText("Lat, Lon")
            self.hotspot_coord_edit.setPlaceholderText(
                "-6.9555000, 108.5765000"
            )
            self.hotspot_coord_edit.setToolTip(
                "Enter latitude, longitude separated by a comma."
            )
        else:
            self.hotspot_coord_label.setText("Lon, Lat")
            self.hotspot_coord_edit.setPlaceholderText(
                "108.5765000, -6.9555000"
            )
            self.hotspot_coord_edit.setToolTip(
                "Enter longitude, latitude separated by a comma."
            )

    def _populate_fields(self):
        site = self.site_layer()
        mr = self.mr_layer()

        self._fill_field_combo(
            self.site_cell_combo, site, ["Cellname", "Cell Name", "Cellname_DUMMY"]
        )
        self._fill_field_combo(self.mr_cell_combo, mr, ["Cell Name", "Cellname"])
        self._fill_field_combo(
            self.site_id_combo, site, ["SiteID", "SITE NAME", "Dummy4", "Dummy5"]
        )
        self._fill_field_combo(self.site_lon_combo, site, ["Longitude"])
        self._fill_field_combo(self.site_lat_combo, site, ["Latitude"])
        self._fill_field_combo(self.mr_lon_combo, mr, ["Longitude", "Longitude_2"])
        self._fill_field_combo(self.mr_lat_combo, mr, ["Latitude", "Latitude_2"])

    @staticmethod
    def _fill_field_combo(combo, layer, candidates):
        previous = combo.currentText()
        combo.clear()
        if layer is None:
            return
        names = [field.name() for field in layer.fields()]
        for name in names:
            combo.addItem(name)

        index = combo.findText(previous)
        if previous and index >= 0:
            combo.setCurrentIndex(index)
            return

        preferred = None
        for candidate in candidates:
            preferred = find_field(layer, [candidate])
            if preferred:
                break
        if preferred:
            index = combo.findText(preferred)
            if index >= 0:
                combo.setCurrentIndex(index)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------
    def _layers_changed(self):
        self._populate_fields()
        if self.on_crs_changed:
            self.on_crs_changed()

    def _refresh_requested(self):
        if self.on_refresh:
            self.on_refresh(silent=False)

    def _crs_combo_changed(self):
        custom = self.crs_combo.currentText().lower().startswith("custom")
        self.custom_epsg_edit.setEnabled(custom)
        if self.on_crs_changed:
            self.on_crs_changed()

    def _crs_value_changed(self):
        if self.on_crs_changed:
            self.on_crs_changed()

    def _new_route(self):
        if self.on_new_route:
            self.on_new_route()

    def _finish_route(self):
        if self.on_finish_route:
            self.on_finish_route()

    def _undo_vertex(self):
        if self.on_undo_vertex:
            self.on_undo_vertex()

    def _cancel_route(self):
        if self.on_cancel_route:
            self.on_cancel_route()

    def _run_last(self):
        if self.on_run_last:
            self.on_run_last()

    def _hotspot_order_changed(self, order):
        previous = self._hotspot_order
        if order == previous:
            return
        try:
            lat, lon = self._parse_hotspot_pair(
                self.hotspot_coord_edit.text(), previous
            )
        except ValueError:
            lat, lon = None, None

        self._hotspot_order = order
        self._apply_hotspot_placeholder(order)
        if lat is not None:
            self.set_hotspot_coordinates(lat, lon)

    def _pick_hotspot_clicked(self):
        if self.on_pick_hotspot:
            self.on_pick_hotspot()

    def _cancel_hotspot_pick_clicked(self):
        if self.on_cancel_hotspot_pick:
            self.on_cancel_hotspot_pick()

    def _create_hotspot_clicked(self):
        if self.on_create_hotspot:
            self.on_create_hotspot()
