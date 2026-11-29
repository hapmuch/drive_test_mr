import unittest

from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsGeometry,
    QgsPointXY,
)
from qgis.gui import QgsMapCanvas

from .qgis_env import ensure_qgis, reset_project

ensure_qgis()

from drive_test_hublines.plugin import DriveTestHubLinesPlugin


class FakeIface:
    def __init__(self):
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsProjectCrs())

    def mainWindow(self):
        return self.window

    def mapCanvas(self):
        return self.canvas

    def addPluginToMenu(self, *args):
        pass

    def addToolBarIcon(self, action):
        self.toolbar_action = action

    def removeToolBarIcon(self, action):
        self.toolbar_action = None

    def removePluginMenu(self, *args):
        pass

    def addDockWidget(self, area, dock):
        self.window.addDockWidget(area, dock)

    def removeDockWidget(self, dock):
        self.window.removeDockWidget(dock)


def QgsProjectCrs():
    from qgis.core import QgsProject

    return QgsProject.instance().crs()


class RouteNamingTests(unittest.TestCase):
    def setUp(self):
        ensure_qgis()
        self.project, _ = reset_project()
        self.project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.iface = FakeIface()
        self.plugin = DriveTestHubLinesPlugin(self.iface)
        self.plugin.initGui()
        self.plugin.dock.immediate_check.setChecked(False)

    def tearDown(self):
        self.plugin.unload()

    def test_default_and_custom_prefix_increment(self):
        dock = self.plugin.dock
        self.assertEqual(dock.route_name_edit.text(), "Route 1")

        geometry = QgsGeometry.fromPolylineXY(
            [QgsPointXY(0, 0), QgsPointXY(0.001, 0.001)]
        )
        crs = QgsCoordinateReferenceSystem("EPSG:4326")

        dock.route_name_edit.setText("VIP")
        self.plugin.route_finished(geometry, crs)
        self.assertEqual(dock.route_name_edit.text(), "VIP2")
        names = [f["route_name"] for f in self.plugin.store.layer("Routes").getFeatures()]
        self.assertEqual(names, ["VIP1"])

        self.plugin.route_finished(geometry, crs)
        self.assertEqual(dock.route_name_edit.text(), "VIP3")
        names = [f["route_name"] for f in self.plugin.store.layer("Routes").getFeatures()]
        self.assertEqual(names, ["VIP1", "VIP2"])

        self.assertEqual(self.plugin.store.normalized_route_name("VIP9"), "VIP9")
        self.assertEqual(self.plugin.store.normalized_route_name(""), "Route 1")


if __name__ == "__main__":
    unittest.main()
