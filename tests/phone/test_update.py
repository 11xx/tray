"""A deploy reaching the phone app: an open page finds the new build, its
service worker downloads it whole, and the page runs it after one reload at
a quiet moment, or at once by Update, never with files of two builds, never
cutting off a recording or losing a draft.

A build here is a copy of the app's files served under a version of its
own: each page module copy records its version as it runs, and the other
scripts and the style sheet differ by a comment, so what a page runs and
what its worker caches say which build they came from."""

import atexit
import functools
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path

import pytest
from conftest import SPEED, control
from test_icons import shell

from tray.service import default_static_dir, stamp

OLD = "2026.11.10a0.dev1+g" + "1" * 40
NEW = "2026.11.10a0.dev2+g" + "2" * 40
# How long a quickened page waits for a quiet moment to last (app.js's
# QUIET).
QUIET = 2.0 / SPEED
# Counts the page's loads in the tab, a reload included.
LOADS = "sessionStorage.setItem('loads', String(+(sessionStorage.getItem('loads') ?? 0) + 1));"
RUNS = "document.querySelector('meta[name=tray-version]')?.content"
READY = "document.body.dataset.ready === 'true'"
UPDATE_READY = "document.body.dataset.update === 'ready'"
CONTROLLED = "navigator.serviceWorker.controller !== null"
# Every shell file as the page gets it, from its worker: [path, the version
# it names, its bytes' SHA-256].
FETCHED = """Promise.all(%s.map(async (path) => {
  const response = await fetch(path);
  const digest = await crypto.subtle.digest('SHA-256', await response.arrayBuffer());
  const hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('');
  return [path, response.headers.get('Tray-Version'), hex];
}))"""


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


@functools.cache
def built(version):
    """A copy of the app as the build VERSION: its directory, made once for
    the tests that serve it. Each page module ends by recording VERSION in
    globalThis.__ran as it runs."""
    target = Path(tempfile.mkdtemp(prefix="tray-build-")) / version
    atexit.register(shutil.rmtree, target.parent, ignore_errors=True)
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
    return target


def deploy(p, version):
    """The service runs the build VERSION, as after a deploy."""
    p.server.static_dir = built(version)
    p.server.version = version


def expected(p, version):
    """Every shell file of the build VERSION as the service serves it:
    [path, VERSION, its bytes' SHA-256], as FETCHED answers them."""
    rows = []
    for name in sorted(shell()):
        data = (built(version) / name).read_bytes()
        data = stamp(f"/{name}", data, version, p.server.name)
        rows.append([f"/{name}", version, hashlib.sha256(data).hexdigest()])
    return rows


def runs_whole(p, version):
    """Asserts the page runs the build VERSION alone: its page, every page
    module it ran, and every shell file its worker answers."""
    assert p.browser.evaluate(CONTROLLED)
    assert p.browser.evaluate(RUNS) == version
    assert p.browser.evaluate("globalThis.__ran") == [version] * len(page_modules())
    paths = json.dumps([f"/{name}" for name in sorted(shell())])
    assert p.browser.evaluate(FETCHED % paths) == expected(p, version)


def loads(p):
    return int(p.browser.evaluate("sessionStorage.getItem('loads')"))


def caches(p):
    return p.browser.evaluate("caches.keys()")


def opened_on(p, version):
    """Opens the page, quickened, on the build VERSION, under its worker."""
    p.quicken()
    p.inject(LOADS)
    deploy(p, version)
    p.open()
    p.browser.wait_for(CONTROLLED, what="the worker in control")


def update_ready(p):
    """Moves the store, so the page's stream names the service's version,
    and waits for the page to hold that build ready."""
    p.note("written as the service is deployed")
    p.browser.wait_for(UPDATE_READY, timeout=30, what="the update ready")


def running(p, version, timeout=30):
    p.browser.wait_for(
        f"{RUNS} === {json.dumps(version)} && {READY}",
        timeout=timeout,
        what=f"the page on {version}",
    )


@pytest.mark.long
def test_the_update_waits_for_a_recording_the_undo_window_and_the_note_field(phone):
    """An update ready while a recording runs, through the recording's
    Undo window, and while the note field has the focus applies none of
    those times, nor offers Update while recording; it applies once the
    field lets the focus go, after one reload, into the new build whole:
    its page, every module it runs and every file its worker answers, the
    old build's cache gone. Rejects an update that cuts off a recording,
    takes Undo away, or reloads under a person typing, and a page running
    files of two builds."""
    p = phone(undo_seconds=4)
    opened_on(p, OLD)
    runs_whole(p, OLD)
    p.browser.evaluate("window.__same = true")
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    deploy(p, NEW)
    update_ready(p)
    time.sleep(QUIET + 0.5)
    assert p.browser.evaluate("window.__same") is True
    assert not p.browser.evaluate(f"!!{control('Update')}")
    p.press("Stop recording")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    p.browser.evaluate("document.getElementById('text').focus()")
    p.browser.wait_for(f"!{control('Undo')}", timeout=10, what="Undo to go")
    p.browser.wait_for(f"!!{control('Update')}", what="Update offered")
    time.sleep(QUIET + 0.5)
    assert p.browser.evaluate("window.__same") is True
    assert p.browser.evaluate(RUNS) == OLD
    p.browser.evaluate("document.getElementById('text').blur()")
    running(p, NEW, timeout=QUIET + 10)
    assert loads(p) == 2
    runs_whole(p, NEW)
    assert caches(p) == [f"tray-shell-{NEW}"]
    [item] = [item for item in p.items() if item.parts]
    assert item.parts[0].kind == "audio"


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
    time.sleep(0.3)
    p.browser.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    time.sleep(0.3)
    assert p.browser.evaluate(f"!!{control('Start recording')}")
    assert p.browser.evaluate(RUNS) == OLD
    assert p.browser.evaluate("window.__checks") == 0


# As the page asks the waiting worker to take over, a note is queued and
# the old worker told to send it through Background Sync, which it begins
# before the page's ask goes.
SYNCED_AS_APPLIED = """
(() => {
  const post = ServiceWorker.prototype.postMessage;
  ServiceWorker.prototype.postMessage = function (message, ...rest) {
    if (message !== "tray-apply" || sessionStorage.getItem("synced")) return post.call(this, message, ...rest);
    sessionStorage.setItem("synced", "true");
    (async () => {
      const [q, id] = await Promise.all([import("/queue.js"), import("/id.js")]);
      const created = new Date();
      await q.addText({id: id.mintId(created), text: "queued as the update applies", hint: null,
                       created: created.toISOString()});
      await (await navigator.serviceWorker.ready).sync.register("tray-upload");
      await new Promise((resolve) => setTimeout(resolve, 1000));
      post.call(this, message, ...rest);
    })();
  };
})();
"""
SYNCED_TEXT = "queued as the update applies"


def slow_notes(p, seconds=1.0):
    """Holds each note's PUT for SECONDS on its way, so an upload is under
    way as the update applies."""

    def before(method, path):
        if method == "PUT" and path.startswith("/items/"):
            time.sleep(seconds)

    p.proxy.before = before


def synced_once(p):
    """Asserts the note queued as the update applied reached the service,
    and its manifest was sent once."""
    deadline = time.monotonic() + 20
    while True:
        [item] = [
            item for item in p.items() if p.store.first_line(item) == SYNCED_TEXT
        ] or [None]
        if item is not None or time.monotonic() > deadline:
            break
        time.sleep(0.1)
    assert item is not None, "the note queued as the update applied never arrived"
    assert len(p.proxy.puts_to(item.id)) == 1


@pytest.mark.long
def test_an_upload_the_old_worker_runs_as_the_update_applies_delays_it_only(phone):
    """With the old worker's Background Sync sending a note queued as the
    update applies at a quiet moment, the page still reloads into the new
    build within seconds of it, and the note reaches the service, sent
    once. Rejects a page that holds the upload lock while the new worker
    takes over: the old worker's sync waits for the lock, the takeover for
    the sync, and the update fails after APPLYING and is forgotten."""
    p = phone()
    p.inject(SYNCED_AS_APPLIED)
    opened_on(p, OLD)
    slow_notes(p)
    deploy(p, NEW)
    update_ready(p)
    running(p, NEW, timeout=5)
    assert loads(p) == 2
    synced_once(p)
