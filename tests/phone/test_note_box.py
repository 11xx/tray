"""The note box in the dock: the note field, the parts the note holds above
it and its foot, Link, Photo, Camera and Send, in one box that grows upward
with its text; under the module with stub imports, and in a headless
browser emulating a phone."""

import json

import pytest
from conftest import control
from test_composer import LINK, PRESSED, photos, record_into_note, removes, type_note
from test_frames import (
    KEYBOARD_HEIGHT,
    RESET,
    SCROLLER,
    SEEN,
    emulate,
    frames,
    open_phone,
)
from test_keyboard import KEYBOARD, middle, tap
from test_kit import WIDTH, inside, node_named, run, state

BOX = "document.querySelector('#tree [role=group][aria-label=Note]')"
FIELD = "document.getElementById('text')"
TOOLS = (LINK, "Add photos", "Take a photo")
FOOT = (*TOOLS, "Send")
LEAST, MOST = 88, 208  # the box's height with one line of text, and with six
LINE = 24
RECT, BORDER, TEXT, ICON, IMAGE = 1, 2, 3, 6, 7
INK, QUIET, STEEL, ON_STEEL, CANARY, RULE, PAPER, FOCUS = 2, 3, 4, 5, 9, 10, 0, 11
HAS_NOTE, TYPING = 16, 512  # kit_flags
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


def dock_commands(frame, kind):
    return [c for c in frame["dock"]["commands"] if c["kind"] == kind]


# Under the module


def test_the_foot_holds_the_tools_and_send_with_their_roles_and_names(node):
    """The note box lies in the dock, inset by its padding, and its foot,
    BASE.touch tall at its bottom, holds Link, a toggle, Photo and Camera,
    buttons, side by side from its start, and Send, a button, at its end;
    each is a node with its name, 48 square or more, in the box's group.
    Rejects a box in the scrolling content, a foot without Send, and tools
    a screen reader cannot name."""
    [frame] = run(node, [{"state": state()}, {"layout": WIDTH}])
    box = node_named(frame, "Note", role=1)
    capture = node_named(frame, "Capture")
    tree = frame["tree"]
    assert box["parent"] == tree.index(capture)
    assert (box["x"], box["w"], box["h"]) == (8, WIDTH - 16, LEAST)
    foot = [node_named(frame, name) for name in FOOT]
    assert [n["role"] for n in foot] == [3, 2, 2, 2]
    assert all(n["parent"] == tree.index(box) for n in foot)
    assert all(n["w"] >= 48 and n["h"] == 48 for n in foot)
    assert {n["y"] + n["h"] for n in foot} == {box["y"] + box["h"] - 3}
    assert [n["x"] for n in foot] == sorted(n["x"] for n in foot)
    assert foot[0]["x"] == box["x"] + 1
    send = foot[-1]
    assert send["x"] + send["w"] == pytest.approx(box["x"] + box["w"] - 6)


@pytest.mark.parametrize("ready", [False, True], ids=["empty", "ready"])
def test_send_is_ringed_in_rule_while_empty_and_steel_when_ready(node, ready):
    """Send is drawn ringed in rule on the box's fill, its word in quiet,
    while the composer is empty, and filled with steel, its word in
    on-steel, once it holds anything. Rejects a Send that looks ready with
    nothing to send, or idle with something."""
    [frame] = run(
        node, [{"state": state(flags=HAS_NOTE if ready else 0)}, {"layout": WIDTH}]
    )
    palette = frame["palette"]
    send = node_named(frame, "Send")
    [ring] = [b for b in dock_commands(frame, BORDER) if inside(b, send)]
    [fill] = [c for c in dock_commands(frame, RECT) if inside(c, send) and c["h"] == 40]
    [word] = [c for c in dock_commands(frame, TEXT) if c["text"] == "Send"]
    if ready:
        assert (ring["color"], fill["color"], word["color"]) == (
            palette[STEEL],
            palette[STEEL],
            palette[ON_STEEL],
        )
    else:
        assert (ring["color"], fill["color"], word["color"]) == (
            palette[RULE],
            palette[1],
            palette[QUIET],
        )
    assert word["weight"] == 700


def test_link_on_is_filled_with_steel(node):
    """Link while on is a pressed toggle with a steel disc, 40 across, under
    its icon in on-steel; off, it has no disc and an ink icon. Rejects a
    Link whose state shows only to a screen reader."""
    off, on = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {"state": state(modes=1)},  # KIT_LINKED
            {"layout": WIDTH},
        ],
    )
    for frame, linked in ((off, False), (on, True)):
        palette = frame["palette"]
        link = node_named(frame, LINK)
        assert bool(link["flags"] & 1) == linked
        discs = [
            c
            for c in dock_commands(frame, RECT)
            if inside(c, link) and c["color"] == palette[STEEL]
        ]
        [mark] = [c for c in dock_commands(frame, ICON) if inside(c, link)]
        if linked:
            assert [(c["w"], c["h"], c["radius"]) for c in discs] == [(40, 40, 20)]
            assert mark["color"] == palette[ON_STEEL]
        else:
            assert discs == [] and mark["color"] == palette[INK]


def test_parts_stack_above_the_text_in_the_box(node):
    """A recording and photos the note holds lie inside the box, above the
    note field, in the composer's order, each 48 tall on the paper with its
    control that takes it out at its end; a recording says its length.
    They wrap to rows 8 apart, by which the box grows, and the field keeps
    its height. Rejects
    parts outside the box or under the text, and a box that squeezes the
    field for them."""
    parts = [
        {"kind": "audio", "duration": 18},
        {"kind": "image", "image": 1},
        {"kind": "image", "image": 2},
    ]
    bare, held = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {"state": state(attachments=parts, flags=HAS_NOTE)},
            {"layout": WIDTH},
        ],
    )
    box = node_named(held, "Note", role=1)
    field = dict(zip("xywh", held["fields"][0], strict=True))
    removes = [
        node_named(held, name)
        for name in ("Remove recording 1, 0:18", "Remove photo 1", "Remove photo 2")
    ]
    assert all(inside(r, box) and r["y"] + r["h"] <= field["y"] for r in removes)
    assert [(r["y"], r["x"]) for r in removes] == sorted(
        (r["y"], r["x"]) for r in removes
    )
    # The second photo is past the row's room, and starts the next.
    assert [r["y"] for r in removes] == [removes[0]["y"]] * 2 + [removes[0]["y"] + 56]
    assert all(r["h"] == 48 for r in removes)
    assert "Recording 0:18" in [c["text"] for c in dock_commands(held, TEXT)]
    assert [c["image"] for c in dock_commands(held, IMAGE)] == [1, 2]
    assert held["fields"][0][3] == bare["fields"][0][3]
    assert box["h"] == LEAST + 10 + 48 + 8 + 48


@pytest.mark.parametrize(
    "flags", [0, HAS_NOTE, HAS_NOTE | TYPING], ids=["empty", "holding", "focused"]
)
def test_the_box_takes_the_canary_edge_once_it_holds_anything(node, flags):
    """The empty box is framed in quiet with no edge; once it holds
    anything, a canary edge runs down its whole left side; while the note
    field has the focus its frame is the 2 px focus edge, the canary edge
    kept. Rejects a canary edge on an empty box, one lost to the focus,
    and a focus shown only by the mirror's ring."""
    [frame] = run(node, [{"state": state(flags=flags)}, {"layout": WIDTH}])
    palette = frame["palette"]
    box = node_named(frame, "Note", role=1)
    edges = [c for c in dock_commands(frame, RECT) if c["color"] == palette[CANARY]]
    [frame_border] = [b for b in dock_commands(frame, BORDER) if b["w"] == box["w"]]
    if flags & HAS_NOTE:
        [edge] = edges
        assert (edge["x"], edge["y"], edge["w"], edge["h"]) == (
            box["x"],
            box["y"],
            4,
            box["h"],
        )
    else:
        assert edges == []
    if flags & TYPING:
        assert (frame_border["color"], frame_border["size"]) == (palette[FOCUS], 2)
    else:
        assert (frame_border["color"], frame_border["size"]) == (palette[QUIET], 1)


def test_a_picked_destination_is_filled_with_ink(node):
    """The picked destination's pill is filled with ink, its name bold in
    the paper's colour; the others are ringed in quiet on the paper, their
    names in ink. Rejects a picked pill in steel, the colour of capture."""
    [frame] = run(node, [{"state": state(picked=1)}, {"layout": WIDTH}])
    palette = frame["palette"]
    for name, picked in (("arc", False), ("karst", True)):
        chip = node_named(frame, name)
        [fill] = [
            c for c in dock_commands(frame, RECT) if inside(c, chip) and c["h"] == 40
        ]
        [word] = [c for c in dock_commands(frame, TEXT) if c["text"] == name]
        if picked:
            assert (fill["color"], word["color"], word["weight"]) == (
                palette[INK],
                palette[PAPER],
                700,
            )
        else:
            assert (fill["color"], word["color"]) == (palette[PAPER], palette[INK])


# In the page


def test_the_tools_lie_along_the_box_foot_clear_of_the_field(phone):
    """Link, Photo, Camera and Send lie inside the note box, in its bottom
    row, under the note field, overlapping none: the point at each one's
    middle is its own element. Rejects a field that covers them."""
    p = open_phone(phone)
    box, field = rect(p, BOX), rect(p, FIELD)
    assert box["h"] == LEAST
    assert box["y"] + box["h"] <= p.browser.evaluate(f"{SCROLLER}.clientHeight")
    for r in [field] + [rect(p, control(name)) for name in FOOT]:
        assert box["x"] <= r["x"] and r["x"] + r["w"] <= box["x"] + box["w"], r
        assert box["y"] <= r["y"] and r["y"] + r["h"] <= box["y"] + box["h"], r
    for name in FOOT:
        assert rect(p, control(name))["y"] >= field["y"] + field["h"]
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


def test_the_box_grows_upward_a_line_at_a_time_then_scrolls(phone):
    """Typed line by line, the note box grows by a line for each line up to
    six, upward: its foot, Send in it, stays where it was, as does the
    list, its scroll and its rows; past six lines it holds its height and
    the field scrolls. Send, which clears the text, and deleting the text
    back to a line shrink it again. Rejects a box of fixed height, one that
    grows without end or downward, one left grown once its text has gone,
    and a list that moves as the dock grows over it."""
    p = open_phone(phone, items=12)
    p.browser.evaluate(f"{SCROLLER}.scrollTo(0, 200)")
    frames(p, 4)
    row = "document.querySelector('#tree ul[aria-label=Recent] > li button')"
    feet, sends, scrolls, tops, rows = [], [], [], [], []
    heights = []
    for n in range(1, 9):
        type_note(p, lines(n))
        heights.append(box_height(p))
        box = rect(p, BOX)
        feet.append(box["y"] + box["h"])
        sends.append(rect(p, control("Send"))["y"])
        scrolls.append(
            p.browser.evaluate(f"{FIELD}.scrollHeight > {FIELD}.clientHeight")
        )
        tops.append(p.browser.evaluate(f"{SCROLLER}.scrollTop"))
        rows.append(rect(p, row)["y"])
    assert heights == [LEAST + LINE * min(n, 5) for n in range(8)], heights
    assert len(set(feet)) == len(set(sends)) == 1, (feet, sends)
    assert scrolls == [False] * 6 + [True, True], scrolls
    assert set(tops) == {200} and len(set(rows)) == 1, (tops, rows)
    assert rect(p, FIELD)["h"] == 10 + 6 * LINE + 2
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
    lays the screen out once. Rejects a host that lays out again for every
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
    assert box_height(p) == LEAST + 3 * LINE
    p.browser.evaluate(RESET)
    p.browser.call("Input.insertText", {"text": "\nline 5"})
    p.browser.wait_for("window.__probe.calls.kit_layout >= 1", what="the layout")
    frames(p, 3)
    assert p.browser.evaluate(SEEN)["calls"].get("kit_layout") == 1
    assert box_height(p) == LEAST + 4 * LINE


def test_each_part_above_the_text_takes_itself_out(phone, tmp_path):
    """A photo and a recording held with Link, on since the box holds text,
    lie in the box above the note field, and each one's remove control
    takes that part out of the composer and the box shrinks back by their
    row. Rejects parts drawn elsewhere, and remove controls that miss their
    part."""
    p = open_phone(phone)
    type_note(p, "a note with parts")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    record_into_note(p, 1.2)
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording")
    frames(p, 3)
    field, box = rect(p, FIELD), rect(p, BOX)
    assert box["h"] == LEAST + 10 + 48
    for kind in ("photo", "recording"):
        remove = rect(
            p,
            "[...document.querySelectorAll('#tree button')]"
            f".find((e) => e.textContent.startsWith('Remove {kind}'))",
        )
        assert box["y"] < remove["y"] and remove["y"] + remove["h"] <= field["y"], kind
    p.press("Remove photo 1")
    p.browser.wait_for(f"{removes(p, 'photo')} === 0", what="the photo out")
    p.browser.evaluate(
        "[...document.querySelectorAll('#tree button')]"
        ".find((e) => e.textContent.startsWith('Remove recording')).click()"
    )
    p.browser.wait_for(f"{removes(p, 'recording')} === 0", what="the recording out")
    assert box_height(p) == LEAST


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
