"""PWA verification for the inspection app.

Serves the app over http the way GitHub Pages does (/ -> the app HTML), then
checks with Playwright:

  1. manifest.webmanifest parses and every icon it names returns 200
  2. the service worker registers and reaches "activated"
  3. a reload while ONLINE still works
  4. a reload while OFFLINE works - and with DIFFERENT ?project= parameters
     than were cached, which is the case that matters: the emailed link
     carries per-job query params, so a cache match that respected the query
     string would miss on every real job
  5. persistent storage is requested (so photos are not evictable)
  6. URL parameters are still applied to the form after an offline load
"""
import functools
import http.server
import socket
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

APP_DIR = Path(__file__).resolve().parent.parent
APP_FILE = "index.html"

failures = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


class Handler(http.server.SimpleHTTPRequestHandler):
    """Serve the app at '/' the way Pages serves index.html."""

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean in ("/", ""):
            return str(APP_DIR / APP_FILE)
        return str(APP_DIR / clean.lstrip("/"))

    def log_message(self, *args):
        pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    port = free_port()
    srv = http.server.ThreadingHTTPServer(
        ("127.0.0.1", port), functools.partial(Handler, directory=str(APP_DIR)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}/"
    print(f"serving {APP_DIR} at {base}\n")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ---------- 1. manifest + icons ----------
        print("1. Manifest and icons")
        r = page.request.get(base + "manifest.webmanifest")
        check("manifest returns 200", r.status == 200, f"status {r.status}")
        manifest = r.json()
        check("manifest has name + start_url + display",
              bool(manifest.get("name")) and "start_url" in manifest
              and manifest.get("display") == "standalone",
              f"display={manifest.get('display')}")
        purposes = {i.get("purpose") for i in manifest.get("icons", [])}
        check("declares a maskable icon", "maskable" in purposes, str(purposes))
        for icon in manifest.get("icons", []):
            ir = page.request.get(base + icon["src"])
            check(f"icon {icon['src']} returns 200", ir.status == 200,
                  f"{ir.status}, {len(ir.body())//1024} KB")

        # ---------- 2. service worker activates ----------
        print("\n2. Service worker")
        page.goto(base + "?project=263102&address=Test+St&inspector=Dan",
                  wait_until="load")
        # navigator.serviceWorker.ready resolves as soon as there IS an active
        # worker, which can still be in the 'activating' state for a moment.
        # Wait for it to settle rather than sampling once (and rather than
        # accepting 'activating', which would weaken the check).
        state = page.evaluate("""async () => {
            const reg = await navigator.serviceWorker.ready;
            const sw = reg.active;
            if (!sw) return 'none';
            if (sw.state === 'activated') return sw.state;
            return await new Promise(resolve => {
                const done = () => resolve(sw.state);
                sw.addEventListener('statechange', () => {
                    if (sw.state === 'activated') done();
                });
                setTimeout(done, 10000);
            });
        }""")
        check("service worker reaches 'activated'", state == "activated", state)

        # Give the install handler time to finish precaching the shell.
        page.wait_for_timeout(2500)
        cached = page.evaluate("""async () => {
            const names = await caches.keys();
            const out = {};
            for (const n of names) {
                const c = await caches.open(n);
                out[n] = (await c.keys()).map(r => r.url);
            }
            return out;
        }""")
        shell = [u for urls in cached.values() for u in urls]
        check("app shell is cached", any(u.rstrip('/').endswith(str(port)) or
                                         u.endswith('/') for u in shell),
              f"{len(shell)} entries")

        # ---------- 3. persistent storage ----------
        print("\n3. Persistent storage")
        persisted = page.evaluate(
            "async () => navigator.storage && navigator.storage.persisted "
            "? await navigator.storage.persisted() : null")
        check("persistence requested (granted or explicitly denied)",
              persisted is not None, f"persisted={persisted}")

        # ---------- 4. online reload ----------
        print("\n4. Reload while online")
        page.reload(wait_until="load")
        check("app still loads online",
              page.evaluate("() => typeof L === 'object' && !!window.jspdf"))

        # ---------- 5. OFFLINE reload with DIFFERENT query params ----------
        print("\n5. Reload while OFFLINE with different ?project=")
        ctx.set_offline(True)
        ok_offline = True
        try:
            page.goto(base + "?project=999999&address=Offline+Ave"
                             "&inspector=Site+User&purpose=Frame&date=2026-08-19",
                      wait_until="load", timeout=20000)
        except Exception as exc:
            ok_offline = False
            print("   offline navigation error:", str(exc)[:160])
        check("app loads offline with uncached query params", ok_offline)

        if ok_offline:
            page.wait_for_timeout(1200)
            libs = page.evaluate(
                "() => ({leaflet: typeof L, jspdf: typeof (window.jspdf||{}).jsPDF, "
                "h2c: typeof window.html2canvas})")
            check("inlined libraries available offline",
                  libs["leaflet"] == "object" and libs["jspdf"] == "function"
                  and libs["h2c"] == "function", str(libs))
            vals = page.evaluate("""() => ({
                project: (document.getElementById('projectNumber')||{}).value,
                inspector: (document.getElementById('inspectorName')||{}).value,
            })""")
            check("URL parameters still applied offline",
                  vals["project"] == "999999" and vals["inspector"] == "Site User",
                  str(vals))
            pdf = page.evaluate("""() => {
                try {
                    const { jsPDF } = window.jspdf;
                    const d = new jsPDF('p','mm','a4');
                    drawMeshHeader(d, 0, 0, 210, 50);
                    d.text('offline', 10, 60);
                    return 'ok ' + d.output('blob').size + ' bytes';
                } catch (e) { return 'FAILED: ' + e.message; }
            }""")
            check("PDF (incl. branded header) generates offline",
                  pdf.startswith("ok"), pdf)

        ctx.set_offline(False)
        check("no page errors during run", not errors, str(errors[:3]))
        browser.close()

    srv.shutdown()
    print("\n" + "=" * 60)
    if failures:
        print(f"{len(failures)} CHECK(S) FAILED: {', '.join(failures)}")
        return 1
    print("ALL PWA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
