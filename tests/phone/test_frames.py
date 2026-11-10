"""The phone app's frame paths, driven in a headless browser emulating a
phone: what a scroll, a fling, rest and a recording cost the main thread,
what the tiles hold, and the dock and the note field under the keyboard.

The module's exports and imports and the canvas drawing calls are counted by
wrappers the test injects before the page loads, never by the page."""

import itertools
import math
import time

import pytest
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
RESET = (
    "window.__probe.calls = {}; window.__probe.drawn = []; window.__probe.texts = []"
)
SEEN = "({calls: window.__probe.calls, drawn: window.__probe.drawn})"
LAYOUT = ("kit_layout", "kit_frame")  # the module's layout, by either name
SCROLLER = "document.getElementById('scroller')"
LIVE_TILES = """[...document.querySelectorAll('#tiles canvas')]
  .filter((c) => c.width > 0 && c.style.visibility !== 'hidden').map((c) => c.style.top)"""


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


def module_calls(calls):
    return {
        name: n for name, n in calls.items() if name.startswith(("kit_", "measure"))
    }


def test_a_scroll_costs_the_main_thread_nothing(phone):
    """With the state unchanged, every tile near the viewport drawn, and the
    scroll within half the recent list's reach of its window's edges (here
    the whole list is in it), a programmatic scroll and a touch fling, down
    and back, call nothing in the module (no layout, no measure_text) and
    draw nothing on any canvas. Rejects a screen laid out and redrawn on
    each scroll; a scroll nearer the window's edge moves the window, which
    test_list.py bounds."""
    p = open_phone(phone, items=2)
    end = p.browser.evaluate(f"{SCROLLER}.scrollHeight - {SCROLLER}.clientHeight")
    assert end > 200
    for offset in (end, 0):
        p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {offset})")
        frames(p)
    p.browser.evaluate(RESET)
    for offset in (end // 2, end, 0):
        p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {offset})")
        frames(p)
    assert fling(p, 300) > 0
    fling(p, -300)
    seen = p.browser.evaluate(SEEN)
    assert seen["calls"] == {}, seen


def test_a_fling_draws_only_the_tiles_it_brings_near(phone):
    """On a page many viewports long, a fling lays nothing out, measures no
    text and draws each tile it brings near the viewport once, and none it
    found drawn. Rejects redrawing on every scroll frame and redrawing the
    tiles already drawn."""
    p = open_phone(phone, items=20, long=True, queue=12)
    before = set(p.browser.evaluate(LIVE_TILES))
    p.browser.evaluate(RESET)
    assert fling(p, 720) > HEIGHT
    seen = p.browser.evaluate(SEEN)
    assert not [
        name for name in seen["calls"] if name in LAYOUT or name.startswith("measure")
    ]
    assert "kit_dock" not in seen["calls"]
    drawn = seen["drawn"]
    assert drawn and all(where.startswith("tile ") for where in drawn), drawn
    assert len(drawn) == len(set(drawn))
    assert not {where.removeprefix("tile ") for where in drawn} & before


def test_the_drawing_moves_with_a_field_in_the_content(phone):
    """Through a programmatic scroll, read before any frame can run, and
    through each frame of a fling, the canvas that draws the content around
    the microphone's field keeps its offset from the field: the browser
    scrolls the two together. Rejects a canvas fixed to the viewport and
    redrawn a frame later at the new offset."""
    p = open_phone(phone, items=12)
    p.browser.wait_for(
        "!document.getElementById('mic-choice').hidden", what="the field"
    )
    p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {SCROLLER}.scrollHeight)")
    frames(p, 4)
    offsets = p.browser.evaluate(
        """(() => {
             const field = document.getElementById('mic-choice');
             const scroller = document.getElementById('scroller');
             const box = field.getBoundingClientRect();
             const under = [...document.querySelectorAll('#tiles canvas')].find((c) => {
               const r = c.getBoundingClientRect();
               return r.top <= box.top && r.bottom >= box.top && r.height > 0;
             });
             const offset = () => under.getBoundingClientRect().top - field.getBoundingClientRect().top;
             const end = scroller.scrollTop;
             const seen = [offset()];
             for (const up of [40, 90, 150]) { scroller.scrollTo(0, end - up); seen.push(offset()); }
             scroller.scrollTo(0, end);
             window.__offsets = [];
             const watch = () => { window.__offsets.push(offset()); requestAnimationFrame(watch); };
             requestAnimationFrame(watch);
             return seen;
           })()"""
    )
    assert len(set(offsets)) == 1, offsets
    fling(p, -240, step=20)
    during = p.browser.evaluate("window.__offsets")
    assert len(during) > 10 and len(set(during)) == 1, set(during)


def test_at_rest_nothing_draws_and_recording_draws_only_the_dock(phone):
    """At rest a second passes with no call into the module and no canvas
    drawing. While recording, the content is not laid out again and only
    the dock is drawn, at most once a display frame. Rejects a busy
    loop at rest and the whole screen redrawn while recording."""
    p = open_phone(phone, items=8)
    p.browser.evaluate(RESET)
    time.sleep(1)
    assert p.browser.evaluate(SEEN)["calls"] == {}

    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(0.5)
    p.browser.evaluate(RESET)
    count = p.browser.evaluate(
        """new Promise((done) => { let n = 0; const start = performance.now();
             const tick = () => { n++; if (performance.now() - start < 1000)
               requestAnimationFrame(tick); else done(n); };
             requestAnimationFrame(tick); })"""
    )
    seen = p.browser.evaluate(SEEN)
    p.press("Stop recording")
    assert not [name for name in seen["calls"] if name in LAYOUT]
    drawn = seen["drawn"]
    assert drawn and all(where.startswith("dock ") for where in drawn), set(drawn)
    assert len(drawn) <= (count + 1) * len(set(drawn))


def test_a_recording_frame_draws_only_the_part_of_the_dock_that_changed(phone):
    """While recording, after its first frame, a display frame draws on the
    dock again only what changed under the timer and the meter: the
    destinations' names are not drawn again. Rejects the whole dock
    redrawn every frame."""
    p = open_phone(phone, items=2, destinations=["arc", "karst", "garden"])
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    time.sleep(0.5)
    p.browser.evaluate(RESET)
    time.sleep(1)
    texts = p.browser.evaluate(
        """(() => {
             const dock = document.getElementById('dock').getBoundingClientRect().height;
             const tall = Math.round(dock * devicePixelRatio);
             return window.__probe.texts.filter((t) => t.height === tall).map((t) => t.text);
           })()"""
    )
    p.press("Stop recording")
    assert texts, "the timer is drawn as it changes"
    assert not {"arc", "karst", "garden"} & set(texts), texts


def test_a_destination_picked_hands_over_only_the_dock_strips_it_lies_in(phone):
    """With the note box grown to six lines, picking a destination hands the
    page only the strips of the dock's drawing the destinations' row lies
    in, none of them the note box's top. Rejects the whole dock handed over
    for a change to one row, which grows with the box."""
    p = open_phone(phone, items=2, destinations=["arc", "karst", "garden"])
    p.browser.evaluate(
        """(() => { const field = document.getElementById('text');
             field.value = 'one\\ntwo\\nthree\\nfour\\nfive\\nsix';
             field.dispatchEvent(new Event('input', {bubbles: true})); })()"""
    )
    p.browser.wait_for(
        "document.getElementById('text').getBoundingClientRect().height > 150",
        what="the box grown",
    )
    frames(p, 4)
    p.browser.evaluate(RESET)
    p.press("arc")
    p.browser.wait_for(f"{control('arc')}.getAttribute('aria-pressed') === 'true'")
    frames(p, 4)
    drawn, row, box = p.browser.evaluate(
        """(() => {
             const row = document.querySelector('#tree [aria-label=Labels]');
             const r = row.getBoundingClientRect();
             return [window.__probe.drawn, [r.top, r.bottom],
                     document.getElementById('text').getBoundingClientRect().top];
           })()"""
    )
    assert drawn and all(where.startswith("dock ") for where in drawn), drawn
    for where in set(drawn):
        canvas = p.browser.evaluate(
            f"""(() => {{ const c = [...document.querySelectorAll('canvas#dock, #dock canvas')]
                   .find((c) => c.style.bottom === {where.removeprefix("dock ")!r});
                 const r = c.getBoundingClientRect(); return [r.top, r.bottom]; }})()"""
        )
        assert canvas[0] < row[1] and canvas[1] > row[0], (where, canvas, row)
        assert canvas[0] > box, (where, canvas, box)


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


def test_a_frame_that_lays_the_content_out_lays_the_dock_out_once(phone):
    """Choosing Original in Settings lays the content out once, and the
    dock with it: the frame draws the dock as that layout left it, with no
    layout of the dock alone. Rejects laying the dock out twice in one
    frame."""
    p = open_phone(phone, items=4)
    p.browser.evaluate(RESET)
    p.press("Original")
    p.browser.wait_for("window.__probe.calls.kit_layout >= 1")
    frames(p, 3)
    calls = module_calls(p.browser.evaluate(SEEN)["calls"])
    assert calls.get("kit_layout") == 1, calls
    assert "kit_dock" not in calls, calls


def test_the_tiles_hold_a_bounded_number_of_pixels(phone):
    """Scrolled from top to bottom of a page many viewports long, at a
    device pixel ratio of 3.5, the tiles' backing stores never hold more
    than ceil((viewport height + 2 KEEP) / TILE) + 1 tiles' worth of pixels,
    the near tiles taking the far tiles' canvases. Rejects keeping every
    tile drawn."""
    p = open_phone(phone, items=20, long=True, queue=12)
    tile, keep = p.browser.evaluate("import('/host.js').then((h) => [h.TILE, h.KEEP])")
    viewport = p.browser.evaluate(f"{SCROLLER}.clientHeight")
    content = p.browser.evaluate(f"{SCROLLER}.scrollHeight")
    assert content > viewport + 4 * keep
    per_tile = round(WIDTH * DENSITY) * round(tile * DENSITY)
    bound = (math.ceil((viewport + 2 * keep) / tile) + 1) * per_tile
    held = []
    for top in range(0, content, 300):
        p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {top})")
        frames(p)
        held.append(
            p.browser.evaluate(
                "[...document.querySelectorAll('#tiles canvas')]"
                ".reduce((sum, c) => sum + c.width * c.height, 0)"
            )
        )
    assert max(held) <= bound, (max(held), bound)
    assert min(held) > 0
    assert len(p.browser.evaluate(LIVE_TILES)) < math.ceil(content / tile)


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


@pytest.mark.parametrize("start", [0, 260])
def test_the_caret_stays_in_view_above_the_keyboard(phone, start):
    """With a long note whose caret is at its end, focused with the list at
    its top or scrolled, the caret's line lies inside the note field and
    inside the viewport left above the keyboard, which the dock rides on.
    Rejects a field left under the keyboard, and one whose last lines
    scroll out of its box."""
    p = open_phone(phone)
    lines = 30
    p.browser.evaluate(
        f"""(() => {{
             const field = document.getElementById('text');
             field.value = Array.from({{length: {lines}}}, (_, i) => `line ${{i + 1}}`).join('\\n');
             field.dispatchEvent(new Event('input'));
           }})()"""
    )
    frames(p)
    p.browser.evaluate(f"{SCROLLER}.scrollTo(0, {start})")
    frames(p)
    p.browser.evaluate(
        """(() => {
             const field = document.getElementById('text');
             field.focus();
             field.setSelectionRange(field.value.length, field.value.length);
             field.scrollTop = field.scrollHeight;
           })()"""
    )
    emulate(p, KEYBOARD_HEIGHT)
    frames(p, 4)
    time.sleep(0.3)
    caret = p.browser.evaluate(
        f"""(() => {{
             const field = document.getElementById('text');
             const style = getComputedStyle(field);
             const box = field.getBoundingClientRect();
             const line = parseFloat(style.lineHeight);
             const top = box.top + parseFloat(style.borderTopWidth) + parseFloat(style.paddingTop)
               + ({lines} - 1) * line - field.scrollTop;
             return {{top, bottom: top + line, height: visualViewport.height,
                      field: [box.top, box.bottom]}};
           }})()"""
    )
    assert caret["top"] >= 0 and caret["bottom"] <= caret["height"], caret
    assert caret["field"][0] <= caret["top"] and caret["bottom"] <= caret["field"][1], (
        caret
    )


def painted_over(phone, element):
    """What is painted topmost at the middle of ELEMENT, an expression, taps
    aside: an element's id, or its tag and the start of its text."""
    browser = phone.browser
    x, y = browser.evaluate(
        f"(() => {{ const r = ({element}).getBoundingClientRect();"
        " return [r.left + r.width / 2, r.top + r.height / 2]; })()"
    )
    browser.call("DOM.getDocument")
    found = browser.call(
        "DOM.getNodeForLocation",
        {"x": round(x), "y": round(y), "ignorePointerEventsNone": True},
    )
    target = browser.call("DOM.resolveNode", {"backendNodeId": found["backendNodeId"]})
    said = browser.call(
        "Runtime.callFunctionOn",
        {
            "objectId": target["object"]["objectId"],
            "functionDeclaration": "function () { return this.id ||"
            " `${this.tagName} ${(this.textContent || '').slice(0, 20)}`; }",
            "returnByValue": True,
        },
    )
    return said["result"]["value"]


def test_the_mirror_lies_under_the_canvases_and_rises_with_focus(phone):
    """Hit-tested past what takes no taps, a recent row lies under the
    content's tiles, while the dock's mirror node, a layer fixed to the
    viewport of its own, lies over the dock's drawing, with the note field in
    it; a row with keyboard focus shows over the tiles, and a dock control
    over the dock, and so does its ring. Rejects content nodes over the
    tiles, which the compositor lifts into layers of their own, a note field
    hidden under the dock's drawing, and a focus ring hidden under it."""
    p = open_phone(phone, items=6)
    row = "document.querySelector('#tree ul[aria-label=Recent] > li button')"
    record = control("Start recording")
    assert painted_over(p, row).startswith("CANVAS"), painted_over(p, row)
    assert painted_over(p, record).startswith("BUTTON"), painted_over(p, record)
    assert painted_over(p, "document.getElementById('text')") == "text"
    for target in (row, record):
        p.browser.evaluate(f"{target}.focus()")
        if not p.browser.evaluate(f"{target}.matches(':focus-visible')"):
            for kind in ("keyDown", "keyUp"):
                p.browser.call(
                    "Input.dispatchKeyEvent",
                    {
                        "type": kind,
                        "key": "Shift",
                        "code": "ShiftLeft",
                        "windowsVirtualKeyCode": 16,
                    },
                )
        assert p.browser.evaluate(f"{target}.matches(':focus-visible')")
        frames(p)
        assert painted_over(p, target).startswith("BUTTON"), painted_over(p, target)


# The dock's controls whose middles a native field lies under: each as
# [its name, x, y, the element hit-tested there, whether it is that control].
UNDER_THE_DOCK = """(() => {
  const field = document.getElementById(FIELD).getBoundingClientRect();
  return [...document.querySelectorAll('#tree .node.dock button:not(.untouched)')].flatMap((b) => {
    const r = b.getBoundingClientRect();
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (r.width === 0 || x < field.left || x > field.right || y < field.top || y > field.bottom) return [];
    const hit = document.elementFromPoint(x, y);
    return [[b.textContent, x, y, hit.id || hit.tagName, hit === b]];
  });
})()"""


def test_a_dock_control_takes_its_tap_over_a_field_under_the_dock(phone):
    """With the microphone picker in the settings scrolled under the dock,
    each dock control it lies under is what a tap at the control's middle
    reaches, and a tap there on a destination picks it. Rejects fields
    stacked over the dock's controls, which take the taps meant for them."""
    field = "mic-choice"
    p = open_phone(phone, items=20, destinations=["arc", "karst", "writing"])
    p.browser.wait_for("!document.getElementById('mic-choice').hidden")
    frames(p, 3)
    # The field's middle brought to the destinations' row.
    top = p.browser.evaluate(
        f"""(() => {{
          const s = {SCROLLER}, f = document.getElementById({field!r}).getBoundingClientRect();
          const arc = {control("arc")}.getBoundingClientRect();
          s.scrollTop += f.top + f.height / 2 - (arc.top + arc.height / 2);
          return s.scrollTop;
        }})()"""
    )
    frames(p, 4)
    covered = p.browser.evaluate(UNDER_THE_DOCK.replace("FIELD", repr(field)))
    assert covered, (top, "no dock control lies over the field")
    assert all(itself for *_, itself in covered), covered
    [(_, x, y, _, _)] = [c for c in covered if c[0] == "arc"]
    for kind in ("touchStart", "touchEnd"):
        p.browser.call(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}],
            },
        )
    p.browser.wait_for(
        f"{control('arc')}.getAttribute('aria-pressed') === 'true'", what="arc picked"
    )


def test_a_moved_field_and_the_tiles_drawn_around_it_change_together(phone):
    """When a layout moves a native field, the field takes its new place in
    the task that hands over the bitmap of the tile under that place, so
    no frame shows the field over drawing that has not moved with it.
    Rejects a mirror that follows a layout before the worker has drawn it."""
    p = open_phone(phone, items=3)
    p.browser.wait_for(
        "!document.getElementById('mic-choice').hidden", what="the microphone field"
    )
    frames(p, 4)
    p.browser.evaluate(
        """(() => {
             const field = document.getElementById('mic-choice');
             const from = window.__probe.drawn.length;
             window.__moves = [];
             new MutationObserver(() => window.__moves.push(
               [parseFloat(field.style.top), window.__probe.drawn.slice(from)]
             )).observe(field, {attributes: true, attributeFilter: ['style']});
           })()"""
    )
    p.browser.evaluate(
        "document.querySelector('#tree ul[aria-label=Recent] > li button').click()"
    )
    p.browser.wait_for("window.__moves.length > 0", what="the field to move")
    frames(p, 4)
    tile = p.browser.evaluate("import('/host.js').then((h) => h.TILE)")
    for top, drawn in p.browser.evaluate("window.__moves"):
        assert f"tile {math.floor(top / tile) * tile}px" in drawn, (top, drawn)
