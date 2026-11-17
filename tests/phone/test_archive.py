"""Archive and Unarchive on an opened row, and Undo after an Archive, in a
headless browser against the real service."""

from conftest import control, listed
from test_discard import open_row

STATUS = "document.getElementById('status').textContent"


def test_archive_offers_undo_and_unarchive_brings_a_note_back(phone):
    """An open note another client sent offers Archive, which archives it
    on the service at once: it leaves the open list, and the receipt says
    "Note archived" with Undo, which brings it back to open. Archived again
    and opened under Handled, it offers Unarchive in Archive's place, which
    brings it back to open there. Rejects Archive scoped to this device's
    notes, an archive with no way back from the receipt, and an archived
    note Handled cannot return."""
    p = phone()
    [kept, aside] = [p.note(text, source="cli")[0]["id"] for text in ("kept", "aside")]
    p.open()
    open_row(p, "aside")
    p.press("Archive this note")
    p.browser.wait_for(f"{listed()} === 1", what="the note out of the open list")
    assert p.store.get(aside).state == "archived"
    assert p.browser.evaluate(STATUS) == "Note archived"
    p.press("Undo")
    p.browser.wait_for(f"{STATUS} === 'Note unarchived'", what="the undo")
    assert p.store.get(aside).state == "open"
    p.browser.wait_for(f"{listed()} === 2", what="the note back in the list")

    p.store.archive(aside)
    p.browser.wait_for(f"{listed()} === 1", what="the archive seen")
    p.press("Show handled notes")
    open_row(p, "aside")
    assert p.browser.evaluate(f"!{control('Archive this note')}")
    p.press("Unarchive this note")
    p.browser.wait_for(f"!!{control('Archive this note')}", what="the unarchive")
    assert p.store.get(aside).state == "open"
    assert p.store.get(kept).state == "open"
