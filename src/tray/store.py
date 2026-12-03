"""The note store: a private directory whose files are replaced whole under a
lock.

Its layout, tray-store/2, is named by the version file at its root:

- items/<ID>.md|org: the notes;
- blobs/<hex>.<ext>: recordings and photos, by the SHA-256 of their bytes;
- transcripts/<hex>.json: a recording's transcript and transcription account.
  A text-only transcript may be in transcripts/<hex>.txt, with legacy
  transcriber output in transcripts/<hex>/;
- state/<hex>.json: a recording's transcription retry state, and
  state/<hex>.lock the lock its attempts hold;
- hints.json: the hint labels, once the list is first edited; until then
  the configuration's list stands for it.
"""

import fcntl
import hashlib
import json
import os
import re
import secrets
import shutil
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .item import (
    ACCEPTED_TAIL,
    CREATED_FORMAT,
    DEVICE,
    DIGEST,
    MINT_ALPHABET,
    SOURCES,
    TARGET,
    TRIAGE_STATES,
    TYPES,
    Item,
    Part,
    check_body,
    check_id,
    first_line,
    id_time,
    is_count,
    iso_time,
    one_line,
    parse,
    render,
)
from .media import MAX_BLOB, image_size, sniff

STORE_VERSION = "tray-store/2"
MIGRATION = "scripts/migrate_store.py"
LEGACY = ("items", "audio", "state")
DIRECTORIES = ("items", "blobs", "transcripts", "state")
ITEM_FILE = re.compile(rf"(\d{{8}}T\d{{6}}Z-{ACCEPTED_TAIL})\.(md|org)")
BLOB_FILE = re.compile(r"([0-9a-f]{64})\.([0-9a-z]+)")
HEX = re.compile(r"[0-9a-f]{64}")
EXTENSIONS = {extension: type for type, (_, extension) in TYPES.items()}
TAIL = re.compile(r"[0-9a-z]{4}", re.IGNORECASE)
# The Crockford look-alikes a person may type for a digit.
LOOK_ALIKES = str.maketrans("oil", "011")
TRANSCRIPT_SCHEMA = "tray-transcript/1"
RETRY_SCHEMA = "tray-transcribe-state/2"
RETRY_KEYS = ("attempts", "next_at", "last_exit", "last_error")
NOTE_SCHEMA = "tray-note/2"
# The manifests taken: tray-note/2, and tray-note/1, which has no device.
NOTE_SCHEMAS = ("tray-note/1", NOTE_SCHEMA)
NOTE_KEYS = ("schema", "created", "source", "device", "hint", "text", "parts")
NOTE_PART_KEYS = ("kind", "blob", "type", "duration", "width", "height")
MAX_PARTS = 32
HINTS_SCHEMA = "tray-hints/1"
HINTS_FILE = "hints.json"
HINTS_TIMELINE = re.compile(r"[0-9a-f]{16}")
# The most hint labels the list holds: as many as the phone's row shows.
MAX_HINTS = 16
# How long a blob no note holds is kept: room for its note to arrive.
ORPHAN_AGE = timedelta(days=1)
# How much of an image is read to find its size.
IMAGE_HEAD = 1024 * 1024


class ConflictError(ValueError):
    """An ID that already holds a different manifest."""


class MissingBlobs(ValueError):
    """A manifest naming blobs the store does not hold."""

    def __init__(self, missing):
        super().__init__(f"missing blobs: {', '.join(missing)}")
        self.missing = missing


class UnknownItem(ValueError):
    """An ID no note has."""


class NotThisDevice(ValueError):
    """A note another device sent, or no device did."""


class StateRefused(ValueError):
    """A note whose state does not allow the change asked for."""


class TypeRefused(ValueError):
    """Bytes whose type is not in the allowed list, or not the type named."""


class HintRefused(ValueError):
    """A hint label that is no label, being empty, or a place in the list
    that is no place."""


class HintConflict(HintRefused):
    """A hint label the list cannot take: one it holds already, or one past
    MAX_HINTS."""


class UnknownHint(ValueError):
    """A hint label the list does not hold."""


class StoreFault(ValueError):
    """A fault of the store itself, whatever the request that met it."""


class StoreUnusable(StoreFault):
    """A store that cannot be used at all until it is repaired: a root not
    private to its owner, or a symlink where a store path should be."""


class VersionError(StoreUnusable):
    """A data directory holding another version of the store."""


class Damaged(StoreFault):
    """A file in the store that does not read as what it should hold."""


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def utc_now(now=None):
    return (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)


def mint_id(now):
    suffix = "".join(secrets.choice(MINT_ALPHABET) for _ in range(4))
    return f"{now:%Y%m%dT%H%M%SZ}-{suffix}"


def canonical(value):
    """A JSON value as canonical text: keys sorted, no whitespace, and every
    character outside printable ASCII escaped."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def manifest_digest(manifest):
    """The digest a note records: the SHA-256 of its canonical manifest."""
    return "sha256:" + hashlib.sha256(canonical(manifest).encode()).hexdigest()


def receipt(item):
    return {
        "schema": "tray-receipt/3",
        "id": item.id,
        "digest": item.digest,
        "state": item.state,
    }


def blob_receipt(hex, type, size):
    return {
        "schema": "tray-blob/1",
        "blob": f"sha256:{hex}",
        "type": type,
        "size": size,
    }


def require(condition, message):
    """Raise ValueError with message unless condition holds."""
    if not condition:
        raise ValueError(message)


def _optional_count(spec, key, least):
    value = spec.get(key)
    if value is not None and not is_count(value, least):
        raise ValueError(f"a part's {key} must be a whole number of at least {least}")
    return value


def hint_label(value):
    """VALUE as a hint label: one line, its whitespace runs collapsed, and
    not empty. Raises HintRefused for anything else."""
    label = one_line(value) if isinstance(value, str) else ""
    if not label:
        raise HintRefused("a hint label needs at least one letter or sign")
    return label


def seed_hints(names):
    """The labels a configured list of NAMES makes: each as hint_label makes
    it, the first of any that differ only in case, and at most MAX_HINTS."""
    labels = []
    for name in names:
        label = one_line(name)
        if label and label.casefold() not in {held.casefold() for held in labels}:
            labels.append(label)
    return labels[:MAX_HINTS]


def read_manifest(manifest):
    """The fields of a tray-note/2 or tray-note/1 manifest, checked:
    created (a time or None), source, device (or None), hint, text and
    parts, each part a dict of kind, blob, type, duration, width and
    height."""
    require(isinstance(manifest, dict), "the manifest is a JSON object")
    unknown = sorted(set(manifest) - set(NOTE_KEYS))
    if unknown:
        raise ValueError(f"the manifest has unknown keys: {', '.join(unknown)}")
    if manifest.get("schema") not in NOTE_SCHEMAS:
        raise ValueError(f"the manifest's schema must be {' or '.join(NOTE_SCHEMAS)}")
    device = manifest.get("device")
    if device is not None:
        require(manifest["schema"] != "tray-note/1", "a tray-note/1 has no device")
        require(
            isinstance(device, str) and DEVICE.fullmatch(device),
            "device must be 32 lowercase hex digits",
        )
    created = manifest.get("created")
    if created is not None:
        if not isinstance(created, str) or not CREATED_FORMAT.fullmatch(created):
            raise ValueError("created must be ISO 8601 UTC ending in Z")
        try:
            stamp = datetime.fromisoformat(created.removesuffix("Z"))
        except ValueError:
            raise ValueError("created is not a valid time") from None
        created = stamp.replace(tzinfo=UTC, microsecond=0)
    source = manifest.get("source")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    hint = manifest.get("hint")
    if hint is not None and not isinstance(hint, str):
        raise ValueError("hint must be a string")
    text = manifest.get("text", "")
    require(isinstance(text, str), "text must be a string")
    check_body(text)
    parts = manifest.get("parts", [])
    if not isinstance(parts, list) or len(parts) > MAX_PARTS:
        raise ValueError(f"parts must be a list of at most {MAX_PARTS}")
    specs = []
    for spec in parts:
        require(isinstance(spec, dict), "a part is a JSON object")
        unknown = sorted(set(spec) - set(NOTE_PART_KEYS))
        if unknown:
            raise ValueError(f"a part has unknown keys: {', '.join(unknown)}")
        kind, blob, type = spec.get("kind"), spec.get("blob"), spec.get("type")
        if not (isinstance(blob, str) and DIGEST.fullmatch(blob)):
            raise ValueError("a part's blob must be sha256:<lowercase hex>")
        if type not in TYPES:
            raise ValueError(f"a part's type must be one of {', '.join(TYPES)}")
        if TYPES[type][0] != kind:
            raise ValueError(f"a {type} part is of kind {TYPES[type][0]}")
        audio = kind == "audio"
        for key in ("duration",) if not audio else ("width", "height"):
            if spec.get(key) is not None:
                raise ValueError(f"an {kind} part has no {key}")
        specs.append(
            {
                "kind": kind,
                "blob": blob,
                "type": type,
                "duration": _optional_count(spec, "duration", 0),
                "width": _optional_count(spec, "width", 1),
                "height": _optional_count(spec, "height", 1),
            }
        )
    if not text.strip() and not specs:
        raise ValueError("a note needs text or a part")
    return {
        "created": created,
        "source": source,
        "device": device,
        "hint": one_line(hint or "") or None,
        "text": text,
        "parts": specs,
    }


class Store:
    def __init__(self, root, format="md"):
        self.root = Path(root).absolute()
        self.format = format
        self.on_write = []

    def path(self, *parts):
        path = self.root
        for part in ("", *parts):
            path = path / part
            if path.is_symlink():
                raise StoreUnusable(
                    f"Symlinks are not supported in the tray store: {path}"
                )
        return path

    def check_root(self):
        root = self.path()
        if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise StoreUnusable(
                f"{root} must be owned by the current user with mode 0700"
            )

    def check_version(self, create=False):
        """Refuse a data directory holding another version of the store. A
        directory with no version and no store in it is new: with create its
        version is written.

        locked writes the version before any directory, so a legacy name
        beside a missing version marks tray-store/1 only if the version is
        still missing once the name is seen; otherwise a writer created the
        store meanwhile."""
        found = self._read_version()
        if found is None and any(self.path(name).exists() for name in LEGACY):
            found = self._read_version()
            if found is None:
                raise VersionError(
                    f"{self.root} holds a tray-store/1 store; convert it to"
                    f" {STORE_VERSION} with {MIGRATION} from the tray sources"
                )
        if found is None:
            if create:
                self.write(self.path("version"), f"{STORE_VERSION}\n".encode())
            return
        if found != STORE_VERSION:
            raise VersionError(
                f"{self.root} holds a store of version {found!r}; tray reads"
                f" {STORE_VERSION}"
            )

    def _read_version(self):
        """The version file's content, or None when there is none."""
        try:
            return self.path("version").read_text("utf-8").strip()
        except FileNotFoundError:
            return None

    def _check(self):
        """Whether the store exists, after checking its root and version."""
        if not self.path().exists():
            return False
        self.check_root()
        self.check_version()
        return True

    @contextmanager
    def locked(self):
        root = self.path()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.check_root()
        fd = os.open(self.path(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.check_version(create=True)
            for name in DIRECTORIES:
                self.path(name).mkdir(exist_ok=True, mode=0o700)
            yield

    def write(self, path, data):
        """Replace path with data atomically: an O_EXCL temp file beside it,
        fsynced, renamed over it, then the directory fsynced. Each callable in
        on_write is then called."""
        temp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.rename(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        sync_dir(path.parent)
        for callback in self.on_write:
            callback()

    # Notes

    def item_path(self, id):
        """The path of the item file with this ID, or None when there is none."""
        check_id(id)
        if not self._check():
            return None
        found = [
            path
            for fmt in ("md", "org")
            if (path := self.path("items", f"{id}.{fmt}")).exists()
        ]
        if len(found) > 1:
            raise Damaged(f"item {id} exists as both {found[0]} and {found[1]}")
        return found[0] if found else None

    def resolve(self, typed):
        """The full ID a person means by typed: a full ID is itself, and a
        bare four-character tail is the one note whose ID ends in it, matched
        case-insensitively, then with look-alikes read as digits when nothing
        matches as typed. Reads only the names in the items directory."""
        if not TAIL.fullmatch(typed):
            return check_id(typed)
        ids = self._ids()
        tail = typed.lower()
        for candidate in dict.fromkeys((tail, tail.translate(LOOK_ALIKES))):
            found = sorted((id for id in ids if id[-4:] == candidate), reverse=True)
            if len(found) == 1:
                return found[0]
            if found:
                raise ValueError(
                    f"several notes end in {typed}: {', '.join(found)};"
                    " give the full ID"
                )
        raise UnknownItem(f"no item {typed}")

    def _ids(self):
        """The ID of every item file, by name alone."""
        items = self.path("items")
        if not self._check() or not items.exists():
            return set()
        return {
            match[1]
            for name in os.listdir(items)
            if (match := ITEM_FILE.fullmatch(name))
        }

    def read(self, id):
        """The item's path, raw bytes and parsed item."""
        path = self.item_path(id)
        if path is None:
            raise UnknownItem(f"no item {id}")
        return path, *self._load(path)

    def _load(self, path, *, transcript_states=True):
        raw = path.read_bytes()
        try:
            item = parse(raw, path.suffix[1:])
        except ValueError as error:
            raise Damaged(f"{path}: {error}") from error
        if item.id != path.stem:
            raise Damaged(f"{path}: the ID property is {item.id}")
        if transcript_states:
            parts = tuple(
                replace(part, transcript=state)
                if part.kind == "audio"
                and (state := self.transcript_state(part.hex)) != part.transcript
                else part
                for part in item.parts
            )
            if parts != item.parts:
                item = replace(item, parts=parts)
        return raw, item

    def get(self, id):
        return self.read(id)[2]

    def _item_files(self):
        items = self.path("items")
        if not self._check() or not items.exists():
            return []
        return sorted(
            self.path("items", path.name)
            for path in items.iterdir()
            if ITEM_FILE.fullmatch(path.name)
        )

    def scan(self, on_error=None, *, transcript_states=True):
        """Every item, oldest first. A malformed file raises, or is passed to
        on_error as a message and skipped."""
        found = []
        for path in self._item_files():
            try:
                found.append(self._load(path, transcript_states=transcript_states)[1])
            except (ValueError, OSError) as error:
                if on_error is None:
                    raise
                on_error(str(error))
        return sorted(found, key=lambda item: item.id)

    def create(self, manifest, id=None, now=None):
        """Store a note from a tray-note/2 manifest whose blobs the store
        holds; returns its receipt and whether it was created. The same ID
        with the same manifest returns the stored receipt; another manifest
        raises ConflictError, and absent blobs MissingBlobs."""
        fields = read_manifest(manifest)
        digest = manifest_digest(manifest)
        if id is not None:
            check_id(id)
        now = utc_now(now)
        with self.locked():
            while id is None:
                candidate = mint_id(now)
                if self.item_path(candidate) is None:
                    id = candidate
            existing = self.item_path(id)
            if existing is not None:
                stored = self._load(existing)[1]
                if stored.digest != digest:
                    raise ConflictError(
                        f"item {id} already exists with a different manifest"
                    )
                return receipt(stored), False
            missing = [
                spec["blob"]
                for spec in fields["parts"]
                if self.blob_path(spec["blob"].removeprefix("sha256:")) is None
            ]
            if missing:
                raise MissingBlobs(list(dict.fromkeys(missing)))
            item = Item(
                id=id,
                created=fields["created"] or id_time(id),
                source=fields["source"],
                device=fields["device"],
                hint=fields["hint"],
                parts=[self._held_part(spec) for spec in fields["parts"]],
                state="open",
                digest=digest,
                body=fields["text"],
                format=self.format,
            )
            self.write(self.path("items", f"{id}.{self.format}"), render(item))
            return receipt(item), True

    def _held_part(self, spec):
        """The part a manifest's part becomes, from the blob the store holds."""
        hex = spec["blob"].removeprefix("sha256:")
        path = self.blob_path(hex)
        held = EXTENSIONS[path.suffix[1:]]
        if held != spec["type"]:
            raise ValueError(f"the blob {spec['blob']} is {held}, not {spec['type']}")
        fields = {"kind": spec["kind"], "blob": spec["blob"], "type": held}
        fields["size"] = path.stat().st_size
        if spec["kind"] == "audio":
            fields["duration"] = spec["duration"]
            fields["transcript"] = self.transcript_state(hex)
        else:
            width, height = spec["width"], spec["height"]
            if width is None or height is None:
                with path.open("rb") as image:
                    width, height = image_size(image.read(IMAGE_HEAD), held) or (
                        None,
                        None,
                    )
            fields.update(width=width, height=height)
        return Part(**fields)

    def triage(self, id, state=None, targets=(), note=None, now=None, amend=False):
        """Record a disposition of an untriaged item, open or archived: a
        state with its targets and note, or a note alone, which leaves its
        state as it is. With amend, correct a triaged item's disposition
        instead: its state, targets and note are replaced, and it is
        triaged again now, by no device."""
        targets = tuple(targets)
        note = one_line(note) if note is not None else None
        if amend and state is None:
            raise ValueError("amending needs the corrected state")
        if state is None:
            if targets or not note:
                raise ValueError(
                    "without a state, triage takes a note and nothing else"
                )
        elif state not in TRIAGE_STATES:
            raise ValueError(f"state must be one of {', '.join(TRIAGE_STATES)}")
        elif state == "filed" and not targets:
            raise ValueError("filed needs at least one target")
        for target in targets:
            if not (TARGET.fullmatch(target) and target.isprintable()):
                raise ValueError(
                    f"invalid target {target!r}: expected <kind>:<address>"
                )
        with self.locked():
            path, _, item = self.read(id)
            triaged = item.state in TRIAGE_STATES
            if amend and not triaged:
                raise ValueError(
                    f"item {id} is {item.state}; triage it without --amend"
                )
            if not amend and triaged:
                raise ValueError(
                    f"item {id} is {item.state}, not open; --amend corrects it"
                )
            changes = {"note": note if amend else note or item.note}
            if state is not None:
                changes.update(state=state, targets=targets, triaged=utc_now(now))
                changes.update(discarded_by=None)
            updated = replace(item, **changes)
            self.write(path, render(updated))
            return updated

    def archive(self, id, now=None):
        """Archive an open note: it leaves the open list, untriaged, and
        records when. Returns the note and whether it changed: an archived
        note is left as it is. Raises UnknownItem, or StateRefused for a
        triaged note."""
        return self._move(id, "open", "archived", "archived", now)

    def unarchive(self, id, now=None):
        """Bring an archived note back to open, recording when; nothing
        else of it changes. Returns the note and whether it changed: an open
        note is left as it is. Raises UnknownItem, or StateRefused for a
        triaged note."""
        return self._move(id, "archived", "open", "unarchived", now)

    def _move(self, id, before, after, stamp, now):
        """Move ID from the state BEFORE to AFTER, recording the time in
        STAMP; a note in AFTER already is left as it is."""
        with self.locked():
            path, _, item = self.read(id)
            if item.state == after:
                return item, False
            if item.state != before:
                raise StateRefused(f"item {id} is {item.state}, not {before}")
            updated = replace(item, state=after, **{stamp: utc_now(now)})
            self.write(path, render(updated))
            return updated, True

    def _device_note(self, id, device):
        """The path and note of ID, which DEVICE must have sent."""
        if not (isinstance(device, str) and DEVICE.fullmatch(device)):
            raise ValueError("device must be 32 lowercase hex digits")
        path, _, item = self.read(id)
        if item.device != device:
            raise NotThisDevice(f"item {id} was not sent by this device")
        return path, item

    def discard(self, id, device, now=None):
        """Discard an open note DEVICE sent, recording that DEVICE did.
        Returns the note and whether it changed: a note DEVICE discarded
        already is left as it is. Raises UnknownItem, NotThisDevice, or
        StateRefused for a note in any other state."""
        with self.locked():
            path, item = self._device_note(id, device)
            if item.state == "discarded" and item.discarded_by == device:
                return item, False
            if item.state != "open":
                raise StateRefused(f"item {id} is {item.state}, not open")
            updated = replace(
                item, state="discarded", triaged=utc_now(now), discarded_by=device
            )
            self.write(path, render(updated))
            return updated, True

    def restore(self, id, device):
        """Reopen a note DEVICE sent and discarded, while every blob it
        holds is kept: its state, triage time and discarder are dropped,
        and any note it had while open stays. Returns the note and whether
        it changed: an open note is left as it is. Raises UnknownItem,
        NotThisDevice, or StateRefused for a note triaged otherwise or
        whose media has been purged."""
        with self.locked():
            path, item = self._device_note(id, device)
            if item.state == "open":
                return item, False
            if item.state != "discarded" or item.discarded_by != device:
                raise StateRefused(
                    f"item {id} is {item.state} by a triage, not by this device"
                )
            held = all(self.blob_path(part.hex) is not None for part in item.parts)
            if item.purged is not None or not held:
                raise StateRefused(f"item {id} has had its media purged")
            updated = replace(
                item, state="open", targets=(), triaged=None, discarded_by=None
            )
            self.write(path, render(updated))
            return updated, True

    # Hints

    def hints_snapshot(self, seed=()):
        """The hint labels in their order and their store snapshot identity
        (labels, revision, timeline):
        - (seed_hints(seed), 0, None) while the configured SEED stands for the list;
        - (labels, revision, timeline) for a versioned hints.json, where revision
          moves up by 1 within a timeline on each persisted edit;
        - (labels, None, None) for a legacy hints.json without revision metadata."""
        path = self.path(HINTS_FILE)
        if not self._check():
            return seed_hints(seed), 0, None
        try:
            held = json.loads(path.read_bytes())
        except FileNotFoundError:
            return seed_hints(seed), 0, None
        except ValueError as error:
            raise Damaged(f"{path}: {error}") from error
        if not isinstance(held, dict):
            held = {}
        labels = held.get("hints")
        has_version = "revision" in held or "timeline" in held
        revision = held.get("revision") if has_version else None
        timeline = held.get("timeline") if has_version else None
        version_ok = not has_version or (
            is_count(revision, 1)
            and isinstance(timeline, str)
            and HINTS_TIMELINE.fullmatch(timeline) is not None
        )
        if (
            held.get("schema") != HINTS_SCHEMA
            or not isinstance(labels, list)
            or not all(isinstance(label, str) and label for label in labels)
            or any(label != one_line(label) for label in labels)
            or not version_ok
        ):
            raise Damaged(f"{path}: expected {HINTS_SCHEMA}, a list of labels")
        return labels, revision, timeline

    def hints(self, seed=()):
        """The hint labels in their order: the store's list once it has
        one, else the configured list SEED's (seed_hints)."""
        return self.hints_snapshot(seed)[0]

    def add_hint_snapshot(self, label, seed=(), at=None):
        """Add LABEL to the hint labels, at index AT or at the end; answers
        (labels, revision, timeline). Raises HintRefused for an empty label or
        a place that is not a whole number, and HintConflict for a label the
        list holds in any case, or one past MAX_HINTS."""
        label = hint_label(label)
        if at is not None and not is_count(at):
            raise HintRefused("a hint's place is a whole number from 0")
        with self.locked():
            labels, revision, timeline = self.hints_snapshot(seed)
            if label.casefold() in {held.casefold() for held in labels}:
                raise HintConflict(f"{label} is already a hint")
            if len(labels) >= MAX_HINTS:
                raise HintConflict(f"the list holds at most {MAX_HINTS} hints")
            labels.insert(len(labels) if at is None else at, label)
            revision, timeline = self._next_hints_version(revision, timeline)
            self._write_hints(labels, revision, timeline)
            return labels, revision, timeline

    def add_hint(self, label, seed=(), at=None):
        """Add LABEL to the hint labels, at index AT or at the end; answers
        the list."""
        return self.add_hint_snapshot(label, seed, at)[0]

    def remove_hint_snapshot(self, label, seed=()):
        """Take LABEL out of the hint labels; answers (labels, revision, timeline).
        Raises UnknownHint for a label the list does not hold. Notes that
        carry it keep it."""
        label = one_line(label) if isinstance(label, str) else ""
        with self.locked():
            labels, revision, timeline = self.hints_snapshot(seed)
            if label not in labels:
                raise UnknownHint(f"{label or 'that'} is not a hint")
            labels.remove(label)
            revision, timeline = self._next_hints_version(revision, timeline)
            self._write_hints(labels, revision, timeline)
            return labels, revision, timeline

    def remove_hint(self, label, seed=()):
        """Take LABEL out of the hint labels; answers the list."""
        return self.remove_hint_snapshot(label, seed)[0]

    @staticmethod
    def _next_hints_version(revision, timeline):
        if timeline is None or revision is None or revision == 0:
            return 1, secrets.token_hex(8)
        return revision + 1, timeline

    def _write_hints(self, labels, revision, timeline):
        held = {
            "schema": HINTS_SCHEMA,
            "hints": labels,
            "revision": revision,
            "timeline": timeline,
        }
        data = json.dumps(held, ensure_ascii=False, indent=2) + "\n"
        self.write(self.path(HINTS_FILE), data.encode("utf-8"))

    # Blobs

    def blob_path(self, hex):
        """The path of the blob with this hex digest, or None when the store
        does not hold it."""
        if not HEX.fullmatch(hex):
            raise ValueError(f"invalid blob digest {hex!r}")
        if not self._check():
            return None
        for extension in EXTENSIONS:
            path = self.path("blobs", f"{hex}.{extension}")
            if path.is_file():
                return path
        return None

    def put_blob(self, data, type, hex=None):
        """Store bytes of an allowed type under their digest, which must be
        hex when given. Returns the tray-blob/1 receipt and whether the blob
        is new; a blob already held is kept, and counts as new-born for the
        orphan purge."""
        actual = hashlib.sha256(data).hexdigest()
        if hex is not None and hex != actual:
            raise ValueError("the bytes do not match their digest")
        if not data:
            raise ValueError("the blob is empty")
        if len(data) > MAX_BLOB:
            raise ValueError("the blob exceeds 64 MiB")
        if type not in TYPES:
            raise TypeRefused(f"the type must be one of {', '.join(TYPES)}")
        if sniff(data) != type:
            raise TypeRefused(f"the bytes are not {type}")
        with self.locked():
            held = self.blob_path(actual)
            if held is not None:
                os.utime(held)
                return blob_receipt(actual, type, len(data)), False
            self.write(self.path("blobs", f"{actual}.{TYPES[type][1]}"), data)
            return blob_receipt(actual, type, len(data)), True

    def _blobs(self):
        """Every held blob as (hex, path)."""
        blobs = self.path("blobs")
        if not blobs.exists():
            return []
        found = []
        for path in sorted(blobs.iterdir()):
            match = BLOB_FILE.fullmatch(path.name)
            if match and match[2] in EXTENSIONS:
                found.append((match[1], self.path("blobs", path.name)))
        return found

    def purge(self, keep_days, now=None, dry_run=False, on_error=None):
        """Delete the blobs that only notes triaged more than keep_days ago
        hold, with their transcriber output, and record PURGED on those
        notes; delete blobs no note holds once they are ORPHAN_AGE old.
        Transcripts and item files are kept, and a blob any other note
        names, a malformed one included, is never deleted. Returns the
        purged note IDs and the orphan blobs."""
        now = utc_now(now)
        cutoff = now - timedelta(days=keep_days)
        with self.locked():
            old, kept = [], set()
            for path in self._item_files():
                try:
                    raw, item = self._load(path)
                except (ValueError, OSError) as error:
                    if on_error is not None:
                        on_error(str(error))
                    raw, item = path.read_bytes(), None
                if (
                    item is not None
                    and item.state in TRIAGE_STATES
                    and item.triaged is not None
                    and item.triaged < cutoff
                ):
                    old.append(item)
                else:
                    kept.update(re.findall(rb"sha256:([0-9a-f]{64})", raw))
            kept = {hex.decode() for hex in kept}
            held = dict(self._blobs())
            doomed = {part.hex for item in old for part in item.parts} - kept
            named = kept | {part.hex for item in old for part in item.parts}
            orphans = [
                hex
                for hex, path in held.items()
                if hex not in named
                and datetime.fromtimestamp(path.stat().st_mtime, UTC) < now - ORPHAN_AGE
            ]
            purged = [
                item
                for item in old
                if item.purged is None
                and item.parts
                and all(part.hex in doomed for part in item.parts)
            ]
            result = {
                "purged": [item.id for item in purged],
                "orphans": [f"sha256:{hex}" for hex in orphans],
            }
            if dry_run:
                return result
            for hex in sorted(doomed & set(held)) + orphans:
                output = self.path("transcripts", hex)
                if output.is_dir():
                    shutil.rmtree(output)
                held[hex].unlink()
            sync_dir(self.path("blobs"))
            sync_dir(self.path("transcripts"))
            for item in purged:
                path = self.item_path(item.id)
                self.write(path, render(replace(item, purged=now)))
            return result

    # Transcripts

    def transcript_state(self, hex):
        """The state of a recording's current transcript and retry."""
        if self.retry(hex) is not None:
            return "failed"
        if any(
            self.path("transcripts", f"{hex}.{ext}").is_file()
            for ext in ("json", "txt")
        ):
            return "done"
        return "pending"

    def _structured_transcript(self, hex):
        path = self.path("transcripts", f"{hex}.json")
        try:
            record = json.loads(path.read_bytes())
        except FileNotFoundError:
            return None
        except ValueError as error:
            raise Damaged(f"{path}: invalid transcript JSON") from error
        if (
            not isinstance(record, dict)
            or record.get("schema") != TRANSCRIPT_SCHEMA
            or not isinstance(record.get("revision"), str)
            or not isinstance(record.get("text"), str)
            or "account" not in record
        ):
            raise Damaged(f"{path}: expected schema {TRANSCRIPT_SCHEMA}")
        return record

    def _legacy_text(self, hex):
        try:
            return self.path("transcripts", f"{hex}.txt").read_text("utf-8")
        except FileNotFoundError:
            return None

    def transcript_text(self, hex):
        """A recording's transcript, or None before it is written."""
        record = self._structured_transcript(hex)
        return self._legacy_text(hex) if record is None else record["text"]

    def set_transcript(self, hex, text, *, account=None):
        """Publish the transcript and account in one replacement. Its revision
        supersedes retries for the previous transcript, even if cleanup or
        updating the note headers is interrupted. No note's body changes."""
        check_body(text)
        with self.locked():
            path = self.path("transcripts", f"{hex}.json")
            record = {
                "schema": TRANSCRIPT_SCHEMA,
                "revision": secrets.token_hex(16),
                "text": text,
                "account": account,
            }
            self.write(
                path, (json.dumps(record, allow_nan=False) + "\n").encode("utf-8")
            )
            self._set_retry(hex, None)
            return self._mark(hex, "done")

    def fail_transcript(self, hex, entry):
        """Record a failed attempt's retry entry for a recording: attempts,
        next_at (an ISO time, or None for no automatic retry), last_exit and
        last_error; and mark its part failed in every note holding it."""
        if sorted(entry) != sorted(RETRY_KEYS):
            raise ValueError(f"a retry entry has exactly {', '.join(RETRY_KEYS)}")
        with self.locked():
            record = self._structured_transcript(hex)
            revision = record and record["revision"]
            self._set_retry(hex, entry, revision)
            return self._mark(hex, "failed")

    def _mark(self, hex, state):
        """Set the transcript state of the audio parts holding hex."""
        changed = []
        for item in self.scan(on_error=lambda _: None, transcript_states=False):
            parts = tuple(
                replace(part, transcript=state)
                if part.kind == "audio" and part.hex == hex
                else part
                for part in item.parts
            )
            if parts != item.parts:
                self.write(self.item_path(item.id), render(replace(item, parts=parts)))
                changed.append(item.id)
        return changed

    def retry(self, hex):
        """A recording's transcription retry entry, or None."""
        entry = self._retry_record(hex)
        if entry is None:
            return None
        return self._matching_retry(entry, self._structured_transcript(hex))

    def _retry_record(self, hex):
        path = self.path("state", f"{hex}.json")
        try:
            state = json.loads(path.read_bytes())
        except FileNotFoundError:
            return None
        except ValueError as error:
            raise Damaged(f"{path}: {error}") from error
        if not isinstance(state, dict) or state.get("schema") != RETRY_SCHEMA:
            raise Damaged(f"{path}: expected schema {RETRY_SCHEMA}")
        return state

    @staticmethod
    def _matching_retry(entry, record):
        if entry is None or entry.get("transcript_revision") != (
            record and record["revision"]
        ):
            return None
        return {key: entry.get(key) for key in RETRY_KEYS}

    def retries(self):
        """Every recording's retry entry, by hex digest."""
        directory = self.path("state")
        if not self._check() or not directory.exists():
            return {}
        found = {}
        for path in sorted(directory.iterdir()):
            hex = path.name.removesuffix(".json")
            if (
                path.suffix == ".json"
                and HEX.fullmatch(hex)
                and (entry := self.retry(hex)) is not None
            ):
                found[hex] = entry
        return found

    def _set_retry(self, hex, entry, revision=None):
        path = self.path("state", f"{hex}.json")
        if entry is None:
            if path.exists():
                path.unlink()
                sync_dir(path.parent)
            return
        state = {"schema": RETRY_SCHEMA, **{key: entry[key] for key in RETRY_KEYS}}
        if revision is not None:
            state["transcript_revision"] = revision
        data = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        self.write(path, data.encode("utf-8"))

    # Reads

    def first_line(self, item):
        """The note's first line: its text's, else its first transcript's,
        else empty."""
        line = first_line(item.body)
        for part in item.parts:
            if line:
                break
            if part.kind == "audio" and part.transcript == "done":
                line = first_line(self.transcript_text(part.hex) or "")
        return line

    def describe_part(self, part, local=True):
        """A part with its transcript and account, and with local, its
        paths and retry entry."""
        audio = part.kind == "audio"
        state = text = account = retry = None
        if audio:
            entry = self._retry_record(part.hex)
            record = self._structured_transcript(part.hex)
            retry = self._matching_retry(entry, record)
            if record is None:
                text = self._legacy_text(part.hex)
            else:
                text, account = record["text"], record["account"]
            state = (
                "failed"
                if retry is not None
                else "done"
                if text is not None
                else "pending"
            )
        described = {
            "kind": part.kind,
            "blob": part.blob,
            "type": part.type,
            "size": part.size,
            "duration": part.duration,
            "width": part.width,
            "height": part.height,
            "transcript": state,
            "transcript_text": text,
            "transcript_account": account,
        }
        if local:
            path = self.blob_path(part.hex)
            output = self.path("transcripts", part.hex)
            described["path"] = path and str(path)
            described["transcriber_output"] = (
                str(output) if audio and output.is_dir() else None
            )
            described["transcribe"] = retry
        return described

    def describe(self, item, local=True):
        """The tray-item/5 contract: show --json's object, and with local
        false, what the service answers, which names no local path."""
        parts = [self.describe_part(part, local) for part in item.parts]
        line = first_line(item.body) or next(
            (
                opening
                for part in parts
                if part["transcript"] == "done"
                and (opening := first_line(part["transcript_text"]))
            ),
            "",
        )
        described = {"schema": "tray-item/5", "id": item.id}
        if local:
            described["path"] = str(self.path("items", f"{item.id}.{item.format}"))
        described.update(
            {
                "format": item.format,
                "created": iso_time(item.created),
                "source": item.source,
                "device": item.device,
                "hint": item.hint,
                "state": item.state,
                "targets": list(item.targets),
                "triaged": item.triaged and iso_time(item.triaged),
                "archived": item.archived and iso_time(item.archived),
                "unarchived": item.unarchived and iso_time(item.unarchived),
                "discarded_by": item.discarded_by,
                "note": item.note,
                "purged": item.purged and iso_time(item.purged),
                "digest": item.digest,
                "first_line": line,
                "parts": parts,
                "text": item.body,
            }
        )
        return described
