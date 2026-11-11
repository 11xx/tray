"""A photo shown whole: a pinch over an opened note's photo opens it, and
the viewer zooms and pans the photo at its own size as a phone's gallery
does, in a headless browser against the real service, its touches the
DevTools protocol's."""

import hashlib
import time

from conftest import control
from test_composer import painted
from test_frames import WIDTH, emulate
from test_viewfinder import rect

from tray.store import NOTE_SCHEMA

IMAGE = "document.getElementById('viewer-image')"
VIEWER = "document.getElementById('viewer')"
PHOTO = "Photo 1 of 1"
# The stored photo, and where it lies at fit on the 412 by 915 screen.
OWN_W, OWN_H = 1600, 1200
FIT_W, FIT_H = WIDTH, WIDTH * OWN_H / OWN_W
# zoom.js's DOUBLE, and its most here: LEAST_MOST, as the photo's own
# pixels at 2 device pixels each, 1600 * 2 / 3.5 / 412, are less.
DOUBLE, MOST = 2.5, 3
TEXT = "the beds as they stand now"


def opened(phone, notes=0, reduced=False):
    """A phone with NOTES text notes under a note holding one photo,
    OWN_W by OWN_H, opened, on a touch screen, with reduced motion when
    REDUCED."""
    p = phone()
    emulate(p)
    p.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    motion = "reduce" if reduced else "no-preference"
    p.browser.call(
        "Emulation.setEmulatedMedia",
        {"features": [{"name": "prefers-reduced-motion", "value": motion}]},
    )
    p.open()
    data = painted(p, OWN_W, OWN_H)
    for n in range(notes):
        p.note(f"an earlier note, number {n + 1}")
    p.store.put_blob(data, "image/jpeg")
    blob = "sha256:" + hashlib.sha256(data).hexdigest()
    part = {"kind": "image", "blob": blob, "type": "image/jpeg"}
    p.store.create(
        {"schema": NOTE_SCHEMA, "source": "cli", "text": TEXT, "parts": [part]}
    )
    p.browser.wait_for(f"!!{control(TEXT)}", what="the note's row")
    p.press(TEXT)
    p.browser.wait_for(f"!!{control(PHOTO)}", what="the note's photo")
    time.sleep(0.5)
    return p


def shown(p):
    p.browser.wait_for(
        f"!{VIEWER}.hidden && {IMAGE}.complete && {IMAGE}.naturalWidth > 0"
        f" && getComputedStyle({IMAGE}).visibility === 'visible'"
        f" && {IMAGE}.getAnimations().length === 0",
        what="the photo shown whole, at rest",
    )
    return rect(p, IMAGE)


def tapped_open(p):
    p.press(PHOTO)
    return shown(p)


def test_the_viewer_shows_the_photo_at_its_own_size(phone):
    """The viewer shows the stored photo itself, OWN_W by OWN_H, decoded
    before it shows, not the opened note's thumbnail, whose longer side is
    720 pixels. Rejects a viewer that shows the thumbnail, which zooming
    would blur."""
    p = opened(phone)
    tapped_open(p)
    size = p.browser.evaluate(
        f"[{IMAGE}.naturalWidth, {IMAGE}.naturalHeight, {IMAGE}.complete]"
    )
    assert size == [OWN_W, OWN_H, True]
