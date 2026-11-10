"""This device's notes on the phone: the device ID a note carries, Undo
after a capture or a discard, Discard and Restore on an opened row, and
Record held to discard a recording, in a headless browser against the real
service."""

import json
import time

from conftest import control, listed, mirrored_text
from test_composer import (
    LINK,
    RECORDING,
    ax_controls,
    photos,
    queue_empty,
    record_into_note,
    removes,
    type_note,
)

from tray.store import NOTE_SCHEMA

ONLINE = "window.dispatchEvent(new Event('online'))"
DEVICE = "import('/queue.js').then((q) => q.device())"
STATUS = "document.getElementById('status').textContent"
TEXT = "document.getElementById('text').value"
ELSEWHERE = "fedcba9876543210fedcba9876543210"
HOLD = 1000


def entries(p, check, what):
    """Waits for the queue's entries to pass CHECK, a JS predicate."""
    return p.browser.wait_for(
        f"import('/queue.js').then((q) => q.list()).then((es) => ({check})(es) && es)",
        what=what,
    )


def received(p, count=1):
    items = p.wait_items(count)
    queue_empty(p)
    return items


def compose(p, tmp_path, text):
    """Fills the composer with TEXT, a photo and a recording made into it,
    Link on since the composer holds something."""
    type_note(p, text)
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    record_into_note(p, 1.2)
    p.browser.wait_for(f"{removes(p, 'recording')} === 1", what="the recording")


def composer(p):
    """What the composer holds: its text, and its parts' kinds and digests
    as the stored draft has them, each with its bytes' length."""
    return p.browser.evaluate(
        f"""import('/queue.js').then((q) => q.loadDraft()).then(async (d) => ({{
              text: {TEXT},
              parts: await Promise.all(d.parts.map(async (part) =>
                [part.kind, part.sha256, (await part.blob.arrayBuffer()).byteLength]))}}))"""
    )


def stored_note(p, text, device):
    """A note stored as the phone of DEVICE sends one."""
    manifest = {"schema": NOTE_SCHEMA, "source": "phone", "text": text, "parts": []}
    if device:
        manifest["device"] = device
    return p.store.create(manifest)[0]["id"]


def open_row(p, first_line):
    p.press(first_line)
    p.browser.wait_for(
        "[...document.querySelectorAll('#tree button')].some((b) =>"
        f" b.textContent === {json.dumps(first_line)}"
        " && b.getAttribute('aria-expanded') === 'true')",
        what=f"the row {first_line!r} open",
    )


def hold(p, name, seconds, during=None):
    """Holds a mouse pointer on the control NAME for SECONDS, through the
    mirror as a finger would, calling DURING while it is down."""
    p.browser.wait_for(f"!!{control(name)}", what=f"the control {name!r}")
    x, y = p.browser.evaluate(
        f"(() => {{ const box = {control(name)}.getBoundingClientRect();"
        " return [box.x + box.width / 2, box.y + box.height / 2]; })()"
    )
    point = {"x": x, "y": y, "button": "left", "clickCount": 1}
    p.browser.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    p.browser.call("Input.dispatchMouseEvent", {"type": "mousePressed", **point})
    started = time.monotonic()
    if during:
        during()
    time.sleep(max(0, seconds - (time.monotonic() - started)))
    p.browser.call("Input.dispatchMouseEvent", {"type": "mouseReleased", **point})


def test_a_sent_note_carries_this_devices_id_through_the_worker_and_a_reload(phone):
    """The app mints a 128-bit device ID once; a note the page uploads and
    one the service worker's sync handler uploads both record it, and a
    reload keeps it. Rejects notes with no device, a device per page, and
    one the worker's uploads leave out."""
    p = phone()
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    device = p.browser.evaluate(DEVICE)
    assert len(device) == 32 and int(device, 16) >= 0
    type_note(p, "sent by the page")
    p.press("Send")
    [page] = received(p)
    assert page.device == device

    p.browser.evaluate(
        """import('/queue.js').then((q) => q.addText({id: '20261109T100000Z-sw01',
             text: 'sent by the worker', hint: null, created: '2026-11-09T10:00:00Z'}))
           .then(() => navigator.serviceWorker.ready)
           .then((registration) => registration.sync.register('tray-upload'))"""
    )
    items = received(p, 2)
    [worker] = [item for item in items if item.id == "20261109T100000Z-sw01"]
    assert worker.device == device
    [put] = p.proxy.puts_to(worker.id)
    assert put["headers"].get("Referer", "").endswith("/sw.js"), put["headers"]

    p.browser.reload()
    assert p.browser.evaluate(DEVICE) == device


def test_undo_takes_a_queued_capture_back_before_it_reaches_the_service(
    phone, tmp_path
):
    """With every upload held at the proxy, Undo after Send takes the note
    out of the queue and gives its text, photo and recording back to the
    composer; once uploads can go, no PUT of it reaches the service. Rejects
    an Undo that lets the queued note upload later, or loses what it held."""
    p = phone()
    p.open()
    p.proxy.fail_puts = True
    compose(p, tmp_path, "a note to take back")
    sent = composer(p)
    p.press("Send")
    entries(p, "(es) => es.length === 1 && es[0].error", "the held upload")
    p.press("Undo")
    p.browser.wait_for(f"{TEXT} === 'a note to take back'", what="the text back")
    p.browser.wait_for(
        f"{removes(p, 'photo')} === 1 && {removes(p, 'recording')} === 1",
        what="the parts back",
    )
    queue_empty(p)
    back = composer(p)
    assert back["text"] == "a note to take back"
    assert sorted(back["parts"]) == sorted(sent["parts"])
    p.proxy.fail_puts = False
    p.browser.evaluate(ONLINE)
    time.sleep(1.5)
    assert p.proxy.puts == [] and p.items() == []


def test_undo_discards_a_received_capture_and_gives_it_back(phone, tmp_path):
    """After the receipt, Undo discards the note on the service, by this
    device, and the composer gets back its text, photo and recording with
    their bytes; sending it again makes a note of the same parts. Rejects
    an Undo that leaves the note open on the service, or returns parts the
    page can no longer read."""
    p = phone()
    p.open()
    device = p.browser.evaluate(DEVICE)
    compose(p, tmp_path, "sent, then thought better of")
    p.press("Send")
    [item] = received(p)
    p.press("Undo")
    p.browser.wait_for(
        f"{TEXT} === 'sent, then thought better of'"
        f" && {removes(p, 'photo')} === 1 && {removes(p, 'recording')} === 1",
        what="the note back in the composer",
    )
    discarded = p.store.get(item.id)
    assert (discarded.state, discarded.discarded_by) == ("discarded", device)
    back = composer(p)
    assert sorted(hex for _, hex, _ in back["parts"]) == sorted(
        part.hex for part in item.parts
    )
    assert all(size > 0 for _, _, size in back["parts"])
    p.press("Send")
    items = received(p, 2)
    [again] = [i for i in items if i.id != item.id]
    assert again.body == item.body
    assert sorted(x.hex for x in again.parts) == sorted(x.hex for x in item.parts)


def test_undo_during_the_upload_discards_what_the_receipt_brought(phone):
    """Undo pressed while the note's upload is on its way waits for it, and
    as the receipt came, discards the note on the service before the
    composer gets it back. Rejects an Undo that takes a note out of the
    queue as its upload lands, leaving it open on the service."""
    p = phone()
    p.open()
    p.proxy.shape = (0.8, 10_000_000)
    type_note(p, "undone in flight")
    p.press("Send")
    p.press("Undo")
    p.browser.wait_for(f"{TEXT} === 'undone in flight'", what="the text back")
    [item] = p.items()
    assert item.state == "discarded"
    queue_empty(p)


def test_undo_without_the_service_leaves_a_received_note_and_the_composer(phone):
    """With the service unreachable after the receipt, Undo says so, the
    note stays open, and the composer stays empty. Rejects returning the
    content while the service keeps an open copy."""
    p = phone()
    p.open()
    type_note(p, "kept as sent")
    p.press("Send")
    [item] = received(p)
    p.proxy.stop()
    p.press("Undo")
    p.browser.wait_for(f"{STATUS}.includes('cannot be reached')", what="the refusal")
    assert p.store.get(item.id).state == "open"
    assert composer(p) == {"text": "", "parts": []}


def test_discard_from_the_opened_row_leaves_the_list_and_undo_restores(phone):
    """Discard on an opened row of this device's open note takes it out of
    the open list at once and discards it on the service; Undo reopens it
    and it is listed again. Rejects a Discard that waits for the next fetch,
    and an Undo that does not restore."""
    p = phone()
    p.open()
    type_note(p, "on second thought")
    p.press("Send")
    [item] = received(p)
    p.browser.wait_for(f"{listed()} === 1", what="the note listed")
    open_row(p, "on second thought")
    p.press("Discard this note")
    p.browser.wait_for(f"{listed()} === 0", what="the note gone from the list")
    assert p.store.get(item.id).state == "discarded"
    p.press("Undo")
    p.browser.wait_for(f"{listed()} === 1", what="the note listed again")
    restored = p.store.get(item.id)
    assert (restored.state, restored.triaged, restored.discarded_by) == (
        "open",
        None,
        None,
    )


def test_restore_under_handled_reopens_a_note_this_device_discarded(phone):
    """Under Handled, the opened row of a note this device discarded offers
    Restore, which reopens it. Rejects a discard the phone cannot take back
    once the Undo window has passed."""
    p = phone()
    p.open()
    device = p.browser.evaluate(DEVICE)
    id = stored_note(p, "discarded a while ago", device)
    p.store.discard(id, device)
    p.press("Show handled notes")
    p.browser.wait_for(f"{listed()} === 1", what="the discarded note listed")
    open_row(p, "discarded a while ago")
    p.press("Restore this note")
    p.browser.wait_for(f"{STATUS} === 'Note restored'", what="the restore")
    assert p.store.get(id).state == "open"


def test_neither_control_is_offered_on_notes_not_this_devices_to_change(phone):
    """No Discard on an open note another device sent, or the CLI did, which
    say instead that they were sent from another device, and no Restore on
    this device's note that triage discarded or filed, which say nothing of
    the kind. Rejects a phone reaching notes it did not send or decisions
    made elsewhere, and a foot row silent on why it offers nothing."""
    p = phone()
    p.open()
    device = p.browser.evaluate(DEVICE)
    stored_note(p, "from another phone", ELSEWHERE)
    stored_note(p, "from the terminal", None)
    triaged = stored_note(p, "discarded by triage", device)
    p.store.triage(triaged, state="discarded")
    filed = stored_note(p, "filed by triage", device)
    p.store.triage(filed, state="filed", targets=["arc:tray::x.md"])
    p.press("Show handled notes")
    p.browser.wait_for(f"{listed()} === 4", what="the four notes")
    offered = f"!!({control('Discard this note')} ?? {control('Restore this note')})"
    elsewhere = f"{mirrored_text()}.includes('Sent from another device')"
    for first_line, sent_elsewhere in (
        ("from another phone", True),
        ("from the terminal", True),
        ("discarded by triage", False),
        ("filed by triage", False),
    ):
        open_row(p, first_line)
        time.sleep(0.3)
        assert not p.browser.evaluate(offered), first_line
        assert p.browser.evaluate(elsewhere) is sent_elsewhere, first_line


def test_holding_record_past_its_length_drops_the_recording(phone):
    """Record held for the hold's length while recording stops and drops
    the recording: nothing is queued or uploaded, with Link on nothing joins
    the composer, and letting go after it starts nothing. Rejects a hold
    that sends, joins the note, or starts a new recording."""
    p = phone(discard_hold_ms=HOLD)
    p.open()
    for name, linked in (
        ("Stop recording", False),
        ("Stop recording into the note", True),
    ):
        if linked:
            p.press(LINK)
        p.press("Start recording into the note" if linked else "Start recording")
        p.browser.wait_for(f"{RECORDING} === 'true'")
        time.sleep(1.2)

        def mid_hold():
            p.browser.wait_for(
                f"!{control('Discard recording')}", what="the hold shown", timeout=1
            )

        hold(p, name, HOLD / 1000 + 0.6, during=mid_hold)
        p.browser.wait_for(f"{STATUS} === 'Recording discarded'", what="the drop")
        time.sleep(0.5)
        assert p.browser.evaluate(RECORDING) == "false"
        assert p.queue() == [] and p.items() == []
        assert composer(p)["parts"] == []
        assert p.browser.evaluate(f"{removes(p, 'recording')}") == 0
    assert p.proxy.puts == []


def test_a_tap_on_record_still_stops_and_sends(phone):
    """A press on Record shorter than a tap while recording stops it and
    sends the recording. Rejects a hold gesture that swallows taps."""
    p = phone(discard_hold_ms=HOLD)
    p.open()
    p.press("Start recording")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(1.2)
    hold(p, "Stop recording", 0.1)
    p.browser.wait_for(f"{RECORDING} === 'false'", what="the recording stopped")
    [item] = received(p)
    assert [part.kind for part in item.parts] == ["audio"]


def test_letting_go_before_the_hold_completes_keeps_recording(phone):
    """Let go after a tap's length but before the hold's, Record neither
    stops nor drops the recording, which then stops and sends as usual.
    Rejects a released hold that stops or discards."""
    p = phone(discard_hold_ms=HOLD)
    p.open()
    p.press("Start recording")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    time.sleep(0.5)
    hold(p, "Stop recording", 0.7)
    time.sleep(HOLD / 1000)
    assert p.browser.evaluate(RECORDING) == "true"
    assert p.browser.evaluate(STATUS) == "Still recording"
    assert p.browser.evaluate(f"!!{control('Discard recording')}")
    p.press("Stop recording")
    p.browser.wait_for(f"{RECORDING} === 'false'")
    [item] = received(p)
    assert item.parts[0].duration >= 2


def test_the_new_controls_have_roles_and_names_and_discard_recording_works(phone):
    """Undo, Discard and Restore on an opened row, and Discard recording
    while recording, are buttons with those names; Discard recording,
    activated as a key or a screen reader does, drops the recording.
    Rejects controls a screen reader cannot find, and a hold with no
    equivalent for those who cannot hold."""
    p = phone()
    p.open()
    device = p.browser.evaluate(DEVICE)
    type_note(p, "named controls")
    p.press("Send")
    received(p)
    assert ax_controls(p).get("Undo", ("",))[0] == "button"
    open_row(p, "named controls")
    assert ax_controls(p).get("Discard this note", ("",))[0] == "button"
    gone = stored_note(p, "restorable", device)
    p.store.discard(gone, device)
    p.press("Show handled notes")
    p.browser.wait_for(f"{listed()} === 2", what="both notes")
    open_row(p, "restorable")
    assert ax_controls(p).get("Restore this note", ("",))[0] == "button"

    p.press("Start recording")
    p.browser.wait_for(f"{RECORDING} === 'true'")
    p.browser.wait_for(f"!!{control('Discard recording')}", what="Discard recording")
    assert ax_controls(p).get("Discard recording", ("",))[0] == "button"
    time.sleep(1)
    p.press("Discard recording")
    p.browser.wait_for(f"{STATUS} === 'Recording discarded'", what="the drop")
    assert p.browser.evaluate(RECORDING) == "false"
    assert p.queue() == [] and len(p.items()) == 2


# Makes IndexedDB's add throw while window.__failAdds is set, as a full or
# broken store does.
FAIL_ADDS = """
window.__failAdds = false;
const add = IDBObjectStore.prototype.add;
IDBObjectStore.prototype.add = function (...args) {
  if (window.__failAdds) throw new DOMException("the store is full", "QuotaExceededError");
  return add.apply(this, args);
};
"""


def test_a_note_that_cannot_be_queued_stays_in_the_composer(phone, tmp_path):
    """When the phone cannot queue a note, Send says it could not, and the
    composer gets its text, photo and Link back, with no Undo offered and
    nothing queued; once the store takes writes again, Send sends it.
    Rejects reporting a lost note as queued."""
    p = phone()
    p.inject(FAIL_ADDS)
    p.open()
    type_note(p, "kept when queueing fails")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.browser.evaluate("window.__failAdds = true")
    p.press("Send")
    p.browser.wait_for(f"{STATUS}.startsWith('Could not queue')", what="the failure")
    assert p.browser.evaluate(TEXT) == "kept when queueing fails"
    assert p.browser.evaluate(f"{removes(p, 'photo')}") == 1
    assert p.browser.evaluate(f"{control(LINK)}.getAttribute('aria-pressed')") == "true"
    assert not p.browser.evaluate(f"!!{control('Undo')}")
    assert p.queue() == []

    p.browser.evaluate("window.__failAdds = false")
    p.press("Send")
    [item] = received(p)
    assert item.body == "kept when queueing fails" and len(item.parts) == 1
