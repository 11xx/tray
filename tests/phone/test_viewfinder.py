"""The camera's viewfinder: the page that never zooms, the camera's own
zoom under a pinch, the viewfinder following how the phone is held, the
photo's shapes the camera makes, and the dock's places, in a headless
browser against the real service. The browser's fake camera has no zoom
and stills of one size, so most of these run on the stand-in camera of
stand_in.py; the motion sensor is the DevTools protocol's."""

from test_composer import LIVE_VIDEO, STREAMS, removes
from test_frames import emulate

ZOOM = {"min": 1, "max": 8, "step": 0.1}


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
