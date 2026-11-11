"""How the phone app opens, what it fetches, from where, and how the screen
module compiles; and what it does at rest, visible and hidden."""

import re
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
