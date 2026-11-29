"""Run the curated headless regression suite."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))


def main():
    suite = unittest.defaultTestLoader.discover(
        str(BASE / "tests"), pattern="test_*.py", top_level_dir=str(BASE)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
