"""Measure how fast the phone app opens: cold, with nothing cached, and warm,
with its service worker installed.

    uv run python scripts/phone_startup.py OUT.json [--runs 3] [--rate 4] [--static DIR]

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone at a device pixel ratio of 3.5, its CPU throttled RATE
times and its network shaped like a slow 4G link, 150 ms round trips and
1.6 Mbit/s down, by the test proxy, so the service worker's fetches are
shaped too. The page holds 20 recent items. For each
run it records, from the navigation's start:

- first frame: when the page first shows a drawn bitmap, the module having
  laid the screen out;
- recent shown: when the page first shows a recent row;
- ready: when the app marks itself ready (data-ready);
- every file the page fetched, with its bytes on the wire and decoded, and
  whether the service worker answered it.

The browser composites on SwiftShader's software GPU, as a phone does on
its own. STATIC serves the page from another copy of src/tray/phone, to
measure an earlier revision against the same service. It writes the
numbers to OUT.json and prints the medians.
"""

import argparse
import json
import shutil
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tests" / "phone"))

from conftest import Phone, find_browser

from tray.config import defaults

WIDTH, HEIGHT, DENSITY = 412, 915, 3.5
GPU = ["--enable-gpu", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
# A round trip in seconds and the link's bytes a second, down.
SLOW_4G = (0.150, 1.6e6 / 8)
WORDS = "we went over the garden plan again and moved the beans to the south fence "

# When the page first shows a drawn bitmap, and when it first shows a recent
# row: the drawing worker's bitmaps reach the page's canvases, and the
# mirror's nodes change, in the task that shows them, so a check after that
# task sees the row whose bitmap it showed.
PROBE = r"""
(() => {
  const marks = window.__marks = {};
  const shown = () => {
    marks.firstText ??= performance.now();
    if (marks.recent === undefined) {
      queueMicrotask(() => {
        const rows = document.querySelectorAll("#tree button");
        if ([...rows].some((row) => row.textContent.startsWith("Note "))) marks.recent ??= performance.now();
      });
    }
  };
  const transfer = ImageBitmapRenderingContext.prototype.transferFromImageBitmap;
  ImageBitmapRenderingContext.prototype.transferFromImageBitmap = function (bitmap) {
    shown();
    return transfer.call(this, bitmap);
  };
  document.addEventListener("DOMContentLoaded", () => {
    new MutationObserver(() => {
      if (document.body.dataset.ready === "true") marks.ready ??= performance.now();
    }).observe(document.body, {attributes: true, attributeFilter: ["data-ready"]});
  });
})();
"""

READ = """(() => {
  return {
    marks: window.__marks,
    files: performance.getEntriesByType('resource').concat(performance.getEntriesByType('navigation'))
      .map((e) => ({name: new URL(e.name).pathname, wire: e.transferSize, body: e.encodedBodySize,
                    decoded: e.decodedBodySize, worker: e.workerStart > 0, end: e.responseEnd})),
  };
})()"""


def load(phone):
    """Navigates to the app and waits until it is ready and shows recent."""
    browser = phone.browser
    browser.evaluate("window.__left = true")
    browser.call("Page.navigate", {"url": phone.origin + "/"})
    browser.wait_for(
        "window.__left !== true && document.body?.dataset.ready === 'true'"
        " && window.__marks?.recent !== undefined",
        timeout=120,
        what="the app to be ready",
    )
    return browser.evaluate(READ)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--rate", type=float, default=4)
    parser.add_argument(
        "--static",
        type=Path,
        metavar="DIR",
        help="serve the page from another copy of src/tray/phone",
    )
    args = parser.parse_args()
    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    runs = {"cold": [], "warm": []}
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        tone = tmp / "silence.wav"
        with wave.open(str(tone), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(48000)
            out.writeframes(bytes(96000))
        config = {**defaults(), "destinations": ["arc", "karst", "garden"]}
        phone = Phone(tmp, (browser, shutil.which("node")), tone, config, GPU)
        if args.static:
            phone.server.static_dir = args.static.resolve()
        try:
            for n in range(20):
                phone.note(f"Note {n}: " + WORDS * 6)
            b = phone.browser
            phone.inject(PROBE)
            b.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": WIDTH,
                    "height": HEIGHT,
                    "deviceScaleFactor": DENSITY,
                    "mobile": True,
                },
            )
            b.call("Network.enable")
            phone.proxy.shape = SLOW_4G
            b.call("Emulation.setCPUThrottlingRate", {"rate": args.rate})
            for _ in range(args.runs):
                b.call("Page.navigate", {"url": "about:blank"})
                time.sleep(0.5)
                b.call(
                    "Storage.clearDataForOrigin",
                    {"origin": phone.origin, "storageTypes": "all"},
                )
                b.call("Network.clearBrowserCache")
                runs["cold"].append(load(phone))
                b.wait_for("navigator.serviceWorker.controller !== null", timeout=60)
                runs["warm"].append(load(phone))
        finally:
            phone.close()
    result = {
        "rate": args.rate,
        "network": {"rtt_s": SLOW_4G[0], "bytes_s": SLOW_4G[1]},
        "runs": runs,
        "medians": {},
    }
    for kind, seen in runs.items():
        medians = {
            mark: round(statistics.median(run["marks"].get(mark) or 0 for run in seen))
            for mark in ("firstText", "recent", "ready")
        }
        files = seen[-1]["files"]
        medians["wire_bytes"] = sum(f["wire"] for f in files)
        medians["decoded_bytes"] = sum(f["decoded"] for f in files)
        result["medians"][kind] = medians
        print(kind, medians)
        for f in sorted(files, key=lambda f: f["end"]):
            print(
                f"    {f['name']:<24} wire {f['wire']:>7} decoded {f['decoded']:>7}"
                f" worker {'yes' if f['worker'] else 'no ':<3} done {f['end']:>7.0f} ms"
            )
    args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
