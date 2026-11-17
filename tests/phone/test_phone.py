"""The phone app, driven in a headless browser against the real service."""

import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

from conftest import SPEED, control, mirrored_text
from test_composer import type_note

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


ONLINE = "window.dispatchEvent(new Event('online'))"

EBML = [0x1A, 0x45, 0xDF, 0xA3]


def entries_where(condition):
    """An expression for the IDs of the queue's entries, as {ids}, once
    CONDITION(entries) holds, and null before."""
    return (
        "import('/queue.js').then((q) => q.list()).then((entries) =>"
        f" ({condition})(entries) ? {{ids: entries.map((e) => e.id)}} : null)"
    )


def queued_ids(phone, condition, what=None):
    return phone.browser.wait_for(entries_where(condition), what=what)["ids"]


def test_a_voice_capture_becomes_one_item_with_the_recorded_bytes(phone):
    """A capture of about a second becomes one phone note whose one audio part's
    blob is byte-identical to the queued Blob, with the picked destination
    as its hint and its duration set. Rejects a dropped or mangled hint and
    a body re-encoded on the way."""
    p = phone(hints=["arc", "été"])
    p.proxy.fail_puts = True
    p.quicken()
    p.open()
    p.press("été")
    p.record(0.8)
    [id] = queued_ids(p, "(es) => es.length === 1 && es[0].error", "a failed upload")
    blob = p.browser.evaluate(
        """import('/queue.js').then(async (q) => {
             const [entry] = await q.list();
             const [part] = entry.parts;
             const head = new Uint8Array(await part.blob.slice(0, 4).arrayBuffer());
             return {sha: await q.sha256(part.blob), size: part.blob.size,
                     head: [...head], recorded: part.sha256};
           })"""
    )
    assert blob["head"] == EBML and blob["size"] > 1000
    assert blob["sha"] == blob["recorded"]

    p.proxy.fail_puts = False
    p.browser.evaluate(ONLINE)
    [item] = p.wait_items(1)
    queued_ids(p, "(es) => es.length === 0")
    stored = p.store.blob_path(blob["sha"]).read_bytes()
    assert hashlib.sha256(stored).hexdigest() == blob["sha"]
    [part] = item.parts
    assert part.blob == "sha256:" + blob["sha"]
    assert (item.id, item.source, item.hint) == (id, "phone", "été")
    assert part.duration in (1, 2)
    [put] = p.proxy.puts_to(id)
    assert put["status"] == 201


def test_a_capture_made_offline_survives_a_reload_and_uploads_once(phone):
    """With the service unreachable a capture stays queued in IndexedDB
    through a reload, the page coming from the service worker's cache; when
    the service is back and the page hears `online` it uploads exactly once,
    and later loads send nothing more. Rejects an in-memory queue and a
    double upload."""
    p = phone()
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    p.proxy.stop()
    p.record(0.6)
    [id] = queued_ids(p, "(es) => es.length === 1 && es[0].error", "a queued capture")
    p.browser.reload()
    assert [(e["id"], e["state"]) for e in p.queue()] == [(id, "ready")]
    assert p.items() == []

    p.proxy.start()
    p.browser.evaluate(ONLINE)
    [item] = p.wait_items(1)
    assert item.id == id
    queued_ids(p, "(es) => es.length === 0")
    p.browser.reload()
    p.browser.evaluate(ONLINE)
    time.sleep(0.3)
    assert [put["status"] for put in p.proxy.puts_to(id)] == [201]
    assert len(p.items()) == 1


# Makes each AbortSignal.timeout a tenth as long, so the page gives up on
# a silent service sooner, well inside the Undo window; holds Background
# Sync off, so the page's own upload is the one that meets the silence;
# and keeps each receipt and message the page says.
SILENCE = """(() => {
  const timeout = AbortSignal.timeout;
  AbortSignal.timeout = (wait) => timeout.call(AbortSignal, wait / SPEED);
  SyncManager.prototype.register = () => Promise.resolve();
  window.__said = [];
  addEventListener("DOMContentLoaded", () => new MutationObserver(() =>
    window.__said.push(document.getElementById("status").textContent))
    .observe(document.getElementById("status"), {childList: true, characterData: true, subtree: true}));
})()""".replace("SPEED", str(SPEED))


def test_a_capture_the_service_never_answers_is_kept_within_its_undo(phone):
    """With the service's address taking requests but never answering, a
    note's upload is given up, so its receipt turns to "Note kept" while it
    shows; the note stays queued and goes once the service answers again.
    Rejects an upload that waits on the silence, leaving the receipt saying
    sent. How soon it gives up is the next test's."""
    p = phone()
    p.inject(SILENCE)
    p.open()
    answer = threading.Event()
    p.proxy.before = lambda method, path: method == "PUT" and answer.wait(30)
    type_note(p, "said into the silence")
    p.press("Send")
    [id] = queued_ids(
        p, "(es) => es.length === 1 && es[0].error", "the upload given up"
    )
    assert "Note kept. text" in p.browser.evaluate("window.__said")
    assert p.items() == []

    p.proxy.before = None
    answer.set()
    p.browser.evaluate(ONLINE)
    [item] = p.wait_items(1)
    queued_ids(p, "(es) => es.length === 0")
    assert (item.id, item.body) == (id, "said into the silence")


# Drains one queued note of a photo of %d bytes under node, queue.js stubbed
# and the service answering at once, and writes how long each request may
# take, as [method, path, milliseconds].
BOUNDS = """
import {registerHooks} from "node:module";
const queue = `export const list = async () => [{id: "20261110T120000Z-slow", state: "ready",
  created: "2026-11-10T12:00:00Z", text: "", device: "d", parts: [{kind: "image", type: "image/jpeg",
  sha256: "ab", blob: new Blob([new Uint8Array(%d)])}]}];
export const sha256 = async () => "cd";
export const remove = async () => {};
export const update = async () => {};`;
registerHooks({resolve: (specifier, context, next) => specifier === "./queue.js"
  ? {url: `data:text/javascript,${encodeURIComponent(queue)}`, shortCircuit: true}
  : next(specifier, context)});
const bounds = [];
const timeout = AbortSignal.timeout;
AbortSignal.timeout = (wait) => Object.assign(timeout.call(AbortSignal, 1e9), {wait});
globalThis.fetch = async (path, init) => {
  bounds.push([init.method, path, init.signal?.wait ?? null]);
  return new Response(init.method === "HEAD" ? null : JSON.stringify({digest: "sha256:cd"}),
                      {status: init.method === "HEAD" ? 404 : 201});
};
const {drain} = await import(%s);
await drain();
process.stdout.write(JSON.stringify(bounds));
"""


def test_an_upload_may_take_as_long_as_its_body_needs_on_a_slow_link(node):
    """Asking the service whether it holds a blob is given up before the
    default Undo window of 8 s ends; putting a 4 MiB photo is not, before
    it could reach the service on a link of 64 kbit/s. Rejects one bound
    for every request, which cuts a large photo off on a slow link every
    time it is tried, and no bound at all."""
    size = 4 << 20
    script = BOUNDS % (size, json.dumps((PHONE / "upload.js").as_uri()))
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    asked = json.loads(done.stdout)
    assert [(method, path) for method, path, _ in asked] == [
        ("HEAD", "/blobs/ab"),
        ("PUT", "/blobs/ab"),
        ("PUT", "/items/20261110T120000Z-slow"),
    ]
    head, photo, note = (bound for *_, bound in asked)
    assert None not in (head, photo, note), "a request without a bound"
    assert head < 8000 and note < 8000
    assert photo > size / 8000 * 1000


def test_drains_at_the_same_time_send_an_entry_once(phone):
    """Drains started together, as the page's and the service worker's can
    be, take turns, so a queued entry is sent once. Rejects drains that each
    send what they listed before the other removed it."""
    p = phone()
    p.open()
    p.proxy.fail_puts = True
    p.browser.evaluate("document.getElementById('text').value = 'once'")
    p.press("Send")
    [id] = queued_ids(p, "(es) => es.length === 1 && es[0].error", "a queued entry")
    p.proxy.fail_puts = False
    p.browser.evaluate(
        "import('/upload.js').then((u) => Promise.all([u.drain(), u.drain(), u.drain()]))"
    )
    queued_ids(p, "(es) => es.length === 0")
    assert [put["status"] for put in p.proxy.puts_to(id)] == [201]


def test_a_recording_cut_off_by_a_reload_is_kept(phone):
    """Chunks reach IndexedDB as they are recorded, so a page reloaded
    mid-recording leaves audio that the next load finishes and uploads.
    Rejects chunks held in memory until stop."""
    p = phone()
    p.quicken()
    p.open()
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(0.6)
    p.browser.reload()
    [item] = p.wait_items(1)
    [part] = item.parts
    audio = p.store.blob_path(part.hex).read_bytes()
    assert item.source == "phone" and list(audio[:4]) == EBML
    assert part.duration in (0, 1)
