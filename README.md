# Drive Test Link Tools

QGIS plugin that turns ad hoc drive-test routes or hotspot coordinates into
SITE-to-MR hub lines. Version **1.0.0**.

📄 [User and Technical Guide (DOCX)](docs/Drive_Test_Link_Tools_User_and_Technical_Guide.docx)

1. Draw an ad hoc route (with panning mid-capture), or pick/type a hotspot coordinate.
2. Buffer it by a user-supplied width in **metres or yards**.
3. Select MR points intersecting the corridor or circle.
4. Create **one line per MR measurement** from the matching SITE coordinate to the MR point.
5. Append everything to **temporary in-memory scratch layers** with full run provenance.
   No result GeoPackage is created.

## Install

Copy `drive_test_hublines` into:

```text
%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\
```

Then restart QGIS and enable **Drive Test Link Tools** in
`Plugins → Manage and Install Plugins → Installed`. Open the right-side dock from
`Plugins → Drive Test Link Tools`.

## Before you start

- SITE and MR data must already be loaded in QGIS from GeoPackage layers.
- SITE must have longitude/latitude fields (defaults: `Longitude`, `Latitude`).
- MR may be a point layer, or a layer with lon/lat fields (defaults: `Longitude`, `Latitude`).

## Using the panel

1. **Sources** — choose the SITE and MR layers and confirm the cell, ID and lon/lat fields.
2. **Buffer and CRS** — enter a width and unit (`m` or `yd`). `Auto UTM` resolves the CRS
   from the route/hotspot alone, so a large MR layer cannot select a distant UTM zone.
3. **Route capture** — click **New route**, click vertices, pan with middle mouse, and finish
   with right-click, double-click or **Finish && run**. The temporary line is solid red with
   red vertex dots. Backspace/Delete removes a vertex; Escape cancels.
4. **Hotspot circle** — enter two comma-separated numbers (default `Lat, Lon`, switchable),
   or click **Pick on map**. **Create hotspot circle** builds the circle, selects MR points,
   and creates the same SITE-to-MR hub lines.

Every finish or re-run creates a new run. Results appear immediately in the layer tree under
`Drive test DD-MMM-YYYY` at the top.

## Scratch result layers

| Layer | Contents |
|---|---|
| `Routes` | One row per drawn route |
| `HubLines` | One line per MR measurement, tagged with `run_id` / `route_name` |
| `MR_Selected` | MR points used in each run |
| `Corridors` | One dissolved buffer polygon per route run |
| `Hotspots` | One buffered circle polygon per hotspot run |
| `RunLog` | Per-run counts, units, CRS, status, notes |

Nothing is written to disk. Save the memory layers manually from QGIS if you want to keep them.

## Performance

The MR provider applies a rectangle filter before reading features, so a multi-gigabyte point
GeoPackage is not scanned just to find a 10 m corridor. SITE polygon geometry is skipped
entirely because hubs come from lon/lat fields. Transforms are built once, hub points are
pre-projected, and output features are appended in batches.

## Compatibility

Designed for QGIS 3.x (Qt5/PyQt5) and QGIS 4.x (Qt6/PyQt6). Validated locally on QGIS 3.44.15;
a smoke test on QGIS 4.x is still recommended before production use.

Detailed user documentation is in [`drive_test_hublines/README.md`](drive_test_hublines/README.md).

## License

GPL-3. See [LICENSE](LICENSE).
