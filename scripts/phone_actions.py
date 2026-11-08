"""Measure what each discrete action costs the phone app's main thread.

    uv run python scripts/phone_actions.py OUT.json [--rows 100] [--open 15000] [--rate 6]
        [--static DIR]

runs the app against the real service, as the browser tests do
(tests/phone/conftest.py), in a headless Chromium-family browser emulating a
412 by 915 phone at a device pixel ratio of 3.5, its CPU throttled RATE
times, with ROWS recent items paged in and a note of OPEN bytes opened. Each
action runs REPEAT times under a CPU profile sampled every 100
microseconds:

- Settings opened and closed, a destination picked and unpicked, a note
  closed and opened, a queue entry added, a live update (an item written
  to the store), and a recording started and stopped.

Each action starts in the page from a timer set LEAD seconds into the
profile, its control found beforehand, and the work sampled before then is
left out, so the DevTools protocol's own evaluation is not counted.
STATIC serves the page from another copy of src/tray/phone, to measure an
earlier revision against the same service.

For each it reports the longest stretch of main-thread work, which is what
one frame has to hold, and all the work the action caused, both split by
where it ran: the module, the host, the drawing, the mirror, the state
writer, the app and the browser's own work; and the N functions that ran
longest, by their own time averaged over the runs. The browser composites on
SwiftShader's software GPU, as a phone does on its own.
"""

import argparse
import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "phone"))
sys.path.insert(0, str(ROOT / "scripts"))

from conftest import Phone, find_browser
from phone_perf import DENSITY, GPU, HEIGHT, OPENED, WIDTH, button, populate, show
from phone_use import _tone, kind_of

from tray.config import defaults

REPEAT = 3
BUDGET_MS = 8.3
# When, into the profile, the action starts.
LEAD = 0.4


def later(source):
    """Runs SOURCE in the page LEAD seconds from now."""
    return f"setTimeout(() => {{ {source} }}, {LEAD * 1000})"


def click(name):
    return f"{{ const control = {button(name)}; {later('control.click()')}; }}"


def profiled(phone, act, settle=0.6):
    """The main thread's work from ACT, which starts LEAD seconds in, until
    it settles: its longest stretch and the whole, each by kind, in
    milliseconds."""
    browser = phone.browser
    browser.call("Profiler.start")
    act()
    time.sleep(LEAD + settle)
    profile = browser.call("Profiler.stop")["profile"]
    kinds = {node["id"]: kind_of(node["callFrame"]) for node in profile["nodes"]}
    names = {
        node["id"]: f"{node['callFrame']['functionName'] or '(anonymous)'}"
        f" {node['callFrame']['url'].rsplit('/', 1)[-1]}:{node['callFrame']['lineNumber'] + 1}"
        for node in profile["nodes"]
    }
    functions = {}
    stretches, current = [], {}
    # Samples from before the action, less a margin for the timer's own
    # lateness under throttling, are the evaluation's.
    skip, at = (LEAD - 0.1) * 1e6, 0
    for sample, delta in zip(profile["samples"], profile["timeDeltas"], strict=True):
        at += delta
        if at < skip:
            continue
        kind = kinds[sample]
        if kind == "idle":
            if current:
                stretches.append(current)
            current = {}
            continue
        current[kind] = current.get(kind, 0) + delta / 1000
        functions[names[sample]] = functions.get(names[sample], 0) + delta / 1000
    if current:
        stretches.append(current)
    total = {}
    for stretch in stretches:
        for kind, ms in stretch.items():
            total[kind] = total.get(kind, 0) + ms
    longest = max(stretches, key=lambda s: sum(s.values()), default={})
    return longest, total, functions


def actions(phone):
    browser = phone.browser
    note = OPENED

    def queue_entry():
        browser.evaluate("""import('/queue.js').then((q) => { window.__queue = q; })""")
        browser.evaluate(
            later(
                """window.__queue.addText({
                 id: `20261108T13${String(Date.now() % 10000).padStart(4, '0')}Z-perf`,
                 text: 'queued for the measurement', hint: null,
                 created: '2026-11-08T13:00:00Z'})"""
            )
        )

    def live():
        time.sleep(LEAD)
        phone.note(f"a live update {time.monotonic()}")

    def recording(down):
        name = "Start recording" if down else "Stop recording"
        browser.evaluate(click(name))

    return [
        ("open Settings", lambda: browser.evaluate(click("Settings")), "Settings"),
        ("close Settings", lambda: browser.evaluate(click("Settings")), "Settings"),
        ("pick a destination", lambda: browser.evaluate(click("arc")), None),
        ("unpick it", lambda: browser.evaluate(click("arc")), None),
        ("close the note", lambda: browser.evaluate(click(note)), None),
        ("open the note", lambda: browser.evaluate(click(note)), None),
        ("add a queue entry", queue_entry, None),
        ("a live update", live, None),
        ("start recording", lambda: recording(True), None),
        ("stop recording", lambda: recording(False), None),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--rows", type=int, default=100)
    parser.add_argument("--open", type=int, default=15000, metavar="BYTES")
    parser.add_argument("--rate", type=float, default=6)
    parser.add_argument("--static", type=Path, metavar="DIR")
    parser.add_argument("--functions", type=int, default=12, metavar="N")
    args = parser.parse_args()
    browser = find_browser()
    if browser is None:
        sys.exit("no Chromium-family browser found ($CHROMIUM or helium-browser)")
    results = {}
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        phone = Phone(
            tmp,
            (browser, shutil.which("node")),
            _tone(tmp),
            {**defaults(), "destinations": ["arc", "karst", "garden"]},
            GPU,
        )
        if args.static:
            phone.server.static_dir = args.static.resolve()
        try:
            b = phone.browser
            b.call(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": WIDTH,
                    "height": HEIGHT,
                    "deviceScaleFactor": DENSITY,
                    "mobile": True,
                },
            )
            populate(phone, args.rows, args.open)
            phone.proxy.fail_puts = True
            b.reload()
            show(phone, args.rows, args.open)
            b.call("Profiler.enable")
            b.call("Profiler.setSamplingInterval", {"interval": 100})
            b.call("Emulation.setCPUThrottlingRate", {"rate": args.rate})
            for _ in range(REPEAT):
                for name, act, _ in actions(phone):
                    runs = results.setdefault(name, [])
                    runs.append(profiled(phone, act, settle=1.2))
        finally:
            phone.close()
    report = {
        "rate": args.rate,
        "rows": args.rows,
        "opened_note_bytes": args.open,
        "actions": {},
    }
    for name, runs in results.items():
        longest = [sum(r[0].values()) for r in runs]
        total = [sum(r[1].values()) for r in runs]
        worst = max(runs, key=lambda r: sum(r[0].values()))[0]
        functions = {}
        for run in runs:
            for function, ms in run[2].items():
                functions[function] = functions.get(function, 0) + ms / len(runs)
        top = sorted(functions.items(), key=lambda f: -f[1])[: args.functions]
        report["actions"][name] = {
            "longest_ms_median": round(statistics.median(longest), 2),
            "longest_ms_max": round(max(longest), 2),
            "total_ms_median": round(statistics.median(total), 2),
            "worst_longest_by_kind": {k: round(v, 2) for k, v in sorted(worst.items())},
            "top_functions_ms_mean": {f: round(ms, 2) for f, ms in top},
        }
        flag = "over" if statistics.median(longest) > BUDGET_MS else "within"
        print(
            f"{name:<18} longest {statistics.median(longest):6.2f} ms (max {max(longest):6.2f})"
            f" total {statistics.median(total):6.2f} ms  {flag} {BUDGET_MS} ms"
            f"  [{', '.join(f'{k} {v:.1f}' for k, v in sorted(worst.items()))}]"
        )
        for function, ms in top:
            print(f"    {ms:6.2f} ms  {function}")
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
