"""Measure what the phone app costs in use: its memory with a long page, and
the CPU and allocation of a recording.

    uv run python scripts/phone_use.py OUT.json [--rows 100] [--open 15000] [--rate 4]

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone at a device pixel ratio of 3.5, with ROWS recent items paged
in and a note of OPEN bytes opened. It records:

- memory: the tiles' and the dock's backing stores, scrolled to the top and
  to the end; the module's linear memory; the JavaScript heap after a
  collection; and the DOM's nodes and listeners;
- a recording of RECORD seconds with the CPU throttled RATE times: display
  frames, the main thread's busy time by where it ran (recording and
  metering, the queue's IndexedDB writes, the dock's layout and drawing),
  and the bytes allocated per frame, from V8's sampling heap profiler
  keeping collected objects.

The browser composites on SwiftShader's software GPU, as a phone does on
its own. It writes the numbers to OUT.json and prints them.
"""

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "phone"))
sys.path.insert(0, str(ROOT / "scripts"))

from conftest import Phone, find_browser
from phone_perf import DENSITY, GPU, HEIGHT, WIDTH, populate, show

from tray.config import defaults

RECORD = 5

BACKING = """[...document.querySelectorAll('canvas')].reduce((sum, c) => {
  sum[c.id || 'tiles'] = (sum[c.id || 'tiles'] ?? 0) + c.width * c.height * 4;
  return sum; }, {})"""
FILES = {
    "record.js": "recording",
    "queue.js": "queue",
    "host.js": "host",
    "draw.js": "drawing",
    "state.js": "state",
    "tree.js": "mirror",
    "app.js": "app",
}


def kind_of(frame):
    url, name = frame["url"], frame["functionName"]
    if url.startswith("wasm://") or url.endswith(".wasm") or name.startswith("$"):
        return "module"
    for file, kind in FILES.items():
        if url.endswith(file):
            return kind
    if name == "(idle)":
        return "idle"
    if name.startswith("("):
        return "browser"
    return "other script"


def memory(phone):
    browser = phone.browser
    scroller = "document.getElementById('scroller')"
    top = browser.evaluate(BACKING)
    browser.evaluate(f"{scroller}.scrollTo(0, {scroller}.scrollHeight)")
    time.sleep(1)
    end = browser.evaluate(BACKING)
    browser.evaluate(f"{scroller}.scrollTo(0, 0)")
    time.sleep(1)
    browser.call("HeapProfiler.enable")
    browser.call("HeapProfiler.collectGarbage")
    heap = browser.call("Runtime.getHeapUsage")
    counters = browser.call("Memory.getDOMCounters")
    linear = browser.evaluate(
        """(async () => {
             const {instance} = await WebAssembly.instantiateStreaming(fetch('/tray.wasm'),
               {kit: {measure_text: () => 0, line_height: () => 0, now_ms: () => 0}});
             return instance.exports.memory.buffer.byteLength; })()"""
    )
    return {
        "backing_bytes_at_top": top,
        "backing_bytes_at_end": end,
        "module_memory_bytes": linear,
        "js_heap_used_bytes": heap["usedSize"],
        "dom": counters,
        "content_height": browser.evaluate(f"{scroller}.scrollHeight"),
    }


def recording(phone, rate):
    browser = phone.browser
    browser.call("Emulation.setCPUThrottlingRate", {"rate": rate})
    phone.press("Start recording")
    browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(1)
    browser.call("Profiler.enable")
    browser.call("Profiler.setSamplingInterval", {"interval": 100})
    browser.call("HeapProfiler.enable")
    browser.call(
        "HeapProfiler.startSampling",
        {
            "samplingInterval": 256,
            "includeObjectsCollectedByMajorGC": True,
            "includeObjectsCollectedByMinorGC": True,
        },
    )
    browser.call("Profiler.start")
    frames = browser.evaluate(
        f"""new Promise((done) => {{ let n = 0; const start = performance.now();
             const tick = () => {{ n++; if (performance.now() - start < {RECORD * 1000})
               requestAnimationFrame(tick); else done(n); }};
             requestAnimationFrame(tick); }})""",
        timeout=RECORD * 4 + 30,
    )
    profile = browser.call("Profiler.stop")["profile"]
    sampled = browser.call("HeapProfiler.stopSampling")["profile"]
    browser.call("Emulation.setCPUThrottlingRate", {"rate": 1})
    phone.press("Stop recording")
    browser.wait_for("document.body.dataset.recording === 'false'")

    kinds = {node["id"]: kind_of(node["callFrame"]) for node in profile["nodes"]}
    busy = {}
    for sample, delta in zip(profile["samples"], profile["timeDeltas"], strict=True):
        kind = kinds[sample]
        busy[kind] = busy.get(kind, 0) + delta / 1000
    span = (profile["endTime"] - profile["startTime"]) / 1000

    allocated = {}

    def walk(node):
        kind = kind_of(node["callFrame"])
        allocated[kind] = allocated.get(kind, 0) + node["selfSize"]
        for child in node.get("children", []):
            walk(child)

    walk(sampled["head"])
    total = sum(allocated.values())
    return {
        "cpu_throttling": rate,
        "seconds": RECORD,
        "frames": frames,
        "busy_ms_per_frame": {
            k: round(v / frames, 3) for k, v in sorted(busy.items()) if k != "idle"
        },
        "busy_share": round(1 - busy.get("idle", 0) / span, 3),
        "allocated_bytes_per_frame": round(total / frames),
        "allocated_bytes_per_frame_by_kind": {
            k: round(v / frames) for k, v in sorted(allocated.items()) if v
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--rows", type=int, default=100)
    parser.add_argument("--open", type=int, default=15000, metavar="BYTES")
    parser.add_argument("--rate", type=float, default=4)
    args = parser.parse_args()
    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        phone = Phone(
            tmp,
            (browser, shutil.which("node")),
            _tone(tmp),
            {**defaults(), "destinations": ["arc", "karst", "garden"]},
            GPU,
        )
        try:
            phone.browser.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": WIDTH,
                    "height": HEIGHT,
                    "deviceScaleFactor": DENSITY,
                    "mobile": True,
                },
            )
            populate(phone, args.rows, args.open)
            phone.browser.reload()
            show(phone, args.rows, args.open)
            result = {
                "rows": args.rows,
                "opened_note_bytes": args.open,
                "memory": memory(phone),
                "recording": recording(phone, args.rate),
            }
        finally:
            phone.close()
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


def _tone(tmp):
    import math
    import struct
    import wave

    path = tmp / "tone.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(48000)
        out.writeframes(
            b"".join(
                struct.pack("<h", round(9000 * math.sin(2 * math.pi * 440 * n / 48000)))
                for n in range(48000 * 10)
            )
        )
    return path


if __name__ == "__main__":
    main()
