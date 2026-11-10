"""Measure what each discrete action costs the phone app's main thread.

    uv run python scripts/phone_actions.py OUT.json [--rows 100] [--open 15000] [--rate 6]
        [--static DIR] [--profile] [--functions N] [--repeat N] [--only NAME]...

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone at a device pixel ratio of 3.5, its CPU throttled RATE
times, with ROWS recent items paged in and a note of OPEN bytes opened. The
browser composites on SwiftShader's software GPU, as a phone does on its
own. Each action runs REPEAT times:

- the page scrolled to Settings at its end, Original and Smaller chosen in
  Photos, the Dark theme picked, Black and Standard in Dark style, System
  again, and the page scrolled back to its top; the phone turning dark and
  light again, a destination picked and unpicked, a note closed and
  opened, a note whose recording has a transcript of about 450 words
  opened and closed, and one with three photos, Handled pressed and
  released, a queue entry added, the failed ones retried, a failed one
  opened, and one discarded from its opened note, a note sent, a live update (an item written to the store),
  and a recording started and stopped;
- the composer's: Link turned on and off, a phone camera's photo (4032 by
  3024) joining from the picker and one removed, the viewfinder opened,
  its shutter and its closing, and a note of text and two photos sent;
- the note box's: a keystroke on the text's last line, one that starts a
  line and grows the box, Send of a note that grew it to its most, which
  shrinks it, alone and with two photos, Photo tapped, and the page
  scrolled to Settings under a box grown to its most;
- the recording's ticks: every task while a recording runs;
- the receipt's ticks: every task while the receipt's line shortens,
  after a note is sent;
- Show older items, on a page of its own whose first page is full;
- this device's, on a page of their own: Undo of a note still queued and
  of one received, Discard on an opened row and its Undo, Restore under
  Handled, and Record held to discard, its start as it shows and its
  completion as it drops the recording.

Each action starts in the page from a timer, its control found
beforehand, and marks its start, so the DevTools protocol's own evaluation
is not counted. Under a trace of the main thread, an action's cost is its
longest task, which one frame has to hold, split into script, style and
layout, paint and compositing, and garbage collection; and its tasks over
the 8.3 ms budget. With --profile it runs under a CPU profile instead and
reports the N functions that ran longest. STATIC serves the page from
another copy of src/tray/phone, to measure an earlier revision against the
same service. Each --only NAME runs that action alone, and the pages it
needs.
"""

import argparse
import base64
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "phone"))
sys.path.insert(0, str(ROOT / "scripts"))

from conftest import Phone, find_browser
from phone_perf import (
    DENSITY,
    GPU,
    HEIGHT,
    OPENED,
    PHOTOGRAPHED,
    TRANSCRIBED,
    WIDTH,
    button,
    populate,
    reveal,
    show,
)
from phone_use import _tone

from tray.config import defaults
from tray.store import NOTE_SCHEMA

BUDGET_MS = 8.3
# How long after it is set up an action starts, and how long it may take.
LEAD = 0.3
SETTLE = 1.2
# How long a photo's joining may take: the photo worker decodes and encodes
# it off the main thread, slower under the throttle.
PHOTO_SETTLE = 4
RECORDING_SECONDS = 2
CATEGORIES = "toplevel,devtools.timeline,blink.user_timing"
TASKS = ("ThreadControllerImpl::RunTask", "RunTask")
# The trace events each share of a task is made of.
SHARES = {
    "script": (
        "FunctionCall",
        "EvaluateScript",
        "RunMicrotasks",
        "TimerFire",
        "EventDispatch",
    ),
    "style and layout": ("UpdateLayoutTree", "Layout"),
    "paint and compositing": ("PrePaint", "Paint", "Layerize", "Commit", "UpdateLayer"),
    "garbage collection": ("MinorGC", "MajorGC", "BlinkGC.AtomicPhase"),
}


def later(source):
    """Runs SOURCE in the page LEAD seconds from now, after a mark."""
    return f"setTimeout(() => {{ performance.mark('act'); {source} }}, {LEAD * 1000})"


def click(name):
    return f"{{ const control = {button(name)}; {later('control.click()')}; }}"


def record(verb):
    """An expression for Record while it offers VERB, "Start" or "Stop",
    whether the recording goes into the note or not."""
    return (
        "[...document.querySelectorAll('#tree button')]"
        f".find((e) => e.textContent.startsWith('{verb} recording'))"
    )


def click_record(verb):
    return f"{{ const control = {record(verb)}; {later('control.click()')}; }}"


def covered(events, start, end):
    """Milliseconds of [START, END) that EVENTS cover, overlaps counted once."""
    spans = sorted(
        (max(e["ts"], start), min(e["ts"] + e.get("dur", 0), end)) for e in events
    )
    total, reach = 0, start
    for a, b in spans:
        a = max(a, reach)
        if b > a:
            total += b - a
            reach = b
    return total / 1000


def traced(phone, act, settle=SETTLE):
    """The main thread's tasks from ACT's mark until it settles: the
    longest, split by SHARES, the count over the budget, and every task's
    length, in milliseconds."""
    browser = phone.browser
    browser.call(
        "Tracing.start", {"categories": CATEGORIES, "transferMode": "ReportEvents"}
    )
    act()
    time.sleep(LEAD + settle)
    browser.call("Tracing.end")
    events, done = [], False
    deadline = time.monotonic() + 30
    while not done and time.monotonic() < deadline:
        for message in browser.call("traced"):
            if message["method"] == "Tracing.dataCollected":
                events += message["params"]["value"]
            done |= message["method"] == "Tracing.tracingComplete"
        time.sleep(0.05)
    main = {
        (e["pid"], e["tid"])
        for e in events
        if e.get("name") == "thread_name" and e["args"].get("name") == "CrRendererMain"
    }
    marks = [e["ts"] for e in events if e.get("name") == "act"]
    if not marks:
        raise RuntimeError("the action left no mark")
    start = min(marks)
    ours = [e for e in events if (e["pid"], e["tid"]) in main and e.get("ph") == "X"]
    tasks = [
        e for e in ours if e["name"] in TASKS and e["ts"] + e.get("dur", 0) >= start
    ]
    if not tasks:
        return {"longest": 0, "shares": {}, "over": 0, "tasks": []}
    longest = max(tasks, key=lambda e: e["dur"])
    end = longest["ts"] + longest["dur"]
    inside = [e for e in ours if longest["ts"] <= e["ts"] < end]
    shares = {
        share: round(
            covered([e for e in inside if e["name"] in names], longest["ts"], end), 2
        )
        for share, names in SHARES.items()
    }
    named = [e for e in inside if any(e["name"] in names for names in SHARES.values())]
    shares["other"] = round(
        longest["dur"] / 1000 - covered(named, longest["ts"], end), 2
    )
    lengths = [e["dur"] / 1000 for e in tasks]
    return {
        "longest": longest["dur"] / 1000,
        "shares": shares,
        "over": sum(length > BUDGET_MS for length in lengths),
        "tasks": lengths,
    }


def profiled(phone, act, settle=SETTLE):
    """The functions that ran from ACT until it settles, by their own time
    and, apart, with their callees', in milliseconds, from a CPU profile."""
    browser = phone.browser
    browser.call("Profiler.start")
    act()
    time.sleep(LEAD + settle)
    profile = browser.call("Profiler.stop")["profile"]
    names = {
        node["id"]: f"{node['callFrame']['functionName'] or '(anonymous)'}"
        f" {node['callFrame']['url'].rsplit('/', 1)[-1]}:{node['callFrame']['lineNumber'] + 1}"
        for node in profile["nodes"]
    }
    parents = {
        child: node["id"]
        for node in profile["nodes"]
        for child in node.get("children", [])
    }
    functions, at = {}, 0
    for sample, delta in zip(profile["samples"], profile["timeDeltas"], strict=True):
        at += delta
        name = names[sample]
        if at < (LEAD - 0.05) * 1e6 or name.startswith("(idle)"):
            continue
        functions[name] = functions.get(name, 0) + delta / 1000
        # Each function on the stack, once, under "with callees".
        stack, node = set(), parents.get(sample)
        while node is not None:
            stack.add(names[node])
            node = parents.get(node)
        for caller in stack - {name, "(root) :0"}:
            key = f"{caller} with callees"
            functions[key] = functions.get(key, 0) + delta / 1000
    return functions


def evaluate_later(browser, source):
    browser.evaluate(later(source))


def actions(phone, run, photo):
    """The actions, as (name, set up, act[, settle]) for repetition RUN,
    PHOTO the path of a photo to choose."""
    browser = phone.browser
    note = OPENED
    entry = f"retried for the measurement {run}"
    sent = f"sent for the measurement {run}"

    def queue_entry():
        evaluate_later(
            browser,
            f"""window.__queue.addText({{id: '20261108T1300{run:02d}Z-perf',
                 text: 'queued for the measurement {run}', hint: null,
                 created: '2026-11-08T13:00:00Z'}})""",
        )

    def refused():
        """A queue entry the service refused, with Retry, its slip folded."""
        browser.evaluate(
            f"""(async () => {{
                 const id = '20261108T1400{run:02d}Z-perf';
                 if (!(await window.__queue.list()).some((e) => e.id === id))
                   await window.__queue.addText({{id, text: '{entry}', hint: null,
                                                  created: '2026-11-08T14:00:00Z'}});
                 await window.__queue.update(id, {{state: 'refused', error: 'too large'}});
               }})()"""
        )
        browser.wait_for(f"!!{button('Retry')}", what="the refused entry")
        if browser.evaluate(f"!!{button('Discard this note')}"):
            browser.evaluate(f"{button(entry)}.click()")
            browser.wait_for(f"!{button('Discard this note')}", what="the entry folded")
        time.sleep(0.3)

    def opened_entry():
        """The refused queue entry opened, with its Discard."""
        refused()
        browser.evaluate(f"{button(entry)}.click()")
        browser.wait_for(f"!!{button('Discard this note')}", what="the entry opened")
        time.sleep(0.3)

    def retry():
        """Retry for the failed entries, or, where each has its own, the
        refused entry's."""
        browser.evaluate(
            f"{{ const control = {button('Retry ' + entry)} ?? {button('Retry')};"
            f" {later('control.click()')}; }}"
        )

    def typed():
        browser.evaluate(
            f"""(() => {{ const field = document.getElementById('text');
                 field.value = '{sent}';
                 field.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"""
        )
        time.sleep(0.3)

    def live():
        time.sleep(LEAD)
        browser.evaluate("performance.mark('act')")
        phone.note(f"a live update {run} {time.monotonic()}")

    def press(name):
        return lambda: browser.evaluate(click(name))

    def nothing():
        pass

    scroller = "document.getElementById('scroller')"
    settings = (
        "[...document.querySelectorAll('#tree h2')]"
        ".find((e) => e.textContent === 'Settings').offsetTop"
    )

    def scroll(top):
        return lambda: browser.evaluate(later(f"{scroller}.scrollTo(0, {top})"))

    def at_top():
        browser.evaluate(f"{scroller}.scrollTo(0, 0)")
        time.sleep(0.5)

    def phone_turns(dark):
        """The phone turning dark or light, as the app following it sees."""

        def act():
            time.sleep(LEAD)
            browser.evaluate("performance.mark('act')")
            scheme = "dark" if dark else "light"
            browser.call(
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-color-scheme", "value": scheme}]},
            )

        return act

    def choose():
        time.sleep(LEAD)
        browser.evaluate("performance.mark('act')")
        phone.choose("#photo-input", [photo])

    def photos(count):
        def add():
            for n in range(count):
                phone.choose("#photo-input", [photo])
                browser.wait_for(
                    f"!!{button(f'Remove photo {n + 1}')}", what="a photo", timeout=60
                )
            time.sleep(0.3)

        return add

    def viewfinder():
        browser.evaluate(click("Take a photo"))
        browser.wait_for(
            "document.getElementById('viewfinder').readyState >= 2", what="the camera"
        )
        time.sleep(0.5)

    def element(selector):
        return lambda: browser.evaluate(
            later(f"document.querySelector('{selector}').click()")
        )

    def field_at(text):
        """The note field focused, holding TEXT, its caret at the end."""

        def setup():
            browser.evaluate(
                f"""(() => {{ const field = document.getElementById('text');
                     field.value = {json.dumps(text)};
                     field.dispatchEvent(new Event('input', {{bubbles: true}}));
                     field.focus();
                     field.setSelectionRange(field.value.length, field.value.length); }})()"""
            )
            time.sleep(0.5)

        return setup

    def key(text):
        """TEXT typed into the focused field, as a keyboard commits it."""

        def act():
            time.sleep(LEAD)
            browser.evaluate("performance.mark('act')")
            browser.call("Input.insertText", {"text": text})

        return act

    def picker():
        browser.evaluate(
            """window.__picker ??= document.getElementById('photo-input')
                 .addEventListener('click', (event) => event.preventDefault()) ?? true"""
        )

    four = "\n".join(f"line {n} of the note {run}" for n in range(1, 5))
    six = "\n".join(f"line {n} of the note {run}" for n in range(1, 7))

    def remove_all():
        while browser.evaluate(f"!!{button('Remove photo')}"):
            browser.evaluate(f"{button('Remove photo')}.click()")
            time.sleep(0.3)

    def grown():
        """The note box grown to its most, the field not focused, and the
        page at its top."""
        field_at(six)()
        browser.evaluate("document.getElementById('text').blur()")
        at_top()

    def found(name):
        def setup():
            reveal(browser, name)
            time.sleep(0.5)

        return setup

    def reopened():
        """The long note open again, as each run starts with it."""
        opened = f"{button(note)}?.getAttribute('aria-expanded') === 'true'"
        if not browser.evaluate(opened):
            reveal(browser, note)
            browser.evaluate(f"{button(note)}.click()")
            browser.wait_for(opened, what="the long note open")
            time.sleep(0.5)

    return [
        ("scroll to Settings", lambda: (reopened(), at_top()), scroll(settings)),
        ("choose Original photos", nothing, press("Original")),
        ("choose Smaller photos", nothing, press("Smaller")),
        ("pick the Dark theme", nothing, press("Dark")),
        ("pick the Black style", nothing, press("Black")),
        ("pick the Standard style", nothing, press("Standard")),
        ("pick the System theme", nothing, press("System")),
        ("scroll back to the top", nothing, scroll(0)),
        ("the phone turns dark", nothing, phone_turns(True)),
        ("the phone turns light", nothing, phone_turns(False)),
        ("pick a destination", nothing, press("arc")),
        ("unpick it", nothing, press("arc")),
        ("close the note", nothing, press(note)),
        ("open the note", nothing, press(note)),
        ("show handled notes", nothing, press("Show handled notes")),
        ("hide handled notes", nothing, press("Show handled notes")),
        ("add a queue entry", nothing, queue_entry),
        ("retry a queue entry", refused, retry),
        ("open a failed queue entry", refused, press(entry)),
        ("discard a queue entry", opened_entry, press("Discard this note")),
        ("send a note", typed, press("Send")),
        ("a live update", nothing, live),
        ("start recording", nothing, lambda: browser.evaluate(click_record("Start"))),
        (
            "stop recording",
            lambda: time.sleep(1),
            lambda: browser.evaluate(click_record("Stop")),
        ),
        ("turn Link on", nothing, press("Link recordings to this note")),
        ("turn Link off", nothing, press("Link recordings to this note")),
        ("a photo joins", nothing, choose, PHOTO_SETTLE),
        ("remove a photo", nothing, press("Remove photo 1")),
        ("open the viewfinder", nothing, press("Take a photo"), 2),
        ("the shutter", viewfinder, element("#shutter"), PHOTO_SETTLE),
        ("close the viewfinder", nothing, element("#camera-close")),
        (
            "send a note with parts",
            lambda: (remove_all(), typed(), photos(2)()),
            press("Send"),
        ),
        ("type on the line", field_at(four), key("a")),
        ("type a line that grows the box", field_at(four), key("\nline 5")),
        ("send a grown note", field_at(six), press("Send")),
        (
            "send a grown note with photos",
            lambda: (remove_all(), field_at(six)(), photos(2)()),
            press("Send"),
        ),
        ("tap Photo", picker, press("Add photos")),
        ("scroll with a grown box", grown, scroll(settings)),
        ("scroll back with a grown box", nothing, scroll(0)),
        ("open the transcribed note", found(TRANSCRIBED), press(TRANSCRIBED)),
        ("close the transcribed note", found(TRANSCRIBED), press(TRANSCRIBED)),
        (
            "open the photographed note",
            found(PHOTOGRAPHED),
            press(PHOTOGRAPHED),
            PHOTO_SETTLE,
        ),
        ("close the photographed note", found(PHOTOGRAPHED), press(PHOTOGRAPHED)),
    ]


# The hold to discard on that page, at its least, so a run waits less.
HOLD_MS = 1000
# The names of own_actions's actions.
OWN = (
    "Undo a queued note",
    "Undo a received note",
    "discard a note",
    "Undo the discard",
    "restore a note",
    "the hold's start",
    "the hold completes",
)


def own_actions(phone, run):
    """This device's actions, as (name, set up, act, settle, clean up) for
    repetition RUN, on a page holding this device's notes made by
    own_notes."""
    browser = phone.browser

    def field(text):
        browser.evaluate(
            f"""(() => {{ const field = document.getElementById('text');
                 field.value = {json.dumps(text)};
                 field.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"""
        )

    def sent(fail):
        def setup():
            field("")
            phone.proxy.fail_puts = fail
            field(f"sent to take back {run}")
            browser.evaluate(f"{button('Send')}.click()")
            settled = "es.length === 1 && es[0].error" if fail else "es.length === 0"
            browser.wait_for(
                f"import('/queue.js').then((q) => q.list()).then((es) => {settled})",
                what="the note sent",
            )
            browser.wait_for(f"!!{button('Undo')}", what="Undo")
            time.sleep(0.3)

        return setup

    def opened(name, handled):
        def setup():
            field("")
            phone.proxy.fail_puts = False
            toggle = button("Show handled notes")
            if (
                browser.evaluate(f"{toggle}.getAttribute('aria-pressed') === 'true'")
                != handled
            ):
                browser.evaluate(f"{toggle}.click()")
            browser.wait_for(f"!!{button(name)}", what=name)
            browser.evaluate(f"{button(name)}.click()")
            browser.wait_for(
                f"!!({button('Discard this')} ?? {button('Restore this')})"
            )
            time.sleep(0.3)

        return setup

    def point():
        x, y = browser.evaluate(
            f"(() => {{ const b = {button('Stop recording')}.getBoundingClientRect();"
            " return [b.x + b.width / 2, b.y + b.height / 2]; })()"
        )
        return {"x": x, "y": y, "button": "left", "clickCount": 1}

    def recording():
        field("")
        browser.evaluate(f"{button('Start recording')}.click()")
        browser.wait_for("document.body.dataset.recording === 'true'")
        time.sleep(1)

    held = {}

    def press_record():
        time.sleep(LEAD)
        held.update(point())
        browser.evaluate("performance.mark('act')")
        browser.call("Input.dispatchMouseEvent", {"type": "mousePressed", **held})

    def pressed():
        recording()
        press_record()
        time.sleep(0.6)

    def mark():
        time.sleep(LEAD)
        browser.evaluate("performance.mark('act')")

    def let_go():
        browser.call("Input.dispatchMouseEvent", {"type": "mouseReleased", **held})
        time.sleep(0.3)
        if browser.evaluate("document.body.dataset.recording === 'true'"):
            browser.evaluate(f"{button('Stop recording')}.click()")
        browser.wait_for("document.body.dataset.recording === 'false'")
        time.sleep(0.5)

    def press(name):
        return lambda: browser.evaluate(click(name))

    def nothing():
        pass

    def phone_turns(dark):
        """The phone turning dark or light, as the app following it sees."""

        def act():
            time.sleep(LEAD)
            browser.evaluate("performance.mark('act')")
            scheme = "dark" if dark else "light"
            browser.call(
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-color-scheme", "value": scheme}]},
            )

        return act

    return [
        ("Undo a queued note", sent(True), press("Undo"), SETTLE, nothing),
        ("Undo a received note", sent(False), press("Undo"), SETTLE, nothing),
        (
            "discard a note",
            opened(f"a note of this device {run}", False),
            press("Discard this note"),
            SETTLE,
            nothing,
        ),
        ("Undo the discard", nothing, press("Undo"), SETTLE, nothing),
        (
            "restore a note",
            opened(f"discarded by this device {run}", True),
            press("Restore this note"),
            SETTLE,
            nothing,
        ),
        ("the hold's start", recording, press_record, 0.8, let_go),
        ("the hold completes", pressed, mark, HOLD_MS / 1000, let_go),
    ]


def own_notes(phone, repeat):
    """Notes this device sent, one open and one it discarded for each
    repetition."""
    device = phone.browser.evaluate("import('/queue.js').then((q) => q.device())")
    for run in range(repeat):
        for text in (f"a note of this device {run}", f"discarded by this device {run}"):
            manifest = {
                "schema": NOTE_SCHEMA,
                "source": "phone",
                "device": device,
                "text": text,
                "parts": [],
            }
            id = phone.store.create(manifest)[0]["id"]
            if text.startswith("discarded"):
                phone.store.discard(id, device)


def camera_photo(phone):
    """A JPEG the size of a phone camera's, 4032 by 3024, drawn by the
    browser with enough detail to encode as a photo does."""
    data = phone.browser.evaluate(
        """(async () => {
             const c = new OffscreenCanvas(4032, 3024), x = c.getContext('2d');
             for (let i = 0; i < 4000; i++) {
               x.fillStyle = `hsl(${(i * 37) % 360} 50% ${30 + (i * 13) % 50}%)`;
               x.fillRect((i * 811) % 4032, (i * 499) % 3024, 40 + i % 200, 30 + i % 150);
             }
             const bytes = new Uint8Array(await (await c.convertToBlob({type: 'image/jpeg', quality: 0.92})).arrayBuffer());
             let s = ''; for (const b of bytes) s += String.fromCharCode(b); return btoa(s);
           })()""",
        timeout=120,
    )
    return base64.b64decode(data)


def ticks(phone, measure):
    """Every task while a recording runs, as one measurement: into the note
    when Link is on for what the composer holds."""
    browser = phone.browser
    browser.evaluate(f"{record('Start')}.click()")
    browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(1)
    result = measure(
        phone,
        lambda: browser.evaluate("performance.mark('act')"),
        settle=RECORDING_SECONDS,
    )
    browser.evaluate(f"{record('Stop')}.click()")
    browser.wait_for("document.body.dataset.recording === 'false'")
    time.sleep(1)
    return result


def receipt_ticks(phone, measure, run):
    """Every task while the receipt's line shortens after a send, as one
    measurement, once the receipt has shown."""
    browser = phone.browser
    browser.evaluate(
        f"""(() => {{ const field = document.getElementById('text');
             field.value = 'the receipt for the measurement {run}';
             field.dispatchEvent(new Event('input', {{bubbles: true}})); }})()"""
    )
    phone.press("Send")
    browser.wait_for(f"!!{button('Undo')}", what="the receipt")
    time.sleep(0.5)
    result = measure(
        phone,
        lambda: browser.evaluate("performance.mark('act')"),
        settle=RECORDING_SECONDS,
    )
    browser.wait_for(f"!{button('Undo')}", timeout=30, what="the receipt to leave")
    time.sleep(0.5)
    return result


def emulate(phone, rate):
    phone.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": WIDTH,
            "height": HEIGHT,
            "deviceScaleFactor": DENSITY,
            "mobile": True,
        },
    )
    phone.browser.call("Emulation.setCPUThrottlingRate", {"rate": rate})


def start(tmp, browser, static, **config):
    tmp.mkdir()
    phone = Phone(
        tmp,
        (browser, shutil.which("node")),
        _tone(tmp),
        {**defaults(), "destinations": ["arc", "karst", "garden"], **config},
        GPU,
    )
    if static:
        phone.server.static_dir = static.resolve()
    return phone


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--rows", type=int, default=100)
    parser.add_argument("--open", type=int, default=15000, metavar="BYTES")
    parser.add_argument("--rate", type=float, default=6)
    parser.add_argument("--static", type=Path, metavar="DIR")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--functions", type=int, default=12, metavar="N")
    parser.add_argument("--repeat", type=int, default=5, metavar="N")
    parser.add_argument("--only", action="append", default=[], metavar="NAME")
    args = parser.parse_args()

    def wanted(name):
        return not args.only or name in args.only

    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    measure = profiled if args.profile else traced
    results = {}
    with tempfile.TemporaryDirectory() as scratch:
        phone = start(Path(scratch) / "page", browser, args.static)
        try:
            b = phone.browser
            emulate(phone, 1)
            populate(phone, args.rows, args.open, media=True)
            phone.proxy.fail_puts = True
            b.reload()
            show(phone, args.rows, args.open)
            b.evaluate("import('/queue.js').then((q) => { window.__queue = q; })")
            if args.profile:
                b.call("Profiler.enable")
                b.call("Profiler.setSamplingInterval", {"interval": 100})
            emulate(phone, args.rate)
            photo = Path(scratch) / "photo.jpg"
            photo.write_bytes(camera_photo(phone))
            for run in range(args.repeat):
                for name, setup, act, *settle in actions(phone, run, photo):
                    if not wanted(name):
                        continue
                    setup()
                    results.setdefault(name, []).append(measure(phone, act, *settle))
                if wanted("recording ticks"):
                    results.setdefault("recording ticks", []).append(
                        ticks(phone, measure)
                    )
                if wanted("receipt ticks"):
                    results.setdefault("receipt ticks", []).append(
                        receipt_ticks(phone, measure, run)
                    )
        finally:
            phone.close()
        if wanted("show older"):
            phone = start(Path(scratch) / "older", browser, args.static)
            try:
                b = phone.browser
                for n in range(40):
                    phone.note(f"Older note {n}: " + "a few words to fill the row " * 4)
                phone.open()
                if args.profile:
                    b.call("Profiler.enable")
                    b.call("Profiler.setSamplingInterval", {"interval": 100})
                for _ in range(args.repeat):
                    emulate(phone, 1)
                    b.reload()
                    b.wait_for(
                        f"!!{button('Show older items')}", what="Show older items"
                    )
                    time.sleep(0.5)
                    emulate(phone, args.rate)
                    results.setdefault("show older", []).append(
                        measure(phone, lambda: b.evaluate(click("Show older items")))
                    )
            finally:
                phone.close()
        if any(wanted(name) for name in OWN):
            phone = start(
                Path(scratch) / "own", browser, args.static, discard_hold_ms=HOLD_MS
            )
            try:
                b = phone.browser
                phone.open()
                own_notes(phone, args.repeat)
                b.reload()
                b.wait_for(
                    f"!!{button('a note of this device 0')}", what="this device's notes"
                )
                if args.profile:
                    b.call("Profiler.enable")
                    b.call("Profiler.setSamplingInterval", {"interval": 100})
                emulate(phone, args.rate)
                for run in range(args.repeat):
                    for name, setup, act, settle, clean in own_actions(phone, run):
                        if not wanted(name):
                            continue
                        setup()
                        results.setdefault(name, []).append(measure(phone, act, settle))
                        clean()
            finally:
                phone.close()
    report = {
        "rate": args.rate,
        "rows": args.rows,
        "opened_note_bytes": args.open,
        "budget_ms": BUDGET_MS,
        "actions": {},
    }
    for name, runs in results.items():
        if args.profile:
            functions = {}
            for run in runs:
                for function, ms in run.items():
                    functions[function] = functions.get(function, 0) + ms / len(runs)
            top = sorted(functions.items(), key=lambda f: -f[1])[: args.functions]
            report["actions"][name] = {f: round(ms, 2) for f, ms in top}
            print(name)
            for function, ms in top:
                print(f"    {ms:6.2f} ms  {function}")
            continue
        longest = [run["longest"] for run in runs]
        worst = max(runs, key=lambda run: run["longest"])
        tasks = sorted(length for run in runs for length in run["tasks"])
        p99 = tasks[min(len(tasks) - 1, int(len(tasks) * 0.99))] if tasks else 0
        report["actions"][name] = {
            "longest_task_ms_median": round(statistics.median(longest), 2),
            "longest_task_ms_max": round(max(longest), 2),
            "task_ms_p99": round(p99, 2),
            "tasks_over_budget": sum(run["over"] for run in runs),
            "worst_longest_by_share": worst["shares"],
        }
        flag = "over" if max(longest) > BUDGET_MS else "within"
        print(
            f"{name:<22} longest {statistics.median(longest):6.2f} ms"
            f" (max {max(longest):6.2f}, task p99 {p99:6.2f})  {flag}"
            f"  [{', '.join(f'{k} {v:.1f}' for k, v in worst['shares'].items())}]"
        )
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
