import hashlib
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import pytest

from tray.config import defaults
from tray.service import Server
from tray.store import Store

LOGIN = "user@example.com"
ID = "20261108T120000Z-a1b2"
OTHER = "20261108T120500Z-c3d4"
AUDIO = b"\x1aE\xdf\xa3\x9fB\x86\x81\x01 opus\r\n\x00\xff" * 64
PHONE = Path(__file__).parent / "fixtures" / "phone"
RECENT_KEYS = [
    "id",
    "created",
    "source",
    "hint",
    "state",
    "targets",
    "note",
    "transcript",
    "duration",
    "first_line",
]


def request(port, method, path, body=None, headers=(), login=LOGIN):
    """One request with headers sent as given, duplicates included."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.putrequest(method, path, skip_accept_encoding=True)
    headers = list(headers)
    if login is not None:
        headers.append(("Tailscale-User-Login", login))
    if body is not None and "content-length" not in {k.lower() for k, _ in headers}:
        headers.append(("Content-Length", str(len(body))))
    for key, value in headers:
        connection.putheader(key, value)
    connection.endheaders(body)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, response.headers, data


def put(port, id, body, media="audio/webm;codecs=opus", headers=(), **kwargs):
    headers = [
        ("Content-Type", media),
        ("Tray-SHA256", hashlib.sha256(body).hexdigest()),
        *headers,
    ]
    status, _, data = request(port, "PUT", f"/items/{id}", body, headers, **kwargs)
    return status, json.loads(data)


def files_under(path):
    return sorted(str(p) for p in Path(path).rglob("*") if p.is_file())


@pytest.fixture
def service(tmp_path):
    """Start a server on an ephemeral loopback port; return (store, port, log)."""
    servers = []

    def start(allowed=(LOGIN,), static_dir=PHONE, worker=None, config=None):
        store = Store(tmp_path / "data")
        lines = []
        server = Server(
            ("127.0.0.1", 0),
            store,
            allowed,
            static_dir=static_dir,
            worker=worker,
            log=lines.append,
            config=config,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return store, server.server_address[1], lines

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


ROUTES = [
    ("GET", "/"),
    ("GET", "/index.html"),
    ("GET", "/app.js"),
    ("GET", "/share?text=hello"),
    ("GET", "/missing.css"),
    ("GET", "/items"),
    ("GET", "/items?recent=5"),
    ("GET", "/settings"),
    ("PUT", f"/items/{ID}"),
    ("PUT", "/items/not-an-id"),
]


@pytest.mark.parametrize(
    ("allowed", "headers"),
    [
        ((LOGIN,), []),
        ((LOGIN,), [("Tailscale-User-Login", "other@example.com")]),
        ((LOGIN,), [("Tailscale-User-Login", LOGIN.upper())]),
        ((LOGIN,), [("Tailscale-User-Login", LOGIN)] * 2),
        ((), [("Tailscale-User-Login", LOGIN)]),
    ],
    ids=["none", "other", "case", "repeated", "empty-allowlist"],
)
def test_every_route_but_readyz_needs_an_allowed_login(service, allowed, headers):
    """Without exactly one login from allowed_logins, every route, static
    files included, is 403 with a JSON error and stores nothing; /readyz
    answers anyway. Rejects an allowlist checked only on intake."""
    store, port, _ = service(allowed=allowed)
    for method, path in ROUTES:
        body = AUDIO if method == "PUT" else None
        extra = [("Content-Type", "audio/webm"), ("Tray-SHA256", "0" * 64)]
        status, response, data = request(
            port, method, path, body, headers + (extra if body else []), login=None
        )
        assert (method, path, status) == (method, path, 403)
        assert json.loads(data)["error"]
        assert response["Cache-Control"] == "no-store"
    assert not store.root.exists()
    status, response, data = request(port, "GET", "/readyz", login=None)
    assert (status, data) == (200, b"ready\n")
    assert response["X-Content-Type-Options"] == "nosniff"


def test_a_repeat_is_idempotent_and_a_different_body_conflicts(service):
    """The same ID and body again give 200 and the identical receipt; a
    different body is 409 and the stored audio stays byte-identical. Rejects
    last-writer-wins."""
    store, port, _ = service()
    status, first = put(port, ID, AUDIO)
    assert status == 201
    assert first == {
        "schema": "tray-receipt/1",
        "id": ID,
        "sha256": hashlib.sha256(AUDIO).hexdigest(),
        "state": "open",
        "transcript": "pending",
    }
    assert put(port, ID, AUDIO) == (200, first)
    status, error = put(port, ID, AUDIO + b"more")
    assert status == 409 and "different payload" in error["error"]
    assert store.path("audio", f"{ID}.webm").read_bytes() == AUDIO
    assert put(port, ID, b"other text", "text/plain")[0] == 409


def test_a_connection_closed_mid_body_stores_nothing(service, tmp_path):
    """A client that disconnects before sending Content-Length bytes leaves no
    item, no audio and no temp file, even when the digest matches what did
    arrive; a Tray-SHA256 mismatch is 400 and stores nothing. Rejects partial
    audio."""
    _, port, lines = service()
    sent = AUDIO[:300]
    head = (
        f"PUT /items/{ID} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Tailscale-User-Login: {LOGIN}\r\nContent-Type: audio/webm\r\n"
        f"Tray-SHA256: {hashlib.sha256(sent).hexdigest()}\r\n"
        f"Content-Length: {len(AUDIO)}\r\n\r\n"
    )
    with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
        client.sendall(head.encode() + sent)
        client.shutdown(socket.SHUT_WR)
        assert client.recv(1024) == b""
    deadline = time.monotonic() + 10
    while not any("aborted" in line for line in lines):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    assert lines == [f"PUT /items/{ID} aborted {LOGIN}"]
    assert files_under(tmp_path / "data") == []

    headers = [("Content-Type", "audio/webm"), ("Tray-SHA256", "ab" * 32)]
    status, _, data = request(port, "PUT", f"/items/{ID}", AUDIO, headers)
    assert status == 400 and "Tray-SHA256" in json.loads(data)["error"]
    assert files_under(tmp_path / "data") == []


def test_stored_audio_is_byte_identical(service):
    """The audio file holds exactly the uploaded bytes and the item records
    their digest. Rejects any re-encoding or newline translation."""
    store, port, _ = service()
    audio = os.urandom(256 * 1024) + AUDIO
    assert put(port, ID, audio)[0] == 201
    assert store.path("audio", f"{ID}.webm").read_bytes() == audio
    item = store.get(ID)
    assert item.digest == "sha256:" + hashlib.sha256(audio).hexdigest()
    assert (item.source, item.audio, item.body) == (
        "phone-voice",
        f"audio/{ID}.webm",
        "",
    )


def test_content_type_and_header_rules(service):
    """Only audio/webm and UTF-8 text/plain are taken; Tray-Source must agree
    with the type; text becomes a phone-text item; Tray-Hint round-trips
    non-ASCII; Tray-Duration and Tray-Created are applied. Rejects
    unvalidated intake."""
    store, port, _ = service()
    text = "Ligar para o médico às 9 → amanhã\n".encode()
    for media in (
        "audio/ogg",
        "application/octet-stream",
        "text/plain; charset=iso-8859-1",
        "text/html",
        "",
    ):
        assert put(port, ID, text, media)[0] == 415, media
    for media, source in (
        ("audio/webm", "phone-text"),
        ("text/plain", "phone-voice"),
        ("text/plain", "cli"),
    ):
        body = AUDIO if media == "audio/webm" else text
        status, _ = put(port, ID, body, media, [("Tray-Source", source)])
        assert status == 400, (media, source)
    bad_headers = [
        [("Tray-Hint", "%FF")],
        [("Tray-Duration", "42")],
        [("Tray-Created", "2026-11-08T12:00:00+00:00")],
    ]
    for headers in bad_headers:
        assert put(port, ID, text, "text/plain", headers)[0] == 400, headers
    assert put(port, ID, b"", "text/plain")[0] == 400
    assert store.scan() == []

    hint = "%C3%A9t%C3%A9%20%E2%86%92%20karst"
    headers = [("Tray-Source", "phone-text"), ("Tray-Hint", hint)]
    status, receipt = put(port, ID, text, "text/plain; charset=UTF-8", headers)
    assert (status, receipt["transcript"]) == (201, "none")
    item = store.get(ID)
    assert (item.source, item.hint, item.body) == (
        "phone-text",
        "été → karst",
        text.decode(),
    )
    assert item.created == datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)

    headers = [
        ("Tray-Source", "phone-voice"),
        ("Tray-Duration", "125"),
        ("Tray-Created", "2026-11-08T12:04:59.250Z"),
    ]
    assert put(port, OTHER, AUDIO, "audio/webm; codecs=opus", headers)[0] == 201
    voice = store.get(OTHER)
    assert (voice.source, voice.duration) == ("phone-voice", "2:05")
    assert voice.created == datetime(2026, 11, 8, 12, 4, 59, tzinfo=UTC)


def test_intake_size_and_framing_rules(service):
    """Content-Length is required, chunked bodies are refused, a body over
    32 MiB is refused before it is read, and an invalid ID is 404. Rejects
    unbounded or unframed uploads."""
    _, port, _ = service()
    sha = [("Content-Type", "audio/webm"), ("Tray-SHA256", "0" * 64)]
    status, _, _ = request(port, "PUT", f"/items/{ID}", None, sha)
    assert status == 411
    chunked = sha + [("Transfer-Encoding", "chunked")]
    assert request(port, "PUT", f"/items/{ID}", b"0\r\n\r\n", chunked)[0] == 411
    huge = sha + [("Content-Length", str(32 * 1024 * 1024 + 1))]
    assert request(port, "PUT", f"/items/{ID}", None, huge)[0] == 413
    for path in ("/items/20261399T000000Z-aaaa", "/items/x", "/elsewhere"):
        assert request(port, "PUT", path, AUDIO, sha)[0] == 404


def test_recent_items_are_newest_first_without_bodies_or_paths(service, tmp_path):
    """GET /items?recent=N gives the N newest items with exactly the listed
    keys, and no body, file path or audio path. Rejects leaking the store
    layout or the full text to the phone."""
    store, port, _ = service()
    ids = [f"20261108T12000{n}Z-aaaa" for n in range(5)]
    for n, id in enumerate(ids):
        put(port, id, f"\n  line {n}  \nsecret rest {n}\n".encode(), "text/plain")
    store.triage(ids[3], state="filed", targets=["arc:tray:x.md"], note="filed it")
    status, response, data = request(port, "GET", "/items?recent=3")
    assert (status, response["Cache-Control"]) == (200, "no-store")
    recent = json.loads(data)
    assert list(recent) == ["schema", "items"] and recent["schema"] == "tray-recent/1"
    assert [row["id"] for row in recent["items"]] == ids[:1:-1]
    assert all(list(row) == RECENT_KEYS for row in recent["items"])
    assert recent["items"][1] == {
        "id": ids[3],
        "created": "2026-11-08T12:00:03Z",
        "source": "phone-text",
        "hint": None,
        "state": "filed",
        "targets": ["arc:tray:x.md"],
        "note": "filed it",
        "transcript": "none",
        "duration": None,
        "first_line": "line 3",
    }
    assert "secret rest" not in data.decode() and str(tmp_path) not in data.decode()
    everything = json.loads(request(port, "GET", "/items")[2])["items"]
    assert len(everything) == 5
    for bad in ("0", "101", "x", "5&recent=6", ""):
        assert request(port, "GET", f"/items?recent={bad}")[0] == 400, bad


def test_settings_give_the_phone_its_bitrate_and_destinations(service):
    """GET /settings answers the configured bitrate and destinations, never
    cached, and only to an allowed login. Rejects a phone that records at a
    rate of its own or offers hints the configuration does not name."""
    config = {**defaults(), "bitrate": 16000, "destinations": ["arc", "été"]}
    _, port, _ = service(config=config)
    status, response, data = request(port, "GET", "/settings")
    assert (status, response["Cache-Control"]) == (200, "no-store")
    assert response["Content-Type"] == "application/json"
    assert json.loads(data) == {
        "schema": "tray-phone-settings/1",
        "bitrate": 16000,
        "destinations": ["arc", "été"],
    }
    assert request(port, "GET", "/settings", login=None)[0] == 403
    _, plain, _ = service()
    assert json.loads(request(plain, "GET", "/settings")[2])["bitrate"] == 24000


def test_static_files_types_and_headers(service, tmp_path):
    """/ and /share serve index.html, files get their content type and
    no-cache, every response carries nosniff, and a missing directory or file
    is 404. Rejects a share target without a page."""
    _, port, _ = service()
    index = (PHONE / "index.html").read_bytes()
    for path in ("/", "/index.html", "/share?title=t&text=x"):
        status, response, data = request(port, "GET", path)
        assert (status, data) == (200, index)
        assert response["Content-Type"] == "text/html; charset=utf-8"
        assert response["Cache-Control"] == "no-cache"
        assert response["X-Content-Type-Options"] == "nosniff"
    status, response, _ = request(port, "GET", "/app.js")
    assert response["Content-Type"] == "text/javascript; charset=utf-8"
    status, response, _ = request(port, "GET", "/missing.js")
    assert (status, response["X-Content-Type-Options"]) == (404, "nosniff")

    _, empty, _ = service(static_dir=tmp_path / "absent")
    assert request(empty, "GET", "/")[0] == 404


@pytest.mark.parametrize(
    ("name", "media"),
    [
        ("tray.wasm", "application/wasm"),
        ("cantarell.woff2", "font/woff2"),
        ("cantarell-OFL.txt", "text/plain; charset=utf-8"),
    ],
)
def test_the_screen_module_font_and_licence_get_their_types(service, name, media):
    """The screen module, the typeface and its licence are served with
    their own content types: application/wasm, which WebAssembly streaming
    needs, font/woff2 and text/plain. Rejects application/octet-stream,
    which nosniff then keeps a browser from using."""
    app = Path(__file__).parents[1] / "src" / "tray" / "phone"
    _, port, _ = service(static_dir=app)
    status, response, data = request(port, "GET", f"/{name}")
    assert (status, response["Content-Type"]) == (200, media)
    assert data == (app / name).read_bytes()


def test_static_paths_cannot_escape_or_follow_symlinks(service, tmp_path):
    """Dot segments, plain or percent-encoded, and symlinks inside the static
    directory are refused. Rejects serving files outside it."""
    static = tmp_path / "static"
    shutil.copytree(PHONE, static)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.js").write_text("secret")
    (static / "link.html").symlink_to(static / "index.html")
    (static / "out").symlink_to(outside)
    (static / "secret.js").symlink_to(outside / "secret.js")
    (static / "two words.js").write_text("spaced")
    _, port, _ = service(static_dir=static)
    for path in (
        "/../outside/secret.js",
        "/%2e%2e/outside/secret.js",
        "/%2E%2E%2Foutside%2Fsecret.js",
        "/.%2e/outside/secret.js",
        "/./index.html",
        "/link.html",
        "/out/secret.js",
        "/secret.js",
        "/index.html%00",
        "/%FF.js",
    ):
        status, _, data = request(port, "GET", path)
        assert status == 404, path
        assert b"secret" not in data
    assert request(port, "GET", "/index.html")[0] == 200
    assert request(port, "GET", "/two%20words.js")[2] == b"spaced"


def test_one_log_line_per_request_without_bodies_or_queries(service):
    """Each request logs method, path, status and login once, and never the
    body or the query, which carries shared text. Rejects logging content."""
    _, port, lines = service()
    put(port, ID, b"private words", "text/plain")
    request(port, "GET", "/share?text=private%20words")
    request(port, "GET", "/readyz", login=None)
    request(port, "GET", "/", login="other@example.com")
    assert lines == [
        f"PUT /items/{ID} 201 {LOGIN}",
        f"GET /share 200 {LOGIN}",
        "GET /readyz 200 -",
        "GET / 403 other@example.com",
    ]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_tray_serve_transcribes_new_audio_and_stops_on_sigterm(
    tmp_path, env, make_stub
):
    """tray serve warns about an empty allowlist only when it is empty, takes
    an upload, wakes the worker to transcribe it, serves the packaged phone
    app with the configuration's settings, and exits 0 on SIGTERM. Rejects a
    service that needs a restart to transcribe or dies uncleanly."""
    port = free_port()
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        f'listen = "127.0.0.1:{port}"\n'
        f"allowed_logins = [{json.dumps(LOGIN)}]\n"
        f"transcriber = {json.dumps(str(make_stub()))}\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "tray", "serve"],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert "serving on 127.0.0.1 port" in process.stderr.readline()
        assert put(port, ID, AUDIO)[0] == 201
        deadline = time.monotonic() + 20
        while True:
            row = json.loads(request(port, "GET", "/items")[2])["items"][0]
            if row["transcript"] == "done":
                break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert (
            row["first_line"]
            == "Remember to file the tray note. It goes to the arc journal."
        )
        app = files("tray").joinpath("phone", "index.html").read_bytes()
        assert request(port, "GET", "/")[::2] == (200, app)
        settings = json.loads(request(port, "GET", "/settings")[2])
        assert (settings["bitrate"], settings["destinations"]) == (
            24000,
            ["arc", "karst"],
        )
        process.send_signal(signal.SIGTERM)
        _, stderr = process.communicate(timeout=30)
    finally:
        process.kill()
    assert process.returncode == 0
    assert "allowed_logins is empty" not in stderr
    assert stderr.rstrip().endswith("tray: stopped")


def test_tray_serve_warns_about_an_empty_allowlist(tmp_path, env):
    """With no allowed logins tray serve says so on start and still answers
    /readyz. Rejects a silently locked service."""
    port = free_port()
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f'listen = "127.0.0.1:{port}"\n')
    process = subprocess.Popen(
        [sys.executable, "-m", "tray", "serve"],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert "allowed_logins is empty" in process.stderr.readline()
        process.stderr.readline()
        assert request(port, "GET", "/readyz", login=None)[0] == 200
        assert request(port, "GET", "/items")[0] == 403
        process.send_signal(signal.SIGINT)
        process.communicate(timeout=30)
    finally:
        process.kill()
    assert process.returncode == 0
