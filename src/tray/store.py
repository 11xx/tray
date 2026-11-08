"""The item store: a private directory whose files are replaced whole under a lock."""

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
    ID_ALPHABET,
    STATES,
    TARGET,
    Item,
    check_body,
    check_id,
    duration_seconds,
    format_duration,
    iso_time,
    one_line,
    parse,
    render,
)

ITEM_FILE = re.compile(r"(\d{8}T\d{6}Z-[0-9a-z]{4})\.(md|org)")
TRIAGE_STATES = tuple(state for state in STATES if state != "open")
RETRY_SCHEMA = "tray-transcribe-state/1"
RETRY_KEYS = ("attempts", "next_at", "last_exit", "last_error")


class ConflictError(ValueError):
    """An ID that already holds a different payload."""


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def utc_now(now=None):
    return (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)


def mint_id(now):
    suffix = "".join(secrets.choice(ID_ALPHABET) for _ in range(4))
    return f"{now:%Y%m%dT%H%M%SZ}-{suffix}"


def receipt(item, created):
    return {
        "id": item.id,
        "sha256": item.digest.removeprefix("sha256:") if item.digest else None,
        "state": item.state,
        "transcript": item.transcript,
        "created": created,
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
                raise ValueError(
                    f"Symlinks are not supported in the tray store: {path}"
                )
        return path

    def check_root(self):
        root = self.path()
        if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise ValueError(f"{root} must be owned by the current user with mode 0700")

    @contextmanager
    def locked(self):
        root = self.path()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.check_root()
        for name in ("items", "audio", "state"):
            self.path(name).mkdir(exist_ok=True, mode=0o700)
        fd = os.open(self.path(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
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

    def item_path(self, id):
        """The path of the item file with this ID, or None when there is none."""
        check_id(id)
        if self.path().exists():
            self.check_root()
        found = [
            path
            for fmt in ("md", "org")
            if (path := self.path("items", f"{id}.{fmt}")).exists()
        ]
        if len(found) > 1:
            raise ValueError(f"item {id} exists as both {found[0]} and {found[1]}")
        return found[0] if found else None

    def read(self, id):
        """The item's path, raw bytes and parsed item."""
        path = self.item_path(id)
        if path is None:
            raise ValueError(f"no item {id}")
        return path, *self._load(path)

    def _load(self, path):
        raw = path.read_bytes()
        try:
            item = parse(raw, path.suffix[1:])
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        if item.id != path.stem:
            raise ValueError(f"{path}: the ID property is {item.id}")
        return raw, item

    def get(self, id):
        return self.read(id)[2]

    def scan(self, on_error=None):
        """Every item, oldest first. A malformed file raises, or is passed to
        on_error as a message and skipped."""
        if not self.path().exists():
            return []
        self.check_root()
        items = self.path("items")
        if not items.exists():
            return []
        found = []
        for path in items.iterdir():
            if not ITEM_FILE.fullmatch(path.name):
                continue
            try:
                found.append(self._load(self.path("items", path.name))[1])
            except (ValueError, OSError) as error:
                if on_error is None:
                    raise
                on_error(str(error))
        return sorted(found, key=lambda item: item.id)

    def create(
        self,
        source,
        body_text=None,
        audio=None,
        hint=None,
        id=None,
        duration=None,
        now=None,
    ):
        """Store a new item from exactly one of body_text and audio bytes.
        Repeating an ID with the same payload returns the stored receipt."""
        if (body_text is None) == (audio is None):
            raise ValueError("an item needs exactly one of text and audio")
        if body_text is not None:
            check_body(body_text)
            if not body_text.strip():
                raise ValueError("the text is empty")
            payload = body_text.encode("utf-8")
        else:
            if not isinstance(audio, bytes) or not audio:
                raise ValueError("the audio is empty")
            payload = audio
        digest = "sha256:" + hashlib.sha256(payload).hexdigest()
        if isinstance(duration, int):
            duration = format_duration(duration)
        now = utc_now(now)
        fields = {
            "created": now,
            "source": source,
            "hint": one_line(hint or "") or None,
            "duration": duration,
            "transcript": "none" if audio is None else "pending",
            "state": "open",
            "digest": digest,
            "body": body_text or "",
            "format": self.format,
        }
        if id is not None:
            check_id(id)
        with self.locked():
            while id is None:
                candidate = mint_id(now)
                if self.item_path(candidate) is None:
                    id = candidate
            if audio is not None:
                fields["audio"] = f"audio/{id}.webm"
            item = Item(id=id, **fields)
            existing = self.item_path(id)
            if existing is not None:
                stored = self._load(existing)[1]
                if stored.digest != digest:
                    raise ConflictError(
                        f"item {id} already exists with a different payload"
                    )
                return receipt(stored, created=False)
            if audio is not None:
                self.write(self.path("audio", f"{id}.webm"), audio)
            self.write(self.path("items", f"{id}.{self.format}"), render(item))
            return receipt(item, created=True)

    def triage(self, id, state=None, targets=(), note=None, now=None):
        """Record a disposition: a state with its targets and note, or a note
        alone, which leaves the item open."""
        targets = tuple(targets)
        note = one_line(note) if note is not None else None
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
            if not TARGET.fullmatch(target):
                raise ValueError(
                    f"invalid target {target!r}: expected kind:place:reference"
                )
        with self.locked():
            path, _, item = self.read(id)
            if item.state != "open":
                raise ValueError(f"item {id} is {item.state}, not open")
            changes = {"note": note or item.note}
            if state is not None:
                changes.update(state=state, targets=targets, triaged=utc_now(now))
            updated = replace(item, **changes)
            self.write(path, render(updated))
            return updated

    def purge(self, keep_days, now=None, dry_run=False, on_error=None):
        """Delete the audio and transcriber output of items triaged more than
        keep_days ago and record PURGED. Open and untriaged items are never
        touched, and items themselves are kept. Returns the purged IDs."""
        now = utc_now(now)
        cutoff = now - timedelta(days=keep_days)
        purged = []
        with self.locked():
            for item in self.scan(on_error):
                if (
                    item.state == "open"
                    or item.triaged is None
                    or item.triaged >= cutoff
                    or item.purged is not None
                ):
                    continue
                purged.append(item.id)
                if dry_run:
                    continue
                audio = self.path("audio", f"{item.id}.webm")
                output = self.path("audio", f"{item.id}.transcript")
                audio.unlink(missing_ok=True)
                if output.exists():
                    shutil.rmtree(output)
                sync_dir(self.path("audio"))
                self.write(self.item_path(item.id), render(replace(item, purged=now)))
        return purged

    def set_transcript(self, id, text):
        """Mark the transcript done and drop the item's retry entry. The text
        becomes the body only while the body is empty or whitespace, so a
        person's edit is never replaced; no other property changes."""
        check_body(text)
        with self.locked():
            path, _, item = self.read(id)
            body = item.body if item.body.strip() else text
            updated = replace(item, body=body, transcript="done")
            self.write(path, render(updated))
            self._set_retry(id, None)
            return updated

    def fail_transcript(self, id, entry):
        """Mark the transcript failed and record the attempt's retry entry:
        attempts, next_at (an ISO time, or None for no automatic retry),
        last_exit and last_error."""
        if sorted(entry) != sorted(RETRY_KEYS):
            raise ValueError(f"a retry entry has exactly {', '.join(RETRY_KEYS)}")
        with self.locked():
            path, _, item = self.read(id)
            self.write(path, render(replace(item, transcript="failed")))
            self._set_retry(id, entry)

    def retries(self):
        """The transcription retry entries by item ID."""
        path = self.path("state", "transcribe.json")
        try:
            state = json.loads(path.read_bytes())
        except FileNotFoundError:
            return {}
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        if not isinstance(state, dict) or state.get("schema") != RETRY_SCHEMA:
            raise ValueError(f"{path}: expected schema {RETRY_SCHEMA}")
        return state["items"]

    def _set_retry(self, id, entry):
        entries = self.retries()
        if entry is None:
            if id not in entries:
                return
            del entries[id]
        else:
            entries[id] = {key: entry[key] for key in RETRY_KEYS}
        state = {"schema": RETRY_SCHEMA, "items": dict(sorted(entries.items()))}
        data = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        self.write(self.path("state", "transcribe.json"), data.encode("utf-8"))

    def describe(self, item, retries=None):
        """The item contract: show --json's object. retries is the result of
        self.retries(), when the caller already holds it."""
        path = self.path("items", f"{item.id}.{item.format}")
        audio = self.path("audio", f"{item.id}.webm")
        output = self.path("audio", f"{item.id}.transcript")
        if retries is None:
            retries = self.retries()
        return {
            "schema": "tray-item/1",
            "id": item.id,
            "path": str(path),
            "format": item.format,
            "created": iso_time(item.created),
            "source": item.source,
            "hint": item.hint,
            "state": item.state,
            "targets": list(item.targets),
            "triaged": item.triaged and iso_time(item.triaged),
            "note": item.note,
            "transcript": item.transcript,
            "audio": str(audio) if audio.is_file() else None,
            "duration": item.duration,
            "duration_seconds": item.duration and duration_seconds(item.duration),
            "transcriber_output": str(output) if output.is_dir() else None,
            "transcribe": retries.get(item.id),
            "purged": item.purged and iso_time(item.purged),
            "digest": item.digest,
            "body": item.body,
        }
