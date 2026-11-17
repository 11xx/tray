"""Archive and Unarchive over HTTP: for any client and any open note, what
each changes, what it refuses, and the event each sends."""

import json

import pytest
from test_device import DEVICE, ELSEWHERE, raw, sent
from test_events import NEVER, Stream, port_of
from test_events import server as events_server
from test_service import ID, LOGIN, OTHER, request

server = events_server


def move(port, id, action, body=None, login=LOGIN):
    """POST /items/ID/ACTION with no body unless BODY; the status and the
    JSON answer."""
    headers = [("Content-Type", "application/json")] if body is not None else []
    status, _, data = request(
        port, "POST", f"/items/{id}/{action}", body, headers, login=login
    )
    return status, json.loads(data)


def listed(port, state):
    answer = json.loads(request(port, "GET", f"/items?state={state}")[2])
    return [row["id"] for row in answer["items"]], answer["open"]


def test_any_client_archives_an_open_note_and_unarchives_it(server):
    """POST /items/<ID>/archive with no body archives an open note whoever
    sent it, another phone or no device: 200 with its receipt, out of the
    open list and the open count, listed as archived; a repeat answers the
    same and writes nothing. /unarchive brings it back to open. Rejects an
    archive scoped to the sending device as Discard is, and a repeat that
    rewrites the note."""
    s = server()
    port = port_of(s)
    sent(port, device=ELSEWHERE)
    sent(port, id=OTHER, device=None)
    for id in (ID, OTHER):
        status, answer = move(port, id, "archive")
        assert (status, answer["state"]) == (200, "archived"), answer
        before = raw(s.store, id)
        assert move(port, id, "archive") == (200, answer)
        assert raw(s.store, id) == before
    assert listed(port, "open") == ([], 0)
    assert listed(port, "archived") == ([OTHER, ID], 0)
    status, answer = move(port, ID, "unarchive")
    assert (status, answer["state"]) == (200, "open")
    assert listed(port, "open") == ([ID], 1)


def test_archive_refuses_a_triaged_note_a_body_an_unknown_id_or_no_login(server):
    """A filed note is 409 to Archive and to Unarchive, a request with a
    body is 400, an ID no note has is 404, and a request without an allowed
    login is 403; none changes the note. Rejects archiving over a triage
    decision, a body read as a device that scopes nothing, and a note
    changed from outside the tailnet."""
    s = server()
    port = port_of(s)
    sent(port, device=DEVICE)
    device = json.dumps({"schema": "tray-device/1", "device": DEVICE}).encode()
    before = raw(s.store)
    assert move(port, ID, "archive", body=device)[0] == 400
    assert move(port, ID, "archive", login=None)[0] == 403
    assert move(port, "20261108T121500Z-0000", "archive")[0] == 404
    assert raw(s.store) == before
    s.store.triage(ID, state="filed", targets=["arc:tray::x.md"])
    before = raw(s.store)
    for action in ("archive", "unarchive"):
        status, answer = move(port, ID, action)
        assert status == 409 and "filed" in answer["error"], answer
    assert raw(s.store) == before


@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_each_move_sends_an_event_at_once(server, action):
    """Archive and Unarchive move the store's generation at once, with the
    watcher's period too long to have seen them, so every other open client
    fetches its list again. Rejects a move other clients learn of only on
    their next reload."""
    s = server(watch_period=NEVER)
    port = port_of(s)
    sent(port)
    if action == "unarchive":
        s.store.archive(ID)
    stream = Stream(port)
    try:
        hello = stream.next(5)["generation"]
        assert move(port, ID, action)[0] == 200
        stream.generation_after(hello, 2)
    finally:
        stream.close()
