"""The phone app under a headless Chromium-family browser.

The service is the real Server on an ephemeral port with a temporary store.
The page reaches it through a forwarding proxy that adds the
Tailscale-User-Login header, as tailscale serve does, so the service gains no
trust path of its own for the tests. The page is loaded from
http://localhost:<proxy port>/, a secure context, with a fake microphone
playing a generated tone.
"""

import hashlib
import http.client
import itertools
import json
import math
import os
import queue
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import screen_build

from tray.config import defaults
from tray.service import Server
from tray.store import NOTE_SCHEMA, Store

LOGIN = "user@example.com"
HERE = Path(__file__).parent
BROWSERS = (
    "helium-browser",
    "helium",
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
    "chrome",
)
HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "host"}
# Helium bundles uBlock Origin, which holds back a new tab's requests while it
# loads its filter lists and then reloads the tab, losing the page's state. A
# profile starts with it disabled, as a person turning it off leaves it.
BLOCKER = "blockjmkbacgjkknlgpkjjiijinjdanf"
DISABLED_BY_USER = 1


def pytest_collection_modifyitems(items):
    """The tests marked long start first, each on a worker of its own:
    parallel workers take the first tests a few at a time, so seven others
    follow each long one."""
    long = [item for item in items if item.get_closest_marker("long")]
    rest = iter([item for item in items if not item.get_closest_marker("long")])
    items[:] = [
        *(item for first in long for item in (first, *itertools.islice(rest, 7))),
        *rest,
    ]


def find_browser():
    named = os.environ.get("CHROMIUM")
    if named:
        return shutil.which(named)
    return next(filter(None, map(shutil.which, BROWSERS)), None)


@pytest.fixture(scope="session", autouse=True)
def _built_screen_module(screen_module):
    """Every phone test runs the module phone/build.sh makes."""


@pytest.fixture(scope="session")
def tools():
    browser, node = find_browser(), shutil.which("node")
    if browser is None:
        pytest.skip(f"no Chromium-family browser found ($CHROMIUM or {BROWSERS})")
    if node is None:
        pytest.skip("node is not installed")
    return browser, node


@pytest.fixture(scope="session")
def node():
    """The node binary, for the module's tests under node (kit.mjs)."""
    found = shutil.which("node")
    if found is None:
        pytest.skip("node is not installed")
    return found


@pytest.fixture(scope="session")
def tone(tmp_path_factory):
    """Ten seconds of a 440 Hz tone, 48 kHz mono, for the fake microphone."""
    path = tmp_path_factory.mktemp("audio") / "tone.wav"
    rate = 48000
    samples = (
        round(9000 * math.sin(2 * math.pi * 440 * n / rate)) for n in range(rate * 10)
    )
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    return path


class Proxy:
    """Forwards to the service, adding the login header and closing every
    connection, so a stopped proxy leaves no live connection behind. An
    event stream is passed on as it arrives, until either side closes. It
    records each PUT it forwards. With fail_puts it answers PUTs 503 itself,
    as it does PUTs to any path in fail_paths, recording the paths it
    refused; with drop_puts it closes each PUT's connection unanswered, as a
    connection lost on the way does; with tamper it rewrites the digest of each note's receipt. With shape, a
    (seconds, bytes a second) pair, each answer waits a round trip and then
    its turn on one link of that throughput, as a slow network would hold
    it, the service worker's fetches included. With before, each request
    calls it with its method and path before it goes on. It records each
    request it forwards in asked: its method, path, the build its
    Tray-Client names or None, its Referer, which is /sw.js for the service
    worker's own, and the status answered."""

    def __init__(self, upstream):
        self.upstream = upstream
        self.port = 0
        self.server = None
        self.puts = []
        self.fail_puts = False
        self.fail_paths = set()
        self.refused = []
        self.drop_puts = False
        self.tamper = False
        self.shape = None
        self.before = None
        self.asked = []
        self.link = threading.Lock()
        self.link_free = 0.0

    def hold(self, size):
        """Waits as the shaped link would before SIZE bytes arrive."""
        if self.shape is None:
            return
        latency, rate = self.shape
        with self.link:
            start = max(time.monotonic() + latency, self.link_free)
            self.link_free = start + size / rate
            until = self.link_free
        time.sleep(max(0.0, until - time.monotonic()))

    def start(self):
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.forward()

            def do_PUT(self):
                self.forward()

            def do_HEAD(self):
                self.forward()

            def do_POST(self):
                self.forward()

            def forward(self):
                if proxy.before is not None:
                    proxy.before(self.command, self.path)
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else None
                if self.command == "PUT" and proxy.drop_puts:
                    self.close_connection = True
                    return
                failing = proxy.fail_puts or self.path in proxy.fail_paths
                if self.command == "PUT" and failing:
                    proxy.refused.append(self.path)
                    self.answer(503, {}, b'{"error": "unavailable"}')
                    return
                headers = {
                    key: value
                    for key, value in self.headers.items()
                    if key.lower() not in HOP_HEADERS
                    and key.lower() != "tailscale-user-login"
                }
                headers["Tailscale-User-Login"] = LOGIN
                upstream = http.client.HTTPConnection("127.0.0.1", proxy.upstream)
                upstream.request(self.command, self.path, body, headers)
                response = upstream.getresponse()
                proxy.asked.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "client": self.headers.get("Tray-Client"),
                        "referer": self.headers.get("Referer"),
                        "status": response.status,
                    }
                )
                if response.getheader("Content-Type") == "text/event-stream":
                    proxy.hold(0)
                    self.stream(response, upstream)
                    return
                data = response.read()
                proxy.hold(len(data))
                upstream.close()
                if self.command == "PUT":
                    proxy.puts.append(
                        {
                            "path": self.path,
                            "status": response.status,
                            "headers": dict(self.headers.items()),
                            "sha256": hashlib.sha256(body or b"").hexdigest(),
                        }
                    )
                    note = self.path.startswith("/items/")
                    if proxy.tamper and note and response.status in (200, 201):
                        receipt = json.loads(data)
                        receipt["digest"] = "sha256:" + "0" * 64
                        data = json.dumps(receipt).encode()
                kept = {
                    key: value
                    for key, value in response.getheaders()
                    if key.lower() not in HOP_HEADERS | {"content-length"}
                }
                if self.command == "HEAD":
                    kept["Content-Length"] = response.getheader("Content-Length", "0")
                self.answer(response.status, kept, data)

            def stream(self, response, upstream):
                self.close_connection = True
                try:
                    self.send_response(response.status)
                    for key, value in response.getheaders():
                        if key.lower() not in HOP_HEADERS:
                            self.send_header(key, value)
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while chunk := response.read1(4096):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    upstream.close()

            def answer(self, status, headers, data):
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                if "Content-Length" not in headers:
                    self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.server = None

    def puts_to(self, id):
        return [put for put in self.puts if put["path"] == f"/items/{id}"]

    def blob_puts(self):
        """The PUTs of blobs, in order, as (hex, status)."""
        return [
            (put["path"].removeprefix("/blobs/"), put["status"])
            for put in self.puts
            if put["path"].startswith("/blobs/")
        ]


class Browser:
    """The node DevTools bridge (browser.mjs) and the tab it drives."""

    def __init__(self, node, browser, profile, flags, log):
        # The browser's temporary files, its singleton socket among them, in
        # a short folder of their own: a socket's path holds at most 107
        # bytes, which a test's tmp_path can leave too little of.
        self.scratch = tempfile.mkdtemp(prefix="tray-browser-")
        env = {**os.environ, "TMPDIR": self.scratch}
        (profile / "Default").mkdir(parents=True)
        preferences = {
            "extensions": {
                "settings": {BLOCKER: {"disable_reasons": [DISABLED_BY_USER]}}
            }
        }
        (profile / "Default" / "Preferences").write_text(json.dumps(preferences))
        self.log = open(log, "w")  # noqa: SIM115
        self.process = subprocess.Popen(
            [node, str(HERE / "browser.mjs"), browser, str(profile), *flags],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            env=env,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()
        self.next_id = 0
        first = self.lines.get(timeout=30)
        if first is None or not json.loads(first).get("ready"):
            raise RuntimeError(f"the browser did not start; see {log}")

    def read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def call(self, method, params=None, timeout=30):
        self.next_id += 1
        message = {"id": self.next_id, "method": method, "params": params or {}}
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        line = self.lines.get(timeout=timeout)
        if line is None:
            raise RuntimeError("the browser bridge exited")
        answer = json.loads(line)
        assert answer["id"] == self.next_id
        if "error" in answer:
            raise RuntimeError(answer["error"])
        return answer["result"]

    def evaluate(self, expression, timeout=30):
        """The value of a JavaScript expression in the page, awaited, run as
        if from a user gesture."""
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": True,
                "returnByValue": True,
                "userGesture": True,
            },
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            details = result["exceptionDetails"]
            raise RuntimeError(
                details.get("exception", {}).get("description") or details["text"]
            )
        return result["result"].get("value")

    def wait_for(self, expression, timeout=20, what=None):
        """Waits until EXPRESSION is truthy and returns its value."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                value = self.evaluate(expression)
            except RuntimeError:
                value = None
            if value:
                return value
            if time.monotonic() > deadline:
                raised = self.call("raised")
                raise AssertionError(
                    f"timed out on {what or expression}; page: {raised}"
                )
            time.sleep(0.05)

    def load(self, navigate):
        self.evaluate("window.__left = true")
        navigate()
        self.wait_for(
            "window.__left !== true && document.body?.dataset.ready === 'true'",
            what="the page to be ready",
        )

    def open(self, url):
        self.load(lambda: self.call("Page.navigate", {"url": url}))

    def reload(self):
        self.load(lambda: self.call("Page.reload", {}))

    def close(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.log.close()
        shutil.rmtree(self.scratch, ignore_errors=True)


SPEED = 10
QUICK = """(() => {
  const sooner = (wait) => (wait >= 1000 && wait < 10000 ? wait / SPEED : wait);
  const set = window.setTimeout;
  window.setTimeout = (run, wait = 0, ...rest) => set(run, sooner(wait), ...rest);
  const start = MediaRecorder.prototype.start;
  MediaRecorder.prototype.start = function (slice) {
    return slice === undefined ? start.call(this) : start.call(this, sooner(slice));
  };
})()""".replace("SPEED", str(SPEED))


def control(name):
    """An expression for the accessibility mirror's control named NAME, or
    undefined while there is none."""
    return (
        "[...document.querySelectorAll('#tree button')]"
        f".find((e) => e.textContent === {json.dumps(name)})"
    )


def listed():
    """An expression for how many rows the recent list holds, built or not:
    its items' aria-setsize, or 0 while it has none."""
    return (
        "+(document.querySelector('#tree ul[aria-label=Recent] > li')"
        "?.getAttribute('aria-setsize') ?? 0)"
    )


def mirrored_text():
    """An expression for the mirror's static texts and list items."""
    return "[...document.querySelectorAll('#tree p, #tree li')].map((e) => e.firstChild?.data)"


class Phone:
    """The service, the proxy in front of it and a browser on the page,
    started with FLAGS besides its own. The page is served from src/tray in
    place, so the screen module is built first when it is missing or stale."""

    def __init__(self, tmp_path, tools, tone, config, flags=()):
        browser, node = tools
        screen_build.built()
        self.store = Store(tmp_path / "data")
        self.server = Server(
            ("127.0.0.1", 0),
            self.store,
            [LOGIN],
            log=lambda line: None,
            config=config,
        )
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.proxy = Proxy(self.server.server_address[1])
        self.proxy.start()
        self.origin = f"http://localhost:{self.proxy.port}"
        flags = [
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            f"--use-file-for-fake-audio-capture={tone}",
            "--autoplay-policy=no-user-gesture-required",
            *flags,
        ]
        self.browser = Browser(
            node, browser, tmp_path / "profile", flags, tmp_path / "browser.log"
        )

    def inject(self, source):
        """Runs SOURCE in every document the tab loads, before the page's own
        scripts."""
        self.browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": source})

    def quicken(self):
        """Makes each document the tab loads wait a tenth as long (SPEED)
        wherever the page waits from one second up to ten, and has its
        recorder hand over a chunk as much sooner. What a test of those
        waits checks is their order, which a shorter wait keeps. A wait of
        ten seconds or more, which the page uses to give up, stays whole."""
        self.inject(QUICK)

    def open(self, path="/"):
        self.browser.open(self.origin + path)

    def items(self):
        return self.store.scan()

    def note(self, text, source="phone"):
        """Stores a text note, as a client would."""
        manifest = {"schema": NOTE_SCHEMA, "source": source, "text": text, "parts": []}
        return self.store.create(manifest)

    def wait_items(self, count, timeout=20):
        deadline = time.monotonic() + timeout
        while len(self.items()) < count:
            assert time.monotonic() < deadline, f"expected {count} items"
            time.sleep(0.05)
        return self.items()

    def queue(self):
        """The upload queue's entries, without their bodies."""
        return self.browser.evaluate(
            """import("/queue.js").then((q) => q.list()).then((entries) => entries.map(
                 (e) => ({id: e.id, kind: e.kind, state: e.state, error: e.error,
                          sha256: e.sha256, hint: e.hint, duration: e.duration})))"""
        )

    def choose(self, selector, paths):
        """Sets the files of the file input SELECTOR to PATHS, as a person
        choosing them in the platform's picker does."""
        root = self.browser.call("DOM.getDocument", {})["root"]["nodeId"]
        found = self.browser.call(
            "DOM.querySelector", {"nodeId": root, "selector": selector}
        )
        self.browser.call(
            "DOM.setFileInputFiles",
            {"nodeId": found["nodeId"], "files": [str(path) for path in paths]},
        )

    def click(self, selector):
        self.browser.evaluate(f"document.querySelector({json.dumps(selector)}).click()")

    def press(self, name):
        """Activates the control named NAME through the accessibility
        mirror, as a tap or a screen reader does."""
        self.browser.wait_for(f"!!{control(name)}", what=f"the control {name!r}")
        self.browser.evaluate(f"{control(name)}.click()")

    def record(self, seconds):
        """Records for SECONDS with the record control."""
        self.press("Start recording")
        self.browser.wait_for("document.body.dataset.recording === 'true'")
        time.sleep(seconds)
        self.press("Stop recording")
        self.browser.wait_for("document.body.dataset.recording === 'false'")

    def close(self):
        self.browser.close()
        if self.proxy.server:
            self.proxy.stop()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def phone(tmp_path, tools, tone):
    """Make a Phone, with configuration values given as keyword arguments."""
    made = []

    def make(**config):
        made.append(Phone(tmp_path, tools, tone, {**defaults(), **config}))
        return made[-1]

    yield make
    for instance in made:
        instance.close()
