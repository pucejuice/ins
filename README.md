# Inspection Record

A single-page site inspection app — checklist, photos, sketch and PDF report.
Installable as a PWA and **fully functional offline**, because it is used on
site where there is often no signal.

**Live:** https://pucejuice.github.io/ins/

## How it is used

An inspection is launched from a link carrying the job details as URL
parameters, so the inspector opens the app already populated:

```
https://pucejuice.github.io/ins/?project=262208&address=42 Oak St&inspector=Dan&purpose=Slab Inspection
```

Checklist questions can be passed inline (`?q=...`) or as a JSON template
(`?template=templates/slab.json`). See [URL-PARAMETERS-GUIDE.md](URL-PARAMETERS-GUIDE.md).

**Photos** come from either an in-app live camera (a viewfinder that takes a run
of shots without leaving the page) or the device's photo library. The camera
needs a secure context, so its buttons are hidden automatically when the page is
opened from disk over `file://` or no camera is available — the library route
still offers "Take Photo" through the OS sheet.

**The map** shows every located item, on screen and as a "Photo Locations Map"
page in the PDF (numbered pins, coloured by category, with a scale bar). The
background is chosen with the *Map background* picker under the map button:

| Option | Source | Deepest zoom |
|---|---|---|
| Street map (default) | OpenStreetMap | 19 |
| Aerial photo | Esri World Imagery | 18 |
| Aerial + street names | Esri World Imagery + World Transportation | 18 |
| Topographic | OpenTopoMap | 17 |

The choice is stored in `localStorage` under `inspection_basemap` — per device,
not per inspection, so it carries across jobs and survives "Clear All". None of
the sources needs an API key. If the chosen source returns nothing the PDF falls
back to the street map, and with no connection at all the map page is still
produced with the pins to scale on a plain background.

**The finished report** can be downloaded or shared. Where the platform supports
sharing files, both are offered and the PDF is generated once either way; where
it does not, it downloads without asking.

## Layout

| Path | Role |
|---|---|
| `index.html` | The whole app — every library inlined, ~970 kB, no CDN |
| `manifest.webmanifest` | PWA manifest (`start_url: "."`) |
| `sw.js` | Service worker — offline app shell + opportunistic tile cache |
| `icons/` | PWA and Apple touch icons |
| `templates/` | Inspection checklist templates (`?template=`) |
| `build/` | Build scripts — not served, not required at runtime |
| `vendor/` | Third-party sources that get inlined into `index.html` |
| `tests/` | Playwright end-to-end checks |

`index.html` is **generated** — third-party code is inlined into it from
`vendor/` by `build/build_inline_vendor.py`. Edit the app markup and scripts in
`index.html` directly, but never hand-edit between the `VENDOR:BEGIN` and
`VENDOR:END` markers.

## Build

```bash
python build/build_inline_vendor.py            # re-inline vendor/ into index.html
python build/build_inline_vendor.py --check    # report whether the block is stale
python build/build_pwa_icons.py                # regenerate icons/
python build/build_header_mesh.py              # regenerate the header artwork
```

Note: `--check` compares a date stamp written into the inline block header, so
it reports `STALE` on any day after the last build even when `vendor/` is
unchanged.

## Tests

Script-style, not pytest — run each directly. They need `playwright`
(`python -m playwright install chromium`).

```bash
python tests/test_pwa.py              # manifest, service worker, offline reload
python tests/test_camera_and_delivery.py   # live camera, fallbacks, download vs share
python tests/test_inspection_app.py   # end-to-end inspection and PDF export
python tests/test_map_export.py       # PDF map page, basemap setting, offline/fallback
python tests/test_pdf_size_sweep.py   # PDF size vs photo dimension/quality
python tests/test_storage_stress.py   # IndexedDB behaviour under photo load
```

`test_storage_stress.py` compares against a superseded build
(`inspection-app-unified.html.bak_260807`) that is deliberately not committed,
so that test only runs on a machine holding that local artifact.

## Deploying

GitHub Pages serves the repo root of `main`. Push to `main` and the site
updates.

**Bump `CACHE_VERSION` in `sw.js` whenever `index.html` changes.** Navigations
use stale-while-revalidate, so a phone picks up a new deploy on its *second*
launch — but the cached manifest and icons will not refresh until the cache
name changes.

## Runtime dependencies

None at load time; everything is inlined. Map tiles are fetched live from
`tile.openstreetmap.org`, `server.arcgisonline.com` or `tile.opentopomap.org`
(whichever basemap is selected) and cached opportunistically by the service
worker, so a map viewed on wifi stays available on site. Adding a basemap means
adding it to `BASEMAPS` in `index.html` **and** its host to `TILE_HOSTS` in
`sw.js`; the source must send CORS headers, because the PDF map is drawn on a
canvas.

Tile usage is subject to each provider's terms — the
[OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/),
[Esri's terms of use](https://www.esri.com/en-us/legal/terms/full-master-agreement)
for World Imagery, and [OpenTopoMap](https://opentopomap.org/about) (CC-BY-SA).
All are fine for the light, attributed use this app makes of them; none is a
guaranteed service.
