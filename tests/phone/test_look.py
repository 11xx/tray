"""The look's materials as the module draws them: the open edge's keyline,
square paper, controls drawn smaller than their targets, the type steps,
and a recent row's two-line cut, under node with stub imports."""

import json
import subprocess

import pytest
from test_kit import APPEARANCES, PHONE, WIDTH, inside, node_named, run, state

RECT, BORDER, TEXT, ICON, IMAGE = 1, 2, 3, 6, 7
CANARY, KEY = 9, 14  # kit_color
HAS_NOTE = 16
LONG = "and then we talked about the garden and the beans along the south fence " * 3


def commands(frame, kind, part="content"):
    return [c for c in frame[part]["commands"] if c["kind"] == kind]


def cut(node, text, lines, width, size=17):
    """What draw.js's cut shows of TEXT on LINES lines WIDTH wide, its type
    measured as the kit's harness measures it."""
    script = (
        f"const {{cut}} = await import({json.dumps(str(PHONE / 'draw.js'))});"
        f"const measure = (s) => [...s].length * {size} * 0.55;"
        f"console.log(JSON.stringify(cut({json.dumps(text)}, {lines}, {width}, measure)));"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def open_edges(node, appearance):
    """A frame in APPEARANCE that draws every open edge, an opened open
    note, a folded one and the note box holding a note, beside a capture
    waiting to upload, whose edge is amber."""
    recent = [
        {"text": f"note {i}", "when": "12:00", "source": "text", "state": "open"}
        for i in range(2)
    ]
    queue = [{"what": "buy oat milk", "when": "12:01", "state": "ready"}]
    view = state(
        flags=APPEARANCES[appearance] | HAS_NOTE,
        recent=recent,
        expanded=0,
        body="the opened note",
        queue=queue,
    )
    [frame] = run(node, [{"state": view}, {"layout": WIDTH}])
    return frame


@pytest.mark.parametrize("appearance", list(APPEARANCES))
def test_an_open_edge_has_its_keyline_in_light_alone(node, appearance):
    """Every canary open edge, on an opened note, a folded row and the note
    box holding a note, has in light a 1 px keyline in the key right against
    its inner side and as tall as it; dark and black draw the canary alone.
    Rejects a light open edge left at canary's 1.4 to 1 on the page, and a
    keyline where canary needs none."""
    frame = open_edges(node, appearance)
    canary, key = frame["palette"][CANARY], frame["palette"][KEY]
    edges = []
    for part in ("content", "dock"):
        rects = commands(frame, RECT, part)
        for edge in (c for c in rects if c["color"] == canary):
            keyline = [
                c
                for c in rects
                if c["w"] == 1
                and c["x"] == edge["x"] + edge["w"]
                and (c["y"], c["h"]) == (edge["y"], edge["h"])
            ]
            edges.append((edge["w"], [c["color"] for c in keyline]))
    assert sorted(w for w, _ in edges) == [4, 4, 6], edges
    if appearance == "light":
        assert all(keyline == [key] for _, keyline in edges)
    else:
        assert key & 0xFF == 0
        assert all(keyline == [] for _, keyline in edges)


def test_handled_edges_are_steel_and_a_discarded_one_quiet(node):
    """A filed or done row's edge is steel and a discarded row's is quiet,
    which holds 3 to 1 on the page where rule does not. Rejects the
    discarded edge left in rule."""
    recent = [
        {"text": f"note {st}", "when": "12:00", "source": "text", "state": st}
        for st in ("filed", "done", "discarded")
    ]
    [frame] = run(node, [{"state": state(recent=recent)}, {"layout": WIDTH}])
    steel, quiet = frame["palette"][4], frame["palette"][3]
    edges = [c for c in commands(frame, RECT) if c["w"] == 4 and c["x"] == 8]
    assert [c["color"] for c in edges] == [steel, steel, quiet]


def test_paper_is_square_and_controls_are_full_pills(node):
    """Slips, the note box, an opened note and photos have square corners,
    while every framed control is a pill whose radius is half its height.
    Rejects rounded paper, and controls with corners of their own."""
    queue = [{"what": "x", "when": "12:03", "state": "refused", "error": "too large"}]
    recent = [{"text": "a note", "when": "12:00", "state": "open", "photos": 2}]
    view = state(
        queue=queue,
        recent=recent,
        expanded=0,
        photos=[3, 4],
        attachments=[{"kind": "image", "image": 1}],
        flags=HAS_NOTE,
    )
    [frame] = run(node, [{"state": view}, {"layout": WIDTH}])
    slip = frame["palette"][1]
    x, y, w, h = frame["fields"][1]
    microphone = {"x": x, "y": y, "w": w, "h": h}
    filled = [c for c in commands(frame, RECT) if c["color"] == slip and c["w"] > 200]
    papers = [c for c in filled if not inside(c, microphone)]
    # The waiting capture and the opened note.
    assert len(papers) == 2 and all(c["radius"] == 0 for c in papers), papers
    # The microphone's choice, a control on the slip's fill, is a pill.
    assert [c["radius"] for c in filled if c not in papers] == [h / 2]
    # The note box, in the dock.
    [box] = [n for n in frame["tree"] if n["role"] == 1 and n["name"] == "Note"]
    docked = [
        c
        for c in commands(frame, RECT, "dock")
        if c["color"] == slip and inside(c, box)
    ]
    assert docked and docked[0]["radius"] == 0
    [framing] = [b for b in commands(frame, BORDER, "dock") if b["w"] == box["w"]]
    assert framing["radius"] == 0
    images = commands(frame, IMAGE) + commands(frame, IMAGE, "dock")
    assert len(images) == 3 and all(c["radius"] == 0 for c in images)
    for name, part in (
        ("Retry", "dock"),
        ("Discard x", "content"),
        ("Show handled notes", "content"),
        ("Send", "dock"),
    ):
        control = node_named(frame, name)
        rings = [b for b in commands(frame, BORDER, part) if inside(b, control)]
        assert [b["radius"] for b in rings] == [b["h"] / 2 for b in rings] != [], name


@pytest.mark.parametrize(
    "name,part",
    [
        ("arc", "dock"),
        ("Show handled notes", "content"),
        ("Send", "dock"),
        ("Retry", "dock"),
        ("Show older items", "content"),
    ],
)
def test_a_pill_is_drawn_40_tall_in_a_48_target(node, name, part):
    """A pill control's node, which takes the tap, is 48 px tall, while the
    pill drawn in it is 40 px tall and centred on it. Rejects a target cut
    down to the drawn pill, under the least a finger needs, and a pill
    drawn as tall as its target."""
    queue = [{"what": "x", "when": "12:03", "state": "refused", "error": "too large"}]
    recent = [{"text": "a note", "when": "12:00", "state": "open"}]
    [frame] = run(
        node,
        [{"state": state(queue=queue, recent=recent, flags=128)}, {"layout": WIDTH}],
    )
    target = node_named(frame, name)
    assert target["h"] == 48
    [ring] = [b for b in commands(frame, BORDER, part) if inside(b, target)]
    assert ring["h"] == 40 and ring["y"] - target["y"] == 4
    assert (ring["x"], ring["w"]) == (target["x"], target["w"])


def test_a_recent_row_keeps_two_lines_cut_on_the_second(node):
    """A folded row's text too long for a line is one text command two body
    lines tall, cut to two lines, which the drawing breaks at a space and
    ends with an ellipsis on the second; a short row's text is drawn whole
    on the first line, uncut; the long row is a line taller than the short
    one, 96 px to 72. Rejects a row cut to one line, a short text cut or
    set between the lines, and a row as tall as its longest neighbour."""
    recent = [
        {"text": LONG, "when": "12:00", "source": "text", "state": "open"},
        {"text": "a short note", "when": "12:01", "source": "text", "state": "open"},
    ]
    [frame] = run(node, [{"state": state(recent=recent)}, {"layout": WIDTH}])
    rows = [
        n
        for n in frame["tree"]
        if n["role"] == 2 and n["flags"] & 4 and n["name"] != "Settings"
    ]  # the folded rows
    assert (rows[0]["h"], rows[1]["h"]) == (96, 72)
    long, short = (
        [c for c in commands(frame, TEXT) if inside(c, row) and c["size"] == 17]
        for row in rows
    )
    [long], [short] = long, short
    assert (long["cut"], long["h"]) == (2, 48)
    assert (short["cut"], short["h"], short["text"]) == (0, 24, "a short note")
    assert short["y"] - rows[1]["y"] == long["y"] - rows[0]["y"]
    first, second = cut(node, long["text"], long["cut"], long["w"])
    assert LONG.startswith(first + " ") and not first.endswith("…")
    assert second.endswith("…") and len(second) * 17 * 0.55 <= long["w"] + 0.5
    assert cut(node, "a short note", 2, long["w"]) == ["a short note"]
    word = "x" * 80
    assert [len(line) for line in cut(node, word, 2, 100)] == [10, 10]


def test_an_opened_note_reads_in_read_and_the_timer_in_label(node):
    """An opened note's text and transcripts are in READ, 17 on 26 px
    lines, while folded rows keep BODY's 24; the recording timer is in
    LABEL, 28 px, as Record is. Rejects the opened note at BODY's tighter
    lines and a timer in a step of its own."""
    recent = [{"text": "note", "when": "12:00", "state": "open"}]
    view = state(
        recent=recent,
        expanded=0,
        body="the opened note",
        recordings=[{"transcript": "what was said", "duration": 5}],
    )
    opened, recording = run(
        node,
        [
            {"state": view},
            {"layout": WIDTH},
            {"state": state(flags=4, started=1000.0)},
            {"clock": 8040},
            {"layout": WIDTH},
        ],
    )
    read = {
        c["text"]: c["h"]
        for c in commands(opened, TEXT)
        if c["text"] in ("the opened note", "what was said")
    }
    assert read == {"the opened note": 26, "what was said": 26}
    [timer] = [c for c in commands(recording, TEXT, "dock") if c["text"] == "0:07"]
    assert timer["size"] == 28


def test_the_microphone_choice_ends_in_a_chevron(node):
    """The microphone's field lies in a 56 px pill the module draws, with
    the down chevron 14 px from its end, which the field leaves room for.
    Rejects a choice with no sign that it opens."""
    [frame] = run(node, [{"state": state()}, {"layout": WIDTH}])
    x, y, w, h = frame["fields"][1]
    field = {"x": x, "y": y, "w": w, "h": h}
    assert h == 56
    [chevron] = [c for c in commands(frame, ICON) if c["icon"] == 7]
    assert inside(chevron, field) and chevron["x"] + chevron["w"] == x + w - 14
    rings = [b for b in commands(frame, BORDER) if (b["x"], b["y"]) == (x, y)]
    assert [(b["w"], b["h"], b["radius"]) for b in rings] == [(w, h, h / 2)]
