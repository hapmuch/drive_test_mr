import unittest

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtWidgets import QComboBox
from qgis.core import QgsField

from .qgis_env import ensure_qgis

ensure_qgis()

from drive_test_hublines.ui.dock_widget import HubLinesDockWidget


class FakeLayer:
    def __init__(self, names):
        self._fields = [QgsField(name, QVariant.String) for name in names]

    def fields(self):
        return self._fields


class FieldRefreshTests(unittest.TestCase):
    def test_selection_is_preserved_when_field_still_exists(self):
        fill = HubLinesDockWidget._fill_field_combo
        site = FakeLayer(["SITE ID", "MSC", "Cellname", "Longitude", "Latitude"])
        candidates = ["SiteID", "SITE NAME", "Dummy4", "Dummy5"]

        combo = QComboBox()
        fill(combo, site, candidates)
        self.assertEqual(combo.currentText(), "SITE ID")

        combo.setCurrentText("MSC")
        fill(combo, site, candidates)
        self.assertEqual(combo.currentText(), "MSC")

        switch = FakeLayer(["SITE ID", "Longitude", "Latitude"])
        fill(combo, switch, candidates)
        self.assertEqual(combo.currentText(), "SITE ID")

        fresh = QComboBox()
        fill(fresh, site, candidates)
        self.assertEqual(fresh.currentText(), "SITE ID")

        empty = QComboBox()
        fill(empty, None, candidates)
        self.assertEqual(empty.count(), 0)
        self.assertEqual(empty.currentText(), "")


if __name__ == "__main__":
    unittest.main()
