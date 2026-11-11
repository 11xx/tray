"""The phone app's frame paths, driven in a headless browser emulating a
phone: what a scroll, a fling, rest and a recording cost the main thread,
what the tiles hold, and the dock and the note field under the keyboard.

The module's exports and imports and the canvas drawing calls are counted by
wrappers the test injects before the page loads, never by the page."""

import itertools
import time

from conftest import control, listed

WIDTH, HEIGHT, DENSITY = 412, 915, 3.5
KEYBOARD_HEIGHT = 400  # the viewport left above an emulated keyboard

PROBE = r"""
(() => {
  const probe = window.__probe = {calls: {}, drawn: [], texts: []};
  const count = (name) => { probe.calls[name] = (probe.calls[name] ?? 0) + 1; };
  const counted = (name, fn) => function (...args) {
    count(name);
    return (probe.answered[name] = fn.apply(this, args));
  };
  // Each export's last answer, and the module's memory, to read them in.
  probe.answered = {};
  const wrapInstance = (instance) => {
    const exports = {};
    for (const [name, value] of Object.entries(instance.exports)) {
      exports[name] = typeof value === "function" ? counted(name, value) : value;
    }
    probe.memory = instance.exports.memory;
    return {exports};
  };
  for (const way of ["instantiate", "instantiateStreaming"]) {
    const original = WebAssembly[way];
    WebAssembly[way] = async function (source, imports) {
      count(way);
      const kit = {};
      for (const [name, fn] of Object.entries(imports.kit)) kit[name] = counted(name, fn);
      const made = await original.call(this, source, {...imports, kit});
      if (made instanceof WebAssembly.Instance) return wrapInstance(made);
      return {module: made.module, instance: wrapInstance(made.instance)};
    };
  }
  // A canvas the page shows is drawn when a bitmap is handed to it.
  const show = ImageBitmapRenderingContext.prototype.transferFromImageBitmap;
  ImageBitmapRenderingContext.prototype.transferFromImageBitmap = function (bitmap) {
    if (bitmap) {
      const dock = this.canvas.id === "dock" || this.canvas.parentElement.id === "dock";
      probe.drawn.push(dock ? `dock ${this.canvas.style.bottom}` : `tile ${this.canvas.style.top}`);
    }
    return show.call(this, bitmap);
  };
  // The drawing in a worker is counted there, before the worker's own
  // module runs, and reported here: each drawing call, and each text drawn
  // with the height of the canvas it is drawn on.
  const inWorker = `
    const report = new BroadcastChannel("probe");
    const context = OffscreenCanvasRenderingContext2D.prototype;
    for (const name of ["fillRect", "clearRect", "fill", "stroke", "fillText", "drawImage"]) {
      const fn = context[name];
      context[name] = function (...args) {
        report.postMessage(name === "fillText" ? {text: args[0], height: this.canvas.height} : {});
        return fn.apply(this, args);
      };
    }`;
  new BroadcastChannel("probe").onmessage = ({data}) => {
    count("draw");
    if (data.text !== undefined) probe.texts.push(data);
  };
  const Worker = window.Worker;
  const blob = (source) => URL.createObjectURL(new Blob([source], {type: "text/javascript"}));
  window.Worker = function (url, options) {
    const real = new URL(url, location.href).href;
    return new Worker(blob(`import "${blob(inWorker)}"; import "${real}";`), options);
  };
})();
"""
SCROLLER = "document.getElementById('scroller')"


def frames(phone, count=2):
    """Waits for COUNT display frames."""
    phone.browser.evaluate(
        "new Promise((done) => { let n = COUNT; const next = () => --n > 0 ?"
        " requestAnimationFrame(next) : done(); requestAnimationFrame(next); })".replace(
            "COUNT", str(count)
        )
    )


def emulate(phone, height=HEIGHT):
    phone.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": WIDTH,
            "height": height,
            "deviceScaleFactor": DENSITY,
            "mobile": True,
        },
    )


def open_phone(phone, items=0, long=False, queue=0, destinations=None):
    p = phone(**({"hints": destinations} if destinations else {}))
    p.inject(PROBE)
    emulate(p)
    p.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    words = "we went over the garden plan again and moved the beans to the south fence "
    for n in range(items):
        body = f"note {n}: " + (words * 8 + "\n\n" + words * 4 if long else "short")
        p.note(body)
    p.open()
    if queue:
        p.proxy.fail_puts = True
        p.browser.evaluate(
            """import('/queue.js').then(async (q) => {
                 for (let i = 0; i < COUNT; i++) {
                   const id = `20261108T1200${String(i).padStart(2, '0')}Z-test`;
                   await q.addText({id, text: `entry ${i}`, hint: null,
                                    created: '2026-11-08T12:00:00Z'});
                   await q.update(id, {state: 'refused', error: 'refused for the test'});
                 }
               })""".replace("COUNT", str(queue))
        )
    p.browser.wait_for(
        f"[...document.querySelectorAll('#tree li')].length >= {items + queue}",
        what="the rows",
    )
    time.sleep(0.5)
    frames(p, 3)
    return p


def fling(phone, distance, step=60):
    """A finger dragged DISTANCE pixels up the screen (negative: down),
    starting above the dock, STEP pixels a display frame, and lifted while
    moving, so the scroller flings on; waits until it holds still."""
    browser = phone.browser
    y = 500 if distance > 0 else 150
    sign = -1 if distance > 0 else 1
    touch = "Input.dispatchTouchEvent"
    browser.call(
        touch, {"type": "touchStart", "touchPoints": [{"x": WIDTH / 2, "y": y}]}
    )
    for _ in range(abs(distance) // step):
        y += sign * step
        browser.call(
            touch, {"type": "touchMove", "touchPoints": [{"x": WIDTH / 2, "y": y}]}
        )
        time.sleep(1 / 60)
    browser.call(touch, {"type": "touchEnd", "touchPoints": []})
    last, still = None, 0
    while still < 4:
        time.sleep(0.05)
        offset = browser.evaluate(f"{SCROLLER}.scrollTop")
        still = still + 1 if offset == last else 0
        last = offset
    return last


def test_show_older_items_adds_a_few_rows_a_frame(phone):
    """Show older items lengthens the list it fetched over several display
    frames, no frame adding more than four rows, until the whole page is
    in it. Rejects a frame that lays out and measures a whole page of new
    rows at once."""
    p = phone()
    for n in range(40):
        p.note(f"older note {n}")
    p.open()
    rows = listed()
    p.browser.wait_for(f"{rows} === 20", what="the first page")
    p.browser.evaluate(
        f"""(() => {{
             const seen = window.__rows = [];
             const tick = () => {{ seen.push({rows}); if (seen.at(-1) < 40)
               requestAnimationFrame(tick); }};
             requestAnimationFrame(tick);
           }})()"""
    )
    p.press("Show older items")
    p.browser.wait_for(f"{rows} === 40", what="the older page")
    p.browser.wait_for("window.__rows.at(-1) === 40")
    seen = p.browser.evaluate("window.__rows")
    steps = [b - a for a, b in itertools.pairwise(seen) if b != a]
    assert sum(steps) == 20
    assert max(steps) <= 4, steps


def dock_shown(phone, record="Start recording"):
    """Whether the dock's drawing and its controls, Record named RECORD, are
    rendered, and the names of the buttons in the accessibility tree."""
    shown = phone.browser.evaluate(
        f"""[document.getElementById('dock').checkVisibility(),
             {control(record)}?.checkVisibility() ?? false]"""
    )
    nodes = phone.browser.call("Accessibility.getFullAXTree")["nodes"]
    buttons = {
        node.get("name", {}).get("value")
        for node in nodes
        if not node.get("ignored") and node.get("role", {}).get("value") == "button"
    }
    return shown, buttons
