import unittest

from .qgis_env import ensure_qgis

ensure_qgis()

from drive_test_hublines.core.progress import ProgressReporter
from drive_test_hublines.ui.dock_widget import HubLinesDockWidget


class Reporter:
    def __init__(self):
        self.events = []

    def __call__(self, stage=None, detail="", value=None, maximum=None):
        self.events.append((stage, detail, value, maximum))


class ProgressTests(unittest.TestCase):
    def test_reporter_throttles_but_can_force(self):
        sink = Reporter()
        reporter = ProgressReporter(sink, throttle_ms=100000)
        reporter.report(stage="Preparing CRS and buffer", detail="start")
        reporter.report(stage="Scanning MR candidates", detail="suppressed")
        reporter.report(stage="Scanning MR candidates", detail="forced", force=True)
        reporter.finish(detail="done")

        self.assertEqual(
            [event[0] for event in sink.events],
            ["Preparing CRS and buffer", "Scanning MR candidates", "Finished"],
        )
        self.assertEqual(sink.events[-1][1], "done")

    def test_dock_progress_strip(self):
        dock = HubLinesDockWidget()
        self.assertTrue(dock.progress_widget.isHidden())

        dock.start_progress()
        self.assertFalse(dock.progress_widget.isHidden())
        self.assertEqual(dock.progress_bar.minimum(), 0)
        self.assertEqual(dock.progress_bar.maximum(), 0)

        dock.set_progress(
            stage="Scanning MR candidates", detail="1,000 scanned · 12 lines"
        )
        self.assertIn("Scanning MR candidates", dock.progress_label.text())
        self.assertIn("1,000 scanned", dock.progress_label.text())

        dock.set_progress(stage="Writing scratch layers", value=3, maximum=10)
        self.assertEqual(dock.progress_bar.maximum(), 10)
        self.assertEqual(dock.progress_bar.value(), 3)

        dock.end_progress()
        self.assertTrue(dock.progress_widget.isHidden())


if __name__ == "__main__":
    unittest.main()
