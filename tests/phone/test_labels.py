"""The hint labels on the phone: Add opens a field in the row that adds one at
its end, a label held past a tap is removed with Undo, and a note keeps the
hint it was made with, in a headless browser against the real service."""

import json

from conftest import control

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
