"""The screen module (phone/), its build and its host contract, under node
with stub imports."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PHONE = ROOT / "src" / "tray" / "phone"
WASM = PHONE / "tray.wasm"
KIT_H = ROOT / "phone" / "kit" / "kit.h"
HARNESS = Path(__file__).parent / "kit.mjs"
WIDTH, HEIGHT = 412, 915
BUDGET = 150 * 1024
CLOCK = re.compile(r"^\d+:\d\d$")
DESTINATIONS = ["arc", "karst"]
STROKE = 3  # a trace bar's width in ui/tray.c


def run(node, steps):
    """The records kit.mjs makes of STEPS."""
    done = subprocess.run(
        [node, str(HARNESS), str(WASM)],
        input=json.dumps({"steps": steps}),
        capture_output=True,
        text=True,
        check=True,
    )
    records = json.loads(done.stdout)
    assert all(record["error"] == 0 for record in records)
    return records


def state(**changes):
    return {
        "flags": 0,
        "picked": -1,
        "bitrate": 24000,
        "destinations": DESTINATIONS,
        **changes,
    }


def node_named(frame, name, role=None):
    [found] = [
        n
        for n in frame["tree"]
        if n["name"] == name and (role is None or n["role"] == role)
    ]
    return found


def inside(command, box):
    return (
        command["x"] >= box["x"] - 0.5
        and command["y"] >= box["y"] - 0.5
        and command["x"] + command["w"] <= box["x"] + box["w"] + 0.5
        and command["y"] + command["h"] <= box["y"] + box["h"] + 0.5
    )


def overlaps(command, x, y, w, h):
    return (
        command["x"] < x + w
        and command["x"] + command["w"] > x
        and command["y"] < y + h
        and command["y"] + command["h"] > y
    )


def drawn(command):
    return command["kind"] in (1, 2, 3)  # RECT, BORDER, TEXT


def meter_bars(record, bar):
    return [
        c
        for c in record["dock"]["commands"]
        if c["kind"] == 1 and c["w"] == STROKE and inside(c, bar) and c["h"] > 0
    ]


def recording_steps(levels, start=1000.0):
    """A recording from START, fed LEVELS as (time, level) pairs."""
    steps = [{"state": state(flags=4, picked=0, started=start)}]
    for at, level in levels:
        steps += [{"clock": at}, {"level": level}]
    return steps


def test_recording_draws_a_timer_and_a_meter(node):
    """At rest the record bar says Record, with no timer and no meter; while
    recording it shows the elapsed time from the recording's start and a
    bar per moment of input whose heights follow the level. Rejects a
    missing meter and a missing or wrong timer."""
    levels = [(1000 + 40 * i, 0.9 if (i // 10) % 2 else 0.1) for i in range(176)]
    idle, recording = run(
        node,
        [{"state": state()}, {"clock": 5000}, {"layout": WIDTH}]
        + recording_steps(levels)
        + [{"clock": 8040}, {"layout": WIDTH}],
    )
    rest = node_named(idle, "Start recording")
    texts = [
        c["text"]
        for c in idle["dock"]["commands"]
        if c["kind"] == 3 and inside(c, rest)
    ]
    assert "Record" in texts and not [t for t in texts if CLOCK.match(t)]
    assert meter_bars(idle, rest) == []

    bar = node_named(recording, "Stop recording")
    texts = [
        c["text"]
        for c in recording["dock"]["commands"]
        if c["kind"] == 3 and inside(c, bar)
    ]
    assert [t for t in texts if CLOCK.match(t)] == ["0:07"]
    heights = [c["h"] for c in meter_bars(recording, bar)]
    assert len(heights) >= 18
    assert max(heights) > 30 and min(heights) < 12
    assert recording["wake"] == 0 and idle["wake"] == -1


def test_the_note_field_follows_its_content_between_its_least_and_its_most(node):
    """kit_field_content moves the note field's height with its content,
    held between one line and six: content within the least, or past the
    most, answers 0 and the next layout keeps the content's generation;
    content between them answers 1, and the next layout gives the field
    that height, in the dock, which grows by as much upward: Send, the
    destinations and Record keep their distance from the dock's foot, and
    the content's last row scrolls clear of it. Rejects a field of fixed
    height, one laid out again for content that leaves its height as it
    was, and a box that grows down into the dock or out of its reach."""
    steps = [{"state": state()}, {"layout": WIDTH}]
    for height in (20, 84, 400, 900, 0):
        steps += [{"content": [0, height]}, {"layout": WIDTH}]
    first, *rest = run(node, steps)
    answers = [r["shown"] for r in rest[0::2]]
    layouts = [first] + rest[1::2]
    heights = [r["fields"][0][3] for r in layouts]
    generations = [r["content"]["generation"] for r in layouts]
    docks = [r["dock"]["height"] for r in layouts]
    assert answers == [0, 1, 1, 0, 1]
    assert heights == [36, 36, 84, 156, 156, 36]
    assert [d - docks[0] for d in docks] == [h - 36 for h in heights]
    assert generations[1] == generations[0] and generations[4] == generations[3]
    for name in ("Send", "arc", "Start recording"):
        feet = {r["dock"]["height"] - node_named(r, name)["y"] for r in layouts}
        assert len(feet) == 1, (name, feet)
    for r in layouts:
        _, y, _, h = r["fields"][0]
        box = node_named(r, "Note", role=1)
        assert box["y"] < y and y + h <= node_named(r, "Send")["y"]
        assert r["content"]["height"] >= r["dock"]["height"]


def test_the_notice_says_what_happened_and_offers_undo_first(node):
    """The notice above the dock holds Undo's receipt while Undo is
    offered, over failed captures' notice: what was sent, in bold, over what
    it held, with an Undo button 48 tall; else the failed captures'; else what the app says,
    an error filled with tally, on up to two lines cut short; else nothing.
    Each grows the dock upward by its height and the gap, and moves nothing
    in it. Rejects a status drawn anywhere but the notice, a receipt the
    failed notice hides, and a notice that pushes the note box or Record."""
    failed = {"what": "x", "when": "4:12 PM", "state": "failed", "error": "no"}
    long = "Could not queue: the phone's storage is full, so the note stays here " * 2
    calm, receipt, said, error = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {
                "state": state(
                    receipt="Note sent", receiptMeta="text", flags=2048, queue=[failed]
                )
            },
            {"layout": WIDTH},
            {"state": state(status="Undoing")},
            {"layout": WIDTH},
            {"state": state(status=long, statusError=1)},
            {"layout": WIDTH},
        ],
    )
    undo = node_named(receipt, "Undo")
    assert undo["role"] == 2 and undo["h"] >= 48
    assert node_named(receipt, "Note sent. text")["h"] == 64
    assert not [n for n in receipt["tree"] if n["name"] == "Retry"]
    assert {"Note sent", "text"} <= {
        c["text"] for c in receipt["dock"]["commands"] if c["kind"] == 3
    }
    assert node_named(said, "Undoing")["role"] == 7
    assert not [n for n in said["tree"] if n["name"] == "Undo"]
    [cut] = [
        c
        for c in error["dock"]["commands"]
        if c["kind"] == 3 and c["text"].startswith("Could")
    ]
    assert cut["cut"] == 2 and cut["text"].startswith("Could not queue")
    rect = node_named(error, long)
    tally = [
        c
        for c in error["dock"]["commands"]
        if c["kind"] == 1
        and (c["x"], c["y"], c["w"], c["h"])
        == (rect["x"], rect["y"], rect["w"], rect["h"])
    ]
    assert tally and tally[0]["color"] == 0xC3301FFF
    for frame in (receipt, said, error):
        assert frame["dock"]["height"] == calm["dock"]["height"] + 73
        for name in ("Send", "Start recording"):
            assert (
                frame["dock"]["height"] - node_named(frame, name)["y"]
                == calm["dock"]["height"] - node_named(calm, name)["y"]
            )
    assert not [
        c for c in calm["content"]["commands"] if c["kind"] == 3 and c["text"] == "Undo"
    ]


UPDATE = 65536  # kit.h's KIT_UPDATE
UPDATE_SAID = "Update ready. Loads when you pause"


def test_the_notice_offers_update_below_what_happened_and_not_while_recording(
    node,
):
    """With an update ready the notice says so, in ink like a receipt, over
    when it loads by itself, with an Update button 48 tall; Undo's receipt,
    failed captures and what the app says come before it, it comes before
    the offline notice, and while a recording runs or is saved it does not
    show. Rejects an Update that hides a receipt or an error, one offered
    while recording, and one the offline notice hides."""
    failed = {"what": "x", "when": "4:12 PM", "state": "failed", "error": "no"}
    frames = run(
        node,
        [
            step
            for changes in (
                {"flags": UPDATE},
                {"flags": UPDATE | 64},
                {"flags": UPDATE | 2048, "receipt": "Note sent", "receiptMeta": "text"},
                {"flags": UPDATE, "queue": [failed]},
                {"flags": UPDATE, "status": "Undoing"},
                {"flags": UPDATE | 4, "started": 1000.0},
                {"flags": UPDATE | 8},
            )
            for step in ({"state": state(**changes)}, {"layout": WIDTH})
        ],
    )
    ready, offline, receipt, failing, said, recording, saving = frames
    for frame in (ready, offline):
        assert node_named(frame, UPDATE_SAID)["h"] == 64
        button = node_named(frame, "Update")
        assert button["role"] == 2 and button["h"] >= 48
        assert {"Update ready", "Loads when you pause", "Update"} <= {
            c["text"] for c in frame["dock"]["commands"] if c["kind"] == 3
        }
        rect = node_named(frame, UPDATE_SAID)
        [fill] = [
            c
            for c in frame["dock"]["commands"]
            if c["kind"] == 1
            and (c["x"], c["y"], c["w"], c["h"])
            == (rect["x"], rect["y"], rect["w"], rect["h"])
        ]
        assert fill["color"] != 0xC3301FFF
    assert node_named(receipt, "Undo")["role"] == 2
    assert node_named(failing, "Retry")["role"] == 2
    assert node_named(said, "Undoing")["role"] == 7
    for frame in (receipt, failing, said, recording, saving):
        assert not [n for n in frame["tree"] if n["name"] == "Update"]


REFUSED = 131072  # kit.h's KIT_REFUSED
UPDATING = 262144  # kit.h's KIT_UPDATING
NEEDED = "Update needed. This version is out of date"
NEEDED_UPDATING = "Update needed. Updating now"
NEEDED_WAITING = "Update needed. Loads when you stop recording"


def test_a_refused_build_says_it_needs_an_update_above_all_but_the_receipt(node):
    """With the build refused the notice says an update is needed, in ink
    like Update ready, with an Update button 48 tall, over failed captures,
    what the app says, an update ready and the offline notice, and below
    Undo's receipt alone; while it updates, or a recording runs or is
    saved, it says so and offers no Update. Until the list loads it says
    the list waits for the update. Rejects a refusal hidden behind a failed
    capture or an error, an Update offered while recording or updating, and
    a list that says it is loading for good, as one laid out before the
    refusal and kept would."""
    failed = {"what": "x", "when": "4:12 PM", "state": "failed", "error": "no"}
    frames = run(
        node,
        [
            step
            for changes in (
                {},
                {"flags": REFUSED},
                {"flags": REFUSED | UPDATE},
                {"flags": REFUSED, "queue": [failed]},
                {"flags": REFUSED, "status": "Could not add the label"},
                {"flags": REFUSED | 64},
                {"flags": REFUSED | UPDATING},
                {"flags": REFUSED | UPDATE | 4, "started": 1000.0},
                {"flags": REFUSED | UPDATE | 8},
                {
                    "flags": REFUSED | 2048,
                    "receipt": "Note sent",
                    "receiptMeta": "text",
                },
            )
            for step in ({"state": state(**changes)}, {"layout": WIDTH})
        ],
    )
    (
        calm,
        needed,
        ready,
        failing,
        said,
        offline,
        updating,
        recording,
        saving,
        receipt,
    ) = frames
    for frame in (needed, ready, failing, said, offline):
        rect = node_named(frame, NEEDED)
        assert rect["h"] == 64
        button = node_named(frame, "Update")
        assert button["role"] == 2 and button["h"] >= 48
        [fill] = [
            c
            for c in frame["dock"]["commands"]
            if c["kind"] == 1
            and (c["x"], c["y"], c["w"], c["h"])
            == (rect["x"], rect["y"], rect["w"], rect["h"])
        ]
        assert fill["color"] != 0xC3301FFF
    assert not [n for n in failing["tree"] if n["name"] == "Retry"]
    assert node_named(updating, NEEDED_UPDATING)["h"] == 64
    for frame in (recording, saving):
        assert node_named(frame, NEEDED_WAITING)["h"] == 64
    for frame in (updating, recording, saving):
        assert not [n for n in frame["tree"] if n["name"] == "Update"]
    assert node_named(receipt, "Undo")["role"] == 2
    assert not [n for n in receipt["tree"] if n["name"].startswith("Update needed")]

    def listed(frame):
        return {c["text"] for c in frame["content"]["commands"] if c["kind"] == 3}

    assert "Loading" in listed(calm)
    assert "Unavailable until updated" in listed(needed)
    assert "Unavailable offline" in listed(offline)


def test_the_note_field_is_the_gap_the_dock_leaves(node):
    """kit_field_rect gives the note field's place in dock coordinates: the
    dock's commands draw inside it only fills and frames that enclose it
    whole, the dock's and the box's, and the commands around it come right
    up to it.
    Rejects a field rect that the dock draws text or a control over, or
    that is not where the layout left room."""
    [frame] = run(node, [{"state": state()}, {"layout": WIDTH}])
    x, y, w, h = frame["fields"][0]
    assert w > WIDTH * 0.9 and h == 36
    field = {"x": x, "y": y, "w": w, "h": h}
    commands = [
        c for c in frame["dock"]["commands"] if drawn(c) or c["kind"] == 6
    ]  # and icons
    box = [c for c in commands if overlaps(c, x, y, w, h)]
    assert sorted(c["kind"] for c in box) == [1, 1, 2], box  # the fills and the frame
    assert all(inside(field, c) for c in box), box
    commands = [c for c in commands if c not in box]
    column = [c for c in commands if c["x"] < x + w and c["x"] + c["w"] > x]
    above = max(c["y"] + c["h"] for c in column if c["y"] + c["h"] <= y)
    below = min(c["y"] for c in column if c["y"] >= y + h)
    assert y - above <= 12 and below - (y + h) <= 12


def test_every_control_has_a_named_node(node):
    """Every control the module draws has a tree node with a button role
    and a name, and nothing else carries an action: each hint label, with
    its Remove for keys and screen readers, Add, the record bar, Send, the composer's tools and each part's remove, the
    notice's one Retry for every failed entry and each failed slip, which
    opens it, Handled, an opened row's photos, and each choice of Photos, Theme and Dark style,
    a radio, with Settings shown from the start as a heading, not a button.
    Rejects a control drawn on the canvas alone, and Settings shown or
    hidden by a control of its own."""
    queue = [
        {"what": "buy oat milk", "when": "12:01", "state": "ready"},
        {
            "voice": True,
            "duration": 12,
            "when": "12:02",
            "state": "failed",
            "error": "The service is busy.",
        },
        {"what": "x", "when": "12:03", "state": "refused", "error": "too large"},
    ]
    attachments = [
        {"kind": "audio", "duration": 42},
        {"kind": "image", "image": 1},
        {"kind": "image", "image": 2},
    ]
    recent = [{"text": "a note", "when": "12:00", "state": "open", "photos": 2}]
    view = state(
        queue=queue,
        attachments=attachments,
        recent=recent,
        expanded=0,
        photos=[3, 4],
    )
    [frame] = run(node, [{"state": view}, {"layout": WIDTH}])
    controls = {
        (n["role"], n["name"]) for n in frame["tree"] if n["role"] in (2, 3, 10)
    }
    assert controls == {
        (3, "arc"),
        (3, "karst"),
        (2, "Remove label arc"),
        (2, "Remove label karst"),
        (2, "Add a label"),
        (2, "Start recording"),
        (2, "Send"),
        (3, "Link recordings to this note"),
        (2, "Add photos"),
        (2, "Take a photo"),
        (2, "Remove recording 1, 0:42"),
        (2, "Remove photo 1"),
        (2, "Remove photo 2"),
        (2, "Retry"),
        (2, "Recording 0:12"),
        (2, "x"),
        (3, "Show handled notes"),
        (2, "a note"),
        (2, "Photo 1 of 2"),
        (2, "Photo 2 of 2"),
        (2, "Close"),
        (10, "Smaller"),
        (10, "Original"),
        (10, "System"),
        (10, "Light"),
        (10, "Dark"),
        (10, "Standard"),
        (10, "Black"),
    }
    for n in frame["tree"]:
        assert n["name"].strip() and n["w"] >= 1 and n["h"] >= 1, n
        if n["role"] in (2, 3, 10):
            assert n["h"] >= 48 and n["w"] >= 48, n
    assert node_named(frame, "Settings")["role"] == 4  # a heading
    assert frame["fields"][1][2] > 0  # the microphone picker is shown


def test_every_recent_row_keeps_its_details_under_long_transcripts(node):
    """A full page of recent voice notes whose transcripts are each one long
    line still shows every row's time, source and state. Rejects long first
    lines using up the text the module is given, which leaves later rows
    with empty details."""
    transcript = "and then we talked about the garden " * 60
    recent = [
        {
            "text": transcript,
            "when": f"12:{i:02d}",
            "source": "phone-voice",
            "duration": "1:35",
            "state": "filed",
            "targets": "arc:tray:" + "x" * 300,
            "note": transcript,
        }
        for i in range(20)
    ]
    [frame] = run(node, [{"state": state(recent=recent)}, {"layout": WIDTH}])
    rows = [n["name"] for n in frame["tree"] if n["role"] == 6 and "12:" in n["name"]]
    assert len(rows) == 20
    for i, name in enumerate(rows):
        assert f"12:{i:02d}, phone-voice, 1:35, filed" in name, name[-120:]


def test_record_stays_at_the_bottom_whatever_the_scroll(node):
    """The record bar and the hint labels are laid out apart from the
    content, in the dock: a group flagged to lie over the content, at the
    dock's origin and as tall as the dock's commands, whose commands hold
    the bar and the hint labels and none of the content's text; and the
    content ends with room for the dock, so its last row scrolls clear of
    it. Rejects a record control laid out in the content, which scrolls out
    of reach, and content held under the dock at the end of the scroll."""
    recent = [
        {"text": f"note {i}", "when": "12:00", "source": "text", "state": "open"}
        for i in range(20)
    ]
    [frame] = run(node, [{"state": state(recent=recent)}, {"layout": WIDTH}])
    content, dock = frame["content"], frame["dock"]
    assert content["height"] > HEIGHT + 700
    group = node_named(frame, "Capture")
    assert group["flags"] & 16  # over the content
    assert (group["x"], group["y"], group["w"], group["h"]) == (
        0,
        0,
        WIDTH,
        dock["height"],
    )
    tree = frame["tree"]
    docked = [n for n in tree if n["parent"] == tree.index(group)]
    assert {n["name"] for n in docked} >= {"Labels", "Start recording"}
    bar = node_named(frame, "Start recording")
    assert 0 <= dock["height"] - (bar["y"] + bar["h"]) <= 24
    drawn_bar = [
        c
        for c in dock["commands"]
        if c["kind"] == 1
        and (c["x"], c["y"], c["w"], c["h"]) == (bar["x"], bar["y"], bar["w"], bar["h"])
    ]
    assert drawn_bar
    assert not [
        c for c in dock["commands"] if c["kind"] == 3 and c["text"].startswith("note")
    ]
    last = max(c["y"] + c["h"] for c in content["commands"] if c["kind"] == 3)
    assert last <= content["height"] - dock["height"]


def test_text_is_measured_once(node):
    """After the first layout, laying the same state out again asks the
    host to measure no text, the cut long lines' widths included, and
    laying the dock out alone through a recording measures only the timer's
    text as each new second shows. Rejects measuring again on every layout,
    which every recording frame would pay for."""
    long = "and then we talked about the garden " * 8
    recent = [
        {"text": f"{i} {long}", "when": "12:00", "source": "voice", "state": "open"}
        for i in range(20)
    ]
    queue = [
        {"what": f"{i} {long}", "when": "12:01", "state": "ready"} for i in range(6)
    ]
    view = state(recent=recent, queue=queue)
    ticks = range(1000, 4000, 100)
    first, again, _recording, *docks = run(
        node,
        [{"state": view}, {"layout": WIDTH}, {"state": view}, {"layout": WIDTH}]
        + [{"state": {**view, "flags": 4, "started": 1000.0}}, {"layout": WIDTH}]
        + [step for at in ticks for step in ({"clock": at}, {"dock": True})],
    )
    assert first["measured"] > 0
    assert again["measured"] == 0
    seconds = len({(at - 1000) // 1000 for at in ticks})
    assert sum(record["measured"] for record in docks) <= seconds


def test_a_row_measures_each_of_its_lines_once(node):
    """A page of 20 recent rows, each with words of its own on a first line
    and a note longer than the screen is wide, asks the host to measure at
    most four texts a row more than the screen without them: each line is
    measured once, as one text. Rejects measuring a line word by word, or
    again by halves to cut it with an ellipsis, which made a shift of the
    list's window cost tens of milliseconds on the phone."""

    # Every word its own, so no row's measurements serve another's.
    def text(row, part):
        return " ".join(f"{part}{row}.{n}" for n in range(40))

    recent = [
        {
            "text": text(i, "a"),
            "when": "12:00",
            "source": "voice",
            "state": "open",
            "note": text(i, "b"),
        }
        for i in range(20)
    ]
    rows, empty = (
        run(node, [{"state": state(recent=shown)}, {"layout": WIDTH}])[0]["measured"]
        for shown in (recent, [])
    )
    assert rows - empty <= 4 * len(recent), (rows, empty)


def test_a_press_redraws_only_its_part(node):
    """kit_press answers the part a pressed control lies in: the dock for
    Record, a destination and Send, the content for a setting's choice, and
    the same part again as the pointer comes up; nothing when the press
    changes nothing. Rejects a press on the dock that lays the content out
    again."""
    records = run(
        node,
        [{"state": state()}, {"layout": WIDTH}]
        + [
            {"press": [name, down]}
            for name in ("Start recording", "arc", "Send", "Original")
            for down in (True, False)
        ]
        + [{"press": ["Recent", True]}],
    )
    shown = [record["shown"] for record in records[1:]]
    assert shown == [2, 2, 2, 2, 2, 2, 1, 1, 0]


def drawn_and_mirrored(record):
    """A layout's content and tree, as the host draws and mirrors them."""
    content = record["content"]
    return content["commands"], content["height"], record["tree"], record["fields"]


def test_kept_sections_lay_out_as_a_fresh_module_does(node):
    """Each state of a sequence, laid out after the ones before it, so that
    most sections are kept and moved, draws and mirrors exactly as the same
    state laid out by a module that never saw another: rows added above,
    removed, opened, loaded and folded, a queue appearing, the status, the
    theme, the width and the paging changing. Rejects a section kept when
    something it shows changed, and one moved to the wrong place or row."""
    long = "and then we talked about the garden " * 30

    def row(n, **changes):
        return {
            "id": f"item-{n}",
            "text": f"note {n}",
            "when": f"12:{n:02d}",
            "source": "voice",
            "state": "open",
            **changes,
        }

    rows = [row(n) for n in range(6)]
    queue = [{"what": "waiting", "when": "12:30", "state": "ready"}]
    states = [
        state(recent=rows),
        state(recent=[row(9)] + rows),
        state(recent=[row(9)] + rows, expanded=3, bodyState="loading"),
        state(recent=[row(9)] + rows, expanded=3, body=long, stamp="Sun 12:03"),
        state(recent=[row(9)] + rows, expanded=3, body=long.upper(), stamp="Sun 12:03"),
        state(
            recent=[row(9)] + rows[:2] + rows[3:], expanded=2, body=long, stamp="Sun"
        ),
        state(recent=[row(9)] + rows, queue=queue, status="Sent"),
        state(recent=[row(9)] + rows, queue=queue, flags=1 | 128),
        state(recent=[row(9, text="note 9, edited")] + rows, flags=128 | 256),
        state(recent=rows[::-1], picked=1),
        state(recent=[]),
    ]
    steps = []
    for n, s in enumerate(states):
        steps += [{"state": s}, {"layout": WIDTH if n != 7 else WIDTH - 40}]
    kept = run(node, steps)
    for n, s in enumerate(states):
        [fresh] = run(node, [{"state": s}, {"layout": WIDTH if n != 7 else WIDTH - 40}])
        assert drawn_and_mirrored(kept[n]) == drawn_and_mirrored(fresh), n


def test_a_change_only_the_dock_shows_leaves_the_content(node):
    """Picking a destination, starting a recording, and a press on Send
    change the dock and leave the content's commands and generation as they
    were; a recent row's text and a setting chosen lay the content out again.
    The content laid out with the destination picked from the start is the
    same. Rejects laying the content out again for a change it does not
    show, and keeping content a change it shows."""
    recent = [{"text": "a note", "when": "12:00", "source": "voice", "state": "open"}]
    view = state(recent=recent)
    records = run(
        node,
        [{"state": view}, {"layout": WIDTH}]
        + [{"state": {**view, "picked": 1}}, {"layout": WIDTH}]
        + [
            {"state": {**view, "picked": 1, "flags": 4, "started": 1.0}},
            {"layout": WIDTH},
        ]
        + [
            {"state": {**view, "recent": [{**recent[0], "text": "another"}]}},
            {"layout": WIDTH},
        ]
        + [
            {
                "state": {
                    **view,
                    "recent": [{**recent[0], "text": "another"}],
                    "modes": 2,
                }
            },
            {"layout": WIDTH},
        ]
        + [{"press": ["Send", True]}, {"layout": WIDTH}],
    )
    first, picked, recording, edited, settings, _, pressed = records
    generations = [r["content"]["generation"] for r in (first, picked, recording)]
    assert generations == [first["content"]["generation"]] * 3
    assert picked["dock"]["commands"] != first["dock"]["commands"]
    assert recording["dock"]["commands"] != picked["dock"]["commands"]
    assert edited["content"]["generation"] > recording["content"]["generation"]
    assert settings["content"]["generation"] > edited["content"]["generation"]
    assert pressed["content"]["generation"] == settings["content"]["generation"]
    [fresh] = run(node, [{"state": state(recent=recent, picked=1)}, {"layout": WIDTH}])
    assert fresh["content"]["commands"] == first["content"]["commands"]


def simulate(node, fps, until):
    """A recording run at FPS frames a second until UNTIL ms after its start,
    the level changing every 400 ms, the dock laid out alone each frame; its
    last frame, drawn at UNTIL, with the tree of its layout."""
    start, steps, at = 1000.0, [], 0.0

    def level(t):
        return (int(t // 400) % 5) / 4

    steps += [{"state": state(flags=4, started=start)}, {"layout": WIDTH}]
    while at < until:
        steps += [{"clock": start + at}, {"level": level(at)}, {"dock": True}]
        at += 1000 / fps
    steps += [{"clock": start + until}, {"level": level(until)}, {"dock": True}]
    records = run(node, steps)
    return {**records[-1], "tree": records[0]["tree"]}


def test_the_timer_and_meter_follow_real_time_not_frames(node):
    """Under a stubbed clock, the same 5.25 s of recording reads the same
    time, and draws the same meter, at 30 and at 120 frames a second.
    Rejects time counted in frames."""
    slow, fast = simulate(node, 30, 5250), simulate(node, 120, 5250)
    bar = node_named(slow, "Stop recording")
    clocks = [
        [
            c["text"]
            for c in f["dock"]["commands"]
            if c["kind"] == 3 and CLOCK.match(c["text"])
        ]
        for f in (slow, fast)
    ]
    assert clocks == [["0:05"], ["0:05"]]
    assert [(c["x"], c["h"]) for c in meter_bars(slow, bar)] == [
        (c["x"], c["h"]) for c in meter_bars(fast, bar)
    ]


def leb(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, at


def wasm_interface(data):
    """The module's imports as {(module, name)} and exports as {name}."""
    assert data[:8] == b"\0asm\1\0\0\0"
    at, imports, exports = 8, set(), set()

    def name(at):
        length, at = leb(data, at)
        return data[at : at + length].decode(), at + length

    while at < len(data):
        section, size = data[at], 0
        size, at = leb(data, at + 1)
        end = at + size
        if section in (2, 7):
            count, cursor = leb(data, at)
            for _ in range(count):
                if section == 2:
                    module, cursor = name(cursor)
                    field, cursor = name(cursor)
                    kind = data[cursor]
                    assert kind == 0, f"{module}.{field} is not a function"
                    _, cursor = leb(data, cursor + 1)
                    imports.add((module, field))
                else:
                    field, cursor = name(cursor)
                    _, cursor = leb(data, cursor + 1)
                    exports.add(field)
        at = end
    return imports, exports


def test_the_module_fits_its_budget_and_imports_only_the_contract():
    """tray.wasm is at most 150 KB, imports exactly the functions kit.h
    declares with KIT_IMPORT, and exports exactly kit.h's kit_ functions
    and its memory. Rejects a stray libc or WASI dependency and an export
    the contract does not describe."""
    data = WASM.read_bytes()
    assert len(data) <= BUDGET, len(data)
    header = KIT_H.read_text()
    declared = {
        ("kit", n) for n in re.findall(r"^KIT_IMPORT\((\w+)\)", header, re.MULTILINE)
    }
    assert declared == {
        ("kit", "measure_text"),
        ("kit", "line_height"),
        ("kit", "now_ms"),
    }
    contract = set(re.findall(r"^[^/*\n].*?\b(kit_\w+)\(", header, re.MULTILINE))
    imports, exports = wasm_interface(data)
    assert imports == declared
    assert exports == contract | {"memory"}


APPEARANCES = {"light": 0, "dark": 1, "black": 1 | 8192}  # their kit_flags


def palettes(node):
    """The module's colours in each appearance, as {appearance: {role:
    "#rrggbb"}}, by kit_color's order, None for one that is clear."""
    roles = [
        "paper",
        "slip",
        "ink",
        "quiet",
        "steel",
        "on-steel",
        "tally",
        "on-tally",
        "amber",
        "canary",
        "rule",
        "focus",
        "selection",
        "on-amber",
        "key",
        "copper",
    ]
    records = run(
        node,
        [
            step
            for flags in APPEARANCES.values()
            for step in ({"state": state(flags=flags)}, {"layout": WIDTH})
        ],
    )
    return {
        name: {
            role: f"#{c >> 8:06x}" if c & 0xFF else None
            for role, c in zip(roles, r["palette"])
        }
        for name, r in zip(APPEARANCES, records)
    }


def test_the_page_chrome_takes_the_module_palette(node):
    """The theme colour index.html sets before the first paint, its
    starting value, the stand-in colours app.css gives each appearance, the
    manifest's theme and background colours and the icons' ground are the
    module's own: paper for each appearance, the light paper where a colour
    cannot follow the setting, and the light steel. Rejects browser chrome
    left in an old palette, or one an appearance's skin row disagrees
    with."""
    skin = palettes(node)
    page = (PHONE / "index.html").read_text()
    assert f'<meta name="theme-color" content="{skin["light"]["paper"]}">' in page
    papers = ", ".join(f'{name}: "{skin[name]["paper"]}"' for name in APPEARANCES)
    assert f"{{{papers}}}" in page
    css = (PHONE / "app.css").read_text()
    blocks = {
        "light": css.split(":root {", 1)[1],
        "dark": css.split(':root[data-appearance="black"] {', 1)[1],
        "black": css.split(':root[data-appearance="black"] {', 2)[2],
    }
    for name, block in blocks.items():
        declared = dict(
            re.findall(r"--([\w-]+): (#[0-9a-f]{6});", block.split("}", 1)[0])
        )
        assert declared, name
        for role, value in declared.items():
            assert skin[name][role] == value, (name, role)
    manifest = json.loads((PHONE / "manifest.webmanifest").read_text())
    light = skin["light"]
    assert manifest["theme_color"] == manifest["background_color"] == light["paper"]
    icons = (ROOT / "scripts" / "phone_icons.py").read_text()
    red, green, blue = (int(light["steel"][i : i + 2], 16) for i in (1, 3, 5))
    assert f"STEEL = (0x{red:02X}, 0x{green:02X}, 0x{blue:02X})" in icons


def test_git_keeps_no_built_module():
    """In a Git checkout, tray.wasm is ignored and untracked, a build
    product of phone/build.sh. Rejects a committed module, which every
    change to the C sources would have to rebuild and commit by hand."""
    git = shutil.which("git")
    module = "src/tray/phone/tray.wasm"
    inside = git and subprocess.run(
        [git, "-C", str(ROOT), "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
    )
    if not inside or Path(inside.stdout.strip()).resolve() != ROOT.resolve():
        pytest.skip("not a Git checkout of tray")
    listed = subprocess.run(
        [git, "-C", str(ROOT), "ls-files", "--", module],
        check=True,
        capture_output=True,
        text=True,
    )
    assert listed.stdout == ""
    ignored = subprocess.run(
        [git, "-C", str(ROOT), "check-ignore", "--no-index", "--quiet", module],
        check=False,
    )
    assert ignored.returncode == 0


def long_rows(count):
    transcript = "and then we talked about the garden " * 60
    return [
        {
            "text": transcript,
            "when": f"12:{i:02d}",
            "source": "voice",
            "duration": "1:35",
            "state": "filed",
            "targets": "arc:tray:" + "x" * 300,
            "note": transcript,
        }
        for i in range(count)
    ]


def drawn_text(frame):
    return " ".join(c["text"] for c in frame["content"]["commands"] if c["kind"] == 3)


def test_a_full_list_and_an_opened_note_fit_the_state_block(node):
    """A hundred recent rows with long transcripts, targets and notes, one
    of them opened on a 10 KB note, lay out without error: every row keeps
    its details, the opened note is read and drawn whole, and a note past
    its 16 KB allowance is cut there and says so. Rejects pool exhaustion
    by the rows' free text and an opened note cut to a line."""
    sentences = [
        f"Sentence {n} of the long walk through the garden." for n in range(220)
    ]
    body = " ".join(sentences)
    assert 10_000 < len(body.encode()) < 16_384
    recent = long_rows(100)
    view = state(recent=recent, expanded=0, body=body, stamp="Sun, Nov 8, 12:00 PM")
    [frame] = run(node, [{"state": view}, {"layout": WIDTH}])
    rows = [n for n in frame["tree"] if n["role"] == 6]
    assert len(rows) == 100
    for i, row in enumerate(rows):
        when = "Sun, Nov 8, 12:00 PM" if i == 0 else f"12:{i:02d}"
        assert row["name"].startswith(f"{when}, voice, 1:35, filed, to arc:tray:x")
    [text] = [n for n in frame["tree"] if n["role"] == 7 and n["name"] == body]
    assert text["h"] > 24 * 100
    drawn = drawn_text(frame)
    assert sentences[0] in drawn and sentences[-1] in drawn
    assert "too long" not in drawn

    huge = body + " " + "x" * 8000
    [cut] = run(
        node,
        [
            {"state": {**view, "body": huge}},
            {"layout": WIDTH},
        ],
    )
    [shown] = [
        n["name"] for n in cut["tree"] if n["role"] == 7 and "Sentence" in n["name"]
    ]
    assert len(shown.encode()) > 12_000 and huge.startswith(shown)
    assert len(shown.encode()) <= 16_384
    assert "(the rest is too long to show here)" in drawn_text(cut)


def test_a_recent_row_is_a_disclosure_named_by_its_first_line(node):
    """Each recent row is a button named by its first line, collapsed, whose
    activation names the expand action and its row; the opened row's button
    is expanded and its text node says (loading) until the body arrives.
    After the rows, Show older items appears only while more may follow.
    Rejects rows a screen reader cannot open and a silent wait."""
    recent = [
        {"text": f"note {i}", "when": "12:00", "source": "text", "state": "open"}
        for i in range(3)
    ]
    folded, opened, ended = run(
        node,
        [
            {"state": state(recent=recent, flags=128)},
            {"layout": WIDTH},
            {"state": state(recent=recent, expanded=1, bodyState="loading")},
            {"layout": WIDTH},
            {"state": state(recent=recent, flags=128 | 256)},
            {"layout": WIDTH},
        ],
    )
    buttons = [
        n for n in folded["tree"] if n["role"] == 2 and n["name"].startswith("note")
    ]
    assert [b["name"] for b in buttons] == ["note 0", "note 1", "note 2"]
    assert all(b["flags"] & 4 and b["h"] >= 48 for b in buttons)
    assert node_named(folded, "Show older items")["h"] >= 48
    note = node_named(opened, "note 1")
    assert note["flags"] & 2
    assert node_named(opened, "(loading)")["role"] == 7
    assert not [n for n in opened["tree"] if n["name"] == "Show older items"]
    assert node_named(ended, "Loading older items")["flags"] & 8


def test_a_photo_is_an_image_command_whose_hash_follows_its_handle(node):
    """The composer's photos are image commands naming their thumbnails'
    handles, drawn square in the order they joined, and the tools are icon
    commands; a photo whose thumbnail changes handle changes its command's
    hash, and so the dock's drawing, while the icons' stay. Rejects
    thumbnails the dock keeps after their image changed."""
    photos = [{"kind": "image", "image": 7}, {"kind": "image", "image": 8}]
    first, second = run(
        node,
        [
            {"state": state(attachments=photos)},
            {"layout": WIDTH},
            {"state": state(attachments=[photos[0], {"kind": "image", "image": 9}])},
            {"layout": WIDTH},
        ],
    )
    images = [c for c in first["dock"]["commands"] if c["kind"] == 7]
    assert [c["image"] for c in images] == [7, 8]
    assert all(c["w"] == c["h"] == 48 for c in images)
    icons = [c["icon"] for c in first["dock"]["commands"] if c["kind"] == 6]
    assert {1, 2, 3, 4} <= set(icons)  # link, photo, camera, remove

    def drawn_images(record):
        return [c for c in record["dock"]["commands"] if c["kind"] == 7]

    kept, changed = (c["hash"] for c in drawn_images(first))
    assert [c["image"] for c in drawn_images(second)] == [7, 9]
    now_kept, now_changed = (c["hash"] for c in drawn_images(second))
    assert now_kept == kept and now_changed != changed
    icon_hashes = [
        [c["hash"] for c in r["dock"]["commands"] if c["kind"] == 6]
        for r in (first, second)
    ]
    assert icon_hashes[0] == icon_hashes[1]


def texts_in(commands, box=None):
    return [
        c["text"]
        for c in commands
        if c["kind"] == 3 and (box is None or inside(c, box))
    ]


def test_the_waiting_heading_shows_only_while_something_waits(node):
    """With nothing waiting the content says nothing about the queue and
    the note field keeps its place over the dock's foot when captures come
    to wait; the queue then lies under its heading, "Waiting to upload", and
    a failed capture adds the notice above the dock. Rejects a "waiting"
    line in the default state, and a queue whose coming moves the note
    field."""
    ready = {"what": "buy oat milk", "when": "12:01", "state": "ready"}
    refused = {"what": "x", "when": "12:03", "state": "refused", "error": "too large"}
    idle, one, trouble = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {"state": state(queue=[ready])},
            {"layout": WIDTH},
            {"state": state(queue=[ready, refused])},
            {"layout": WIDTH},
        ],
    )
    said = texts_in(idle["content"]["commands"]) + [n["name"] for n in idle["tree"]]
    assert not [t for t in said if "waiting" in t.lower()], said
    feet = {r["dock"]["height"] - r["fields"][0][1] for r in (idle, one, trouble)}
    assert len(feet) == 1, feet
    assert "Waiting to upload" in texts_in(one["content"]["commands"])
    assert node_named(one, "Waiting to upload", role=4)
    assert not [n for n in one["tree"] if "not sent" in n["name"]]
    said = "1 note cannot be sent. Open it to discard it"
    assert node_named(trouble, said)["role"] == 7


def test_record_leaves_the_destination_to_its_chip(node):
    """With a destination picked, Record's button says Record, and "into
    the note" while Link is on, but not the destination, which its picked
    chip shows; Record's name leaves it out too. Rejects a label that
    repeats the chip."""
    plain, linked = run(
        node,
        [
            {"state": state(picked=0)},
            {"layout": WIDTH},
            {"state": state(picked=0, modes=1)},
            {"layout": WIDTH},
        ],
    )
    record = node_named(plain, "Start recording")
    texts = texts_in(plain["dock"]["commands"], record)
    assert texts == ["Record"], texts
    record = node_named(linked, "Start recording into the note")
    texts = texts_in(linked["dock"]["commands"], record)
    assert texts == ["Record", "into the note"], texts
    assert node_named(linked, "arc")["flags"] & 1  # the chip shows it picked
