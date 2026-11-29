import unittest

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsGeometry,
    QgsPointXY,
)

from .fixtures import make_site_mr_layers, processor_params
from .qgis_env import ensure_qgis, reset_project

ensure_qgis()

from drive_test_hublines.core.processor import HubLineProcessor
from drive_test_hublines.core.scratch_store import ScratchStore


class Reporter:
    def __init__(self, throttle_ms=0):
        self.events = []
        self.throttle_ms = throttle_ms

    def report(self, stage=None, detail="", value=None, maximum=None, force=False):
        self.events.append((stage, detail, value, maximum))

    def finish(self, detail=""):
        self.events.append(("Finished", detail, None, None))


class ProcessorTests(unittest.TestCase):
    def setUp(self):
        ensure_qgis()
        self.project, _ = reset_project()
        self.project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self.store = ScratchStore(self.project, QgsCoordinateReferenceSystem("EPSG:4326"))
        self.processor = HubLineProcessor(self.store, self.project)
        self.site, self.mr = make_site_mr_layers()

    def test_route_run_creates_site_to_mr_line(self):
        params = processor_params(self.site, self.mr)
        params["route_geometry"] = QgsGeometry.fromPolylineXY(
            [QgsPointXY(107.4, -6.6), QgsPointXY(107.6, -6.4)]
        )
        params["route_crs"] = QgsCoordinateReferenceSystem("EPSG:4326")

        reporter = Reporter()
        summary = self.processor.run(params, progress_reporter=reporter)

        self.assertEqual(summary["lines_created"], 1)
        self.assertEqual(summary["unmatched_mr"], 0)
        self.assertEqual(self.store.layer("HubLines").featureCount(), 1)
        self.assertEqual(self.store.layer("MR_Selected").featureCount(), 1)
        self.assertEqual(self.store.layer("Corridors").featureCount(), 1)

        line = next(self.store.layer("HubLines").getFeatures())
        points = line.geometry().asPolyline()
        self.assertAlmostEqual(points[0].x(), 107.5, places=6)
        self.assertAlmostEqual(points[0].y(), -6.5, places=6)
        self.assertAlmostEqual(points[1].x(), 107.5005, places=6)
        self.assertAlmostEqual(points[1].y(), -6.5005, places=6)

        stages = [event[0] for event in reporter.events]
        for expected in (
            "Preparing CRS and buffer",
            "Loading SITE hubs",
            "Scanning MR candidates",
            "Writing scratch layers",
            "Finalizing run",
        ):
            self.assertIn(expected, stages)


if __name__ == "__main__":
    unittest.main()
