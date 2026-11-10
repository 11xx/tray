"""An opened note: the full-width slip with its head and Close, its
recordings' labels, its photos at their own shapes, and the foot row with
what this device may change, under node with stub imports and, for the
photos' shapes and Close, in a headless browser against the real service."""

import hashlib
import re

import pytest
from conftest import control
from test_composer import exif, painted
from test_kit import WIDTH, inside, node_named, run, state

from tray.store import NOTE_SCHEMA

RECT, BORDER, TEXT, ICON, IMAGE = 1, 2, 3, 6, 7
GROUP, BUTTON, TEXT_ROLE = 1, 2, 7
EXPANDED, SELECTABLE = 2, 64
REMOVE = 4  # kit_icon: the cross
INK, PAPER, QUIET, TALLY, SLIP = 2, 0, 3, 6, 1  # kit_color
COLUMN = (
    WIDTH - 6 - 14 - 20
)  # the text column: past the edge and its gap, to the right margin
NOT_TRANSCRIBED = "Not transcribed. The recording is kept."


def opened(node, **changes):
    """The frame of a note opened at the top of the list, with CHANGES to
    its state."""
    recent = [
        {"text": "the fence", "when": "1:02 PM", "source": "text", "state": "open"},
        {"text": "the beans", "when": "1:00 PM", "source": "text", "state": "open"},
    ]
    view = state(
        recent=recent,
        expanded=0,
        **{"body": "The fence line, walked end to end", "stamp": "Mon, Nov 9, 1:02 PM"}
        | changes,
    )
    [frame] = run(node, [{"state": view}, {"layout": WIDTH}])
    return frame


def commands(frame, kind):
    return [c for c in frame["content"]["commands"] if c["kind"] == kind]


def texts(frame, box):
    return [c for c in commands(frame, TEXT) if inside(c, box)]


def test_an_opened_note_has_a_head_with_close_and_a_foot_row(node):
    """An opened note is a slip across the whole screen with a 6 px edge.
    Its head, 56 px tall over the text column, is the expanded button named
    by the first line, holding the full date in bold and the cross at its
    right end. Its foot row is a group named Actions holding Discard, an
    outlined bold pill at the left, and Close, a button filled with ink,
    words in paper, at the right; each takes a 48 px tap on a 40 px pill.
    Rejects a note inset from the screen's edges, a head that does not
    fold it, and a foot row without Close or with controls a finger misses."""
    frame = opened(node, offer="discard")
    palette = frame["palette"]
    head = node_named(frame, "the fence")
    assert head["role"] == BUTTON and head["flags"] & EXPANDED
    assert (head["x"], head["w"], head["h"]) == (20, COLUMN, 56)
    [slip] = [
        c
        for c in commands(frame, RECT)
        if c["color"] == palette[SLIP] and c["w"] == WIDTH
    ]
    assert slip["x"] == 0 and slip["y"] == head["y"]
    [date] = texts(frame, head)
    assert (date["text"], date["weight"]) == ("Mon, Nov 9, 1:02 PM", 700)
    [cross] = [c for c in commands(frame, ICON) if inside(c, head)]
    assert cross["icon"] == REMOVE and cross["x"] + cross["w"] == 20 + COLUMN

    actions = node_named(frame, "Actions")
    discard, close = (node_named(frame, n) for n in ("Discard this note", "Close"))
    assert actions["role"] == GROUP
    for control_node in (discard, close):
        assert control_node["role"] == BUTTON and control_node["h"] == 48
        assert inside(control_node, actions)
    assert discard["x"] == 20 and close["x"] + close["w"] == 20 + COLUMN
    rings = {
        n["name"]: [b for b in commands(frame, BORDER) if inside(b, n)]
        for n in (discard, close)
    }
    assert [(b["h"], b["color"]) for b in rings["Discard this note"]] == [
        (40, palette[QUIET])
    ]
    [fill] = [c for c in commands(frame, RECT) if inside(c, close) and c["h"] == 40]
    assert fill["color"] == palette[INK]
    [word] = texts(frame, close)
    assert (word["text"], word["color"], word["weight"]) == (
        "Close",
        palette[PAPER],
        700,
    )
    [word] = texts(frame, discard)
    assert (word["text"], word["color"], word["weight"]) == (
        "Discard",
        palette[INK],
        700,
    )


@pytest.mark.parametrize(
    "offer,left",
    [
        ("discard", "Discard this note"),
        ("restore", "Restore this note"),
        ("elsewhere", "Sent from another device"),
        (None, None),
    ],
)
def test_the_foot_row_offers_only_what_this_device_may_change(node, offer, left):
    """The foot row holds Discard for this device's open note, Restore for
    a note it discarded, and for an open note sent from another device the
    quiet words "Sent from another device" where Discard would stand; a
    filed note offers Close alone. Close is at the right in every case.
    Rejects Discard on a note this device did not send, a silent gap where
    the reason belongs, and a foot row that loses Close."""
    frame = opened(node, offer=offer)
    actions = node_named(frame, "Actions")
    inside_row = [n for n in frame["tree"] if inside(n, actions) and n != actions]
    assert [n["name"] for n in inside_row] == [n for n in (left, "Close") if n]
    close = node_named(frame, "Close")
    assert close["x"] + close["w"] == 20 + COLUMN
    if offer == "elsewhere":
        said = node_named(frame, left)
        assert said["role"] == TEXT_ROLE and said["x"] == 20
        [word] = texts(frame, said)
        assert (word["size"], word["color"]) == (14, frame["palette"][QUIET])
    if left:
        assert node_named(frame, left)["x"] == 20


def test_recordings_are_labelled_and_numbered_when_several(node):
    """A note's one recording is labelled "Recording, 0:18"; each of three
    is numbered of the three, "Recording 2 of 3, 0:42", in bold quiet META
    over its transcript. Rejects labels that do not say how many there
    are."""
    one = opened(node, recordings=[{"transcript": "the gate", "duration": 18}])
    three = opened(
        node,
        recordings=[
            {"transcript": f"part {n}", "duration": seconds}
            for n, seconds in enumerate((65, 42, 7))
        ],
    )
    # A recording's label, not Settings' Recording quality line.
    label = re.compile(r"Recording( \d+ of \d+)?, \d+:\d\d$")
    labels = [
        [n["name"] for n in frame["tree"] if label.match(n["name"])]
        for frame in (one, three)
    ]
    assert labels == [
        ["Recording, 0:18"],
        ["Recording 1 of 3, 1:05", "Recording 2 of 3, 0:42", "Recording 3 of 3, 0:07"],
    ]
    for name in labels[1]:
        [label] = texts(three, node_named(three, name))
        assert (label["size"], label["weight"]) == (14, 700)
        assert label["color"] == three["palette"][QUIET]


def images(frame):
    return commands(frame, IMAGE)


def test_one_photo_spans_the_text_column(node):
    """A note's one photo is as wide as the text column, at its own shape:
    a 4 by 3 photo is three quarters as tall as it is wide. Rejects a
    lone photo drawn as a thumbnail, or cropped to a square."""
    frame = opened(node, photos=[7], shapes=[0.75])
    [photo] = images(frame)
    assert (photo["x"], photo["w"], photo["h"]) == (20, COLUMN, COLUMN * 0.75)
    assert photo["radius"] == 0


@pytest.mark.parametrize(
    "shapes,columns",
    [
        ([0.75, 1.25, 0.75], [0, 1, 0]),  # the third under the first, the shorter
        ([1.5, 0.5, 1.0], [0, 1, 1]),  # the third under the second, the shorter
    ],
)
def test_photos_fall_into_two_columns_by_height_uncropped(node, shapes, columns):
    """Two photos or more lie in two columns 184 px wide and 4 px apart, each
    photo at its own shape, so none is cropped, and each in turn under the
    column that is shorter so far. Each photo's control is its drawn box.
    Rejects a grid of squares, which crops, and photos placed in order
    whatever their heights."""
    frame = opened(node, photos=[7, 8, 9], shapes=shapes)
    drawn = images(frame)
    assert [c["image"] for c in sorted(drawn, key=lambda c: c["image"])] == [7, 8, 9]
    side = (COLUMN - 4) / 2
    assert side == 184
    tops = {0: None, 1: None}
    bottoms = {0: 0.0, 1: 0.0}
    for k, (shape, column) in enumerate(zip(shapes, columns, strict=True)):
        [photo] = [c for c in drawn if c["image"] == 7 + k]
        assert photo["x"] == 20 + column * (side + 4)
        assert (photo["w"], photo["h"]) == (side, side * shape)
        if tops[column] is not None:
            assert photo["y"] == bottoms[column] + 4
        tops[column] = tops[column] or photo["y"]
        bottoms[column] = photo["y"] + photo["h"]
        box = node_named(frame, f"Photo {k + 1} of 3")
        assert (box["x"], box["y"], box["w"], box["h"]) == (
            photo["x"],
            photo["y"],
            photo["w"],
            photo["h"],
        )
    assert tops[0] == tops[1]


def test_a_recording_not_transcribed_says_so_and_that_it_is_kept(node):
    """A recording the service could not transcribe carries, under its
    label, the line "Not transcribed. The recording is kept." in bold tally
    META, while the note's other recording reads as usual. Rejects a
    failure shown as a quiet placeholder, or not at all."""
    frame = opened(
        node,
        recordings=[
            {"transcript": "", "duration": 42, "state": "failed"},
            {"transcript": "ask about Saturdays", "duration": 12},
        ],
    )
    said = node_named(frame, NOT_TRANSCRIBED)
    assert said["role"] == TEXT_ROLE
    label = node_named(frame, "Recording 1 of 2, 0:42")
    assert said["y"] >= label["y"] + label["h"]
    [line] = texts(frame, said)
    assert (line["size"], line["weight"], line["color"]) == (
        14,
        700,
        frame["palette"][TALLY],
    )
    assert node_named(frame, "ask about Saturdays")["flags"] & SELECTABLE


def test_selectable_text_lies_where_it_is_drawn(node):
    """Each selectable text of an opened note, its text and a transcript,
    has a box that holds the reading-type lines drawn for it and no other
    text's lines, so a selection lands on the words under the finger.
    Rejects a selectable node left at the slip's former inset, or one not
    marked selectable."""
    body = " ".join(["The fence line, walked end to end"] * 8)
    words = " ".join(["Starting at the gate the first three posts are sound"] * 6)
    frame = opened(
        node,
        body=body,
        recordings=[{"transcript": words, "duration": 42}],
    )
    for text in (body, words):
        [selectable] = [
            n for n in frame["tree"] if n["name"] == text and n["flags"] & SELECTABLE
        ]
        lines = [
            c
            for c in commands(frame, TEXT)
            if c["size"] == 17
            and c["h"] == 26
            and selectable["y"]
            <= c["y"] + c["h"] / 2
            <= selectable["y"] + selectable["h"]
        ]
        assert len(lines) > 1
        assert " ".join(c["text"].strip() for c in lines) == " ".join(text.split())
        assert all(c["x"] == selectable["x"] == 20 for c in lines)


def stored_photos(p, plain, turned):
    """A note from the terminal holding PLAIN and TURNED, JPEG bytes, as its
    two photos."""
    parts = []
    for data in (plain, turned):
        p.store.put_blob(data, "image/jpeg")
        blob = "sha256:" + hashlib.sha256(data).hexdigest()
        parts.append({"kind": "image", "blob": blob, "type": "image/jpeg"})
    text = "the beds as they stand now"
    manifest = {"schema": NOTE_SCHEMA, "source": "cli", "text": text, "parts": parts}
    p.store.create(manifest)
    return text


def box(p, name):
    return p.browser.evaluate(
        f"(() => {{ const b = {control(name)}.getBoundingClientRect();"
        " return [b.width, b.height]; })()"
    )


def ratio(name):
    """An expression for the width over the height of the control NAME,
    or 0 while there is none."""
    return (
        f"(() => {{ const b = {control(name)}?.getBoundingClientRect();"
        " return b ? b.width / b.height : 0; })()"
    )


def test_opened_photos_take_their_upright_shapes_and_show_whole(phone):
    """An opened note's photos are laid out at the shapes of their upright
    pictures: a 2 by 1 photo twice as wide as it is tall, and a 4 by 3
    photo whose EXIF turns it a quarter as tall as 3 by 4, though its
    header says 4 by 3. A tap on a photo shows it full screen, and Close
    folds the note. Rejects square thumbnails, which crop, a shape taken
    from the header of a turned photo, and a Close that does nothing."""
    p = phone()
    p.open()
    wide = painted(p, 640, 320, shade=40)
    plain = painted(p, 640, 480, shade=120)
    turned = plain[:2] + exif(6) + plain[2:]
    first_line = stored_photos(p, wide, turned)
    p.browser.wait_for(f"!!{control(first_line)}", what="the note's row")
    p.press(first_line)
    shaped = (
        f"Math.abs({ratio('Photo 1 of 2')} - 2) < 0.03"
        f" && Math.abs({ratio('Photo 2 of 2')} - 0.75) < 0.03"
    )
    p.browser.wait_for(shaped, what="the photos at their upright shapes")
    assert box(p, "Photo 1 of 2")[0] == box(p, "Photo 2 of 2")[0]

    p.press("Photo 2 of 2")
    p.browser.wait_for(
        "!document.getElementById('viewer').hidden"
        " && document.getElementById('viewer-image').src.includes('/blobs/')",
        what="the photo full screen",
    )
    p.browser.evaluate("history.back()")
    p.browser.wait_for("document.getElementById('viewer').hidden", what="back")
    p.press("Close")
    p.browser.wait_for(
        f"{control(first_line)}?.getAttribute('aria-expanded') === 'false'",
        what="the note folded",
    )


def test_a_day_heading_keeps_its_place_over_an_opened_note(node):
    """The heading of the day an opened note heads stands where it stands
    over the note folded, though the opened note lies across the screen.
    Rejects a heading pulled to the screen's edge with the note under it."""
    recent = [
        {"text": "the fence", "when": "1:02 PM", "day": "Today", "marks": 1},
        {"text": "the beans", "when": "9:00 AM", "day": "Yesterday", "marks": 3},
    ]
    recent = [{**r, "source": "text", "state": "open"} for r in recent]
    folded, opened = run(
        node,
        [
            {"state": state(recent=recent)},
            {"layout": WIDTH},
            {"state": state(recent=recent, expanded=1, body="the beans")},
            {"layout": WIDTH},
        ],
    )
    for name in ("Today", "Yesterday"):
        assert node_named(opened, name)["x"] == node_named(folded, name)["x"] > 0


def test_a_line_short_of_the_column_by_less_than_a_space_is_not_broken(node):
    """The opened note's text fills its column: a line whose words fit it
    stays whole, though the space after its last word would reach past the
    column's end, as a row's text does. Under the harness's metrics a
    17 px character is 9.35 px wide, so 39 characters are 364.65 px of the
    372 px column, and 40, its space included, 374 px. Rejects a line
    broken a word short because that space was counted against it."""
    first = " ".join(["word"] * 8)  # 39 characters
    frame = opened(node, body=first + " and the rest after it")
    lines = [c for c in commands(frame, TEXT) if c["size"] == 17 and c["h"] == 26]
    assert lines[0]["text"].strip() == first
    assert all(c["w"] <= COLUMN for c in lines)


def test_the_meta_line_counts_recordings(node):
    """An opened note's meta line counts its recordings beside their mark,
    as it counts its photos, where a folded row gives their lengths; the
    lengths stand in each recording's label. Rejects the lengths repeated
    on the opened note's meta line, where three of them outgrow it."""
    row = {
        "text": "walk one",
        "when": "3:31 PM",
        "source": "",
        "state": "open",
        "recordings": 3,
        "duration": "1:04, 0:21, 0:09",
        "photos": 2,
    }
    [frame] = run(
        node,
        [
            {
                "state": state(
                    recent=[row, {**row, "text": "walk two", "when": "3:30 PM"}],
                    expanded=0,
                    stamp="Tue, Nov 10, 3:31 PM",
                    recordings=[
                        {"transcript": "the gate", "duration": s} for s in (64, 21, 9)
                    ],
                )
            },
            {"layout": WIDTH},
        ],
    )
    close = node_named(frame, "Close")
    folded = node_named(frame, "walk two", role=BUTTON)
    above = {"x": 0, "y": close["y"] - 80, "w": WIDTH, "h": 80}
    meta = [c["text"] for c in commands(frame, TEXT) if inside(c, above)]
    assert "3" in meta and "2" in meta
    assert "1:04, 0:21, 0:09" not in meta
    assert "1:04, 0:21, 0:09" in [c["text"] for c in texts(frame, folded)]
