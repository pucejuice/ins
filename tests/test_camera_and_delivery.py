"""End-to-end checks for the two site-facing additions:

  * the in-app live camera (getUserMedia viewfinder) alongside the file
    picker, including the fallback when there is no usable camera;
  * PDF delivery offering Download *and* Share rather than share pre-empting
    download.

Chromium's fake media device stands in for a phone camera, so the viewfinder
is genuinely opened and frames are genuinely captured - this is not a DOM
assertion dressed up as a test.

Run directly:  python tests/test_camera_and_delivery.py
"""
import functools
import http.server
import socket
import sys
import threading
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

from playwright.sync_api import sync_playwright

APP_DIR = Path(__file__).resolve().parent.parent
APP_FILE = "index.html"

# Bare text= selectors are substring and case-insensitive matches, which
# collide here: "Take Photo" also hits the section blurb "Take photos or pick
# existing ones...", and "Save Item" also hits the multi-photo queue banner
# "describe it, then Save Item" - which precedes the form and would take the
# click. Address the controls structurally instead.
TAKE_PHOTO = ".add-section .js-live-camera"
CHOOSE_PHOTOS = ".add-section .photo-btn-row button:not(.js-live-camera)"
SAVE_ITEM = "button.save-button"
EXPORT_PDF = ".action-btn.export"

FAILURES = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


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
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(port):
    srv = http.server.ThreadingHTTPServer(
        ("127.0.0.1", port), functools.partial(Handler, directory=str(APP_DIR)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# Recorded in place of the real Web Share sheet, which cannot be driven from
# a test. canShare() is forced true so the chooser path is exercised.
STUB_SHARE = """
window.__shared = null;
Object.defineProperty(navigator, 'canShare', {
    configurable: true,
    value: (data) => !!(data && data.files && data.files.length),
});
Object.defineProperty(navigator, 'share', {
    configurable: true,
    value: async (data) => {
        window.__shared = {
            title: data.title,
            files: (data.files || []).map(f => ({name: f.name, type: f.type, size: f.size})),
        };
    },
});
"""

# Web Share not supported at all - the desktop case.
STUB_NO_SHARE = """
Object.defineProperty(navigator, 'canShare', {configurable: true, value: undefined});
Object.defineProperty(navigator, 'share', {configurable: true, value: undefined});
"""

# No getUserMedia - opening the page from disk, or a device with no camera.
STUB_NO_CAMERA = """
Object.defineProperty(navigator, 'mediaDevices', {configurable: true, value: undefined});
"""


def add_freeform_item_via_camera(page, shots, description):
    """Take `shots` photos through the viewfinder and describe each one.

    Every step waits on real application state (camShots, freeFormItems)
    rather than on the DOM settling, because both the capture and the save
    are async - polling the markup races them and reports app bugs that are
    really test bugs.
    """
    page.click(TAKE_PHOTO)
    page.wait_for_selector("#cameraOverlay.active", timeout=10000)
    # Wait for an actual decoded frame, not merely the element.
    page.wait_for_function("() => document.getElementById('cameraVideo').videoWidth > 0",
                           timeout=15000)

    for n in range(1, shots + 1):
        page.click("#camShutter")
        # toBlob is async; the next shot must not be fired until it lands.
        page.wait_for_function(f"() => camShots.length === {n}", timeout=10000)

    count_text = page.inner_text("#camCount")
    page.click("#camDone")

    start = page.evaluate("() => freeFormItems.length")
    for i in range(shots):
        page.wait_for_selector("#photoFormSection.active", timeout=10000)
        page.wait_for_function("() => currentPhotoBlob !== null", timeout=10000)
        page.fill("#descriptionInput", f"{description} {i + 1}")
        page.click(SAVE_ITEM)
        page.wait_for_function(f"() => freeFormItems.length === {start + i + 1}",
                               timeout=15000)
    return count_text


def main():
    port = free_port()
    serve(port)
    base = f"http://127.0.0.1:{port}/"
    print(f"serving {APP_DIR} at {base}\n")

    with sync_playwright() as p:
        browser = p.chromium.launch(args=[
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
        ])

        # ---------------------------------------------------------------
        print("1. Live camera present alongside the picker")
        ctx = browser.new_context(permissions=["camera"], accept_downloads=True)
        ctx.add_init_script(STUB_SHARE)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base, wait_until="load")
        page.wait_for_timeout(600)

        check("both photo sources offered",
              page.is_visible(TAKE_PHOTO) and page.is_visible(CHOOSE_PHOTOS))
        check("camera buttons not suppressed",
              "no-live-camera" not in (page.get_attribute("body", "class") or ""))
        check("file picker still present (library route intact)",
              page.locator("#freeFormPhotoInput").count() == 1)

        # ---------------------------------------------------------------
        print("\n2. Viewfinder captures real frames")
        count_text = add_freeform_item_via_camera(page, 2, "Cracked slab edge")
        check("multi-shot counter tracked both frames", "2 photo" in count_text, count_text)
        check("viewfinder closed after Done",
              not page.is_visible("#cameraOverlay.active"))
        items = page.locator("#itemsList .item-card").count() or \
            page.locator("#itemsList > div").count()
        check("both captures became inspection items", items >= 2, f"{items} items")
        check("captured photo stored and rendered",
              page.locator("#itemsList img").count() >= 2,
              f"{page.locator('#itemsList img').count()} thumbnails")

        # ---------------------------------------------------------------
        print("\n3. Delivery offers Download AND Share")
        page.click(EXPORT_PDF)
        page.wait_for_selector("#deliveryChoice.active", timeout=60000)
        check("chooser shown instead of sharing straight away", True)
        check("Download offered", page.is_visible(".choice-btn.primary"))
        check("Share offered", page.is_visible("#deliveryShareBtn"))
        fname = page.inner_text("#deliveryFileName")
        check("chooser names the file", fname.endswith(".pdf"), fname)

        # ---- Download route
        with page.expect_download(timeout=60000) as dl_info:
            page.click(".choice-btn.primary")
        download = dl_info.value
        check("Download produced a file", download.suggested_filename.endswith(".pdf"),
              download.suggested_filename)
        check("share NOT invoked for a download",
              page.evaluate("() => window.__shared") is None)

        # ---- Share route
        page.wait_for_timeout(500)
        page.click(EXPORT_PDF)
        page.wait_for_selector("#deliveryChoice.active", timeout=60000)
        page.click("#deliveryShareBtn")
        page.wait_for_function("() => window.__shared !== null", timeout=30000)
        shared = page.evaluate("() => window.__shared")
        check("Share invoked with the PDF",
              bool(shared and shared["files"] and
                   shared["files"][0]["type"] == "application/pdf"),
              str(shared["files"][0] if shared and shared["files"] else shared))
        check("shared file is non-trivial",
              shared["files"][0]["size"] > 5000, f"{shared['files'][0]['size']} bytes")

        # ---- Cancel route
        page.wait_for_timeout(500)
        page.click(EXPORT_PDF)
        page.wait_for_selector("#deliveryChoice.active", timeout=60000)
        page.click(".choice-btn.plain")
        page.wait_for_timeout(400)
        check("Cancel closes the chooser without delivering",
              not page.is_visible("#deliveryChoice.active"))

        check("no page errors during camera + delivery run", not errors, str(errors[:3]))
        ctx.close()

        # ---------------------------------------------------------------
        print("\n4. No camera - picker must stand alone")
        ctx2 = browser.new_context(accept_downloads=True)
        ctx2.add_init_script(STUB_NO_CAMERA)
        page2 = ctx2.new_page()
        errors2 = []
        page2.on("pageerror", lambda e: errors2.append(str(e)))
        page2.goto(base, wait_until="load")
        page2.wait_for_timeout(600)
        check("body flagged no-live-camera",
              "no-live-camera" in (page2.get_attribute("body", "class") or ""))
        check("camera buttons hidden", not page2.is_visible(TAKE_PHOTO))
        check("picker still usable", page2.is_visible(CHOOSE_PHOTOS))
        check("no page errors without a camera", not errors2, str(errors2[:3]))
        ctx2.close()

        # ---------------------------------------------------------------
        print("\n5. No Web Share - download without asking")
        ctx3 = browser.new_context(accept_downloads=True)
        ctx3.add_init_script(STUB_NO_SHARE)
        page3 = ctx3.new_page()
        errors3 = []
        page3.on("pageerror", lambda e: errors3.append(str(e)))
        page3.goto(base, wait_until="load")
        page3.wait_for_timeout(600)
        with page3.expect_download(timeout=60000) as dl3:
            page3.click(EXPORT_PDF)
        check("downloads directly with no pointless chooser",
              dl3.value.suggested_filename.endswith(".pdf"),
              dl3.value.suggested_filename)
        check("chooser never appeared", not page3.is_visible("#deliveryChoice.active"))
        check("no page errors on the desktop path", not errors3, str(errors3[:3]))
        ctx3.close()

        browser.close()

    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} CHECK(S) FAILED: " + ", ".join(FAILURES))
        return 1
    print("ALL CAMERA + DELIVERY CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
