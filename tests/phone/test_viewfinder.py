"""The page that never zooms, in a headless browser against the real
service."""

import time

from conftest import control
from test_frames import emulate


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
