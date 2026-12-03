import gzip
import html
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from notes import AUDIO, digest, png

from tray._version import app_build, build_order, version
from tray.config import defaults
from tray.service import Server, app_files, default_static_dir
from tray.store import Store

LOGIN = "user@example.com"
ID = "20261108T120000Z-a1b2"
OTHER = "20261108T120500Z-c3d4"
PHONE = Path(__file__).parent / "fixtures" / "phone"
RECENT_KEYS = [
    "id",
    "created",
    "source",
    "device",
    "hint",
    "state",
    "targets",
    "discarded_by",
    "note",
    "purged",
    "first_line",
    "parts",
]
RECENT_PART_KEYS = [
    "kind",
    "blob",
    "type",
    "size",
    "duration",
    "width",
    "height",
    "transcript",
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


def put_blob(port, data, media="audio/webm;codecs=opus", hex=None, **kwargs):
    headers = [("Content-Type", media)]
    path = f"/blobs/{hex or digest(data)}"
    status, _, answer = request(port, "PUT", path, data, headers, **kwargs)
    return status, json.loads(answer)


def manifest(text="", audio=(), images=(), **fields):
    parts = [
        {"kind": "audio", "blob": f"sha256:{digest(data)}", "type": "audio/webm"}
        for data in audio
    ] + [
        {"kind": "image", "blob": f"sha256:{digest(data)}", "type": "image/png"}
        for data in images
    ]
    return {
        "schema": "tray-note/1",
        "source": "phone",
        "text": text,
        "parts": parts,
        **fields,
    }


def put_note(port, id, value, media="application/json", **kwargs):
    body = value if isinstance(value, bytes) else json.dumps(value).encode()
    headers = [("Content-Type", media)]
    status, _, data = request(port, "PUT", f"/items/{id}", body, headers, **kwargs)
    return status, json.loads(data)


def put(port, id, text="", audio=(), images=(), **fields):
    """Upload the blobs, then the note; return the note's status and answer."""
    for data in audio:
        assert put_blob(port, data)[0] in (200, 201)
    for data in images:
        assert put_blob(port, data, "image/png")[0] in (200, 201)
    return put_note(port, id, manifest(text, audio, images, **fields))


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
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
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
    ("GET", f"/blobs/{digest(AUDIO)}"),
    ("HEAD", f"/blobs/{digest(AUDIO)}"),
    ("PUT", f"/blobs/{digest(AUDIO)}"),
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
        extra = [("Content-Type", "audio/webm")]
        status, response, data = request(
            port, method, path, body, headers + (extra if body else []), login=None
        )
        assert (method, path, status) == (method, path, 403)
        assert method == "HEAD" or json.loads(data)["error"]
        assert response["Cache-Control"] == "no-store"
    assert not store.root.exists()
    status, response, data = request(port, "GET", "/readyz", login=None)
    assert (status, data) == (200, b"ready\n")
    assert response["X-Content-Type-Options"] == "nosniff"


def test_a_repeat_is_idempotent_and_a_different_manifest_conflicts(service):
    """The same ID and manifest again give 200 and the identical receipt; a
    different manifest is 409 and the stored note stays byte-identical.
    Rejects last-writer-wins."""
    store, port, _ = service()
    status, first = put(port, ID, audio=[AUDIO], hint="arc")
    assert status == 201
    assert first == {
        "schema": "tray-receipt/3",
        "id": ID,
        "digest": first["digest"],
        "state": "open",
    }
    stored = store.item_path(ID).read_bytes()
    assert put(port, ID, audio=[AUDIO], hint="arc") == (200, first)
    status, error = put(port, ID, audio=[AUDIO], hint="karst")
    assert status == 409 and "different manifest" in error["error"]
    assert put(port, ID, "other text")[0] == 409
    assert store.item_path(ID).read_bytes() == stored


def test_routes_take_only_a_full_id_not_its_tail(service):
    """Every route naming a note takes its full ID: its bare tail is 404 in a
    path and 400 as before=, though a note has that tail. Rejects a service
    that resolves the tail the command line and Emacs take."""
    _, port, _ = service()
    assert put(port, ID, "buy oat milk")[0] == 201
    tail = ID[-4:]
    assert request(port, "GET", f"/items/{tail}")[0] == 404
    assert request(port, "POST", f"/items/{tail}/discard")[0] == 404
    assert put_note(port, tail, manifest("other"))[0] == 404
    assert request(port, "GET", f"/items?recent=5&before={tail}")[0] == 400
    assert request(port, "GET", f"/items/{ID}")[0] == 200


def test_a_manifest_with_a_missing_blob_is_422_until_the_blobs_arrive(service):
    """A manifest naming blobs the service lacks answers 422 with each
    missing digest and stores nothing; after the blobs arrive the same
    manifest is 201, the same manifest again returns the stored receipt,
    and a changed manifest under that ID is 409. Rejects a note stored
    before its media, or a missing blob reported as a plain error."""
    store, port, _ = service()
    photo = png()
    wanted = manifest("look", [AUDIO], [photo])
    assert put_blob(port, photo, "image/png")[0] == 201
    status, answer = put_note(port, ID, wanted)
    assert status == 422
    assert answer["missing"] == [f"sha256:{digest(AUDIO)}"] and answer["error"]
    assert store.scan() == []
    assert put_blob(port, AUDIO)[0] == 201
    status, first = put_note(port, ID, wanted)
    assert status == 201
    assert put_note(port, ID, wanted) == (200, first)
    status, _ = put_note(port, ID, {**wanted, "text": "look again"})
    assert status == 409
    [audio, image] = store.get(ID).parts
    assert (audio.kind, image.kind, image.width, image.height) == (
        "audio",
        "image",
        3,
        2,
    )


def unusable(store, how):
    """Leave STORE in a state the service cannot use, as HOW names it."""
    if how == "version":
        (store.root / "version").write_text("tray-store/3\n")
    elif how == "root":
        store.root.chmod(0o755)
    else:
        elsewhere = store.root.parent / "elsewhere"
        (store.root / "items").rename(elsewhere)
        (store.root / "items").symlink_to(elsewhere)


def repair(store, how):
    if how == "version":
        (store.root / "version").write_text("tray-store/2\n")
    elif how == "root":
        store.root.chmod(0o700)
    else:
        (store.root / "items").unlink()
        (store.root.parent / "elsewhere").rename(store.root / "items")


@pytest.mark.parametrize("how", ["version", "root", "symlink"])
def test_a_store_the_service_cannot_use_is_503_and_the_note_still_goes(service, how):
    """While the store is unusable, another version, a root open to others
    or a symlink inside, every write answers 503 with an error that names
    no path, and logs the cause, as does every read of a store of another
    version or root; a malformed note or blob is still 400, and once the
    store is repaired the same note is 201. Rejects the service's own fault answered as a 400, which the phone
    reads as the note refused for good."""
    store, port, lines = service()
    photo = png()
    assert put(port, OTHER, "held")[0] == 201
    unusable(store, how)
    status, answer = put(port, ID, "buy oat milk")
    assert (status, answer) == (503, {"error": "the store is unavailable"})
    assert put_blob(port, photo, "image/png") == (503, answer)
    hint = json.dumps({"schema": "tray-hint/1", "hint": "arc"}).encode()
    headers = [("Content-Type", "application/json")]
    assert request(port, "POST", "/hints/add", hint, headers)[0] == 503
    if how != "symlink":
        for path in ("/items", f"/items/{OTHER}", "/settings"):
            assert request(port, "GET", path)[0] == 503, path
        assert request(port, "HEAD", f"/blobs/{digest(photo)}")[0] == 503
    assert any(line.startswith("error: ") and str(store.root) in line for line in lines)
    assert f"PUT /items/{ID} 503 {LOGIN}" in lines

    assert put_note(port, ID, {**manifest("x"), "source": "cli"})[0] == 400
    assert put_blob(port, photo, "image/png", hex="0" * 64)[0] == 400

    repair(store, how)
    assert put(port, ID, "buy oat milk")[0] == 201


def test_a_damaged_note_under_the_id_is_500_not_a_refusal(service):
    """A note file the store cannot read under the ID a manifest names is
    the service's fault: 500, and the file is left as it was. Rejects a
    damaged store answered as a malformed manifest."""
    store, port, _ = service()
    assert put(port, OTHER, "held")[0] == 201
    damaged = store.root / "items" / f"{ID}.md"
    damaged.write_text("not a note\n")
    assert put(port, ID, "buy oat milk") == (500, {"error": "internal error"})
    assert damaged.read_text() == "not a note\n"


def test_a_blob_is_verified_and_stored_once(service, tmp_path):
    """PUT /blobs/<hex> refuses bytes that do not match the digest with 400,
    a type outside the list or bytes that are not the type named with 415,
    and writes nothing for any of them; the same bytes again give 200 and
    the same receipt; HEAD says whether a blob is held and GET serves its
    exact bytes and type. Rejects storing unverified or mislabelled bytes."""
    store, port, _ = service()
    status, answer = put_blob(port, AUDIO, hex="0" * 64)
    assert status == 400 and "digest" in answer["error"]
    for media, data in (
        ("application/pdf", b"%PDF-1.7"),
        ("audio/aac", AUDIO),
        ("image/png", AUDIO),
        ("audio/ogg", AUDIO),
        ("", AUDIO),
    ):
        assert put_blob(port, data, media)[0] == 415, media
    assert files_under(tmp_path / "data" / "blobs") == []
    assert request(port, "HEAD", f"/blobs/{digest(AUDIO)}")[0] == 404

    status, first = put_blob(port, AUDIO)
    assert (status, first) == (
        201,
        {
            "schema": "tray-blob/1",
            "blob": f"sha256:{digest(AUDIO)}",
            "type": "audio/webm",
            "size": len(AUDIO),
        },
    )
    assert put_blob(port, AUDIO, "audio/webm") == (200, first)
    assert files_under(tmp_path / "data" / "blobs") == [
        str(tmp_path / "data" / "blobs" / f"{digest(AUDIO)}.webm")
    ]
    status, response, data = request(port, "HEAD", f"/blobs/{digest(AUDIO)}")
    assert (status, data, response["Content-Length"]) == (200, b"", str(len(AUDIO)))
    status, response, data = request(port, "GET", f"/blobs/{digest(AUDIO)}")
    assert (status, data, response["Content-Type"]) == (200, AUDIO, "audio/webm")
    assert "immutable" in response["Cache-Control"]
    for path in (f"/blobs/{digest(AUDIO).upper()}", "/blobs/x", f"/blobs/{'0' * 64}"):
        assert request(port, "GET", path)[0] == 404, path
    assert store.blob_path(digest(AUDIO)).read_bytes() == AUDIO


def test_a_connection_closed_mid_body_stores_nothing(service, tmp_path):
    """A client that disconnects before sending Content-Length bytes of a
    blob leaves no blob and no temp file, even when the digest matches what
    did arrive. Rejects partial media."""
    _, port, lines = service()
    sent = AUDIO[:300]
    head = (
        f"PUT /blobs/{digest(sent)} HTTP/1.1\r\nHost: 127.0.0.1\r\n"
        f"Tailscale-User-Login: {LOGIN}\r\nContent-Type: audio/webm\r\n"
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
    assert lines == [f"PUT /blobs/{digest(sent)} aborted {LOGIN}"]
    assert files_under(tmp_path / "data") == []


def test_stored_media_is_byte_identical(service):
    """A blob holds exactly the uploaded bytes under their digest and the
    note's part names it. Rejects any re-encoding or newline translation."""
    store, port, _ = service()
    audio = AUDIO + os.urandom(256 * 1024)
    assert put(port, ID, audio=[audio])[0] == 201
    assert store.blob_path(digest(audio)).read_bytes() == audio
    item = store.get(ID)
    [part] = item.parts
    assert (item.source, part.blob, part.size, item.body) == (
        "phone",
        f"sha256:{digest(audio)}",
        len(audio),
        "",
    )


def test_manifest_rules(service):
    """A note is application/json in UTF-8 holding a tray-note/1 manifest
    whose source is phone; anything else is refused and stores nothing. The
    hint keeps non-ASCII text, the text is stored as sent, created is
    applied, and without it the note is created at the time its ID encodes.
    Rejects unvalidated intake and notes the service claims for Emacs or
    the CLI."""
    store, port, _ = service()
    text = "Ligar para o médico às 9 → amanhã\n"
    good = manifest(text, hint="été → karst")
    body = json.dumps(good).encode()
    for media in ("text/plain", "application/json; charset=latin-1", ""):
        assert put_note(port, ID, body, media)[0] == 415, media
    for bad in (
        b"{not json",
        b"\xff\xfe",
        {**good, "source": "cli"},
        {**good, "schema": "tray-note/3"},
        {**good, "created": "2026-11-08T12:00:00+00:00"},
        {**good, "text": " ", "parts": []},
        {**good, "parts": [{"kind": "audio", "type": "audio/webm", "blob": "x"}]},
        [good],
    ):
        assert put_note(port, ID, bad)[0] == 400, bad
    assert store.scan() == []

    status, _ = put_note(port, ID, good)
    assert status == 201
    item = store.get(ID)
    assert (item.source, item.hint, item.body) == ("phone", "été → karst", text)
    assert item.created == datetime(2026, 11, 8, 12, 0, 0, tzinfo=UTC)
    assert put(port, OTHER, audio=[AUDIO], created="2026-11-08T12:04:59.250Z")[0] == 201
    assert store.get(OTHER).created == datetime(2026, 11, 8, 12, 4, 59, tzinfo=UTC)


def test_intake_size_and_framing_rules(service):
    """Content-Length is required, chunked bodies are refused, a blob over
    64 MiB and a manifest over 1 MiB are refused before they are read, and
    an invalid ID or digest is 404. Rejects unbounded or unframed uploads."""
    _, port, _ = service()
    blob = [("Content-Type", "audio/webm")]
    path = f"/blobs/{digest(AUDIO)}"
    assert request(port, "PUT", path, None, blob)[0] == 411
    chunked = blob + [("Transfer-Encoding", "chunked")]
    assert request(port, "PUT", path, b"0\r\n\r\n", chunked)[0] == 411
    huge = blob + [("Content-Length", str(64 * 1024 * 1024 + 1))]
    assert request(port, "PUT", path, None, huge)[0] == 413
    note = [
        ("Content-Type", "application/json"),
        ("Content-Length", str(1024 * 1024 + 1)),
    ]
    assert request(port, "PUT", f"/items/{ID}", None, note)[0] == 413
    for target in (
        "/items/20261399T000000Z-aaaa",
        "/items/x",
        "/elsewhere",
        "/blobs/xyz",
    ):
        assert request(port, "PUT", target, AUDIO, blob)[0] == 404, target


def test_recent_items_are_newest_first_without_text_or_paths(service, tmp_path):
    """GET /items?recent=N gives the N newest notes with exactly the listed
    keys, each part with its kind, digest, type, size and transcript state,
    and no text, transcript text, file path or blob path. Rejects leaking
    the store layout or whole texts to the phone."""
    store, port, _ = service()
    ids = [f"20261108T12000{n}Z-aaaa" for n in range(5)]
    for n, id in enumerate(ids):
        put(port, id, f"\n  line {n}  \nsecret rest {n}\n")
    store.triage(ids[3], state="filed", targets=["arc:tray::x.md"], note="filed it")
    put(port, OTHER, audio=[AUDIO], images=[png()])
    store.set_transcript(digest(AUDIO), "spoken words\nsecret spoken rest\n")
    status, response, data = request(port, "GET", "/items?recent=3")
    assert (status, response["Cache-Control"]) == (200, "no-store")
    recent = json.loads(data)
    assert list(recent) == ["schema", "states", "open", "items"]
    assert recent["schema"] == "tray-recent/6"
    assert [row["id"] for row in recent["items"]] == [OTHER, ids[4], ids[3]]
    assert all(list(row) == RECENT_KEYS for row in recent["items"])
    assert recent["items"][2] == {
        "id": ids[3],
        "created": "2026-11-08T12:00:03Z",
        "source": "phone",
        "device": None,
        "hint": None,
        "state": "filed",
        "targets": ["arc:tray::x.md"],
        "discarded_by": None,
        "note": "filed it",
        "purged": None,
        "first_line": "line 3",
        "parts": [],
    }
    voice = recent["items"][0]
    assert voice["first_line"] == "spoken words"
    assert [list(part) for part in voice["parts"]] == [RECENT_PART_KEYS] * 2
    assert voice["parts"][0] == {
        "kind": "audio",
        "blob": f"sha256:{digest(AUDIO)}",
        "type": "audio/webm",
        "size": len(AUDIO),
        "duration": None,
        "width": None,
        "height": None,
        "transcript": "done",
    }
    assert (voice["parts"][1]["width"], voice["parts"][1]["height"]) == (3, 2)
    assert "secret" not in data.decode() and str(tmp_path) not in data.decode()
    everything = json.loads(request(port, "GET", "/items")[2])["items"]
    assert len(everything) == 6
    for bad in ("0", "101", "x", "5&recent=6", ""):
        assert request(port, "GET", f"/items?recent={bad}")[0] == 400, bad


def test_settings_give_the_phone_its_bitrate_and_hints(service):
    """GET /settings answers the configured bitrate, the hint labels, as
    hints and as destinations, Undo window and hold to discard, and the
    service's build, never cached, and only to an allowed login. Rejects a
    phone that records at a rate of its own, offers hints the service does
    not hold, times Undo and the hold by constants of its own, or cannot
    tell which tray serves it."""
    config = {
        **defaults(),
        "bitrate": 16000,
        "hints": ["arc", "été"],
        "undo_seconds": 5,
        "discard_hold_ms": 2000,
    }
    _, port, _ = service(config=config)
    status, response, data = request(port, "GET", "/settings")
    assert (status, response["Cache-Control"]) == (200, "no-store")
    assert response["Content-Type"] == "application/json"
    assert json.loads(data) == {
        "schema": "tray-phone-settings/6",
        "bitrate": 16000,
        "hints": ["arc", "été"],
        "destinations": ["arc", "été"],
        "hints_revision": 0,
        "undo_seconds": 5,
        "discard_hold_ms": 2000,
        "version": app_build(version(), app_files(PHONE)),
    }
    assert request(port, "GET", "/settings", login=None)[0] == 403
    _, plain, _ = service()
    assert json.loads(request(plain, "GET", "/settings")[2])["bitrate"] == 24000


def test_recent_counts_the_open_notes_of_the_whole_store(service):
    """GET /items counts the store's open notes, whatever page, states and
    before it is asked for, so a phone holding one page of the list can say
    how many notes wait; an archived note does not. Rejects a count of the
    page's rows, of the states asked for, of every note, or of every
    untriaged one."""
    store, port, _ = service()
    ids = [f"20261108T12000{n}Z-aaaa" for n in range(6)]
    for n, id in enumerate(ids):
        put(port, id, f"note {n}")
    store.triage(ids[1], state="filed", targets=["arc:tray::x.md"])
    store.triage(ids[4], state="done")
    store.archive(ids[3])
    expected = sum(item.state == "open" for item in store.scan())
    assert expected == 3
    for query in (
        "recent=2",
        "recent=100",
        "recent=1&state=filed",
        "recent=1&state=archived",
        f"recent=2&before={ids[2]}",
        "recent=5&state=open",
    ):
        answer = json.loads(request(port, "GET", f"/items?{query}")[2])
        assert answer["open"] == expected, query


def test_settings_carry_the_instance_label_only_when_set(service):
    """GET /settings passes instance_label to the phone when the config sets
    one, and leaves the key out when it does not, so only a test copy shows
    a band. Rejects a label the phone never learns, and a null or empty
    label that a real service would send."""
    label = "Test copy: notes here are not kept"
    _, port, _ = service(config={**defaults(), "instance_label": label})
    settings = json.loads(request(port, "GET", "/settings")[2])
    assert settings["schema"] == "tray-phone-settings/6"
    assert settings["instance_label"] == label
    _, plain, _ = service()
    assert "instance_label" not in json.loads(request(plain, "GET", "/settings")[2])


def test_the_app_is_named_for_the_instance_in_its_manifest_and_title(service):
    """The manifest and the page's title name the app Tray, and Tray with the
    instance's label after it when the configuration sets one, escaped for
    each file; the manifest's ETag follows the name. Rejects a test copy
    that installs on the phone under the stable copy's name, a label that
    breaks the page or the manifest, and a manifest cached under one label
    revalidated under another of the same length."""
    tags = {}
    for label, name in (
        (None, "Tray"),
        ("dev", "Tray dev"),
        ("ops", "Tray ops"),
        ('<b> & "c"', 'Tray <b> & "c"'),
    ):
        config = {**defaults(), "instance_label": label}
        _, port, _ = service(static_dir=default_static_dir(), config=config)
        status, response, data = request(port, "GET", "/manifest.webmanifest")
        manifest = json.loads(data)
        assert status == 200
        assert (manifest["name"], manifest["short_name"]) == (name, name)
        tags[label] = response["ETag"]
        [title] = re.findall(
            r"<title>(.*)</title>", request(port, "GET", "/")[2].decode()
        )
        assert html.unescape(title) == name
        assert "<b>" not in title
    assert tags["dev"] != tags["ops"]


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
def test_the_screen_module_font_and_licence_get_their_types(
    service, screen_module, name, media
):
    """The screen module, the typeface and its licence are served with
    their own content types: application/wasm, which WebAssembly streaming
    needs, font/woff2 and text/plain. Rejects application/octet-stream,
    which nosniff then keeps a browser from using."""
    app = Path(__file__).parents[1] / "src" / "tray" / "phone"
    _, port, _ = service(static_dir=app)
    status, response, data = request(port, "GET", f"/{name}")
    assert (status, response["Content-Type"]) == (200, media)
    assert data == (app / name).read_bytes()


def test_every_app_file_names_the_version_and_the_page_and_worker_hold_it(
    service, tmp_path
):
    """Every file of the app is served with the service's version in
    Tray-Version, 304s included; index.html and sw.js hold it in place of
    their mark, so the worker's bytes differ from one build to the next;
    and an ETag of one build is not another's. Rejects a worker the
    browser sees as unchanged across a deploy, and a cached copy of an old
    build revalidated as current."""
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text(
        '<meta name="tray-version" content="__TRAY_VERSION__">'
    )
    (static / "sw.js").write_text('const VERSION = "__TRAY_VERSION__";')
    (static / "app.js").write_text('"__TRAY_VERSION__" stays as it is')
    builds = ["2026.11.10a0.dev3+g" + "a" * 40, "2026.11.10a0.dev4+g" + "b" * 40]
    config = {**defaults(), "hints": []}
    tags = {}
    for build in builds:
        store = Store(tmp_path / build)
        server = Server(
            ("127.0.0.1", 0),
            store,
            [LOGIN],
            static_dir=static,
            log=lambda line: None,
            config=config,
            version=build,
        )
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            port = server.server_address[1]
            for path, body in (
                ("/", f'<meta name="tray-version" content="{build}">'),
                ("/sw.js", f'const VERSION = "{build}";'),
                ("/app.js", '"__TRAY_VERSION__" stays as it is'),
            ):
                status, response, data = request(port, "GET", path)
                assert (status, data.decode()) == (200, body), path
                assert response["Tray-Version"] == build
                tags[build, path] = response["ETag"]
                known = [("If-None-Match", response["ETag"])]
                status, again, _ = request(port, "GET", path, headers=known)
                assert (status, again["Tray-Version"]) == (304, build)
            settings = json.loads(request(port, "GET", "/settings")[2])
            assert settings["version"] == build
        finally:
            server.shutdown()
            server.server_close()
    for path in ("/", "/sw.js", "/app.js"):
        assert tags[builds[0], path] != tags[builds[1], path], path


def test_a_dirty_version_names_each_state_of_the_app_a_build_of_its_own(tmp_path):
    """A service whose version is .dirty names a build of the app's files:
    the version and a digest of them, in Tray-Version, the page, the worker,
    GET /settings and /events. Two trees that differ in any served file,
    stamped or not, nested too and of the same length, are two builds; the same tree named
    again is the same build, ordered as the version; a hidden file is not
    served and counts for nothing; and a clean version is the build as it
    is. Rejects one build for every state of a tree with uncommitted
    changes, so that a deploy of another edit never reaches an open app,
    and a build that changes with nothing the app serves."""
    dirty = "2026.11.10a0.dev3+g" + "a" * 40 + ".dirty"
    static = tmp_path / "static"
    (static / "fonts").mkdir(parents=True)
    (static / "index.html").write_text(
        '<meta name="tray-version" content="__TRAY_VERSION__">'
    )
    (static / "sw.js").write_text('const VERSION = "__TRAY_VERSION__"; // 1')
    (static / "app.js").write_text("first edit")
    (static / "fonts" / "face.woff2").write_bytes(b"face")
    config = {**defaults(), "hints": []}

    def named(version):
        server = Server(
            ("127.0.0.1", 0),
            Store(tmp_path / "data"),
            [LOGIN],
            static_dir=static,
            log=lambda line: None,
            config=config,
            version=version,
        )
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        try:
            port = server.server_address[1]
            build = request(port, "GET", "/app.js")[1]["Tray-Version"]
            assert request(port, "GET", "/")[2].decode() == (
                f'<meta name="tray-version" content="{build}">'
            )
            assert (
                f'const VERSION = "{build}";'
                in request(port, "GET", "/sw.js")[2].decode()
            )
            assert json.loads(request(port, "GET", "/settings")[2])["version"] == build
            stream = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            stream.request("GET", "/events", headers={"Tailscale-User-Login": LOGIN})
            hello = stream.getresponse().readline().decode()
            stream.close()
            assert json.loads(hello.removeprefix("data: "))["version"] == build
            return build
        finally:
            server.shutdown()
            server.server_close()

    first = named(dirty)
    assert re.fullmatch(re.escape(dirty) + r"\.[0-9a-f]{12}", first)
    assert build_order(first) == build_order(dirty)
    assert named(dirty) == first
    (static / ".hidden").write_text("not served")
    assert named(dirty) == first
    builds = {first}
    for path, data in (
        ("app.js", "other edit"),
        ("fonts/face.woff2", "FACE"),
        ("sw.js", 'const VERSION = "__TRAY_VERSION__"; // 2'),
    ):
        (static / path).write_text(data)
        builds.add(named(dirty))
    assert len(builds) == 4
    clean = "2026.11.10a0.dev3+g" + "a" * 40
    assert named(clean) == clean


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
    put(port, ID, "private words", audio=[AUDIO])
    request(port, "GET", "/share?text=private%20words")
    request(port, "GET", "/readyz", login=None)
    request(port, "GET", "/", login="other@example.com")
    assert lines == [
        f"PUT /blobs/{digest(AUDIO)} 201 {LOGIN}",
        f"PUT /items/{ID} 201 {LOGIN}",
        f"GET /share 200 {LOGIN}",
        "GET /readyz 200 -",
        "GET / 403 other@example.com",
    ]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_tray_serve_refuses_a_tray_store_1_data_dir(tmp_path, env):
    """tray serve on a data directory laid out as tray-store/1 exits 1 on
    start with a message naming the migration, and never listens. Rejects a
    service answering from a store it cannot read."""
    port = free_port()
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f'listen = "127.0.0.1:{port}"\nallowed_logins = ["x@y"]\n')
    data_dir = tmp_path / "ai" / "tray"
    (data_dir / "audio").mkdir(parents=True)
    data_dir.chmod(0o700)
    result = subprocess.run(
        [sys.executable, "-m", "tray", "serve"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    assert "tray-store/1" in result.stderr and "migrate_store.py" in result.stderr
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def catches(pid, number):
    """Whether process pid has a handler installed for signal number."""
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("SigCgt:"):
            return bool(int(line.split()[1], 16) >> (number - 1) & 1)
    return False


def test_tray_serve_stops_under_a_stream_of_sigterm(tmp_path, env):
    """tray serve stops and logs "stopped" while SIGTERM arrives over and
    over from the moment it is caught: before the service starts waiting, as
    it enters the wait, during it and as it leaves. It exits 0, or by a
    SIGTERM that lands once it has stopped. Rejects a handler that takes a
    lock the main thread can hold as the signal lands: one such signal
    deadlocks the service, and a stream of them nests handlers until it
    dies without stopping."""
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f'listen = "127.0.0.1:{free_port()}"\nallowed_logins = ["x@y"]\n')
    process = subprocess.Popen(
        [sys.executable, "-m", "tray", "serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        while process.poll() is None and not catches(process.pid, signal.SIGTERM):
            pass
        deadline = time.monotonic() + 5
        while process.poll() is None and time.monotonic() < deadline:
            os.kill(process.pid, signal.SIGTERM)
        _, stderr = process.communicate(timeout=5)
    finally:
        process.kill()
        process.wait()
    assert "tray: stopped\n" in stderr and "Traceback" not in stderr, stderr
    assert process.returncode in (0, -signal.SIGTERM)


def test_static_files_go_gzipped_and_revalidate_for_a_round_trip(
    service, screen_module
):
    """A client that takes gzip gets the screen module and the scripts
    gzipped, decoding to the files' bytes, and the font as it is; sending an
    answer's ETag back gets 304 with no body, and the gzipped answer's ETag
    is not the plain one's. Rejects an uncompressed module on a slow link
    and a cached copy downloaded again whole."""
    app = Path(__file__).parents[1] / "src" / "tray" / "phone"
    _, port, _ = service(static_dir=app)
    gzipped = [("Accept-Encoding", "gzip, deflate")]
    for name, compressed in (
        ("tray.wasm", True),
        ("app.js", True),
        ("cantarell.woff2", False),
    ):
        status, response, data = request(port, "GET", f"/{name}", headers=gzipped)
        assert status == 200 and response["Vary"] == "Accept-Encoding"
        assert (response["Content-Encoding"] == "gzip") is compressed
        body = gzip.decompress(data) if compressed else data
        assert body == (app / name).read_bytes()
        assert not compressed or len(data) < len(body) / 2
        tag = [("If-None-Match", f'"x", {response["ETag"]}')]
        status, again, data = request(port, "GET", f"/{name}", headers=gzipped + tag)
        assert (status, data, again["ETag"]) == (304, b"", response["ETag"])
        status, _, _ = request(port, "GET", f"/{name}", headers=tag)
        assert (status == 304) is not compressed
    status, response, data = request(
        port, "GET", "/app.js", headers=[("Accept-Encoding", "gzip;q=0")]
    )
    assert "Content-Encoding" not in response and data == (app / "app.js").read_bytes()
