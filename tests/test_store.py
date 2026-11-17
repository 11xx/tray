import os
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from notes import AUDIO, digest, note, png

from tray.item import parse
from tray.store import (
    NOTE_SCHEMA,
    ConflictError,
    MissingBlobs,
    StateRefused,
    Store,
    TypeRefused,
    UnknownItem,
    VersionError,
    mint_id,
)

ID = "20261103T231620Z-7f3k"
NOW = datetime(2026, 11, 3, 23, 16, 20, tzinfo=UTC)


def item_files(store):
    return sorted(path.name for path in store.path("items").iterdir())


def files_under(path):
    return sorted(str(p.relative_to(path)) for p in path.rglob("*") if p.is_file())


def manifest(text="", parts=(), **fields):
    return {
        "schema": NOTE_SCHEMA,
        "source": "cli",
        "text": text,
        "parts": list(parts),
        **fields,
    }


def audio_part(data):
    return {"kind": "audio", "blob": f"sha256:{digest(data)}", "type": "audio/webm"}


@pytest.mark.parametrize("fmt", ["md", "org"])
@pytest.mark.parametrize("kind", ["text", "audio"])
def test_create_is_idempotent_and_refuses_a_different_manifest(tmp_path, fmt, kind):
    """The same ID and manifest give one note and the stored receipt with
    created false; a different manifest under that ID is refused and the
    file is unchanged. Rejects last-writer-wins."""
    store = Store(tmp_path / "data", format=fmt)
    other = AUDIO + b"more"
    store.put_blob(AUDIO, "audio/webm")
    store.put_blob(other, "audio/webm")
    if kind == "text":
        first, second = manifest("buy milk\n"), manifest("buy bread\n")
    else:
        first, second = (
            manifest(parts=[audio_part(AUDIO)]),
            manifest(parts=[audio_part(other)]),
        )
    stored_receipt, created = store.create(first, id=ID, now=NOW)
    path = store.item_path(ID)
    stored = path.read_bytes()
    again = store.create(first, id=ID, now=NOW + timedelta(hours=1))
    assert created is True
    assert again == (stored_receipt, False)
    assert stored_receipt == {
        "schema": "tray-receipt/3",
        "id": ID,
        "digest": stored_receipt["digest"],
        "state": "open",
    }
    assert item_files(store) == [f"{ID}.{fmt}"]
    with pytest.raises(ConflictError):
        store.create(second, id=ID, now=NOW)
    assert path.read_bytes() == stored
    item = store.get(ID)
    if kind == "audio":
        [part] = item.parts
        assert (part.blob, part.transcript, part.size, item.body) == (
            f"sha256:{digest(AUDIO)}",
            "pending",
            len(AUDIO),
            "",
        )
    else:
        assert (item.parts, item.body) == ((), "buy milk\n")
    assert item.state == "open"
    assert item.created.replace(second=0) == NOW.replace(second=0)


def test_a_manifest_with_a_missing_blob_stores_nothing_until_the_blob_arrives(store):
    """A manifest naming blobs the store lacks raises MissingBlobs with each
    missing digest once and writes no note; once they are uploaded the same
    manifest makes the note. Rejects a note whose media never arrived."""
    photo = png()
    wanted = manifest(
        "look",
        [
            audio_part(AUDIO),
            audio_part(AUDIO),
            {"kind": "image", "type": "image/png", "blob": f"sha256:{digest(photo)}"},
        ],
    )
    store.put_blob(photo, "image/png")
    with pytest.raises(MissingBlobs) as raised:
        store.create(wanted, id=ID)
    assert raised.value.missing == [f"sha256:{digest(AUDIO)}"]
    assert store.item_path(ID) is None
    store.put_blob(AUDIO, "audio/webm")
    _, created = store.create(wanted, id=ID)
    assert created and [part.kind for part in store.get(ID).parts] == [
        "audio",
        "audio",
        "image",
    ]
    image = store.get(ID).parts[2]
    assert (image.width, image.height, image.size) == (3, 2, len(photo))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"text": "  \n"}, "text or a part"),
        ({"schema": "tray-note/3"}, "schema"),
        ({"source": "phone-voice"}, "source"),
        ({"colour": "red"}, "unknown"),
        ({"created": "2026-11-03T23:16:20+00:00"}, "created"),
        (
            {
                "parts": [
                    {
                        "kind": "image",
                        "type": "audio/webm",
                        "blob": "sha256:" + "a" * 64,
                    }
                ]
            },
            "kind",
        ),
        (
            {
                "parts": [
                    {"kind": "audio", "type": "audio/aac", "blob": "sha256:" + "a" * 64}
                ]
            },
            "type",
        ),
        (
            {"parts": [{"kind": "audio", "type": "audio/webm", "blob": "a" * 64}]},
            "blob",
        ),
        (
            {
                "parts": [
                    {
                        "kind": "audio",
                        "type": "audio/webm",
                        "blob": "sha256:" + "a" * 64,
                        "width": 3,
                    }
                ]
            },
            "no width",
        ),
        (
            {
                "parts": [
                    {
                        "kind": "audio",
                        "type": "audio/webm",
                        "blob": "sha256:" + "a" * 64,
                        "duration": 1.5,
                    }
                ]
            },
            "duration",
        ),
    ],
)
def test_a_malformed_manifest_is_refused(store, changes, message):
    """Each manifest rule refuses a manifest that breaks it, before anything
    is written. Rejects storing what tray could not read back."""
    with pytest.raises(ValueError, match=message):
        store.create({**manifest("words"), **changes}, id=ID)
    assert not store.root.exists() or item_files(store) == []


def test_a_blob_is_verified_and_stored_once(store):
    """put_blob refuses bytes that do not match the digest given, bytes of a
    type outside the list, and bytes that are not the type named, writing
    nothing; the same bytes twice give the same receipt and one file.
    Rejects unverified or duplicated blobs."""
    with pytest.raises(ValueError, match="digest"):
        store.put_blob(AUDIO, "audio/webm", hex="0" * 64)
    with pytest.raises(TypeRefused):
        store.put_blob(b"%PDF-1.7 ...", "application/pdf")
    with pytest.raises(TypeRefused, match="not image/png"):
        store.put_blob(AUDIO, "image/png")
    assert not store.root.exists() or files_under(store.path("blobs")) == []
    first = store.put_blob(AUDIO, "audio/webm", hex=digest(AUDIO))
    again = store.put_blob(AUDIO, "audio/webm")
    assert first == (
        {
            "schema": "tray-blob/1",
            "blob": f"sha256:{digest(AUDIO)}",
            "type": "audio/webm",
            "size": len(AUDIO),
        },
        True,
    )
    assert again == (first[0], False)
    assert files_under(store.path("blobs")) == [f"{digest(AUDIO)}.webm"]
    assert store.blob_path(digest(AUDIO)).read_bytes() == AUDIO


def test_a_retried_create_matches_the_digest_not_the_edited_body(store):
    """A retry is compared against DIGEST, the manifest received at
    creation, so a person's later edit to the body is not a conflict.
    Rejects comparing against the current body."""
    note(store, "call the bank", id=ID)
    path = store.item_path(ID)
    path.write_bytes(path.read_bytes().replace(b"call the bank", b"call the bank at 9"))
    _, created = store.create(manifest("call the bank"), id=ID)
    assert created is False
    assert store.get(ID).body == "call the bank at 9"


def test_minted_ids_are_valid_and_distinct(store):
    """Without an ID, create mints one from the time and a random suffix and
    never reuses an existing one. Rejects colliding IDs within one second."""
    ids = {store.create(manifest(f"note {n}"), now=NOW)[0]["id"] for n in range(50)}
    assert len(ids) == 50
    assert all(value.startswith("20261103T231620Z-") for value in ids)


def test_minted_tails_leave_out_the_look_alike_letters():
    """A minted ID's tail is drawn from all 32 characters of 0-9 and a-z
    without i, l, o and u. Rejects a tail that can hold a letter read as 0, 1
    or v, and an alphabet that never draws some of its characters."""
    drawn = Counter("".join(mint_id(NOW)[-4:] for _ in range(4000)))
    assert set(drawn) == set("0123456789abcdefghjkmnpqrstvwxyz")


@pytest.mark.parametrize("fmt", ["md", "org"])
def test_an_id_with_a_look_alike_letter_stays_usable(tmp_path, fmt):
    """An ID whose tail holds a letter no longer minted is still valid, and
    its note is listed, read and triaged. Rejects narrowing the accepted
    tail to the minted alphabet, which would strand notes made before."""
    store = Store(tmp_path / "data", format=fmt)
    old = "20261110T175956Z-o9fa"
    note(store, "call the bank", id=old)
    assert [item.id for item in store.scan()] == [old]
    assert store.get(old).body == "call the bank"
    assert store.triage(old, state="done", now=NOW).state == "done"


def test_hint_is_collapsed_to_one_line(store):
    """A hint keeps its words on one line, and a blank hint is absent. Rejects
    a hint that would break the header."""
    note(store, "a", hint="  the\n phone\tapp  ", id=ID)
    assert store.get(ID).hint == "the phone app"
    other = note(store, "b", hint=" \n ")
    assert store.get(other["id"]).hint is None


@pytest.mark.parametrize("fmt", ["md", "org"])
def test_triage_rewrites_properties_and_keeps_the_body_bytes(tmp_path, fmt):
    """triage sets STATE, TARGET, TRIAGED and NOTE and keeps the body byte for
    byte, including an edit made by hand after the caller read the item.
    Rejects body rewriting."""
    store = Store(tmp_path / "data", format=fmt)
    store.create({**manifest("draft\n"), "source": "emacs"}, id=ID, now=NOW)
    stale = store.get(ID)
    path = store.item_path(ID)
    edited = "draft, edited by hand  \n\n\t trailing\n\n"
    path.write_bytes(path.read_bytes().replace(b"draft\n", edited.encode()))
    later = NOW + timedelta(days=1)
    updated = store.triage(
        ID,
        state="filed",
        targets=["arc:tray::x.md", "karst:lib:rec"],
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
        ("arc:tray::x.md", "karst:lib:rec"),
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
        ({"targets": ["arc:tray::x.md"]}, "note"),
        ({"state": "filed", "targets": ["arc"]}, "invalid target"),
        ({"state": "filed", "targets": ["arc:"]}, "invalid target"),
        ({"state": "filed", "targets": ["Arc:tray::x.md"]}, "invalid target"),
        ({"state": "filed", "targets": ["arc:tray::x y.md"]}, "invalid target"),
        ({"state": "filed", "targets": ["arc:tray::x\x7f.md"]}, "invalid target"),
    ],
)
def test_triage_refuses_invalid_transitions(store, kwargs, message):
    """filed needs a target, only filed, done and discarded are states, a
    stateless triage needs a note, and a target is <kind>:<address>, a
    lowercase kind and one printable token of address. Rejects
    unvalidated transitions."""
    note(store, "x", id=ID)
    before = store.item_path(ID).read_bytes()
    with pytest.raises(ValueError, match=message):
        store.triage(ID, **kwargs)
    assert store.item_path(ID).read_bytes() == before


def test_a_target_is_a_kind_and_the_destinations_own_address(store):
    """A target is <kind>:<address> with the address in the destination's
    own grammar: arc's <project>::<artifact file> and <project>::<entry-id>,
    and a Karst address of any shape, all kept exactly. Rejects a tray rule
    that imposes a place:reference shape on every destination."""
    targets = [
        "arc:tray::20261108T202417Z-phone-scroll-performance-todo.md",
        "arc:tray::evd-7f3k",
        "karst:rec-12",
    ]
    note(store, "x", id=ID)
    assert store.triage(ID, state="filed", targets=targets, now=NOW).targets == tuple(
        targets
    )
    assert store.get(ID).targets == tuple(targets)


def test_triage_refuses_an_item_that_is_not_open(store):
    """Only an open item can be triaged without amend, and the refusal
    names --amend. Rejects refiling a filed item by accident."""
    note(store, "x", id=ID)
    store.triage(ID, state="done", now=NOW)
    for kwargs in ({"state": "discarded"}, {"note": "more"}):
        with pytest.raises(ValueError, match="not open; --amend"):
            store.triage(ID, **kwargs)
    assert store.get(ID).state == "done"


def test_amend_replaces_a_triaged_disposition(store):
    """amend replaces a triaged item's state, targets and note with those
    given, dropping what it replaces, and sets triaged to now; the body and
    every other property stay. It refuses an open item and a call without
    a state. Rejects a correction that merges old and new targets, keeps a
    stale note, or keeps the first triage time."""
    note(store, "move the list\n", id=ID)
    store.triage(
        ID,
        state="filed",
        targets=["arc:tray::wrong.md", "karst:lib:rec"],
        note="first try",
        now=NOW,
    )
    filed = store.get(ID)
    later = NOW + timedelta(days=2)
    amended = store.triage(
        ID, state="filed", targets=["arc:arc::right.md"], amend=True, now=later
    )
    assert (amended.state, amended.targets, amended.note) == (
        "filed",
        ("arc:arc::right.md",),
        None,
    )
    assert amended.triaged == later
    assert amended == replace(
        filed, targets=("arc:arc::right.md",), note=None, triaged=later
    )
    assert store.get(ID) == amended
    store.triage(ID, state="discarded", note="a duplicate", amend=True, now=later)
    assert (store.get(ID).state, store.get(ID).targets) == ("discarded", ())
    with pytest.raises(ValueError, match="corrected state"):
        store.triage(ID, note="only a note", amend=True)
    other = note(store, "still open")["id"]
    with pytest.raises(ValueError, match="open; triage it without --amend"):
        store.triage(other, state="done", amend=True)
    assert store.get(other).state == "open"


def test_a_note_alone_keeps_the_item_open(store):
    """triage with only a note records it and leaves the item open and
    untriaged. Rejects a note that closes or dates the item."""
    note(store, "x", id=ID)
    item = store.triage(ID, note="which project?\nunclear", now=NOW)
    assert (item.state, item.note, item.triaged, item.targets) == (
        "open",
        "which project? unclear",
        None,
        (),
    )
    assert store.get(ID) == item


@pytest.mark.parametrize("fmt", ["md", "org"])
def test_unarchive_brings_an_archived_note_back_with_nothing_lost(tmp_path, fmt):
    """archive takes an open note out of the open list untriaged, recording
    when, and unarchive brings it back to open, recording when; its text,
    hint, parts, device and note stay, and the archive time stays as
    history. A repeat of either changes nothing. Rejects an archive that
    triages the note, and a round trip that loses any of it."""
    store = Store(tmp_path / "data", format=fmt)
    store.put_blob(AUDIO, "audio/webm")
    device = "0123456789abcdef0123456789abcdef"
    fields = {"hint": "garden", "device": device, "source": "phone"}
    store.create(manifest("the shed", [audio_part(AUDIO)], **fields), id=ID, now=NOW)
    store.triage(ID, note="which project?")
    first = store.get(ID)
    # Whole minutes, as an Org timestamp holds them.
    later, last = (NOW.replace(second=0) + timedelta(days=n) for n in (1, 9))
    archived, changed = store.archive(ID, now=later)
    assert changed and (archived.state, archived.archived) == ("archived", later)
    assert (archived.triaged, archived.targets) == (None, ())
    raw = store.item_path(ID).read_bytes()
    assert store.archive(ID, now=last) == (archived, False)
    assert store.item_path(ID).read_bytes() == raw
    back, changed = store.unarchive(ID, now=last)
    assert changed and store.get(ID) == back
    assert back == replace(first, archived=later, unarchived=last)
    assert store.unarchive(ID) == (back, False)


def test_archive_and_unarchive_refuse_a_triaged_or_unknown_note(store):
    """A filed note is refused by archive and by unarchive and stays as it
    was, and an ID no note has is unknown to both. Rejects archiving over a
    triage decision, and bringing a triaged note back to open."""
    note(store, "x", id=ID)
    store.triage(ID, state="filed", targets=["arc:tray::x.md"], now=NOW)
    raw = store.item_path(ID).read_bytes()
    for move in (store.archive, store.unarchive):
        with pytest.raises(StateRefused, match="filed"):
            move(ID)
        with pytest.raises(UnknownItem):
            move("20261103T231620Z-0000")
    assert store.item_path(ID).read_bytes() == raw


def test_triage_takes_an_archived_note_out_of_the_archive(store):
    """An archived note is triaged as an open one is: a note alone keeps it
    archived, a state files it, and the archive time stays. --amend refuses
    it as untriaged. Rejects triage refusing an archived note as not open,
    and a note alone that brings it back."""
    note(store, "x", id=ID)
    store.archive(ID, now=NOW)
    with pytest.raises(ValueError, match="archived; triage it without --amend"):
        store.triage(ID, state="done", amend=True)
    assert store.triage(ID, note="no home yet").state == "archived"
    later = NOW + timedelta(hours=1)
    filed = store.triage(ID, state="filed", targets=["arc:tray::x.md"], now=later)
    assert (filed.state, filed.triaged, filed.archived) == ("filed", later, NOW)
    assert (filed.targets, filed.note) == (("arc:tray::x.md",), "no home yet")


def test_purge_keeps_an_archived_notes_media(store):
    """An archived note's recording is kept however long ago it was
    archived, as an open note's is. Rejects ageing archived media out as a
    triaged note's."""
    note(store, audio=[AUDIO], id=ID, created=NOW - timedelta(days=100))
    store.archive(ID, now=NOW - timedelta(days=90))
    assert store.purge(30, now=NOW) == {"purged": [], "orphans": []}
    assert store.blob_path(digest(AUDIO)) is not None
    assert store.get(ID).purged is None


def test_purge_takes_only_media_no_newer_note_holds(store):
    """purge deletes the blobs and transcriber output that only notes
    triaged more than keep_days ago hold, records PURGED on those notes,
    keeps every transcript and item file, and is idempotent; a blob a newer
    or open note also holds stays, as does one a malformed note names.
    Rejects purging by creation age, touching open notes, or deleting media
    another note still shows."""
    long_ago = NOW - timedelta(days=100)
    shared, alone, recent, malformed = (AUDIO + bytes([n]) for n in range(4))
    photo = png()
    cases = {
        "20260701T000000Z-0001": ("filed", 40, [alone], [photo]),  # purged
        "20260701T000000Z-0002": ("discarded", 31, [shared], []),  # shared, kept
        "20260701T000000Z-0003": ("done", 10, [recent], []),  # recent, kept
        "20260701T000000Z-0004": ("open", None, [shared], []),  # open, kept
        "20260701T000000Z-0005": ("done", 40, [], []),  # text only, untouched
        "20260701T000000Z-0006": ("done", 40, [malformed], []),  # see below
    }
    for id, (state, age, audio, images) in cases.items():
        note(
            store,
            "words" if not audio else "",
            audio=audio,
            images=images,
            id=id,
            created=long_ago,
        )
        if state != "open":
            targets = ["arc:tray::x.md"] if state == "filed" else []
            store.triage(
                id, state=state, targets=targets, now=NOW - timedelta(days=age)
            )
    for data in (alone, shared, recent, malformed):
        store.set_transcript(digest(data), "words\n")
        store.path("transcripts", digest(data)).mkdir()
    bad = store.path("items", "20260701T000000Z-0007.md")
    bad.write_text(f"---\nbroken: sha256:{digest(malformed)}\n---\n")
    before = {id: store.item_path(id).read_bytes() for id in cases}
    blobs = files_under(store.path("blobs"))

    expected = {"purged": ["20260701T000000Z-0001"], "orphans": []}
    errors = []
    assert store.purge(30, now=NOW, dry_run=True, on_error=errors.append) == expected
    assert {id: store.item_path(id).read_bytes() for id in cases} == before
    assert files_under(store.path("blobs")) == blobs and len(errors) == 1

    assert store.purge(30, now=NOW, on_error=errors.append) == expected
    for data in (alone, photo):
        assert store.blob_path(digest(data)) is None
    assert not store.path("transcripts", digest(alone)).exists()
    for data in (shared, recent, malformed):
        assert store.blob_path(digest(data)) is not None
        assert store.path("transcripts", digest(data)).is_dir()
    for data in (alone, shared, recent, malformed):
        assert store.transcript_text(digest(data)) == "words\n"
    for id in cases:
        item = store.get(id)
        assert item.purged == (NOW if id.endswith("1") else None)
        if not id.endswith("1"):
            assert store.item_path(id).read_bytes() == before[id]
    assert len(store.get("20260701T000000Z-0001").parts) == 2
    after = {id: store.item_path(id).read_bytes() for id in cases}
    assert store.purge(30, now=NOW + timedelta(days=1), on_error=errors.append) == {
        "purged": [],
        "orphans": [],
    }
    assert {id: store.item_path(id).read_bytes() for id in cases} == after


def test_purge_removes_orphan_blobs_once_a_day_old(store):
    """A blob no note holds is deleted once it is a day old, and kept while
    younger, so an upload whose note is still on its way survives; storing
    the same bytes again makes it young. Rejects abandoned uploads kept
    forever and a purge racing a note's arrival."""
    young, old = AUDIO + b"young", AUDIO + b"old"
    for data in (young, old):
        store.put_blob(data, "audio/webm")
    day_ago = (NOW - timedelta(days=1, minutes=1)).timestamp()
    os.utime(store.blob_path(digest(old)), (day_ago, day_ago))
    expected = {"purged": [], "orphans": [f"sha256:{digest(old)}"]}
    assert store.purge(30, now=NOW, dry_run=True) == expected
    assert store.blob_path(digest(old)) is not None
    os.utime(store.blob_path(digest(young)), (day_ago, day_ago))
    store.put_blob(young, "audio/webm")
    assert store.purge(30, now=datetime.now(UTC)) == expected
    assert store.blob_path(digest(old)) is None
    assert store.blob_path(digest(young)) is not None


def test_the_store_version_is_recorded_and_enforced(tmp_path):
    """A new store records tray-store/2; a data directory laid out as
    tray-store/1, or naming another version, is refused by reads and writes
    alike, with a message naming the migration. Rejects reading a store
    whose layout tray does not know."""
    store = Store(tmp_path / "data")
    note(store, "x", id=ID)
    assert store.path("version").read_text() == "tray-store/2\n"

    legacy = Store(tmp_path / "legacy")
    legacy.path().mkdir(mode=0o700)
    (legacy.path() / "items").mkdir()
    (legacy.path() / "audio").mkdir()
    for attempt in (
        legacy.scan,
        lambda: legacy.get(ID),
        lambda: legacy.put_blob(AUDIO, "audio/webm"),
        lambda: note(legacy, "y"),
    ):
        with pytest.raises(VersionError, match="tray-store/1.*migrate_store.py"):
            attempt()
    assert sorted(os.listdir(legacy.path())) == [".lock", "audio", "items"]

    store.path("version").write_text("tray-store/3\n")
    with pytest.raises(VersionError, match="tray-store/3"):
        store.scan()


def test_a_store_created_during_a_read_is_not_refused_as_tray_store_1(
    tmp_path, monkeypatch
):
    """A read that finds no version file, and then finds the items directory
    a writer created meanwhile with the store's first note, reads that store.
    Rejects refusing a store being created as a tray-store/1 one."""
    root = tmp_path / "data"
    root.mkdir(mode=0o700)
    reader, writer = Store(root), Store(root)
    path = reader.path
    looked_up = [()]

    def path_after_writer(*parts):
        if parts == ("items",) and looked_up[-1] == ("version",):
            note(writer, "first", id=ID)
        looked_up.append(parts)
        return path(*parts)

    monkeypatch.setattr(reader, "path", path_after_writer)
    assert [item.id for item in reader.scan()] == [ID]


def test_a_failed_rename_leaves_the_previous_file_and_no_temp_files(store, monkeypatch):
    """A write that fails at the rename leaves the old file intact and removes
    its temp file. Rejects in-place writes."""
    note(store, "keep me\n", id=ID)
    path = store.item_path(ID)
    before = path.read_bytes()

    def fail(*args):
        raise OSError("injected rename failure")

    monkeypatch.setattr(os, "rename", fail)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="injected"):
        store.triage(ID, state="done", now=NOW)
    with pytest.raises(OSError, match="injected"):
        store.put_blob(AUDIO, "audio/webm")
    assert path.read_bytes() == before
    assert item_files(store) == [f"{ID}.md"]
    assert os.listdir(store.path("blobs")) == []


def test_the_store_refuses_lax_permissions(store):
    """The data directory must be owned by the user with mode 0700. Rejects a
    store readable by the group or others."""
    note(store, "x", id=ID)
    for mode in (0o750, 0o701, 0o707):
        store.root.chmod(mode)
        with pytest.raises(ValueError, match="0700"):
            note(store, "y")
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
        note(store, "x", id=ID)
    finally:
        os.umask(old)
    assert store.root.stat().st_mode & 0o777 == 0o700
    assert store.item_path(ID).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("where", ["root", "items", "item"])
def test_the_store_refuses_symlinks(tmp_path, where):
    """A symlinked data directory, items directory or item file is refused.
    Rejects following links out of the private store."""
    real = Store(tmp_path / "real")
    note(real, "x", id=ID)
    if where == "root":
        (tmp_path / "link").symlink_to(tmp_path / "real")
        store = Store(tmp_path / "link")
    else:
        store = Store(tmp_path / "data")
        note(store, "y")
        if where == "items":
            store.path("items").rename(tmp_path / "moved")
            store.path().joinpath("items").symlink_to(tmp_path / "moved")
        else:
            store.path("items", f"{ID}.md").symlink_to(real.item_path(ID))
    with pytest.raises(ValueError, match="Symlinks"):
        store.get(ID)
    with pytest.raises(ValueError, match="Symlinks"):
        store.triage(ID, note="x")
