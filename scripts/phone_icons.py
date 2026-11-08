"""Draw the phone app's icons: a tray with an arrow dropping into it, white on
the record bar's steel green. The "any" icons are rounded squares; the
maskable ones fill the square and keep the glyph inside the central safe
circle.

    python scripts/phone_icons.py [DIR]

writes icon-{192,512}.png and icon-maskable-{192,512}.png into DIR, the
package's phone directory by default. The output depends only on this file.
"""

import math
import struct
import sys
import zlib
from pathlib import Path

STEEL = (0x1D, 0x6A, 0x51)
WHITE = (0xFF, 0xFF, 0xFF)
SIZES = (192, 512)
# The glyph as round-capped strokes in a unit box: the tray, then the arrow.
STROKES = (
    ((0.16, 0.56), (0.16, 0.82)),
    ((0.16, 0.82), (0.84, 0.82)),
    ((0.84, 0.82), (0.84, 0.56)),
    ((0.5, 0.14), (0.5, 0.62)),
    ((0.32, 0.45), (0.5, 0.63)),
    ((0.68, 0.45), (0.5, 0.63)),
)
STROKE = 0.055
# The glyph box's side as a share of the icon: the maskable glyph stays
# within the safe circle of radius 0.4.
GLYPH = {False: 0.6, True: 0.5}
CORNER = 0.22
OUT = Path(__file__).resolve().parent.parent / "src" / "tray" / "phone"


def segment_distance(x, y, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - ax - t * dx, y - ay - t * dy)


def rounded_square_distance(x, y, radius):
    """Signed distance from (x, y) to the unit square with rounded corners."""
    qx = abs(x - 0.5) - (0.5 - radius)
    qy = abs(y - 0.5) - (0.5 - radius)
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    return outside + min(max(qx, qy), 0.0) - radius


def coverage(distance, pixel):
    """The share of a pixel covered by a shape at signed DISTANCE from its
    centre, with distances in units where a pixel is PIXEL wide."""
    return max(0.0, min(1.0, 0.5 - distance / pixel))


def render(size, maskable):
    """The icon as RGBA rows."""
    pixel = 1.0 / size
    glyph = GLYPH[maskable]
    origin = (1.0 - glyph) / 2
    rows = []
    for row in range(size):
        y = (row + 0.5) * pixel
        line = bytearray()
        for column in range(size):
            x = (column + 0.5) * pixel
            alpha = 1.0
            if not maskable:
                alpha = coverage(rounded_square_distance(x, y, CORNER), pixel)
            gx, gy = (x - origin) / glyph, (y - origin) / glyph
            ink = 0.0
            if -0.1 < gx < 1.1 and -0.1 < gy < 1.1:
                near = min(segment_distance(gx, gy, a, b) for a, b in STROKES)
                ink = coverage((near - STROKE) * glyph, pixel)
            line += bytes(round(c + (w - c) * ink) for c, w in zip(STEEL, WHITE))
            line.append(round(alpha * 255))
        rows.append(bytes(line))
    return rows


def png(rows):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    size = len(rows)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    raw = b"".join(b"\0" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def icons():
    """Each icon's file name and PNG bytes."""
    for size in SIZES:
        yield f"icon-{size}.png", png(render(size, maskable=False))
        yield f"icon-maskable-{size}.png", png(render(size, maskable=True))


def main(argv):
    out = Path(argv[1]) if len(argv) > 1 else OUT
    for name, data in icons():
        (out / name).write_bytes(data)
        print(out / name)


if __name__ == "__main__":
    main(sys.argv)
