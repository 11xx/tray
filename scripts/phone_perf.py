"""Measure how the phone app scrolls: flings on an emulated phone, with the
main thread's work per frame, what a scroll frame calls, and dropped frames.

    uv run python scripts/phone_perf.py OUT.json [--rates 4 6] [--rows N] [--open BYTES]
        [--media transcript|photos] [--static DIR]

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone at a device pixel ratio of 3.5 with touch. The page holds 20
recent items with long texts (or --rows of them, paged in with Show older
items), three queue entries and three destinations, and with --open a note
of that many bytes opened to its whole text, or with --media a note whose
recording has a transcript of about 450 words, or one with three photos,
opened.
For each CPU throttling rate it drives fast and slow flings, down and up,
with touch events, and records:

- the main thread's busy time per display frame, from a CPU profile sampled
  every 100 microseconds, split by where it ran: the module (wasm), the
  drawing (draw.js), the mirror (tree.js), the host (host.js), the rest of
  the page's script, and the browser's own work (style, layout, paint);
- per frame, the calls into the module's exports, its measure_text imports,
  canvas drawing calls and style writes, from wrappers the script injects
  into the page before it loads;
- display frames, from requestAnimationFrame, and those that came late;
- what a layout that moves costs: Original chosen in Settings' Photos, and
  Smaller again, each changing the height of the line under it.

The browser composites on SwiftShader's software GPU, as a phone does on
its own, unless given --software. It writes the numbers to OUT.json and
prints a summary. STATIC serves the page from another copy of
src/tray/phone, to measure an earlier revision against the same service.
Timings vary from run to run and machine to machine;
compare runs made on one machine.
"""

import argparse
import hashlib
import json
import shutil
import struct
import sys
import tempfile
import time
import wave
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "phone"))

import itertools

from conftest import Phone, find_browser

from tray.config import defaults
from tray.store import NOTE_SCHEMA

WIDTH, HEIGHT, DENSITY = 412, 915, 3.5
OPENED = "The opened note: "
# The first lines of the notes media_notes stores.
TRANSCRIBED = "The transcribed note: "
PHOTOGRAPHED = "The photographed note: "
MEDIA = {"transcript": TRANSCRIBED, "photos": PHOTOGRAPHED}
# A phone composites and draws canvases on its GPU. Headless Chromium
# composites in software unless given a GPU, and then copies every canvas's
# pixels at each commit, which a phone does not; SwiftShader stands in.
GPU = ["--enable-gpu", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
FRAME_MS = 1000 / 60
WORDS = (
    "we went over the garden plan again and decided the beans go along the "
    "south fence where the light stays longest in the afternoon "
)

# Counters and timers the page's own code cannot see: the module's exports
# and imports, canvas drawing calls and style writes, and display frames.
PROBE = r"""
(() => {
  const probe = window.__probe = {calls: {}, time: {}, frames: [], recording: false};
  const count = (name, ms = 0) => {
    probe.calls[name] = (probe.calls[name] ?? 0) + 1;
    probe.time[name] = (probe.time[name] ?? 0) + ms;
  };
  const timed = (name, fn) => function (...args) {
    const start = performance.now();
    try { return fn.apply(this, args); } finally { count(name, performance.now() - start); }
  };
  const wrapImports = (imports) => {
    const kit = imports?.kit;
    if (!kit) return imports;
    const wrapped = {};
    for (const [name, fn] of Object.entries(kit)) wrapped[name] = timed(`import ${name}`, fn);
    return {...imports, kit: wrapped};
  };
  const wrapInstance = (instance) => {
    const exports = {};
    for (const [name, value] of Object.entries(instance.exports)) {
      exports[name] = typeof value === "function" ? timed(`export ${name}`, value) : value;
    }
    return {exports};
  };
  const instantiate = WebAssembly.instantiate;
  WebAssembly.instantiate = async function (source, imports) {
    const result = await instantiate.call(this, source, wrapImports(imports));
    if (result instanceof WebAssembly.Instance) return wrapInstance(result);
    return {module: result.module, instance: wrapInstance(result.instance)};
  };
  const streaming = WebAssembly.instantiateStreaming;
  WebAssembly.instantiateStreaming = async function (source, imports) {
    const result = await streaming.call(this, source, wrapImports(imports));
    return {module: result.module, instance: wrapInstance(result.instance)};
  };
  const canvas = CanvasRenderingContext2D.prototype;
  for (const name of ["fillRect", "clearRect", "fill", "stroke", "fillText", "drawImage"]) {
    canvas[name] = timed(`canvas ${name}`, canvas[name]);
  }
  const style = CSSStyleDeclaration.prototype;
  for (const name of ["cssText", "clipPath", "height", "transform", "top"]) {
    const descriptor = Object.getOwnPropertyDescriptor(style, name);
    if (!descriptor?.set) continue;
    Object.defineProperty(style, name, {...descriptor, set(value) {
      count(`style ${name}`);
      descriptor.set.call(this, value);
    }});
  }
  const setProperty = style.setProperty;
  style.setProperty = function (...args) { count("style setProperty"); return setProperty.apply(this, args); };
  const tick = (now) => {
    if (probe.recording) probe.frames.push(now);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})();
"""

START = """
(() => { const p = window.__probe; p.calls = {}; p.time = {}; p.frames = []; p.recording = true; })()
"""
STOP = """
(() => { const p = window.__probe; p.recording = false;
         return {calls: p.calls, time: p.time, frames: p.frames,
                 scroll: document.getElementById('scroller').scrollTop}; })()
"""

# A name, how far the finger moves up the screen (negative: down), and how
# far each display frame. Moving the finger up scrolls the content down.
GESTURES = [
    ("fast down", 540, 60),
    ("fast up", -540, 60),
    ("slow down", 400, 8),
    ("slow up", -400, 8),
]


def kind_of(frame):
    url, name = frame["url"], frame["functionName"]
    if url.startswith("wasm://") or name.startswith("$"):
        return "module"
    for file, kind in (("draw.js", "draw"), ("tree.js", "mirror"), ("host.js", "host")):
        if url.endswith(file):
            return kind
    if name in ("(idle)",):
        return "idle"
    if name in ("(program)", "(garbage collector)"):
        return "browser"
    if name == "(root)":
        return "browser"
    return "script"


def busy(profile):
    """Busy milliseconds by kind, and the busy time of each display frame's
    interval, from a CPU profile."""
    kinds = {node["id"]: kind_of(node["callFrame"]) for node in profile["nodes"]}
    by_kind = {}
    buckets = {}
    at = profile["startTime"]
    for sample, delta in zip(profile["samples"], profile["timeDeltas"], strict=True):
        at += delta
        kind = kinds[sample]
        ms = delta / 1000
        by_kind[kind] = by_kind.get(kind, 0) + ms
        if kind != "idle":
            bucket = int((at - profile["startTime"]) / 1000 / FRAME_MS)
            buckets[bucket] = buckets.get(bucket, 0) + ms
    span = (profile["endTime"] - profile["startTime"]) / 1000
    count = max(1, int(span / FRAME_MS))
    per_frame = [buckets.get(i, 0) for i in range(count)]
    return by_kind, per_frame


def drag(browser, distance, step):
    """A finger dragged DISTANCE pixels up (negative: down) the screen, STEP
    pixels a display frame, and lifted while still moving, so the browser
    flings on. Synthesized scroll gestures of touch type do not scroll in
    headless Chromium; touch events do."""
    x, y = WIDTH / 2, 680 if distance > 0 else 120
    sign = -1 if distance > 0 else 1
    browser.call(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]},
    )
    for _ in range(int(abs(distance) / step)):
        y += sign * step
        browser.call(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]},
        )
        time.sleep(FRAME_MS / 1000)
    browser.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def gesture(phone, name, distance, step):
    browser = phone.browser
    browser.evaluate(
        "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    browser.call("Profiler.enable")
    browser.call("Profiler.setSamplingInterval", {"interval": 100})
    browser.call("Profiler.start")
    browser.evaluate(START)
    drag(browser, distance, step)
    # The fling ends when the offset holds still for a while.
    last, still = None, 0
    while still < 4:
        time.sleep(0.1)
        offset = browser.evaluate("document.getElementById('scroller').scrollTop")
        still = still + 1 if offset == last else 0
        last = offset
    seen = browser.evaluate(STOP)
    profile = browser.call("Profiler.stop")["profile"]
    by_kind, per_frame = busy(profile)
    frames = seen["frames"]
    intervals = [b - a for a, b in itertools.pairwise(frames)]
    moving = len(intervals) or 1
    late = sum(1 for gap in intervals if gap > 1.5 * FRAME_MS)
    dropped = sum(max(0, round(gap / FRAME_MS) - 1) for gap in intervals)
    active = [ms for ms in per_frame if ms > 0.05]
    return {
        "gesture": name,
        "distance": distance,
        "step": step,
        "scroll_end": seen["scroll"],
        "frames": len(frames),
        "late_frames": late,
        "dropped_frames": dropped,
        "busy_ms_by_kind": {k: round(v, 2) for k, v in sorted(by_kind.items())},
        "busy_ms_per_frame": {
            "mean": round(sum(per_frame) / len(per_frame), 3),
            "p95": round(sorted(per_frame)[int(0.95 * (len(per_frame) - 1))], 3),
            "max": round(max(per_frame), 3),
            "frames_with_work": len(active),
        },
        "calls": seen["calls"],
        "calls_per_frame": {k: round(v / moving, 2) for k, v in seen["calls"].items()},
        "time_ms": {k: round(v, 2) for k, v in seen["time"].items()},
    }


def png(width, height, rgb):
    """A PNG WIDTH by HEIGHT of the colour RGB, banded so it is no flat fill."""
    rows = b"".join(
        b"\0" + bytes(c * (6 + y % 40) // 46 for c in rgb) * width
        for y in range(height)
    )

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def media_notes(phone):
    """A note whose one recording has a transcript of about 450 words, and
    a note with three photos, a wide one, a tall one and a square one."""
    store = phone.store
    audio = b"\x1aE\xdf\xa3 opus" * 64
    store.put_blob(audio, "audio/webm")
    blob = hashlib.sha256(audio).hexdigest()
    part = {"kind": "audio", "blob": f"sha256:{blob}", "type": "audio/webm"}
    manifest = {
        "schema": NOTE_SCHEMA,
        "source": "cli",
        "text": TRANSCRIBED + "the fence line, walked end to end",
        "parts": [part],
    }
    store.create(manifest)
    store.set_transcript(blob, (WORDS * 15).strip() + "\n\n" + (WORDS * 4).strip())
    parts = []
    for size, rgb in (
        ((1600, 1200), (90, 140, 110)),
        ((900, 1600), (140, 110, 80)),
        ((1200, 1200), (110, 120, 150)),
    ):
        data = png(*size, rgb)
        store.put_blob(data, "image/png")
        hex = hashlib.sha256(data).hexdigest()
        parts.append({"kind": "image", "blob": f"sha256:{hex}", "type": "image/png"})
    manifest = {
        "schema": NOTE_SCHEMA,
        "source": "cli",
        "text": PHOTOGRAPHED + "the beds as they stand now",
        "parts": parts,
    }
    store.create(manifest)


def populate(phone, rows, opened, media=False):
    """ROWS notes, the last of them OPENED bytes long when OPENED is not 0,
    with media_notes's notes before it when MEDIA."""
    for n in range(rows - (1 if opened else 0)):
        body = f"Note {n}: " + WORDS * 6 + "\n\n" + WORDS * 4
        phone.note(body)
    if media:
        media_notes(phone)
    if opened:
        phone.note(OPENED + (WORDS * 200)[: opened - len(OPENED)])
    phone.proxy.fail_puts = True
    phone.open()
    phone.browser.evaluate(
        """import('/queue.js').then(async (q) => {
             const at = '2026-11-08T12:00:00Z';
             await q.addText({id: '20261108T120000Z-wait', text: 'pick up the seed order',
                              hint: 'arc', created: at});
             await q.addText({id: '20261108T120001Z-refd', text: 'too long for the service',
                              hint: null, created: at});
             await q.update('20261108T120001Z-refd', {state: 'refused', error: 'too large'});
             await q.addText({id: '20261108T120002Z-conf', text: 'sent twice from two phones',
                              hint: 'karst', created: at});
             await q.update('20261108T120002Z-conf', {state: 'conflict',
                                                       error: 'a different body'});
           })"""
    )


def button(name):
    return (
        "[...document.querySelectorAll('#tree button')]"
        f".find((e) => e.textContent.startsWith({json.dumps(name)}))"
    )


def reveal(browser, name):
    """Scrolls to the row whose first line starts with NAME. A row is built
    once it is near the viewport, wherever notes made in the same second
    put it: the list is scrolled through until it is, each step given a
    second for its rows to be built, as a throttled page takes a few
    frames to build them."""
    scroller = "document.getElementById('scroller')"
    end = browser.evaluate(f"{scroller}.scrollHeight")
    for top in range(0, int(end) + 600, 600):
        browser.evaluate(f"{scroller}.scrollTo(0, {top})")
        try:
            browser.wait_for(f"!!{button(name)}", timeout=1, what=name)
            return
        except AssertionError:
            continue
    browser.wait_for(f"!!{button(name)}", what=name)


def show(phone, rows, opened, name=OPENED):
    """Pages the recent list back to ROWS rows and, when OPENED, opens the
    note whose first line starts with NAME."""
    browser = phone.browser
    # The list's length, built or not: its rows are built near the viewport.
    count = (
        "+(document.querySelector('#tree ul[aria-label=Recent] > li')"
        "?.getAttribute('aria-setsize') ?? 0)"
    )
    browser.wait_for(f"{count} >= {min(rows, 20)}", what="the first page")
    # A page's rows arrive a few a frame, so the last page can still be
    # coming in when the button is gone for good.
    while browser.evaluate(count) < rows:
        # Clicked once it is there: it reads Loading older items while a
        # page comes in.
        browser.wait_for(
            f"(() => {{ const b = {button('Show older items')}; b?.click();"
            f" return !!b || {count} >= {rows}; }})()",
            what="Show older items",
        )
        browser.wait_for(f"!{button('Loading older items')}", what="older rows")
    if opened:
        reveal(browser, name)
        browser.evaluate(f"{button(name)}.click()")
        browser.wait_for(
            "![...document.querySelectorAll('#tree p')].some((e) => e.textContent === '(loading)')",
            what="the opened note",
        )
    time.sleep(1)


def update(phone):
    """What choosing Original photos and Smaller again, state changes that
    move the layout, costs."""
    browser = phone.browser
    browser.evaluate(START)
    took = browser.evaluate(
        """(async () => {
              const frame = () => new Promise((done) => requestAnimationFrame(done));
              const start = performance.now();
              for (const name of ["Original", "Smaller"]) {
                [...document.querySelectorAll('#tree button')].find((b) => b.textContent === name).click();
                await frame(); await frame();
              }
              return performance.now() - start; })()"""
    )
    seen = browser.evaluate(STOP)
    return {
        "wall_ms_two_choices": round(took, 1),
        "calls": seen["calls"],
        "time_ms": {k: round(v, 2) for k, v in seen["time"].items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--rates", type=float, nargs="+", default=[4, 6])
    parser.add_argument("--rows", type=int, default=20, help="recent rows shown")
    parser.add_argument(
        "--open", type=int, default=0, metavar="BYTES", help="open a note this long"
    )
    parser.add_argument(
        "--media",
        choices=sorted(MEDIA),
        help="open a note with a long transcript or with three photos",
    )
    parser.add_argument(
        "--static",
        type=Path,
        metavar="DIR",
        help="serve the page from another copy of src/tray/phone",
    )
    parser.add_argument(
        "--software",
        action="store_true",
        help="composite in software, as headless Chromium does by default",
    )
    args = parser.parse_args()
    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        tone = tmp / "silence.wav"
        with wave.open(str(tone), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(48000)
            out.writeframes(bytes(96000))
        config = {**defaults(), "destinations": ["arc", "karst", "garden"]}
        flags = [] if args.software else GPU
        phone = Phone(tmp, (browser, shutil.which("node")), tone, config, flags)
        if args.static:
            phone.server.static_dir = args.static.resolve()
        try:
            phone.inject(PROBE)
            phone.browser.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": WIDTH,
                    "height": HEIGHT,
                    "deviceScaleFactor": DENSITY,
                    "mobile": True,
                },
            )
            phone.browser.call(
                "Emulation.setTouchEmulationEnabled",
                {"enabled": True, "maxTouchPoints": 5},
            )
            populate(phone, args.rows, args.open, media=bool(args.media))
            phone.browser.reload()
            phone.browser.wait_for(
                "[...document.querySelectorAll('#tree li')].length >= 23",
                what="the queue and recent rows",
            )
            if args.media:
                show(phone, args.rows, True, MEDIA[args.media])
            else:
                show(phone, args.rows, args.open)
            content = phone.browser.evaluate(
                "document.getElementById('content').offsetHeight"
            )
            runs, updates = [], []
            for rate in args.rates:
                phone.browser.call("Emulation.setCPUThrottlingRate", {"rate": rate})
                phone.browser.evaluate(
                    "document.getElementById('scroller').scrollTo(0, 0)"
                )
                for name, distance, step in GESTURES:
                    run = gesture(phone, name, distance, step)
                    run["cpu_throttling"] = rate
                    runs.append(run)
                    print(summary(run))
                changed = update(phone)
                changed["cpu_throttling"] = rate
                updates.append(changed)
                print(f"{rate:g}x a layout that moves: {changed['time_ms']}")
            phone.browser.call("Emulation.setCPUThrottlingRate", {"rate": 1})
            idle = phone.browser.evaluate(
                f"""(async () => {{ {START.strip()};
                     await new Promise((done) => setTimeout(done, 2000));
                     return {STOP.strip()}; }})()"""
            )
        finally:
            phone.close()
    result = {
        "viewport": [WIDTH, HEIGHT, DENSITY],
        "compositing": "software" if args.software else "gpu (swiftshader)",
        "content_height": content,
        "rows": args.rows,
        "opened_note_bytes": args.open,
        "opened_media": args.media,
        "runs": runs,
        "updates": updates,
        "at_rest_2s_calls": idle["calls"],
    }
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print("at rest for 2 s:", idle["calls"] or "no calls")


def summary(run):
    frame = run["busy_ms_per_frame"]
    calls = ", ".join(f"{k} {v}" for k, v in sorted(run["calls_per_frame"].items()))
    return (
        f"{run['cpu_throttling']:g}x {run['gesture']:<9} frames {run['frames']:>3}"
        f" dropped {run['dropped_frames']:>3}  busy/frame mean {frame['mean']:.2f} ms"
        f" p95 {frame['p95']:.2f} max {frame['max']:.2f}"
        f"  [{', '.join(f'{k} {v:.0f}' for k, v in run['busy_ms_by_kind'].items())}]"
        f"\n    per frame: {calls or 'nothing'}"
    )


if __name__ == "__main__":
    main()
