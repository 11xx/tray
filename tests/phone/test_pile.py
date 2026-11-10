"""The pile: Recent's head and its count, the captures waiting to upload as
slips, the recent notes by day, the empty tray, the notice slot above the
dock, a test copy's band and the destinations' row that scrolls sideways,
under node with stub imports, and in the page."""

import base64
import json

import pytest
from conftest import control, mirrored_text
from test_frames import emulate, frames
from test_kit import WIDTH, inside, node_named, run, state, texts_in

LOADED = 32  # kit_flags
OFFLINE = 64
SHOW_HANDLED = 1024
DAY, AFTER_ROW = 1, 2  # kit_row_marks
HEADING, TEXT, LIST, ITEM, GROUP = 4, 7, 5, 6, 1  # kit_role
SCROLLS = 128  # kit_node_flags
RECT, CLIP, ICON = 1, 4, 6  # kit_command_kind
TRAY = 8  # kit_icon
AMBER, TALLY, CANARY, STEEL, QUIET, INK = (
    0x8A5300FF,
    0xC3301FFF,
    0xE9C62EFF,
    0x1D6A51FF,
    0x51625AFF,
    0x15241DFF,
)
LONG = "Pick up the seed trays from the shed and ask about the frost cloth"
LABEL = "Test copy: notes here are not kept"


def row(text, when, day, marks=0, **rest):
    return {
        "text": text,
        "when": when,
        "day": day,
        "marks": marks,
        "state": "open",
        **rest,
    }


def edge_colour(frame, box):
    """The colour of the 4 px edge down the left of BOX."""
    [edge] = [
        c
        for c in frame["content"]["commands"]
        if c["kind"] == RECT
        and c["w"] == 4
        and abs(c["x"] - box["x"]) < 0.5
        and abs(c["y"] - box["y"]) < 0.5
    ]
    return edge["color"]


def drawn(frame, text, part="content"):
    [found] = [
        c for c in frame[part]["commands"] if c["kind"] == 3 and c["text"] == text
    ]
    return found


def test_rows_lie_by_day_with_their_time_alone(node):
    """Each day's first row carries the day's heading, a heading in the
    mirror, and every row's meta line its time alone. An open note is a
    slip with the open edge whose text keeps one line when it fits and two,
    cut, when not, and its meta line has no "open"; a handled row lies
    flat with its state's edge, its state word in bold ink at the meta
    line's end and where it went on a line of its own. A recording waiting
    for its transcript reads "Transcribing", one whose transcription failed
    "Recording, not transcribed", in quiet. Rejects the "open" word on
    every row, rows that carry their date, a one-line text given two lines
    and the placeholders in brackets."""
    recent = [
        row("call the supplier", "4:03 PM", "Today", DAY, source="cli"),
        row(
            LONG + " while I am there", "3:47 PM", "Today", source="text", hint="garden"
        ),
        row(
            "", "3:31 PM", "Today", recordings=1, duration="0:42", transcript="pending"
        ),
        row(
            "the ferns need repotting",
            "9:33 AM",
            "Yesterday",
            DAY | AFTER_ROW,
            source="emacs",
            state="filed",
            targets="karst:garden:ferns",
        ),
        row(
            "",
            "8:12 AM",
            "Yesterday",
            recordings=1,
            duration="1:35",
            transcript="failed",
        ),
        row(
            "look at the share sheet",
            "Nov 7",
            "Sat, Nov 7",
            DAY,
            state="discarded",
            note="sent already",
        ),
    ]
    [frame] = run(
        node,
        [{"state": state(flags=LOADED, recent=recent, openCount=4)}, {"layout": WIDTH}],
    )
    texts = texts_in(frame["content"]["commands"])
    for day in ("Today", "Yesterday", "Sat, Nov 7"):
        assert node_named(frame, day, role=HEADING)
    assert texts.count("Today") == 1 and texts.count("Yesterday") == 1
    assert "open" not in texts
    assert "4:03 PM" in texts and not [t for t in texts if "Today" in t and "PM" in t]
    assert "Transcribing" in texts and "Recording, not transcribed" in texts
    assert drawn(frame, "Transcribing")["color"] == QUIET
    assert not [t for t in texts if t.startswith("(")]

    short = node_named(frame, "call the supplier", role=2)
    long = node_named(frame, LONG + " while I am there", role=2)
    filed = node_named(frame, "the ferns need repotting", role=2)
    assert short["h"] == 72 and long["h"] == 96 and filed["h"] == 94
    assert drawn(frame, "call the supplier")["cut"] == 0
    assert drawn(frame, LONG + " while I am there")["cut"] == 2
    assert edge_colour(frame, short) == CANARY and edge_colour(frame, filed) == STEEL
    word = drawn(frame, "filed")
    assert word["weight"] == 700 and word["color"] == INK
    where = drawn(frame, "to karst:garden:ferns")
    assert where["y"] >= word["y"] + word["h"] and inside(where, filed)
    assert (
        edge_colour(frame, node_named(frame, "look at the share sheet", role=2))
        == QUIET
    )
    yesterday = node_named(frame, "Yesterday", role=HEADING)
    today = node_named(frame, "Today", role=HEADING)
    assert yesterday["h"] == today["h"] + 10  # it follows a row
    said = [n["name"] for n in frame["tree"] if n["role"] == ITEM]
    assert said[0].startswith("Today, 4:03 PM, cli"), said[0]


def test_the_head_counts_the_open_notes(node):
    """Recent's head says how many notes are open, from the service's
    count, beside the heading, as text a screen reader hears; with none
    open, or before the list loads, it says no count. Rejects a count of
    the rows held, and a "0 open"."""
    recent = [row("a note", "4:03 PM", "Today", DAY)]
    counted, none, loading = run(
        node,
        [
            {"state": state(flags=LOADED, recent=recent, openCount=27)},
            {"layout": WIDTH},
            {"state": state(flags=LOADED, recent=[], openCount=0)},
            {"layout": WIDTH},
            {"state": state(recent=[], openCount=3)},
            {"layout": WIDTH},
        ],
    )
    assert node_named(counted, "27 open")["role"] == TEXT
    assert "27 open" in texts_in(counted["content"]["commands"])
    assert node_named(counted, "Recent", role=HEADING)
    for frame in (none, loading):
        assert not [n for n in frame["tree"] if n["name"].endswith(" open")]


def test_the_queue_lies_as_slips_with_their_words(node):
    """Captures waiting to upload are slips under "Waiting to upload", a
    heading and a list in the mirror: amber edged with "waiting" or
    "sending", tally edged with "failed", each with its state word alone
    and no button: a failed slip is itself the control that opens it. A
    recording alone shows its length as its text. Rejects a recording's
    slip with an empty line, a failed slip told from a waiting one by its
    words alone, and a reason or a Discard on the row."""
    queue = [
        {"what": "Measure the gap", "when": "4:08 PM", "state": "ready", "photos": 2},
        {
            "voice": True,
            "duration": 31,
            "when": "4:10 PM",
            "state": "sending",
            "hint": "arc",
        },
        {
            "what": "Ask the surveyor",
            "when": "4:12 PM",
            "state": "refused",
            "error": "The note is too large for the service.",
        },
    ]
    [frame] = run(
        node, [{"state": state(flags=LOADED, queue=queue)}, {"layout": WIDTH}]
    )
    assert node_named(frame, "Waiting to upload", role=HEADING)
    assert node_named(frame, "Waiting to upload", role=LIST)
    items = [n for n in frame["tree"] if n["role"] == ITEM]
    assert [n["name"] for n in items] == [
        "Measure the gap, 4:08 PM, waiting",
        "Recording 0:31, 4:10 PM, for arc, sending",
        "Ask the surveyor, 4:12 PM, failed",
    ]
    for item, colour, word in zip(
        items, (AMBER, AMBER, TALLY), ("waiting", "sending", "failed")
    ):
        assert edge_colour(frame, item) == colour
        assert word in texts_in(frame["content"]["commands"], item)
        assert drawn(frame, word)["color"] == colour
    assert "Recording 0:31" in texts_in(frame["content"]["commands"], items[1])
    assert "The note is too large for the service." not in texts_in(
        frame["content"]["commands"]
    )
    held = [frame["tree"].index(item) for item in items]
    controls = [n["name"] for n in frame["tree"] if n["parent"] in held]
    assert controls == ["Ask the surveyor"]


def test_the_empty_tray_with_handled_off_and_on(node):
    """With nothing open and nothing waiting, Handled off shows the empty
    tray, "Nothing waiting" as a heading and what to do and what Handled
    shows; Handled on over handled notes shows one quiet line above them,
    and with no notes at all says there are none. Rejects the old "No open
    notes" and an empty tray shown over notes still waiting to upload."""
    handled = [
        row("filed one", "9:33 AM", "Today", DAY, state="filed", targets="arc:x")
    ]
    ready = {"what": "on its way", "when": "4:08 PM", "state": "ready"}
    off, on, none, queued = run(
        node,
        [
            {"state": state(flags=LOADED, recent=[])},
            {"layout": WIDTH},
            {"state": state(flags=LOADED | SHOW_HANDLED, recent=handled)},
            {"layout": WIDTH},
            {"state": state(flags=LOADED | SHOW_HANDLED, recent=[])},
            {"layout": WIDTH},
            {"state": state(flags=LOADED, recent=[], queue=[ready])},
            {"layout": WIDTH},
        ],
    )
    trays = [
        c for c in off["content"]["commands"] if c["kind"] == ICON and c["icon"] == TRAY
    ]
    assert len(trays) == 1 and trays[0]["w"] > 48
    assert node_named(off, "Nothing waiting", role=HEADING)
    said = node_named(
        off,
        "Record or type a note. It waits here until it is filed. "
        "Handled shows notes already filed, done or discarded.",
    )
    assert said["role"] == TEXT
    assert not [t for t in texts_in(off["content"]["commands"]) if "No open" in t]

    line = node_named(on, "Nothing waiting", role=TEXT)
    assert line["y"] < node_named(on, "filed one", role=2)["y"]
    assert [
        c["w"]
        for c in on["content"]["commands"]
        if c["kind"] == ICON and c["icon"] == TRAY
    ] == [24]
    assert "No notes yet." in texts_in(none["content"]["commands"])
    assert "Nothing waiting" not in texts_in(queued["content"]["commands"])


def test_one_notice_at_a_time_above_the_dock(node):
    """Over the dock lies one notice: while any capture has failed, a tally
    one counting them with one Retry, however offline the phone is; else,
    offline, a 40 px ink one with no button; else none. It grows the dock
    upward and moves nothing in it. Rejects two notices at once, offline
    over failed, and a notice that pushes Record."""
    failed = {
        "what": "x",
        "when": "4:12 PM",
        "state": "failed",
        "error": "The service is busy.",
    }
    ready = {"what": "y", "when": "4:13 PM", "state": "ready"}
    calm, offline, one, two = run(
        node,
        [
            {"state": state(flags=LOADED, queue=[ready])},
            {"layout": WIDTH},
            {"state": state(flags=LOADED | OFFLINE, queue=[ready])},
            {"layout": WIDTH},
            {"state": state(flags=LOADED | OFFLINE, queue=[failed, ready])},
            {"layout": WIDTH},
            {
                "state": state(
                    flags=LOADED, queue=[failed, {**failed, "state": "failed"}]
                )
            },
            {"layout": WIDTH},
        ],
    )

    def record_from_foot(frame):
        record = node_named(frame, "Start recording")
        return frame["dock"]["height"] - record["y"]

    assert not [
        n for n in calm["tree"] if n["name"] in ("Retry",) or "not sent" in n["name"]
    ]
    said = node_named(offline, "Offline. Notes wait on this phone.")
    assert said["role"] == TEXT and said["h"] == 40
    assert offline["dock"]["height"] == calm["dock"]["height"] + 49
    assert not [n for n in offline["tree"] if n["name"] == "Retry"]
    assert node_named(one, "1 note not sent. Tap Retry to send it")["h"] == 64
    assert not [n for n in one["tree"] if n["name"].startswith("Offline")]
    assert node_named(one, "Retry")["role"] == 2
    assert one["dock"]["height"] == calm["dock"]["height"] + 73
    assert "2 notes not sent" in texts_in(two["dock"]["commands"])
    assert "Tap Retry to send them" in texts_in(two["dock"]["commands"])
    assert {record_from_foot(f) for f in (calm, offline, one, two)} == {
        record_from_foot(calm)
    }


def test_a_test_copy_shows_its_band_and_says_so_on_record(node):
    """With an instance label the dock's top edge is a 40 px amber band
    with the label in bold on one line, cut with an ellipsis when too long,
    and Record reads "Record" over "into the test copy", named so; without
    one there is no band. Rejects a band a real service shows, a label that
    wraps, and a band that moves Record."""
    long = LABEL + ", and every note sent here is thrown away at the end of the day"
    real, copy, cut = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {"state": state(label=LABEL)},
            {"layout": WIDTH},
            {"state": state(label=long)},
            {"layout": WIDTH},
        ],
    )
    assert node_named(real, "Start recording")
    assert not [
        c for c in real["dock"]["commands"] if c["kind"] == RECT and c["color"] == AMBER
    ]
    band = node_named(copy, LABEL)
    assert band["role"] == TEXT and band["h"] == 40 and band["y"] == 0
    [fill] = [
        c for c in copy["dock"]["commands"] if c["kind"] == RECT and c["color"] == AMBER
    ]
    assert fill["h"] == 40 and fill["w"] == WIDTH
    label = drawn(copy, LABEL, "dock")
    assert label["weight"] == 700 and label["color"] == 0xFFFFFFFF
    record = node_named(copy, "Start recording into the test copy")
    assert texts_in(copy["dock"]["commands"], record) == [
        "Record",
        "into the test copy",
    ]
    [shown] = [
        c
        for c in cut["dock"]["commands"]
        if c["kind"] == 3 and c["text"].startswith(LABEL) and long.startswith(c["text"])
    ]
    assert shown["cut"] == 1 and shown["h"] <= 24 and shown["x"] + shown["w"] <= WIDTH
    plain = node_named(real, "Start recording")
    assert copy["dock"]["height"] - record["y"] == real["dock"]["height"] - plain["y"]


def test_the_destinations_lie_on_one_row_that_scrolls(node):
    """However many hint labels there are, they lie on one row in their
    order, Add first, the row running past the screen's edge, in a group
    the mirror scrolls sideways and a clip the drawing scrolls; picking one
    moves none. Rejects a row that wraps, which grows the dock, and one
    that reorders as a label is picked."""
    names = ["garden", "arc", "karst", "writing", "household", "errands", "reading"]
    few, many, picked = run(
        node,
        [
            {"state": state()},
            {"layout": WIDTH},
            {"state": state(destinations=names)},
            {"layout": WIDTH},
            {"state": state(destinations=names, picked=4)},
            {"layout": WIDTH},
        ],
    )
    assert many["dock"]["height"] == few["dock"]["height"]
    for frame in (many, picked):
        chips = [node_named(frame, name) for name in names]
        assert len({c["y"] for c in chips}) == 1
        assert [c["x"] for c in chips] == sorted(c["x"] for c in chips)
        assert chips[-1]["x"] + chips[-1]["w"] > WIDTH
        add = node_named(frame, "Add a label")
        assert (add["y"], add["x"]) == (chips[0]["y"], 20) and add["x"] < chips[0]["x"]
    group = node_named(many, "Labels")
    assert group["role"] == GROUP and group["flags"] & SCROLLS
    assert (group["x"], group["x"] + group["w"]) == (
        8,
        WIDTH,
    )  # the dock's padding to the edge
    clips = [c for c in many["dock"]["commands"] if c["kind"] == CLIP and c["scrolls"]]
    assert len(clips) == 1 and (clips[0]["x"], clips[0]["w"]) == (8, WIDTH - 8)


# In the page


def mirrored(p, text):
    return p.browser.evaluate(f"{mirrored_text()}.includes({json.dumps(text)})")


def test_the_page_counts_the_open_notes_from_the_service(phone):
    """The page shows the service's count of open notes beside Recent, the
    whole store's, and follows it as notes are triaged. Rejects a count of
    the rows the page holds."""
    p = phone()
    ids = [p.note(f"note {n}")[0]["id"] for n in range(23)]
    p.store.triage(ids[0], state="filed", targets=["arc:x"])
    p.open()
    p.browser.wait_for(f"{mirrored_text()}.includes('22 open')", what="the count")
    p.store.triage(ids[1], state="done")
    p.browser.wait_for(
        f"{mirrored_text()}.includes('21 open')", what="the count to follow"
    )


@pytest.mark.parametrize("label", [LABEL, None], ids=["test-copy", "real"])
def test_a_test_copy_shows_its_band(phone, label):
    """A service with an instance label has the page show it as a band and
    Record say it records into the test copy; one without shows neither.
    Rejects a label the page never shows, and a band on a real service."""
    p = phone(instance_label=label)
    p.open()
    record = "Start recording into the test copy" if label else "Start recording"
    p.browser.wait_for(f"!!{control(record)}", what="Record")
    assert mirrored(p, LABEL) == (label is not None)


FAIL = """(async () => {
  const q = await import('/queue.js');
  const {mintId} = await import('/id.js');
  for (const text of ['first not sent', 'second not sent']) {
    const created = new Date();
    const id = mintId(created);
    await q.addNote({id, text, created: created.toISOString()});
    await q.update(id, {state: 'refused', error: 'refused once'});
  }
})()"""


def test_retry_sends_every_failed_note_and_the_notice_leaves(phone):
    """Failed captures raise one notice above the dock; its one Retry sends
    every one of them again, and once none has failed the notice leaves.
    Rejects a Retry for one entry, and a notice that outlives its cause."""
    p = phone()
    p.open()
    p.browser.evaluate(FAIL)
    p.browser.wait_for(
        f"{mirrored_text()}.includes('2 notes not sent. Tap Retry to send them')",
        what="the notice",
    )
    p.press("Retry")
    texts = {p.store.first_line(item) for item in p.wait_items(2)}
    assert texts == {"first not sent", "second not sent"}
    p.browser.wait_for(
        f"!{mirrored_text()}.some((t) => t?.includes('not sent'))",
        what="the notice to leave",
    )
    assert p.queue() == []


DOCK_ROW = {"x": 0, "y": 0, "width": 412, "height": 48, "scale": 1}


def test_the_destinations_row_scrolls_under_a_finger(phone):
    """The destinations' row scrolls sideways in the page: its group is a
    scroller wider inside than out, the drawing follows its scroll, and a
    pill scrolled into view takes its tap. Rejects a row that wraps or
    cannot be scrolled, and a drawing that stays put while the controls
    move."""
    names = ["garden", "arc", "karst", "writing", "household", "errands", "reading"]
    p = phone(hints=names)
    emulate(p)
    p.open()
    row = "document.querySelector('#tree .scrolls')"
    p.browser.wait_for(
        f"{row}?.scrollWidth > {row}.clientWidth + 100", what="the row past the edge"
    )
    box = p.browser.evaluate(
        f"(() => {{ const b = {row}.getBoundingClientRect(); return [b.x, b.y]; }})()"
    )
    clip = {**DOCK_ROW, "y": box[1]}

    def shot():
        frames(p)
        data = p.browser.call(
            "Page.captureScreenshot", {"format": "png", "clip": clip}
        )["data"]
        return base64.b64decode(data)

    before = shot()
    p.browser.evaluate(f"{row}.scrollLeft = {row}.scrollWidth")
    p.browser.wait_for(f"{row}.scrollLeft > 100", what="the scroll")
    assert shot() != before
    p.press("reading")
    p.browser.wait_for(
        f"{control('reading')}.getAttribute('aria-pressed') === 'true'", what="the pick"
    )
    order = p.browser.evaluate(
        f"[...{row}.querySelectorAll('button[aria-pressed]')].map((b) => b.textContent)"
    )
    assert order == names


def test_open_slips_say_open_while_handled_is_on(node):
    """With Handled on, an open slip says "open" at the right end of its
    meta line, in bold ink, as a handled row says its state, so the mixed
    rows tell apart; with Handled off, where every row is open, it does
    not. Rejects open slips with no state word among handled rows."""
    recent = [
        row("an open one", "4:03 PM", "Today", DAY, source="text"),
        row("a filed one", "3:47 PM", "Today", state="filed", source="cli"),
    ]
    on, off = run(
        node,
        [
            {"state": state(flags=LOADED | SHOW_HANDLED, recent=recent)},
            {"layout": WIDTH},
            {"state": state(flags=LOADED, recent=recent[:1])},
            {"layout": WIDTH},
        ],
    )
    slip = node_named(on, "an open one", role=2)
    [word] = [
        c
        for c in on["content"]["commands"]
        if c["kind"] == 3 and c["text"] == "open" and inside(c, slip)
    ]
    assert (word["weight"], word["color"]) == (700, INK)
    assert abs(word["x"] + word["w"] - (slip["x"] + slip["w"] - 12)) < 0.5
    assert "open" not in texts_in(off["content"]["commands"])


def test_the_pile_starts_4_under_its_head(node):
    """What lies under Recent's head starts 4 px under it: the queue's
    heading, a full 28 px heading, puts the first slip at 92 px, and the
    empty blocks lie 4 px lower than the head's foot; a day's heading after
    the queue's last slip puts the next slip 38 px under it, as after any
    slip. Rejects the 4 px kept under the whole head instead, which lifts
    the queue and the empty blocks and parts the queue from the day after
    it."""
    queue = [
        {"what": "one", "when": "4:08 PM", "state": "ready"},
        {"what": "two", "when": "4:09 PM", "state": "ready"},
    ]
    recent = [row("a note", "3:47 PM", "Today", DAY, source="text")]
    queued, empty = run(
        node,
        [
            {"state": state(flags=LOADED, queue=queue, recent=recent)},
            {"layout": WIDTH},
            {"state": state(flags=LOADED, recent=[])},
            {"layout": WIDTH},
        ],
    )
    heading = node_named(queued, "Waiting to upload", role=HEADING)
    first, last = (
        node_named(queued, f"{w}, {t} PM, waiting")
        for w, t in (("one", "4:08"), ("two", "4:09"))
    )
    assert (heading["y"], heading["h"], first["y"]) == (64, 28, 92)
    after = node_named(queued, "a note", role=2)
    assert after["y"] - (last["y"] + last["h"]) == 38
    [tray] = [
        c
        for c in empty["content"]["commands"]
        if c["kind"] == ICON and c["icon"] == TRAY
    ]
    assert abs(tray["y"] + tray["h"] / 2 - (64 + 20 + 25 / 2)) < 0.5
