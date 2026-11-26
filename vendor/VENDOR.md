# Vendored third-party assets

Inlined into `inspection-app-unified.html` by `../build_inline_vendor.py` so the
app loads with **no network at all**. Nothing here is edited by hand — replace a
file, re-run the build script, re-run `../test_inspection_app.py`.

| File | Version | Source | Fetched |
|---|---|---|---|
| `leaflet.css`, `leaflet.js` | 1.9.4 | `https://unpkg.com/leaflet@1.9.4/dist/` | 2026-08-19 |
| `marker-icon.png`, `marker-icon-2x.png`, `marker-shadow.png`, `layers.png`, `layers-2x.png` | 1.9.4 | `https://unpkg.com/leaflet@1.9.4/dist/images/` | 2026-08-19 |
| `jspdf.umd.min.js` | 2.5.1 | `https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/` | 2026-08-19 |
| `html2canvas.min.js` | 1.4.1 | `https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/` | 2026-08-19 |
| `ubuntu-{400,500,700}.woff2` | v21, **latin subset only** | Google Fonts `css2?family=Ubuntu:wght@400;500;700` | 2026-08-19 |

Licences: Leaflet BSD-2-Clause, jsPDF MIT, html2canvas MIT, Ubuntu font UFL 1.0
— all permit redistribution.

## Still needs network at run time

**Map tiles** (OpenStreetMap, Esri World Imagery or OpenTopoMap, per the
basemap setting) are fetched live and cannot be bundled. With no signal and
nothing cached the map pane renders empty and the PDF map page shows the pins
to scale on a plain background; photos, checklist, notes, GPS coordinates and
the PDF itself all work offline. Tiles seen while online are kept by the
service worker, so opening the map for the site before leaving the office makes
it available on site.

`html2canvas` is no longer used by the app (the PDF map is drawn directly from
tiles); it is still inlined and can be dropped from the build.
