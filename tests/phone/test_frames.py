"""The phone app's frame paths, driven in a headless browser emulating a
phone: what a scroll, a fling, rest and a recording cost the main thread,
what the tiles hold, and the dock and the note field under the keyboard.

The module's exports and imports and the canvas drawing calls are counted by
wrappers the test injects before the page loads, never by the page."""

import itertools
import time

from conftest import listed

WIDTH, HEIGHT, DENSITY = 412, 915, 3.5

SCROLLER = "document.getElementById('scroller')"


def frames(phone, count=2):
    """Waits for COUNT display frames."""
    phone.browser.evaluate(
        "new Promise((done) => { let n = COUNT; const next = () => --n > 0 ?"
        " requestAnimationFrame(next) : done(); requestAnimationFrame(next); })".replace(
            "COUNT", str(count)
        )
    )


def emulate(phone, height=HEIGHT):
    phone.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": WIDTH,
            "height": height,
            "deviceScaleFactor": DENSITY,
            "mobile": True,
        },
    )


def fling(phone, distance, step=60):
    """A finger dragged DISTANCE pixels up the screen (negative: down),
    starting above the dock, STEP pixels a display frame, and lifted while
    moving, so the scroller flings on; waits until it holds still."""
    browser = phone.browser
    y = 500 if distance > 0 else 150
    sign = -1 if distance > 0 else 1
    touch = "Input.dispatchTouchEvent"
    browser.call(
        touch, {"type": "touchStart", "touchPoints": [{"x": WIDTH / 2, "y": y}]}
    )
    for _ in range(abs(distance) // step):
        y += sign * step
        browser.call(
            touch, {"type": "touchMove", "touchPoints": [{"x": WIDTH / 2, "y": y}]}
        )
        time.sleep(1 / 60)
    browser.call(touch, {"type": "touchEnd", "touchPoints": []})
    last, still = None, 0
    while still < 4:
        time.sleep(0.05)
        offset = browser.evaluate(f"{SCROLLER}.scrollTop")
        still = still + 1 if offset == last else 0
        last = offset
    return last


def test_show_older_items_adds_a_few_rows_a_frame(phone):
    """Show older items lengthens the list it fetched over several display
    frames, no frame adding more than four rows, until the whole page is
    in it. Rejects a frame that lays out and measures a whole page of new
    rows at once."""
    p = phone()
    for n in range(40):
        p.note(f"older note {n}")
    p.open()
    rows = listed()
    p.browser.wait_for(f"{rows} === 20", what="the first page")
    p.browser.evaluate(
        f"""(() => {{
             const seen = window.__rows = [];
             const tick = () => {{ seen.push({rows}); if (seen.at(-1) < 40)
               requestAnimationFrame(tick); }};
             requestAnimationFrame(tick);
           }})()"""
    )
    p.press("Show older items")
    p.browser.wait_for(f"{rows} === 40", what="the older page")
    p.browser.wait_for("window.__rows.at(-1) === 40")
    seen = p.browser.evaluate("window.__rows")
    steps = [b - a for a, b in itertools.pairwise(seen) if b != a]
    assert sum(steps) == 20
    assert max(steps) <= 4, steps
