"""The client gate: with min_client set, the service refuses the phone app's
requests that name an older build in Tray-Client, on the routes whose
answers the app reads, and never its uploads, its blobs, its event stream
or its own files."""

import json
import signal
import subprocess
import sys
import threading

import pytest
from notes import AUDIO, digest
from test_events import Stream
from test_service import ID, PHONE, free_port, manifest, put_note, request

from tray.config import defaults
from tray.service import Server
from tray.store import Store

SERVICE = "2026.11.12a0.dev5+g" + "5" * 40
MIN = "2026.11.11"
OLDER = ["2026.11.10", "2026.11.11a0.dev7+g" + "7" * 40, "2026.11.10.3"]
TAKEN = [MIN, "2026.11.11.1", "2026.11.12a0.dev2+g" + "2" * 40 + ".dirty", SERVICE]
DEVICE = "d" * 32
REFUSED = {
    "schema": "tray-client-refused/1",
    "min_client": MIN,
    "version": SERVICE,
}


@pytest.fixture
def gate(tmp_path):
    """Start a server running SERVICE with min_client as given; return its
    port, after storing a note this phone sent under ID."""
    servers = []

    def start(min_client):
        server = Server(
            ("127.0.0.1", 0),
            Store(tmp_path / f"data-{len(servers)}"),
            ["user@example.com"],
            static_dir=PHONE,
            log=lambda line: None,
            config={**defaults(), "min_client": min_client},
            version=SERVICE,
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        port = server.server_address[1]
        note = manifest("from the phone", schema="tray-note/2", device=DEVICE)
        assert put_note(port, ID, note)[0] == 201
        return port

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def json_body(value):
    return json.dumps(value).encode(), [("Content-Type", "application/json")]


def gated():
    """Each route the gate guards, as (method, path, body, headers)."""
    device, typed = json_body({"schema": "tray-device/1", "device": DEVICE})
    add, _ = json_body({"schema": "tray-hint/1", "hint": "garden"})
    remove, _ = json_body({"schema": "tray-hint/1", "hint": "garden"})
    return [
        ("GET", "/items", None, []),
        ("GET", "/items?recent=5&state=open", None, []),
        ("GET", f"/items/{ID}", None, []),
        ("GET", "/settings", None, []),
        ("POST", "/hints/add", add, typed),
        ("POST", "/hints/remove", remove, typed),
        ("POST", f"/items/{ID}/discard", device, typed),
        ("POST", f"/items/{ID}/restore", device, typed),
    ]


def ask(port, route, client):
    method, path, body, headers = route
    named = [] if client is None else [("Tray-Client", client)]
    status, _, data = request(port, method, path, body, headers + named)
    return status, json.loads(data)


def test_without_min_client_no_build_is_refused(gate):
    """With min_client unset, a request on any gated route is answered
    whatever its Tray-Client names: an old build, a malformed one, or two.
    Rejects a gate that is on by default."""
    port = gate(None)
    for client in ["2020.1.1", "not a version", None]:
        for route in gated():
            status, answer = ask(port, route, client)
            assert status == 200, (route[:2], client, answer)
    method, path, _, _ = gated()[0]
    status, _, _ = request(
        port, method, path, headers=[("Tray-Client", "2020.1.1")] * 2
    )
    assert status == 200


def test_an_older_build_is_refused_on_each_gated_route_with_a_typed_answer(gate):
    """With min_client set, a request on a gated route naming an older
    build, one that is not a tray version, or two builds is 426 with a
    tray-client-refused/1 answer naming min_client and the service's
    version, and changes nothing; the same requests naming min_client
    itself, a newer build, one that differs only by .dirty, or no build at
    all are answered. Rejects a gate that compares builds as text, one
    that leaves a route open, one that refuses scripts that name no build,
    and an untyped refusal."""
    port = gate(MIN)
    for client in [*OLDER, "not a version"]:
        for route in gated():
            status, answer = ask(port, route, client)
            assert status == 426, (route[:2], client, answer)
            assert {**answer, "error": None} == {**REFUSED, "error": None}
            assert MIN in answer["error"]
    status, _, data = request(
        port, "GET", "/settings", headers=[("Tray-Client", MIN)] * 2
    )
    assert (status, json.loads(data)["schema"]) == (426, REFUSED["schema"])
    hints = ask(port, ("GET", "/settings", None, []), None)[1]["hints"]
    assert hints == ["arc", "karst"]
    assert ask(port, ("GET", f"/items/{ID}", None, []), None)[1]["state"] == "open"
    for client in [*TAKEN, None]:
        for route in gated():
            status, answer = ask(port, route, client)
            assert status == 200, (route[:2], client, answer)


def test_an_older_build_still_uploads_and_gets_blobs_events_and_the_app(gate):
    """With min_client set, an older build's upload is stored, its blob
    PUT, HEAD and GET answered and its note taken, as tray-note/1 and
    tray-note/2 alike, and it gets the event stream, /readyz and the app's
    files, which it needs to update itself. Rejects a gate on the uploads,
    which would lose what an older app queued, and one on what a stale page
    updates from."""
    port = gate(MIN)
    old = [("Tray-Client", OLDER[0])]
    hex = digest(AUDIO)
    typed = [("Content-Type", "audio/webm")]
    assert request(port, "PUT", f"/blobs/{hex}", AUDIO, typed + old)[0] == 201
    assert request(port, "HEAD", f"/blobs/{hex}", headers=old)[0] == 200
    status, _, data = request(port, "GET", f"/blobs/{hex}", headers=old)
    assert (status, data) == (200, AUDIO)
    first = manifest(audio=[AUDIO])
    second = manifest("named", schema="tray-note/2", device=DEVICE)
    for id, note in [
        ("20261111T120000Z-a1b2", first),
        ("20261111T120100Z-c3d4", second),
    ]:
        body, headers = (
            json.dumps(note).encode(),
            [("Content-Type", "application/json")],
        )
        status, _, data = request(port, "PUT", f"/items/{id}", body, headers + old)
        assert status == 201, data
    for path in ["/readyz", "/", "/index.html", "/app.js"]:
        assert request(port, "GET", path, headers=old)[0] == 200, path
    stream = Stream(port, headers=old)
    try:
        assert stream.status == 200
        assert stream.next(5)["version"] == SERVICE
    finally:
        stream.close()


def test_tray_serve_warns_when_min_client_is_newer_than_itself(tmp_path, env):
    """tray serve with a min_client newer than the build it runs says on
    start that every copy of the app is refused. Rejects a minimum set past
    every build the service can serve, left to be found on the phone."""
    port = free_port()
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(
        f'listen = "127.0.0.1:{port}"\n'
        'allowed_logins = ["user@example.com"]\n'
        'min_client = "9999.12.31"\n'
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "tray", "serve"],
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        line = process.stderr.readline()
        assert "min_client 9999.12.31 is newer than this build" in line
        assert "serving on" in process.stderr.readline()
        assert request(port, "GET", "/readyz", login=None)[0] == 200
        process.send_signal(signal.SIGINT)
        process.communicate(timeout=30)
    finally:
        process.kill()
