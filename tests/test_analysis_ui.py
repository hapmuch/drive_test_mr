import tempfile
import unittest
from pathlib import Path

from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
)
from qgis.gui import QgsMapCanvas

from .qgis_env import ensure_qgis, reset_project

ensure_qgis()

from drive_test_hublines.core.compat import (
    ORIENTATION_VERTICAL,
    SCROLLBAR_ALWAYS_OFF,
    SIZE_POLICY_IGNORED,
)
from drive_test_hublines.core.scratch_store import ScratchStore
from drive_test_hublines.plugin import DriveTestHubLinesPlugin


class FakeIface:
    def __init__(self):
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsProject.instance().crs())

    def mainWindow(self):
        return self.window

    def mapCanvas(self):
        return self.canvas

    def addPluginToMenu(self, *args):
        pass

    def addToolBarIcon(self, action):
        pass

    def removeToolBarIcon(self, action):
        pass

    def removePluginMenu(self, *args):
        pass

    def addDockWidget(self, area, dock):
        self.window.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        self.window.removeDockWidget(dock)


class AnalysisUiTests(unittest.TestCase):
    def setUp(self):
        ensure_qgis()
        self.project, self.crs = reset_project()
        self.iface = FakeIface()
        self.plugin = DriveTestHubLinesPlugin(self.iface)
        self.plugin.initGui()
        self.plugin.canvas = self.iface.canvas
        self.dock = self.plugin.dock
        self._populate()

    def tearDown(self):
        self.plugin.unload()

    def _populate(self):
        store = ScratchStore(self.project, self.crs)
        self.plugin.store = store

        log = store.new_feature(
            "RunLog",
            [
                1,
                "uid1",
                "Route 1",
                "2026-11-28",
                "2026-11-28 10:00:00",
                10.0,
                "m",
                10.0,
                "EPSG:32649",
                "EPSG:32649",
                4,
                4,
                0,
                0,
                "ok",
                "",
            ],
        )
        store.append_features("RunLog", [log])

        for fid, cell, rsrp, rsrq, count, x, y in [
            (101, "CELL_A", -112.0, -12.0, 3, 1005.0, 2005.0),
            (102, "CELL_A", -108.0, -17.0, 2, 1009.0, 2009.0),
            (107, "CELL_A", -95.0, -10.0, 1, 1007.0, 2007.0),
            (103, "CELL_B", -95.0, -10.0, 4, 1040.0, 2040.0),
        ]:
            values = [
                1,
                "uid1",
                "Route 1",
                "2026-11-28",
                10.0,
                "m",
                "EPSG:32649",
                "EPSG:32649",
                "S1",
                "S1_C1",
                cell.upper(),
                cell,
                fid,
                "L18",
                "",
                rsrp,
                rsrq,
                count,
                150.0,
            ]
            feature = store.new_feature("HubLines", values)
            feature.setGeometry(
                QgsGeometry.fromPolylineXY(
                    [QgsPointXY(100.0, 100.0), QgsPointXY(x, y)]
                )
            )
            store.append_features("HubLines", [feature])

        self.plugin.populate_runs()
        self.plugin.recalculate_analysis()

    def _summary_value(self, label):
        for row in range(self.dock.summary_table.rowCount()):
            item = self.dock.summary_table.item(row, 0)
            if item is not None and item.text() == label:
                return self.dock.summary_table.item(row, 1).text()
        self.fail("Missing summary row: {}".format(label))

    def test_tab_layout_tables_and_colors(self):
        dock = self.dock
        self.assertEqual(dock.tabs.count(), 2)
        self.assertEqual(dock.tabs.tabText(0), "Capture")
        self.assertEqual(dock.tabs.tabText(1), "Analysis")
        self.assertEqual(dock.analysis_scroll.horizontalScrollBarPolicy(), SCROLLBAR_ALWAYS_OFF)
        self.assertEqual(dock.analysis_container.minimumWidth(), 0)
        self.assertEqual(dock.signals_splitter.orientation(), ORIENTATION_VERTICAL)
        self.assertEqual(dock.signals_splitter.count(), 3)
        self.assertEqual(
            [dock.analysis_tabs.tabText(i) for i in range(dock.analysis_tabs.count())],
            ["Summary", "Signals & distance", "Dominant cells", "Bad spots", "Focus"],
        )
        for table in (
            dock.summary_table,
            dock.rsrp_table,
            dock.rsrq_table,
            dock.distance_stats_table,
            dock.distance_bands_table,
            dock.cells_table,
            dock.bad_table,
        ):
            self.assertTrue(table.isSortingEnabled())
            self.assertEqual(table.sizePolicy().horizontalPolicy(), SIZE_POLICY_IGNORED)

        self.assertEqual(dock.bad_table.horizontalHeaderItem(11).text(), "Run share %")
        self.assertEqual(dock.bad_table.horizontalHeaderItem(12).text(), "Scope share %")
        self.assertEqual(dock.bad_table.columnCount(), 13)
        self.assertEqual(dock.bad_table.item(0, 2).text(), "S1")
        self.assertEqual(dock.bad_table.item(0, 4).text(), "5")
        self.assertEqual(dock.bad_table.item(0, 6).text(), "RSRP & RSRQ")
        self.assertEqual(dock.bad_table.item(0, 11).text(), "100.0%")
        self.assertEqual(dock.bad_table.item(0, 12).text(), "100.0%")
        self.assertEqual(dock.bad_table.item(0, 7)._analysis_color, (239, 7, 50))
        self.assertEqual(dock.rsrp_table.item(0, 0)._analysis_color, (239, 7, 50))
        self.assertEqual(self._summary_value("Cells with good MRs"), "1")
        self.assertEqual(self._summary_value("Cells 100% bad"), "0")

    def test_narrow_dock_does_not_clip_controls(self):
        dock = self.dock
        self.iface.window.resize(900, 600)
        self.iface.window.show()
        dock.show()
        dock.setFixedWidth(360)
        dock.tabs.setCurrentIndex(1)
        from qgis.PyQt.QtWidgets import QApplication

        QApplication.processEvents()
        self.assertLessEqual(
            dock.analysis_container.width(), dock.analysis_scroll.viewport().width()
        )
        for button in (dock.recalculate_button, dock.export_button):
            self.assertGreater(button.visibleRegion().boundingRect().width(), 0)
            self.assertLessEqual(
                button.width(), dock.analysis_scroll.viewport().width()
            )

    def test_excel_workbook_contains_all_tables_and_new_columns(self):
        from openpyxl import load_workbook

        self.plugin.canvas.setExtent(QgsRectangle(1000.0, 2000.0, 1200.0, 2200.0))
        expected_extent = self.plugin.canvas.extent()

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analysis.xlsx"
            self.assertEqual(self.dock.write_analysis_workbook(str(path)), str(path))
            workbook = load_workbook(str(path))
            self.assertEqual(
                workbook.sheetnames,
                [
                    "Summary",
                    "RSRP ranges",
                    "RSRQ ranges",
                    "Distance stats",
                    "Distance ranges",
                    "Dominant cells",
                    "Bad spots",
                    "Settings",
                    "Map",
                ],
            )
            bad = workbook["Bad spots"]
            self.assertEqual(bad.max_column, 13)
            self.assertEqual(bad["C2"].value, "S1")
            self.assertEqual(bad["G2"].value, "RSRP & RSRQ")
            self.assertEqual(bad["L2"].value, "100.0%")
            self.assertEqual(bad["M2"].value, "100.0%")
            self.assertEqual(
                workbook["RSRP ranges"]["A2"].fill.fgColor.rgb, "FFEF0732"
            )
            self.assertEqual(workbook["Settings"]["B2"].value, "All runs")
            self.assertEqual(workbook["Map"]["A1"].value, "Map extent")
            self.assertEqual(workbook["Map"]["B3"].value, "EPSG:32649")
            self.assertAlmostEqual(
                workbook["Map"]["B5"].value, expected_extent.xMinimum(), places=6
            )
            self.assertEqual(len(workbook["Map"]._images), 1)
            workbook.close()

    def test_threshold_change_recomputes_bad_spots(self):
        self.dock.rsrq_bad_spin.setValue(-18.0)
        self.plugin.recalculate_analysis()
        self.assertEqual(self.dock.bad_table.item(0, 4).text(), "3")
        self.assertEqual(self.dock.bad_table.item(0, 6).text(), "RSRP")

        self.dock.rsrp_bad_spin.setValue(-120.0)
        self.plugin.recalculate_analysis()
        self.assertEqual(self.dock.bad_table.rowCount(), 0)
        self.assertEqual(self.plugin.store.layer("BadSpots").featureCount(), 0)


if __name__ == "__main__":
    unittest.main()
