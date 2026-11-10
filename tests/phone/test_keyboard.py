"""Taps with the software keyboard up for the note field: the dock rides
on the keyboard, whole, and each tap acts on the control under the finger,
in the dock or in the list above it, in a headless browser emulating a
phone whose keyboard shrinks the viewport."""

import time

import pytest
from conftest import control
from test_composer import LINK, PRESSED, type_note
from test_frames import (
    DENSITY,
    HEIGHT,
    KEYBOARD_HEIGHT,
    SCROLLER,
    dock_shown,
    emulate,
    frames,
    open_phone,
)

KEYBOARD = "document.body.dataset.keyboard"
DOCK = "document.getElementById('dock').getBoundingClientRect()"
ITEMS = 3
# A phone's viewport above its keyboard, roomy enough to leave some of the
# list above the dock.
ROOMY = 560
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


# Each control as [its name, whether it lies in the list, which the test
# scrolls into the room above the dock, and an expression true once its
# tap has acted].
CONTROLS = {
    "send": ("Send", False, None),
    "link": (LINK, False, f"{PRESSED} === 'false'"),
    "photo": ("Add photos", False, "window.__picked > 0"),
    "camera": ("Take a photo", False, "!document.getElementById('camera').hidden"),
    "destination": (
        "arc",
        False,
        f"{control('arc')}.getAttribute('aria-pressed') === 'true'",
    ),
    "record": (INTO, False, "document.body.dataset.recording === 'true'"),
    "handled": (
        "Show handled notes",
        True,
        f"{control('Show handled notes')}.getAttribute('aria-pressed') === 'true'",
    ),
    "row": (
        "note 0: short",
        True,
        f"{control('note 0: short')}.getAttribute('aria-expanded') === 'true'",
    ),
    "setting": (
        "Original",
        True,
        f"{control('Original')}.getAttribute('aria-checked') === 'true'",
    ),
}


@pytest.mark.parametrize("which", list(CONTROLS))
def test_a_tap_with_the_keyboard_up_acts_on_the_control_under_it(phone, which):
    """With text typed, the note field focused and the keyboard up, a finger
    put down and lifted on a control acts on that control, in the dock that
    rides on the keyboard or in the list above it: Send queues exactly one
    note and empties the field, Link, on since the note holds text, turns
    off, Photo opens the picker,
    Camera opens the viewfinder, a destination is picked, Record starts,
    Handled turns on, a recent row opens, Photos' Original is chosen.
    Rejects a dock left under the keyboard, and a tap that the field or the
    focus leaving it takes."""
    name, listed, acted = CONTROLS[which]
    p = open_phone(phone, items=ITEMS, destinations=["arc", "karst"])
    p.browser.evaluate(
        "document.getElementById('photo-input').addEventListener('click', (event) => {"
        " window.__picked = (window.__picked ?? 0) + 1; event.preventDefault(); })"
    )
    keyboard_up(p, height=ROOMY)
    dock_top = p.browser.evaluate(f"{DOCK}.top")
    if listed:
        p.browser.evaluate(
            f"(() => {{ const box = {control(name)}.getBoundingClientRect();"
            f" {SCROLLER}.scrollTop += box.top + box.height / 2 - {dock_top / 2}; }})()"
        )
        frames(p, 4)
    x, y = middle(p, name)
    assert (y < dock_top) == listed and 0 < y < ROOMY, (y, dock_top)
    tap(p, x, y)
    if which == "send":
        p.wait_items(ITEMS + 1)
        time.sleep(0.5)
        sent = [item for item in p.items() if item.body.strip() == TYPED]
        assert len(p.items()) == ITEMS + 1 and len(sent) == 1
        assert p.browser.evaluate("document.getElementById('text').value") == ""
    else:
        p.browser.wait_for(acted, what=f"{name} acted on")
    if which == "record":
        p.press("Stop recording into the note")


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
