# Drive Test Link Tools

QGIS plugin that automates the manual workflow. Current version: **1.0.0**.

1. Draw an ad hoc route (with panning mid-capture), or pick/type a hotspot coordinate.
2. Buffer it by a user-supplied width in **metres or yards**.
3. Select MR points intersecting the corridor or circle.
4. Create **one line per MR measurement** from the matching SITE coordinate to the MR point.
5. Append everything to **temporary in-memory scratch layers** with full run provenance. No result GeoPackage is created.

## Install

1. Run `deploy_plugin.bat` in this folder, or copy `drive_test_hublines` into:
   `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`
2. Restart QGIS.
3. Enable **Drive Test Link Tools** in `Plugins → Manage and Install Plugins → Installed`.
4. Open the right-side dock panel from `Plugins → Drive Test Link Tools`. The panel has **Capture** and **Analysis** tabs, each with its own vertical scroll area and no fixed height cap, like QGIS's other dock panels.

## Before you start

- SITE and MR data must already be loaded in QGIS from GeoPackage layers.
- SITE must have longitude/latitude fields (defaults: `Longitude`, `Latitude`).
- MR may be a point layer, or a layer with lon/lat fields (defaults: `Longitude`, `Latitude`).

## Using the panel

1. **Sources**
   - Choose SITE and MR layers.
   - Confirm field comboboxes:
     - SITE cell field → `Cellname`
     - MR cell field → `Cell Name`
     - SITE ID field → `SiteID` (or `Dummy4` / `Dummy5` if preferred)
   - The MR lon/lat combos are only a fallback when MR geometry is missing.

2. **Buffer and CRS**
   - Enter width and unit (`m` or `yd`).
   - Working CRS:
     - `Auto UTM` — computes UTM from the route only, so a very wide MR layer cannot select a distant UTM zone (your data resolves to EPSG:32749).
     - `Project CRS` — only valid if the project CRS is projected/metric.
     - `Custom EPSG` — enter a projected EPSG code.
   - The label shows the resolved CRS.

3. **Route capture**
   - Click **New route**. On a fresh QGIS session the name is prefilled `Route 1`, then `Route 2`, …
   - If you type your own name, for example `VIP`, it is numbered `VIP1`, `VIP2`, `VIP3`, … for each new route. The default `Route` series is unchanged until you replace it.
   - Click vertices. The temporary line is solid red with small red vertex dots. Pan with **middle mouse**, arrow keys, or Space+drag, then keep clicking.
   - Right-click, double-click, or press **Finish && run** to end the route.
   - **Backspace / Delete** removes the last vertex; **Escape** cancels.
   - **Run immediately on finish** is on by default. Every finish/re-run creates a **new run**, while `route_name` stays stable for that route.

4. **Hotspot circle**
   - The name is prefilled `Hotspot 1`, `Hotspot 2`, …
   - One coordinate textbox takes two numbers separated by a comma.
   - Coordinate order defaults to `Lat, Lon`; switch to `Lon, Lat` if needed. The textbox label and placeholder change, and existing coordinates are reordered for you.
   - Click **Pick on map**, then click once on the map. The coordinate textbox is filled, the previous map tool is restored, and you press **Create hotspot circle** when ready.
   - You can also type WGS84 coordinates directly, for example `-6.9555000, 108.5765000`.
   - **Create hotspot circle** uses the buffer width/unit and working CRS from section 2. It creates the circle, selects MR points inside it, and creates **SITE-to-MR hub lines** by matching the MR cell to the SITE cell, exactly like a route run.
   - Results are added to QGIS as temporary memory layers. Nothing is written to disk. Save them manually from QGIS if you want to keep them.

5. **Analysis** (second dock tab)
   - Choose a scope: **All runs**, **Current run**, or **Focus area**. The run selector lists every recorded run.
   - All KPIs are weighted by `mr_count`. Rows with `mr_count ≤ Exclude MR count` are skipped (default `0`).
   - Defaults from the QML category ramps are embedded: bad means `RSRP < -110 dBm` or `RSRQ < -16 dB`; both thresholds can be edited.
   - **Distance display** is `Auto` (follows the buffer unit), `m / km`, or `yd / mi`. Distances are always stored in metres in `distance_m`; display switches from `m` to `km` at 1000 m and from `yd` to `mi` at 1760 yd.
   - Sub-tabs: **Summary** (weighted totals/averages), **Signals & distance** (RSRP/RSRQ ranges plus SITE-to-MR distance statistics and distance ranges), **Dominant cells** (per SITE ID and `mr_cell`), and **Bad spots** (20 m grid cells whose bad weight meets the minimum, with the dominant SITE ID and a **Bad trigger** of `RSRP`, `RSRQ`, or `RSRP & RSRQ`).
   - Bad spots keeps the original columns and appends **Run share %** and **Scope share %** after **Avg distance**. **Run share %** is the cell's bad weight divided by the total bad weight of the same run in the current scope; **Scope share %** uses the total bad weight across the whole current scope. Both shares are recomputed from `mr_count`, not counted rows.
   - Summary also reports **Cells with good MRs** and **Cells 100% bad**, counted from the same bad-spot grid cells shown in the current scope.
   - Every table column is sortable; numeric columns sort numerically even when they display units or percentages. Wide tables keep their own horizontal scrollbar; the outer Analysis panel does not add a second one, and its settings controls shrink with the dock instead of being clipped.
   - In **Signals & distance**, drag the vertical splitters to resize the RSRP, RSRQ, and distance sections.
   - RSRP/RSRQ range labels and signal value cells use the exact QML category colours from `RSRP Category MOCN_New Range.qml` and `RSRQ Category MOCN.qml`.
   - **Export to Excel** writes all current tables to one `.xlsx` workbook, including the QML cell colours, the appended Bad spots columns, and a Settings/Scope sheet. A **Map** sheet embeds a snapshot of the current QGIS map canvas extent, with extent coordinates, CRS, and scale; the Drive Test dock is excluded from the image. If a focus area is active, the workbook contains the focused results only.
   - **Focus** draws a rectangle or polygon over the MR results, or optionally uses the current QGIS selection on `MR_Selected`. Drawing a focus area automatically recalculates all analysis tables. The previous map tool is restored when drawing finishes, when it is cancelled with Escape/right-click, or when the focus is cleared.

## Scratch result layers

Append-only memory layers with a fixed schema:

| Layer | Contents |
|---|---|
| `Routes` | One row per drawn route (`route_uid`, `route_name`, `created_at`, `source_crs`) |
| `HubLines` | One line per MR measurement, tagged with `run_id` / `route_name` and `distance_m` |
| `MR_Selected` | MR points used in each run, with `distance_m` |
| `Corridors` | One dissolved buffer polygon per route run |
| `Hotspots` | One buffered circle polygon per hotspot run |
| `RunLog` | Per-run counts, units, CRS, status, notes |
| `BadSpots` | Recomputed bad-spot grid polygons from the latest analysis, including `site_id`, `bad_trigger`, `run_bad_share_pct`, and `scope_bad_share_pct` |
| `FocusArea` | Current focus polygon, if one was drawn |

There is no sidecar file. The scratch layers use the project CRS as their storage CRS and stay valid for all runs in the current QGIS session.

## Project layer tree

Each run date creates a group named `Drive test DD-MMM-YYYY` at the top of the layer tree, above the selected input layers, for example:

```text
Drive test 27-Nov-2026
  |--> Routes
  |--> Route 1     (filtered copy of HubLines)
  |--> Hotspot 1   (filtered copy of HubLines)
  |--> HubLines
  |--> MR_Selected
  |--> Corridors
  |--> Hotspots
  |--> RunLog
  |--> BadSpots
  |--> FocusArea
```

`Route 1` / `Hotspot 1` entries are subset views of the single scratch `HubLines` layer — no data duplication. Analysis results are recomputed from `HubLines` on demand, so changing thresholds or scope never writes derived flags back to the source rows.

## Speed note

For large MR layers the provider applies a rectangle filter before features are read, so a 4 GB point GeoPackage is not scanned just to find a 10 m corridor or hotspot circle. SITE polygon geometry is skipped entirely because hubs come from longitude/latitude fields. Transforms are built once, hub points are pre-projected once, and output features are appended in 1,000-feature batches instead of being accumulated in memory. The map canvas is frozen during writes and registration, then refreshed once. The dock panel disables the run buttons, pumps Qt events periodically, and shows a progress strip with the current stage and live counts (for example `Scanning MR candidates · 1,000 scanned · 12 in corridor · 34 lines`). Updates are throttled so large runs stay responsive; progress is driven by counters already kept by the scan, with no extra `featureCount()` call.

## Validation

`smoke_test_core.py` in this folder runs the core against `SITE DATA.csv` and `MR DATA.csv` headlessly using the same scratch store as the plugin. With a test route it produced 1,677 lines for a 500 m buffer and 623 more for a second 300 yd run, appended into one set of scratch layers with two `RunLog` rows. Live 10 m runs against the production data produced 70 and then 233 hub lines with zero unmatched MR points.

The curated headless suite lives in `tests/` and is run from the repository root with:

```powershell
& "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat" run_tests.py
```

It uses only in-memory layers; the Excel test writes to a temporary directory and cleans up. Coverage includes distance boundaries, weighted bad counts, MR-count exclusion, RSRP/RSRQ ranges, dominant cells, the 20 m bad-spot grid, the appended share columns, focus filtering, SITE ID grouping, weighted distance statistics, QML cell colours, sortable columns, Excel workbook export, field-refresh preservation, route naming, hotspot runs, and the throttled progress reporter / dock strip. No result files are created by the plugin or the tests.

## QGIS 4 compatibility

The plugin is designed for both QGIS 3.x (Qt5/PyQt5) and QGIS 4.x (Qt6/PyQt6):

- `metadata.txt` declares `qgisMaximumVersion=4.99`.
- `QAction` is imported from `QtGui` on Qt6 and `QtWidgets` on Qt5.
- All Qt enums use scoped forms (`Qt.DockWidgetArea.RightDockWidgetArea`, etc.) with legacy fallbacks.
- Field types use `QMetaType.Type.*` on Qt6 and `QVariant.*` on Qt5 via `core/compat.py`.
- QGIS enums moved to `Qgis.*` are resolved with fallbacks for older QGIS 3 releases.

The installed QGIS used for local validation was 3.44.15; a final smoke test under a QGIS 4.x installation is still recommended before production use.
