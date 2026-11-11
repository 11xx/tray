"""Record and the receipt: in a headless browser against the real service,
the receipt and the notice slot emptying once its time is up, where Link
sends recordings as the composer fills and empties, and Link turned on
while a recording runs; under node, the record bar in each state, the
receipt and its line, and what a recording frame redraws."""

import time

import pytest
from conftest import control
from test_composer import (
    RECORDING,
    queue_empty,
    type_note,
)
from test_kit import WIDTH, inside, node_named, recording_steps, run, state


def box(p, name):
    """The mirror's control NAME's box, as [x, y, w, h]."""
    return p.browser.evaluate(
        f"(() => {{ const b = {control(name)}.getBoundingClientRect();"
        " return [b.x, b.y, b.width, b.height]; })()"
    )


def record(p, seconds, into):
    """Records for SECONDS with Record, named for a recording INTO the note
    or not."""
    suffix = " into the note" if into else ""
    p.press("Start recording" + suffix)
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(seconds)
    p.press("Stop recording" + suffix)
    p.browser.wait_for(f"{RECORDING} === 'false'")


ARC = f"{control('arc')}?.getAttribute('aria-pressed')"


def test_send_keeps_the_destination(phone):
    """Send files the note for the destination picked and leaves it picked,
    for the next capture of the visit. Rejects a pick cleared by Send."""
    p = phone(hints=["arc", "karst"])
    p.open()
    p.press("arc")
    p.browser.wait_for(f"{ARC} === 'true'", what="arc picked")
    type_note(p, "for arc")
    p.press("Send")
    queue_empty(p)
    [item] = p.wait_items(1)
    assert item.hint == "arc"
    assert p.browser.evaluate(ARC) == "true"


# The module under node.

TALLY, ON_TALLY, STEEL, INK_FILL, PAPER = (
    0xC3301FFF,
    0xFFFFFFFF,
    0x1D6A51FF,
    0x15241DFF,
    0xE7ECE8FF,
)
RECORDS, HOLDING, REDUCED, UNDO = 4, 4096, 2, 2048
LINKED, INTO = 1, 4
LABEL = "Test copy: notes here are not kept"
SEND_HINT = "Tap to send, hold to discard"
ADD_HINT = "Tap to add, hold to discard"


def record_node(frame):
    [found] = [
        n
        for n in frame["tree"]
        if n["role"] == 2 and n["name"].startswith(("Start rec", "Stop rec", "Saving"))
    ]
    return found


def at_foot(frame, n):
    """Node N's box as x, distance of its top from the dock's foot, w, h."""
    return n["x"], frame["dock"]["height"] - n["y"], n["w"], n["h"]


def fills(frame, box, color=None):
    return [
        c
        for c in frame["dock"]["commands"]
        if c["kind"] == 1 and inside(c, box) and (color is None or c["color"] == color)
    ]


def states(*views, clock=4000):
    """A layout of each of VIEWS at CLOCK, a recording started at 1000."""
    steps = [{"clock": clock}]
    for view in views:
        steps += [{"state": state(started=1000.0, **view)}, {"layout": WIDTH}]
    return steps


def test_record_keeps_its_place_and_size_in_every_state(node):
    """Record is the same 72 px pill, in the same place over the dock's
    foot, at rest, with Link on, on a test copy, recording, held to
    discard, and saving; steel at rest, tally while recording. Rejects a
    bar that grows, shrinks or moves as its state changes."""
    frames = run(
        node,
        states(
            {},
            {"modes": LINKED},
            {"label": LABEL},
            {"flags": RECORDS},
            {"flags": RECORDS | HOLDING, "holdAt": 2000, "holdFor": 1100},
            {"flags": 8},
        ),
    )
    places = {at_foot(f, record_node(f)) for f in frames}
    assert len(places) == 1, places
    x, _, w, h = places.pop()
    assert h == 72 and x == 8 and w == WIDTH - 16
    for frame, fill in zip(frames, [STEEL] * 3 + [TALLY] * 2, strict=False):
        bar = record_node(frame)
        [pill] = [c for c in fills(frame, bar, fill) if c["h"] == 72]
        assert pill["radius"] == 36 and pill["w"] == bar["w"]


def test_record_says_where_a_recording_goes(node):
    """At rest Record says "Record"; with Link on, "Record" over "into the
    note"; on a test copy, over "into the test copy", the second line in
    META; each named for where it records. Rejects a second line in BODY,
    and a label or a name that does not follow Link or the copy."""
    rest, linked, copy = run(node, states({}, {"modes": LINKED}, {"label": LABEL}))
    expected = [
        (rest, "Start recording", ["Record"]),
        (linked, "Start recording into the note", ["Record", "into the note"]),
        (copy, "Start recording into the test copy", ["Record", "into the test copy"]),
    ]
    for frame, name, texts in expected:
        bar = node_named(frame, name)
        drawn_texts = [
            c for c in frame["dock"]["commands"] if c["kind"] == 3 and inside(c, bar)
        ]
        assert [c["text"] for c in drawn_texts] == texts
        assert [c["size"] for c in drawn_texts] == [28, 14][: len(texts)]


@pytest.mark.parametrize("flags", [0, REDUCED], ids=["motion", "reduced-motion"])
def test_recording_shows_stop_the_timer_the_hint_and_the_level(node, flags):
    """Recording, the bar's dot is squared off into Stop, 22 square with
    corners of 5; the timer in LABEL and under it what a tap and a hold do,
    "Tap to send, hold to discard", or "Tap to add" while it joins the
    note; and the level 112 wide and at most 40 tall at the bar's right
    end, under Discard recording's node, at least 48 square, for keys and
    screen readers alone. Rejects the record dot left round, a timer
    without its hint, and a level that is not the drawn size or place."""
    alone, joining = run(
        node,
        states({"flags": RECORDS | flags}, {"flags": RECORDS | flags, "modes": INTO}),
    )
    for frame, name, hint in (
        (alone, "Stop recording", SEND_HINT),
        (joining, "Stop recording into the note", ADD_HINT),
    ):
        bar = node_named(frame, name)
        [stop] = [c for c in fills(frame, bar, ON_TALLY) if c["w"] == c["h"] == 22]
        assert stop["radius"] == 5
        texts = [
            c for c in frame["dock"]["commands"] if c["kind"] == 3 and inside(c, bar)
        ]
        assert [(c["text"], c["size"]) for c in texts] == [("0:03", 28), (hint, 14)]
        assert texts[0]["x"] == texts[1]["x"] > stop["x"] + 22
        discard = node_named(frame, "Discard recording")
        assert discard["flags"] & 32 and inside(discard, bar)
        assert discard["w"] >= 48 and discard["h"] >= 48
        assert discard["w"] == 112 and bar["x"] + bar["w"] - discard["x"] - 112 == 28
        level = [c for c in fills(frame, discard) if c["color"] & 0xFF]
        assert level and all(c["h"] <= 40 for c in level)


def line_at(frame, box):
    """The progress line (kit_lines) lying in BOX."""
    [found] = [line for line in frame["lines"] if inside(line, box)]
    return found


@pytest.mark.parametrize("flags", [0, REDUCED], ids=["motion", "reduced-motion"])
def test_holding_says_what_holding_and_letting_go_do_over_its_line(node, flags):
    """Held to discard, the bar shows the timer, "Keep holding to discard"
    over "Let go to keep recording", and along its foot, 8 px up and inset
    as its text, a 4 px progress line in on-tally over a track of it at
    0.35, whose run fills from the hold's showing, the recording's start
    plus holdAt, to whole over holdFor; under reduced motion it stands
    empty. The dock's commands draw none of it. Rejects the hold's words
    without the line, a line of another height or run, one that moves
    under reduced motion, and one the module draws, a dock's layout a
    frame."""
    [frame] = run(
        node,
        states(
            {"flags": RECORDS | HOLDING | flags, "holdAt": 2000, "holdFor": 2000},
            clock=4000,
        ),
    )
    bar = node_named(frame, "Stop recording")
    texts = [
        c["text"]
        for c in frame["dock"]["commands"]
        if c["kind"] == 3 and inside(c, bar)
    ]
    assert texts == ["0:03", "Keep holding to discard", "Let go to keep recording"]
    assert [c for c in fills(frame, bar) if c["h"] == 4] == []
    line = line_at(frame, bar)
    assert (line["x"], line["w"], line["h"]) == (bar["x"] + 28, bar["w"] - 56, 4)
    assert bar["y"] + bar["h"] - (line["y"] + 4) == 8
    assert line["color"] == ON_TALLY and line["track"] == ON_TALLY & ~0xFF | 89
    if flags:
        assert (line["from"], line["to"], line["span"]) == (0, 0, 0)
    else:
        assert (line["from"], line["to"]) == (0, 1)
        assert (line["at"], line["span"]) == (3000, 2000)
    assert frame["wake"] == (100 if flags else 0)


def bar_texts(frame, bar):
    """The texts drawn in BAR, each as (text, top, bottom) from its top."""
    return [
        (c["text"], c["y"] - bar["y"], c["y"] + c["h"] - bar["y"])
        for c in frame["dock"]["commands"]
        if c["kind"] == 3 and inside(c, bar)
    ]


def test_the_held_bars_words_sit_clear_of_its_line(node):
    """Held to discard, the timer's 34 px line starts 13 px under the bar's
    top and the words' first line 9 px under it, the second riding 4 px up
    into the first, so the words end 49 px down, 11 px clear of the hold's
    line 60 px down: the pair lifted over the line rather than centred on
    the bar. Rejects words that end 2 px over the line."""
    [frame] = run(
        node,
        states({"flags": RECORDS | HOLDING, "holdAt": 2000, "holdFor": 2000}),
    )
    bar = node_named(frame, "Stop recording")
    assert bar_texts(frame, bar) == [
        ("0:03", 13, 47),
        ("Keep holding to discard", 9, 33),
        ("Let go to keep recording", 29, 49),
    ]
    assert line_at(frame, bar)["y"] - bar["y"] == 60


def test_records_second_line_rides_4_up_into_its_first(node):
    """Wherever the record bar has two lines, at rest with Link on, on a
    test copy and recording, the second rides 4 px up into the first's 34
    px line: the pair is 50 px tall, centred in the 72 px bar, the first
    from 11 px down and the second from 41. Rejects the pair 4 px looser,
    from 9 and 43."""
    frames = run(
        node,
        states({"modes": LINKED}, {"label": LABEL}, {"flags": RECORDS}),
    )
    for frame in frames:
        [first, second] = bar_texts(frame, record_node(frame))
        assert (first[1:], second[1:]) == ((11, 45), (41, 61)), (first, second)


def receipt_view(**changes):
    return {
        "flags": UNDO,
        "receipt": "Recording sent",
        "receiptMeta": "0:07, for arc",
        "undoAt": 1000.0,
        "undoFor": 8000,
        **changes,
    }


@pytest.mark.parametrize("flags", [0, REDUCED], ids=["motion", "reduced-motion"])
def test_the_receipt_names_what_was_sent_and_its_line_shortens(node, flags):
    """The receipt rests 9 px above the dock, inset 8 px, 64 px tall and
    filled with ink, with no canary: its title in bold BODY over its meta
    line in META, Undo, and along its foot a 3 px progress line in paper,
    with no track, whose run shrinks from whole as Undo is offered to
    nothing as the window ends; under reduced motion it stands whole. The
    dock's commands draw none of it, and the module asks for no redrawing
    for it. It grows the dock upward and moves nothing in it. Rejects a
    line that does not shorten, one that moves under reduced motion, one
    the module redraws ten times a second, and a receipt that pushes
    Record."""
    view = receipt_view(flags=UNDO | flags)
    calm, first, half = run(
        node,
        [{"state": state()}, {"clock": 1000}, {"layout": WIDTH}]
        + [{"state": state(**view)}, {"layout": WIDTH}]
        + [{"clock": 5000}, {"layout": WIDTH}],
    )
    for frame in (first, half):
        receipt = node_named(frame, "Recording sent. 0:07, for arc")
        assert (receipt["x"], receipt["w"], receipt["h"]) == (8, WIDTH - 16, 64)
        assert record_node(frame)["y"] - (receipt["y"] + 64) > 9
        assert frame["dock"]["height"] == calm["dock"]["height"] + 73
        assert at_foot(frame, record_node(frame)) == at_foot(calm, record_node(calm))
        [fill] = [c for c in fills(frame, receipt, INK_FILL) if c["h"] == 64]
        assert fill["w"] == WIDTH - 16
        assert not fills(frame, receipt, 0xE9C62EFF)
        texts = {
            c["text"]: c
            for c in frame["dock"]["commands"]
            if c["kind"] == 3 and inside(c, receipt)
        }
        assert texts["Recording sent"]["weight"] == 700
        assert texts["Recording sent"]["size"] == 17
        assert texts["0:07, for arc"]["size"] == 14
        assert node_named(frame, "Undo")["h"] >= 48
    for frame in (first, half):
        receipt = node_named(frame, "Recording sent. 0:07, for arc")
        assert [c for c in fills(frame, receipt, PAPER) if c["h"] == 3] == []
        line = line_at(frame, receipt)
        assert (line["x"], line["w"], line["h"]) == (8, WIDTH - 16, 3)
        assert line["y"] + 3 == receipt["y"] + receipt["h"]
        assert line["color"] == PAPER and line["track"] & 0xFF == 0
        if flags:
            assert (line["from"], line["to"], line["span"]) == (1, 1, 0)
        else:
            assert (line["from"], line["to"]) == (1, 0)
            assert (line["at"], line["span"]) == (1000, 8000)
        assert frame["wake"] == -1
    assert first["lines"] == half["lines"]
    assert calm["wake"] == -1 and calm["lines"] == []


def test_one_notice_at_a_time_the_receipt_first(node):
    """The notice slot holds one notice: the receipt over the failed
    captures' notice, which is over the offline notice. Rejects a receipt
    hidden by failed captures, and offline shown over a failure."""
    failed = {"what": "x", "when": "4:12 PM", "state": "failed", "error": "no"}
    all_three, two, one = run(
        node,
        [
            {"state": state(**receipt_view(flags=UNDO | 64), queue=[failed])},
            {"layout": WIDTH},
            {"state": state(flags=64, queue=[failed])},
            {"layout": WIDTH},
            {"state": state(flags=64)},
            {"layout": WIDTH},
        ],
    )
    notices = ("Recording sent", "1 note not sent", "Offline.")
    texts = [
        [
            n["name"]
            for n in f["tree"]
            if n["role"] == 7 and n["name"].startswith(notices)
        ]
        for f in (all_three, two, one)
    ]
    assert texts == [
        ["Recording sent. 0:07, for arc"],
        ["1 note not sent. Tap Retry to send it"],
        ["Offline. Notes wait on this phone."],
    ]


def test_a_recording_frame_redraws_only_the_record_bar(node):
    """Between two frames of a recording, the timer and the level moved
    on, every command of the dock that differs lies inside the record bar,
    so the dock's strips outside it are not handed over again. Rejects a
    recording that changes anything else in the dock."""
    levels = [(1000 + 40 * i, (i % 7) / 7) for i in range(60)]
    steps = recording_steps(levels) + [{"clock": 3400}, {"layout": WIDTH}]
    steps += [{"clock": 4100}, {"level": 0.9}, {"dock": True}]
    first, second = run(node, steps)
    bar = node_named(first, "Stop recording")
    before = {c["hash"] for c in first["dock"]["commands"]}
    after = {c["hash"] for c in second["dock"]["commands"]}
    differ = [
        c
        for frame, other in ((first, after), (second, before))
        for c in frame["dock"]["commands"]
        if c["hash"] not in other
    ]
    assert differ
    assert all(inside(c, bar) for c in differ), [
        c for c in differ if not inside(c, bar)
    ]
