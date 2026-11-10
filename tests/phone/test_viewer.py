"""A photo shown whole: a pinch over an opened note's photo opens it, and
the viewer zooms and pans the photo at its own size as a phone's gallery
does, in a headless browser against the real service, its touches the
DevTools protocol's."""

import hashlib
import time

from conftest import control
from test_composer import painted
from test_frames import HEIGHT, WIDTH, emulate
from test_viewfinder import fingers, rect

from tray.store import NOTE_SCHEMA

IMAGE = "document.getElementById('viewer-image')"
VIEWER = "document.getElementById('viewer')"
SCROLLER = "document.getElementById('scroller')"
PHOTO = "Photo 1 of 1"
# The stored photo, and where it lies at fit on the 412 by 915 screen.
OWN_W, OWN_H = 1600, 1200
FIT_W, FIT_H = WIDTH, WIDTH * OWN_H / OWN_W
FIT_Y = (HEIGHT - FIT_H) / 2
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


def at_rest(p):
    time.sleep(0.1)
    p.browser.wait_for(
        f"{IMAGE}.getAnimations().length === 0", what="the photo at rest"
    )
    return rect(p, IMAGE)


def tapped_open(p):
    p.press(PHOTO)
    return shown(p)


def near(a, b, within=2):
    return abs(a - b) <= within


def drag(p, start, end, steps=12, lift=True):
    send = p.browser.call

    def point(x, y):
        return [{"x": x, "y": y, "id": 0}]

    send(
        "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": point(*start)}
    )
    for step in range(1, steps + 1):
        x = start[0] + (end[0] - start[0]) * step / steps
        y = start[1] + (end[1] - start[1]) * step / steps
        send(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": point(x, y)},
        )
        time.sleep(1 / 60)
    if lift:
        send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def tap(p, x, y):
    send = p.browser.call
    send(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": x, "y": y, "id": 0}]},
    )
    send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def test_a_pinch_over_an_opened_notes_photo_opens_it_and_elsewhere_does_not(phone):
    """Two fingers spreading over an opened note's photo open it whole, and
    the photo goes on following the same pinch: it grows past the size it
    had on the note while the fingers are down. Two fingers spreading over
    the note's head open nothing. Rejects a pinch that does nothing on a
    photo, a viewer that opens at fit and drops the pinch, and one that
    opens wherever a pinch lands."""
    p = opened(phone)
    head = rect(p, control(TEXT))
    fingers(p, head["x"] + head["w"] / 2, head["y"] + head["h"] / 2, 40, 200)
    time.sleep(0.5)
    assert p.browser.evaluate(f"{VIEWER}.hidden")

    photo = rect(p, control(PHOTO))
    x, y = photo["x"] + photo["w"] / 2, photo["y"] + photo["h"] / 2
    fingers(p, x, y, 60, 180, lift=False)
    p.browser.wait_for(
        f"!{VIEWER}.hidden && {IMAGE}.src.includes('/blobs/') && {IMAGE}.complete"
        f" && getComputedStyle({IMAGE}).visibility === 'visible'",
        what="the photo opened by the pinch",
    )
    # Three times as far apart as the pinch began: the photo three times
    # its size on the note, about the fingers, which have not moved, once
    # the pinch's last moves have landed.
    p.browser.wait_for(
        f"(() => {{ const r = {IMAGE}.getBoundingClientRect();"
        f" return Math.abs(r.width - {3 * photo['w']}) <= 4"
        f" && Math.abs(r.x + r.width / 2 - {x}) <= 4; }})()",
        what="the photo following the pinch to three times its size",
    )
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    settled = at_rest(p)
    assert FIT_W - 1 <= settled["w"] <= MOST * FIT_W + 1
    p.browser.evaluate("history.back()")
    p.browser.wait_for(f"{VIEWER}.hidden", what="Back closing the photo")


def test_a_pinch_in_the_viewer_zooms_about_the_fingers_within_the_limits(phone):
    """A pinch in the viewer scales the photo about the point between the
    fingers: the point under them stays under them. Pinched far past the
    most, it settles at the most, MOST times fit; pinched below fit, it
    springs back to fit, centred. Rejects a photo that cannot zoom, a zoom
    about the photo's middle or corner, a zoom without a limit, and one
    left smaller than fit."""
    p = opened(phone)
    assert near(tapped_open(p)["w"], FIT_W)

    fingers(p, 300, 400, 100, 200, lift=False)
    held = rect(p, IMAGE)
    assert near(held["w"], 2 * FIT_W, 3)
    assert near(held["x"], 300 - 2 * 300, 3)
    assert near(held["y"], 400 - 2 * (400 - FIT_Y), 3)
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    assert near(at_rest(p)["w"], 2 * FIT_W, 3)

    fingers(p, WIDTH / 2, HEIGHT / 2, 60, 360, lift=False)
    assert rect(p, IMAGE)["w"] > MOST * FIT_W + 10
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    assert near(at_rest(p)["w"], MOST * FIT_W, 2)

    fingers(p, WIDTH / 2, HEIGHT / 2, 360, 40, lift=False)
    assert rect(p, IMAGE)["w"] < FIT_W - 10
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    back = at_rest(p)
    assert near(back["w"], FIT_W) and near(back["x"], 0) and near(back["y"], FIT_Y)


def test_a_drag_pans_only_while_zoomed_and_inside_the_photos_edges(phone):
    """At fit a one-finger drag leaves the photo where it is. Zoomed to
    twice fit, a drag moves it, and however far it goes the photo's edge
    stops at the screen's: its left edge at the screen's left, its right
    at the screen's right, and up and down, where it is shorter than the
    screen, it stays centred. Rejects a drag that moves a photo at fit, one
    that does not pan a zoomed photo, and one that drags it off its
    edges."""
    p = opened(phone)
    fit = tapped_open(p)
    drag(p, (150, 450), (350, 650))
    assert at_rest(p) == fit

    fingers(p, WIDTH / 2, FIT_Y + FIT_H / 2, 100, 200)
    zoomed = at_rest(p)
    assert near(zoomed["w"], 2 * FIT_W, 3)
    drag(p, (100, 450), (130, 450))
    moved = at_rest(p)
    assert moved["x"] > zoomed["x"] + 20
    drag(p, (60, 450), (400, 200), steps=30)
    right = at_rest(p)
    assert near(right["x"], 0) and near(right["y"], (HEIGHT - right["h"]) / 2)
    for _ in range(2):
        drag(p, (400, 450), (20, 700), steps=60)
    left = at_rest(p)
    assert near(left["x"] + left["w"], WIDTH) and near(left["y"], right["y"])


def test_a_double_tap_zooms_in_about_it_and_a_second_returns_to_fit(phone):
    """A double tap at fit zooms the photo to DOUBLE times fit about the
    tap, and a second double tap returns it to fit. With reduced motion
    each is a jump, with no animation. Rejects a double tap that does
    nothing, one that zooms about the middle, a second that zooms further,
    and a zoom that animates under reduced motion."""
    p = opened(phone, reduced=True)
    fit = tapped_open(p)
    tap(p, 300, 400)
    time.sleep(0.05)
    tap(p, 300, 400)
    zoomed = rect(p, IMAGE)
    assert p.browser.evaluate(f"{IMAGE}.getAnimations().length") == 0
    assert near(zoomed["w"], DOUBLE * FIT_W, 3)
    assert near(zoomed["x"], 300 - DOUBLE * 300, 3)
    time.sleep(0.5)
    tap(p, 200, 450)
    time.sleep(0.05)
    tap(p, 200, 450)
    assert p.browser.evaluate(f"{IMAGE}.getAnimations().length") == 0
    assert rect(p, IMAGE) == fit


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


def test_a_one_finger_scroll_over_a_photo_is_not_taken(phone):
    """A one-finger drag up from an opened note's photo scrolls the list by
    the drag, and the photo stays closed: the pinch's listeners neither
    take nor hold up a scroll. Rejects a touch handler that cancels a
    single finger's touch, which stops the list scrolling."""
    p = opened(phone, notes=12)
    photo = rect(p, control(PHOTO))
    p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {photo['y'] - 300})")
    time.sleep(0.5)
    photo = rect(p, control(PHOTO))
    x, y = photo["x"] + photo["w"] / 2, photo["y"] + photo["h"] / 2
    top = p.browser.evaluate(f"{SCROLLER}.scrollTop")
    drag(p, (x, y), (x, y - 300), steps=20)
    time.sleep(0.5)
    assert p.browser.evaluate(f"{SCROLLER}.scrollTop") >= top + 250
    assert p.browser.evaluate(f"{VIEWER}.hidden")
