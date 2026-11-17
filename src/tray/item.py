"""Tray notes: the ID, the properties, the parts, and the Markdown and Org
file formats.

A note is one item file: the person's text, which is the file's body and may
be empty, and zero or more parts, each a recording or a photo held as a blob
by its digest. Machines write properties, never the body.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

# An ID is its capture time in UTC and a four-character tail. A tail is minted
# from lowercase Crockford base32, which leaves out i, l, o and u so a tail read
# aloud is not mistaken; any tail of the accepted alphabet stays valid.
MINT_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
ACCEPTED_TAIL = "[0-9a-z]{4}"
ID = re.compile(rf"(\d{{8}}T\d{{6}}Z)-{ACCEPTED_TAIL}")
# A target is <kind>:<address>, the address one token in the destination's own
# grammar, which tray does not parse further.
TARGET = re.compile(r"[a-z][a-z0-9-]*:\S+")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
# A device is 128 random bits in lowercase hex, minted once by the phone app
# that sends a note: it scopes what that app may change, and proves nothing.
DEVICE = re.compile(r"[0-9a-f]{32}")
CREATED_FORMAT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
ORG_TIME = re.compile(r"\[(\d{4}-\d{2}-\d{2})(?: [^\s\d\]]+)? (\d{1,2}:\d{2})\]")
MD_LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?")
ORG_LINE = re.compile(r":([^:\s]+):(?:\s+(.*))?")

SOURCES = ("phone", "emacs", "cli")
TRANSCRIPTS = ("pending", "done", "failed")
KINDS = ("audio", "image")
# The blob types a part may have: each type's kind and its file extension.
TYPES = {
    "audio/webm": ("audio", "webm"),
    "audio/ogg": ("audio", "ogg"),
    "audio/mp4": ("audio", "m4a"),
    "audio/mpeg": ("audio", "mp3"),
    "audio/wav": ("audio", "wav"),
    "audio/flac": ("audio", "flac"),
    "image/jpeg": ("image", "jpg"),
    "image/png": ("image", "png"),
    "image/webp": ("image", "webp"),
}
# A triage records one of TRIAGE_STATES. Open and archived are untriaged:
# an archived note is out of the open list until it is brought back.
TRIAGE_STATES = ("filed", "done", "discarded")
STATES = ("open", "archived", *TRIAGE_STATES)
FORMATS = ("md", "org")
MAX_BODY = 256 * 1024
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Item fields in file order. A field's Markdown key is its name ("target" for
# targets) and its Org key the same in upper case.
PROPERTIES = (
    "id",
    "created",
    "source",
    "device",
    "hint",
    "parts",
    "state",
    "targets",
    "triaged",
    "archived",
    "unarchived",
    "discarded_by",
    "note",
    "purged",
    "digest",
)
REQUIRED = ("id", "created", "source", "state")
TIMES = ("created", "triaged", "archived", "unarchived", "purged")
DELIMITERS = {"md": ("---", "---"), "org": (":PROPERTIES:", ":END:")}


def valid_id(value):
    match = ID.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return False
    try:
        datetime.strptime(match[1], "%Y%m%dT%H%M%SZ")
    except ValueError:
        return False
    return True


def check_id(value):
    if not valid_id(value):
        raise ValueError(f"invalid item ID {value!r}: expected YYYYMMDDTHHMMSSZ-xxxx")
    return value


def id_time(value):
    """The UTC time an item ID encodes."""
    stamp = ID.fullmatch(check_id(value))[1]
    return datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def first_line(body):
    """The body's first non-blank line, stripped."""
    return next((line.strip() for line in body.splitlines() if line.strip()), "")


def one_line(text):
    """Collapse text to one line: control characters and whitespace runs become one space."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def placeholder(parts):
    """What stands for a note's first line when neither its text nor a
    transcript has one."""
    states = {part.transcript for part in parts if part.kind == "audio"}
    images = sum(part.kind == "image" for part in parts)
    if "pending" in states:
        return "(transcribing)"
    if "failed" in states:
        return "(transcription failed)"
    if images:
        return "(photo)" if images == 1 else f"({images} photos)"
    return "(no speech)" if states else "(empty)"


def holds(text, parts):
    """What a note holds, in a few words: "text", "voice", "2 photos",
    joined by "+"."""
    counts = [
        (sum(part.kind == "audio" for part in parts), "voice", "voice"),
        (sum(part.kind == "image" for part in parts), "photo", "photos"),
    ]
    words = ["text"] if text.strip() else []
    for count, one, many in counts:
        if count:
            words.append(one if count == 1 else f"{count} {many}")
    return "+".join(words)


def check_body(body):
    if "\0" in body:
        raise ValueError("the body contains a NUL byte")
    if len(body.encode("utf-8")) > MAX_BODY:
        raise ValueError("the body exceeds 256 KiB")


def format_duration(seconds):
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def iso_time(stamp):
    return stamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def org_time(stamp):
    stamp = stamp.astimezone(UTC)
    return stamp.strftime(f"[%Y-%m-%d {WEEKDAYS[stamp.weekday()]} %H:%M]")


def parse_iso_time(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def parse_org_time(value):
    match = ORG_TIME.fullmatch(value)
    if not match:
        raise ValueError(f"expected an Org timestamp, got {value!r}")
    stamp = datetime.strptime(f"{match[1]} {match[2]}", "%Y-%m-%d %H:%M")
    return stamp.replace(tzinfo=UTC)


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _is_line(value):
    return isinstance(value, str) and value != "" and value == one_line(value)


def _is_time(value):
    return isinstance(value, datetime) and value.tzinfo is not None


def is_count(value, least=0):
    """Whether value is an integer, not a bool, of at least least."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


PART_FIELDS = (
    "kind",
    "blob",
    "type",
    "size",
    "duration",
    "transcript",
    "width",
    "height",
)


@dataclass(frozen=True, kw_only=True)
class Part:
    """One recording or photo of a note, held as the blob of its digest.
    Construction validates every field.

    size is in bytes, None only when unknown. An audio part has a transcript
    state and may have a duration in whole seconds; an image part may have
    its width and height in pixels."""

    kind: str
    blob: str
    type: str
    size: int | None = None
    duration: int | None = None
    transcript: str | None = None
    width: int | None = None
    height: int | None = None

    def __post_init__(self):
        audio = self.kind == "audio"
        valid = {
            "kind": self.kind in KINDS,
            "blob": _matches(DIGEST, self.blob),
            "type": TYPES.get(self.type, (None,))[0] == self.kind,
            "size": self.size is None or is_count(self.size),
            "duration": self.duration is None or (audio and is_count(self.duration)),
            "transcript": (self.transcript in TRANSCRIPTS)
            if audio
            else (self.transcript is None),
            "width": self.width is None or (not audio and is_count(self.width, 1)),
            "height": self.height is None or (not audio and is_count(self.height, 1)),
        }
        for name, ok in valid.items():
            if not ok:
                raise ValueError(f"invalid part {name}: {getattr(self, name)!r}")

    @property
    def hex(self):
        return self.blob.removeprefix("sha256:")

    @property
    def extension(self):
        return TYPES[self.type][1]

    def to_json(self):
        """The part as a JSON object, without its unset fields."""
        return {
            name: getattr(self, name)
            for name in PART_FIELDS
            if getattr(self, name) is not None
        }

    @classmethod
    def from_json(cls, value):
        if not isinstance(value, dict):
            raise TypeError("a part is a JSON object")
        unknown = sorted(set(value) - set(PART_FIELDS))
        if unknown:
            raise ValueError(f"a part has unknown fields: {', '.join(unknown)}")
        return cls(**value)


def parse_parts(value):
    """The parts of a JSON array."""
    if not isinstance(value, list):
        raise TypeError("expected a JSON array")
    return tuple(Part.from_json(part) for part in value)


@dataclass(frozen=True, kw_only=True)
class Item:
    """One note's file. Construction validates every property; the body is
    the person's text, never a machine's.

    device is the phone app's that sent the note, and discarded_by the
    phone app's that discarded it, which only a discarded note has.
    archived and unarchived are when it was last archived and last brought
    back, kept whatever its state becomes after."""

    id: str
    created: datetime
    source: str
    device: str | None = None
    hint: str | None = None
    parts: tuple[Part, ...] = ()
    state: str
    targets: tuple[str, ...] = ()
    triaged: datetime | None = None
    archived: datetime | None = None
    unarchived: datetime | None = None
    discarded_by: str | None = None
    note: str | None = None
    purged: datetime | None = None
    digest: str | None = None
    body: str = ""
    format: str = "md"
    # Properties tray does not know, as (key, raw value), so a rewrite loses none.
    extra: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "targets", tuple(self.targets))
        object.__setattr__(self, "parts", tuple(self.parts))
        object.__setattr__(self, "extra", tuple(map(tuple, self.extra)))
        valid = {
            "id": valid_id(self.id),
            "created": _is_time(self.created),
            "source": self.source in SOURCES,
            "device": self.device is None or _matches(DEVICE, self.device),
            "hint": self.hint is None or _is_line(self.hint),
            "parts": all(isinstance(part, Part) for part in self.parts),
            "state": self.state in STATES,
            "targets": all(
                _matches(TARGET, target) and target.isprintable()
                for target in self.targets
            ),
            "triaged": self.triaged is None or _is_time(self.triaged),
            "archived": self.archived is None or _is_time(self.archived),
            "unarchived": self.unarchived is None or _is_time(self.unarchived),
            "discarded_by": self.discarded_by is None
            or (_matches(DEVICE, self.discarded_by) and self.state == "discarded"),
            "note": self.note is None or _is_line(self.note),
            "purged": self.purged is None or _is_time(self.purged),
            "digest": self.digest is None or _matches(DIGEST, self.digest),
            "body": isinstance(self.body, str),
            "format": self.format in FORMATS,
        }
        for name, ok in valid.items():
            if not ok:
                raise ValueError(f"invalid {name}: {getattr(self, name)!r}")
        check_body(self.body)


def _key(field, fmt):
    key = "target" if field == "targets" else field
    return key.upper() if fmt == "org" else key


def _split(text, fmt):
    opener, closer = DELIMITERS[fmt]
    lines = text.split("\n")
    if lines[0].strip().upper() != opener:
        raise ValueError(f"the file does not start with {opener}")
    for end, line in enumerate(lines[1:], 1):
        if line.strip().upper() == closer:
            break
    else:
        raise ValueError(f"the header has no closing {closer}")
    rest = lines[end + 1 :]
    if len(rest) > 1 and rest[0] in ("", "\r"):
        rest = rest[1:]
    return lines[1:end], "\n".join(rest)


def _parse_value(field, raw, fmt):
    if field == "parts":
        return parse_parts(json.loads(raw))
    if fmt == "org":
        if field in TIMES:
            return parse_org_time(raw)
        return raw.split() if field == "targets" else raw
    value = json.loads(raw)
    if field == "targets":
        if not isinstance(value, list):
            raise TypeError("expected a JSON array")
        return value
    if not isinstance(value, str):
        raise TypeError("expected a JSON string")
    return parse_iso_time(value) if field in TIMES else value


def parse(data, fmt):
    """Parse an item file's bytes in the given format, "md" or "org". The
    parts are one JSON array in either format."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("the file is not UTF-8") from error
    header, body = _split(text, fmt)
    fields = {_key(field, fmt).lower(): field for field in PROPERTIES}
    pattern = MD_LINE if fmt == "md" else ORG_LINE
    values, extra, seen = {}, [], set()
    for number, line in enumerate(header, 2):
        if not line.strip():
            continue
        match = pattern.fullmatch(line.strip())
        if not match:
            raise ValueError(f"line {number} is not a property")
        key, raw = match[1], (match[2] or "").strip()
        if key.lower() in seen:
            raise ValueError(f"property {key} appears twice")
        seen.add(key.lower())
        field = fields.get(key.lower())
        if field is None:
            extra.append((key, raw))
        elif raw:
            try:
                values[field] = _parse_value(field, raw, fmt)
            except (TypeError, ValueError) as error:
                raise ValueError(f"property {key}: {error}") from error
    missing = [_key(field, fmt) for field in REQUIRED if field not in values]
    if missing:
        raise ValueError(f"missing properties: {', '.join(missing)}")
    return Item(**values, body=body, format=fmt, extra=extra)


def _render_value(item, field):
    value = getattr(item, field)
    if field == "parts":
        return json.dumps([part.to_json() for part in value], ensure_ascii=False)
    if item.format == "org":
        if field in TIMES:
            return org_time(value)
        return " ".join(value) if field == "targets" else value
    if field in TIMES:
        value = iso_time(value)
    return json.dumps(list(value) if field == "targets" else value, ensure_ascii=False)


def render(item):
    """Render an item to the bytes of its file, in the item's own format."""
    opener, closer = DELIMITERS[item.format]
    pairs = [
        (_key(field, item.format), _render_value(item, field))
        for field in PROPERTIES
        if getattr(item, field) not in (None, ())
    ]
    pairs.extend(item.extra)
    if item.format == "org":
        lines = [f"{f':{key}:':<12} {value}".rstrip() for key, value in pairs]
    else:
        lines = [f"{key}: {value}".rstrip() for key, value in pairs]
    header = "".join(f"{line}\n" for line in (opener, *lines, closer))
    return (header + "\n" + item.body).encode("utf-8")
