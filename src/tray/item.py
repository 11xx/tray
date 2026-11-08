"""Tray items: the ID, the properties, and the Markdown and Org file formats."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime

ID = re.compile(r"(\d{8}T\d{6}Z)-[0-9a-z]{4}")
ID_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"
TARGET = re.compile(r"[a-z][a-z0-9-]*:[^\s:]+:\S+")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
DURATION = re.compile(r"(\d+):([0-5]\d)(?::([0-5]\d))?")
ORG_TIME = re.compile(r"\[(\d{4}-\d{2}-\d{2})(?: [^\s\d\]]+)? (\d{1,2}:\d{2})\]")
MD_LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?")
ORG_LINE = re.compile(r":([^:\s]+):(?:\s+(.*))?")

SOURCES = ("phone-voice", "phone-text", "emacs", "cli")
TRANSCRIPTS = ("none", "pending", "done", "failed")
STATES = ("open", "filed", "done", "discarded")
FORMATS = ("md", "org")
MAX_BODY = 256 * 1024
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Item fields in file order. A field's Markdown key is its name ("target" for
# targets) and its Org key the same in upper case.
PROPERTIES = (
    "id",
    "created",
    "source",
    "hint",
    "audio",
    "duration",
    "transcript",
    "state",
    "targets",
    "triaged",
    "note",
    "purged",
    "digest",
)
REQUIRED = ("id", "created", "source", "transcript", "state")
TIMES = ("created", "triaged", "purged")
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


def check_body(body):
    if "\0" in body:
        raise ValueError("the body contains a NUL byte")
    if len(body.encode("utf-8")) > MAX_BODY:
        raise ValueError("the body exceeds 256 KiB")


def duration_seconds(duration):
    first, second, third = DURATION.fullmatch(duration).groups()
    if third is None:
        return int(first) * 60 + int(second)
    return int(first) * 3600 + int(second) * 60 + int(third)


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


@dataclass(frozen=True, kw_only=True)
class Item:
    """One item file. Construction validates every property."""

    id: str
    created: datetime
    source: str
    hint: str | None = None
    audio: str | None = None
    duration: str | None = None
    transcript: str
    state: str
    targets: tuple[str, ...] = ()
    triaged: datetime | None = None
    note: str | None = None
    purged: datetime | None = None
    digest: str | None = None
    body: str = ""
    format: str = "md"
    # Properties tray does not know, as (key, raw value), so a rewrite loses none.
    extra: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "targets", tuple(self.targets))
        object.__setattr__(self, "extra", tuple(map(tuple, self.extra)))
        valid = {
            "id": valid_id(self.id),
            "created": _is_time(self.created),
            "source": self.source in SOURCES,
            "hint": self.hint is None or _is_line(self.hint),
            "audio": self.audio in (None, f"audio/{self.id}.webm"),
            "duration": self.duration is None or _matches(DURATION, self.duration),
            "transcript": self.transcript in TRANSCRIPTS,
            "state": self.state in STATES,
            "targets": all(
                _matches(TARGET, target) and target.isprintable()
                for target in self.targets
            ),
            "triaged": self.triaged is None or _is_time(self.triaged),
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
    """Parse an item file's bytes in the given format, "md" or "org"."""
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
