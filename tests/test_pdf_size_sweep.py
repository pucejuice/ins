"""Sweep PDF embed resolution and measure the exported report size.

Builds a variant of the app per setting, loads the same 40 x 12 MP photos,
exports, and reports PDF size + on-page dpi.
"""
import functools, http.server, io, os, re, socket, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
import fitz

sys.stdout.reconfigure(encoding="utf-8")

APP_DIR = Path(__file__).resolve().parent.parent
APP = "index.html"
TMP = Path(__file__).parent
N = 40
PRINT_MM = 40.0

# (label, max_dim, quality)  - None max_dim = embed the stored 1600 px copy
SETTINGS = [
    ("as stored (before this change)", 1600, 0.72),
    ("1200 px / q0.75", 1200, 0.75),
    ("800 px / q0.70  <- new default", 800, 0.70),
    ("600 px / q0.70", 600, 0.70),
    ("400 px / q0.70", 400, 0.70),
]


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def variant(max_dim, quality, name):
    src = io.open(APP_DIR / APP, encoding="utf-8").read()
    src = re.sub(r"const PDF_PHOTO_MAX_DIM = \d+;", f"const PDF_PHOTO_MAX_DIM = {max_dim};", src)
    src = re.sub(r"const PDF_PHOTO_QUALITY = [\d.]+;", f"const PDF_PHOTO_QUALITY = {quality};", src)
    path = APP_DIR / name
    io.open(path, "w", encoding="utf-8").write(src)
    return path


def export_size(build, files, port):
    qs = "questions=" + "|".join(f"Check%20item%20{i+1}" for i in range(8))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(accept_downloads=True).new_page()
        page.goto(f"http://127.0.0.1:{port}/{build}?{qs}")
        page.wait_for_selector("#photoInput", state="attached")
        for q in range(8):
            qid = f"q{q+1}"
            page.evaluate(f"() => selectResponse('{qid}', 'No', 'yes-no-na')")
            page.evaluate(f"() => {{ openCamera('{qid}'); }}")
            page.locator("#photoInput").set_input_files(files[q*5:(q+1)*5])
            page.wait_for_function(f"() => (photos['{qid}'] || []).length === 5", timeout=60000)
        with page.expect_download(timeout=180000) as dl:
            page.click(".action-btn.export")
        out = TMP / f"sweep_{build}.pdf"
        dl.value.save_as(str(out))
        browser.close()
    doc = fitz.open(out)
    imgs = [(i[2], i[3]) for pg in doc for i in pg.get_images(full=True)]
    pages = len(doc)
    doc.close()
    return out.stat().st_size, (imgs[0] if imgs else (0, 0)), pages


def main():
    files = sorted(str(f) for f in TMP.glob("noise_*.jpg"))[:N]
    if len(files) < N:
        print("run stress_test.py first to generate test photos"); return

    port = free_port()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(APP_DIR))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    print(f"{N} photos from 4032x3024 originals, printed at {PRINT_MM:.0f} mm on the page\n")
    print(f"{'embed setting':34s} {'PDF size':>10s} {'per photo':>11s} {'on-page dpi':>12s}  email")
    print("-" * 82)
    made = []
    try:
        for label, dim, q in SETTINGS:
            name = f"sweep-{dim}-{int(q*100)}.html"
            made.append(variant(dim, q, name))
            size, (w, h), pages = export_size(name, files, port)
            dpi = w / (PRINT_MM / 25.4) if w else 0
            mb = size / 1024 / 1024
            verdict = "OK <10 MB" if mb <= 10 else ("25 MB cap only" if mb <= 25 else "TOO BIG")
            print(f"{label:34s} {mb:>7.2f} MB {size/N/1024:>8.0f} KB {dpi:>9.0f} dpi  {verdict}")
    finally:
        for p in made:
            p.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
