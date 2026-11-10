"""The note box: the note field and its tools in one box that grows with
its text, in a headless browser emulating a phone."""

import json

import pytest
from conftest import control
from test_composer import LINK, PRESSED, type_note
from test_frames import KEYBOARD_HEIGHT, RESET, SEEN, emulate, frames, open_phone
from test_keyboard import KEYBOARD, middle, tap

BOX = "document.querySelector('#tree [role=group][aria-label=Note]')"
FIELD = "document.getElementById('text')"
TOOLS = (LINK, "Add photos", "Take a photo")
LEAST, MOST = 168, 216  # the box's height while its text fits, and at its most
# An expression true once each tool's activation has acted.
ACTED = {
    LINK: f"{PRESSED} === 'true'",
    "Add photos": "window.__picked > 0",
    "Take a photo": "!document.getElementById('camera').hidden",
}
CATCH_PICKER = (
    "document.getElementById('photo-input').addEventListener('click', (event) => {"
    " window.__picked = (window.__picked ?? 0) + 1; event.preventDefault(); })"
)


def rect(p, expression):
    return p.browser.evaluate(
        f"(() => {{ const r = ({expression}).getBoundingClientRect();"
        " return {x: r.x, y: r.y, w: r.width, h: r.height}; })()"
    )


def lines(n):
    return "\n".join(f"line {i + 1}" for i in range(n))


def box_height(p):
    frames(p, 3)
    return rect(p, BOX)["h"]


def close_camera(p):
    if p.browser.evaluate("!document.getElementById('camera').hidden"):
        p.browser.evaluate("document.getElementById('camera-close').click()")
        p.browser.wait_for("document.getElementById('camera').hidden")


def test_the_tools_lie_along_the_box_foot_clear_of_the_field(phone):
    """Link, Photo and Camera lie inside the note box, in its bottom row,
    side by side from its start, and the note field lies inside the box
    above them, overlapping none: the point at each tool's middle is that
    tool's own element. Rejects tools in a row under the field, and a field
    that covers them."""
    p = open_phone(phone)
    box, field = rect(p, BOX), rect(p, FIELD)
    assert box["h"] == LEAST

    def inside(r):
        return (
            r["x"] >= box["x"]
            and r["y"] >= box["y"]
            and r["x"] + r["w"] <= box["x"] + box["w"]
            and r["y"] + r["h"] <= box["y"] + box["h"]
        )

    assert inside(field)
    tools = [rect(p, control(name)) for name in TOOLS]
    for tool in tools:
        assert inside(tool), (tool, box)
        assert tool["y"] + tool["h"] == box["y"] + box["h"] - 1  # on the frame
        assert tool["y"] >= field["y"] + field["h"], (tool, field)
        assert tool["h"] >= 48
    assert [t["x"] for t in tools] == sorted(t["x"] for t in tools)
    assert tools[0]["x"] == box["x"] + 5  # past the room for the open edge
    for name in TOOLS:
        hit = p.browser.evaluate(
            f"(() => {{ const [x, y] = {json.dumps(middle(p, name))};"
            f" return document.elementFromPoint(x, y) === {control(name)}; }})()"
        )
        assert hit, name


def test_a_pointer_on_each_tool_acts_and_leaves_the_field_alone(phone):
    """A real pointer pressed and released on Link, Photo and Camera acts
    at once, Link on, the picker opened, the viewfinder opened, and leaves
    the note field unfocused, with no caret put in the text. Rejects a
    field over the tools' row, which takes the press and raises the
    keyboard."""
    p = open_phone(phone)
    p.browser.evaluate(CATCH_PICKER)
    for name in TOOLS:
        assert p.browser.evaluate(f"document.activeElement !== {FIELD}")
        x, y = middle(p, name)
        for kind in ("mousePressed", "mouseReleased"):
            p.browser.call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1},
            )
        p.browser.wait_for(ACTED[name], what=f"{name} acted on")
        assert p.browser.evaluate(f"document.activeElement !== {FIELD}"), name
        close_camera(p)


def test_the_box_grows_a_line_at_a_time_then_scrolls_and_shrinks_when_cleared(
    phone,
):
    """Typed line by line, the note box keeps its height while four lines
    fit, then grows by a line for the fifth and the sixth, by the tools'
    row in all, the field with it and Send moving down by as much; past six
    lines it holds its height and the field scrolls. Send, which clears the
    text, and deleting the text back to a line shrink it to its height
    again. Rejects a box of fixed height, one that grows without end, and
    one left grown once its text has gone."""
    p = open_phone(phone)
    send = rect(p, control("Send"))["y"]
    heights, sends, scrolls = [], [], []
    for n in range(1, 9):
        type_note(p, lines(n))
        heights.append(box_height(p))
        sends.append(rect(p, control("Send"))["y"] - send)
        scrolls.append(
            p.browser.evaluate(f"{FIELD}.scrollHeight > {FIELD}.clientHeight")
        )
    assert heights == [LEAST] * 4 + [192, MOST, MOST, MOST], heights
    assert sends == [h - LEAST for h in heights], sends
    assert scrolls == [False] * 6 + [True, True], scrolls
    field = rect(p, FIELD)
    assert field["h"] == MOST - 1 - 48 - 1
    p.press("Send")
    p.browser.wait_for(f"{FIELD}.value === ''", what="the note sent")
    assert box_height(p) == LEAST
    type_note(p, lines(6))
    assert box_height(p) == MOST
    type_note(p, lines(1))
    assert box_height(p) == LEAST


def test_a_keystroke_that_keeps_the_line_count_lays_nothing_out(phone):
    """With the field focused, keystrokes that stay on the text's last line
    lay nothing out in the module; the keystroke that starts a fifth line
    lays the content out once. Rejects a host that lays out again for every
    keystroke the field takes."""
    p = open_phone(phone)
    type_note(p, lines(4))
    p.browser.evaluate(
        f"(() => {{ const f = {FIELD}; f.focus();"
        " f.setSelectionRange(f.value.length, f.value.length); })()"
    )
    frames(p, 3)
    p.browser.evaluate(RESET)
    for key in "abc":
        p.browser.call("Input.insertText", {"text": key})
        frames(p, 2)
    calls = p.browser.evaluate(SEEN)["calls"]
    assert "kit_layout" not in calls, calls
    assert box_height(p) == LEAST
    p.browser.evaluate(RESET)
    p.browser.call("Input.insertText", {"text": "\nline 5"})
    p.browser.wait_for("window.__probe.calls.kit_layout >= 1", what="the layout")
    frames(p, 3)
    assert p.browser.evaluate(SEEN)["calls"].get("kit_layout") == 1
    assert box_height(p) == 192


@pytest.mark.parametrize("name", TOOLS)
def test_with_the_keyboard_up_the_tools_show_and_a_tap_acts(phone, name):
    """With text typed, the note field focused and the keyboard up, the
    box's tools lie whole in the viewport left above the keyboard, and a
    finger put down and lifted on each acts at once. Rejects tools left
    under the keyboard, and a tap on them that the field takes."""
    p = open_phone(phone)
    p.browser.evaluate(CATCH_PICKER)
    type_note(p, lines(3))
    p.browser.evaluate(f"{FIELD}.focus()")
    emulate(p, KEYBOARD_HEIGHT)
    p.browser.wait_for(f"{KEYBOARD} === 'up'", what="the keyboard")
    frames(p, 4)
    for tool in TOOLS:
        r = rect(p, control(tool))
        assert r["y"] >= 0 and r["y"] + r["h"] <= KEYBOARD_HEIGHT, (tool, r)
    tap(p, *middle(p, name))
    p.browser.wait_for(ACTED[name], what=f"{name} acted on")
    close_camera(p)
