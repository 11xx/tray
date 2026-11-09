"""Draw tray's icons, the waiting slip: a white slip with a canary edge,
leaning in a tray, white on steel green.

    python scripts/phone_icons.py [DIR]
    python scripts/phone_icons.py --previews DIR

The first writes the app's icons into DIR, the package's phone directory by
default:
- icon-{192,512}.png: the light tile, a rounded square with the mark on
  60% of it;
- icon-maskable-{192,512}.png: the full square, the mark on 50% of it, inside
  the safe circle of radius 40%;
- icon-monochrome-{192,512}.png: the bare mark in one colour on
  transparency, placed as on the maskable tile, for Android's themed icons;
- favicon-{16,32}.png: the bare mark in steel, filling the square, which
  reads on a light browser tab and on a dark one.
The second writes previews for judging the mark by eye: the light and dark
tiles at 176 px, the tile at 48 and 32 px, the 16 px drawing, the maskable
tile with its safe circle and the monochrome mark. The output depends only
on this file.

The mark is drawn on a 48-unit grid. On a 32 px tile its line and edge
thicken; under 24 px it is a separate drawing on a 16-unit grid that falls
on whole pixels.
"""

import itertools
import math
import struct
import sys
import zlib
from pathlib import Path

STEEL = (0x1D, 0x6A, 0x51)
WHITE = (0xFF, 0xFF, 0xFF)
CANARY = (0xE9, 0xC6, 0x2E)
INK = (0x15, 0x24, 0x1D)
# The dark tile: a night ground held by a hairline, the tray lifted steel.
NIGHT = (0x13, 0x20, 0x1B)
HAIRLINE = (0x31, 0x44, 0x3B)
LIFTED = (0x7C, 0xCB, 0xA8)
PALE = (0xE4, 0xEE, 0xE8)
DARK_CANARY = (0xE2, 0xC4, 0x47)
CORNER = 0.22
SAFE_RADIUS = 0.4
# Samples per pixel side where an outline crosses a pixel.
SAMPLES = 4
# The side of the square blocks a drawing is checked in, in pixels.
BLOCK = 8
OUT = Path(__file__).resolve().parent.parent / "src" / "tray" / "phone"


def tray_line(left, right, top, bottom, bend):
    """The tray's path as runs of points: down the left side, across the
    floor and up the right side, then the two quadratic bends that join
    them."""

    def bend_points(start, control, end):
        steps = 8
        return tuple(
            tuple(
                (1 - t) ** 2 * a + 2 * (1 - t) * t * c + t * t * b
                for a, c, b in zip(start, control, end)
            )
            for t in (i / steps for i in range(steps + 1))
        )

    return (
        ((left, top), (left, bottom - bend)),
        ((left + bend, bottom), (right - bend, bottom)),
        ((right, bottom - bend), (right, top)),
        bend_points((left, bottom - bend), (left, bottom), (left + bend, bottom)),
        bend_points((right - bend, bottom), (right, bottom), (right, bottom - bend)),
    )


class Mark:
    """One drawing of the mark on a GRID-unit square: the slip, a rectangle
    turned by ANGLE degrees about PIVOT; its left EDGE units; and the tray,
    a line of width STROKE with round ends, or ends cut flat at its rim."""

    def __init__(self, grid, slip, edge, pivot, angle, tray, stroke, flat_ends):
        self.grid = grid
        x, y, w, h = slip
        self.slip = (x, y, x + w, y + h)
        self.edge = (x, y, x + edge, y + h)
        self.pivot = pivot
        self.turn = (math.cos(math.radians(-angle)), math.sin(math.radians(-angle)))
        # Each run of the tray with its bounding box, which bounds the
        # distance to the run from below.
        self.tray = tuple(
            (
                (min(x for x, _ in run), min(y for _, y in run))
                + (max(x for x, _ in run), max(y for _, y in run)),
                tuple(itertools.pairwise(run)),
            )
            for run in tray
        )
        self.rim = tray[0][0][1]
        self.half = stroke / 2
        self.flat_ends = flat_ends


# The 48-unit drawing, for tiles from 48 px up.
MARK = Mark(
    grid=48,
    slip=(16.5, 8.2, 18, 29),
    edge=3.6,
    pivot=(16.5, 37.2),
    angle=-7,
    tray=tray_line(6, 42, 26, 39, 3),
    stroke=3.6,
    flat_ends=False,
)
# On a 32 px tile the line and the edge thicken and the slip rises to meet
# the line's new inner face.
MARK_32 = Mark(
    grid=48,
    slip=(16.5, 7.9, 18, 29),
    edge=4.2,
    pivot=(16.5, 36.9),
    angle=-7,
    tray=tray_line(6, 42, 26, 39, 3),
    stroke=4.2,
    flat_ends=False,
)
# Under 24 px: upright, on whole pixels, the tray's ends cut flat.
MARK_16 = Mark(
    grid=16,
    slip=(5, 1, 6, 10),
    edge=2,
    pivot=(5, 11),
    angle=0,
    tray=tray_line(2, 14, 8, 13, 1),
    stroke=2,
    flat_ends=True,
)

# Each look's colours: ground, hairline, tray, edge, slip. A ground of None
# leaves the square transparent.
LIGHT = (STEEL, None, WHITE, CANARY, WHITE)
DARK = (NIGHT, HAIRLINE, LIFTED, DARK_CANARY, PALE)
ONE_COLOUR = (None, None, INK, INK, INK)
FAVICON = (None, None, STEEL, STEEL, STEEL)


def box_distance(x, y, box):
    """Signed distance from (x, y) to the rectangle BOX, negative inside."""
    x0, y0, x1, y1 = box
    dx = max(x0 - x, x - x1)
    dy = max(y0 - y, y - y1)
    return math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0)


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


def mark_distances(mark, x, y):
    """The signed distances from grid point (x, y) to the tray, the edge and
    the slip, in grid units: each is a bound that is never more than the
    distance to that shape's outline."""
    px, py = mark.pivot
    cos, sin = mark.turn
    sx = px + (x - px) * cos - (y - py) * sin
    sy = py + (x - px) * sin + (y - py) * cos
    line = math.inf
    for box, segments in mark.tray:
        if box_distance(x, y, box) < line:
            line = min(line, *(segment_distance(x, y, a, b) for a, b in segments))
    tray = line - mark.half
    if mark.flat_ends:
        tray = max(tray, mark.rim - y)
    return tray, box_distance(sx, sy, mark.edge), box_distance(sx, sy, mark.slip)


class Icon:
    """A square SIZE px wide holding MARK on SHARE of its width, coloured
    by LOOK. A TILE icon's ground is a rounded square; otherwise the ground
    fills the square. RING draws the maskable safe circle over it."""

    def __init__(self, size, mark, share, look, tile, ring=False):
        self.size = size
        self.mark = mark
        self.look = look
        self.tile = tile
        self.ring = ring
        self.unit = share * size / mark.grid
        self.origin = (size - share * size) / 2

    def sample(self, x, y):
        """The colour and opacity at pixel point (x, y), and how far the
        nearest outline is, in pixels."""
        ground, hairline, *inks = self.look
        size = self.size
        near = math.inf
        colour, alpha = ground, 0.0 if ground is None else 1.0
        if self.tile:
            edge = rounded_square_distance(x / size, y / size, CORNER) * size
            near = abs(edge)
            if edge > 0:
                alpha = 0.0
            elif hairline is not None:
                near = min(near, abs(edge + 1))
                if edge > -1:
                    colour = hairline
        if self.ring:
            ring = (
                abs(math.hypot(x - size / 2, y - size / 2) - SAFE_RADIUS * size) - 0.5
            )
            near = min(near, abs(ring))
            if ring <= 0:
                colour = tuple(round(c + (w - c) * 0.6) for c, w in zip(colour, WHITE))
        if alpha == 0.0 and self.tile:
            return colour or inks[0], 0.0, near
        gx = (x - self.origin) / self.unit
        gy = (y - self.origin) / self.unit
        for distance, ink in zip(mark_distances(self.mark, gx, gy), inks):
            near = min(near, abs(distance) * self.unit)
            if distance <= 0:
                return ink, 1.0, near
        return colour or inks[0], alpha, near

    def pixel(self, column, row):
        colour, alpha, near = self.sample(column + 0.5, row + 0.5)
        if near >= 0.75:
            return colour, alpha
        total = [0.0, 0.0, 0.0]
        cover = 0.0
        for i in range(SAMPLES):
            for j in range(SAMPLES):
                x = column + (i + 0.5) / SAMPLES
                y = row + (j + 0.5) / SAMPLES
                colour, alpha, _ = self.sample(x, y)
                cover += alpha
                for k in range(3):
                    total[k] += colour[k] * alpha
        if cover == 0.0:
            return colour, 0.0
        return tuple(c / cover for c in total), cover / SAMPLES**2

    def rows(self):
        """The icon as RGBA rows. A block whose centre lies farther from
        every outline than its corners do is one colour throughout."""
        block = BLOCK
        pixels = [[None] * self.size for _ in range(self.size)]
        for top in range(0, self.size, block):
            for left in range(0, self.size, block):
                middle = (left + block / 2, top + block / 2)
                colour, alpha, near = self.sample(*middle)
                uniform = near >= block / math.sqrt(2) + 0.75
                for row in range(top, min(top + block, self.size)):
                    for column in range(left, min(left + block, self.size)):
                        pixels[row][column] = (
                            (colour, alpha) if uniform else self.pixel(column, row)
                        )
        for line in pixels:
            yield b"".join(
                bytes(round(c) for c in colour) + bytes([round(alpha * 255)])
                for colour, alpha in line
            )


def png(icon):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", icon.size, icon.size, 8, 6, 0, 0, 0)
    raw = b"".join(b"\0" + row for row in icon.rows())
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def icons():
    """Each icon's file name and PNG bytes."""
    for size in (192, 512):
        yield f"icon-{size}.png", png(Icon(size, MARK, 0.6, LIGHT, tile=True))
        yield f"icon-maskable-{size}.png", png(Icon(size, MARK, 0.5, LIGHT, tile=False))
        yield (
            f"icon-monochrome-{size}.png",
            png(Icon(size, MARK, 0.5, ONE_COLOUR, tile=False)),
        )
    yield "favicon-16.png", png(Icon(16, MARK_16, 1.0, FAVICON, tile=False))
    yield "favicon-32.png", png(Icon(32, MARK_32, 1.0, FAVICON, tile=False))


def previews():
    """Each preview's file name and PNG bytes."""
    yield "tile-light-176.png", png(Icon(176, MARK, 0.6, LIGHT, tile=True))
    yield "tile-dark-176.png", png(Icon(176, MARK, 0.6, DARK, tile=True))
    yield "tile-light-48.png", png(Icon(48, MARK, 0.6, LIGHT, tile=True))
    yield "tile-light-32.png", png(Icon(32, MARK_32, 0.6, LIGHT, tile=True))
    yield "tile-dark-48.png", png(Icon(48, MARK, 0.6, DARK, tile=True))
    yield "tile-dark-32.png", png(Icon(32, MARK_32, 0.6, DARK, tile=True))
    yield "mark-16-light.png", png(Icon(16, MARK_16, 1.0, LIGHT, tile=False))
    yield "mark-16.png", png(Icon(16, MARK_16, 1.0, FAVICON, tile=False))
    yield (
        "maskable-safe-circle-176.png",
        png(Icon(176, MARK, 0.5, LIGHT, tile=False, ring=True)),
    )
    yield "monochrome-176.png", png(Icon(176, MARK, 0.5, ONE_COLOUR, tile=False))


def main(argv):
    if len(argv) > 2 and argv[1] == "--previews":
        out, drawings = Path(argv[2]), previews()
    else:
        out, drawings = (Path(argv[1]) if len(argv) > 1 else OUT), icons()
    for name, data in drawings:
        (out / name).write_bytes(data)
        print(out / name)


if __name__ == "__main__":
    main(sys.argv)
