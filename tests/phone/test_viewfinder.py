"""The camera's viewfinder: the page that never zooms, the camera's own
zoom under a pinch, the viewfinder following how the phone is held, the
photo's shapes the camera makes, and the dock's places, in a headless
browser against the real service. The browser's fake camera has no zoom
and stills of one size, so most of these run on the stand-in camera of
stand_in.py; the motion sensor is the DevTools protocol's."""

import json
import time

from conftest import control
from stand_in import camera
from test_composer import LIVE_VIDEO, STREAMS, ax_controls, removes
from test_frames import emulate

ZOOM = {"min": 1, "max": 8, "step": 0.1}
FRAME = "document.getElementById('camera-frame')"
LABEL = "document.getElementById('camera-zoom')"


def touch(p):
    emulate(p)
    p.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )


def fingers(p, x, y, start, end, lift=True, steps=10):
    """Two fingers at X, Y, START pixels apart, moved to END apart, and
    lifted with LIFT."""

    def points(gap):
        return [
            {"x": x - gap / 2, "y": y, "id": 0},
            {"x": x + gap / 2, "y": y, "id": 1},
        ]

    send = p.browser.call
    send(
        "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": points(start)}
    )
    for step in range(1, steps + 1):
        gap = start + (end - start) * step / steps
        send(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": points(gap)},
        )
        time.sleep(0.02)
    if lift:
        send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def rect(p, expression):
    return p.browser.evaluate(
        f"(() => {{ const r = ({expression}).getBoundingClientRect();"
        " return {x: r.x, y: r.y, w: r.width, h: r.height}; })()"
    )


def middle(p, expression):
    box = rect(p, expression)
    return box["x"] + box["w"] / 2, box["y"] + box["h"] / 2


def open_viewfinder(p, ready="true"):
    p.press("Take a photo")
    p.browser.wait_for(
        f"document.getElementById('viewfinder').readyState >= 2 && ({ready})",
        what="the picture",
    )


def hold(p, x, y):
    """The motion sensor's reading of gravity across the screen."""
    p.browser.call(
        "Emulation.setSensorOverrideReadings",
        {"type": "accelerometer", "reading": {"xyz": {"x": x, "y": y, "z": 0.4}}},
    )


def sensor(p):
    """Turns the emulated motion sensor on, held upright. A sensor the
    browser gains after the page listens sends it nothing, so this comes
    before the viewfinder opens."""
    p.browser.call(
        "Emulation.setSensorOverrideEnabled",
        {"enabled": True, "type": "accelerometer", "metadata": {"available": True}},
    )
    hold(p, 0.1, 9.8)


def stored_photo(p, item):
    """The stored photo of ITEM: its (width, height) and the colours at its
    middle a tenth from its top and from its foot."""
    [part] = item.parts
    return p.browser.evaluate(
        f"""(async () => {{
              const blob = await (await fetch('/blobs/{part.hex}')).blob();
              const bitmap = await createImageBitmap(blob, {{imageOrientation: 'none'}});
              const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
              const context = canvas.getContext('2d');
              context.drawImage(bitmap, 0, 0);
              const at = (y) => [...context.getImageData(bitmap.width / 2, y, 1, 1).data.slice(0, 3)];
              return [[bitmap.width, bitmap.height], at(bitmap.height * 0.1), at(bitmap.height * 0.9)];
            }})()"""
    )


def test_the_page_does_not_zoom_on_pinch_or_double_tap(phone):
    """Two fingers spread on the pile, and two quick taps, leave the page at
    its scale of 1. Rejects a page the browser zooms like a web page, which
    a phone app must not be."""
    p = phone()
    touch(p)
    p.open()
    p.browser.wait_for(f"!!{control('Take a photo')}")
    fingers(p, 206, 300, 40, 200)
    time.sleep(0.4)
    pinched = p.browser.evaluate("visualViewport.scale")
    for _ in range(2):
        tap = [{"x": 206, "y": 300, "id": 0}]
        p.browser.call(
            "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": tap}
        )
        p.browser.call(
            "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
        )
        time.sleep(0.08)
    time.sleep(0.6)
    assert (pinched, p.browser.evaluate("visualViewport.scale")) == (1, 1)


def test_pinch_in_the_viewfinder_zooms_the_camera(phone):
    """Spreading two fingers on the field asks the track for `zoom` values
    within its range and on its step, the factor shows filled while the
    fingers are down and quiet after, the picture is never scaled, and the
    photo is taken after the camera holds the zoom. Rejects a scaled
    preview, a zoom outside the camera's range, and a photo taken before
    the zoom it was framed at."""
    p = phone()
    p.inject(camera(zoom=ZOOM))
    touch(p)
    p.open()
    open_viewfinder(p, f"!{LABEL}.hidden")
    assert p.browser.evaluate(f"{LABEL}.textContent") == "1.0x"
    frame = rect(p, FRAME)
    x, y = middle(p, FRAME)

    fingers(p, x, y, 40, 100, lift=False)
    label = p.browser.evaluate(
        f"[{LABEL}.textContent, {LABEL}.hasAttribute('data-live')]"
    )
    assert label == ["2.5x", True]
    zooms = p.browser.evaluate("window.__zooms")
    assert zooms and zooms[-1] == 2.5
    for value in zooms:
        assert 1 <= value <= 8
        assert abs(round((value - 1) / 0.1) * 0.1 + 1 - value) < 1e-9, value
    video = p.browser.evaluate(
        "(() => { const s = getComputedStyle(document.getElementById('viewfinder'));"
        " return [s.transform, s.scale, s.zoom]; })()"
    )
    assert video == ["none", "none", "1"]
    assert rect(p, "document.getElementById('viewfinder')") == frame
    p.browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    p.browser.wait_for(
        f"!{LABEL}.hasAttribute('data-live')", what="the factor to settle", timeout=5
    )
    assert p.browser.evaluate(f"{LABEL}.textContent") == "2.5x"

    # Past the camera's range, the zoom stops at its end.
    fingers(p, x, y, 40, 400)
    assert p.browser.evaluate("window.__zooms.at(-1)") == 8
    assert p.browser.evaluate(f"{LABEL}.textContent") == "8.0x"

    p.browser.evaluate(
        "window.__zoomed = window.__zooms.length;"
        "document.getElementById('shutter').click()"
    )
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    assert p.browser.evaluate("window.__shots.length") == 1
    assert p.browser.evaluate("window.__zooms.length === window.__zoomed")


def test_a_camera_without_zoom_shows_no_factor(phone):
    """With the fake camera, which has no zoom, the lens row shows no
    factor, and a pinch on the field asks the track for nothing and
    leaves the picture as it was. Rejects a factor for a zoom the camera
    does not have, and a zoom made by scaling the picture."""
    p = phone()
    p.inject(
        "window.__asked = []; const apply = MediaStreamTrack.prototype.applyConstraints;"
        "MediaStreamTrack.prototype.applyConstraints = function (c) {"
        " window.__asked.push(JSON.stringify(c)); return apply.call(this, c); };"
    )
    touch(p)
    p.open()
    open_viewfinder(p)
    time.sleep(0.3)
    assert p.browser.evaluate(f"{LABEL}.hidden")
    assert p.browser.evaluate(f"{LABEL}.checkVisibility()") is False
    frame = rect(p, FRAME)
    x, y = middle(p, FRAME)
    fingers(p, x, y, 40, 200)
    time.sleep(0.3)
    assert p.browser.evaluate("window.__asked") == []
    assert p.browser.evaluate(f"{LABEL}.hidden")
    assert rect(p, "document.getElementById('viewfinder')") == frame
    assert p.browser.evaluate("visualViewport.scale") == 1


def test_a_photo_taken_held_sideways_is_stored_upright(phone):
    """With the phone held on its side, right edge up, the viewfinder's
    glyphs turn a quarter clockwise, and the photo the camera takes upright
    in the screen's portrait, whose right half is the sky, is stored turned
    a quarter back: landscape, the red right half on top, under Smaller and
    under Original; Take photo, showing its ring alone, keeps its name.
    Rejects a photo stored as the sensor saw it, one turned the wrong way,
    and a shutter a screen reader cannot name on its side."""
    p = phone()
    p.inject(camera(portrait=True))
    touch(p)
    p.open()
    sensor(p)
    seen = set()
    for size in ("Smaller", "Original"):
        if size == "Original":
            p.press("Original")
            p.browser.wait_for(
                f"{control('Original')}.getAttribute('aria-checked') === 'true'"
            )
        open_viewfinder(p)
        hold(p, 0.1, 9.8)
        hold(p, 9.8, 0.2)
        p.browser.wait_for(
            "document.getElementById('camera').hasAttribute('data-sideways')",
            what="the viewfinder held sideways",
        )
        p.browser.wait_for(
            "getComputedStyle(document.querySelector('#camera-done .turns')).rotate"
            " === '90deg'",
            what="Done's word turned a quarter",
        )
        # Its words hidden on its side, Take photo keeps its name.
        assert ax_controls(p).get("Take photo", ("",))[0] == "button"
        p.click("#shutter")
        p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
        p.click("#camera-done")
        p.browser.wait_for("document.getElementById('camera').hidden")
        p.press("Send")
        [item] = [i for i in p.wait_items(len(seen) + 1) if i.id not in seen]
        seen.add(item.id)
        size_seen, top, bottom = stored_photo(p, item)
        assert size_seen == [400, 300], size
        assert top[0] > 200 and top[2] < 60, (size, top)
        assert bottom[2] > 200 and bottom[0] < 60, (size, bottom)
        assert (item.parts[0].width, item.parts[0].height) == (400, 300)


def test_a_shape_the_camera_does_not_make_is_not_offered(phone):
    """A camera whose size ranges reach 16:9 but whose stills asked for at
    16:9 come back 4:3 offers 4:3 and 1:1 alone. 1:1 chosen shapes the
    frame and the photo, and is chosen again on opening the viewfinder
    anew. The stills that find the shapes take no fill light, and the
    photo takes the camera's own again. Rejects shapes read from the size
    ranges alone, which the app would have to crop to, a choice forgotten,
    and a flash left off, or fired, by finding the shapes."""
    p = phone()
    p.inject(camera(shapes=("4:3", "1:1")))
    touch(p)
    p.open()
    open_viewfinder(p, "!document.getElementById('camera-shape').hidden")
    assert (
        p.browser.evaluate("document.getElementById('camera-shape').textContent")
        == "4:3"
    )
    p.click("#camera-shape")
    p.browser.wait_for(
        "document.querySelectorAll('#camera-shapes [role=radio]').length > 0",
        what="the shapes",
        timeout=30,
    )
    offered = p.browser.evaluate(
        "[...document.querySelectorAll('#camera-shapes [role=radio]')].map((e) => e.textContent)"
    )
    assert offered == ["4:3", "1:1"]
    asked = p.browser.evaluate("window.__shots")
    assert any(
        abs(
            max(s["imageWidth"], s["imageHeight"])
            / min(s["imageWidth"], s["imageHeight"])
            - 16 / 9
        )
        < 0.02
        for s in asked
    ), asked

    p.browser.evaluate(
        "[...document.querySelectorAll('#camera-shapes [role=radio]')]"
        ".find((e) => e.textContent === '1:1').click()"
    )
    frame = rect(p, FRAME)
    assert abs(frame["w"] / frame["h"] - 1) < 0.01
    p.click("#shutter")
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    shots = p.browser.evaluate("window.__shots")
    assert {s.get("fillLightMode") for s in shots[:-1]} == {"off"}
    assert shots[-1] == {
        "imageWidth": 3024,
        "imageHeight": 3024,
        "fillLightMode": "auto",
    }
    p.click("#camera-done")
    p.browser.wait_for("document.getElementById('camera').hidden")
    p.press("Send")
    [item] = p.wait_items(1)
    assert (item.parts[0].width, item.parts[0].height) == (300, 300)

    open_viewfinder(p, "document.getElementById('camera-shape').textContent === '1:1'")
    frame = rect(p, FRAME)
    assert abs(frame["w"] / frame["h"] - 1) < 0.01


def test_the_frame_keeps_its_shape_and_the_dock_its_places(phone):
    """Across 4:3, 16:9 and 1:1, the frame takes each shape whole and rests
    on the dock's top edge, and every control of the dock stays where it
    was. Rejects a frame cropped or stretched to the field, and controls
    that move with the frame."""
    p = phone()
    p.inject(camera(zoom=ZOOM, shapes=("4:3", "16:9", "1:1"), front=True))
    touch(p)
    p.open()
    open_viewfinder(
        p,
        "!document.getElementById('camera-shape').hidden"
        " && !document.getElementById('camera-switch').hidden",
    )
    controls = [
        "camera-switch",
        "camera-zoom",
        "camera-done",
        "shutter",
        "camera-shape",
    ]
    places = {}
    for name, ratio in (("16:9", 16 / 9), ("1:1", 1), ("4:3", 4 / 3)):
        p.click("#camera-shape")
        p.browser.wait_for(
            "document.querySelectorAll('#camera-shapes [role=radio]').length === 3",
            what="the shapes",
            timeout=30,
        )
        p.browser.evaluate(
            "[...document.querySelectorAll('#camera-shapes [role=radio]')]"
            f".find((e) => e.textContent === {json.dumps(name)}).click()"
        )
        time.sleep(0.1)
        frame = rect(p, FRAME)
        field = rect(p, "document.getElementById('camera-field')")
        dock = rect(p, "document.getElementById('camera-dock')")
        # The fake camera's picture is landscape, so its shapes are too.
        assert abs(frame["w"] / frame["h"] - ratio) < 0.01, name
        assert frame["y"] + frame["h"] == dock["y"], name
        assert frame["y"] >= field["y"] and frame["w"] <= field["w"], name
        assert abs(frame["x"] + frame["w"] / 2 - field["w"] / 2) < 0.5, name
        seen = {c: rect(p, f"document.getElementById('{c}')") for c in controls}
        for control_name, box in seen.items():
            places.setdefault(control_name, box)
            assert box == places[control_name], (name, control_name)
    shutter = places["shutter"]
    assert (shutter["h"], shutter["y"] + shutter["h"]) == (72, 915 - 16)


def test_done_and_switch_cameras_still_work(phone):
    """Switch cameras starts the front camera in place of the back one,
    holding one camera at a time; the shutter counts the photo taken, which
    joins the composer, and Done closes the viewfinder and lets the camera
    go. Rejects a Switch that leaves the back camera running, and a Done
    that keeps the camera."""
    p = phone()
    p.inject(STREAMS)
    p.inject(
        "window.__facing = []; const ask = navigator.mediaDevices.getUserMedia;"
        "navigator.mediaDevices.getUserMedia = function (c) {"
        " window.__facing.push(c.video.facingMode.ideal); return ask.call(this, c); };"
    )
    touch(p)
    p.open()
    open_viewfinder(p, "!document.getElementById('camera-switch').hidden")
    p.click("#camera-switch")
    p.browser.wait_for(
        f"window.__facing.length === 2 && {LIVE_VIDEO} === 1"
        " && document.getElementById('viewfinder').readyState >= 2",
        what="the front camera",
    )
    assert p.browser.evaluate("window.__facing") == ["environment", "user"]
    p.click("#shutter")
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    assert p.browser.evaluate(
        "document.getElementById('camera-count').textContent"
    ) == ("1 taken")
    assert (
        p.browser.evaluate("document.querySelectorAll('#camera-taken canvas').length")
        == 1
    )
    p.click("#camera-done")
    p.browser.wait_for("document.getElementById('camera').hidden")
    assert p.browser.evaluate(LIVE_VIDEO) == 0
