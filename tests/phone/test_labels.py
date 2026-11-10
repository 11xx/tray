"""The hint labels on the phone: Add opens a field in the row that adds one at
its end, a label held past a tap is removed with Undo, and a note keeps the
hint it was made with, in a headless browser against the real service."""

import json
import time

from conftest import control
from test_composer import queue_empty, type_note
from test_discard import hold

SEED = ["arc", "karst", "garden"]
FIELD = "document.getElementById('hint')"
STATUS = "document.getElementById('status').textContent"
SHOWN = "[...document.querySelectorAll('#tree .scrolls > button[aria-pressed]')]"


def labels(p):
    """The labels the row shows, in their order."""
    return p.browser.evaluate(f"{SHOWN}.map((e) => e.firstChild.data)")


def shows(p, names):
    """Waits for the row to show NAMES, in their order."""
    shown = json.dumps(json.dumps(names, separators=(",", ":")))
    p.browser.wait_for(
        f"JSON.stringify({SHOWN}.map((e) => e.firstChild.data)) === {shown}",
        what=f"the row showing {names}",
    )


def add(p, text):
    """Opens the field with Add, types TEXT into it and presses Enter."""
    p.press("Add a label")
    p.browser.wait_for(
        f"!{FIELD}.hidden && document.activeElement === {FIELD}", what="the field"
    )
    p.browser.evaluate(
        f"""(() => {{ const field = {FIELD}; field.value = {json.dumps(text)};
             field.dispatchEvent(new Event('input'));
             field.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}})); }})()"""
    )


def opened(p):
    p.open()
    shows(p, SEED)


def test_add_opens_a_field_that_adds_a_label_at_the_rows_end(phone):
    """Add, at the row's start, opens a focused field in its place; Enter
    adds the label typed, its whitespace collapsed, at the row's end, in the
    service's list, and closes the field. Picking a label leaves the row's
    order as it is. Rejects a label kept on the phone alone, one put
    anywhere but the end, and a row that moves the picked label first."""
    p = phone(hints=SEED)
    opened(p)
    assert p.browser.evaluate(
        "[...document.querySelectorAll('#tree .scrolls > button')][0].textContent"
    ) == ("Add a label")
    p.press("garden")
    add(p, "  mahaf  ")
    shows(p, [*SEED, "mahaf"])
    assert p.store.hints(SEED) == [*SEED, "mahaf"]
    p.browser.wait_for(f"{FIELD}.hidden", what="the field closed")
    pressed = f"{control('garden')}.getAttribute('aria-pressed')"
    assert p.browser.evaluate(pressed) == "true"
    p.press("mahaf")
    assert labels(p) == [*SEED, "mahaf"]


def test_an_empty_or_duplicate_label_is_refused_with_a_word(phone):
    """An empty label, or one the row holds in another case, is refused in
    the notice, and the field stays open with what was typed; nothing
    reaches the list. Rejects a blank chip, a near-duplicate, and a refusal
    that throws the typing away."""
    p = phone(hints=SEED)
    opened(p)
    add(p, "   ")
    p.browser.wait_for(f"{STATUS} === 'Type a label to add'", what="the word")
    add_again = f"{FIELD}.value = 'Garden'; {FIELD}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter'}}))"
    p.browser.evaluate(add_again)
    p.browser.wait_for(f"{STATUS} === 'garden is already a label'", what="the word")
    assert p.browser.evaluate(f"!{FIELD}.hidden && {FIELD}.value") == "Garden"
    assert labels(p) == SEED
    assert not p.store.path("hints.json").exists()


def test_a_label_held_is_removed_and_undo_brings_it_back_in_place(phone):
    """A label held past a tap leaves the row and the service's list at
    once, unpicked, with the receipt "Label removed" naming it and Undo;
    Undo puts it back in its place. A tap picks and never removes. Rejects
    a removal with no way back, an Undo that appends the label, and a hold
    that picks the label after it."""
    p = phone(hints=SEED)
    opened(p)
    hold(p, "karst", 0.1)
    pressed = f"{control('karst')}.getAttribute('aria-pressed')"
    p.browser.wait_for(f"{pressed} === 'true'", what="karst picked by a tap")
    p.press("karst")
    hold(p, "karst", 0.8)
    shows(p, ["arc", "garden"])
    assert p.store.hints(SEED) == ["arc", "garden"]
    p.browser.wait_for(f"{STATUS} === 'Label removed. karst'", what="the receipt")
    assert p.browser.evaluate(f"{control('garden')}.getAttribute('aria-pressed')") == (
        "false"
    )
    p.press("Undo")
    shows(p, SEED)
    assert p.store.hints(SEED) == SEED


def test_a_queued_note_keeps_a_hint_removed_before_it_is_sent(phone):
    """A note queued for a label keeps that hint when the label is removed
    before the note reaches the service, and the next note goes with none.
    Rejects a queued note rewritten, or held back, for a label the list
    has lost."""
    p = phone(hints=SEED)
    opened(p)
    p.proxy.stop()
    p.press("garden")
    type_note(p, "Tie the bean poles")
    p.press("Send")
    p.browser.wait_for(
        "import('/queue.js').then((q) => q.list()).then((es) => es.length === 1)",
        what="the note queued",
    )
    p.store.remove_hint("garden", SEED)
    p.proxy.start()
    p.browser.evaluate("window.dispatchEvent(new Event('online'))")
    (item,) = p.wait_items(1)
    queue_empty(p)
    assert (item.body, item.hint) == ("Tie the bean poles", "garden")
    shows(p, ["arc", "karst"])
    time.sleep(0.3)
    type_note(p, "Order more twine")
    p.press("Send")
    items = p.wait_items(2)
    assert [item.hint for item in items if item.body == "Order more twine"] == [None]
