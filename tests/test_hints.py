"""The hint labels: one list kept in the store, seeded by the configuration,
which the service, the CLI and Emacs all read and the phone edits."""

import json
import threading

import pytest
from test_service import LOGIN, put, request

from tray.changes import fingerprint
from tray.config import defaults, load
from tray.service import Server
from tray.store import (
    MAX_HINTS,
    Damaged,
    HintConflict,
    HintRefused,
    Store,
    UnknownHint,
)

SEED = ["arc", "karst", "garden"]


def post(port, action, body, login=LOGIN):
    data = json.dumps(body).encode()
    headers = [("Content-Type", "application/json")]
    status, _, answer = request(port, "POST", f"/hints/{action}", data, headers, login)
    return status, json.loads(answer)


def hint(label, **fields):
    return {"schema": "tray-hint/1", "hint": label, **fields}


def settings(port):
    return json.loads(request(port, "GET", "/settings")[2])["hints"]


@pytest.fixture
def service(tmp_path):
    """A server over a store in TMP_PATH/data, its configuration seeding the
    hints with SEED; answers (store, port)."""
    store = Store(tmp_path / "data")
    server = Server(
        ("127.0.0.1", 0),
        store,
        [LOGIN],
        log=lambda line: None,
        config={**defaults(), "hints": SEED},
    )
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield store, server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_config_seeds_the_hints_and_an_edit_then_wins(tmp_path, monkeypatch):
    """hints in the configuration seeds the list, destinations does when
    hints is absent, and the store follows the seed until the list is first
    edited; from then on the store's list is the list, whatever the seed
    says. Rejects a configured destinations list that is dropped, a seed
    that overrides an edit, and an edit lost when the configuration
    changes."""
    monkeypatch.setenv("XDG_AI_HOME", str(tmp_path / "ai"))
    config = tmp_path / "config.toml"
    config.write_text('destinations = ["arc", "garden"]\n')
    assert load(config)["hints"] == ["arc", "garden"]
    assert "destinations" not in load(config)
    config.write_text('destinations = ["arc"]\nhints = ["mahaf", "idea"]\n')
    assert load(config)["hints"] == ["mahaf", "idea"]

    store = Store(tmp_path / "data")
    assert store.hints(SEED) == SEED
    assert store.hints(["arc", " tray ", "Arc"]) == ["arc", "tray"]
    assert store.add_hint("tray", SEED) == [*SEED, "tray"]
    assert store.hints(["something", "else"]) == [*SEED, "tray"]
    assert store.remove_hint("arc", ["arc"]) == ["karst", "garden", "tray"]
    assert store.hints(()) == ["karst", "garden", "tray"]
    assert Store(tmp_path / "data").hints(SEED) == ["karst", "garden", "tray"]


def test_an_empty_duplicate_or_invalid_label_is_refused(service):
    """An empty or blank label, one the list holds in any case, one past
    the list's most, a place that is no place and a body of another shape
    are refused, and removing a label the list does not hold is too; none
    changes the list. Rejects a list that takes blanks or near-duplicates,
    grows without end, or loses a label to a malformed request."""
    store, port = service
    for body in (
        hint(""),
        hint("   "),
        hint("\n\t"),
        hint(3),
        hint("tray", at=-1),
        hint("tray", at="end"),
        hint("tray", at=True),
        hint("tray", extra=1),
        {"schema": "tray-hint/2", "hint": "tray"},
        {"hint": "tray"},
    ):
        assert post(port, "add", body)[0] == 400, body
    for label in ("garden", "Garden", " GARDEN "):
        status, answer = post(port, "add", hint(label))
        assert (status, answer["error"]) == (409, f"{label.strip()} is already a hint")
    assert post(port, "remove", hint("nowhere"))[0] == 404
    assert post(port, "remove", hint("arc", at=0))[0] == 400
    assert settings(port) == SEED
    assert not store.path("hints.json").exists()

    for n in range(MAX_HINTS - len(SEED)):
        assert post(port, "add", hint(f"label {n}"))[0] == 200
    assert post(port, "add", hint("one more"))[0] == 409
    assert len(settings(port)) == MAX_HINTS
    with pytest.raises(HintRefused):
        store.add_hint(" ", SEED)
    with pytest.raises(HintConflict):
        store.add_hint("ARC", SEED)
    with pytest.raises(UnknownHint):
        store.remove_hint("nowhere", SEED)


def test_the_service_refuses_an_edit_from_outside_the_allowed_logins(service):
    """POST /hints/add and /hints/remove need a login from allowed_logins,
    as every route but /readyz does: another login, or none, is 403 and
    changes nothing. Rejects hint edits open to anyone who reaches the
    service."""
    store, port = service
    for login in ("someone@else.example", None):
        assert post(port, "add", hint("tray"), login=login)[0] == 403
        assert post(port, "remove", hint("arc"), login=login)[0] == 403
    assert settings(port) == SEED
    assert not store.path("hints.json").exists()


def test_a_note_keeps_a_hint_later_removed(service):
    """A note keeps its hint whatever happens to the list: a stored note
    keeps a label removed after it arrived, and a note queued before the
    removal and sent after it is stored with its hint as sent. Rejects
    notes rewritten, or refused, for a hint the list no longer holds."""
    store, port = service
    assert put(port, "20261110T120000Z-aaaa", "stored first", hint="garden")[0] == 201
    assert post(port, "remove", hint("garden"))[0] == 200
    assert put(port, "20261110T120100Z-bbbb", "queued before", hint="garden")[0] == 201
    assert [item.hint for item in store.scan()] == ["garden", "garden"]
    assert "garden" not in settings(port)


def test_an_edit_moves_the_generation(service):
    """A change to the hint list moves the store's generation, as a change
    to an item does, so a phone listening to /events fetches the list again.
    Rejects a list edited in Emacs or a shell that a phone never sees."""
    store, port = service
    assert put(port, "20261110T120000Z-aaaa", "a note")[0] == 201
    before = fingerprint(store)
    store.add_hint("tray", SEED)
    assert fingerprint(store) != before


def test_hint_snapshot_timeline_and_revision_persist_across_restarts_and_legacy_files(
    tmp_path,
):
    """The store's hint snapshot identity starts at (seed, 0, None), mints a
    timeline and moves revision up by 1 on each persisted edit, survives store
    restarts, treats legacy hints.json without version fields as unversioned
    (minting a fresh timeline on the next edit), resets to (seed, 0, None) when
    hints.json is removed, and rejects malformed version fields as damaged."""
    store = Store(tmp_path / "data")
    assert store.hints_snapshot(SEED) == (SEED, 0, None)
    with pytest.raises(HintConflict):
        store.add_hint_snapshot("garden", SEED)
    assert store.hints_snapshot(SEED) == (SEED, 0, None)
    assert not store.path("hints.json").exists()

    labels, rev1, t1 = store.add_hint_snapshot("tray", SEED)
    assert (labels, rev1) == ([*SEED, "tray"], 1)
    assert isinstance(t1, str) and len(t1) == 16

    labels, rev2, t1_b = store.remove_hint_snapshot("karst", SEED)
    assert (labels, rev2, t1_b) == (["arc", "garden", "tray"], 2, t1)

    labels, rev3, t1_c = store.add_hint_snapshot("karst", SEED, at=1)
    assert (labels, rev3, t1_c) == ([*SEED, "tray"], 3, t1)

    restarted = Store(tmp_path / "data")
    assert restarted.hints_snapshot(SEED) == ([*SEED, "tray"], 3, t1)
    assert restarted.add_hint_snapshot("notes", SEED) == (
        [*SEED, "tray", "notes"],
        4,
        t1,
    )

    # A legacy hints.json written without revision/timeline reads as unversioned,
    # and the next versioned edit starts a new timeline at revision 1.
    with restarted.locked():
        restarted.write(
            restarted.path("hints.json"),
            json.dumps({"schema": "tray-hints/1", "hints": ["arc", "mahaf"]}).encode(),
        )
    assert restarted.hints_snapshot(SEED) == (["arc", "mahaf"], None, None)
    labels, legacy_rev, t2 = restarted.add_hint_snapshot("idea", SEED)
    assert (labels, legacy_rev) == (["arc", "mahaf", "idea"], 1)
    assert t2 != t1 and len(t2) == 16

    # Removing hints.json resets to seed; the next edit starts another timeline.
    restarted.path("hints.json").unlink()
    assert restarted.hints_snapshot(SEED) == (SEED, 0, None)
    _, reset_rev, t3 = restarted.add_hint_snapshot("fresh", SEED)
    assert reset_rev == 1 and t3 not in (t1, t2)

    for bad in (
        {"revision": 0, "timeline": t1},
        {"revision": -1, "timeline": t1},
        {"revision": True, "timeline": t1},
        {"revision": "2", "timeline": t1},
        {"revision": 1},
        {"timeline": t1},
        {"revision": 1, "timeline": ""},
        {"revision": 1, "timeline": "not-hex"},
    ):
        restarted.write(
            restarted.path("hints.json"),
            json.dumps({"schema": "tray-hints/1", "hints": ["arc"], **bad}).encode(),
        )
        with pytest.raises(Damaged):
            restarted.hints_snapshot(SEED)


def test_service_binds_hint_timeline_and_revision_in_store_order(service, monkeypatch):
    """GET /settings and POST /hints/* report the snapshot's timeline and
    revision bound to the store's true serialization order, and omit version
    fields when reading an unversioned legacy hints.json."""
    store, port = service
    initial = json.loads(request(port, "GET", "/settings")[2])
    assert initial["schema"] == "tray-phone-settings/6"
    assert (initial["hints"], initial["hints_revision"]) == (SEED, 0)
    assert "hints_timeline" not in initial

    first_entered = threading.Event()
    second_done = threading.Event()
    real_add = store.add_hint_snapshot

    def reversed_add(label, seed=(), at=None):
        if label == "First":
            first_entered.set()
            assert second_done.wait(5)
        return real_add(label, seed, at)

    monkeypatch.setattr(store, "add_hint_snapshot", reversed_add)
    results = {}

    def run(name):
        results[name] = post(port, "add", hint(name))
        if name == "Second":
            second_done.set()

    t1 = threading.Thread(target=run, args=("First",))
    t1.start()
    assert first_entered.wait(5)
    t2 = threading.Thread(target=run, args=("Second",))
    t2.start()
    t2.join(5)
    t1.join(5)
    monkeypatch.undo()

    s_status, second = results["Second"]
    f_status, first = results["First"]
    timeline = second["timeline"]
    assert s_status == 200 and f_status == 200
    assert second == {
        "schema": "tray-hints/1",
        "hints": [*SEED, "Second"],
        "revision": 1,
        "timeline": timeline,
    }
    assert first == {
        "schema": "tray-hints/1",
        "hints": [*SEED, "Second", "First"],
        "revision": 2,
        "timeline": timeline,
    }
    current = json.loads(request(port, "GET", "/settings")[2])
    assert (
        current["hints"],
        current["hints_revision"],
        current["hints_timeline"],
    ) == ([*SEED, "Second", "First"], 2, timeline)

    status, removed = post(port, "remove", hint("First"))
    assert (status, removed["revision"], removed["timeline"]) == (200, 3, timeline)

    # A legacy hints.json without revision/timeline reads unversioned on /settings;
    # the next service edit starts a new timeline at revision 1.
    with store.locked():
        store.write(
            store.path("hints.json"),
            json.dumps({"schema": "tray-hints/1", "hints": ["arc", "legacy"]}).encode(),
        )
    legacy = json.loads(request(port, "GET", "/settings")[2])
    assert legacy["hints"] == ["arc", "legacy"]
    assert "hints_revision" not in legacy and "hints_timeline" not in legacy
    status, after = post(port, "add", hint("modern"))
    assert (status, after["hints"], after["revision"]) == (
        200,
        ["arc", "legacy", "modern"],
        1,
    )
    assert after["timeline"] != timeline
