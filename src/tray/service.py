"""The intake service: HTTP on loopback, published to the tailnet by
`tailscale serve`, which adds the caller's Tailscale-User-Login header.

Every route but GET /readyz needs a login from allowed_logins. A request made
straight to loopback carries no login and is refused like any other.

The phone app discards and restores only the notes it sent itself: POST
/items/<ID>/discard and /items/<ID>/restore act for the device the request
names, which must be the one the note records. A device ID scopes what the
phone's main page may change; it is not a credential, since any allowed
login may name any device. POST /items/<ID>/archive and /unarchive name no
device and take no body: any client archives any open note, and unarchives
any archived one.

The hint labels are one list for every client, kept in the store: GET
/settings serves it, and POST /hints/add and /hints/remove edit it.

The service names the build it runs to the phone app: in GET /settings, in
every /events message, and on every file of the app it serves, in the
Tray-Version header. The build is its version, and after a .dirty one a
digest of the app's files (app_build), since that version names every
state of a tree with uncommitted changes. It writes the build into the
app's page and its service worker as it serves them, so each build's
worker differs from every other's, and the browser installs it as an
update. It writes the
app's name into the page's title and its manifest the same way: Tray, and
the instance's label after it when the configuration sets one, so a test
copy installs on the phone under a name of its own.

The phone app names the build it runs in the Tray-Client header. With
min_client set, a request naming an older build, or one the service cannot
read, is refused 426 on the routes whose answers the app reads: GET /items,
GET /items/<ID>, GET /settings, POST /hints/<action> and POST
/items/<ID>/<action>. No other request is: the uploads, so a capture an
older app queued is never lost; GET /blobs/<hex>; and /events, /readyz and
the app's files, which an older page needs to update itself. A request
that names no build is never refused, and nor is any while min_client is
unset. The service takes every note schema it can read, tray-note/1 and
tray-note/2, from any build of the app.

A 4xx refuses the request: what it sends, or who sends it. A fault of the
service's own is a 5xx: 503 while the store cannot be used, 500 for any
other, its cause logged and kept out of the answer.
"""

import gzip
import hashlib
import html
import json
import os
import re
import select
import shutil
import signal
import socket
import threading
import time
import urllib.parse
from contextlib import contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from ._version import VersionError, app_build, build_order
from ._version import version as tray_version
from .changes import WATCH_PERIOD, Changes
from .config import defaults
from .item import DEVICE, STATES, id_time, iso_time, valid_id
from .media import MAX_BLOB, canonical_type
from .store import (
    EXTENSIONS,
    HEX,
    HINTS_SCHEMA,
    ConflictError,
    HintConflict,
    HintRefused,
    MissingBlobs,
    NotThisDevice,
    StateRefused,
    StoreFault,
    StoreUnusable,
    TypeRefused,
    UnknownHint,
    UnknownItem,
    receipt,
)
from .transcribe import Transcriber, Worker, log

MAX_MANIFEST = 1024 * 1024
RECENT_DEFAULT = 20
RECENT_MAX = 100
STOP_GRACE = 10
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)
HEARTBEAT = 15
# How often a stream looks whether its client has left, in seconds.
DEPARTURE = 1.0
EVENTS_SCHEMA = "tray-events/2"
RECENT_SCHEMA = "tray-recent/6"
SETTINGS_SCHEMA = "tray-phone-settings/6"
DEVICE_SCHEMA = "tray-device/1"
HINT_SCHEMA = "tray-hint/1"
CLIENT_REFUSED_SCHEMA = "tray-client-refused/1"
MAX_DEVICE_BODY = 4096
# What POST /items/<ID>/<action> does, by its action: for the device the
# body names, or for any client, with no body.
DEVICE_ACTIONS = ("discard", "restore")
NOTE_ACTIONS = ("archive", "unarchive")
# What POST /hints/<action> does to the hint labels, by its action.
HINT_ACTIONS = ("add", "remove")
LOGIN_HEADER = "Tailscale-User-Login"
# The header in which the phone app names the build it runs.
CLIENT_HEADER = "Tray-Client"
DIGITS = re.compile(r"[0-9]+")
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".wasm": "application/wasm",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json",
}
# Static files worth compressing for a client that takes gzip.
COMPRESSED = frozenset(
    {".html", ".js", ".mjs", ".css", ".webmanifest", ".svg", ".wasm", ".txt", ".json"}
)
STATIC_ALIASES = {"/": "/index.html", "/share": "/index.html"}
# The header that names the build a file of the app belongs to.
VERSION_HEADER = "Tray-Version"
# The files the service writes its build and the app's name into, in
# place of VERSION_MARK and NAME_MARK.
STAMPED = frozenset({"/index.html", "/sw.js", "/manifest.webmanifest"})
VERSION_MARK = b"__TRAY_VERSION__"
NAME_MARK = b"__TRAY_NAME__"
API_CACHE = "no-store"
# A blob's bytes never change under its digest.
BLOB_CACHE = "private, max-age=31536000, immutable"
STATIC_CACHE = "no-cache"


def default_static_dir():
    return Path(str(files("tray").joinpath("phone")))


def app_files(static_dir):
    """Each file the service serves from static_dir, as its path below it
    and its bytes: every regular file reached without a symlink or a
    hidden name."""
    for directory, folders, names in os.walk(static_dir):
        folders[:] = [name for name in folders if not name.startswith(".")]
        for name in names:
            path = Path(directory, name)
            if not name.startswith(".") and not path.is_symlink() and path.is_file():
                yield path.relative_to(static_dir).as_posix(), path.read_bytes()


class HTTPError(Exception):
    """A refusal: its status, and its answer, {"error": MESSAGE} with
    FIELDS."""

    def __init__(self, status, message, **fields):
        super().__init__(message)
        self.status = status
        self.fields = fields


class Disconnected(Exception):
    """The client went away before sending the whole body."""


def content_type(value):
    """The media type, lowercased, and its parameters."""
    media, *rest = value.split(";")
    params = {}
    for part in rest:
        key, _, raw = part.partition("=")
        params[key.strip().lower()] = raw.strip().strip('"').lower()
    return media.strip().lower(), params


def recent_row(store, item):
    """What the phone lists of a note: what it holds, where it went, and
    which device sent and discarded it, never its text, a transcript or a
    file path."""
    return {
        "id": item.id,
        "created": iso_time(item.created),
        "source": item.source,
        "device": item.device,
        "hint": item.hint,
        "state": item.state,
        "targets": list(item.targets),
        "discarded_by": item.discarded_by,
        "note": item.note,
        "purged": item.purged and iso_time(item.purged),
        "first_line": store.first_line(item),
        "parts": [
            {
                key: value
                for key, value in store.describe_part(part, local=False).items()
                if key not in ("transcript_text", "transcript_account")
            }
            for part in item.parts
        ],
    }


def app_name(label):
    """The phone app's name: Tray, and the instance's label after it when
    one is set."""
    return "Tray" if label is None else f"Tray {label}"


def stamp(path, data, version, name):
    """The app file at path, data, as the service serves it: a STAMPED file
    holds version and name in place of their marks, escaped for HTML in a
    page and for a JSON or JavaScript string otherwise."""
    if path not in STAMPED:
        return data
    escape = (
        html.escape if path.endswith(".html") else lambda text: json.dumps(text)[1:-1]
    )
    for mark, value in ((VERSION_MARK, version), (NAME_MARK, name)):
        data = data.replace(mark, escape(value).encode())
    return data


class Handler(BaseHTTPRequestHandler):
    server_version = "tray"
    sys_version = ""
    timeout = 60

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def send(self, status, body, media, cache, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, value):
        body = (json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8")
        self.send(status, body, "application/json", API_CACHE)

    def send_error(self, code, message=None, explain=None):
        self.close_connection = True
        self.send_json(code, {"error": message or HTTPStatus(code).phrase})

    def login(self):
        values = self.headers.get_all(LOGIN_HEADER) or []
        return values[0] if len(values) == 1 else None

    def log_line(self, status):
        method = getattr(self, "command", None) or "-"
        path = urllib.parse.urlsplit(getattr(self, "path", "") or "-").path
        login = self.login() if hasattr(self, "headers") else None
        self.server.log(f"{method} {path} {status} {login or '-'}")

    def log_request(self, code="-", size="-"):
        self.log_line(int(code) if isinstance(code, int) else code)

    def log_message(self, format, *args):
        self.server.log(format % args)

    def do_GET(self):
        self.dispatch()

    def do_PUT(self):
        self.dispatch()

    def do_HEAD(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        url = urllib.parse.urlsplit(self.path)
        try:
            if self.command == "GET" and url.path == "/readyz":
                self.send(200, b"ready\n", "text/plain; charset=utf-8", API_CACHE)
                return
            if self.login() not in self.server.allowed_logins:
                raise HTTPError(403, "a login from allowed_logins is required")
            blob = url.path.removeprefix("/blobs/")
            if url.path.startswith("/blobs/") and not HEX.fullmatch(blob):
                raise HTTPError(404, "a blob is /blobs/<lowercase hex SHA-256>")
            if self.command == "PUT":
                id = url.path.removeprefix("/items/")
                if url.path.startswith("/blobs/"):
                    self.put_blob(blob)
                elif url.path.startswith("/items/") and valid_id(id):
                    self.intake(id)
                else:
                    raise HTTPError(
                        404, "PUT takes /blobs/<hex> or /items/<ID> with a valid ID"
                    )
            elif self.command == "POST" and url.path.startswith("/hints/"):
                action = url.path.removeprefix("/hints/")
                if action not in HINT_ACTIONS:
                    raise HTTPError(404, "POST takes /hints/add or /hints/remove")
                self.admit_client()
                self.hint_action(action)
            elif self.command == "POST":
                id, _, action = url.path.removeprefix("/items/").partition("/")
                if not (
                    url.path.startswith("/items/")
                    and valid_id(id)
                    and action in DEVICE_ACTIONS + NOTE_ACTIONS
                ):
                    raise HTTPError(
                        404,
                        "POST takes /items/<ID>/discard, /restore, /archive or"
                        " /unarchive",
                    )
                self.admit_client()
                if action in DEVICE_ACTIONS:
                    self.device_action(id, action)
                else:
                    self.note_action(id, action)
            elif url.path.startswith("/blobs/"):
                self.blob(blob)
            elif self.command == "HEAD":
                raise HTTPError(405, "HEAD takes /blobs/<hex>")
            elif url.path == "/items":
                self.admit_client()
                self.recent(url.query)
            elif url.path.startswith("/items/"):
                self.admit_client()
                self.item(url.path.removeprefix("/items/"))
            elif url.path == "/events":
                self.events()
            elif url.path == "/settings":
                self.admit_client()
                self.send_json(200, self.server.settings())
            else:
                self.static(url.path)
        except HTTPError as error:
            self.close_connection = True
            self.send_json(error.status, {**error.fields, "error": str(error)})
        except Disconnected:
            self.close_connection = True
            self.log_line("aborted")
        except StoreUnusable as error:
            self.server.log(f"error: {error}")
            self.close_connection = True
            self.send_json(503, {"error": "the store is unavailable"})
        except (OSError, ValueError) as error:
            self.server.log(f"error: {error}")
            self.close_connection = True
            self.send_json(500, {"error": "internal error"})

    def admit_client(self):
        """Refuses the request, 426 with a tray-client-refused/1 answer
        naming min_client and the service's build, when it names in
        CLIENT_HEADER a build older than min_client, or one that is not a
        tray version. 426 asks the client to upgrade itself before it asks
        again, and nothing between the phone and the service gives it."""
        least = self.server.min_client
        named = self.headers.get_all(CLIENT_HEADER) or []
        if least is None or not named:
            return
        try:
            if len(named) == 1 and build_order(named[0]) >= build_order(least):
                return
        except VersionError:
            pass
        raise HTTPError(
            426,
            f"this build of the app is older than {least}, the oldest the service "
            "answers; update the app",
            schema=CLIENT_REFUSED_SCHEMA,
            min_client=least,
            version=self.server.version,
        )

    def read_body(self, limit, what):
        if self.headers.get("Transfer-Encoding") is not None:
            raise HTTPError(411, "chunked bodies are refused; send Content-Length")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            raise HTTPError(411, "Content-Length is required")
        if len(lengths) != 1 or not DIGITS.fullmatch(lengths[0].strip()):
            raise HTTPError(400, "Content-Length must be one decimal number")
        length = int(lengths[0])
        if length > limit:
            raise HTTPError(413, f"{what} exceeds {limit // (1024 * 1024)} MiB")
        try:
            body = self.rfile.read(length)
        except OSError:
            raise Disconnected from None
        if len(body) != length:
            raise Disconnected
        return body

    def put_blob(self, hex):
        """Store a recording or photo under its digest: 201 when new, 200
        with the same receipt when already held."""
        type = canonical_type(self.headers.get("Content-Type", ""))
        if type is None:
            raise HTTPError(415, "the Content-Type is not an allowed blob type")
        body = self.read_body(MAX_BLOB, "a blob")
        try:
            answer, created = self.server.store.put_blob(body, type, hex)
        except TypeRefused as error:
            raise HTTPError(415, str(error)) from None
        except StoreFault:
            raise
        except ValueError as error:
            raise HTTPError(400, str(error)) from None
        self.send_json(201 if created else 200, answer)

    def blob(self, hex):
        """Serve a held blob, or answer HEAD with its type and size."""
        path = self.server.store.blob_path(hex)
        if path is None:
            raise HTTPError(404, "no such blob")
        try:
            source = path.open("rb")
        except FileNotFoundError:
            raise HTTPError(404, "no such blob") from None
        with source:
            size = os.fstat(source.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", EXTENSIONS[path.suffix[1:]])
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", BLOB_CACHE)
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(source, self.wfile)

    def intake(self, id):
        """Store a note from its tray-note/1 manifest: 201 when created, 200
        with the stored receipt for the same manifest again, 409 for another
        one under the ID, and 422 naming the blobs still to upload."""
        media, params = content_type(self.headers.get("Content-Type", ""))
        if media != "application/json" or params.get("charset", "utf-8") != "utf-8":
            raise HTTPError(415, "the manifest must be application/json in UTF-8")
        body = self.read_body(MAX_MANIFEST, "the manifest")
        try:
            manifest = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HTTPError(400, "the manifest is not JSON in UTF-8") from None
        if isinstance(manifest, dict) and manifest.get("source") != "phone":
            raise HTTPError(400, "the service takes notes whose source is phone")
        try:
            answer, created = self.server.store.create(manifest, id=id)
        except MissingBlobs as error:
            self.close_connection = True
            self.send_json(422, {"error": str(error), "missing": error.missing})
            return
        except ConflictError as error:
            raise HTTPError(409, str(error)) from None
        except StoreFault:
            raise
        except ValueError as error:
            raise HTTPError(400, str(error)) from None
        self.send_json(201 if created else 200, answer)
        item = self.server.store.get(id)
        pending = any(part.transcript == "pending" for part in item.parts)
        if created and pending and self.server.worker:
            self.server.worker.wake()

    def json_body(self, what):
        """The request's body, a JSON object in UTF-8 of at most
        MAX_DEVICE_BODY bytes."""
        media, params = content_type(self.headers.get("Content-Type", ""))
        if media != "application/json" or params.get("charset", "utf-8") != "utf-8":
            raise HTTPError(415, f"{what} must be application/json in UTF-8")
        body = self.read_body(MAX_DEVICE_BODY, what)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise HTTPError(400, f"{what} is not JSON in UTF-8") from None

    def hint_action(self, action):
        """Add a hint label, at its place AT when given, or remove one, as a
        tray-hint/1 body names it: 200 with the list as tray-hints/1; 400
        for an empty label or another body, 409 for a label the list holds
        already or one past its most, and 404 for removing a label it does
        not hold."""
        asked = self.json_body("the body")
        keys = {"schema", "hint", "at"} if action == "add" else {"schema", "hint"}
        if not (
            isinstance(asked, dict)
            and asked.get("schema") == HINT_SCHEMA
            and {"schema", "hint"} <= set(asked) <= keys
            and isinstance(asked["hint"], str)
        ):
            raise HTTPError(
                400, f"the body is {HINT_SCHEMA}: schema, hint and, to add, at"
            )
        store, seed = self.server.store, self.server.hint_seed
        try:
            if action == "add":
                labels, revision, timeline = store.add_hint_snapshot(
                    asked["hint"], seed, asked.get("at")
                )
            else:
                labels, revision, timeline = store.remove_hint_snapshot(
                    asked["hint"], seed
                )
        except UnknownHint as error:
            raise HTTPError(404, str(error)) from None
        except HintConflict as error:
            raise HTTPError(409, str(error)) from None
        except HintRefused as error:
            raise HTTPError(400, str(error)) from None
        self.send_json(
            200,
            {
                "schema": HINTS_SCHEMA,
                "hints": labels,
                "revision": revision,
                "timeline": timeline,
            },
        )

    def device_action(self, id, action):
        """Discard or restore a note for the device a tray-device/1 body
        names: 200 with the note's receipt, the same for a repeat; 403 for a
        note another device sent, or none; 409 for a state that does not
        allow it; 404 for an unknown ID."""
        asked = self.json_body("the body")
        if not (
            isinstance(asked, dict)
            and asked.get("schema") == DEVICE_SCHEMA
            and set(asked) == {"schema", "device"}
            and isinstance(asked["device"], str)
            and DEVICE.fullmatch(asked["device"])
        ):
            raise HTTPError(
                400, f"the body is {DEVICE_SCHEMA}: schema, and device in 32 hex digits"
            )
        store = self.server.store
        act = store.discard if action == "discard" else store.restore
        try:
            item, _ = act(id, asked["device"])
        except UnknownItem:
            raise HTTPError(404, "no such item") from None
        except NotThisDevice as error:
            raise HTTPError(403, str(error)) from None
        except StateRefused as error:
            raise HTTPError(409, str(error)) from None
        self.send_json(200, receipt(item))

    def note_action(self, id, action):
        """Archive an open note or unarchive an archived one, for any client:
        200 with the note's receipt, the same for a repeat; 409 for a
        triaged note; 404 for an unknown ID; 400 for a request with a
        body."""
        lengths = self.headers.get_all("Content-Length") or []
        chunked = self.headers.get("Transfer-Encoding") is not None
        if chunked or any(length.strip() != "0" for length in lengths):
            raise HTTPError(400, f"{action} takes no body")
        store = self.server.store
        move = store.archive if action == "archive" else store.unarchive
        try:
            item, _ = move(id)
        except UnknownItem:
            raise HTTPError(404, "no such item") from None
        except StateRefused as error:
            raise HTTPError(409, str(error)) from None
        self.send_json(200, receipt(item))

    def recent(self, query):
        """The newest items in the states asked for, every state when none
        is, or with before=ID the newest of those created before that item,
        whatever its state: an unknown ID stands for the time it encodes.
        The answer names the states it holds, and counts the open notes in
        the whole store, which a client that holds one page cannot."""
        params = urllib.parse.parse_qs(query, keep_blank_values=True)
        values = params.get("recent", [str(RECENT_DEFAULT)])
        if (
            len(values) != 1
            or not DIGITS.fullmatch(values[0])
            or not 1 <= int(values[0]) <= RECENT_MAX
        ):
            raise HTTPError(400, f"recent must be 1 to {RECENT_MAX}")
        before = params.get("before")
        if before is not None and (len(before) != 1 or not valid_id(before[0])):
            raise HTTPError(400, "before must be one item ID")
        asked = params.get("state", STATES)
        if not set(asked) <= set(STATES):
            raise HTTPError(400, f"state must be one of {', '.join(STATES)}")
        states = [state for state in STATES if state in asked]
        items = self.server.store.scan(on_error=self.server.log)
        items.sort(key=lambda item: (item.created, item.id), reverse=True)
        opened = sum(item.state == "open" for item in items)
        if before is not None:
            [id] = before
            anchor = next((item for item in items if item.id == id), None)
            key = (anchor.created if anchor else id_time(id), id)
            items = [item for item in items if (item.created, item.id) < key]
        items = [item for item in items if item.state in states]
        store = self.server.store
        rows = [recent_row(store, item) for item in items[: int(values[0])]]
        answer = {
            "schema": RECENT_SCHEMA,
            "states": states,
            "open": opened,
            "items": rows,
        }
        self.send_json(200, answer)

    def item(self, id):
        if not valid_id(id):
            raise HTTPError(404, "no such item")
        store = self.server.store
        try:
            item = store.read(id)[2]
        except ValueError:
            if store.item_path(id) is None:
                raise HTTPError(404, "no such item") from None
            raise
        self.send_json(200, store.describe(item, local=False))

    def events(self):
        """A text/event-stream of the store's generation and the service's
        version, once on connect and again each time the generation moves,
        with a comment line as a heartbeat while it does not. It ends when
        the client leaves or the server stops."""
        changes = self.server.changes
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with changes.listening():
            seen = None
            beat = time.monotonic() + self.server.heartbeat
            while True:
                room = max(0.0, min(DEPARTURE, beat - time.monotonic()))
                generation = changes.wait(seen, room)
                if generation is None:
                    return
                try:
                    if generation != seen:
                        data = {
                            "schema": EVENTS_SCHEMA,
                            "generation": generation,
                            "version": self.server.version,
                        }
                        self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())
                        seen = generation
                        beat = time.monotonic() + self.server.heartbeat
                    elif time.monotonic() >= beat:
                        self.wfile.write(b": heartbeat\n\n")
                        beat = time.monotonic() + self.server.heartbeat
                    self.wfile.flush()
                except OSError:
                    return
                if self.client_left():
                    return

    def client_left(self):
        """Whether the client closed its end: the socket reads as ended."""
        readable, _, _ = select.select([self.connection], [], [], 0)
        if not readable:
            return False
        try:
            return self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True

    def takes_gzip(self):
        """Whether the request's Accept-Encoding takes gzip."""
        for coding in (self.headers.get("Accept-Encoding") or "").split(","):
            name, _, quality = coding.replace(" ", "").lower().partition(";q=")
            if name == "gzip":
                return not quality or quality.strip("0.") != ""
        return False

    def static(self, path):
        """Serve a regular file under the static directory. Dot segments,
        hidden names and symlinks anywhere below the directory are refused.
        Text and the screen module go gzipped to a client that takes it.
        Each answer names the service's build in VERSION_HEADER, and the
        STAMPED files hold it and the app's name (stamp). Each carries an
        ETag of the service's build, the bytes served and their encoding,
        and a request naming it gets 304 Not Modified, so a cached copy is
        checked for the price of a round trip."""
        try:
            path = urllib.parse.unquote(STATIC_ALIASES.get(path, path), errors="strict")
        except UnicodeDecodeError:
            raise HTTPError(404, "not found") from None
        parts = path.split("/")[1:]
        if any(not part or part.startswith(".") or "\0" in part for part in parts):
            raise HTTPError(404, "not found")
        target = self.server.static_dir
        for part in parts:
            target = target / part
            if target.is_symlink():
                raise HTTPError(404, "not found")
        if not target.is_file():
            raise HTTPError(404, "not found")
        try:
            stat = target.stat()
            data = target.read_bytes()
        except OSError:
            raise HTTPError(404, "not found") from None
        version = self.server.version
        media = STATIC_TYPES.get(target.suffix, "application/octet-stream")
        compress = target.suffix in COMPRESSED and self.takes_gzip()
        coding = "-gzip" if compress else ""
        if path in STAMPED:
            data = stamp(path, data, version, self.server.name)
            served = hashlib.sha256(data).hexdigest()[:16]
        else:
            served = f"{stat.st_mtime_ns:x}-{len(data):x}"
        tag = f'"{version}-{served}{coding}"'
        headers = [
            ("ETag", tag),
            ("Vary", "Accept-Encoding"),
            (VERSION_HEADER, version),
        ]
        known = (self.headers.get("If-None-Match") or "").replace(" ", "").split(",")
        if tag in known:
            self.send_response(304)
            self.send_header("Cache-Control", STATIC_CACHE)
            for key, value in headers:
                self.send_header(key, value)
            self.end_headers()
            return
        if compress:
            data = gzip.compress(data, mtime=0)
            headers.append(("Content-Encoding", "gzip"))
        self.send(200, data, media, STATIC_CACHE, headers)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address,
        store,
        allowed_logins,
        static_dir=None,
        worker=None,
        log=log,
        config=None,
        watch_period=WATCH_PERIOD,
        heartbeat=HEARTBEAT,
        version=None,
    ):
        """config supplies what the phone app reads from GET /settings, with
        the service's build and, when set, the instance's label, the hint
        labels that stand for the store's list until it has one, and
        min_client, the oldest build of the app the service answers. The
        build is app_build's of version, tray's own unless given, and the
        files of static_dir. The generation's watcher runs
        while the server serves; heartbeat is the seconds between an idle
        event stream's comment lines."""
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self.store = store
        self.allowed_logins = frozenset(allowed_logins)
        config = config or defaults()
        self.hint_seed = list(config["hints"])
        self.phone_settings = {
            "schema": SETTINGS_SCHEMA,
            "bitrate": config["bitrate"],
            "undo_seconds": config["undo_seconds"],
            "discard_hold_ms": config["discard_hold_ms"],
        }
        self.static_dir = Path(static_dir or default_static_dir())
        self.version = app_build(version or tray_version(), app_files(self.static_dir))
        self.name = app_name(config.get("instance_label"))
        self.min_client = config.get("min_client")
        if config.get("instance_label") is not None:
            self.phone_settings["instance_label"] = config["instance_label"]
        self.worker = worker
        self.log = log
        self.heartbeat = heartbeat
        self.changes = Changes(store, watch_period, log)
        store.on_write.append(self.changes.poke)
        super().__init__(address, Handler)

    def settings(self):
        """GET /settings's answer: the phone's settings and the hint labels,
        as hints and, for a copy of the app that reads them by that name,
        destinations, with hints_revision and hints_timeline bound to that read
        when the store has a versioned snapshot or configured seed."""
        labels, revision, timeline = self.store.hints_snapshot(self.hint_seed)
        answer = {
            **self.phone_settings,
            "version": self.version,
            "hints": labels,
            "destinations": labels,
        }
        if revision is not None:
            answer["hints_revision"] = revision
        if timeline is not None:
            answer["hints_timeline"] = timeline
        return answer

    def serve_forever(self, poll_interval=0.5):
        self.changes.start()
        super().serve_forever(poll_interval)

    def shutdown(self):
        """Stop serving, ending every open event stream."""
        self.changes.close()
        super().shutdown()


def split_listen(listen):
    host, _, port = listen.rpartition(":")
    return host.removeprefix("[").removesuffix("]"), int(port)


@contextmanager
def stop_signals():
    """Yield a socket that receives the number of each SIGTERM and SIGINT
    from then on, as a byte; on exit, put their handling back.

    Their handlers do nothing: the signal module writes the byte from C and
    takes no lock. A handler that took one, such as a threading.Event's,
    could interrupt the main thread while it held that lock and wait on it
    forever."""
    stops, signals = socket.socketpair()
    with stops, signals:
        signals.setblocking(False)
        wakeup = signal.set_wakeup_fd(signals.fileno(), warn_on_full_buffer=False)
        handlers = [signal.signal(n, lambda *_: None) for n in STOP_SIGNALS]
        try:
            yield stops
        finally:
            for number, handler in zip(STOP_SIGNALS, handlers, strict=True):
                signal.signal(number, handler)
            signal.set_wakeup_fd(wakeup)


def serve(store, config, static_dir=None):
    """Run the service and its transcription worker until SIGTERM or SIGINT.
    On stop, a running transcription gets STOP_GRACE seconds to finish."""
    with store.locked():
        pass
    worker = Worker(Transcriber(store, config["transcriber"]))
    server = Server(
        split_listen(config["listen"]),
        store,
        config["allowed_logins"],
        static_dir=static_dir,
        worker=worker,
        config=config,
    )
    if not config["allowed_logins"]:
        log("warning: allowed_logins is empty, so every request but /readyz is refused")
    least = config.get("min_client")
    if least is not None and build_order(least) > build_order(server.version):
        log(
            f"warning: min_client {least} is newer than this build, "
            f"{server.version}, so every copy of the app is refused"
        )
    with stop_signals() as stops:
        http = threading.Thread(target=server.serve_forever, name="tray-http")
        http.start()
        worker.start()
        host, port = server.server_address[:2]
        log(f"serving on {host} port {port}")
        try:
            while stops.recv(1)[0] not in STOP_SIGNALS:
                pass
        finally:
            server.shutdown()
            http.join()
            server.server_close()
            worker.stop(STOP_GRACE)
            log("stopped")
