"""The recent list shows open notes by default, and Handled, a toggle at its
head, adds the handled ones; the choice is kept on the phone."""

import json

from conftest import control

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
