"""The camera's viewfinder: the page that never zooms, the camera's own
zoom under a pinch, the viewfinder following how the phone is held, the
photo's shapes the camera makes, and the dock's places, in a headless
browser against the real service. The browser's fake camera has no zoom
and stills of one size, so most of these run on the stand-in camera of
stand_in.py; the motion sensor is the DevTools protocol's."""

import json
import time

from stand_in import camera
from test_composer import LIVE_VIDEO, STREAMS, removes
from test_frames import emulate

ZOOM = {"min": 1, "max": 8, "step": 0.1}
FRAME = "document.getElementById('camera-frame')"


def touch(p):
    emulate(p)
    p.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )


def rect(p, expression):
    return p.browser.evaluate(
        f"(() => {{ const r = ({expression}).getBoundingClientRect();"
        " return {x: r.x, y: r.y, w: r.width, h: r.height}; })()"
    )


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
