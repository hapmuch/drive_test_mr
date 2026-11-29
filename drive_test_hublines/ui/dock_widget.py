"""Dockable control panel for the plugin."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from qgis.PyQt.QtCore import QBuffer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from qgis.core import QgsProject, QgsVectorLayer

from ..core.analysis import (
    category_color,
    format_distance,
    format_weight,
)
from ..core.compat import (
    DOCK_ALLOWED_SIDES,
    ORIENTATION_VERTICAL,
    SCROLLBAR_ALWAYS_OFF,
    SIZE_POLICY_EXPANDING,
    SIZE_POLICY_FIXED,
    SIZE_POLICY_IGNORED,
    SORT_ASCENDING,
)
from ..core.utils import find_field


class AnalysisTableWidgetItem(QTableWidgetItem):
    """Table cell that sorts by a numeric value instead of its display text."""

    def __init__(self, text, sort_value=None, color=None):
        super().__init__(str(text))
        self._sort_value = sort_value
        self._analysis_color = tuple(color) if color is not None else None
        if color is not None:
            self.setBackground(QColor(*color))

    def __lt__(self, other):
        mine = self._sort_value
        theirs = getattr(other, "_sort_value", None)
        if mine is not None and theirs is not None:
            try:
                return float(mine) < float(theirs)
            except (TypeError, ValueError):
                pass
        return super().__lt__(other)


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

        self.progress_widget = QWidget()
        progress_layout = QHBoxLayout(self.progress_widget)
        progress_layout.setContentsMargins(8, 6, 8, 0)
        progress_layout.setSpacing(6)
        self.progress_label = QLabel("Working…")
        self.progress_label.setSizePolicy(
            QSizePolicy(SIZE_POLICY_IGNORED, SIZE_POLICY_FIXED)
        )
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedWidth(110)
        progress_layout.addWidget(self.progress_label, 1)
        progress_layout.addWidget(self.progress_bar)
        self.progress_widget.setVisible(False)

        self.tabs = QTabWidget()
        root_widget = QWidget()
        root_layout = QVBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self.progress_widget)
        root_layout.addWidget(self.tabs, 1)
        self.setWidget(root_widget)

        self.capture_container = QWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.capture_container)
        self.tabs.addTab(self.scroll, "Capture")

        self.analysis_container = QWidget()
        self.analysis_container.setMinimumWidth(0)
        self.analysis_container.setSizePolicy(
            QSizePolicy(SIZE_POLICY_IGNORED, SIZE_POLICY_EXPANDING)
        )
        self.analysis_scroll = QScrollArea()
        self.analysis_scroll.setWidgetResizable(True)
        self.analysis_scroll.setHorizontalScrollBarPolicy(SCROLLBAR_ALWAYS_OFF)
        self.analysis_scroll.setWidget(self.analysis_container)
        self.tabs.addTab(self.analysis_scroll, "Analysis")
        self.container = self.capture_container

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
        self.on_recalculate_analysis = None
        self.on_focus_rectangle = None
        self.on_focus_polygon = None
        self.on_clear_focus = None
        self._capturing = False
        self._picking_hotspot = False
        self._focus_active = False
        self._busy = False
        self._hotspot_order = "Lat, Lon"
        self._last_result = None
        self._analysis_display = "m/km"
        self.canvas = None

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

        self._build_analysis_ui()

    def _build_analysis_ui(self):
        root = QVBoxLayout(self.analysis_container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        settings_box = QGroupBox("Analysis settings and scope")
        form = QFormLayout(settings_box)

        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["All runs", "Current run", "Focus area"])
        self.run_combo = QComboBox()

        self.exclude_spin = QSpinBox()
        self.exclude_spin.setRange(0, 1000000)
        self.exclude_spin.setValue(0)
        self.exclude_spin.setToolTip(
            "Skip MR rows whose mr_count is less than or equal to this value."
        )

        self.rsrp_bad_spin = QDoubleSpinBox()
        self.rsrp_bad_spin.setRange(-200.0, 0.0)
        self.rsrp_bad_spin.setDecimals(1)
        self.rsrp_bad_spin.setValue(-110.0)
        self.rsrp_bad_spin.setSuffix(" dBm")

        self.rsrq_bad_spin = QDoubleSpinBox()
        self.rsrq_bad_spin.setRange(-40.0, 0.0)
        self.rsrq_bad_spin.setDecimals(1)
        self.rsrq_bad_spin.setValue(-16.0)
        self.rsrq_bad_spin.setSuffix(" dB")

        self.display_unit_combo = QComboBox()
        self.display_unit_combo.addItems(["Auto", "m / km", "yd / mi"])

        self.grid_spin = QDoubleSpinBox()
        self.grid_spin.setRange(1.0, 1000.0)
        self.grid_spin.setDecimals(1)
        self.grid_spin.setValue(20.0)
        self.grid_spin.setSuffix(" m")

        self.min_bad_spin = QDoubleSpinBox()
        self.min_bad_spin.setRange(0.0, 1000000.0)
        self.min_bad_spin.setDecimals(1)
        self.min_bad_spin.setValue(1.0)

        shrinkable = QSizePolicy(SIZE_POLICY_IGNORED, SIZE_POLICY_FIXED)
        self.recalculate_button = QPushButton("Recalculate analysis")
        self.export_button = QPushButton("Export to Excel")
        self.recalculate_button.setSizePolicy(shrinkable)
        self.export_button.setSizePolicy(shrinkable)
        self.export_button.setToolTip(
            "Export every analysis table to one .xlsx workbook. If a focus "
            "area is active, only the focused results are exported."
        )
        self.analysis_status = QLabel("No analysis yet.")

        form.addRow("Scope", self.scope_combo)
        form.addRow("Run", self.run_combo)
        form.addRow("Exclude MR count ≤", self.exclude_spin)
        form.addRow("RSRP bad if <", self.rsrp_bad_spin)
        form.addRow("RSRQ bad if <", self.rsrq_bad_spin)
        form.addRow("Distance display", self.display_unit_combo)
        form.addRow("Bad-spot grid size", self.grid_spin)
        form.addRow("Min bad weight per cell", self.min_bad_spin)
        form.addRow(self.recalculate_button)
        form.addRow(self.export_button)
        form.addRow(self.analysis_status)
        root.addWidget(settings_box)

        self.analysis_tabs = QTabWidget()
        self.analysis_tabs.setSizePolicy(
            QSizePolicy(SIZE_POLICY_IGNORED, SIZE_POLICY_EXPANDING)
        )
        root.addWidget(self.analysis_tabs)

        summary_tab = QWidget()
        summary_layout = QVBoxLayout(summary_tab)
        self.summary_table = self._new_table(["Metric", "Value"])
        summary_layout.addWidget(self.summary_table)
        self.analysis_tabs.addTab(summary_tab, "Summary")

        signals_tab = QWidget()
        signals_layout = QVBoxLayout(signals_tab)
        signals_layout.setContentsMargins(0, 0, 0, 0)

        self.signals_splitter = QSplitter(ORIENTATION_VERTICAL)
        self.signals_splitter.setChildrenCollapsible(False)
        signals_layout.addWidget(self.signals_splitter)

        def signal_section(label, table, minimum_height):
            section = QWidget()
            section_layout = QVBoxLayout(section)
            section_layout.setContentsMargins(0, 0, 0, 0)
            section_layout.setSpacing(4)
            section_layout.addWidget(QLabel(label))
            section_layout.addWidget(table)
            section.setMinimumHeight(minimum_height)
            return section

        self.rsrp_table = self._new_table(["RSRP range", "MR weight", "Share %"])
        self.rsrq_table = self._new_table(["RSRQ range", "MR weight", "Share %"])
        self.distance_stats_table = self._new_table(["Statistic", "Value"])
        self.distance_bands_table = self._new_table(
            ["Distance range", "MR weight", "Share %"]
        )
        self.distance_note = QLabel(
            "Distance ranges use canonical metres. Values above use the "
            "selected display unit (m/km, yd/mi, or Auto from the buffer unit)."
        )

        distance_section = QWidget()
        distance_layout = QVBoxLayout(distance_section)
        distance_layout.setContentsMargins(0, 0, 0, 0)
        distance_layout.setSpacing(4)
        distance_layout.addWidget(
            QLabel("SITE-to-MR distance (weighted by mr_count)")
        )
        distance_layout.addWidget(self.distance_stats_table)
        distance_layout.addWidget(self.distance_bands_table)
        distance_layout.addWidget(self.distance_note)
        distance_section.setMinimumHeight(180)

        self.signals_splitter.addWidget(
            signal_section(
                "RSRP ranges (weighted by mr_count)", self.rsrp_table, 110
            )
        )
        self.signals_splitter.addWidget(
            signal_section(
                "RSRQ ranges (weighted by mr_count)", self.rsrq_table, 110
            )
        )
        self.signals_splitter.addWidget(distance_section)
        self.signals_splitter.setStretchFactor(0, 1)
        self.signals_splitter.setStretchFactor(1, 1)
        self.signals_splitter.setStretchFactor(2, 2)

        self.analysis_tabs.addTab(signals_tab, "Signals & distance")

        cells_tab = QWidget()
        cells_layout = QVBoxLayout(cells_tab)
        self.cells_table = self._new_table(
            [
                "SITE ID",
                "MR cell",
                "MR weight",
                "Share %",
                "Avg RSRP",
                "Avg RSRQ",
                "Bad %",
                "Avg distance",
            ]
        )
        cells_layout.addWidget(self.cells_table)
        self.analysis_tabs.addTab(cells_tab, "Dominant cells")

        bad_tab = QWidget()
        bad_layout = QVBoxLayout(bad_tab)
        self.bad_table = self._new_table(
            [
                "Run",
                "Route",
                "SITE ID",
                "Total",
                "Bad",
                "Bad %",
                "Bad trigger",
                "Worst RSRP",
                "Worst RSRQ",
                "Dominant cell",
                "Avg distance",
                "Run share %",
                "Scope share %",
            ]
        )
        bad_layout.addWidget(self.bad_table)
        self.analysis_tabs.addTab(bad_tab, "Bad spots")

        focus_tab = QWidget()
        focus_layout = QVBoxLayout(focus_tab)
        focus_box = QGroupBox("Focus area tools")
        focus_form = QFormLayout(focus_box)

        focus_buttons = QHBoxLayout()
        self.rect_focus_button = QPushButton("Draw rectangle")
        self.polygon_focus_button = QPushButton("Draw polygon")
        self.clear_focus_button = QPushButton("Clear focus")
        focus_buttons.addWidget(self.rect_focus_button)
        focus_buttons.addWidget(self.polygon_focus_button)
        focus_buttons.addWidget(self.clear_focus_button)
        focus_wrap = QWidget()
        focus_wrap.setLayout(focus_buttons)

        self.use_selection_check = QCheckBox(
            "Use current QGIS selection on MR_Selected"
        )
        self.focus_info = QTextEdit()
        self.focus_info.setReadOnly(True)
        self.focus_info.setMinimumHeight(90)

        focus_form.addRow(focus_wrap)
        focus_form.addRow(self.use_selection_check)
        focus_form.addRow(self.focus_info)
        focus_layout.addWidget(focus_box)
        self.analysis_tabs.addTab(focus_tab, "Focus")

    @staticmethod
    def _new_table(headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionsClickable(True)
        table.setAlternatingRowColors(True)
        table.setSortingEnabled(True)
        # Column widths must not force the whole Analysis panel wider than the
        # dock; each table keeps its own horizontal scrollbar instead.
        table.setSizePolicy(
            QSizePolicy(SIZE_POLICY_IGNORED, SIZE_POLICY_EXPANDING)
        )
        table.setMinimumWidth(0)
        return table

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

        self.recalculate_button.clicked.connect(self._recalculate_requested)
        self.export_button.clicked.connect(self._export_analysis_clicked)
        self.rect_focus_button.clicked.connect(self._focus_rectangle_clicked)
        self.polygon_focus_button.clicked.connect(self._focus_polygon_clicked)
        self.clear_focus_button.clicked.connect(self._clear_focus_clicked)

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

    def start_progress(self):
        """Show the run progress strip in an indeterminate state."""
        self.progress_label.setText("Working…")
        self.progress_bar.setRange(0, 0)
        self.progress_widget.setVisible(True)

    def set_progress(self, stage=None, detail="", value=None, maximum=None):
        """Update the progress label and bar from a ProgressReporter event."""
        parts = [str(stage)] if stage else []
        if detail:
            parts.append(str(detail))
        self.progress_label.setText(" · ".join(parts) or "Working…")

        try:
            limit = None if maximum is None else int(maximum)
        except (TypeError, ValueError):
            limit = None
        if limit is None or limit <= 0:
            self.progress_bar.setRange(0, 0)
            return

        try:
            current = 0 if value is None else int(value)
        except (TypeError, ValueError):
            current = 0
        self.progress_bar.setRange(0, limit)
        self.progress_bar.setValue(min(max(0, current), limit))

    def end_progress(self):
        """Hide the progress strip after a run finishes or fails."""
        self.progress_widget.setVisible(False)
        self.progress_bar.setRange(0, 0)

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

        focus_idle = available and not self._focus_active
        self.rect_focus_button.setEnabled(focus_idle)
        self.polygon_focus_button.setEnabled(focus_idle)
        self.clear_focus_button.setEnabled(available)

    def set_resolved_crs(self, text):
        self.resolved_crs_label.setText("Resolved: {}".format(text))

    def log_message(self, message):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append("[{}] {}".format(stamp, message))

    def set_map_canvas(self, canvas):
        """Give the dock access to the map canvas for the Excel Map sheet."""
        self.canvas = canvas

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

    def populate_runs(self, rows):
        """Fill the run selector from ``(run_id, route_name)`` pairs."""
        current = self.run_combo.currentData()
        self.run_combo.clear()
        for run_id, route_name in rows:
            self.run_combo.addItem(
                "Run {} — {}".format(run_id, route_name), int(run_id)
            )
        if current is not None:
            for index in range(self.run_combo.count()):
                if self.run_combo.itemData(index) == current:
                    self.run_combo.setCurrentIndex(index)
                    return

    def analysis_settings(self):
        settings = {
            "exclude_mr_count": self.exclude_spin.value(),
            "rsrp_bad": self.rsrp_bad_spin.value(),
            "rsrq_bad": self.rsrq_bad_spin.value(),
            "display_unit": self.display_unit_combo.currentText(),
            "grid_size_m": self.grid_spin.value(),
            "min_bad_weight": self.min_bad_spin.value(),
            "scope": self.scope_combo.currentText(),
            "run_id": self.run_combo.currentData(),
            "use_selection": self.use_selection_check.isChecked(),
        }
        return settings

    def set_scope(self, scope):
        index = self.scope_combo.findText(scope)
        if index >= 0:
            self.scope_combo.setCurrentIndex(index)

    def set_focus_active(self, active):
        self._focus_active = bool(active)
        self.rect_focus_button.setEnabled(not self._focus_active and not self._busy)
        self.polygon_focus_button.setEnabled(not self._focus_active and not self._busy)
        self.clear_focus_button.setEnabled(not self._busy)

    def set_focus_info(self, text):
        self.focus_info.setPlainText(str(text or ""))

    def set_analysis_status(self, text):
        self.analysis_status.setText(str(text or ""))

    @staticmethod
    def _fill_rows(table, rows, values=None, colors=None):
        """Fill a table; values/colour maps are keyed by (row, column)."""
        table.setSortingEnabled(False)
        table.setRowCount(0)
        values = values or {}
        colors = colors or {}
        for row_index, row in enumerate(rows):
            table.insertRow(row_index)
            for column, value in enumerate(row):
                key = (row_index, column)
                table.setItem(
                    row_index,
                    column,
                    AnalysisTableWidgetItem(
                        value, values.get(key), colors.get(key)
                    ),
                )
        table.resizeRowsToContents()
        table.horizontalHeader().setSortIndicator(-1, SORT_ASCENDING)
        table.setSortingEnabled(True)

    def set_analysis_results(self, result):
        self._last_result = result
        settings = result.get("settings", {})
        display = settings.get("display_unit", "Auto")
        if str(display).strip().lower().startswith("auto"):
            display = "yd/mi" if self.unit_combo.currentText() == "yd" else "m/km"
        self._analysis_display = display

        summary = result.get("summary", {})
        total = summary.get("mr_weight", 0.0) or 0.0

        def stat_text(stat, key="avg", decimals=2):
            value = (stat or {}).get(key)
            if value is None:
                return "--"
            return "{:.{}f}".format(value, decimals)

        def distance_text(stat, key="avg"):
            return format_distance((stat or {}).get(key), display)

        rsrp = summary.get("rsrp") or {}
        rsrq = summary.get("rsrq") or {}
        distance = summary.get("distance") or {}

        summary_data = [
            ("Scope", result.get("scope", "All runs"), None, None),
            ("Hub lines", summary.get("lines", 0), summary.get("lines", 0), None),
            ("SITE IDs", summary.get("site_ids", 0), summary.get("site_ids", 0), None),
            ("MR weight", format_weight(total), total, None),
            (
                "Bad MR weight",
                format_weight(summary.get("bad_weight", 0.0)),
                summary.get("bad_weight", 0.0),
                None,
            ),
            (
                "Bad %",
                "{:.1f}%".format(summary.get("bad_pct", 0.0)),
                summary.get("bad_pct", 0.0),
                None,
            ),
            (
                "Cells with good MRs",
                summary.get("good_cells", 0),
                summary.get("good_cells", 0),
                None,
            ),
            (
                "Cells 100% bad",
                summary.get("all_bad_cells", 0),
                summary.get("all_bad_cells", 0),
                None,
            ),
            (
                "RSRP avg (dBm)",
                stat_text(rsrp),
                rsrp.get("avg"),
                category_color("rsrp", rsrp.get("avg")),
            ),
            (
                "RSRP min (dBm)",
                stat_text(rsrp, "min", 0),
                rsrp.get("min"),
                category_color("rsrp", rsrp.get("min")),
            ),
            (
                "RSRP max (dBm)",
                stat_text(rsrp, "max", 0),
                rsrp.get("max"),
                category_color("rsrp", rsrp.get("max")),
            ),
            (
                "RSRQ avg (dB)",
                stat_text(rsrq),
                rsrq.get("avg"),
                category_color("rsrq", rsrq.get("avg")),
            ),
            (
                "RSRQ min (dB)",
                stat_text(rsrq, "min", 0),
                rsrq.get("min"),
                category_color("rsrq", rsrq.get("min")),
            ),
            (
                "RSRQ max (dB)",
                stat_text(rsrq, "max", 0),
                rsrq.get("max"),
                category_color("rsrq", rsrq.get("max")),
            ),
            ("Distance avg", distance_text(distance), distance.get("avg"), None),
            ("Distance min", distance_text(distance, "min"), distance.get("min"), None),
            ("Distance P50", distance_text(distance, "p50"), distance.get("p50"), None),
            ("Distance P90", distance_text(distance, "p90"), distance.get("p90"), None),
            ("Distance max", distance_text(distance, "max"), distance.get("max"), None),
        ]
        self._fill_rows(
            self.summary_table,
            [(label, text) for label, text, _, _ in summary_data],
            values={(index, 1): value for index, (_, _, value, _) in enumerate(summary_data) if value is not None},
            colors={(index, 1): color for index, (_, _, _, color) in enumerate(summary_data) if color is not None},
        )

        def bin_rows(items, kind=None):
            rows = []
            values = {}
            colors = {}
            for index, item in enumerate(items):
                rows.append(
                    (
                        item["label"],
                        format_weight(item["weight"]),
                        "{:.1f}%".format(
                            (100.0 * item["weight"] / total) if total else 0.0
                        ),
                    )
                )
                values[(index, 0)] = item["lower"]
                values[(index, 1)] = item["weight"]
                values[(index, 2)] = (
                    (100.0 * item["weight"] / total) if total else 0.0
                )
                if kind:
                    colors[(index, 0)] = category_color(kind, item["lower"])
            return rows, values, colors

        for table, key, kind in (
            (self.rsrp_table, "rsrp_bins", "rsrp"),
            (self.rsrq_table, "rsrq_bins", "rsrq"),
            (self.distance_bands_table, "distance_bins", None),
        ):
            rows, values, colors = bin_rows(result.get(key, []), kind)
            self._fill_rows(table, rows, values, colors)

        distance_data = [
            ("Min", distance_text(distance, "min"), distance.get("min")),
            ("P50", distance_text(distance, "p50"), distance.get("p50")),
            ("Avg", distance_text(distance), distance.get("avg")),
            ("P90", distance_text(distance, "p90"), distance.get("p90")),
            ("Max", distance_text(distance, "max"), distance.get("max")),
        ]
        self._fill_rows(
            self.distance_stats_table,
            [(label, text) for label, text, _ in distance_data],
            values={(index, 1): value for index, (_, _, value) in enumerate(distance_data) if value is not None},
        )

        cell_rows = []
        cell_values = {}
        cell_colors = {}
        for index, cell in enumerate(result.get("cells", [])):
            rsrp_avg = (cell.get("rsrp") or {}).get("avg")
            rsrq_avg = (cell.get("rsrq") or {}).get("avg")
            distance_avg = (cell.get("distance") or {}).get("avg")
            cell_rows.append(
                (
                    cell.get("site_id", "(blank)"),
                    cell["mr_cell"],
                    format_weight(cell["weight"]),
                    "{:.1f}%".format(cell["share_pct"]),
                    stat_text(cell.get("rsrp")),
                    stat_text(cell.get("rsrq")),
                    "{:.1f}%".format(cell["bad_pct"]),
                    format_distance(distance_avg, display),
                )
            )
            cell_values[(index, 2)] = cell["weight"]
            cell_values[(index, 3)] = cell["share_pct"]
            cell_values[(index, 4)] = rsrp_avg
            cell_values[(index, 5)] = rsrq_avg
            cell_values[(index, 6)] = cell["bad_pct"]
            cell_values[(index, 7)] = distance_avg
            cell_colors[(index, 4)] = category_color("rsrp", rsrp_avg)
            cell_colors[(index, 5)] = category_color("rsrq", rsrq_avg)
        self._fill_rows(
            self.cells_table, cell_rows, cell_values, cell_colors
        )

        bad_rows = []
        bad_values = {}
        bad_colors = {}
        for index, feature in enumerate(result.get("bad_spots", [])):
            spot = feature["values"]
            bad_rows.append(
                (
                    spot[0],
                    spot[1],
                    spot[13] if len(spot) > 13 else "(blank)",
                    format_weight(spot[5]),
                    format_weight(spot[6]),
                    "{:.1f}%".format(spot[7]),
                    spot[14] if len(spot) > 14 else "",
                    "--" if spot[8] is None else "{:.0f}".format(spot[8]),
                    "--" if spot[9] is None else "{:.0f}".format(spot[9]),
                    spot[10],
                    format_distance(spot[11], display),
                    "{:.1f}%".format(spot[15])
                    if len(spot) > 15 and spot[15] is not None
                    else "--",
                    "{:.1f}%".format(spot[16])
                    if len(spot) > 16 and spot[16] is not None
                    else "--",
                )
            )
            bad_values[(index, 0)] = spot[0]
            bad_values[(index, 3)] = spot[5]
            bad_values[(index, 4)] = spot[6]
            bad_values[(index, 5)] = spot[7]
            bad_values[(index, 7)] = spot[8]
            bad_values[(index, 8)] = spot[9]
            bad_values[(index, 10)] = spot[11]
            if len(spot) > 15:
                bad_values[(index, 11)] = spot[15]
            if len(spot) > 16:
                bad_values[(index, 12)] = spot[16]
            bad_colors[(index, 7)] = category_color("rsrp", spot[8])
            bad_colors[(index, 8)] = category_color("rsrq", spot[9])
        self._fill_rows(self.bad_table, bad_rows, bad_values, bad_colors)

    def _map_extent_rows(self):
        """Describe the extent shown by the map canvas at export time."""
        if self.canvas is None:
            return [("Source", "Map canvas unavailable")]
        try:
            rect = self.canvas.extent()
            crs = QgsProject.instance().crs()
            return [
                ("Source", "Current QGIS map canvas; Drive Test dock excluded"),
                ("CRS", crs.authid() or crs.description() or "Unknown"),
                ("Scale", "1:{:,.0f}".format(self.canvas.scale())),
                ("X minimum", rect.xMinimum()),
                ("X maximum", rect.xMaximum()),
                ("Y minimum", rect.yMinimum()),
                ("Y maximum", rect.yMaximum()),
                ("Captured at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ]
        except Exception:
            return [("Source", "Map extent unavailable")]

    def _map_image_bytes(self):
        """Return a PNG snapshot of the map canvas only, without the dock."""
        if self.canvas is None:
            return None
        try:
            pixmap = self.canvas.grab()
            if pixmap.isNull():
                return None
            buffer = QBuffer()
            mode_owner = getattr(QBuffer, "OpenModeFlag", QBuffer)
            buffer.open(mode_owner.ReadWrite)
            if not pixmap.save(buffer, "PNG"):
                return None
            return bytes(buffer.data())
        except Exception:
            return None

    def _export_analysis_clicked(self):
        if self._last_result is None:
            self.log_message("Run or recalculate an analysis before exporting.")
            return
        default_name = "drive_test_analysis_{}.xlsx".format(
            datetime.now().strftime("%Y%m%d")
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export analysis to Excel",
            default_name,
            "Excel workbook (*.xlsx)",
        )
        if not path:
            return
        path = str(path)
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            self.write_analysis_workbook(path)
            self.log_message("Analysis exported to: {}".format(path))
        except Exception as error:
            self.log_message("Excel export failed: {}".format(error))

    def write_analysis_workbook(self, path):
        """Write every current analysis table to one .xlsx workbook."""
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
            from openpyxl.utils import get_column_letter
        except ImportError as error:
            raise RuntimeError("openpyxl is required for Excel export") from error

        workbook = Workbook()
        workbook.remove(workbook.active)
        sheets = [
            ("Summary", self.summary_table),
            ("RSRP ranges", self.rsrp_table),
            ("RSRQ ranges", self.rsrq_table),
            ("Distance stats", self.distance_stats_table),
            ("Distance ranges", self.distance_bands_table),
            ("Dominant cells", self.cells_table),
            ("Bad spots", self.bad_table),
        ]
        for name, table in sheets:
            sheet = workbook.create_sheet(name)
            widths = []
            for column in range(table.columnCount()):
                header = table.horizontalHeaderItem(column)
                title = header.text() if header else "Column {}".format(column + 1)
                widths.append(len(title))
                cell = sheet.cell(row=1, column=column + 1, value=title)
                cell.font = Font(bold=True)
                cell.alignment = Alignment(horizontal="center")
            for row in range(table.rowCount()):
                for column in range(table.columnCount()):
                    item = table.item(row, column)
                    text = item.text() if item is not None else ""
                    cell = sheet.cell(row=row + 2, column=column + 1, value=text)
                    color = getattr(item, "_analysis_color", None)
                    if color:
                        cell.fill = PatternFill(
                            "solid",
                            fgColor="FF{:02X}{:02X}{:02X}".format(*color),
                        )
                    widths[column] = max(widths[column], len(text))
            for column, width in enumerate(widths, start=1):
                sheet.column_dimensions[get_column_letter(column)].width = min(
                    max(width + 2, 10), 60
                )
            sheet.freeze_panes = "A2"

        settings_sheet = workbook.create_sheet("Settings")
        settings_sheet.append(["Setting", "Value"])
        result = self._last_result or {}
        settings = result.get("settings", {})
        setting_rows = [
            ("Scope", result.get("scope", "")),
            ("Focus area active", "Yes" if self._focus_active else "No"),
            ("Distance display", self._analysis_display),
            ("Exclude MR count ≤", settings.get("exclude_mr_count")),
            ("RSRP bad if <", settings.get("rsrp_bad")),
            ("RSRQ bad if <", settings.get("rsrq_bad")),
            ("Bad-spot grid size (m)", settings.get("grid_size_m")),
            ("Min bad weight per cell", settings.get("min_bad_weight")),
            ("Exported at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ]
        for label, value in setting_rows:
            settings_sheet.append([label, value])
        settings_sheet.column_dimensions["A"].width = 28
        settings_sheet.column_dimensions["B"].width = 24
        settings_sheet.freeze_panes = "A2"

        map_sheet = workbook.create_sheet("Map")
        map_sheet.append(["Map extent", "Value"])
        for label, value in self._map_extent_rows():
            map_sheet.append([label, value])
        map_sheet["A1"].font = Font(bold=True)
        map_sheet["B1"].font = Font(bold=True)
        map_sheet.column_dimensions["A"].width = 24
        map_sheet.column_dimensions["B"].width = 52
        for row in range(5, 9):
            map_sheet.cell(row=row, column=2).number_format = "0.000000"

        image_bytes = self._map_image_bytes()
        if image_bytes:
            from openpyxl.drawing.image import Image as ExcelImage

            image = ExcelImage(BytesIO(image_bytes))
            scale = min(
                1.0,
                1000.0 / float(image.width or 1),
                560.0 / float(image.height or 1),
            )
            image.width = int((image.width or 1) * scale)
            image.height = int((image.height or 1) * scale)
            map_sheet.add_image(image, "D2")
        else:
            map_sheet["A11"] = "Map image unavailable; extent metadata only."

        workbook.save(path)
        return path

    def _recalculate_requested(self):
        if self.on_recalculate_analysis:
            self.on_recalculate_analysis()

    def _focus_rectangle_clicked(self):
        if self.on_focus_rectangle:
            self.on_focus_rectangle()

    def _focus_polygon_clicked(self):
        if self.on_focus_polygon:
            self.on_focus_polygon()

    def _clear_focus_clicked(self):
        if self.on_clear_focus:
            self.on_clear_focus()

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
