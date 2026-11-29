# Regression tests

Curated headless tests for Drive Test Link Tools. They use only in-memory QGIS
layers; the Excel test writes to a temporary directory and removes it.

## Run

Use the QGIS Python interpreter:

```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" run_tests.py
```

Run it from the repository root. The QGIS LTR Python launcher sets the paths that a bare `python.exe` does not. `QGIS_PREFIX_PATH` can override the local QGIS prefix if needed.

## Included

- `test_analysis.py` — weights, thresholds, ranges, bad spots, focus, new share columns
- `test_analysis_ui.py` — dock tabs, tables, colours, narrow layout, Excel workbook
- `test_processor.py` — route run, hub direction, progress reporting
- `test_hotspot.py` — hotspot run and hub direction
- `test_field_refresh.py` — field selection preserved on refresh
- `test_route_naming.py` — default and custom route name increments
- `test_progress.py` — reporter throttling and dock progress strip

No test writes a result into the plugin folder and no GitHub operation is performed.
