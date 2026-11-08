"""The intake service: HTTP on loopback, published to the tailnet by
`tailscale serve`, which adds the caller's Tailscale-User-Login header.

Every route but GET /readyz needs a login from allowed_logins. A request made
straight to loopback carries no login and is refused like any other.
"""

import hashlib
import json
import re
import signal
import socket
import threading
import urllib.parse
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path

from .config import defaults
from .item import MAX_BODY, first_line, id_time, iso_time, valid_id
from .store import ConflictError
from .transcribe import Transcriber, Worker, log

MAX_UPLOAD = 32 * 1024 * 1024
RECENT_DEFAULT = 20
RECENT_MAX = 100
STOP_GRACE = 10
LOGIN_HEADER = "Tailscale-User-Login"
DIGITS = re.compile(r"[0-9]+")
SHA256 = re.compile(r"[0-9a-f]{64}")
CREATED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
SOURCES = {"audio/webm": "phone-voice", "text/plain": "phone-text"}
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
STATIC_ALIASES = {"/": "/index.html", "/share": "/index.html"}
RECEIPT_KEYS = ("id", "sha256", "state", "transcript")
API_CACHE = "no-store"
STATIC_CACHE = "no-cache"


def default_static_dir():
    return Path(str(files("tray").joinpath("phone")))


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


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


def recent_row(item):
    """What the phone shows of an item: where it went, never its body or files."""
    return {
        "id": item.id,
        "created": iso_time(item.created),
        "source": item.source,
        "hint": item.hint,
        "state": item.state,
        "targets": list(item.targets),
        "note": item.note,
        "transcript": item.transcript,
        "duration": item.duration,
        "first_line": first_line(item.body),
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "tray"
    sys_version = ""
    timeout = 60

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def send(self, status, body, media, cache):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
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

    def dispatch(self):
        url = urllib.parse.urlsplit(self.path)
        try:
            if self.command == "GET" and url.path == "/readyz":
                self.send(200, b"ready\n", "text/plain; charset=utf-8", API_CACHE)
                return
            if self.login() not in self.server.allowed_logins:
                raise HTTPError(403, "a login from allowed_logins is required")
            if self.command == "PUT":
                id = url.path.removeprefix("/items/")
                if url.path.startswith("/items/") and valid_id(id):
                    self.intake(id)
                    return
                raise HTTPError(404, "PUT takes /items/<ID> with a valid item ID")
            if url.path == "/items":
                self.recent(url.query)
            elif url.path == "/settings":
                self.send_json(200, self.server.phone_settings)
            else:
                self.static(url.path)
        except HTTPError as error:
            self.close_connection = True
            self.send_json(error.status, {"error": str(error)})
        except Disconnected:
            self.close_connection = True
            self.log_line("aborted")
        except (OSError, ValueError) as error:
            self.server.log(f"error: {error}")
            self.close_connection = True
            self.send_json(500, {"error": "internal error"})

    def read_body(self):
        if self.headers.get("Transfer-Encoding") is not None:
            raise HTTPError(411, "chunked bodies are refused; send Content-Length")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            raise HTTPError(411, "Content-Length is required")
        if len(lengths) != 1 or not DIGITS.fullmatch(lengths[0].strip()):
            raise HTTPError(400, "Content-Length must be one decimal number")
        length = int(lengths[0])
        if length > MAX_UPLOAD:
            raise HTTPError(413, "the body exceeds 32 MiB")
        try:
            body = self.rfile.read(length)
        except OSError:
            raise Disconnected from None
        if len(body) != length:
            raise Disconnected
        return body

    def intake(self, id):
        body = self.read_body()
        media, params = content_type(self.headers.get("Content-Type", ""))
        source = SOURCES.get(media)
        if source is None or params.get("charset", "utf-8") != "utf-8":
            raise HTTPError(
                415, "the body must be audio/webm or text/plain with charset utf-8"
            )
        claimed = self.headers.get("Tray-Source")
        if claimed is not None and claimed != source:
            raise HTTPError(400, f"Tray-Source {claimed!r} does not match {media}")
        digest = self.headers.get("Tray-SHA256", "")
        if not SHA256.fullmatch(digest):
            raise HTTPError(400, "Tray-SHA256 must be the lowercase hex digest")
        if hashlib.sha256(body).hexdigest() != digest:
            raise HTTPError(400, "the body does not match Tray-SHA256")
        fields = {
            "hint": self.hint(),
            "duration": self.duration(source),
            "now": self.created(id),
        }
        if source == "phone-text":
            if len(body) > MAX_BODY:
                raise HTTPError(413, "text exceeds 256 KiB")
            try:
                fields["body_text"] = body.decode("utf-8")
            except UnicodeDecodeError:
                raise HTTPError(400, "the text is not UTF-8") from None
        else:
            fields["audio"] = body
        try:
            result = self.server.store.create(source, id=id, **fields)
        except ConflictError as error:
            raise HTTPError(409, str(error)) from None
        except ValueError as error:
            raise HTTPError(400, str(error)) from None
        receipt = {"schema": "tray-receipt/1"}
        receipt.update((key, result[key]) for key in RECEIPT_KEYS)
        self.send_json(201 if result["created"] else 200, receipt)
        if result["created"] and source == "phone-voice" and self.server.worker:
            self.server.worker.wake()

    def hint(self):
        raw = self.headers.get("Tray-Hint")
        if raw is None:
            return None
        try:
            return urllib.parse.unquote(raw, errors="strict")
        except UnicodeDecodeError:
            raise HTTPError(400, "Tray-Hint must be percent-encoded UTF-8") from None

    def duration(self, source):
        raw = self.headers.get("Tray-Duration")
        if raw is None:
            return None
        if source != "phone-voice":
            raise HTTPError(400, "Tray-Duration applies only to audio")
        if not DIGITS.fullmatch(raw.strip()):
            raise HTTPError(400, "Tray-Duration must be whole seconds")
        return int(raw)

    def created(self, id):
        raw = self.headers.get("Tray-Created")
        if raw is None:
            return id_time(id)
        if not CREATED.fullmatch(raw.strip()):
            raise HTTPError(400, "Tray-Created must be ISO 8601 UTC ending in Z")
        try:
            stamp = datetime.fromisoformat(raw.strip().removesuffix("Z"))
        except ValueError:
            raise HTTPError(400, "Tray-Created is not a valid time") from None
        return stamp.replace(tzinfo=UTC)

    def recent(self, query):
        values = urllib.parse.parse_qs(query, keep_blank_values=True).get(
            "recent", [str(RECENT_DEFAULT)]
        )
        if (
            len(values) != 1
            or not DIGITS.fullmatch(values[0])
            or not 1 <= int(values[0]) <= RECENT_MAX
        ):
            raise HTTPError(400, f"recent must be 1 to {RECENT_MAX}")
        items = self.server.store.scan(on_error=self.server.log)
        items.sort(key=lambda item: (item.created, item.id), reverse=True)
        rows = [recent_row(item) for item in items[: int(values[0])]]
        self.send_json(200, {"schema": "tray-recent/1", "items": rows})

    def static(self, path):
        """Serve a regular file under the static directory. Dot segments,
        hidden names and symlinks anywhere below the directory are refused."""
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
            data = target.read_bytes()
        except OSError:
            raise HTTPError(404, "not found") from None
        media = STATIC_TYPES.get(target.suffix, "application/octet-stream")
        self.send(200, data, media, STATIC_CACHE)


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
    ):
        """config supplies what the phone app reads from GET /settings."""
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self.store = store
        self.allowed_logins = frozenset(allowed_logins)
        config = config or defaults()
        self.phone_settings = {
            "schema": "tray-phone-settings/1",
            "bitrate": config["bitrate"],
            "destinations": list(config["destinations"]),
        }
        self.static_dir = Path(static_dir or default_static_dir())
        self.worker = worker
        self.log = log
        super().__init__(address, Handler)


def split_listen(listen):
    host, _, port = listen.rpartition(":")
    return host.removeprefix("[").removesuffix("]"), int(port)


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
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    http = threading.Thread(target=server.serve_forever, name="tray-http")
    http.start()
    worker.start()
    host, port = server.server_address[:2]
    log(f"serving on {host} port {port}")
    try:
        while not stop.wait(0.5):
            pass
    finally:
        server.shutdown()
        http.join()
        server.server_close()
        worker.stop(STOP_GRACE)
        log("stopped")
