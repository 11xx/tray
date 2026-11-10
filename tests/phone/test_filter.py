"""The recent list shows open notes by default, and Handled, a toggle at its
head, adds the handled ones; the choice is kept on the phone."""

import json
from datetime import UTC, datetime, timedelta

from conftest import control, listed, mirrored_text

from tray.store import NOTE_SCHEMA

TOGGLE = "Show handled notes"
PRESSED = f"{control(TOGGLE)}?.getAttribute('aria-pressed')"


def ids(p, *texts):
    """Stores a note for each of TEXTS, oldest first, and answers their IDs."""
    return [p.note(text)[0]["id"] for text in texts]


def shown(p, name):
    return p.browser.evaluate(f"!!{control(name)}")


def test_the_default_view_hides_a_handled_note(phone):
    """With one note open and one triaged done, the recent list holds only
    the open one, its count saying 1, and Handled is not pressed. Rejects a
    list that shows every note whatever its state."""
    p = phone()
    _, done_id = ids(p, "still to do", "already done")
    p.store.triage(done_id, state="done")
    p.open()
    p.browser.wait_for(f"!!{control('still to do')}", what="the open note")
    assert p.browser.evaluate(listed()) == 1
    assert not shown(p, "already done")
    assert p.browser.evaluate(PRESSED) == "false"


def test_handled_shows_a_handled_note_and_survives_a_reload(phone):
    """Pressing Handled adds the triaged note to the list; after a reload the
    list still holds it and Handled is still pressed, and pressing it again
    hides the note. Rejects a toggle that does nothing, and a choice that a
    relaunch forgets."""
    p = phone()
    _, done_id = ids(p, "still to do", "already filed")
    p.store.triage(done_id, state="filed", targets=["arc:tray::x.md"])
    p.open()
    p.browser.wait_for(f"!!{control('still to do')}", what="the open note")
    p.press(TOGGLE)
    p.browser.wait_for(f"{listed()} === 2", what="the handled note")
    assert shown(p, "already filed")
    assert p.browser.evaluate(PRESSED) == "true"
    p.browser.reload()
    p.browser.wait_for(f"{listed()} === 2", what="the handled note after a reload")
    assert p.browser.evaluate(PRESSED) == "true"
    p.press(TOGGLE)
    p.browser.wait_for(f"{listed()} === 1", what="the open note alone")
    assert not shown(p, "already filed")


def test_a_note_triaged_elsewhere_leaves_the_open_view_live(phone):
    """With the page open on two open notes, one of them opened, triaging
    that one through the store takes it out of the list without a reload:
    the list's items say a set size of 1, and no row is left open; shown
    again with Handled, it comes back folded. Rejects a default view that
    keeps a triaged note until the page reloads, and an opened row that
    stays open after its item left the list."""
    p = phone()
    _, triaged = ids(p, "keep me", "triage me")
    p.open()
    p.browser.wait_for(f"{listed()} === 2", what="both notes")
    p.press("triage me")
    p.browser.wait_for(
        f"{control('triage me')}?.getAttribute('aria-expanded') === 'true'",
        what="the opened row",
    )
    p.browser.evaluate("window.__same = true")
    p.store.triage(triaged, state="discarded")
    p.browser.wait_for(f"{listed()} === 1", timeout=10, what="the triaged note to go")
    assert not shown(p, "triage me")
    assert shown(p, "keep me")
    assert not p.browser.evaluate(
        "!!document.querySelector('#tree [aria-expanded=true]')"
    )
    assert p.browser.evaluate("window.__same") is True
    p.press(TOGGLE)
    p.browser.wait_for(f"!!{control('triage me')}", what="the handled note")
    assert (
        p.browser.evaluate(f"{control('triage me')}.getAttribute('aria-expanded')")
        == "false"
    )


def test_the_empty_open_view_points_to_handled(phone):
    """With every note handled, the list says nothing is waiting and names
    Handled as the way to the rest. Rejects an empty state that says there
    are no notes at all, or offers nothing."""
    p = phone()
    [done] = ids(p, "already done")
    p.store.triage(done, state="done")
    p.open()
    empty = f"{mirrored_text()}.find((t) => t?.startsWith('Record or type a note'))"
    p.browser.wait_for(f"!!{empty}", what="the empty open view")
    headings = "[...document.querySelectorAll('#tree h2')].map((e) => e.textContent)"
    assert "Nothing waiting" in p.browser.evaluate(headings)
    said = p.browser.evaluate(empty)
    assert said.endswith("Handled shows notes already filed, done or discarded.")
    p.press(TOGGLE)
    p.browser.wait_for(f"!!{control('already done')}", what="the handled note")


def test_handled_is_a_named_toggle_in_the_mirror(phone):
    """Handled reaches the accessibility tree as a button named "Show handled
    notes" with aria-pressed, false and then true once pressed. Rejects a
    control drawn on the canvas alone, one without a name, or a plain button
    that does not say whether it is on."""
    p = phone()
    p.open()
    p.browser.wait_for(f"!!{control(TOGGLE)}", what="the toggle")
    tag = p.browser.evaluate(f"{control(TOGGLE)}.tagName")
    assert tag == "BUTTON"

    def node():
        nodes = p.browser.call("Accessibility.getFullAXTree")["nodes"]
        [found] = [
            n
            for n in nodes
            if not n.get("ignored")
            and n.get("name", {}).get("value") == TOGGLE
            and n["role"]["value"] not in ("StaticText", "InlineTextBox")
        ]
        props = {prop["name"]: prop["value"]["value"] for prop in found["properties"]}
        return found["role"]["value"], props.get("pressed")

    role, pressed = node()
    assert role == "button", role
    assert pressed in ("false", False), pressed
    p.press(TOGGLE)
    p.browser.wait_for(f"{PRESSED} === 'true'", what="the pressed toggle")
    assert node()[1] in ("true", True), json.dumps(node())


def test_a_day_heading_lies_apart_from_a_handled_row_above_it(phone):
    """With Handled on, a day's heading after a handled note, which lies
    flat, keeps 10 px more above it, as after an open slip: the next day's
    row starts 38 px under the row above. Rejects a heading pressed against
    a flat row, 28 px under it."""
    p = phone()
    yesterday = (datetime.now(UTC) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for text, created in (("filed yesterday", yesterday), ("filed today", None)):
        manifest = {"schema": NOTE_SCHEMA, "source": "cli", "text": text, "parts": []}
        if created:
            manifest["created"] = created
        item, _ = p.store.create(manifest)
        p.store.triage(item["id"], state="done")
    p.open()
    p.press(TOGGLE)
    p.browser.wait_for(f"!!{control('filed yesterday')}", what="the handled rows")

    def box(name):
        return p.browser.evaluate(
            f"(() => {{ const b = {control(name)}.getBoundingClientRect();"
            " return [b.top, b.bottom]; })()"
        )

    assert box("filed yesterday")[0] - box("filed today")[1] == 38
