import unittest

from qgis.core import (
    QgsGeometry,
    QgsPointXY,
    QgsRectangle,
)

from .qgis_env import ensure_qgis, reset_project

ensure_qgis()

from drive_test_hublines.core.analysis import (
    analyse,
    category_color,
    format_distance,
    format_weight,
)
from drive_test_hublines.core.scratch_store import ScratchStore


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.project, self.crs = reset_project()
        self.store = ScratchStore(self.project, self.crs)
        self._add_dataset()

    def _add_hub(self, run_id, mr_fid, cell, rsrp, rsrq, count, x, y, distance):
        common = [
            run_id,
            "uid{}".format(run_id),
            "Route {}".format(run_id),
            "2026-11-28",
            10.0,
            "m",
            "EPSG:32649",
            "EPSG:32649",
        ]
        values = common + [
            "S1",
            "S1_C1",
            cell.upper(),
            cell,
            mr_fid,
            "L18",
            "",
            rsrp,
            rsrq,
            count,
            distance,
        ]
        feature = self.store.new_feature("HubLines", values)
        feature.setGeometry(
            QgsGeometry.fromPolylineXY(
                [QgsPointXY(100.0, 100.0), QgsPointXY(x, y)]
            )
        )
        self.store.append_features("HubLines", [feature])

    def _add_dataset(self):
        # Bad cell with one good MR in the same 20 m grid cell.
        self._add_hub(1, 101, "CELL_A", -112.0, -12.0, 3, 1005.0, 2005.0, 150.0)
        self._add_hub(1, 102, "CELL_A", -108.0, -17.0, 2, 1009.0, 2009.0, 160.0)
        self._add_hub(1, 107, "CELL_A", -95.0, -10.0, 1, 1007.0, 2007.0, 155.0)
        # Good cell: no bad weight, so it must not become a BadSpots row.
        self._add_hub(1, 103, "CELL_B", -95.0, -10.0, 4, 1040.0, 2040.0, 200.0)
        # Excluded by default because mr_count is zero.
        self._add_hub(1, 104, "CELL_A", -130.0, -20.0, 0, 1001.0, 2001.0, 120.0)
        # Fully bad cell in run 1 and another run for share denominators.
        self._add_hub(1, 105, "CELL_C", -120.0, -20.0, 5, 1025.0, 2025.0, 180.0)
        self._add_hub(2, 106, "CELL_D", -115.0, -15.0, 2, 1060.0, 2060.0, 220.0)

    def test_formatting_and_colors(self):
        self.assertEqual(format_distance(999, "m / km"), "999 m")
        self.assertEqual(format_distance(1000, "m / km"), "1.00 km")
        self.assertEqual(format_distance(1759 * 0.9144, "yd / mi"), "1759 yd")
        self.assertEqual(format_distance(1760 * 0.9144, "yd / mi"), "1.00 mi")
        self.assertEqual(format_distance(None, "auto"), "--")
        self.assertEqual(format_weight(3.0), "3")
        self.assertEqual(format_weight(2.5), "2.5")
        self.assertEqual(category_color("rsrp", -112.0), (239, 7, 50))
        self.assertEqual(category_color("rsrq", -17.0), (252, 171, 0))
        self.assertEqual(category_color("rsrp", 5.0), (40, 26, 231))

    def test_weighted_summary_and_ranges(self):
        result = analyse(self.store, project=self.project)
        summary = result["summary"]
        self.assertEqual(summary["lines"], 6)
        self.assertEqual(summary["site_ids"], 1)
        self.assertAlmostEqual(summary["mr_weight"], 17.0)
        self.assertAlmostEqual(summary["bad_weight"], 12.0)
        self.assertAlmostEqual(summary["bad_pct"], 100.0 * 12.0 / 17.0)
        self.assertAlmostEqual(summary["distance"]["p50"], 180.0)
        self.assertAlmostEqual(summary["distance"]["p90"], 220.0)

        bins = {item["label"]: item["weight"] for item in result["distance_bins"]}
        self.assertAlmostEqual(bins["100 to 250 m"], 17.0)
        rsrq_bins = {item["label"]: item["weight"] for item in result["rsrq_bins"]}
        self.assertAlmostEqual(rsrq_bins["-18 to -16"], 2.0)

    def test_bad_spots_optional_columns(self):
        result = analyse(self.store, project=self.project)
        spots = {
            (item["values"][0], item["values"][5], item["values"][6]): item["values"]
            for item in result["bad_spots"]
        }
        self.assertEqual(len(spots), 3)

        first = spots[(1, 6.0, 5.0)]
        self.assertEqual(len(first), 17)
        self.assertAlmostEqual(first[5], 6.0)
        self.assertAlmostEqual(first[6], 5.0)
        self.assertAlmostEqual(first[7], 100.0 * 5.0 / 6.0)
        self.assertAlmostEqual(first[15], 50.0)
        self.assertAlmostEqual(first[16], 100.0 * 5.0 / 12.0)
        self.assertEqual(first[14], "RSRP & RSRQ")
        self.assertEqual(first[13], "S1")

        second = spots[(1, 5.0, 5.0)]
        self.assertAlmostEqual(second[15], 50.0)
        self.assertAlmostEqual(second[16], 100.0 * 5.0 / 12.0)

        third = spots[(2, 2.0, 2.0)]
        self.assertAlmostEqual(third[15], 100.0)
        self.assertAlmostEqual(third[16], 100.0 * 2.0 / 12.0)

        summary = result["summary"]
        self.assertEqual(summary["good_cells"], 1)
        self.assertEqual(summary["all_bad_cells"], 2)

    def test_exclusion_thresholds_and_focus(self):
        excluded = analyse(
            self.store, settings={"exclude_mr_count": 3}, project=self.project
        )
        self.assertEqual(excluded["summary"]["lines"], 2)
        self.assertAlmostEqual(excluded["summary"]["bad_weight"], 5.0)

        relaxed = analyse(
            self.store, settings={"rsrq_bad": -18.0}, project=self.project
        )
        self.assertAlmostEqual(relaxed["summary"]["bad_weight"], 10.0)

        focus = QgsGeometry.fromRect(QgsRectangle(1000.0, 2000.0, 1020.0, 2020.0))
        focused = analyse(
            self.store,
            project=self.project,
            focus_geometry=focus,
            focus_crs=self.crs,
        )
        self.assertEqual(focused["summary"]["lines"], 3)
        self.assertAlmostEqual(focused["summary"]["bad_weight"], 5.0)
        self.assertEqual(focused["summary"]["good_cells"], 1)
        self.assertEqual(focused["summary"]["all_bad_cells"], 0)
        self.assertEqual(len(focused["bad_spots"]), 1)


if __name__ == "__main__":
    unittest.main()
