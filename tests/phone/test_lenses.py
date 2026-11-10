"""The viewfinder's lens chips: the lenses a side of the phone has, found
from the focal lengths each input's still records, a chip each, and a
pinch that crosses from one lens to the next, in a headless browser
against the real service, on the stand-in camera of stand_in.py listing a
phone's inputs."""

import json
import time

from stand_in import PHONE, TELEPHOTO, camera, inputs_of
from test_composer import removes
from test_viewfinder import (
    FRAME,
    ZOOM,
    hold,
    middle,
    open_viewfinder,
    sensor,
    touch,
)

CHIPS = "[...document.querySelectorAll('#camera-chips button')]"
SHOWING = (
    "document.getElementById('viewfinder').srcObject"
    "?.getVideoTracks()[0]?.getSettings().deviceId"
)
FINDING = "document.getElementById('camera-finding')"
# A still that finds a lens: the smallest the camera takes, without fill
# light.
PROBE = {"imageWidth": 160, "imageHeight": 120, "fillLightMode": "off"}


def chips(p):
    """The chips' words and which is checked."""
    return p.browser.evaluate(
        f"{CHIPS}.map((e) => [e.textContent, e.getAttribute('aria-checked')])"
    )


def ids(listed, *labels):
    by_label = {each["label"]: each["id"] for each in listed}
    return [by_label[label] for label in labels]


def probes(p):
    """The device IDs of the stills taken to find lenses, in order."""
    return p.browser.evaluate(
        "window.__shots.flatMap((s, n) => s.fillLightMode === 'off'"
        " && s.imageWidth === 160 ? [window.__shotBy[n]] : [])"
    )


def ready(count):
    """An expression for the picture shown with COUNT chips."""
    return f"{CHIPS}.length === {count} && {FINDING}.hidden"


def gesture(p, x, y, gaps, pause=0.02):
    """Two fingers at X, Y, set down GAPS[0] pixels apart and moved through
    the rest of GAPS, left down."""

    def points(gap):
        return [
            {"x": x - gap / 2, "y": y, "id": 0},
            {"x": x + gap / 2, "y": y, "id": 1},
        ]

    send = p.browser.call
    for n, gap in enumerate(gaps):
        kind = "touchStart" if n == 0 else "touchMove"
        send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points(gap)})
        time.sleep(pause)


def lift(p):
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def test_a_lens_is_offered_from_the_focal_lengths_its_still_records(phone):
    """On a side listing the main lens, 26 mm equivalent, the ultrawide,
    13 mm, a crop of the main lens's sensor, 39 mm at the same 4.3 mm, and
    an input whose still records no 35 mm equivalent, the lens row offers
    0.5x and 1x, the main lens checked. Each input gave one still, the
    smallest without fill light, before the picture opened on the main
    lens. Rejects a crop offered as a lens of its own, a factor guessed for
    an input without an equivalent, and lenses found behind the picture."""
    listed = inputs_of(
        [
            *PHONE,
            {
                "label": "camera 5, facing back",
                "facing": "environment",
                "mm": 4.3,
                "eq": 39,
            },
            {"label": "camera 6, facing back", "facing": "environment", "mm": 7},
        ]
    )
    main, wide, crop, bare = ids(
        listed,
        "camera 0, facing back",
        "camera 2, facing back",
        "camera 5, facing back",
        "camera 6, facing back",
    )
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(2))
    assert chips(p) == [["0.5x", "false"], ["1x", "true"]]
    assert p.browser.evaluate(SHOWING) == main
    assert sorted(probes(p)) == sorted([main, wide, crop, bare])
    assert all(shot == PROBE for shot in p.browser.evaluate("window.__shots"))
    # The side's default, the ultrawide, each other input in turn, then the
    # main lens's picture.
    assert p.browser.evaluate("window.__opened") == [wide, main, crop, bare, main]
    assert p.browser.evaluate("document.getElementById('camera-zoom').hidden")


def test_without_the_default_cameras_equivalent_the_viewfinder_offers_no_lens(phone):
    """Where the still of the camera a side opens by default, the
    ultrawide, records no 35 mm equivalent, no chip shows, though the main
    lens's does, and the lens row shows the camera's zoom as it does on a
    phone of one lens. Rejects factors guessed for a camera whose still
    records no equivalent."""
    listed = inputs_of(PHONE)
    for each in listed:
        if each["label"] == "camera 2, facing back":
            del each["eq"]
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(
        p, f"{FINDING}.hidden && !document.getElementById('camera-zoom').hidden"
    )
    assert p.browser.evaluate("document.getElementById('camera-chips').hidden")
    assert chips(p) == []
    assert (
        p.browser.evaluate("document.getElementById('camera-zoom').textContent")
        == "1.0x"
    )


def test_a_three_lens_phone_offers_three_chips(phone):
    """The same phone listing its telephoto, 52 mm equivalent, under other
    device IDs and in another order, offers 0.5x, 1x and 2x, in order of
    factor. Rejects lenses or factors keyed to device IDs, labels or the
    order the browser lists them in."""
    listed = inputs_of(TELEPHOTO, seed="another phone")[::-1]
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(3))
    assert chips(p) == [["0.5x", "false"], ["1x", "true"], ["2x", "false"]]


def test_pinching_below_1x_opens_the_ultrawide_and_back_out_the_main(phone):
    """Pinching the main lens's picture in to 0.6x opens the ultrawide at
    zoom 1.2, its chip showing 0.6x; spreading on it to 1.5x opens the
    main lens again at zoom 1.5. The frame keeps its place across both.
    Rejects a pinch that stops at the main lens's 1x, a lens opened at its
    own factor instead of the one asked, and a way back that stays on the
    ultrawide's digital zoom."""
    listed = inputs_of(PHONE)
    main, wide = ids(listed, "camera 0, facing back", "camera 2, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(2))
    frame = p.browser.evaluate(
        f"(() => {{ const r = {FRAME}.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()"
    )
    x, y = middle(p, FRAME)

    gesture(p, x, y, [200 - 8 * n for n in range(11)])
    lift(p)
    p.browser.wait_for(
        f"{SHOWING} === {wide!r} && window.__zooms.at(-1) === 1.2",
        what="the ultrawide at zoom 1.2",
    )
    assert chips(p) == [["0.6x", "true"], ["1x", "false"]]

    gesture(p, x, y, [100 + 15 * n for n in range(11)])
    lift(p)
    p.browser.wait_for(
        f"{SHOWING} === {main!r} && window.__zooms.at(-1) === 1.5",
        what="the main lens at zoom 1.5",
    )
    assert chips(p) == [["0.5x", "false"], ["1.5x", "true"]]
    assert (
        p.browser.evaluate(
            f"(() => {{ const r = {FRAME}.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()"
        )
        == frame
    )


def test_a_pinch_held_at_a_crossing_switches_once(phone):
    """A pinch on the main lens that rests at 0.97x stays on it; taken on
    to 0.88x it opens the ultrawide, and a hand trembling there between
    0.86x and 0.94x stays on it; spread to 1.03x it opens the main lens,
    and trembling between 0.97x and 1.03x stays there. Two lenses opened in
    all, the gesture continuing across both. Rejects a crossing without
    hysteresis, which flaps between lenses under a hand's tremor."""
    listed = inputs_of(PHONE)
    main, wide = ids(listed, "camera 0, facing back", "camera 2, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(2))
    before = p.browser.evaluate("window.__opened.length")
    x, y = middle(p, FRAME)

    tremble = [0.94, 0.86, 0.92, 0.87, 0.93, 0.86, 0.94]
    shake = [1.03, 0.97, 1.02, 0.98, 1.03, 0.97, 1.01]
    gesture(p, x, y, [200 * f for f in (1, 0.99, 0.98, 0.97, 0.97, 0.98, 0.97)])
    time.sleep(0.3)
    assert p.browser.evaluate("window.__opened.length") == before
    gesture(p, x, y, [200 * f for f in (0.94, 0.9, 0.88)], pause=0.05)
    p.browser.wait_for(f"{SHOWING} === {wide!r}", what="the ultrawide")
    for f in tremble:
        gesture(p, x, y, [200 * f], pause=0.08)
    assert p.browser.evaluate(SHOWING) == wide
    gesture(p, x, y, [200 * f for f in (0.95, 1, 1.03)], pause=0.05)
    p.browser.wait_for(f"{SHOWING} === {main!r}", what="the main lens")
    for f in shake:
        gesture(p, x, y, [200 * f], pause=0.08)
    lift(p)
    time.sleep(0.4)
    assert p.browser.evaluate(SHOWING) == main
    assert p.browser.evaluate("window.__opened").count(wide) == 2  # found, then shown
    assert p.browser.evaluate("window.__opened.length") == before + 2
    assert chips(p) == [["0.5x", "false"], ["1x", "true"]]


def test_a_tap_on_a_chip_opens_that_lens_and_it_takes_the_photo(phone):
    """Tapping 0.5x opens the ultrawide at its own factor, its chip checked,
    and Take photo then takes the photo with it, which joins the composer;
    tapping 2x opens the telephoto. Held sideways, the chips' words turn a
    quarter, and neither they nor the dock's controls move as lenses
    switch. Rejects a chip that changes the label alone, a photo taken by
    the lens shown before, and chips that shift as their words change."""
    listed = inputs_of(TELEPHOTO)
    wide, tele = ids(listed, "camera 2, facing back", "camera 4, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    sensor(p)
    open_viewfinder(p, ready(3))
    hold(p, 9.8, 0.2)
    p.browser.wait_for(
        "[...document.querySelectorAll('#camera-chips span')]"
        ".every((e) => getComputedStyle(e).rotate === '90deg')",
        what="the chips' words turned a quarter",
    )
    places = (
        f"[...{CHIPS}, ...['camera-switch', 'camera-done', 'shutter', 'camera-shape']"
        ".map((id) => document.getElementById(id))].map((e) => {"
        " const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; })"
    )
    before = p.browser.evaluate(places)
    p.browser.evaluate(f"{CHIPS}[0].click()")
    p.browser.wait_for(f"{SHOWING} === {wide!r}", what="the ultrawide")
    assert chips(p) == [["0.5x", "true"], ["1x", "false"], ["2x", "false"]]
    assert p.browser.evaluate(places) == before
    p.click("#shutter")
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    assert p.browser.evaluate("window.__shotBy.at(-1)") == wide
    assert p.browser.evaluate("window.__shots.at(-1).fillLightMode") == "auto"

    p.browser.evaluate(f"{CHIPS}[2].click()")
    p.browser.wait_for(f"{SHOWING} === {tele!r}", what="the telephoto")
    assert chips(p) == [["0.5x", "false"], ["1x", "false"], ["2x", "true"]]


def test_lenses_are_found_once_and_remembered(phone):
    """While the back's lenses are found, the lens row says so and Take
    photo waits, taking its photo with the main lens once the picture
    opens. Opened again, and after a reload, the viewfinder finds nothing
    anew; once the browser lists a telephoto as well, it finds that input
    alone and offers its chip. Rejects lenses found at every opening,
    found again for inputs already known, and a photo lost or taken by
    another lens while they are found."""
    listed = inputs_of(PHONE)
    main, wide = ids(listed, "camera 0, facing back", "camera 2, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed, still_ms=400))
    touch(p)
    p.open()
    p.press("Take a photo")
    p.browser.wait_for(f"!{FINDING}.hidden", what="the words while finding")
    assert (
        p.browser.evaluate(f"{FINDING}.textContent")
        == "Finding the back camera's lenses"
    )
    p.click("#shutter")
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo", timeout=30)
    assert p.browser.evaluate(ready(2))
    assert p.browser.evaluate("window.__shotBy.at(-1)") == main
    assert probes(p) == [wide, main]

    for again in ("reopened", "reloaded"):
        p.click("#camera-done")
        p.browser.wait_for("document.getElementById('camera').hidden")
        if again == "reloaded":
            p.browser.reload()
        open_viewfinder(p, ready(2))
        assert probes(p) == ([wide, main] if again == "reopened" else []), again

    p.click("#camera-done")
    p.browser.wait_for("document.getElementById('camera').hidden")
    more = inputs_of(TELEPHOTO)
    p.browser.evaluate(f"window.__list({json.dumps(more)})")
    open_viewfinder(p, ready(3))
    [tele] = ids(more, "camera 4, facing back")
    assert probes(p) == [tele]


def test_a_side_with_one_lens_shows_no_chips_and_switch_still_works(phone):
    """Switch cameras from the back's two lenses opens the front, whose two
    inputs are one 3.25 mm lens, listed whole and cropped: no chip shows,
    and the lens row holds the camera's zoom. Switching back opens the
    back's 1x lens with its chips. Rejects a chip for a crop, a chip alone
    for a side of one lens, and a Switch that keeps the lens chosen on the
    other side."""
    listed = inputs_of(PHONE)
    main, wide, front, cropped = ids(
        listed,
        "camera 0, facing back",
        "camera 2, facing back",
        "camera 1, facing front",
        "camera 3, facing front",
    )
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(
        p, ready(2) + " && !document.getElementById('camera-switch').hidden"
    )
    p.browser.evaluate(f"{CHIPS}[0].click()")
    p.browser.wait_for(f"{SHOWING} === {wide!r}", what="the ultrawide")
    p.click("#camera-switch")
    p.browser.wait_for(
        f"{SHOWING} === {front!r} && {FINDING}.hidden", what="the front camera"
    )
    assert p.browser.evaluate("document.getElementById('camera-chips').hidden")
    assert not p.browser.evaluate("document.getElementById('camera-zoom').hidden")
    assert sorted(probes(p)[2:]) == sorted([front, cropped])
    p.click("#camera-switch")
    p.browser.wait_for(f"{SHOWING} === {main!r} && {ready(2)}", what="the back camera")
    assert chips(p) == [["0.5x", "false"], ["1x", "true"]]


def test_the_main_lens_is_1x_though_the_ultrawide_opens_by_default(phone):
    """With the ultrawide listed first and opened for the back by default,
    the lens row offers 0.5x and 1x, the main lens's chip checked, and the
    picture is the main lens's, opened by device ID once the lenses are
    found from the default. Rejects 1x taken as whichever camera the
    browser opens by default, which names the ultrawide 1x and the main
    lens 2x."""
    listed = inputs_of(PHONE)
    main, wide = ids(listed, "camera 0, facing back", "camera 2, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(2))
    assert chips(p) == [["0.5x", "false"], ["1x", "true"]]
    assert p.browser.evaluate(SHOWING) == main
    assert p.browser.evaluate("window.__opened") == [wide, main, main]


def test_a_later_opening_goes_straight_to_the_main_lens(phone):
    """Once the back's lenses are known, opening the viewfinder again,
    after a reload, and switching back from the front each open the main
    lens by device ID and no other camera. Rejects a viewfinder that opens
    the browser's default first and then switches, holding a camera the
    picture never shows."""
    listed = inputs_of(PHONE)
    main, front = ids(listed, "camera 0, facing back", "camera 1, facing front")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(2))
    for again in ("reopened", "reloaded"):
        p.click("#camera-done")
        p.browser.wait_for("document.getElementById('camera').hidden")
        if again == "reloaded":
            p.browser.reload()
        before = p.browser.evaluate("window.__opened.length")
        open_viewfinder(p, ready(2))
        assert p.browser.evaluate(f"window.__opened.slice({before})") == [main], again
        assert chips(p) == [["0.5x", "false"], ["1x", "true"]], again
    p.browser.wait_for("!document.getElementById('camera-switch').hidden")
    p.click("#camera-switch")
    p.browser.wait_for(
        f"{SHOWING} === {front!r} && {FINDING}.hidden", what="the front camera"
    )
    before = p.browser.evaluate("window.__opened.length")
    p.click("#camera-switch")
    p.browser.wait_for(f"{SHOWING} === {main!r} && {ready(2)}", what="the back camera")
    assert p.browser.evaluate(f"window.__opened.slice({before})") == [main]


def test_a_phone_opening_its_telephoto_by_default_gets_1x_on_the_main(phone):
    """A three-lens phone whose back opens its telephoto, 52 mm equivalent,
    by default offers 0.5x, 1x and 2x, the main lens checked and showing.
    Rejects 1x taken from the default camera, which would offer 0.3x, 0.5x
    and 1x with the telephoto as 1x."""
    listed = inputs_of(TELEPHOTO)
    for each in listed:
        if each["facing"] == "environment":
            each["default"] = each["label"] == "camera 4, facing back"
    [main] = ids(listed, "camera 0, facing back")
    p = phone()
    p.inject(camera(zoom=ZOOM, inputs=listed))
    touch(p)
    p.open()
    open_viewfinder(p, ready(3))
    assert chips(p) == [["0.5x", "false"], ["1x", "true"], ["2x", "false"]]
    assert p.browser.evaluate(SHOWING) == main
