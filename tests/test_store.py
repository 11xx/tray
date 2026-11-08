import os
from datetime import UTC, datetime, timedelta

import pytest

from tray.item import parse
from tray.store import ConflictError, Store

ID = "20261103T231620Z-7f3k"
NOW = datetime(2026, 11, 3, 23, 16, 20, tzinfo=UTC)


def item_files(store):
    return sorted(path.name for path in store.path("items").iterdir())


@pytest.mark.parametrize("fmt", ["md", "org"])
@pytest.mark.parametrize("kind", ["text", "audio"])
def test_create_is_idempotent_and_refuses_a_different_payload(tmp_path, fmt, kind):
    """The same ID and payload give one item and the stored receipt with
    created false; a different payload under that ID is refused and the file
    is unchanged. Rejects last-writer-wins."""
    store = Store(tmp_path / "data", format=fmt)
    payload, other = (
        ("buy milk\n", "buy bread\n") if kind == "text" else (b"\x1aE\xdf\xa3", b"x")
    )
    key = "body_text" if kind == "text" else "audio"
    first = store.create("cli", id=ID, now=NOW, **{key: payload})
    path = store.item_path(ID)
    stored = path.read_bytes()
    again = store.create("cli", id=ID, now=NOW + timedelta(hours=1), **{key: payload})
    assert first["created"] is True
    assert again == {**first, "created": False}
    assert item_files(store) == [f"{ID}.{fmt}"]
    with pytest.raises(ConflictError):
        store.create("cli", id=ID, now=NOW, **{key: other})
    assert path.read_bytes() == stored
    item = store.get(ID)
    if kind == "audio":
        assert store.path("audio", f"{ID}.webm").read_bytes() == payload
        assert (item.audio, item.transcript, item.body) == (
            f"audio/{ID}.webm",
            "pending",
            "",
        )
    else:
        assert (item.audio, item.transcript, item.body) == (None, "none", payload)
    assert item.state == "open"


def test_a_retried_create_matches_the_digest_not_the_edited_body(store):
    """A retry is compared against DIGEST, the payload received at creation, so
    a person's later edit to the body is not a conflict. Rejects comparing
    against the current body."""
    store.create("phone-text", body_text="call the bank", id=ID, now=NOW)
    path = store.item_path(ID)
    path.write_bytes(path.read_bytes().replace(b"call the bank", b"call the bank at 9"))
    again = store.create("phone-text", body_text="call the bank", id=ID, now=NOW)
    assert again["created"] is False
    assert store.get(ID).body == "call the bank at 9"


def test_minted_ids_are_valid_and_distinct(store):
    """Without an ID, create mints one from the time and a random suffix and
    never reuses an existing one. Rejects colliding IDs within one second."""
    ids = {store.create("cli", body_text=f"note {n}", now=NOW)["id"] for n in range(50)}
    assert len(ids) == 50
    assert all(value.startswith("20261103T231620Z-") for value in ids)


def test_hint_is_collapsed_to_one_line(store):
    """A hint keeps its words on one line, and a blank hint is absent. Rejects
    a hint that would break the header."""
    store.create("cli", body_text="a", hint="  the\n phone\tapp  ", id=ID, now=NOW)
    assert store.get(ID).hint == "the phone app"
    other = store.create("cli", body_text="b", hint=" \n ", now=NOW)
    assert store.get(other["id"]).hint is None


@pytest.mark.parametrize("fmt", ["md", "org"])
def test_triage_rewrites_properties_and_keeps_the_body_bytes(tmp_path, fmt):
    """triage sets STATE, TARGET, TRIAGED and NOTE and keeps the body byte for
    byte, including an edit made by hand after the caller read the item.
    Rejects body rewriting."""
    store = Store(tmp_path / "data", format=fmt)
    store.create("emacs", body_text="draft\n", id=ID, now=NOW)
    stale = store.get(ID)
    path = store.item_path(ID)
    edited = "draft, edited by hand  \n\n\t trailing\n\n"
    path.write_bytes(path.read_bytes().replace(b"draft\n", edited.encode()))
    later = NOW + timedelta(days=1)
    updated = store.triage(
        ID,
        state="filed",
        targets=["arc:tray:x.md", "karst:lib:rec"],
        note="split in two",
        now=later,
    )
    assert stale.body != edited
    assert updated.body == edited
    data = path.read_bytes()
    assert data.endswith(b"\n\n" + edited.encode())
    item = parse(data, fmt)
    assert (item.state, item.targets, item.note, item.body) == (
        "filed",
        ("arc:tray:x.md", "karst:lib:rec"),
        "split in two",
        edited,
    )
    assert item.triaged.replace(second=0) == later.replace(second=0)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"state": "filed"}, "target"),
        ({"state": "open", "note": "x"}, "state must be"),
        ({"state": "lost"}, "state must be"),
        ({}, "note"),
        ({"targets": ["arc:tray:x"]}, "note"),
        ({"state": "filed", "targets": ["arc:tray"]}, "invalid target"),
        ({"state": "filed", "targets": ["Arc:tray:x"]}, "invalid target"),
        ({"state": "filed", "targets": ["arc:tray:x y"]}, "invalid target"),
    ],
)
def test_triage_refuses_invalid_transitions(store, kwargs, message):
    """filed needs a target, only filed, done and discarded are states, a
    stateless triage needs a note, and targets must be kind:place:reference.
    Rejects unvalidated transitions."""
    store.create("cli", body_text="x", id=ID, now=NOW)
    before = store.item_path(ID).read_bytes()
    with pytest.raises(ValueError, match=message):
        store.triage(ID, **kwargs)
    assert store.item_path(ID).read_bytes() == before


def test_triage_refuses_an_item_that_is_not_open(store):
    """Only an open item can be triaged. Rejects refiling a filed item."""
    store.create("cli", body_text="x", id=ID, now=NOW)
    store.triage(ID, state="done", now=NOW)
    for kwargs in ({"state": "discarded"}, {"note": "more"}):
        with pytest.raises(ValueError, match="not open"):
            store.triage(ID, **kwargs)
    assert store.get(ID).state == "done"


def test_a_note_alone_keeps_the_item_open(store):
    """triage with only a note records it and leaves the item open and
    untriaged. Rejects a note that closes or dates the item."""
    store.create("cli", body_text="x", id=ID, now=NOW)
    item = store.triage(ID, note="which project?\nunclear", now=NOW)
    assert (item.state, item.note, item.triaged, item.targets) == (
        "open",
        "which project? unclear",
        None,
        (),
    )
    assert store.get(ID) == item


def test_purge_follows_triage_age_and_never_touches_open_items(store):
    """purge deletes audio and transcriber output only for non-open items
    triaged more than keep_days ago, records PURGED, keeps every item, and is
    idempotent. Rejects purging by creation age or touching open items."""
    long_ago = NOW - timedelta(days=100)
    cases = {
        "20260701T000000Z-0001": ("filed", 40),  # purged
        "20260701T000000Z-0002": ("discarded", 31),  # purged
        "20260701T000000Z-0003": ("done", 10),  # triaged recently, kept
        "20260701T000000Z-0004": ("open", None),  # open, kept
        "20260701T000000Z-0005": ("open-noted", None),  # open with a note, kept
    }
    for id, (state, age) in cases.items():
        store.create("phone-voice", audio=b"ogg " + id.encode(), id=id, now=long_ago)
        store.path("audio", f"{id}.transcript").mkdir()
        (store.path("audio", f"{id}.transcript") / "segments.jsonl").write_text("{}")
        if state == "open-noted":
            store.triage(id, note="unclear", now=NOW - timedelta(days=90))
        elif state != "open":
            targets = ["arc:tray:x.md"] if state == "filed" else []
            store.triage(
                id, state=state, targets=targets, now=NOW - timedelta(days=age)
            )
    before = {id: store.item_path(id).read_bytes() for id in cases}
    assert store.purge(30, now=NOW, dry_run=True) == list(cases)[:2]
    assert {id: store.item_path(id).read_bytes() for id in cases} == before

    assert store.purge(30, now=NOW) == list(cases)[:2]
    for id in cases:
        purged = id in list(cases)[:2]
        assert store.path("audio", f"{id}.webm").exists() is not purged
        assert store.path("audio", f"{id}.transcript").exists() is not purged
        item = store.get(id)
        assert item.purged == (NOW if purged else None)
        assert item.audio == f"audio/{id}.webm"
        if not purged:
            assert store.item_path(id).read_bytes() == before[id]
    after = {id: store.item_path(id).read_bytes() for id in cases}
    assert store.purge(30, now=NOW + timedelta(days=1)) == []
    assert {id: store.item_path(id).read_bytes() for id in cases} == after


def test_a_failed_rename_leaves_the_previous_file_and_no_temp_files(store, monkeypatch):
    """A write that fails at the rename leaves the old file intact and removes
    its temp file. Rejects in-place writes."""
    store.create("cli", body_text="keep me\n", id=ID, now=NOW)
    path = store.item_path(ID)
    before = path.read_bytes()

    def fail(*args):
        raise OSError("injected rename failure")

    monkeypatch.setattr(os, "rename", fail)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="injected"):
        store.triage(ID, state="done", now=NOW)
    with pytest.raises(OSError, match="injected"):
        store.create("cli", audio=b"sound", id="20261103T231621Z-0000", now=NOW)
    assert path.read_bytes() == before
    assert item_files(store) == [f"{ID}.md"]
    assert os.listdir(store.path("audio")) == []


def test_the_store_refuses_lax_permissions(store):
    """The data directory must be owned by the user with mode 0700. Rejects a
    store readable by the group or others."""
    store.create("cli", body_text="x", id=ID, now=NOW)
    for mode in (0o750, 0o701, 0o707):
        store.root.chmod(mode)
        with pytest.raises(ValueError, match="0700"):
            store.create("cli", body_text="y", now=NOW)
        with pytest.raises(ValueError, match="0700"):
            store.scan()
        with pytest.raises(ValueError, match="0700"):
            store.get(ID)
    store.root.chmod(0o700)
    assert len(store.scan()) == 1


def test_a_new_store_is_private(store):
    """A store created by tray has mode 0700. Rejects a umask-dependent mode."""
    old = os.umask(0o022)
    try:
        store.create("cli", body_text="x", id=ID, now=NOW)
    finally:
        os.umask(old)
    assert store.root.stat().st_mode & 0o777 == 0o700
    assert store.item_path(ID).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("where", ["root", "items", "item"])
def test_the_store_refuses_symlinks(tmp_path, where):
    """A symlinked data directory, items directory or item file is refused.
    Rejects following links out of the private store."""
    real = Store(tmp_path / "real")
    real.create("cli", body_text="x", id=ID, now=NOW)
    if where == "root":
        (tmp_path / "link").symlink_to(tmp_path / "real")
        store = Store(tmp_path / "link")
    else:
        store = Store(tmp_path / "data")
        store.create("cli", body_text="y", now=NOW)
        if where == "items":
            store.path("items").rename(tmp_path / "moved")
            store.path().joinpath("items").symlink_to(tmp_path / "moved")
        else:
            store.path("items", f"{ID}.md").symlink_to(real.item_path(ID))
    with pytest.raises(ValueError, match="Symlinks"):
        store.get(ID)
    with pytest.raises(ValueError, match="Symlinks"):
        store.triage(ID, note="x")
