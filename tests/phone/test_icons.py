import http.client
import importlib.util
import json
import math
import re
import struct
import threading
import zlib
from pathlib import Path

import pytest

from tray.service import Server
from tray.store import Store

ROOT = Path(__file__).parents[2]
PHONE = ROOT / "src" / "tray" / "phone"
STEEL = (0x1D, 0x6A, 0x51)
# Each manifest icon with its size and purpose.
APP_ICONS = {
    "icon-192.png": ("192x192", "any"),
    "icon-512.png": ("512x512", "any"),
    "icon-maskable-192.png": ("192x192", "maskable"),
    "icon-maskable-512.png": ("512x512", "maskable"),
    "icon-monochrome-192.png": ("192x192", "monochrome"),
    "icon-monochrome-512.png": ("512x512", "monochrome"),
}
FAVICONS = {"favicon-16.png": "16x16", "favicon-32.png": "32x32"}


def generator():
    spec = importlib.util.spec_from_file_location(
        "phone_icons", ROOT / "scripts" / "phone_icons.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def drawn():
    return dict(generator().icons())


def decode(data):
    """An 8-bit RGBA PNG's width, height and rows of (r, g, b, a) pixels."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, idat = 8, b""
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        kind, body = data[at + 4 : at + 8], data[at + 8 : at + 8 + length]
        if kind == b"IHDR":
            width, height, depth, colour, _, _, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            assert (depth, colour, interlace) == (8, 6, 0)
        elif kind == b"IDAT":
            idat += body
        at += 12 + length
    raw = zlib.decompress(idat)
    stride = width * 4
    rows, above = [], bytes(stride)
    for y in range(height):
        kind = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)])
        for x in range(stride):
            left = line[x - 4] if x >= 4 else 0
            up = above[x]
            corner = above[x - 4] if x >= 4 else 0
            if kind == 1:
                line[x] = (line[x] + left) & 0xFF
            elif kind == 2:
                line[x] = (line[x] + up) & 0xFF
            elif kind == 3:
                line[x] = (line[x] + (left + up) // 2) & 0xFF
            elif kind == 4:
                guess = left + up - corner
                near = min(
                    (abs(guess - left), 0, left),
                    (abs(guess - up), 1, up),
                    (abs(guess - corner), 2, corner),
                )
                line[x] = (line[x] + near[2]) & 0xFF
        rows.append([tuple(line[x : x + 4]) for x in range(0, stride, 4)])
        above = bytes(line)
    return width, height, rows


def shell():
    """The files the service worker caches."""
    source = (PHONE / "sw.js").read_text()
    listed = source.split("const SHELL = [", 1)[1].split("];", 1)[0]
    return {name.strip().strip('"/') for name in listed.split(",") if name.strip()}


def test_the_icons_are_what_their_generator_draws(drawn):
    """Every committed icon is byte-identical to scripts/phone_icons.py's
    output. Rejects a binary icon without a generator that reproduces it."""
    assert sorted(drawn) == sorted(path.name for path in PHONE.glob("*.png"))
    for name, data in drawn.items():
        assert (PHONE / name).read_bytes() == data, name


def test_the_generator_is_deterministic(drawn):
    """Drawing the icons again gives byte-identical files. Rejects output
    that depends on the time, the run or the order of a set."""
    assert dict(generator().icons()) == drawn


def test_each_icon_decodes_at_its_declared_size():
    """Each app icon and favicon is a PNG whose pixels match the size the
    manifest or the page declares for it. Rejects an icon drawn at one size
    and declared at another."""
    declared = {name: size for name, (size, _) in APP_ICONS.items()} | FAVICONS
    for name, size in declared.items():
        width, height, rows = decode((PHONE / name).read_bytes())
        assert f"{width}x{height}" == size, name
        assert len(rows) == height and all(len(row) == width for row in rows)


def test_the_maskable_mark_stays_inside_the_safe_circle():
    """The maskable icons fill their square with the steel ground, and every
    pixel of the mark lies within the safe circle, radius 40% of the tile,
    that every mask keeps. Rejects a mark a round or squircle mask cuts."""
    for size in (192, 512):
        _, _, rows = decode((PHONE / f"icon-maskable-{size}.png").read_bytes())
        marked = 0
        for y, row in enumerate(rows):
            for x, (*colour, alpha) in enumerate(row):
                assert alpha == 255, (size, x, y)
                if tuple(colour) != STEEL:
                    marked += 1
                    radius = math.hypot(x + 0.5 - size / 2, y + 0.5 - size / 2)
                    assert radius <= 0.4 * size, (size, x, y)
        assert marked > size, size


def test_the_monochrome_icon_is_one_colour_on_transparency():
    """The monochrome icons are the bare mark in one colour, the slip's edge
    included, on a transparent square, inside the safe circle like the
    maskable mark. Rejects a second colour, such as a canary edge, which a
    themed icon would drop, and an opaque ground, which would theme as a
    solid square."""
    for size in (192, 512):
        _, _, rows = decode((PHONE / f"icon-monochrome-{size}.png").read_bytes())
        pixels = [
            (x, y, pixel) for y, row in enumerate(rows) for x, pixel in enumerate(row)
        ]
        inked = [(x, y, pixel) for x, y, pixel in pixels if pixel[3] > 0]
        assert len({pixel[:3] for _, _, pixel in inked}) == 1, size
        assert any(pixel[3] == 255 for _, _, pixel in inked), size
        assert rows[0][0][3] == 0 and rows[size // 2][0][3] == 0, size
        for x, y, _ in inked:
            radius = math.hypot(x + 0.5 - size / 2, y + 0.5 - size / 2)
            assert radius <= 0.4 * size, (size, x, y)


def test_the_manifest_lists_every_app_icon_and_the_shell_caches_it(drawn):
    """The manifest lists every app icon the generator draws with its size
    and purpose, the favicons aside; every listed file exists and the
    service worker caches it, favicons included. Rejects a drawn icon the
    installed app never sees, a listed icon that is missing, and one that
    is missing offline."""
    assert set(drawn) == set(APP_ICONS) | set(FAVICONS)
    manifest = json.loads((PHONE / "manifest.webmanifest").read_text())
    listed = {
        icon["src"].removeprefix("/"): (icon["sizes"], icon["purpose"])
        for icon in manifest["icons"]
    }
    assert listed == APP_ICONS
    assert all(icon["type"] == "image/png" for icon in manifest["icons"])
    for name in set(listed) | set(FAVICONS):
        assert (PHONE / name).is_file(), name
        assert name in shell(), name


def test_the_favicon_links_resolve(tmp_path):
    """index.html links a 16 and a 32 px favicon, and the service answers
    each link with that PNG. Rejects a link to a missing file and a page
    whose tab shows the browser's blank icon."""
    page = (PHONE / "index.html").read_text()
    links = dict(
        re.findall(
            r'<link rel="icon" href="/([^"]+)" sizes="([^"]+)" type="image/png">', page
        )
    )
    assert links == FAVICONS
    login = "user@example.com"
    server = Server(
        ("127.0.0.1", 0),
        Store(tmp_path / "data"),
        (login,),
        static_dir=PHONE,
        log=lambda line: None,
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for name, size in links.items():
            connection = http.client.HTTPConnection(
                "127.0.0.1", server.server_address[1], timeout=10
            )
            connection.request(
                "GET", f"/{name}", headers={"Tailscale-User-Login": login}
            )
            response = connection.getresponse()
            data = response.read()
            connection.close()
            assert (response.status, response.headers["Content-Type"]) == (
                200,
                "image/png",
            ), name
            width, height, _ = decode(data)
            assert f"{width}x{height}" == size, name
    finally:
        server.shutdown()
        server.server_close()
