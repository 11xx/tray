"""Taps with the software keyboard up for the note field: each acts on the
control under the finger, and the dock comes back only once the keyboard
has gone, in a headless browser emulating a phone whose keyboard shrinks
the viewport."""

import time

import pytest
from conftest import control
from test_composer import LINK, PRESSED, type_note
from test_frames import (
    HEIGHT,
    KEYBOARD_HEIGHT,
    SCROLLER,
    dock_shown,
    emulate,
    frames,
    open_phone,
)

KEYBOARD = "document.body.dataset.keyboard"
# Where a control's middle sits while the keyboard is up, when the test
# places it: inside the band the dock covers once it shows.
LOW = 300
ITEMS = 3
# Six lines, which grow the note box to its most, so the tools along its
# foot lie in the band the dock covers when shown.
TYPED = (
    "a note typed\nwith the keyboard up\nover six lines\nso the box\ngrows\nto its most"
)


def keyboard_up(p, text=TYPED):
    """Types TEXT into the note field and brings the keyboard up for it."""
    type_note(p, text)
    p.browser.evaluate("document.getElementById('text').focus()")
    emulate(p, KEYBOARD_HEIGHT)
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


# Each control as [its name, whether the test scrolls it into the dock's
# band, and an expression true once its tap has acted].
CONTROLS = {
    "send": ("Send", False, None),
    "link": (LINK, False, f"{PRESSED} === 'true'"),
    "photo": ("Add photos", False, "window.__picked > 0"),
    "camera": ("Take a photo", False, "!document.getElementById('camera').hidden"),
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
    put down and lifted on a control in the band the dock covers when shown
    acts on that control: Send queues exactly one note, Link turns on, Photo
    opens the picker, Camera opens the viewfinder, Handled turns on, a
    recent row opens, Photos' Original is chosen.
    Rejects a dock shown as the field loses focus, at the pointer's down,
    whose mirror then lies under the finger and takes its up, so the click
    lands on the common ancestor and nothing acts."""
    name, place, acted = CONTROLS[which]
    p = open_phone(phone, items=ITEMS)
    dock_top = p.browser.evaluate(
        "document.getElementById('dock').getBoundingClientRect().top"
    )
    p.browser.evaluate(
        "document.getElementById('photo-input').addEventListener('click', (event) => {"
        " window.__picked = (window.__picked ?? 0) + 1; event.preventDefault(); })"
    )
    keyboard_up(p)
    if place:
        p.browser.evaluate(
            f"(() => {{ const box = {control(name)}.getBoundingClientRect();"
            f" {SCROLLER}.scrollTop += box.top + box.height / 2 - {LOW}; }})()"
        )
        frames(p, 4)
    x, y = middle(p, name)
    covered_from = KEYBOARD_HEIGHT - (HEIGHT - dock_top)
    assert covered_from < y < KEYBOARD_HEIGHT, (y, covered_from)
    tap(p, x, y)
    if which == "send":
        p.wait_items(ITEMS + 1)
        time.sleep(0.5)
        sent = [item for item in p.items() if item.body.strip() == TYPED]
        assert len(p.items()) == ITEMS + 1 and len(sent) == 1
        assert p.browser.evaluate("document.getElementById('text').value") == ""
    else:
        p.browser.wait_for(acted, what=f"{name} acted on")


def test_the_dock_comes_back_only_once_the_keyboard_has_gone(phone):
    """With the keyboard up, focus leaving the note field while the viewport
    is still short leaves the dock and its controls hidden; the viewport
    growing back shows them. Rejects a dock shown as the field loses focus,
    which flashes above the keyboard as it closes and lies under a tap that
    took the focus."""
    p = open_phone(phone)
    keyboard_up(p)
    p.browser.evaluate(f"{control('Send')}.focus()")
    frames(p, 4)
    assert p.browser.evaluate(f"{KEYBOARD} === 'up'")
    shown, buttons = dock_shown(p)
    assert shown == [False, False] and "Start recording" not in buttons
    emulate(p)
    p.browser.wait_for(f"{KEYBOARD} === undefined", what="no keyboard")
    frames(p)
    shown, buttons = dock_shown(p)
    assert shown == [True, True] and "Start recording" in buttons
