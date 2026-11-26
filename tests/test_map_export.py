"""Map export checks: the "Photo Locations Map" page of the PDF, and the
basemap setting.

No real tile server is contacted. Every off-origin request is answered by
Playwright with a synthetic tile, flat-coloured per provider, so the test can
tell from the pixels of the rendered map which basemap was actually drawn.

The service worker is left ON, because that is how the deployed PWA runs and
it is what broke the map before: the worker cached tiles as opaque (no-cors)
responses and handed them to the export's CORS requests, which the browser
rejects - the PDF map came out as pins on an empty grey background.

Checks:
  1. default basemap is streets; the picker lists every basemap
  2. export draws tiles (not a blank background) with the worker active,
     both before and after the on-screen map has been opened
  3. choosing a basemap is saved to localStorage, survives a reload, and
     switches which provider the on-screen map and the export use
  4. "aerial + street names" draws its label overlay on top of the imagery
  5. a provider that is down falls back to the street map
  6. fully offline still produces the map page (pins, no background)
  7. an opaque tile already in the worker's cache does not blank the map

Run 2 also checks that every tile request carries CORS (an Origin header) -
a no-cors tile would taint the canvas and block the export.
"""
import functools
import http.server
import io
import json
import re
import socket
import sys
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

APP_DIR = Path(__file__).resolve().parent.parent
APP_FILE = "index.html"

# Flat tile colour per provider; LABELS is the hybrid overlay (mostly clear,
# with an opaque band so "drawn over the imagery" is visible in the pixels).
OSM, ESRI, TOPO, LABELS = (170, 211, 160), (60, 90, 50), (220, 200, 160), (255, 0, 255)

ITEMS = [
    {"number": 1, "timestamp": "2026-11-26T01:00:00.000Z", "category": "Observation/Info",
     "description": "North corner", "notes": "", "location": {"lat": -37.8136, "lng": 144.9631}},
    {"number": 2, "timestamp": "2026-11-26T01:05:00.000Z", "category": "Minor Defect (Monitor)",
     "description": "South corner", "notes": "", "location": {"lat": -37.8142, "lng": 144.9640}},
    {"number": 3, "timestamp": "2026-11-26T01:10:00.000Z", "category": "Major Defect (Urgent)",
     "description": "East side", "notes": "", "location": {"lat": -37.8139, "lng": 144.9652}},
]

failures = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def png(colour, band=None):
    """256x256 tile. With `band`, the tile is transparent except a strip."""
    if band:
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        img.paste(Image.new("RGBA", (256, 24), band + (255,)), (0, 116))
    else:
        img = Image.new("RGB", (256, 256), colour)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


TILES = {"osm": png(OSM), "esri": png(ESRI), "topo": png(TOPO), "labels": png(None, band=LABELS)}


def provider(url):
    if "openstreetmap.org" in url:
        return "osm"
    if "World_Transportation" in url:
        return "labels"
    if "arcgisonline.com" in url:
        return "esri"
    if "opentopomap.org" in url:
        return "topo"
    return "unknown"


class Net:
    """Stand-in for the tile servers, with switches for failure modes."""

    def __init__(self):
        self.requests = []      # (provider, has_origin_header)
        self.down = None        # regex of hosts that fail
        self.offline = False
        self.cors = True        # send Access-Control-Allow-Origin

    def handle(self, route):
        url = route.request.url
        who = provider(url)
        self.requests.append((who, "origin" in route.request.headers))
        if self.offline or (self.down and re.search(self.down, url)) or who == "unknown":
            return route.abort()
        headers = {"content-type": "image/png"}
        if self.cors:
            headers["access-control-allow-origin"] = "*"
        route.fulfill(status=200, headers=headers, body=TILES[who])

    def take(self):
        seen, self.requests = self.requests, []
        return seen


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(port):
    handler = functools.partial(QuietHandler, directory=str(APP_DIR))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# Runs the app's own export, capturing the map image it puts in the PDF and
# how many pages the PDF has. Returns colour samples from the map image.
EXPORT = """
async () => {
  const realRender = window.renderMapImage;
  let captured = null;
  window.renderMapImage = async (...a) => (captured = await realRender(...a));
  const realDeliver = window.deliverPdf;
  let pages = 0;
  window.deliverPdf = async (pdf) => { pages = pdf.internal.getNumberOfPages(); return 'saved'; };
  try { await exportReport(); }
  finally { window.renderMapImage = realRender; window.deliverPdf = realDeliver; }
  if (!captured) return { pages, captured: false };

  const img = new Image();
  await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = captured.dataUrl; });
  const c = document.createElement('canvas');
  c.width = img.width; c.height = img.height;
  const ctx = c.getContext('2d');
  ctx.drawImage(img, 0, 0);
  // A coarse grid of samples -> histogram of colours, rounded to absorb JPEG noise.
  const hist = {};
  for (let y = 20; y < c.height; y += 12) {
    for (let x = 20; x < c.width; x += 12) {
      const d = ctx.getImageData(x, y, 1, 1).data;
      const k = [d[0], d[1], d[2]].map(v => Math.round(v / 16) * 16).join(',');
      hist[k] = (hist[k] || 0) + 1;
    }
  }
  return { pages, captured: true, basemapId: captured.basemapId, tilesLoaded: captured.tilesLoaded,
           width: img.width, height: img.height, hist };
}
"""


def share(result, colour):
    """Fraction of sampled map pixels that are (close to) `colour`."""
    hist = result.get("hist") or {}
    total = sum(hist.values()) or 1
    key = ",".join(str(round(v / 16) * 16) for v in colour)
    return hist.get(key, 0) / total


def main():
    port = free_port()
    httpd = serve(port)
    base = f"http://127.0.0.1:{port}/"
    net = Net()

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 420, "height": 900})
        ctx.route(lambda url: not url.startswith(base), net.handle)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # Seed one inspection with three located items, once.
        seed = json.dumps(ITEMS)
        page.add_init_script(
            "if (!localStorage.getItem('__seeded')) {"
            f"  localStorage.setItem('inspection_default_items', JSON.stringify({seed}));"
            "  localStorage.setItem('__seeded', '1'); }"
        )
        page.goto(base + "?project=MAP1")
        page.evaluate("() => navigator.serviceWorker.ready")
        page.reload()
        page.wait_for_function("() => !!navigator.serviceWorker.controller")

        print("\n1. Defaults")
        check("default basemap is streets", page.evaluate("getBasemapId()") == "streets")
        options = page.eval_on_selector_all("#basemapSelect option", "els => els.map(e => e.value)")
        check("picker lists every basemap", options == ["streets", "aerial", "hybrid", "topo"], str(options))

        print("\n2. Export with the service worker active")
        r = page.evaluate(EXPORT)
        check("map page added to the PDF", r["captured"] and r["pages"] >= 2, f"pages={r['pages']}")
        check("street tiles fill the map", share(r, OSM) > 0.9, f"{share(r, OSM):.0%} of samples")
        reqs = net.take()
        check("every tile request used CORS", bool(reqs) and all(o for _, o in reqs), f"{len(reqs)} requests")

        page.click(".show-map-btn")
        page.wait_for_selector("#map .leaflet-tile-loaded")
        page.wait_for_timeout(800)
        page.click(".show-map-btn")
        net.take()
        r = page.evaluate(EXPORT)
        check("still filled after the on-screen map was opened", share(r, OSM) > 0.9,
              f"{share(r, OSM):.0%} of samples")

        print("\n3. Basemap setting")
        page.select_option("#basemapSelect", "aerial")
        check("choice saved to localStorage",
              page.evaluate("localStorage.getItem('inspection_basemap')") == "aerial")
        page.reload()
        page.wait_for_function("() => !!navigator.serviceWorker.controller")
        check("choice survives a reload", page.evaluate("getBasemapId()") == "aerial"
              and page.eval_on_selector("#basemapSelect", "e => e.value") == "aerial")
        net.take()
        page.click(".show-map-btn")
        page.wait_for_selector("#map .leaflet-tile-loaded")
        page.wait_for_timeout(500)
        seen = {who for who, _ in net.take()}
        check("on-screen map uses the aerial provider", seen == {"esri"}, str(seen))
        page.click(".show-map-btn")
        r = page.evaluate(EXPORT)
        check("export uses the aerial provider", r.get("basemapId") == "aerial" and share(r, ESRI) > 0.9,
              f"{share(r, ESRI):.0%} of samples")
        check("setting is not part of the inspection data",
              page.evaluate("!Object.values(storageKeys).includes('inspection_basemap')"))

        print("\n4. Aerial + street names")
        page.select_option("#basemapSelect", "hybrid")
        net.take()
        r = page.evaluate(EXPORT)
        seen = {who for who, _ in net.take()}
        # The imagery may come from the worker's cache; the overlay is new.
        check("label overlay requested", "labels" in seen and seen <= {"esri", "labels"}, str(seen))
        check("labels drawn over the imagery", share(r, LABELS) > 0.03 and share(r, ESRI) > 0.6,
              f"labels {share(r, LABELS):.0%}, imagery {share(r, ESRI):.0%}")

        print("\n5. Provider down -> street map fallback")
        # Topo has not been fetched yet in this run, so the worker has no
        # cached copy to hide the outage behind.
        net.down = r"opentopomap"
        page.select_option("#basemapSelect", "topo")
        r = page.evaluate(EXPORT)
        check("falls back to streets", r.get("basemapId") == "streets" and share(r, OSM) > 0.9,
              f"basemap={r.get('basemapId')}")
        net.down = None

        print("\n6. Offline")
        # Topo is still uncached (it was down above); the street-map fallback
        # would be served from the worker's cache, so empty that.
        net.offline = True
        page.evaluate("async () => { for (const k of await caches.keys())"
                      " if (k.includes('tiles')) await caches.delete(k); }")
        r = page.evaluate(EXPORT)
        check("map page still produced", r["captured"] and r["pages"] >= 2, f"pages={r['pages']}")
        check("drawn without a background", r.get("basemapId") is None and r.get("tilesLoaded") == 0,
              f"basemap={r.get('basemapId')}")
        net.offline = False

        print("\n7. Opaque tile already cached (upgrade from the old worker)")
        page.select_option("#basemapSelect", "streets")
        net.take()
        # Put no-cors (opaque) copies of the tiles into the worker's cache, as
        # the previous build did, then export.
        planted = page.evaluate("""async () => {
          const name = (await caches.keys()).find(k => k.includes('tiles')) || 'inspection-tiles-v4';
          const cache = await caches.open(name);
          for (const k of await cache.keys()) await cache.delete(k);
          const urls = [];
          const real = window.loadTileImage;
          window.loadTileImage = (u) => { urls.push(u); return Promise.resolve(null); };
          try { await renderMapImage([{lat: -37.8136, lng: 144.9631, label: 1},
                                      {lat: -37.8142, lng: 144.9640, label: 2},
                                      {lat: -37.8139, lng: 144.9652, label: 3}]); }
          finally { window.loadTileImage = real; }
          let opaque = 0;
          for (const u of urls.filter(u => u.includes('openstreetmap'))) {
            const res = await fetch(u, { mode: 'no-cors' });
            await cache.put(u, res);
            if (res.type === 'opaque') opaque++;
          }
          return opaque;
        }""")
        r = page.evaluate(EXPORT)
        check("opaque copies were in the cache", planted > 0, f"{planted} tiles")
        check("map still filled", share(r, OSM) > 0.9, f"{share(r, OSM):.0%} of samples")

        check("no page errors", not errors, "; ".join(errors[:3]))
        browser.close()

    httpd.shutdown()
    print("\n" + ("ALL PASSED" if not failures else f"{len(failures)} FAILED: " + ", ".join(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
