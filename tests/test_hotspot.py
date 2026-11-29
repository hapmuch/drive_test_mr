import unittest

from qgis.core import QgsCoordinateReferenceSystem

from .fixtures import make_site_mr_layers, processor_params
from .qgis_env import ensure_qgis, reset_project

ensure_qgis()

from drive_test_hublines.core.processor import HubLineProcessor
from drive_test_hublines.core.scratch_store import ScratchStore


class HotspotTests(unittest.TestCase):
    def setUp(self):
        ensure_qgis()
        self.project, _ = reset_project()
        self.project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.store = ScratchStore(self.project, QgsCoordinateReferenceSystem("EPSG:4326"))
        self.processor = HubLineProcessor(self.store, self.project)
        self.site, self.mr = make_site_mr_layers()

    def test_hotspot_run_creates_circle_and_hub_line(self):
        params = processor_params(self.site, self.mr, "uidh1", "Hotspot 1")
        params.update(
            {
                "hotspot_uid": "uidh1",
                "hotspot_name": "Hotspot 1",
                "hotspot_lat": -6.5005,
                "hotspot_lon": 107.5005,
            }
        )

        summary = self.processor.run_hotspot(params)

        self.assertEqual(summary["lines_created"], 1)
        self.assertEqual(summary["unmatched_mr"], 0)
        self.assertEqual(self.store.layer("Hotspots").featureCount(), 1)
        self.assertEqual(self.store.layer("HubLines").featureCount(), 1)

        line = next(self.store.layer("HubLines").getFeatures())
        points = line.geometry().asPolyline()
        self.assertAlmostEqual(points[0].x(), 107.5, places=6)
        self.assertAlmostEqual(points[0].y(), -6.5, places=6)
        self.assertAlmostEqual(points[1].x(), 107.5005, places=6)
        self.assertAlmostEqual(points[1].y(), -6.5005, places=6)


if __name__ == "__main__":
    unittest.main()
