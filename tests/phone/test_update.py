"""A deploy reaching the phone app: an open page finds the new build, its
service worker downloads it whole, and the page runs it after one reload at
a quiet moment, or at once by Update, never with files of two builds, never
cutting off a recording or losing a draft.

A build here is a copy of the app's files served under a version of its
own: each page module copy records its version as it runs, and the other
scripts and the style sheet differ by a comment, so what a page runs and
what its worker caches say which build they came from."""

import shutil
import time

from conftest import control

from tray.service import default_static_dir

OLD = "2026.11.10a0.dev1+g" + "1" * 40
# Counts the page's loads in the tab, a reload included.
LOADS = "sessionStorage.setItem('loads', String(+(sessionStorage.getItem('loads') ?? 0) + 1));"
RUNS = "document.querySelector('meta[name=tray-version]')?.content"
CONTROLLED = "navigator.serviceWorker.controller !== null"


# Counts the page's asks for a new worker.
CHECKS = """
(() => {
  window.__checks = 0;
  const update = ServiceWorkerRegistration.prototype.update;
  ServiceWorkerRegistration.prototype.update = function () {
    window.__checks += 1;
    return update.call(this);
  };
})();
"""


def page_modules():
    """The modules index.html loads into the page."""
    page = (default_static_dir() / "index.html").read_text()
    return [
        line.split('href="/')[1].split('"')[0]
        for line in page.splitlines()
        if 'rel="modulepreload"' in line
    ]


def build(p, version, worker=None):
    """A copy of the app as the build VERSION, with WORKER's text in place
    of sw.js when given: its directory. Each page module ends by recording
    VERSION in globalThis.__ran as it runs."""
    target = built(p, version)
    shutil.copytree(default_static_dir(), target)
    modules = page_modules()
    for path in target.iterdir():
        if path.name in modules:
            mark = f'globalThis.__ran = [...(globalThis.__ran ?? []), "{version}"];'
            path.write_text(path.read_text() + f"\n{mark}\n")
        elif path.suffix == ".js" and path.name != "sw.js":
            path.write_text(path.read_text() + f"\n// {version}\n")
        elif path.suffix == ".css":
            path.write_text(path.read_text() + f"\n/* {version} */\n")
    if worker is not None:
        (target / "sw.js").write_text(worker)
    return target


def built(p, version):
    """The directory of the build VERSION."""
    return p.store.root.parent / "builds" / version


def serve(p, version, directory):
    """The service runs the build VERSION from DIRECTORY, as after a
    deploy."""
    p.server.static_dir = directory
    p.server.version = version


def deploy(p, version, worker=None):
    serve(p, version, build(p, version, worker))


def loads(p):
    return int(p.browser.evaluate("sessionStorage.getItem('loads')"))


def caches(p):
    return p.browser.evaluate("caches.keys()")


def opened_on(p, version, worker=None):
    """Opens the page on the build VERSION, under its worker."""
    p.inject(LOADS)
    deploy(p, version, worker)
    p.open()
    p.browser.wait_for(CONTROLLED, what="the worker in control")


def test_offline_the_app_runs_from_its_cache_and_asks_for_no_update(phone):
    """With the phone offline and the service unreachable, the app opens
    from its worker's cache and runs, and neither opening nor coming back
    to the front asks the browser for a new worker. Rejects an app that
    tries the network for an update it cannot reach."""
    p = phone()
    p.inject(CHECKS)
    opened_on(p, OLD)
    p.proxy.stop()
    p.browser.call("Network.enable")
    p.browser.call(
        "Network.emulateNetworkConditions",
        {
            "offline": True,
            "latency": 0,
            "downloadThroughput": -1,
            "uploadThroughput": -1,
        },
    )
    p.browser.reload()
    assert p.browser.evaluate("navigator.onLine") is False
    p.browser.wait_for("navigator.serviceWorker.ready.then(() => true)")
    time.sleep(1)
    p.browser.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    time.sleep(1)
    assert p.browser.evaluate(f"!!{control('Start recording')}")
    assert p.browser.evaluate(RUNS) == OLD
    assert p.browser.evaluate("window.__checks") == 0
