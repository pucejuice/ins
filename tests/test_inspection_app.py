"""Smoke test for the reworked inspection app (photo upload + IndexedDB store).

Serves the app over http, drives it with Playwright/Chromium, and checks:
  1. gallery upload works (no `capture` forcing the camera)
  2. image bytes land in IndexedDB, not localStorage
  3. multi-file pick queues through the free-form form
  4. delete removes the blob
  5. PDF export still embeds photos
  6. legacy base64-in-localStorage data migrates on load
  7. behaviour when opened as file:// (no web server)
"""
import functools, http.server, io, json, socket, sys, threading, os
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8")

APP_DIR = Path(__file__).resolve().parent.parent
APP = "index.html"
TMP = Path(__file__).parent
QS = "q=1&questions=" + "Footings%20to%20drawing|Reo%20cover%20correct"

failures = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def make_photo(path, w, h, colour):
    Image.new("RGB", (w, h), colour).save(path, "JPEG", quality=95)
    return str(path)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def serve(directory, port):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


IDB_DUMP = """
async () => {
  const dbs = await indexedDB.databases();
  const name = dbs.map(d => d.name).find(n => n && n.endsWith('_photodb'));
  if (!name) return {db: null, count: 0, bytes: 0};
  const db = await new Promise((res, rej) => {
    const r = indexedDB.open(name); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
  const blobs = await new Promise((res, rej) => {
    const tx = db.transaction('photos', 'readonly');
    const q = tx.objectStore('photos').getAll();
    q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error);
  });
  return {db: name, count: blobs.length, bytes: blobs.reduce((s, b) => s + b.size, 0),
          types: [...new Set(blobs.map(b => b.type))]};
}
"""


def ls_photo_payload(page):
    return page.evaluate("""() => {
      const out = {};
      for (const k in localStorage) {
        if (!localStorage.hasOwnProperty(k)) continue;
        out[k] = {len: localStorage[k].length, hasDataUrl: localStorage[k].includes('data:image')};
      }
      return out;
    }""")


def main():
    small = make_photo(TMP / "shot_a.jpg", 4032, 3024, (180, 60, 60))
    tall = make_photo(TMP / "shot_b.jpg", 3024, 4032, (60, 180, 60))
    third = make_photo(TMP / "shot_c.jpg", 1200, 900, (60, 60, 180))
    raw_total = sum(os.path.getsize(f) for f in (small, tall, third))
    print(f"\nTest inputs: 3 JPEGs, {raw_total/1024/1024:.2f} MB raw "
          f"(largest {os.path.getsize(small)/1024/1024:.2f} MB)\n")

    port = free_port()
    serve(APP_DIR, port)
    url = f"http://127.0.0.1:{port}/{APP}?{QS}"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context()
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append("console.error: " + m.text) if m.type == "error" else None)

        # ---------- 1. camera not forced ----------
        print("1. Photo source (upload vs camera-only)")
        page.goto(url)
        page.wait_for_selector("#photoInput", state="attached")
        caps = page.evaluate(
            "() => ['photoInput','freeFormPhotoInput'].map(i => ({"
            "id: i, capture: document.getElementById(i).getAttribute('capture'),"
            "multiple: document.getElementById(i).multiple,"
            "accept: document.getElementById(i).accept}))")
        check("no `capture` attribute on either input",
              all(c["capture"] is None for c in caps), json.dumps(caps))
        check("both inputs accept multiple files", all(c["multiple"] for c in caps))

        # ---------- 2. question photo -> IndexedDB ----------
        print("\n2. Question photo upload -> IndexedDB")
        page.click("text=Footings to drawing >> xpath=ancestor::*[contains(@class,'question-card')][1]"
                   " >> text=No") if False else None
        # select "No" on q1 so the photo control is exercised
        page.evaluate("() => selectResponse('q1', 'No', 'yes-no-na')")
        page.evaluate("() => { openCamera('q1'); }")   # sets currentQuestionForPhoto
        page.locator("#photoInput").set_input_files([small, tall])
        page.wait_for_function("() => (window.photos ? true : true) && "
                               "document.querySelectorAll('#photoGrid-q1 img').length === 2",
                               timeout=20000)
        idb = page.evaluate(IDB_DUMP)
        check("2 blobs stored in IndexedDB", idb["count"] == 2, json.dumps(idb))
        check("blobs are image/jpeg", idb.get("types") == ["image/jpeg"])
        check("thumbnails use blob: URLs",
              all(s.startswith("blob:") for s in
                  page.eval_on_selector_all("#photoGrid-q1 img", "els => els.map(e => e.src)")))
        ls = ls_photo_payload(page)
        check("no base64 image data left in localStorage",
              not any(v["hasDataUrl"] for v in ls.values()),
              json.dumps({k: v["len"] for k, v in ls.items()}))
        photos_key_len = next((v["len"] for k, v in ls.items() if k.endswith("_photos")), None)
        check("localStorage photo index is tiny (<500 chars)",
              photos_key_len is not None and photos_key_len < 500, f"{photos_key_len} chars")

        # resolution actually retained
        dims = page.evaluate("""async () => {
          const id = photos['q1'][0];
          const b = await idbGetPhoto(id);
          const bmp = await createImageBitmap(b);
          return {w: bmp.width, h: bmp.height, size: b.size};
        }""")
        check("4032x3024 downscaled to 1600 long edge",
              dims["w"] == 1600 and dims["h"] == 1200, json.dumps(dims))
        portrait = page.evaluate("""async () => {
          const b = await idbGetPhoto(photos['q1'][1]);
          const bmp = await createImageBitmap(b);
          return {w: bmp.width, h: bmp.height};
        }""")
        check("portrait bounded on its long edge too (1200x1600)",
              portrait["w"] == 1200 and portrait["h"] == 1600, json.dumps(portrait))

        # ---------- 3. free-form multi-pick queue ----------
        print("\n3. Free-form multi-photo queue")
        page.locator("#freeFormPhotoInput").set_input_files([third, small])
        page.wait_for_selector("#photoFormSection.active", timeout=20000)
        banner = page.inner_text("#photoQueueBanner")
        check("queue banner shows 1 of 2", "1 of 2" in banner, banner)
        page.fill("#descriptionInput", "Cracked slab edge")
        page.click("#photoFormSection .save-button")
        page.wait_for_function("() => freeFormItems.length === 1", timeout=20000)
        page.wait_for_selector("#photoFormSection.active", timeout=20000)
        check("queue advanced to 2 of 2", "2 of 2" in page.inner_text("#photoQueueBanner"),
              page.inner_text("#photoQueueBanner"))
        page.fill("#descriptionInput", "Exposed reo")
        page.click("#photoFormSection .save-button")
        page.wait_for_function("() => freeFormItems.length === 2", timeout=20000)
        check("banner hidden after last item",
              page.eval_on_selector("#photoQueueBanner", "e => e.style.display") == "none")
        idb = page.evaluate(IDB_DUMP)
        check("4 blobs total in IndexedDB", idb["count"] == 4, json.dumps(idb))
        check("items reference imageId, not base64",
              page.evaluate("() => freeFormItems.every(i => i.imageId && !i.image)"))

        # ---------- 4. persistence across reload ----------
        print("\n4. Reload / persistence")
        page.reload()
        page.wait_for_function("() => freeFormItems.length === 2", timeout=20000)
        page.evaluate("() => selectResponse('q1', 'No', 'yes-no-na')")
        page.wait_for_selector("#photoGrid-q1 img", timeout=10000)
        check("question thumbnails restored after reload",
              page.eval_on_selector_all("#photoGrid-q1 img", "els => els.length") == 2)
        check("free-form thumbnails restored after reload",
              page.eval_on_selector_all("#itemsList .item-image", "els => els.length") == 2)
        check("restored thumbnails are blob: URLs",
              all(s.startswith("blob:") for s in
                  page.eval_on_selector_all("#itemsList .item-image", "e => e.map(x => x.src)")))

        # ---------- 5. delete frees the blob ----------
        print("\n5. Delete frees storage")
        page.on("dialog", lambda d: d.accept())
        before = page.evaluate(IDB_DUMP)["count"]
        page.evaluate("() => removePhoto('q1', 0, {stopPropagation(){}})")
        page.wait_for_function("() => photos['q1'].length === 1", timeout=10000)
        page.wait_for_timeout(500)
        after = page.evaluate(IDB_DUMP)
        check("blob removed from IndexedDB on photo delete",
              after["count"] == before - 1, f"{before} -> {after['count']}")
        page.evaluate("() => deleteFreeFormItem(0)")
        page.wait_for_function("() => freeFormItems.length === 1", timeout=10000)
        page.wait_for_timeout(500)
        check("blob removed on item delete", page.evaluate(IDB_DUMP)["count"] == before - 2)

        # ---------- 6. PDF export ----------
        print("\n6. PDF export embeds photos")
        try:
            with page.expect_download(timeout=60000) as dl_info:
                page.click(".action-btn.export")
            dl = dl_info.value
            dl.save_as(str(TMP / "export_test.pdf"))
            pdf_bytes = (TMP / "export_test.pdf").stat().st_size
            ok_pdf = pdf_bytes > 1000
        except Exception as e:
            ok_pdf, pdf_bytes = False, 0
            print("   export error:", type(e).__name__, str(e)[:200])
            print("   page errors:", errors[-5:])
        check("PDF generated via Export button", ok_pdf, f"{pdf_bytes/1024:.0f} KB")
        if ok_pdf:
            import fitz
            doc = fitz.open(TMP / "export_test.pdf")
            imgs = sum(len(pg.get_images(full=True)) for pg in doc)
            check("PDF contains embedded images", imgs >= 2, f"{imgs} images across {len(doc)} pages")
            doc.close()

        # ---------- 7. legacy migration ----------
        print("\n7. Legacy base64 localStorage data migrates")
        ctx2 = browser.new_context()
        pg2 = ctx2.new_page()
        pg2.on("dialog", lambda d: d.accept())
        pg2.goto(f"http://127.0.0.1:{port}/{APP}?{QS}")
        pg2.wait_for_selector("#photoInput", state="attached")
        legacy = Image.new("RGB", (600, 400), (200, 200, 20))
        buf = io.BytesIO(); legacy.save(buf, "JPEG"); import base64 as b64
        legacy_url = "data:image/jpeg;base64," + b64.b64encode(buf.getvalue()).decode()
        pg2.evaluate("""(u) => {
          const pre = getStoragePrefix();
          localStorage.setItem(pre + '_photos', JSON.stringify({q1: [u, u]}));
          localStorage.setItem(pre + '_items', JSON.stringify([
            {number: 1, timestamp: new Date().toISOString(), image: u,
             category: 'Minor Defect (Monitor)', description: 'legacy item', notes: '', location: null}
          ]));
        }""", legacy_url)
        pg2.reload()
        pg2.wait_for_function("() => freeFormItems.length === 1", timeout=20000)
        pg2.wait_for_timeout(800)
        mig = pg2.evaluate(IDB_DUMP)
        check("3 legacy photos migrated into IndexedDB", mig["count"] == 3, json.dumps(mig))
        check("legacy base64 purged from localStorage",
              not any(v["hasDataUrl"] for v in ls_photo_payload(pg2).values()))
        check("legacy free-form item keeps its photo",
              pg2.evaluate("() => !!freeFormItems[0].imageId && !freeFormItems[0].image"))
        pg2.evaluate("() => selectResponse('q1', 'No', 'yes-no-na')")
        pg2.wait_for_selector("#photoGrid-q1 img", timeout=10000)
        check("migrated question photos render",
              pg2.eval_on_selector_all("#photoGrid-q1 img",
                                       "e => e.every(x => x.src.startsWith('blob:'))"))
        ctx2.close()

        # ---------- 8. file:// origin ----------
        print("\n8. Opened directly from disk (file://)")
        ctx3 = browser.new_context()
        pg3 = ctx3.new_page()
        file_errs = []
        pg3.on("pageerror", lambda e: file_errs.append(str(e)))
        pg3.goto((APP_DIR / APP).as_uri() + f"?{QS}")
        pg3.wait_for_selector("#photoInput", state="attached")
        pg3.evaluate("() => selectResponse('q1', 'No', 'yes-no-na')")
        pg3.evaluate("() => { openCamera('q1'); }")
        pg3.locator("#photoInput").set_input_files([third])
        try:
            pg3.wait_for_function(
                "() => document.querySelectorAll('#photoGrid-q1 img').length === 1", timeout=15000)
            file_ok, detail = True, "photo added"
        except Exception as e:
            file_ok, detail = False, f"{type(e).__name__}"
        check("file:// upload works", file_ok, detail)
        f_idb = pg3.evaluate(IDB_DUMP)
        check("file:// IndexedDB usable", f_idb["count"] == 1, json.dumps(f_idb))
        ctx3.close()

        ignorable = ("favicon", "geolocation", "location error")
        real_errors = [e for e in errors if not any(i in e.lower() for i in ignorable)]
        check("no page errors during run", not real_errors, "; ".join(real_errors[:3]))

        browser.close()

    print("\n" + "=" * 60)
    if failures:
        print(f"FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
