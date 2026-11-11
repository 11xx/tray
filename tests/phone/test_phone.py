"""The phone app, driven in a headless browser against the real service."""

import hashlib
from pathlib import Path

from conftest import control, mirrored_text

from tray.store import NOTE_SCHEMA

ROOT = Path(__file__).parents[2]
PHONE = ROOT / "src" / "tray" / "phone"
KIT = ROOT / "phone"
DASHES = ("\u2013", "\u2014")  # en dash, em dash


def store_note(store, text="", audio=None, source="cli", id=None):
    """Store a note as a client would: its recording's blob, then its
    manifest."""
    parts = []
    if audio is not None:
        store.put_blob(audio, "audio/webm")
        blob = "sha256:" + hashlib.sha256(audio).hexdigest()
        parts.append({"kind": "audio", "blob": blob, "type": "audio/webm"})
    manifest = {"schema": NOTE_SCHEMA, "source": source, "text": text, "parts": parts}
    store.create(manifest, id=id)


def interface_files():
    app = (
        path
        for path in PHONE.iterdir()
        if path.suffix in (".html", ".js", ".css", ".webmanifest")
    )
    kit = (path for path in KIT.rglob("*") if path.suffix in (".c", ".h"))
    return sorted([*app, *kit])


def test_interface_text_has_no_en_or_em_dashes():
    """No HTML, JS, CSS or manifest file of the app, and no C source or
    header of its screen module, holds an en or em dash. Rejects dashes in
    interface strings, wherever the screen draws them from."""
    assert {path.suffix for path in interface_files()} == {
        ".html",
        ".js",
        ".css",
        ".webmanifest",
        ".c",
        ".h",
    }
    for path in interface_files():
        text = path.read_text(encoding="utf-8")
        assert not [dash for dash in DASHES if dash in text], path.name


INTERACTIVE = {
    "button",
    "textbox",
    "combobox",
    "checkbox",
    "radio",
    "link",
    "DisclosureTriangle",
}


def test_every_control_has_an_accessible_name(phone):
    """Every control in the accessibility tree has a role and a name: each
    destination, the record control, the note field, Send, the failed
    notice's Retry, a failed queue entry, which opens to why it failed and
    its Discard, the microphone picker and each choice of Photos and Theme,
    with no control that shows or hides the settings. Rejects controls a
    screen reader cannot find or announce, such as one drawn on the canvas
    alone, and a failed note whose reason a screen reader never hears."""
    p = phone()
    p.open()
    p.browser.evaluate(
        """import('/queue.js').then(async (q) => {
             const id = '20261108T120000Z-test';
             await q.addText({id, text: 'x', hint: null, created: '2026-11-08T12:00:00Z'});
             await q.update(id, {state: 'refused', error: 'refused for the test'});
           })"""
    )
    p.browser.wait_for(f"!!{control('Retry')}", what="the notice's Retry")
    p.browser.wait_for("!document.getElementById('mic-choice').hidden")
    nodes = p.browser.call("Accessibility.getFullAXTree")["nodes"]
    shown = [
        node
        for node in nodes
        if not node.get("ignored") and node.get("role", {}).get("value") in INTERACTIVE
    ]
    controls = [
        (node["role"]["value"], node.get("name", {}).get("value", "")) for node in shown
    ]
    assert all(name.strip() for _, name in controls), controls
    for expected in [
        ("button", "arc"),
        ("button", "karst"),
        ("button", "Start recording"),
        ("textbox", "Note"),
        ("button", "Send"),
        ("button", "Retry"),
        ("button", "x"),
        ("combobox", "Microphone"),
        ("radio", "Smaller"),
        ("radio", "Original"),
        ("radio", "System"),
        ("radio", "Light"),
        ("radio", "Dark"),
    ]:
        assert expected in controls, (expected, controls)
    assert not [name for _, name in controls if name == "Settings"], controls
    p.press("x")
    p.browser.wait_for(f"!!{control('Discard this note')}", what="the note opened")
    nodes = p.browser.call("Accessibility.getFullAXTree")["nodes"]
    heard = {
        (node.get("role", {}).get("value"), node.get("name", {}).get("value", ""))
        for node in nodes
        if not node.get("ignored")
    }
    assert ("button", "Discard this note") in heard
    assert [name for _, name in heard if name == "Refused for the test."], heard


def test_the_service_worker_precaches_every_app_file():
    """The service worker's shell lists every file of the app but itself.
    Rejects a file added to the app that is missing offline."""
    source = (PHONE / "sw.js").read_text()
    shell = source.split("const SHELL = [", 1)[1].split("];", 1)[0]
    listed = {name.strip().strip('"/') for name in shell.split(",") if name.strip()}
    shipped = {path.name for path in PHONE.iterdir() if path.name != "sw.js"}
    assert listed == shipped


def test_a_tap_on_the_dock_reaches_its_control_at_any_scroll(phone):
    """With the content scrolled under the dock, the point at the middle of
    the record bar and of each destination belongs to that control's own
    element, not to a list item or a field beneath it. Rejects a dock whose
    taps land on the content it covers."""
    p = phone()
    for n in range(12):
        store_note(p.store, f"note number {n}", source="phone")
    p.open()
    p.browser.wait_for(f"{mirrored_text()}.filter(Boolean).length >= 12")
    for scroll in (0, 400, 99999):
        p.browser.evaluate(f"document.getElementById('scroller').scrollTo(0, {scroll})")
        p.browser.evaluate(
            "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
        )
        hits = p.browser.evaluate(
            """['Start recording', 'arc', 'karst'].map((name) => {
                 const e = [...document.querySelectorAll('#tree button')]
                   .find((b) => b.textContent === name);
                 const box = e.getBoundingClientRect();
                 return document.elementFromPoint(box.x + box.width / 2,
                                                  box.y + box.height / 2) === e;
               })"""
        )
        assert hits == [True, True, True], scroll
