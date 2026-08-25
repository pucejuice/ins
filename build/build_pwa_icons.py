r"""Generate the PWA icon set from the branded Voronoi cover art.

Sources the same lib brand asset the PDF header uses
(``__ingeniir-lib/ingeniir/documents/templates/assets/cover_voronoi.svg``)
so the installed app icon, the PDF header and the report covers all read as
one family.

Outputs into ``icons/``:

    icon-192.png            any-purpose, full bleed
    icon-512.png            any-purpose, full bleed
    icon-512-maskable.png   maskable: glyph kept inside the 80% safe zone,
                            because Android crops maskable icons to a circle
                            / squircle and anything outside that ring is lost
    apple-touch-icon.png    180px, iOS home screen

Glyph is a clipboard + tick drawn in white over the mesh: legible at 48 px,
which is the size that actually matters on a home screen.

Usage::

    python build_pwa_icons.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "icons"
SVG = (ROOT.parent / "__ingeniir-lib" / "ingeniir" / "documents" / "templates"
       / "assets" / "cover_voronoi.svg")

# Which slice of the tall (620x1754) cover becomes the square icon.  The
# mid-upper band carries the brighter facets, which keep the mesh readable
# once the icon is scaled down to 48 px.
CROP_TOP_FRAC = 0.06
SUPERSAMPLE = 4          # draw big, downscale — cheap antialiasing


def parse_svg(path: Path):
    svg = path.read_text(encoding="utf-8")
    m = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    w, h = float(m.group(1)), float(m.group(2))
    bg = "#06090B"
    mb = re.search(r'<rect[^>]*fill="(#[0-9A-Fa-f]{6})"', svg)
    if mb:
        bg = mb.group(1)
    polys = []
    for fill, pts in re.findall(
            r'<polygon\s+fill="(#[0-9A-Fa-f]{6})"\s+points="([^"]+)"', svg):
        coords = [tuple(float(v) for v in p.split(","))
                  for p in pts.split() if "," in p]
        if len(coords) >= 3:
            polys.append((fill, coords))
    return w, h, bg, polys


def mesh_square(size: int) -> Image.Image:
    """Square crop of the cover art, scaled to ``size``."""
    sw, sh, bg, polys = parse_svg(SVG)
    side = sw                                  # square, full width of the art
    top = (sh - side) * CROP_TOP_FRAC
    scale = size / side

    img = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(img)
    for fill, pts in polys:
        xy = [((x) * scale, (y - top) * scale) for x, y in pts]
        # Outline in the same colour closes the hairline seams that appear
        # between polygons sharing an edge.
        d.polygon(xy, fill=fill, outline=fill)
    return img


def draw_glyph(img: Image.Image, inset_frac: float) -> None:
    """White clipboard + tick, centred, occupying ``inset_frac`` of the icon."""
    size = img.size[0]
    d = ImageDraw.Draw(img)
    g = size * inset_frac
    x0, y0 = (size - g) / 2, (size - g) / 2
    stroke = max(2, int(g * 0.075))
    r = g * 0.16

    # Clipboard body (rounded rect outline).
    d.rounded_rectangle([x0, y0 + g * 0.10, x0 + g, y0 + g],
                        radius=r, outline="white", width=stroke)
    # Clip at the top.
    cw, ch = g * 0.42, g * 0.17
    d.rounded_rectangle([x0 + (g - cw) / 2, y0,
                         x0 + (g + cw) / 2, y0 + ch],
                        radius=ch / 2.2, fill="white")
    # Tick inside the body.
    d.line([(x0 + g * 0.26, y0 + g * 0.60),
            (x0 + g * 0.44, y0 + g * 0.77),
            (x0 + g * 0.76, y0 + g * 0.38)],
           fill="white", width=stroke, joint="curve")


def build(size: int, out: Path, inset_frac: float) -> None:
    ss = size * SUPERSAMPLE
    img = mesh_square(ss)
    draw_glyph(img, inset_frac)
    img = img.resize((size, size), Image.LANCZOS)
    img.save(out, "PNG", optimize=True)
    print(f"  {out.name:<24} {size}x{size}  {out.stat().st_size // 1024} KB")


def main() -> int:
    if not SVG.is_file():
        print(f"ERROR: brand asset not found at {SVG}")
        return 2
    ICONS.mkdir(exist_ok=True)
    print("PWA icons from", SVG.name)
    # Full-bleed icons can use most of the canvas.
    build(192, ICONS / "icon-192.png", 0.56)
    build(512, ICONS / "icon-512.png", 0.56)
    build(180, ICONS / "apple-touch-icon.png", 0.56)
    # Maskable: Android crops to a circle/squircle, so keep the glyph well
    # inside the 80% safe zone.
    build(512, ICONS / "icon-512-maskable.png", 0.42)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
