"""The recent list shows open notes by default, and Handled, a toggle at its
head, adds the handled ones; the choice is kept on the phone."""

import json
from datetime import UTC, datetime, timedelta

from conftest import control

from tray.store import NOTE_SCHEMA

TOGGLE = "Show handled notes"
PRESSED = f"{control(TOGGLE)}?.getAttribute('aria-pressed')"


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
