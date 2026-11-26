r"""Inline every third-party asset into ``index.html``.

The app is used on site, often with no signal, so it must not depend on a CDN
at load time.  This script replaces the block between the ``VENDOR:BEGIN`` /
``VENDOR:END`` markers in the HTML head with the *contents* of everything in
``vendor/`` — fonts as base64 ``@font-face`` rules, Leaflet's CSS with its
sprite PNGs as ``data:`` URIs, and the three libraries as raw ``<script>``
bodies.

Idempotent: run it again after dropping a newer library into ``vendor/`` and it
rewrites the same block.  On first run (no markers yet) it replaces the legacy
CDN ``<link>``/``<script>`` lines and installs the markers.

Re-fetching ``vendor/`` (only needed on a version bump)::

    curl -sSLO https://unpkg.com/leaflet@1.9.4/dist/leaflet.css
    curl -sSLO https://unpkg.com/leaflet@1.9.4/dist/leaflet.js
    curl -sSLO https://unpkg.com/leaflet@1.9.4/dist/images/{marker-icon,marker-icon-2x,marker-shadow,layers,layers-2x}.png
    curl -sSLO https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js
    curl -sSLO https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js
    # Ubuntu latin subset, weights 400/500/700 -> ubuntu-{400,500,700}.woff2
    # from https://fonts.googleapis.com/css2?family=Ubuntu:wght@400;500;700

NOTE: map *tiles* still come from the selected basemap's server at run time —
they cannot be bundled.  Offline the map pane renders empty unless the service
worker has the tiles cached; every other feature works.

Usage::

    python build_inline_vendor.py            # rewrite in place (keeps a .bak)
    python build_inline_vendor.py --check    # report only, exit 1 if stale
"""
from __future__ import annotations

import argparse
import base64
import re
import shutil
import sys
from datetime import date
from pathlib import Path

try:                                    # cp1252 consoles choke on nothing here,
    sys.stdout.reconfigure(encoding="utf-8")   # but keep the house guard.
except (AttributeError, ValueError):
    pass

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
TARGET = ROOT / "index.html"

BEGIN = "<!-- VENDOR:BEGIN — inlined by build_inline_vendor.py, do not hand-edit -->"
END = "<!-- VENDOR:END -->"

# The CDN references this replaces on first run (the pre-inline head).
LEGACY = re.compile(
    r'[ \t]*<link rel="preconnect" href="https://fonts\.googleapis\.com">.*?'
    r'html2canvas[^\n]*</script>\n',
    re.DOTALL,
)

FONTS = [("400", "ubuntu-400.woff2"),
         ("500", "ubuntu-500.woff2"),
         ("700", "ubuntu-700.woff2")]

# Leaflet resolves these from CSS at run time; with data: URIs that detection
# fails, so they are handed to L.Icon.Default explicitly (see _icon_patch).
LEAFLET_SPRITES = ["marker-icon.png", "marker-icon-2x.png", "marker-shadow.png",
                   "layers.png", "layers-2x.png"]


def _b64(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64,{_b64(path)}"


def _fonts_css() -> str:
    rules = []
    for weight, filename in FONTS:
        src = _data_uri(VENDOR / filename, "font/woff2")
        rules.append(
            "@font-face{font-family:'Ubuntu';font-style:normal;"
            f"font-weight:{weight};font-display:swap;"
            f"src:url({src}) format('woff2');}}"
        )
    return "\n".join(rules)


def _leaflet_css() -> str:
    """Leaflet's stylesheet with its ``url(images/*.png)`` refs inlined."""
    css = (VENDOR / "leaflet.css").read_text(encoding="utf-8")
    for name in LEAFLET_SPRITES:
        css = css.replace(f"url(images/{name})",
                          f"url({_data_uri(VENDOR / name, 'image/png')})")
    left = re.findall(r"url\(images/[^)]+\)", css)
    if left:
        raise SystemExit(f"Un-inlined Leaflet image reference(s): {left}")
    return css


def _icon_patch() -> str:
    """Point ``L.Icon.Default`` at the inlined marker sprites.

    Leaflet normally derives its image path by reading the background-image of
    ``.leaflet-default-icon-path`` out of the stylesheet.  That returns a
    ``data:`` URI once the CSS is inlined, so path-joining produces a broken
    URL and markers render as a missing image.  Overriding the three options
    directly (and dropping ``_getIconUrl``) is the standard bundler fix.
    """
    icon = _data_uri(VENDOR / "marker-icon.png", "image/png")
    retina = _data_uri(VENDOR / "marker-icon-2x.png", "image/png")
    shadow = _data_uri(VENDOR / "marker-shadow.png", "image/png")
    return (
        "delete L.Icon.Default.prototype._getIconUrl;\n"
        "L.Icon.Default.mergeOptions({\n"
        f"  iconUrl: '{icon}',\n"
        f"  iconRetinaUrl: '{retina}',\n"
        f"  shadowUrl: '{shadow}'\n"
        "});"
    )


def _script(path: Path, label: str) -> str:
    js = path.read_text(encoding="utf-8")
    # A literal </script> inside the payload would close the tag early.  None of
    # the current libraries contain one; fail loudly rather than emit broken HTML.
    if re.search(r"</\s*script", js, re.IGNORECASE):
        raise SystemExit(f"{path.name} contains a literal </script> — needs escaping.")
    return f"<script>/* {label} */\n{js}\n</script>"


def build_block() -> str:
    stamp = date.today().strftime("%Y-%m-%d")
    parts = [
        BEGIN,
        f"<!-- Sources vendored in ./vendor, inlined {stamp}. "
        "Map TILES are still fetched from openstreetmap.org at run time. -->",
        f"<style>/* Ubuntu 400/500/700, latin subset */\n{_fonts_css()}\n</style>",
        f"<style>/* Leaflet 1.9.4 */\n{_leaflet_css()}\n</style>",
        _script(VENDOR / "leaflet.js", "Leaflet 1.9.4"),
        f"<script>/* Leaflet default-marker sprites */\n{_icon_patch()}\n</script>",
        _script(VENDOR / "jspdf.umd.min.js", "jsPDF 2.5.1 (UMD)"),
        _script(VENDOR / "html2canvas.min.js", "html2canvas 1.4.1"),
        END,
    ]
    return "\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="report only; exit 1 if the HTML is stale")
    args = ap.parse_args()

    missing = [f for f in ([n for _, n in FONTS] + LEAFLET_SPRITES
                           + ["leaflet.css", "leaflet.js",
                              "jspdf.umd.min.js", "html2canvas.min.js"])
               if not (VENDOR / f).is_file()]
    if missing:
        print(f"ERROR: missing from {VENDOR}: {', '.join(missing)}")
        return 2

    html = TARGET.read_text(encoding="utf-8")
    block = build_block()

    if BEGIN in html and END in html:
        start, end = html.index(BEGIN), html.index(END) + len(END) + 1
        new = html[:start] + block + html[end:]
        mode = "updated"
    else:
        # Replacement passed as a function: the payload is minified JS full of
        # backslash escapes, which re would otherwise parse as template syntax.
        new, n = LEGACY.subn(lambda _m: block, html, count=1)
        if n != 1:
            print("ERROR: could not find the CDN block or the VENDOR markers.")
            return 2
        mode = "installed"

    if new == html:
        print("Already up to date.")
        return 0
    if args.check:
        print(f"STALE — inline block differs ({mode} would change the file).")
        return 1

    backup = TARGET.with_suffix(f".html.bak_{date.today():%y%m%d}")
    if not backup.exists():
        shutil.copy2(TARGET, backup)
    TARGET.write_text(new, encoding="utf-8", newline="")

    leftover = re.findall(r'(?:src|href)="(https?://[^"]+)"', new)
    print(f"{mode}: {TARGET.name} {len(html):,} -> {len(new):,} chars "
          f"(backup {backup.name})")
    print(f"remaining external <script>/<link> refs: {leftover or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
