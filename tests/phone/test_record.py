"""Record and the receipt: in a headless browser against the real service,
the receipt and the notice slot emptying once its time is up, where Link
sends recordings as the composer fills and empties, and Link turned on
while a recording runs; under node, the record bar in each state, the
receipt and its line, and what a recording frame redraws."""

import time

import pytest
from conftest import control
from test_composer import (
    LINK,
    PRESSED,
    RECORDING,
    photos,
    queue_empty,
    removes,
    type_note,
)
from test_frames import emulate
from test_kit import WIDTH, inside, node_named, recording_steps, run, state
from test_theme import frames, pixel

INK = "#15241d"  # the receipt's fill in light
DOCK_TEXTS = "[...document.querySelectorAll('#tree .dock p')].map((e) => e.textContent)"
STATUS = "document.getElementById('status').textContent"


TEXT = "document.getElementById('text').value"
DRAFT = "import('/queue.js').then((q) => q.loadDraft())"


def box(p, name):
    """The mirror's control NAME's box, as [x, y, w, h]."""
    return p.browser.evaluate(
        f"(() => {{ const b = {control(name)}.getBoundingClientRect();"
        " return [b.x, b.y, b.width, b.height]; })()"
    )


def receipt_foot(p):
    """A point inside the receipt, right of Undo and above its line, where
    the page under the receipt shows only its side margin."""
    _, y, _, h = box(p, "Undo")
    return 400, round(y + h / 2 + 24)


def test_the_notice_slot_empties_once_undo_has_passed(phone):
    """After Send the receipt holds the notice slot with Undo; once the Undo
    window has passed and the note has uploaded, the slot holds nothing:
    no text in the dock's mirror, and the receipt's ink gone from the
    pixels where it lay. Rejects a receipt that outlives Undo as a line of
    text, in the mirror or in the drawing of the dock's strips."""
    p = phone(undo_seconds=2)
    emulate(p)
    p.open()
    type_note(p, "gone in a moment")
    p.press("Send")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    frames(p)
    x, y = receipt_foot(p)
    assert pixel(p, x, y) == INK
    p.wait_items(1)
    queue_empty(p)
    p.browser.wait_for(f"!{control('Undo')}", timeout=5, what="Undo to leave")
    time.sleep(0.5)
    frames(p)
    assert p.browser.evaluate(DOCK_TEXTS) == []
    assert pixel(p, x, y) != INK


def test_a_note_still_uploading_leaves_the_slot_once_it_arrives(phone):
    """A note whose upload outlasts the Undo window leaves the notice slot
    empty once it arrives: nothing failed and the phone is online, so no
    notice is owed. Rejects a line about the note that stays after its
    upload completes."""
    p = phone(undo_seconds=2)
    emulate(p)
    p.open()
    p.proxy.shape = (3.0, 1_000_000)
    type_note(p, "slow to arrive")
    p.press("Send")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    p.browser.wait_for(f"!{control('Undo')}", timeout=5, what="Undo to leave")
    p.wait_items(1, timeout=30)
    p.proxy.shape = None
    queue_empty(p)
    time.sleep(0.5)
    frames(p)
    assert p.browser.evaluate(DOCK_TEXTS) == []


def record(p, seconds, into):
    """Records for SECONDS with Record, named for a recording INTO the note
    or not."""
    suffix = " into the note" if into else ""
    p.press("Start recording" + suffix)
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(seconds)
    p.press("Stop recording" + suffix)
    p.browser.wait_for(f"{RECORDING} === 'false'")


def stored(p, check, what):
    """Waits for the stored draft to pass CHECK, a JS predicate on it."""
    p.browser.wait_for(f"{DRAFT}.then((d) => ({check})(d))", what=what)


def sent_alone(p, count=1):
    """The voice notes the service holds once COUNT notes have arrived."""
    items = p.wait_items(count)
    queue_empty(p)
    return [i for i in items if i.body == "" and [x.kind for x in i.parts] == ["audio"]]


def test_link_turns_on_as_the_composer_comes_to_hold_anything(phone, tmp_path):
    """Link is off while the composer is empty; typed text, or a photo
    alone, turns it on where it shows, and Record reads "into the note", so
    a recording then joins the note and nothing is sent. Rejects a draft
    whose recording is sent on its own unless Link was turned on by hand."""
    p = phone()
    p.open()
    assert p.browser.evaluate(PRESSED) == "false"
    type_note(p, "the boiler")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on with text")
    record(p, 1.2, into=True)
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording held")
    time.sleep(0.5)
    assert p.proxy.puts == [] and p.items() == []

    type_note(p, "")
    p.browser.evaluate(
        "[...document.querySelectorAll('#tree button')]"
        ".find((e) => e.textContent.startsWith('Remove recording')).click()"
    )
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off, the composer empty")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on with a photo")
    assert p.browser.evaluate(f"!!{control('Start recording into the note')}")


def test_link_turned_off_by_hand_stays_off_as_typing_goes_on(phone):
    """Link turned off by hand while the composer holds text stays off as
    more is typed, and Record then sends its recording on its own, the
    text left in the composer. Rejects typing that turns Link back on."""
    p = phone()
    p.open()
    type_note(p, "first words")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off by hand")
    type_note(p, "first words, and more")
    time.sleep(0.3)
    assert p.browser.evaluate(PRESSED) == "false"
    record(p, 1.2, into=False)
    assert len(sent_alone(p)) == 1
    assert p.browser.evaluate(TEXT) == "first words, and more"


def test_link_returns_to_its_hand_set_state_as_the_composer_ends(phone):
    """Emptied, the composer leaves Link as set by hand before it: off, once
    the text that turned it on is deleted; on, after Send of a note for
    which it was turned off by hand, having been turned on by hand while
    the composer was empty. Rejects Link left as the last note had it."""
    p = phone()
    p.open()
    type_note(p, "soon gone")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on")
    type_note(p, "")
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off, the text gone")

    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by hand")
    type_note(p, "this one alone")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off for this note")
    p.press("Send")
    p.wait_items(1)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on again after Send")


def test_after_a_reload_link_shows_what_was_set_by_hand(phone):
    """A composer found holding text on opening leaves Link as set by hand,
    off, though it turned on by itself as the text was typed, and Record
    then sends its recording on its own; a choice made by hand for the note
    is kept with it through a reload. Rejects the visit's own Link outliving
    it, and a hand's choice lost on reload."""
    p = phone()
    p.open()
    type_note(p, "typed, then reloaded")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on")
    stored(p, "(d) => d.text === 'typed, then reloaded'", "the text stored")
    p.browser.reload()
    p.browser.wait_for(f"{TEXT} === 'typed, then reloaded'", what="the text back")
    time.sleep(0.3)
    assert p.browser.evaluate(PRESSED) == "false"
    record(p, 1.2, into=False)
    assert len(sent_alone(p)) == 1

    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by hand")
    stored(p, "(d) => d.chosen === true", "the choice stored")
    p.browser.reload()
    p.browser.wait_for(f"{TEXT} === 'typed, then reloaded'", what="the text back")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="the choice kept")


def test_the_record_shortcut_and_sharing_leave_the_composer_alone(phone):
    """Opened from the home screen's Record shortcut with text in the
    composer and Link turned on by hand for it, the recording it starts is
    a note of its own; text shared into tray is too; and the composer keeps
    its text either way. Rejects a shortcut recording that joins the note
    being written."""
    p = phone()
    p.open()
    type_note(p, "half a thought")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off by hand")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by hand")
    stored(p, "(d) => d.text === 'half a thought' && d.chosen", "the draft stored")
    p.open("/?action=record")
    p.browser.wait_for(f"{RECORDING} === 'true'", what="the shortcut's recording")
    time.sleep(1.2)
    p.press("Stop recording")
    p.browser.wait_for(f"{RECORDING} === 'false'")
    assert len(sent_alone(p)) == 1
    assert p.browser.evaluate(TEXT) == "half a thought"

    p.open("/share?text=shared+in")
    items = p.wait_items(2)
    assert "shared in" in [i.body.strip() for i in items]
    p.browser.wait_for(f"{TEXT} === 'half a thought'", what="the composer kept")


def test_undo_gives_back_link_as_the_note_had_it(phone):
    """Undo of a note sent with Link turned off by hand, Link having been
    turned on by hand before it, gives the composer back its text with Link
    off. Rejects Link given back as it is for the next note, or as set by
    hand before this one."""
    p = phone()
    p.open()
    p.proxy.fail_puts = True
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by hand")
    type_note(p, "taken back")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off by hand")
    p.press("Send")
    p.browser.wait_for(f"{PRESSED} === 'true' && {TEXT} === ''", what="sent")
    p.press("Undo")
    p.browser.wait_for(f"{TEXT} === 'taken back'", what="the text back")
    time.sleep(0.3)
    assert p.browser.evaluate(PRESSED) == "false"


def test_link_turning_on_by_itself_is_said_once(phone):
    """Link turning on as the composer comes to hold text is said to a
    screen reader once, and not again with each keystroke after. Rejects
    the announcement repeated as typing goes on, and none at all."""
    p = phone()
    p.open()
    type_note(p, "a")
    p.browser.wait_for(f"{STATUS} === 'Recordings join this note'", what="said once")
    p.browser.evaluate("document.getElementById('status').textContent = ''")
    for text in ("ab", "abc", "abcd"):
        type_note(p, text)
    time.sleep(0.3)
    assert p.browser.evaluate(STATUS) == ""


# The page's Date runs ahead by window.__ahead ms, and its visibility is
# window.__visibility's, so a test moves both.
AWAY = """
window.__ahead = 0;
const now = Date.now;
Date.now = () => now() + window.__ahead;
window.__visibility = 'visible';
Object.defineProperty(Document.prototype, 'visibilityState',
                      {get: () => window.__visibility, configurable: true});
"""
ARC = f"{control('arc')}?.getAttribute('aria-pressed')"


def away(p, minutes):
    """Puts the page in the background for MINUTES by its clock, and back."""
    p.browser.evaluate(
        "window.__visibility = 'hidden';"
        "document.dispatchEvent(new Event('visibilitychange'));"
        f"window.__ahead += {minutes * 60 * 1000};"
        "window.__visibility = 'visible';"
        "document.dispatchEvent(new Event('visibilitychange'))"
    )


def test_the_destination_lasts_the_visit(phone):
    """The destination picked stays picked through the background for less
    than 10 minutes, and clears as the page comes back after 10 minutes or
    more, a new visit. Rejects a pick that outlives the visit, and one
    lost to a glance at another app."""
    p = phone(hints=["arc", "karst"])
    p.inject(AWAY)
    p.open()
    p.press("arc")
    p.browser.wait_for(f"{ARC} === 'true'", what="arc picked")
    away(p, 9.9)
    time.sleep(0.3)
    assert p.browser.evaluate(ARC) == "true"
    away(p, 10)
    p.browser.wait_for(f"{ARC} === 'false'", what="the pick cleared")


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


def test_link_turned_on_mid_recording_keeps_the_recording_for_the_note(phone):
    """A recording begun on its own, with Link then turned on while it runs,
    joins the composer when it stops, and nothing is sent. Rejects a
    recording sent on its own that Link was turned on for."""
    p = phone()
    p.open()
    p.press("Start recording")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(0.8)
    p.press(LINK)
    p.browser.wait_for(f"!!{control('Stop recording into the note')}", what="Link on")
    time.sleep(0.5)
    p.press("Stop recording into the note")
    p.browser.wait_for(f"{RECORDING} === 'false'")
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording held")
    time.sleep(0.5)
    assert p.proxy.puts == [] and p.items() == [] and p.queue() == []


def test_the_receipt_says_what_was_sent_and_where(phone, tmp_path):
    """A recording sent on its own for arc reads "Recording sent" over its
    length and "for arc"; a note of text and two photos for garden reads
    "Note sent" over "2 photos, for garden". Rejects a receipt that says
    only that something was queued."""
    p = phone(hints=["arc", "garden"])
    p.open()
    p.press("arc")
    record(p, 1.2, into=False)
    p.browser.wait_for(
        f"{DOCK_TEXTS}.some((t) => /^Recording sent\\. 0:0[12], for arc$/.test(t))",
        what="the recording's receipt",
    )
    p.press("arc")
    p.press("garden")
    type_note(p, "bean poles")
    p.choose("#photo-input", photos(p, tmp_path, 2))
    p.browser.wait_for(f"{removes(p, 'photo')} === 2", what="the photos")
    p.press("Send")
    p.browser.wait_for(
        f"{DOCK_TEXTS}.includes('Note sent. 2 photos, for garden')",
        what="the note's receipt",
    )


def test_under_reduced_motion_the_receipt_leaves_when_undo_does(phone):
    """With reduced motion, the receipt stands still and leaves when the
    Undo window ends. Rejects a receipt that waits for its line."""
    p = phone(undo_seconds=2)
    p.browser.call(
        "Emulation.setEmulatedMedia",
        {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
    )
    p.open()
    type_note(p, "still")
    p.press("Send")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    p.browser.wait_for(f"!{control('Undo')}", timeout=5, what="the receipt to leave")
    p.wait_items(1)
    queue_empty(p)
    time.sleep(0.3)
    assert p.browser.evaluate(DOCK_TEXTS) == []


# Holds the draft's store for as long as window.__blocked stays true, with a
# read-write transaction of its own, so every later read-write transaction
# over the draft waits for it, in the order they were opened; and lists in
# window.__writes the stores of each read-write transaction the page opens.
BLOCK = """
(() => {
  const opened = IDBDatabase.prototype.transaction;
  window.__writes = [];
  IDBDatabase.prototype.transaction = function (names, mode, ...rest) {
    if (mode === 'readwrite') window.__writes.push([].concat(names).sort().join(' '));
    return opened.call(this, names, mode, ...rest);
  };
  return new Promise((held) => {
    const request = indexedDB.open('tray');
    request.onsuccess = () => {
      const draft = request.result.transaction(['draft'], 'readwrite').objectStore('draft');
      window.__blocked = true;
      const spin = () => { if (window.__blocked) draft.get('note').onsuccess = spin; };
      spin();
      held(true);
    };
  });
})()
"""
FINISHING = "window.__writes.includes('chunks draft entries')"
SHOWN_PARTS = "[...document.querySelectorAll('#tree button')].filter((e) => /^Remove (recording|photo) /.test(e.textContent)).length"


def send_while_saving(p, text):
    """Types TEXT, records into the note, taps Stop, and taps Send twice while
    Record says Saving, the recording's draft part written but held from
    committing until both taps are in."""
    type_note(p, text)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on")
    stored(p, f"(d) => d.text === {text!r}", "the text stored")
    p.press("Start recording into the note")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(1.2)
    assert p.browser.evaluate(BLOCK)
    p.press("Stop recording into the note")
    p.browser.wait_for(FINISHING, what="the recording's part being written")
    assert p.browser.evaluate(RECORDING) == "saving"
    p.press("Send")
    p.press("Send")
    time.sleep(0.2)
    p.browser.evaluate("window.__blocked = false")


def test_send_while_a_joining_recording_saves_sends_it_with_the_note(phone):
    """Send tapped twice while a recording that joins the note is still
    being saved makes one note of the text and the recording, and leaves
    neither the composer nor the stored draft holding a part. Rejects a note
    sent without its recording, the recording deleted from the store while
    the composer still shows it, and a second note from the second tap."""
    p = phone()
    p.open()
    send_while_saving(p, "the gate code")
    [item] = p.wait_items(1)
    assert item.body == "the gate code"
    assert [part.kind for part in item.parts] == ["audio"]
    queue_empty(p)
    p.browser.wait_for(f"{RECORDING} === 'false'")
    time.sleep(0.5)
    assert p.browser.evaluate(SHOWN_PARTS) == 0
    assert p.browser.evaluate(f"{DRAFT}.then((d) => d.parts.length)") == 0
    assert len(p.items()) == 1


def test_after_send_during_saving_the_composer_shows_what_the_store_holds(phone):
    """After Send during Saving, the composer shows the parts the stored
    draft holds, and shows the same again after a reload. Rejects a composer
    showing a recording the store no longer holds, which a reload or the
    next Send loses."""
    p = phone()
    p.open()
    send_while_saving(p, "the boiler")
    p.wait_items(1)
    p.browser.wait_for(f"{RECORDING} === 'false'")
    time.sleep(0.5)
    shown = p.browser.evaluate(SHOWN_PARTS)
    held = p.browser.evaluate(f"{DRAFT}.then((d) => d.parts.length)")
    p.browser.reload()
    time.sleep(0.5)
    assert (shown, held) == (p.browser.evaluate(SHOWN_PARTS), held)
    assert shown == held


# Every text the live region has held since the page loaded, in order.
HEARD = """
window.__heard = [];
new MutationObserver(() => window.__heard.push(document.getElementById('status').textContent))
  .observe(document.getElementById('status'), {childList: true, characterData: true, subtree: true});
"""


@pytest.mark.parametrize("trouble", ["refused", "unreachable"])
def test_the_receipt_says_kept_once_the_upload_fails(phone, trouble):
    """A note whose upload fails, the service refusing it for now or the
    connection lost on the way, turns its receipt from "Note sent" to "Note
    kept" while Undo still shows, and a screen reader hears both in turn.
    Rejects a receipt that says "sent" for the whole Undo window because the
    page reached the service before the note was sent."""
    p = phone(undo_seconds=60)
    p.open()
    p.browser.evaluate(HEARD)
    if trouble == "refused":
        p.proxy.fail_puts = True
    else:
        p.proxy.drop_puts = True
    type_note(p, "the spare key")
    p.press("Send")
    p.browser.wait_for(
        f"{DOCK_TEXTS}.includes('Note kept. text') && !!{control('Undo')}",
        what="the receipt turned to kept",
    )
    heard = p.browser.evaluate("window.__heard")
    assert heard.index("Note sent. text") < heard.index("Note kept. text")
    assert p.items() == []


def test_link_turning_on_with_a_photo_is_said_with_it(phone, tmp_path):
    """A photo added to an empty composer turns Link on by itself, and the
    live region then holds both "Photo added" and that recordings join the
    note. Rejects the Link statement overwritten by the photo's news before
    a screen reader speaks it."""
    p = phone()
    p.open()
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by itself")
    said = p.browser.evaluate(STATUS)
    assert "Photo added" in said and "Recordings join this note" in said


def test_link_turning_on_with_a_recording_is_said_with_it(phone):
    """A recording begun into the note, Link turned off by hand while it
    runs, joins the empty composer as it stops, which turns Link on by
    itself; the live region then holds both what was recorded and that
    recordings join the note. Rejects the Link statement overwritten by
    the recording's news before a screen reader speaks it."""
    p = phone()
    p.open()
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by hand")
    p.press("Start recording into the note")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    p.press(LINK)
    p.browser.wait_for(f"{PRESSED} === 'false'", what="Link off by hand")
    time.sleep(1.2)
    p.press("Stop recording into the note")
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording held")
    p.browser.wait_for(f"{PRESSED} === 'true'", what="Link on by itself")
    said = p.browser.evaluate(STATUS)
    assert (
        said.startswith("Recorded 0:0")
        and " into the note" in said
        and "Recordings join this note" in said
    )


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
