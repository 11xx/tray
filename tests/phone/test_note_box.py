"""The note box in the dock: the note field, the parts the note holds above
it and its foot, Link, Photo, Camera, Discard draft and Send, in one box that grows upward
with its text; under the module with stub imports, and in a headless
browser emulating a phone."""

import pytest
from test_composer import LINK
from test_kit import WIDTH, inside, node_named, run, state

TOOLS = (LINK, "Add photos", "Take a photo")
FOOT = (*TOOLS, "Send")
LEAST, MOST = 88, 208  # the box's height with one line of text, and with six
RECT, BORDER, TEXT, ICON, IMAGE = 1, 2, 3, 6, 7
INK, QUIET, STEEL, ON_STEEL, CANARY, RULE, PAPER, FOCUS = 2, 3, 4, 5, 9, 10, 0, 11
RECORDING, SAVING, HAS_NOTE, TYPING = 4, 8, 16, 512  # kit_flags
BIN = 10  # kit_icon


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


@pytest.mark.parametrize(
    ("flags", "offered"),
    [
        (0, False),
        (HAS_NOTE, True),
        (HAS_NOTE | RECORDING, False),
        (HAS_NOTE | SAVING, False),
    ],
    ids=["empty", "holding", "recording", "saving"],
)
def test_discard_draft_is_offered_apart_from_the_tools_while_nothing_records(
    node, flags, offered
):
    """While the composer holds anything and no recording runs or is saved,
    Discard draft, a button 48 square in the box's group showing the bin,
    follows Camera half a target apart on the foot, a target or more clear
    of Send; otherwise the foot has no such control. Rejects a control that
    wipes an empty composer, one offered while a recording that may join
    the note runs or is saved, and one crowding Camera or Send."""
    [frame] = run(
        node,
        [
            {"clock": 4000},
            {"state": state(flags=flags, started=1000.0)},
            {"layout": WIDTH},
        ],
    )
    found = [n for n in frame["tree"] if n["name"] == "Discard draft"]
    if not offered:
        assert found == []
        return
    [discard] = found
    box = node_named(frame, "Note", role=1)
    camera, send = node_named(frame, "Take a photo"), node_named(frame, "Send")
    assert (discard["role"], discard["w"], discard["h"]) == (2, 48, 48)
    assert discard["parent"] == frame["tree"].index(box)
    assert discard["y"] == camera["y"]
    assert discard["x"] == camera["x"] + camera["w"] + 24
    assert send["x"] - (discard["x"] + discard["w"]) >= 48
    [mark] = [c for c in dock_commands(frame, ICON) if inside(c, discard)]
    assert mark["icon"] == BIN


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
