"""How the phone app opens, what it fetches, from where, and how the screen
module compiles; and what it does at rest, visible and hidden."""

import re
import time
from pathlib import Path

ROOT = Path(__file__).parents[2]
PHONE = ROOT / "src" / "tray" / "phone"

# Counts each way the page instantiates the module; the fallback takes the
# bytes whole with WebAssembly.instantiate.
WAYS = r"""
window.__ways = {instantiate: 0, instantiateStreaming: 0};
for (const way of ["instantiate", "instantiateStreaming"]) {
  const original = WebAssembly[way];
  WebAssembly[way] = function (...args) {
    window.__ways[way] += 1;
    return original.apply(this, args);
  };
}
"""


def test_the_module_streams_from_the_cache_offline(phone):
    """With the service worker in control and the service unreachable, the
    page compiles the module as it streams from the cache, which keeps its
    application/wasm type, and never falls back to taking it whole. Rejects
    a cached response that lost its type, and compiling only after the
    whole module has arrived."""
    p = phone()
    p.inject(WAYS)
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    p.proxy.stop()
    p.browser.reload()
    assert p.browser.evaluate("window.__ways") == {
        "instantiate": 0,
        "instantiateStreaming": 1,
    }
    cached = p.browser.evaluate(
        "caches.keys().then((names) => caches.open(names[0]))"
        ".then((cache) => cache.match('/tray.wasm'))"
        ".then((response) => response.headers.get('content-type'))"
    )
    assert cached == "application/wasm"


def test_a_warm_open_draws_without_waiting_on_the_network(phone):
    """With the service worker in control and every answer from the service
    held for five seconds, a reload draws the screen within three: the
    shell comes from the cache. Rejects a shell fetched from the network
    first, which a slow or stalled link holds up."""
    p = phone()
    p.open()
    p.browser.wait_for("navigator.serviceWorker.controller !== null")
    p.proxy.shape = (5.0, 1e9)
    p.browser.evaluate("window.__left = true")
    p.browser.call("Page.reload", {})
    p.browser.wait_for(
        "window.__left !== true && !!document.querySelector('#tiles canvas')",
        timeout=3,
        what="a drawn tile",
    )
    p.proxy.shape = None
    p.browser.wait_for("document.body.dataset.ready === 'true'")


def test_every_module_is_preloaded():
    """index.html preloads the screen module and every script module the
    page imports, so they download together instead of each after the one
    that imports it; the workers' own modules load in their workers. Rejects
    a module added to the page that loads late."""
    page = (PHONE / "index.html").read_text()
    preloaded = set(re.findall(r'<link rel="modulepreload" href="/([^"]+)">', page))
    modules = {path.name for path in PHONE.glob("*.js")} - {
        "sw.js",
        "paint.js",
        "encode.js",
    }
    assert preloaded == modules
    assert '<link rel="preload" href="/tray.wasm" as="fetch"' in page


# Counts what wakes the page: timer and animation-frame callbacks, fetches,
# and event streams opened and closed. Visibility is the test's to set.
WAKES = r"""
(() => {
const wakes = window.__wakes = {timers: 0, frames: 0, fetches: [], opened: 0, closed: 0};
window.__visibility = "visible";
Object.defineProperty(Document.prototype, "visibilityState",
                      {get: () => window.__visibility, configurable: true});
Object.defineProperty(Document.prototype, "hidden",
                      {get: () => window.__visibility === "hidden", configurable: true});
const wrap = (name, key) => {
  const original = window[name];
  window[name] = function (callback, ...rest) {
    const counted = typeof callback === "function"
      ? function (...args) { wakes[key] += 1; return callback.apply(this, args); } : callback;
    return original.call(this, counted, ...rest);
  };
};
wrap("setTimeout", "timers");
wrap("setInterval", "timers");
wrap("requestAnimationFrame", "frames");
const fetch = window.fetch;
window.fetch = function (input, ...rest) {
  wakes.fetches.push(new URL(input instanceof Request ? input.url : input, location.href).pathname);
  return fetch.call(this, input, ...rest);
};
const Source = window.EventSource;
window.EventSource = class extends Source {
  constructor(...args) { super(...args); wakes.opened += 1; window.__stream = this; }
  close() { wakes.closed += 1; super.close(); }
};
})();
"""
RESET = "Object.assign(window.__wakes, {timers: 0, frames: 0, fetches: [], opened: 0, closed: 0})"


def show(phone, state):
    phone.browser.evaluate(
        f"window.__visibility = '{state}';"
        "document.dispatchEvent(new Event('visibilitychange'))"
    )


def test_a_visible_page_at_rest_runs_nothing(phone):
    """Ready and visible, through ten minutes of virtual time, the page
    runs no timer and no animation frame, fetches nothing and keeps its one
    event stream open. Rejects polling and a busy frame loop."""
    p = phone()
    p.inject(WAKES)
    p.open()
    p.browser.wait_for(
        "window.__stream?.readyState === EventSource.OPEN", what="the stream"
    )
    time.sleep(0.5)
    p.browser.evaluate(RESET)
    start = p.browser.evaluate("performance.now()")
    p.browser.call(
        "Emulation.setVirtualTimePolicy", {"policy": "advance", "budget": 600_000}
    )
    p.browser.wait_for(
        f"performance.now() > {start} + 599000", timeout=60, what="ten minutes"
    )
    wakes = p.browser.evaluate("window.__wakes")
    assert wakes == {"timers": 0, "frames": 0, "fetches": [], "opened": 0, "closed": 0}
    assert p.browser.evaluate("window.__stream.readyState") == 1


def test_a_hidden_page_closes_its_stream_and_catches_up_when_shown(phone):
    """Hiding the page closes the event stream and leaves nothing to wake
    it; showing it again opens a stream and fetches the recent list.
    Rejects a stream whose heartbeat keeps a hidden page's radio awake and
    a page shown stale."""
    p = phone()
    p.inject(WAKES)
    p.open()
    p.browser.wait_for(
        "window.__stream?.readyState === EventSource.OPEN", what="the stream"
    )
    time.sleep(0.5)
    p.browser.evaluate(RESET)
    show(p, "hidden")
    assert p.browser.evaluate("window.__stream.readyState") == 2
    time.sleep(1)
    wakes = p.browser.evaluate("window.__wakes")
    assert wakes == {"timers": 0, "frames": 0, "fetches": [], "opened": 0, "closed": 1}
    p.note("written while hidden")
    show(p, "visible")
    p.browser.wait_for(
        "window.__wakes.fetches.includes('/items')", what="a fetch of recent"
    )
    assert p.browser.evaluate("window.__wakes.opened") == 1
    p.browser.wait_for(
        "[...document.querySelectorAll('#tree button')]"
        ".some((e) => e.textContent === 'written while hidden')",
        what="the item written while hidden",
    )


def test_a_drag_past_the_top_does_not_reload(phone):
    """A touch drag down past the top of the content, and one from the dock,
    leave the page as it was, and the document takes no overscroll action:
    the root's overscroll behaviour is none, so Chrome's pull to refresh,
    which reloads the app, cannot start. Rejects a drag that chains to the
    document. Headless Chromium has no pull to refresh, so the drags alone
    pass either way; the root's style is what stops it on a phone."""
    p = phone()
    p.browser.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": 412, "height": 915, "deviceScaleFactor": 3.5, "mobile": True},
    )
    p.browser.call(
        "Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}
    )
    p.open()
    p.browser.evaluate("window.__marker = 'kept'")
    touch = "Input.dispatchTouchEvent"
    for start in (200, 860):
        p.browser.call(
            touch, {"type": "touchStart", "touchPoints": [{"x": 206, "y": start}]}
        )
        for step in range(1, 13):
            point = {"x": 206, "y": min(start + 40 * step, 910)}
            p.browser.call(touch, {"type": "touchMove", "touchPoints": [point]})
            time.sleep(1 / 60)
        p.browser.call(touch, {"type": "touchEnd", "touchPoints": []})
        time.sleep(0.5)
        assert p.browser.evaluate("window.__marker") == "kept"
    assert (
        p.browser.evaluate(
            "getComputedStyle(document.documentElement).overscrollBehaviorY"
        )
        == "none"
    )
    assert (
        p.browser.evaluate(
            "getComputedStyle(document.getElementById('scroller')).overscrollBehaviorY"
        )
        == "contain"
    )
