"""Taps with the software keyboard up for the note field: the dock rides
on the keyboard, whole, and each tap acts on the control under the finger,
in the dock or in the list above it, in a headless browser emulating a
phone whose keyboard shrinks the viewport."""

import pytest
from conftest import control
from test_composer import type_note
from test_frames import (
    DENSITY,
    HEIGHT,
    KEYBOARD_HEIGHT,
    dock_shown,
    emulate,
    frames,
    open_phone,
)

KEYBOARD = "document.body.dataset.keyboard"
DOCK = "document.getElementById('dock').getBoundingClientRect()"
TYPED = "a note typed\nwith the keyboard up\nover three lines"
# Record's name once the composer holds text, which turns Link on.
INTO = "Start recording into the note"


def keyboard_up(p, text=TYPED, height=KEYBOARD_HEIGHT):
    """Types TEXT into the note field and brings the keyboard up for it,
    leaving a viewport HEIGHT tall."""
    type_note(p, text)
    p.browser.evaluate("document.getElementById('text').focus()")
    emulate(p, height)
    p.browser.wait_for(f"{KEYBOARD} === 'up'", what="the keyboard")
    frames(p, 4)


def middle(p, name):
    return p.browser.evaluate(
        f"(() => {{ const box = {control(name)}.getBoundingClientRect();"
        " return [box.x + box.width / 2, box.y + box.height / 2]; })()"
    )


def tap(p, x, y):
    """A finger put down at X, Y and lifted, as a phone's touch screen
    reports it."""
    for kind in ("touchStart", "touchEnd"):
        p.browser.call(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}],
            },
        )


def test_the_dock_rides_on_the_keyboard_until_the_viewport_grows_back(phone):
    """With the note field focused and the keyboard up, the whole dock, its
    canvas and its controls, Record included, shows with its foot on the
    keyboard, 8 px shorter, the foot's padding left without the system bar;
    focus leaving the field while the viewport is still short keeps it so;
    the viewport growing back sets it on the screen's foot again, at its
    height, within the device pixel the drawing moves down to land on whole
    pixels. Rejects a dock hidden while typing, one left under the keyboard,
    and one that changes under a tap that took the focus."""
    p = open_phone(phone)
    rest = p.browser.evaluate(f"{DOCK}.height")
    keyboard_up(p)
    shown, buttons = dock_shown(p, INTO)
    assert shown == [True, True] and {INTO, "Send", "arc"} <= buttons
    dock = p.browser.evaluate(
        f"(() => {{ const r = {DOCK}; return [r.bottom, r.height]; }})()"
    )
    assert dock == [
        pytest.approx(KEYBOARD_HEIGHT, abs=1 / DENSITY),
        rest + 2 * 24 - 8,
    ], dock
    p.browser.evaluate(f"{control('Send')}.focus()")
    frames(p, 4)
    assert p.browser.evaluate(f"{KEYBOARD} === 'up'")
    assert p.browser.evaluate(f"{DOCK}.height") == rest + 2 * 24 - 8
    emulate(p)
    p.browser.wait_for(f"{KEYBOARD} === undefined", what="no keyboard")
    frames(p, 4)
    dock = p.browser.evaluate(
        f"(() => {{ const r = {DOCK}; return [r.bottom, r.height]; }})()"
    )
    assert dock == [pytest.approx(HEIGHT, abs=1 / DENSITY), rest + 2 * 24], dock
