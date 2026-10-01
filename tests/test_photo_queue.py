"""Photo queue: new photos join the end of a batch, and the page will not be left with photos unsaved.

Dan 2026-10-01: "if in a photo input queue, if the user hits take photo it tags on to the end of the existing
queue or warns the user it will wipe the existing queue if that is not possible. we also need a javascript
leave page warning for if there is an active photo queue so the user cannot accidentally navigate away and
loose all of their photos".

Checks, all against real application state (freeFormQueue, freeFormBatchTotal, currentPhotoBlob):
  1. picker batch + live-camera shot + second picker batch all append; nothing is replaced;
  2. every queued photo is then described and saved, in order;
  3. leave-page guard: beforeunload is cancelled while photos are pending, and a real page close raises the
     browser's beforeunload dialog; with nothing pending there is no guard;
  4. Cancel with a queue asks first; dismissing keeps the queue, accepting wipes it;
  5. photos taken while editing an existing item wait, then open after the edit is saved;
  6. starting an edit while a new photo is pending is refused (it would have hidden and dropped the photo).

Run directly:  python tests/test_photo_queue.py
"""
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_camera_and_delivery import (TAKE_PHOTO, SAVE_ITEM, STUB_SHARE, FAILURES, check,  # noqa: E402
                                      free_port, serve)
from playwright.sync_api import sync_playwright  # noqa: E402

import tempfile  # noqa: E402

from PIL import Image  # noqa: E402

# Three distinct JPEGs, made here so the test needs no binary fixtures.
_TMP = Path(tempfile.mkdtemp(prefix="photo_queue_"))
SHOTS = []
for _i, _rgb in enumerate(((200, 60, 60), (60, 160, 60), (60, 60, 200))):
    _f = _TMP / f"queue_{_i}.jpg"
    Image.new("RGB", (640 + 40 * _i, 480), _rgb).save(_f, "JPEG", quality=90)
    SHOTS.append(str(_f))


def state(page):
    return page.evaluate("() => ({q: freeFormQueue.length, total: freeFormBatchTotal, "
                         "form: currentPhotoBlob !== null, items: freeFormItems.length, "
                         "editing: editingItemIndex, banner: document.getElementById('photoQueueBanner').textContent})")


def pick(page, files):
    page.set_input_files("#freeFormPhotoInput", files)


def live_shots(page, n):
    page.click(TAKE_PHOTO)
    page.wait_for_selector("#cameraOverlay.active", timeout=10000)
    page.wait_for_function("() => document.getElementById('cameraVideo').videoWidth > 0", timeout=15000)
    for k in range(1, n + 1):
        page.click("#camShutter")
        page.wait_for_function(f"() => camShots.length === {k}", timeout=10000)
    page.click("#camDone")
    page.wait_for_function("() => !document.getElementById('cameraOverlay').classList.contains('active')")


def save_current(page, text):
    before = page.evaluate("() => freeFormItems.length")
    page.fill("#descriptionInput", text)
    page.click(SAVE_ITEM)
    page.wait_for_function(f"() => freeFormItems.length === {before + 1}", timeout=15000)


def beforeunload_cancelled(page):
    return page.evaluate("() => { const e = new Event('beforeunload', {cancelable: true});"
                         " window.dispatchEvent(e); return e.defaultPrevented; }")


def main():
    port = free_port()
    serve(port)
    base = f"http://127.0.0.1:{port}/"
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        ctx = browser.new_context(permissions=["camera"])
        ctx.add_init_script(STUB_SHARE)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base, wait_until="load")
        page.wait_for_timeout(600)

        print("1. New photos append to the queue")
        check("no guard with nothing pending", beforeunload_cancelled(page) is False)
        pick(page, SHOTS[:2])
        page.wait_for_function("() => currentPhotoBlob !== null", timeout=10000)
        s = state(page)
        check("picker batch of 2 opens photo 1, 1 waiting", s["q"] == 1 and s["total"] == 2, str(s))
        first_blob_size = page.evaluate("() => currentPhotoBlob.size")

        live_shots(page, 1)
        page.wait_for_function("() => freeFormQueue.length === 2", timeout=10000)
        s = state(page)
        check("live shot appended (queue 2, total 3)", s["q"] == 2 and s["total"] == 3, str(s))
        check("photo in the form NOT replaced",
              page.evaluate("() => currentPhotoBlob.size") == first_blob_size)
        check("banner counts the appended photo", "Photo 1 of 3" in s["banner"], s["banner"])

        pick(page, SHOTS[2:3])
        page.wait_for_function("() => freeFormQueue.length === 3", timeout=10000)
        s = state(page)
        check("second picker batch appended (queue 3, total 4)", s["q"] == 3 and s["total"] == 4, str(s))

        print("\n2. Leave-page guard while photos are pending")
        check("beforeunload cancelled with photos pending", beforeunload_cancelled(page) is True)
        dialogs = []

        def on_dialog(d):
            dialogs.append(d.type)
            d.dismiss()
        page.on("dialog", on_dialog)
        page.close(run_before_unload=True)
        page.wait_for_timeout(800)
        check("real page close raises the beforeunload dialog", "beforeunload" in dialogs, str(dialogs))
        check("page still open after dismissing", not page.is_closed())
        page.remove_listener("dialog", on_dialog)

        print("\n3. Every queued photo is described and saved in order")
        start = state(page)["items"]
        for i in range(4):
            page.wait_for_function("() => currentPhotoBlob !== null", timeout=10000)
            save_current(page, f"Queued photo {i + 1}")
        s = state(page)
        check("all 4 saved", s["items"] == start + 4, str(s))
        check("queue empty and form closed", s["q"] == 0 and not s["form"], str(s))
        check("no guard once everything is saved", beforeunload_cancelled(page) is False)

        print("\n4. Cancel asks before wiping a queue")
        pick(page, SHOTS[:3])
        page.wait_for_function("() => freeFormQueue.length === 2 && currentPhotoBlob !== null", timeout=10000)
        seen = []
        page.once("dialog", lambda d: (seen.append(d.message), d.dismiss()))
        page.evaluate("() => cancelPhotoCapture()")
        page.wait_for_timeout(300)
        s = state(page)
        check("confirm shown naming the 3 photos", bool(seen) and "3 unsaved photos" in seen[0], str(seen))
        check("dismissing keeps the queue", s["q"] == 2 and s["form"], str(s))
        page.once("dialog", lambda d: d.accept())
        page.evaluate("() => cancelPhotoCapture()")
        page.wait_for_timeout(300)
        s = state(page)
        check("accepting wipes the queue", s["q"] == 0 and not s["form"], str(s))

        print("\n5. Photos taken during an edit wait for it")
        page.evaluate("() => editItem(0)")
        check("editing item 1", state(page)["editing"] == 0)
        pick(page, SHOTS[:1])
        page.wait_for_function("() => freeFormQueue.length === 1", timeout=10000)
        s = state(page)
        check("photo queued, edit still open", s["q"] == 1 and s["editing"] == 0 and not s["form"], str(s))
        check("guard on while a photo waits behind the edit", beforeunload_cancelled(page) is True)
        page.fill("#descriptionInput", "Edited item 1")
        page.click(SAVE_ITEM)
        page.wait_for_function("() => editingItemIndex === null && currentPhotoBlob !== null", timeout=10000)
        check("queued photo opened after the edit was saved", state(page)["q"] == 0)

        print("\n6. Editing is refused while a new photo is pending")
        page.evaluate("() => editItem(0)")
        s = state(page)
        check("edit refused, pending photo kept", s["editing"] is None and s["form"], str(s))
        save_current(page, "Photo taken during edit")

        check("no page errors", not errors, str(errors[:3]))
        ctx.close()
        browser.close()

    print(f"\n{'ALL PASSED' if not FAILURES else f'{len(FAILURES)} FAILED: ' + ', '.join(FAILURES)}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
