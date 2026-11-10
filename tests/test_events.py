"""The service's live routes: the event stream, one item, and older pages."""

import json
import socket
import threading
import time

import pytest
from notes import AUDIO, digest, note
from test_service import ID, LOGIN, put, request

from tray.item import id_time
from tray.service import Server
from tray.store import Store
from tray.transcribe import Transcriber, Worker

LATER = "20261108T121000Z-e5f6"
NEVER = 3600.0  # a watcher period no test waits out


class Stream:
    """A raw GET /events connection that reads its events and comments."""

    def __init__(self, port, login=LOGIN):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=10)
        login_line = f"Tailscale-User-Login: {login}\r\n" if login else ""
        self.socket.sendall(
            f"GET /events HTTP/1.1\r\nHost: x\r\n{login_line}\r\n".encode()
        )
        self.buffer = b""
        head = self._until(b"\r\n\r\n", time.monotonic() + 10)
        lines = head.decode().split("\r\n")
        self.status = int(lines[0].split()[1])
        self.headers = dict(line.split(": ", 1) for line in lines[1:] if line)

    def _until(self, mark, deadline):
        while mark not in self.buffer:
            room = deadline - time.monotonic()
            if room <= 0:
                raise TimeoutError
            self.socket.settimeout(room)
            try:
                chunk = self.socket.recv(4096)
            except TimeoutError:
                raise TimeoutError from None
            if not chunk:
                raise EOFError
            self.buffer += chunk
        block, self.buffer = self.buffer.split(mark, 1)
        return block

    def next(self, timeout):
        """The next block: {"comment": text} or the parsed data."""
        block = self._until(b"\n\n", time.monotonic() + timeout).decode()
        if block.startswith(":"):
            return {"comment": block[1:].strip()}
        [data] = [line[6:] for line in block.split("\n") if line.startswith("data: ")]
        return json.loads(data)

    def generation_after(self, seen, timeout):
        """The first generation other than SEEN within TIMEOUT seconds."""
        deadline = time.monotonic() + timeout
        while True:
            event = self.next(max(0.01, deadline - time.monotonic()))
            if event.get("generation", seen) != seen:
                return event["generation"]

    def ended(self, timeout):
        """Whether the server closes the stream within TIMEOUT seconds."""
        deadline = time.monotonic() + timeout
        try:
            while True:
                self.next(max(0.01, deadline - time.monotonic()))
        except EOFError:
            return True
        except TimeoutError:
            return False

    def close(self):
        self.socket.close()


@pytest.fixture
def server(tmp_path):
    """Start a Server on an ephemeral port, keyword arguments passed on."""
    servers = []

    def start(**options):
        made = Server(
            ("127.0.0.1", 0),
            Store(tmp_path / "data"),
            [LOGIN],
            log=lambda line: None,
            **options,
        )
        threading.Thread(target=made.serve_forever, daemon=True).start()
        servers.append(made)
        return made

    yield start
    for made in servers:
        made.shutdown()
        made.server_close()


def port_of(server):
    return server.server_address[1]


def test_the_stream_moves_with_the_services_own_writes(server, make_stub):
    """A client on /events gets the generation on connect, a new one at once
    after a PUT, and another once the service's transcription worker lands
    the transcript, with the watcher's period too long to have seen them.
    Rejects a stream that only says hello, and own writes left to the
    watcher."""
    s = server(watch_period=NEVER)
    stream = Stream(port_of(s))
    assert stream.status == 200
    assert stream.headers["Content-Type"] == "text/event-stream"
    assert stream.headers["Cache-Control"] == "no-store"
    hello = stream.next(5)
    assert list(hello) == ["schema", "generation", "version"]
    assert hello["schema"] == "tray-events/2"

    assert put(port_of(s), ID, "buy oat milk")[0] == 201
    after_put = stream.generation_after(hello["generation"], 2)

    assert put(port_of(s), LATER, audio=[AUDIO])[0] == 201
    after_audio = stream.generation_after(after_put, 2)
    worker = Worker(Transcriber(s.store, str(make_stub())), log=lambda _: None)
    worker.start()
    try:
        landed = stream.generation_after(after_audio, 20)
        while s.store.get(LATER).parts[0].transcript != "done":
            landed = stream.generation_after(landed, 20)
    finally:
        worker.stop()
    stream.close()


def test_the_stream_moves_with_other_processes_writes(server, tmp_path, tray, env):
    """A change made by another process, `tray triage` on the same data
    directory, reaches a connected client within the watcher's period and a
    margin. Rejects notification of the service's own writes alone."""
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"data_dir = {json.dumps(str(tmp_path / 'data'))}\n")
    s = server(watch_period=0.5)
    note(s.store, "call the plumber", id=ID)
    stream = Stream(port_of(s))
    first = stream.next(5)["generation"]
    time.sleep(0.6)
    tray("triage", ID, "--note", "which plumber?")
    done = time.monotonic()
    stream.generation_after(first, 0.5 + 1.5)
    assert time.monotonic() - done < 2.0
    stream.close()


def test_every_event_names_the_services_version(server):
    """The hello on connect and each event after it name the version the
    service runs, so a page open across a deploy learns of the new build as
    its stream reconnects. Rejects a stream that names no build, which
    leaves an open page on the old one until it is opened again."""
    running = "2026.11.10a0.dev3+g" + "a" * 40
    s = server(watch_period=NEVER, version=running)
    stream = Stream(port_of(s))
    try:
        hello = stream.next(5)
        assert hello["version"] == running
        assert put(port_of(s), ID, "buy oat milk")[0] == 201
        event = stream.next(5)
        while event.get("generation", hello["generation"]) == hello["generation"]:
            event = stream.next(5)
        assert event["version"] == running
    finally:
        stream.close()


def test_the_stream_needs_a_login(server):
    """/events without an allowed login is 403, as every other route is.
    Rejects a stream that tells anyone when the tray changes."""
    s = server()
    for login in (None, "other@example.com"):
        status, _, data = request(port_of(s), "GET", "/events", login=login)
        assert status == 403 and json.loads(data)["error"]


def test_an_idle_stream_beats_and_ends_with_its_client_or_the_server(server):
    """An idle stream sends a comment line every heartbeat period; a client
    that leaves frees its server thread, and shutting the server down ends
    the streams still open, promptly. Rejects proxies timing out a silent
    stream, threads held by departed clients, and a stop that waits on its
    streams."""
    s = server(heartbeat=0.2)
    stream = Stream(port_of(s))
    stream.next(5)
    assert stream.next(1) == {"comment": "heartbeat"}
    assert stream.next(1) == {"comment": "heartbeat"}

    quiet = server()
    leaving = Stream(port_of(quiet))
    leaving.next(5)
    leaving.close()
    deadline = time.monotonic() + 3
    while quiet.changes.listeners:
        assert time.monotonic() < deadline, "the departed client's stream lives on"
        time.sleep(0.05)

    streams = [Stream(port_of(s)) for _ in range(3)]
    for open_stream in streams:
        open_stream.next(5)
    started = time.monotonic()
    s.shutdown()
    assert all(open_stream.ended(2) for open_stream in streams)
    assert time.monotonic() - started < 2


def test_one_item_is_its_contract_without_local_paths(server, tmp_path):
    """GET /items/<ID> answers the note as `tray show ID --json` prints it,
    text and transcripts included, but naming no local path: no item path,
    blob path, transcriber output or retry entry. It is never cached, only
    for an allowed login, and 404 for an unknown or malformed ID. Rejects a
    phone that cannot read a note whole, and a read that leaks the store's
    layout."""
    s = server()
    text = "first line\n\nand the whole rest of it\n"
    note(s.store, text, audio=[AUDIO], source="phone", id=ID, hint="arc")
    s.store.set_transcript(digest(AUDIO), "spoken words\n")
    s.store.triage(ID, state="filed", targets=["arc:tray::x.md"], note="filed")
    status, response, data = request(port_of(s), "GET", f"/items/{ID}")
    assert (status, response["Cache-Control"]) == (200, "no-store")
    item = json.loads(data)
    local = s.store.describe(s.store.get(ID))
    del local["path"]
    for part in local["parts"]:
        for key in ("path", "transcriber_output", "transcribe"):
            del part[key]
    assert item == local
    assert (item["schema"], item["text"], item["note"]) == (
        "tray-item/3",
        text,
        "filed",
    )
    assert item["parts"][0]["transcript_text"] == "spoken words\n"
    assert str(tmp_path) not in data.decode()
    assert request(port_of(s), "GET", f"/items/{ID}", login=None)[0] == 403
    for missing in (LATER, "not-an-id", "20261399T000000Z-aaaa"):
        status, _, data = request(port_of(s), "GET", f"/items/{missing}")
        assert status == 404 and json.loads(data)["error"], missing


def test_before_pages_back_through_older_items(server):
    """GET /items?recent=N&before=ID gives the N items created before that
    one, newest first, in tray-recent/5, and an empty page past the oldest;
    an ID with no item pages from the time it encodes. Rejects paging that
    repeats or skips items."""
    s = server()
    ids = [f"20261108T1200{n:02d}Z-aaaa" for n in range(7)]
    for id in ids:
        note(s.store, f"note {id}", id=id, created=id_time(id))

    def page(query):
        status, _, data = request(port_of(s), "GET", f"/items?{query}")
        assert status == 200
        answer = json.loads(data)
        assert list(answer) == ["schema", "states", "open", "items"]
        assert answer["schema"] == "tray-recent/5"
        return [row["id"] for row in answer["items"]]

    newest = page("recent=3")
    assert newest == ids[:3:-1]
    second = page(f"recent=3&before={newest[-1]}")
    assert second == ids[3:0:-1]
    assert page(f"recent=3&before={second[-1]}") == ids[:1]
    assert page(f"recent=3&before={ids[0]}") == []
    assert page("recent=2&before=20261108T120003Z-zzzz") == ids[3:1:-1]
    for bad in ("x", ids[0] + f"&before={ids[1]}", ""):
        assert request(port_of(s), "GET", f"/items?before={bad}")[0] == 400, bad


def filtered(port, query):
    """The states and IDs GET /items?QUERY answers."""
    status, _, data = request(port, "GET", f"/items?{query}")
    assert status == 200, data
    answer = json.loads(data)
    assert answer["schema"] == "tray-recent/5"
    return answer["states"], [row["id"] for row in answer["items"]]


def test_a_state_filter_returns_only_items_in_those_states(server):
    """GET /items?state=open answers only open items, newest first, and says
    it applied ["open"]; repeated, state= takes each state named; with no
    state= every state is applied and named. Rejects a filter that is
    ignored, or an answer that does not say what it held back."""
    s = server()
    ids = [f"20261108T1200{n:02d}Z-aaaa" for n in range(6)]
    for id in ids:
        note(s.store, f"note {id}", id=id, created=id_time(id))
    s.store.triage(ids[1], state="filed", targets=["arc:tray::x.md"])
    s.store.triage(ids[3], state="done")
    s.store.triage(ids[4], state="discarded")
    port = port_of(s)
    assert filtered(port, "state=open") == (["open"], [ids[5], ids[2], ids[0]])
    assert filtered(port, "state=done&state=filed") == (
        ["filed", "done"],
        [ids[3], ids[1]],
    )
    assert filtered(port, "recent=2") == (
        ["open", "filed", "done", "discarded"],
        [ids[5], ids[4]],
    )


def test_paging_with_before_stays_inside_the_filter(server):
    """GET /items?state=open&before=ID pages back through the open items
    alone: each page holds the next older open items, an anchor that is not
    open pages from its own place, and the page past the oldest open item is
    empty. Rejects paging that counts handled items into a page or ends it
    short, and paging that skips open items between pages."""
    s = server()
    ids = [f"20261108T1200{n:02d}Z-aaaa" for n in range(9)]
    for id in ids:
        note(s.store, f"note {id}", id=id, created=id_time(id))
    for n in (7, 6, 4, 2):
        s.store.triage(ids[n], state="done")
    port = port_of(s)
    states, first = filtered(port, "state=open&recent=2")
    assert (states, first) == (["open"], [ids[8], ids[5]])
    _, second = filtered(port, f"state=open&recent=2&before={first[-1]}")
    assert second == [ids[3], ids[1]]
    _, third = filtered(port, f"state=open&recent=2&before={second[-1]}")
    assert third == [ids[0]]
    assert filtered(port, f"state=open&recent=2&before={ids[0]}") == (["open"], [])
    _, handled_anchor = filtered(port, f"state=open&recent=2&before={ids[6]}")
    assert handled_anchor == [ids[5], ids[3]]


def test_an_unknown_state_is_refused(server):
    """GET /items with a state that is not open, filed, done or discarded,
    or an empty one, is 400 with an error naming the states, even beside a
    valid one. Rejects a typo silently answering every item, or none."""
    s = server()
    note(s.store, "one", id=ID)
    for bad in ("handled", "Open", "", "open&state=closed"):
        status, _, data = request(port_of(s), "GET", f"/items?state={bad}")
        assert status == 400, bad
        assert "open, filed, done, discarded" in json.loads(data)["error"], bad
