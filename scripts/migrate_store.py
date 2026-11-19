"""Convert a tray-store/1 data directory to tray-store/2, in place.

    uv run python scripts/migrate_store.py [--dry-run] DATA_DIR

A tray-store/1 directory holds items/, audio/<ID>.webm with the transcriber's
output in audio/<ID>.transcript/, and state/transcribe.json. Each item there
has one payload: typed text, or a recording whose transcript was written into
the body.

- A voice item becomes a note with one audio part. Its recording moves to
  blobs/<hex>.webm, its transcriber output to transcripts/<hex>/, and its
  retry entry to state/<hex>.json. A transcript in the body moves to
  transcripts/<hex>.txt and leaves the body empty; a body that differs from
  the transcriber's own output is the person's text and stays, beside the
  transcript rebuilt from that output.
- A text item keeps its body.
- Every state, target, note, time, hint and unknown property is kept. An
  arc target written as arc:<project>:<entry> takes arc's own address,
  arc:<project>::<entry>, an artifact name gaining its .md.

Nothing is changed until every item has been read. The version file is
written last, so an interrupted run is finished by running it again, and a
second run on a converted directory changes nothing. Run it with the service
stopped; it holds the store's lock while it works.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from tray.item import (
    DELIMITERS,
    MD_LINE,
    ORG_LINE,
    Item,
    Part,
    iso_time,
    parse_iso_time,
    parse_org_time,
    render,
)
from tray.store import (
    ITEM_FILE,
    NOTE_SCHEMA,
    RETRY_KEYS,
    RETRY_SCHEMA,
    STORE_VERSION,
    Store,
    manifest_digest,
    sync_dir,
)
from tray.transcribe import nonnegative_number, transcript_text

V1_ENTRIES = {".lock", "items", "audio", "state"}
# What an interrupted run leaves beside them.
V2_ENTRIES = {"blobs", "transcripts"}
V1_FIELDS = (
    "id",
    "created",
    "source",
    "hint",
    "audio",
    "duration",
    "transcript",
    "state",
    "target",
    "triaged",
    "note",
    "purged",
    "digest",
)
V1_SOURCES = {
    "phone-voice": "phone",
    "phone-text": "phone",
    "emacs": "emacs",
    "cli": "cli",
}
TIMES = ("created", "triaged", "purged")
ARC_TARGET = re.compile(r"arc:([^\s:]+):([^\s:]+)")
ARTIFACT = re.compile(r"\d{8}T\d{6}Z-\S+")


def arc_address(target):
    """A target in arc's address grammar: arc:<project>:<entry> becomes
    arc:<project>::<entry>, with .md added to an artifact name without it.
    Any other target is kept as it is."""
    match = ARC_TARGET.fullmatch(target)
    if not match:
        return target
    project, entry = match.groups()
    if ARTIFACT.fullmatch(entry) and not entry.endswith(".md"):
        entry += ".md"
    return f"arc:{project}::{entry}"


class Refused(Exception):
    """A data directory or item this script does not recognise."""


def split(text, fmt):
    """The header lines and the body of an item file."""
    opener, closer = DELIMITERS[fmt]
    lines = text.split("\n")
    if lines[0].strip().upper() != opener:
        raise Refused(f"the file does not start with {opener}")
    for end, line in enumerate(lines[1:], 1):
        if line.strip().upper() == closer:
            break
    else:
        raise Refused(f"the header has no closing {closer}")
    rest = lines[end + 1 :]
    if len(rest) > 1 and rest[0] in ("", "\r"):
        rest = rest[1:]
    return lines[1:end], "\n".join(rest)


def read_v1(path):
    """A tray-store/1 item file's properties by field name, its unknown
    properties as (key, raw value) and its body; None for a file that is
    already a tray-store/2 note."""
    fmt = path.suffix[1:]
    header, body = split(path.read_bytes().decode("utf-8"), fmt)
    pattern = MD_LINE if fmt == "md" else ORG_LINE
    values, extra = {}, []
    for line in header:
        if not line.strip():
            continue
        match = pattern.fullmatch(line.strip())
        if not match:
            raise Refused(f"not a property line: {line!r}")
        key, raw = match[1], (match[2] or "").strip()
        name = key.lower()
        if name not in V1_FIELDS:
            extra.append((key, raw))
        elif raw:
            values[name] = raw if fmt == "org" else json.loads(raw)
    if "transcript" not in values:
        return None
    for name in TIMES:
        if name in values:
            parse_time = parse_org_time if fmt == "org" else parse_iso_time
            values[name] = parse_time(values[name])
    target = values.get("target", [])
    values["target"] = target.split() if isinstance(target, str) else target
    return values, tuple(extra), body


def seconds(duration):
    numbers = [int(number) for number in duration.split(":")]
    total = 0
    for number in numbers:
        total = total * 60 + number
    return total


def machine_text(output):
    """The transcript rebuilt from a transcriber output directory, or None."""
    if not output.is_dir():
        return None
    try:
        segments = max(output.rglob("segments.jsonl"), key=lambda p: p.stat().st_mtime)
        utterances = []
        for line in segments.read_text("utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, dict) and row.get("kind") == "utterance":
                text, start, end = row.get("text"), row.get("start"), row.get("end")
                if not (
                    isinstance(text, str)
                    and nonnegative_number(start)
                    and nonnegative_number(end)
                ):
                    return None
                utterances.append((text, start, end))
        return transcript_text(utterances)
    except (OSError, ValueError):
        return None


@dataclass
class Plan:
    """What converting one item does: its new file and the moves and
    writes around it, each a line for --dry-run."""

    path: Path
    item: Item
    moves: list = field(default_factory=list)  # (source, destination)
    writes: list = field(default_factory=list)  # (path, bytes)
    lines: list = field(default_factory=list)


def plan_item(store, path, retries):
    read = read_v1(path)
    if read is None:
        return None
    values, extra, body = read
    id = values.get("id")
    if id != path.stem:
        raise Refused(f"{path}: the ID property is {id}")
    source = V1_SOURCES.get(values.get("source"))
    if source is None:
        raise Refused(f"{path}: unknown source {values.get('source')!r}")
    plan = Plan(path=path, item=None)
    relative = path.relative_to(store.root)
    parts = []
    if values["transcript"] != "none":
        audio = store.root / "audio" / f"{id}.webm"
        digest = values.get("digest")
        if audio.is_file():
            hex = hashlib.sha256(audio.read_bytes()).hexdigest()
        elif digest:
            hex = digest.removeprefix("sha256:")
        else:
            raise Refused(f"{path}: no recording and no digest to name it by")
        blob = store.root / "blobs" / f"{hex}.webm"
        output = store.root / "audio" / f"{id}.transcript"
        moved_output = store.root / "transcripts" / hex
        size = None
        if audio.is_file():
            size = audio.stat().st_size
            plan.moves.append((audio, blob))
            plan.lines.append(f"  audio/{id}.webm -> blobs/{hex}.webm")
        elif blob.is_file():
            size = blob.stat().st_size
        else:
            plan.lines.append("  its recording was purged")
        machine = machine_text(output) or machine_text(moved_output)
        if output.is_dir():
            plan.moves.append((output, moved_output))
            plan.lines.append(f"  audio/{id}.transcript/ -> transcripts/{hex}/")
        state = values["transcript"]
        transcript = None
        if state == "done":
            if machine is None or body == machine or not body.strip():
                transcript, body = (machine if not body.strip() else body), ""
            else:
                transcript = machine
                plan.lines.append(
                    "  the body differs from the transcript: kept as text"
                )
            if transcript is None:
                transcript = ""
            plan.writes.append(
                (store.root / "transcripts" / f"{hex}.txt", transcript.encode("utf-8"))
            )
            plan.lines.append(f"  transcript -> transcripts/{hex}.txt")
        entry = retries.get(id)
        if entry is not None:
            state_file = {
                "schema": RETRY_SCHEMA,
                **{k: entry.get(k) for k in RETRY_KEYS},
            }
            data = json.dumps(state_file, ensure_ascii=False, indent=2) + "\n"
            plan.writes.append((store.root / "state" / f"{hex}.json", data.encode()))
            plan.lines.append(f"  retry entry -> state/{hex}.json")
        duration = values.get("duration")
        parts.append(
            Part(
                kind="audio",
                blob=f"sha256:{hex}",
                type="audio/webm",
                size=size,
                duration=seconds(duration) if duration else None,
                transcript=state,
            )
        )
    manifest = {
        "schema": NOTE_SCHEMA,
        "created": iso_time(values["created"]),
        "source": source,
        "text": body,
        "parts": [
            {
                key: value
                for key, value in (
                    ("kind", part.kind),
                    ("blob", part.blob),
                    ("type", part.type),
                    ("duration", part.duration),
                )
                if value is not None
            }
            for part in parts
        ],
    }
    if values.get("hint") is not None:
        manifest["hint"] = values["hint"]
    plan.item = Item(
        id=id,
        created=values["created"],
        source=source,
        hint=values.get("hint"),
        parts=parts,
        state=values["state"],
        targets=[arc_address(target) for target in values["target"]],
        triaged=values.get("triaged"),
        note=values.get("note"),
        purged=values.get("purged"),
        digest=manifest_digest(manifest),
        body=body,
        format=path.suffix[1:],
        extra=extra,
    )
    for old, new in zip(values["target"], plan.item.targets, strict=True):
        if old != new:
            plan.lines.append(f"  target {old} -> {new}")
    kind = "voice note" if parts else "text note"
    plan.lines.insert(0, f"{relative}: {kind}, source {source}")
    return plan


def recognise(root):
    """Whether root needs converting: False when it is already
    tray-store/2. Refuses anything else that is not tray-store/1."""
    if not root.is_dir():
        raise Refused(f"{root} is not a directory")
    stat = root.stat()
    if stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise Refused(f"{root} must be owned by the current user with mode 0700")
    marker = root / "version"
    if marker.exists():
        version = marker.read_text("utf-8").strip()
        if version == STORE_VERSION:
            return False
        raise Refused(f"{root} holds a store of version {version!r}")
    entries = {path.name for path in root.iterdir()}
    unknown = sorted(entries - V1_ENTRIES - V2_ENTRIES)
    if "items" not in entries or unknown:
        what = f"unexpected entries: {', '.join(unknown)}" if unknown else "no items/"
        raise Refused(f"{root} is not a tray-store/1 data directory ({what})")
    return True


def read_retries(root):
    path = root / "state" / "transcribe.json"
    if not path.exists():
        return {}
    state = json.loads(path.read_bytes())
    if not isinstance(state, dict) or state.get("schema") != "tray-transcribe-state/1":
        raise Refused(f"{path}: expected schema tray-transcribe-state/1")
    return state["items"]


def plan_store(store):
    retries = read_retries(store.root)
    plans = []
    for path in sorted((store.root / "items").iterdir()):
        if not ITEM_FILE.fullmatch(path.name):
            continue
        try:
            plan = plan_item(store, path, retries)
        except (ValueError, KeyError, UnicodeDecodeError) as error:
            raise Refused(f"{path}: {error}") from error
        if plan is not None:
            plans.append(plan)
    return plans


def apply(store, plans):
    for name in ("blobs", "transcripts", "state"):
        (store.root / name).mkdir(mode=0o700, exist_ok=True)
    for plan in plans:
        for source, destination in plan.moves:
            if destination.exists():
                if source.is_dir():
                    shutil.rmtree(source)
                else:
                    source.unlink()
            else:
                os.rename(source, destination)
        for path, data in plan.writes:
            if not path.exists():
                store.write(path, data)
        store.write(plan.path, render(plan.item))
    audio = store.root / "audio"
    if audio.is_dir():
        for path in audio.glob("*.transcribe.lock"):
            path.unlink()
    (store.root / "state" / "transcribe.json").unlink(missing_ok=True)
    for name in ("blobs", "transcripts", "state"):
        sync_dir(store.root / name)
    left = sorted(path.name for path in audio.iterdir()) if audio.is_dir() else []
    if audio.is_dir() and not left:
        audio.rmdir()
    store.write(store.root / "version", f"{STORE_VERSION}\n".encode())
    return left


def migrate(root, dry_run=False, out=print):
    store = Store(root)
    if not recognise(store.root):
        out(f"{store.root} is already {STORE_VERSION}; nothing to do")
        return
    lock = os.open(store.root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        plans = plan_store(store)
        for plan in plans:
            for line in plan.lines:
                out(line)
        if (store.root / "state" / "transcribe.json").exists():
            out("state/transcribe.json: removed, its entries kept per recording")
        out(f"version -> {STORE_VERSION}")
        if dry_run:
            out(f"dry run: {len(plans)} items would be converted; nothing changed")
            return
        left = apply(store, plans)
        for name in left:
            out(f"audio/{name}: not a tray-store/1 file; left in place")
        out(f"converted {len(plans)} items to {STORE_VERSION}")
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="say what would change")
    args = parser.parse_args()
    try:
        migrate(args.data_dir.absolute(), args.dry_run)
    except (Refused, OSError) as error:
        print(f"migrate_store: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
