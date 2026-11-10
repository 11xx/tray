"""A deploy reaching the phone app: an open page finds the new build, its
service worker downloads it whole, and the page runs it after one reload at
a quiet moment, or at once by Update, never with files of two builds, never
cutting off a recording or losing a draft.

A build here is a copy of the app's files served under a version of its
own: each page module copy records its version as it runs, and the other
scripts and the style sheet differ by a comment, so what a page runs and
what its worker caches say which build they came from."""

import hashlib
import json
import shutil
import threading
import time
from pathlib import Path

from conftest import control
from test_composer import PRESSED, photos, removes, type_note
from test_icons import shell

from tray.service import STAMPED, VERSION_MARK, default_static_dir

OLD = "2026.11.10a0.dev1+g" + "1" * 40
NEW = "2026.11.10a0.dev2+g" + "2" * 40
LATER = "2026.11.10a0.dev3+g" + "3" * 40
LEGACY = Path(__file__).parents[1] / "fixtures" / "sw-tray-shell-6.js"
# How long the page waits for a quiet moment to last (app.js's QUIET).
QUIET = 2.0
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


def expected(p, version):
    """Every shell file of the build VERSION as the service serves it:
    [path, VERSION, its bytes' SHA-256], as FETCHED answers them."""
    rows = []
    for name in sorted(shell()):
        data = (built(p, version) / name).read_bytes()
        if f"/{name}" in STAMPED:
            data = data.replace(VERSION_MARK, version.encode())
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


def opened_on(p, version, worker=None):
    """Opens the page on the build VERSION, under its worker."""
    p.inject(LOADS)
    deploy(p, version, worker)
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


def test_an_open_app_finds_a_new_build_and_runs_it_whole_after_one_reload(phone):
    """An open page whose stream names a build other than its own asks the
    browser for a new worker, which downloads that build, and at a quiet
    moment the page reloads once into it: its page, every module it runs
    and every shell file its worker answers are the new build's, and the
    old build's cache is gone. Rejects an update left to the browser's own
    schedule or the next open, and files refreshed one at a time into the
    old build's cache."""
    p = phone()
    p.inject(CHECKS)
    opened_on(p, OLD)
    runs_whole(p, OLD)
    assert caches(p) == [f"tray-shell-{OLD}"]
    time.sleep(1)
    asked = p.browser.evaluate("window.__checks")
    deploy(p, NEW)
    p.note("written as the service is deployed")
    p.browser.wait_for(
        f"window.__checks > {asked}", what="the page asking for the new build"
    )
    running(p, NEW)
    assert loads(p) == 2
    runs_whole(p, NEW)
    assert caches(p) == [f"tray-shell-{NEW}"]


def test_a_deploy_racing_the_download_never_mixes_two_builds(phone):
    """A deploy that lands while the worker downloads the build before it
    fails that worker's install: the page goes on running its own build
    whole, with no reload, and once the stream names the build that landed,
    the page runs that one whole. Rejects a worker that caches whatever the
    service answers, which hands the page one build's page beside another's
    modules."""
    p = phone()
    opened_on(p, OLD)
    later = build(p, LATER)
    deploy(p, NEW)
    shells = {f"/{name}" for name in shell()}
    asked = []
    raced = threading.Event()

    def before(method, path):
        if path == "/sw.js":
            asked.append(path)
        elif asked and path in shells:
            asked.append(path)
            if len(asked) == 4 and not raced.is_set():
                serve(p, LATER, later)
                raced.set()

    p.proxy.before = before
    p.note("written as the service is deployed")
    assert raced.wait(30), "the worker never downloaded the new build"
    p.browser.wait_for(
        "navigator.serviceWorker.getRegistration()"
        ".then((r) => r.installing === null && r.waiting === null)",
        what="the raced install over",
    )
    time.sleep(QUIET + 1)
    assert loads(p) == 1
    runs_whole(p, OLD)
    p.proxy.before = None
    p.note("written once the deploy has landed")
    running(p, LATER)
    assert loads(p) == 2
    runs_whole(p, LATER)
    assert caches(p) == [f"tray-shell-{LATER}"]


def test_the_update_waits_for_a_recording_the_undo_window_and_the_note_field(phone):
    """An update ready while a recording runs, through the recording's
    Undo window, and while the note field has the focus applies none of
    those times, nor offers Update while recording; it applies once the
    field lets the focus go. Rejects an update that cuts off a recording,
    takes Undo away, or reloads under a person typing."""
    p = phone(undo_seconds=4)
    opened_on(p, OLD)
    p.browser.evaluate("window.__same = true")
    p.press("Start recording")
    p.browser.wait_for("document.body.dataset.recording === 'true'")
    deploy(p, NEW)
    update_ready(p)
    time.sleep(QUIET + 1)
    assert p.browser.evaluate("window.__same") is True
    assert not p.browser.evaluate(f"!!{control('Update')}")
    p.press("Stop recording")
    p.browser.wait_for(f"!!{control('Undo')}", what="the receipt")
    p.browser.evaluate("document.getElementById('text').focus()")
    p.browser.wait_for(f"!{control('Undo')}", timeout=10, what="Undo to go")
    p.browser.wait_for(f"!!{control('Update')}", what="Update offered")
    time.sleep(QUIET + 1)
    assert p.browser.evaluate("window.__same") is True
    assert p.browser.evaluate(RUNS) == OLD
    p.browser.evaluate("document.getElementById('text').blur()")
    running(p, NEW, timeout=QUIET + 10)
    assert loads(p) == 2
    [item] = [item for item in p.items() if item.parts]
    assert item.parts[0].kind == "audio"


def test_update_applies_at_once_and_keeps_text_typed_a_moment_before(phone):
    """Update, offered while the note field has the focus, applies the
    update at once, though the moment is not quiet, and the text typed just
    before it, not yet stored on its own, is in the note field after the
    reload. Rejects an Update that waits for a quiet moment, and a reload
    that drops what the last keystrokes typed."""
    p = phone()
    opened_on(p, OLD)
    deploy(p, NEW)
    p.browser.evaluate("document.getElementById('text').focus()")
    update_ready(p)
    p.browser.wait_for(f"!!{control('Update')}", what="Update offered")
    type_note(p, "typed the moment before Update")
    p.press("Update")
    running(p, NEW, timeout=QUIET)
    assert p.browser.evaluate("document.getElementById('text').value") == (
        "typed the moment before Update"
    )


def test_a_draft_and_the_visit_are_there_after_the_update(phone, tmp_path):
    """A note being written, its text and a photo, with Link turned on by
    itself and a hint label picked, is all there after the update applies at
    a quiet moment: the text, the photo, Link still on and the label still
    picked. Rejects an update that discards the draft, and one that ends
    the visit, which sends the next recording on its own and for no label."""
    p = phone()
    opened_on(p, OLD)
    p.press("arc")
    type_note(p, "kept through the update")
    p.choose("#photo-input", photos(p, tmp_path, 1))
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo")
    assert p.browser.evaluate(PRESSED) == "true"
    deploy(p, NEW)
    update_ready(p)
    running(p, NEW)
    p.browser.wait_for(f"{removes(p, 'photo')} === 1", what="the photo again")
    assert p.browser.evaluate("document.getElementById('text').value") == (
        "kept through the update"
    )
    assert p.browser.evaluate(PRESSED) == "true"
    assert p.browser.evaluate(f"{control('arc')}.getAttribute('aria-pressed')") == (
        "true"
    )
    assert loads(p) == 2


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


def test_the_tray_shell_6_worker_hands_over_and_its_cache_goes(phone):
    """A phone under the worker that keeps the shell in tray-shell-6 finds
    the new worker as the app opens after a deploy, and once the app has
    closed and opens again it runs the new build whole from that build's
    cache, the old cache gone. Rejects a worker that never takes over from
    it, and one that leaves its cache behind."""
    p = phone()
    opened_on(p, OLD, worker=LEGACY.read_text())
    assert caches(p) == ["tray-shell-6"]
    deploy(p, NEW)
    p.browser.reload()
    p.browser.wait_for(
        "navigator.serviceWorker.getRegistration().then((r) => r.waiting !== null)",
        timeout=30,
        what="the new worker waiting",
    )
    p.browser.call("Page.navigate", {"url": "about:blank"})
    time.sleep(1)
    p.open()
    running(p, NEW)
    runs_whole(p, NEW)
    assert caches(p) == [f"tray-shell-{NEW}"]
