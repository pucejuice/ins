"""Before/after stress test: how many photos survive a reload?

Loads N realistic (noisy, 12 MP) photos into the OLD backup build and the NEW
build, then reloads each page and counts how many photos are still there.
"""
import functools, http.server, os, random, shutil, socket, sys, threading
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8")

APP_DIR = Path(__file__).resolve().parent.parent
NEW = "index.html"
OLD_BAK = "inspection-app-unified.html.bak_260807"
OLD = "old-build.html"          # served copy, so it gets its own storage prefix
TMP = Path(__file__).parent
QS = "questions=Item%20one"
N = 40


def make_noise(path, w, h, seed):
    rnd = random.Random(seed)
    img = Image.new("RGB", (w, h))
    # coarse noise blocks -> realistic JPEG entropy without being slow
    block = 24
    px = img.load()
    for by in range(0, h, block):
        for bx in range(0, w, block):
            c = (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
            for y in range(by, min(by + block, h)):
                for x in range(bx, min(bx + block, w)):
                    px[x, y] = c
    img.save(path, "JPEG", quality=92)
    return str(path)


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def run(build, files, port):
    """Load every file, reload, and report what survived."""
    url = f"http://127.0.0.1:{port}/{build}?{QS}"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        toasts = []
        page.on("console", lambda m: toasts.append(m.text) if m.type == "error" else None)
        page.goto(url)
        page.wait_for_selector("#photoInput", state="attached")
        page.evaluate("() => selectResponse('q1', 'No', 'yes-no-na')")

        added = 0
        for f in files:
            page.evaluate("() => { openCamera('q1'); }")
            page.locator("#photoInput").set_input_files([f])
            try:
                page.wait_for_function(
                    f"() => (photos['q1'] || []).length === {added + 1}", timeout=30000)
                added += 1
            except Exception:
                break

        ls_bytes = page.evaluate("""() => {
            let n = 0; for (const k in localStorage)
                if (localStorage.hasOwnProperty(k)) n += localStorage[k].length * 2;
            return n; }""")
        stored_in_ram = page.evaluate("() => (photos['q1'] || []).length")

        page.reload()
        page.wait_for_timeout(2500)
        survived = page.evaluate("() => (photos['q1'] || []).length")
        browser.close()
    return dict(added=added, in_ram=stored_in_ram, survived=survived,
                ls_mb=ls_bytes / 1024 / 1024,
                errs=[t for t in toasts if "Location" not in t][:3])


def main():
    shutil.copy(APP_DIR / OLD_BAK, APP_DIR / OLD)
    try:
        files = []
        print(f"Generating {N} test photos (4032x3024 noise)...")
        for i in range(N):
            f = TMP / f"noise_{i:02d}.jpg"
            if not f.exists():
                make_noise(f, 4032, 3024, i)
            files.append(str(f))
        avg = sum(os.path.getsize(f) for f in files) / len(files) / 1024 / 1024
        print(f"  avg {avg:.2f} MB each, {avg*N:.1f} MB total\n")

        port = free_port()
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(APP_DIR))
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

        for label, build in (("OLD (base64 in localStorage)", OLD),
                             ("NEW (blobs in IndexedDB)", NEW)):
            r = run(build, files, port)
            print(f"{label}")
            print(f"  photos accepted in session : {r['added']} / {N}")
            print(f"  still present after reload : {r['survived']} / {N}")
            print(f"  localStorage payload       : {r['ls_mb']:.2f} MB")
            if r["errs"]:
                print(f"  errors                     : {r['errs']}")
            print()
    finally:
        (APP_DIR / OLD).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
