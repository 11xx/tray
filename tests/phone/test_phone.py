"""The phone app, driven in a headless browser against the real service."""

import hashlib
import json
import re
import time
from pathlib import Path

import pytest
from conftest import control, listed, mirrored_text

from tray._version import version
from tray.store import NOTE_SCHEMA

ROOT = Path(__file__).parents[2]
PHONE = ROOT / "src" / "tray" / "phone"
KIT = ROOT / "phone"
DASHES = ("\u2013", "\u2014")  # en dash, em dash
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


def test_a_voice_capture_becomes_one_item_with_the_recorded_bytes(phone):
    """A capture of about 3 s becomes one phone note whose one audio part's
    blob is byte-identical to the queued Blob, with the picked destination
    as its hint and its duration set. Rejects a dropped or mangled hint and
    a body re-encoded on the way."""
    p = phone(destinations=["arc", "été"])
    p.proxy.fail_puts = True
    p.open()
    p.press("été")
    p.record(3)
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
    assert part.duration in (3, 4)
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
    p.record(1.5)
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
    time.sleep(1)
    assert [put["status"] for put in p.proxy.puts_to(id)] == [201]
    assert len(p.items()) == 1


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


def test_a_receipt_with_another_digest_keeps_the_entry(phone):
    """A 2xx whose receipt names a different digest leaves the entry queued,
    and only a matching receipt removes it. Rejects dequeueing on any 2xx."""
    p = phone()
    p.proxy.tamper = True
    p.open()
    p.browser.evaluate("document.getElementById('text').value = 'buy oat milk'")
    p.press("Send")
    [id] = queued_ids(p, "(es) => es.length === 1 && es[0].error", "a refused receipt")
    assert p.queue()[0]["error"] == "the receipt does not match what was sent"
    assert p.queue()[0]["state"] == "ready"
    assert [item.body for item in p.items()] == ["buy oat milk"]

    p.proxy.tamper = False
    p.browser.evaluate(ONLINE)
    queued_ids(p, "(es) => es.length === 0")
    assert p.proxy.puts_to(id)[-1]["status"] == 200


MEDIA_RECORDER_STARTS = """
window.__starts = 0;
const start = MediaRecorder.prototype.start;
MediaRecorder.prototype.start = function (...args) {
  window.__starts += 1;
  return start.apply(this, args);
};
"""


def test_a_share_or_a_launch_action_runs_once(phone):
    """/share?title&text&url queues one phone note of those lines, and
    /?action=record starts exactly one recording; each leaves the address at
    / so a reload repeats nothing. Rejects launch parameters acted on again
    by a reload."""
    p = phone()
    p.inject(MEDIA_RECORDER_STARTS)
    p.open("/share?title=T&text=X&url=U")
    assert p.browser.evaluate("location.pathname + location.search") == "/"
    [item] = p.wait_items(1)
    assert (item.source, item.body, item.parts) == ("phone", "T\nX\nU", ())
    p.browser.reload()
    time.sleep(1)
    assert len(p.items()) == 1 and len(p.proxy.puts) == 1

    p.open("/?action=record")
    assert p.browser.evaluate("location.pathname + location.search") == "/"
    assert p.browser.evaluate("document.body.dataset.recording") == "true"
    assert p.browser.evaluate("window.__starts") == 1
    p.press("Stop recording")
    p.browser.wait_for("document.body.dataset.recording === 'false'")
    p.browser.reload()
    time.sleep(1)
    assert p.browser.evaluate("window.__starts") == 0
    assert p.browser.evaluate("document.body.dataset.recording") != "true"


def test_a_recording_cut_off_by_a_reload_is_kept(phone):
    """Chunks reach IndexedDB as they are recorded, so a page reloaded
    mid-recording leaves audio that the next load finishes and uploads.
    Rejects chunks held in memory until stop."""
    p = phone()
    p.open()
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(2.5)
    p.browser.reload()
    [item] = p.wait_items(1)
    [part] = item.parts
    audio = p.store.blob_path(part.hex).read_bytes()
    assert item.source == "phone" and list(audio[:4]) == EBML
    assert part.duration in (1, 2, 3)


DEVICE_STUBS = """
window.__constraints = [];
const media = navigator.mediaDevices;
const getUserMedia = media.getUserMedia.bind(media);
media.getUserMedia = (constraints) => {
  window.__constraints.push(JSON.parse(JSON.stringify(constraints)));
  return getUserMedia({audio: true});
};
media.enumerateDevices = async () =>
  JSON.parse(sessionStorage.getItem("devices") ?? "[]").map(([deviceId, label]) =>
    ({deviceId, label, kind: "audioinput", groupId: ""}));
"""
DEVICES = [
    ["default", "Default"],
    ["phone", "Speakerphone"],
    ["bt", "Bluetooth headset"],
]


def mic_choices(p):
    return p.browser.evaluate(
        "[...document.getElementById('mic-choice').options].map((o) => o.text)"
    )


def offer(p, devices):
    """List DEVICES as the audio inputs and wait for the picker to show them."""
    p.browser.evaluate(
        f"""sessionStorage.setItem('devices', {json.dumps(json.dumps(devices))});
            navigator.mediaDevices.dispatchEvent(new Event('devicechange'))"""
    )
    p.browser.wait_for(
        "document.getElementById('mic-choice').options.length > 1",
        what="the picker's choices",
    )


def choose_mic(p, value):
    p.browser.evaluate(
        f"""(() => {{ const select = document.getElementById('mic-choice');
                     select.value = {json.dumps(value)};
                     select.dispatchEvent(new Event('change')); }})()"""
    )


def hint_shown(p, text):
    p.browser.wait_for(
        f"document.getElementById('tree').textContent.includes({json.dumps(text)})",
        what=text,
    )


ANDROID_DEVICES = [
    ["default", "Default"],
    ["phone", "Speakerphone"],
    ["earpiece", "Headset earpiece"],
    ["bt", "Bluetooth headset"],
    ["bt2", "Bluetooth headset"],
    ["wired", "Wired headset"],
    ["usb", "USB audio"],
]


def test_android_inputs_are_offered_by_plain_names(phone):
    """Chrome on Android's route names become one choice per microphone:
    Phone microphone first, then Bluetooth headset, Wired headset and USB
    microphone, each once, with Default and Headset earpiece left out, and a
    line under the picker saying where the chosen one records from. Rejects
    the route names shown as they come, and the duplicates they make."""
    p = phone()
    p.inject(DEVICE_STUBS)
    p.open()
    offer(p, ANDROID_DEVICES)
    assert mic_choices(p) == [
        "Phone microphone",
        "Bluetooth headset",
        "Wired headset",
        "USB microphone",
    ]
    hint_shown(p, "Records from the phone's own microphone")
    choose_mic(p, "bt")
    hint_shown(p, "Records from the headset, at call quality.")


def test_a_saved_hidden_microphone_records_from_the_phone(phone):
    """A choice saved as the Headset earpiece input, which is not offered,
    records from the phone's own microphone and shows Phone microphone.
    Rejects recording from a route the picker no longer names."""
    p = phone()
    p.inject(DEVICE_STUBS)
    p.inject("localStorage.setItem('tray.mic', 'earpiece');")
    p.open()
    p.browser.evaluate(
        f"sessionStorage.setItem('devices', {json.dumps(json.dumps(ANDROID_DEVICES))})"
    )
    p.record(0.3)
    assert p.browser.evaluate("window.__constraints.at(-1).audio.deviceId") == {
        "exact": "phone"
    }
    assert p.browser.evaluate("document.getElementById('mic-choice').value") == ""


def test_other_browsers_inputs_keep_their_names(phone):
    """Inputs not named by Chrome on Android's routes are offered as the
    browser names them, after Phone microphone. Rejects renaming or hiding a
    desktop browser's devices."""
    p = phone()
    p.inject(DEVICE_STUBS)
    p.open()
    offer(
        p,
        [
            ["default", "Default - Built-in Microphone"],
            ["mac", "MacBook Pro Microphone"],
            ["yeti", "Yeti Stereo Microphone (046d:0ab7)"],
        ],
    )
    assert mic_choices(p) == [
        "Phone microphone",
        "Default - Built-in Microphone",
        "MacBook Pro Microphone",
        "Yeti Stereo Microphone (046d:0ab7)",
    ]
    choose_mic(p, "yeti")
    hint_shown(p, "Records from the input named above.")


def test_the_phone_microphone_is_chosen_without_echo_cancellation(phone):
    """With Default, Speakerphone and Bluetooth headset listed, recording
    asks for the Speakerphone device exactly, with echo cancellation off; a
    choice saved in the picker wins and is remembered; with no Speakerphone
    no device is named. Rejects the default input and echo cancellation."""
    p = phone()
    p.inject(DEVICE_STUBS)

    def recorded_with(devices):
        p.browser.evaluate(
            f"sessionStorage.setItem('devices', {json.dumps(json.dumps(devices))})"
        )
        p.browser.evaluate("window.__constraints = []")
        p.record(0.3)
        return p.browser.evaluate("window.__constraints.at(-1).audio")

    p.open()
    audio = recorded_with(DEVICES)
    assert audio == {
        "channelCount": 1,
        "echoCancellation": False,
        "noiseSuppression": True,
        "autoGainControl": True,
        "deviceId": {"exact": "phone"},
    }
    assert mic_choices(p) == ["Phone microphone", "Bluetooth headset"]

    choose_mic(p, "bt")
    assert recorded_with(DEVICES)["deviceId"] == {"exact": "bt"}
    p.browser.reload()
    assert p.browser.evaluate("document.getElementById('mic-choice').value") == "bt"

    choose_mic(p, "")
    audio = recorded_with([["default", "Default"], ["bt", "Bluetooth headset"]])
    assert "deviceId" not in audio and audio["echoCancellation"] is False


WAKE_LOCK_STUB = """
window.__wake = {requests: 0, released: 0};
window.__visibility = "visible";
Object.defineProperty(Document.prototype, "visibilityState",
                      {get: () => window.__visibility, configurable: true});
Object.defineProperty(navigator, "wakeLock", {configurable: true, value: {
  request: async () => {
    window.__wake.requests += 1;
    const sentinel = {released: false, addEventListener() {}, async release() {
      if (!sentinel.released) { sentinel.released = true; window.__wake.released += 1; }
    }};
    return sentinel;
  },
}});
"""


def test_the_wake_lock_is_asked_again_each_time_the_page_is_visible(phone):
    """Recording takes the screen wake lock at start and again whenever the
    page becomes visible, and stopping releases it. Rejects a single request,
    which the browser drops for good when the screen goes off."""
    p = phone()
    p.inject(WAKE_LOCK_STUB)
    p.open()

    def show(state):
        p.browser.evaluate(
            f"window.__visibility = '{state}';"
            "document.dispatchEvent(new Event('visibilitychange'))"
        )

    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    assert p.browser.evaluate("window.__wake") == {"requests": 1, "released": 0}
    show("hidden")
    assert p.browser.evaluate("window.__wake.requests") == 1
    show("visible")
    p.browser.wait_for("window.__wake.requests === 2")
    p.press("Stop recording")
    p.browser.wait_for("document.body.dataset.recording === 'false'")
    assert p.browser.evaluate("window.__wake") == {"requests": 2, "released": 2}
    show("visible")
    assert p.browser.evaluate("window.__wake.requests") == 2


RECORDER_BITRATES = """
window.__bitrates = [];
const Recorder = MediaRecorder;
window.MediaRecorder = class extends Recorder {
  constructor(...args) {
    super(...args);
    window.__bitrates.push(this.audioBitsPerSecond);
  }
};
"""


def test_the_recorder_uses_the_bitrate_from_the_service(phone):
    """The page records at the bitrate GET /settings gives, not one of its
    own. Rejects a bitrate fixed in the app."""
    p = phone(bitrate=16000)
    p.inject(RECORDER_BITRATES)
    p.open()
    p.browser.wait_for(
        f"{mirrored_text()}.includes('Recording quality, 16 kbps')",
        what="the bitrate shown",
    )
    p.record(0.5)
    assert p.browser.evaluate("window.__bitrates") == [16000]


def test_the_settings_end_with_the_service_version(phone):
    """Settings end with a Version line naming the version GET /settings
    gives, a build's commit cut to 7 hex digits, which the screen reader's
    mirror holds as text, and which fits its row on a 412 px screen: the
    word Version, the 16 px gap and the version, in the body type, within
    the page's text column. Rejects a version left out of the settings,
    kept from the page's own build, drawn where a screen reader cannot read
    it, or too long for its row, which cuts it short."""
    p = phone()
    p.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 412, "height": 915, "deviceScaleFactor": 1, "mobile": True},
    )
    p.open()
    shown = re.sub(r"\+g([0-9a-f]{7})[0-9a-f]+", r"+g\1", version())
    line = f"Version, {shown}"
    p.browser.wait_for(
        f"{mirrored_text()}.includes({json.dumps(line)})", what="the version shown"
    )
    texts = p.browser.evaluate(mirrored_text())
    assert texts[-1] == line
    width, room = p.browser.evaluate(
        f"""(() => {{
          const measure = new OffscreenCanvas(1, 1).getContext("2d");
          measure.font = "400 17px Tray, sans-serif";
          const used = measure.measureText("Version").width + 16;
          return [used + measure.measureText({json.dumps(shown)}).width, innerWidth - 40];
        }})()"""
    )
    assert room == 372 and width <= room


# Keeps every AudioContext the page makes.
AUDIO_CONTEXTS = """
window.__contexts = [];
const Made = window.AudioContext;
window.AudioContext = class extends Made {
  constructor(...args) {
    super(...args);
    window.__contexts.push(this);
  }
};
"""


def test_a_recording_starts_with_the_meter_audio_made_ahead(phone):
    """The meter's audio context is made while the page is idle, before the
    first recording, and starting and stopping recordings makes no other;
    after each, it is suspended. Rejects making the context as a recording
    starts, a task long enough on a phone to hold that frame up, and
    leaving it running at rest."""
    p = phone()
    p.inject(AUDIO_CONTEXTS)
    p.open()
    p.browser.wait_for(
        "window.__contexts.length === 1", what="the meter's audio, made ahead"
    )
    for _ in range(2):
        p.record(0.5)
        p.browser.wait_for(
            "window.__contexts[0].state === 'suspended'",
            what="the meter's audio, suspended",
        )
    assert p.browser.evaluate("window.__contexts.length") == 1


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


@pytest.mark.parametrize("path", ["/", "/share?text=x"])
def test_the_shell_is_served_offline(phone, path):
    """Once the service worker controls the page, the shell loads from its
    cache with the service unreachable, the share target included. Rejects
    an app that needs the network to open."""
    p = phone()
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    p.proxy.stop()
    p.open(path)
    p.browser.wait_for(f"!!{control('Start recording')}", what="the record control")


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


def buttons():
    """An expression for the mirror's buttons as [name, aria-expanded]."""
    return (
        "[...document.querySelectorAll('#tree button')]"
        ".map((e) => [e.firstChild?.data, e.getAttribute('aria-expanded')])"
    )


VOICE = "20261108T120000Z-v01c"


def test_a_transcript_reaches_an_open_page_without_a_reload(phone):
    """An open page, under its service worker, shows a voice note as
    Transcribing and then, once the transcript lands in the store, its
    first line, with no reload and nothing else asking it to fetch. Rejects
    a list that refreshes only on open, upload or online."""
    p = phone()
    audio = b"\x1aE\xdf\xa3 opus" * 64
    store_note(p.store, audio=audio, source="phone", id=VOICE)
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    p.browser.reload()
    p.browser.wait_for(f"!!{control('Transcribing')}", what="Transcribing")
    p.browser.evaluate("window.__same = true")
    blob = hashlib.sha256(audio).hexdigest()
    p.store.set_transcript(blob, "Remember the oat milk.\n\nAnd the bread.\n")
    p.browser.wait_for(
        f"!!{control('Remember the oat milk.')}", timeout=10, what="the first line"
    )
    assert not p.browser.evaluate(f"!!{control('Transcribing')}")
    assert p.browser.evaluate("window.__same") is True


def test_a_recent_row_opens_to_its_whole_text_and_older_pages_load(phone):
    """Activating a recent row through the mirror opens it to the note's
    whole text, longer than any line the screen draws, and activating it
    again folds it; after the 20 newest, Show older items loads the rest
    and goes away once nothing older is left. Rejects a first-line-only
    view and a list that ends at its first page."""
    p = phone()
    for n in range(24):
        stamp = f"20261107T1{n // 60:01d}{n % 60:02d}00Z"
        store_note(p.store, f"older note {n}", id=f"{stamp}-old{n % 10}")
    walk = " ".join(f"step {n} along the north wall of the garden" for n in range(60))
    body = f"The garden plan\n\n{walk}\n\nThat is all.\n"
    store_note(p.store, body, source="phone", id="20261108T130000Z-long")
    p.open()
    name = "The garden plan"
    p.browser.wait_for(f"!!{control(name)}", what="the long note's row")
    expanded = f"{control(name)}.getAttribute('aria-expanded')"
    assert p.browser.evaluate(expanded) == "false"
    p.press(name)
    p.browser.wait_for(
        f"{mirrored_text()}.includes({json.dumps(body)})", what="the body"
    )
    assert p.browser.evaluate(expanded) == "true"
    lines = p.browser.evaluate(
        "(() => { const c = new OffscreenCanvas(1, 1).getContext('2d');"
        f" c.font = '17px Tray'; return c.measureText({json.dumps(walk)}).width"
        " / innerWidth; })()"
    )
    assert lines > 10  # the whole text is many screen widths long
    p.press(name)
    p.browser.wait_for(f"{expanded} === 'false'")
    assert not p.browser.evaluate(f"{mirrored_text()}.includes({json.dumps(body)})")

    assert p.browser.evaluate(listed()) == 20
    p.press("Show older items")
    p.browser.wait_for(f"{listed()} === 25", what="the older page")
    p.browser.wait_for(f"!{control('Show older items')}", what="the control to go")
    p.browser.evaluate("document.getElementById('scroller').scrollTo(0, 1e9)")
    p.browser.wait_for(f"!!{control('older note 0')}", what="the oldest row")


def test_a_refresh_fetched_before_older_rows_were_shown_keeps_them(phone):
    """A refresh of the recent list that set out before Show older items
    brought in older rows, and answers after it, does not take those rows
    away: the list ends as long as it had grown. Rejects a late answer
    replacing a longer list with the page it asked for."""
    p = phone()
    for n in range(40):
        p.note(f"older note {n}")
    # Holds each refresh of the newest page (not a page of older ones) for
    # a second.
    p.inject(
        """(() => {
             const fetch = window.fetch;
             window.fetch = function (input, ...rest) {
               const url = String(input instanceof Request ? input.url : input);
               const held = url.includes('/items?recent=') && !url.includes('before=');
               return held && window.__hold
                 ? new Promise((done) => setTimeout(done, 1000)).then(() => fetch.call(this, input, ...rest))
                 : fetch.call(this, input, ...rest);
             };
           })()"""
    )
    p.open()
    p.browser.wait_for(f"{listed()} === 20", what="the first page")
    time.sleep(0.5)
    p.browser.evaluate("window.__hold = true")
    p.note("written during the refresh")
    time.sleep(0.3)
    p.press("Show older items")
    p.browser.wait_for(f"{listed()} >= 40", what="the older page")
    time.sleep(2)
    assert p.browser.evaluate(listed()) >= 40
