"""This device's notes on the phone: the device ID a note carries, Undo
after a capture or a discard, Discard draft and its Undo, Discard and
Restore on an opened row, and Record held to discard a recording, in a
headless browser against the real service."""

import json
import time

from conftest import control, mirrored_text
from test_composer import (
    LINK,
    RECORDING,
    photos,
    queue_empty,
    removes,
    type_note,
)

STATUS = "document.getElementById('status').textContent"
TEXT = "document.getElementById('text').value"


def received(p, count=1):
    items = p.wait_items(count)
    queue_empty(p)
    return items


def composer(p):
    """What the composer holds: its text, and its parts' kinds and digests
    as the stored draft has them, each with its bytes' length."""
    return p.browser.evaluate(
        f"""import('/queue.js').then((q) => q.loadDraft()).then(async (d) => ({{
              text: {TEXT},
              parts: await Promise.all(d.parts.map(async (part) =>
                [part.kind, part.sha256, (await part.blob.arrayBuffer()).byteLength]))}}))"""
    )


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


# The composer's parts as the mirror names their remove controls, in order.
PARTS = (
    "[...document.querySelectorAll('#tree button')]"
    ".map((e) => e.textContent).filter((t) => /^Remove (photo|recording) /.test(t))"
)
LINKED = f"{control(LINK)}.getAttribute('aria-pressed')"


def test_discard_draft_empties_the_composer_and_undo_puts_it_back(phone, tmp_path):
    """While a recording into the note runs, Discard draft is not offered,
    and the recording joins the composer. With text, a photo, that
    recording and another photo, Link on by itself, Discard draft empties
    the composer and the stored draft and turns Link off, the receipt
    saying "Draft discarded" with Undo; Undo puts back the text, the parts
    in their order with their bytes, and Link on. Rejects a recording in
    progress discarded with the draft, a draft emptied on screen but kept
    in store, and an Undo that loses a part, their order or Link's state."""
    p = phone()
    p.open()
    type_note(p, "the shed door, before the hinges\n")
    first, second = photos(p, tmp_path, 2)
    p.choose("#photo-input", [first])
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    p.browser.wait_for(f"!!{control('Discard draft')}", what="Discard draft")
    p.press("Start recording into the note")
    p.browser.wait_for(f"{RECORDING} === 'true'", what="the recording")
    p.browser.wait_for(f"!{control('Discard draft')}", what="Discard draft gone")
    time.sleep(0.5)
    p.press("Stop recording into the note")
    p.browser.wait_for(f"{RECORDING} === 'false'", what="the recording saved")
    p.choose("#photo-input", [second])
    p.browser.wait_for(f"{removes(p, 'photo')} === 2", what="the second photo")
    names = p.browser.evaluate(PARTS)
    assert [name.split(" ")[1] for name in names] == ["photo", "recording", "photo"]
    before = composer(p)
    assert [kind for kind, _, _ in before["parts"]] == ["image", "audio", "image"]
    assert p.browser.evaluate(LINKED) == "true"

    p.press("Discard draft")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    assert p.browser.evaluate(STATUS).startswith("Draft discarded")
    assert composer(p) == {"text": "", "parts": []}
    p.browser.wait_for(f"{LINKED} === 'false'", what="Link off")

    p.press("Undo")
    p.browser.wait_for(f"{STATUS} === 'The draft is back'", what="the draft back")
    assert composer(p) == before
    assert p.browser.evaluate(PARTS) == names
    assert p.browser.evaluate(LINKED) == "true"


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
    # The mirror shows a frame after the page's state changes, and the
    # frame from before Send holds the photo and Link too: the composer is
    # read from the frame whose notice says the note could not be queued.
    p.browser.wait_for(
        f"{mirrored_text()}.some((t) => t?.startsWith('Could not queue'))",
        what="the failure shown",
    )
    assert p.browser.evaluate(STATUS).startswith("Could not queue")
    assert p.browser.evaluate(TEXT) == "kept when queueing fails"
    assert p.browser.evaluate(
        f"[{removes(p, 'photo')}, {control(LINK)}.getAttribute('aria-pressed'),"
        f" !!{control('Undo')}]"
    ) == [1, "true", False]
    assert p.queue() == []

    p.browser.evaluate("window.__failAdds = false")
    p.press("Send")
    [item] = received(p)
    assert item.body == "kept when queueing fails" and len(item.parts) == 1


def open_row(p, first_line):
    p.press(first_line)
    p.browser.wait_for(
        "[...document.querySelectorAll('#tree button')].some((b) =>"
        f" b.textContent === {json.dumps(first_line)}"
        " && b.getAttribute('aria-expanded') === 'true')",
        what=f"the row {first_line!r} open",
    )
