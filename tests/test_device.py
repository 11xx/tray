"""Discard and Restore for the phone that sent a note: the device a note
records, what each route changes, and what it refuses."""

import json
from datetime import timedelta

import pytest
from notes import AUDIO
from test_events import Stream, port_of
from test_events import server as events_server
from test_service import ID, LOGIN, manifest, put, put_note, request

from tray.store import utc_now

server = events_server

DEVICE = "0123456789abcdef0123456789abcdef"
ELSEWHERE = "fedcba9876543210fedcba9876543210"


def act(port, id, action, device=DEVICE, login=LOGIN, body=None):
    """POST /items/ID/ACTION for DEVICE; the status and the JSON answer."""
    if body is None:
        body = json.dumps({"schema": "tray-device/1", "device": device}).encode()
    headers = [("Content-Type", "application/json")]
    status, _, data = request(
        port, "POST", f"/items/{id}/{action}", body, headers, login=login
    )
    return status, json.loads(data)


def sent(port, id=ID, device=DEVICE, **parts):
    """A note this phone sent, as tray-note/2 with its device."""
    fields = {"schema": "tray-note/2", "device": device} if device else {}
    status, answer = put(port, id, "a note to discard", **parts, **fields)
    assert status == 201, answer
    return answer


def raw(store, id=ID):
    return store.read(id)[1]


def test_a_sent_note_records_its_device_and_the_reads_show_it(server):
    """A tray-note/2 manifest's device is recorded on the note, and GET
    /items and GET /items/<ID> show it with no discarder; a tray-note/1
    manifest that names one is refused. Rejects a device dropped on intake,
    hidden from the phone, or smuggled in under the older schema."""
    s = server()
    port = port_of(s)
    sent(port)
    assert s.store.get(ID).device == DEVICE
    [row] = json.loads(request(port, "GET", "/items")[2])["items"]
    assert (row["device"], row["discarded_by"], row["purged"]) == (DEVICE, None, None)
    item = json.loads(request(port, "GET", f"/items/{ID}")[2])
    assert (item["device"], item["discarded_by"]) == (DEVICE, None)
    older = manifest("old schema", device=DEVICE)
    status, answer = put_note(port, "20261108T120500Z-c3d4", older)
    assert status == 400 and "device" in answer["error"]


def test_discard_by_the_sending_device_notifies_and_repeats_as_a_no_op(server):
    """The device that sent an open note discards it: 200 with its receipt,
    the note discarded, triaged now and discarded by that device, and the
    event stream moves at once. The same discard again answers the same and
    writes nothing. Rejects a discard that deletes, one the phone cannot
    see happen, and a repeat that rewrites the note."""
    s = server(watch_period=3600.0)
    port = port_of(s)
    sent(port)
    stream = Stream(port)
    hello = stream.next(5)["generation"]
    status, answer = act(port, ID, "discard")
    assert status == 200
    assert answer == {
        "schema": "tray-receipt/2",
        "id": ID,
        "digest": s.store.get(ID).digest,
        "state": "discarded",
    }
    item = s.store.get(ID)
    assert (item.state, item.discarded_by, item.targets) == ("discarded", DEVICE, ())
    assert item.body == "a note to discard"
    assert utc_now() - item.triaged < timedelta(seconds=5)
    moved = stream.generation_after(hello, 2)
    before = raw(s.store)
    assert act(port, ID, "discard") == (200, answer)
    assert raw(s.store) == before
    with pytest.raises(TimeoutError):
        stream.generation_after(moved, 1)
    stream.close()


@pytest.mark.parametrize("action", ["discard", "restore"])
def test_another_devices_note_or_one_with_none_is_refused_unchanged(server, action):
    """A note sent by another device, and one that records no device, such
    as the CLI's or an earlier phone app's, are 403 to either route and stay
    as they were. Rejects a phone reaching notes it did not send."""
    s = server()
    port = port_of(s)
    sent(port, device=ELSEWHERE)
    sent(port, id="20261108T120500Z-c3d4", device=None)
    if action == "restore":
        s.store.discard(ID, ELSEWHERE)
    for id in (ID, "20261108T120500Z-c3d4"):
        before = raw(s.store, id)
        status, answer = act(port, id, action)
        assert status == 403, answer
        assert raw(s.store, id) == before


def test_a_filed_note_is_refused(server):
    """A note this device sent that triage filed is 409 to Discard and to
    Restore, and stays filed. Rejects the phone overriding a triage
    decision."""
    s = server()
    port = port_of(s)
    sent(port)
    s.store.triage(ID, state="filed", targets=["arc:tray::x.md"])
    before = raw(s.store)
    for action in ("discard", "restore"):
        status, answer = act(port, ID, action)
        assert status == 409, answer
    assert raw(s.store) == before


def test_restore_by_the_discarding_device_reopens_the_note(server):
    """The device that discarded a note restores it: 200, the note open
    with no triage time, targets or discarder, its text and any note it had
    while open kept; a second restore answers the same and writes nothing.
    Rejects a restore that leaves triage fields behind or loses the note's
    words."""
    s = server()
    port = port_of(s)
    sent(port)
    s.store.triage(ID, note="which project?")
    assert act(port, ID, "discard")[0] == 200
    status, answer = act(port, ID, "restore")
    assert (status, answer["state"]) == (200, "open")
    item = s.store.get(ID)
    assert (item.state, item.triaged, item.discarded_by, item.targets) == (
        "open",
        None,
        None,
        (),
    )
    assert (item.body, item.note) == ("a note to discard", "which project?")
    before = raw(s.store)
    assert act(port, ID, "restore") == (200, answer)
    assert raw(s.store) == before


def test_restore_refuses_a_triage_discard_an_amended_one_and_purged_media(server):
    """Restore is 409 for a note `tray triage` discarded, for one the phone
    discarded that `tray triage --amend` then corrected, which clears its
    discarder, and for one whose media the purge deleted; each stays
    discarded. Rejects the phone undoing a decision made elsewhere, and a
    note reopened without its recording."""
    s = server()
    port = port_of(s)
    triaged, amended, purged = (
        ID,
        "20261108T120500Z-c3d4",
        "20261108T121000Z-e5f6",
    )
    sent(port, id=triaged)
    s.store.triage(triaged, state="discarded")
    sent(port, id=amended)
    assert act(port, amended, "discard")[0] == 200
    s.store.triage(amended, state="discarded", note="not worth it", amend=True)
    assert s.store.get(amended).discarded_by is None
    sent(port, id=purged, audio=[AUDIO])
    assert act(port, purged, "discard")[0] == 200
    later = utc_now() + timedelta(days=2)
    assert s.store.purge(1, now=later)["purged"] == [purged]
    for id in (triaged, amended, purged):
        before = raw(s.store, id)
        status, answer = act(port, id, "restore")
        assert status == 409, (id, answer)
        assert raw(s.store, id) == before


@pytest.mark.parametrize("action", ["discard", "restore"])
@pytest.mark.parametrize("login", [None, "other@example.com"])
def test_both_routes_need_an_allowed_login(server, action, login):
    """Without an allowed login either route is 403 and the note is
    unchanged, whatever device the body names. Rejects a device ID taken
    as a credential."""
    s = server()
    port = port_of(s)
    sent(port)
    if action == "restore":
        s.store.discard(ID, DEVICE)
    before = raw(s.store)
    status, answer = act(port, ID, action, login=login)
    assert status == 403 and "login" in answer["error"]
    assert raw(s.store) == before


def test_an_unknown_note_a_bad_body_or_route_is_refused(server):
    """An ID no note has is 404; a body without the tray-device/1 schema
    or with a malformed device is 400; any other POST path is 404. Rejects
    general triage over HTTP and a device of any shape."""
    s = server()
    port = port_of(s)
    sent(port)
    assert act(port, "20261108T120500Z-c3d4", "discard")[0] == 404
    for body in (
        json.dumps({"device": DEVICE}),
        json.dumps({"schema": "tray-device/1", "device": DEVICE.upper()}),
        json.dumps({"schema": "tray-device/1", "device": DEVICE, "state": "filed"}),
        "not json",
    ):
        assert act(port, ID, "discard", body=body.encode())[0] == 400, body
    for path in (f"/items/{ID}/file", f"/items/{ID}", "/items", f"/items/{ID}/x/y"):
        status, _, _ = request(port, "POST", path, b"{}", [("Content-Type", "x")])
        assert status == 404, path
    assert s.store.get(ID).state == "open"
