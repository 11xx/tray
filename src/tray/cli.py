"""The tray command line. Run it without arguments for the guide."""

import argparse
import hashlib
import json
import shutil
import sys
from importlib.resources import files
from pathlib import Path

from . import config as configuration
from . import service
from ._version import version
from .item import (
    MAX_BODY,
    STATES,
    TYPES,
    format_duration,
    holds,
    one_line,
    parse,
    placeholder,
    render,
)
from .media import MAX_BLOB, sniff
from .store import (
    HINTS_SCHEMA,
    NOTE_SCHEMA,
    TRIAGE_STATES,
    Store,
    read_manifest,
    utc_now,
)
from .transcribe import Transcriber, due_blobs

LIST_WIDTH = 100
UNITS = ("tray.service", "tray-purge.service", "tray-purge.timer")
# The development copy's units: tray-dev.service and its purge.
DEV_PREFIX = "tray-dev"


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def warn(message):
    print(f"tray: skipping {message}", file=sys.stderr)


def fit(text, width):
    clean = one_line(text)
    return clean if len(clean) <= width else clean[: width - 1] + "…"


def read_stdin():
    data = sys.stdin.buffer.read(MAX_BODY + 1)
    if len(data) > MAX_BODY:
        raise ValueError("the text exceeds 256 KiB")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("the text on stdin is not UTF-8") from None


def read_attachment(path):
    """A file's bytes and allowed type, recognised by its bytes; any other
    file is refused."""
    with open(path, "rb") as source:
        data = source.read(MAX_BLOB + 1)
    if len(data) > MAX_BLOB:
        raise ValueError(f"{path}: the file exceeds 64 MiB")
    type = sniff(data)
    if type is None:
        allowed = ", ".join(TYPES)
        raise ValueError(f"{path}: not a file of an allowed type ({allowed})")
    return data, type


def add(store, args, _config):
    attachments = [read_attachment(path) for path in args.attach]
    if args.text:
        text = " ".join(args.text)
    elif attachments and sys.stdin.isatty():
        text = ""
    else:
        text = read_stdin()
    manifest = {
        "schema": NOTE_SCHEMA,
        "source": args.source,
        "text": text,
        "parts": [
            {
                "kind": TYPES[type][0],
                "blob": "sha256:" + hashlib.sha256(data).hexdigest(),
                "type": type,
            }
            for data, type in attachments
        ],
    }
    if args.hint is not None:
        manifest["hint"] = args.hint
    read_manifest(manifest)
    for data, type in attachments:
        store.put_blob(data, type)
    result, created = store.create(manifest, id=args.id)
    if args.json:
        emit({**result, "created": created})
    else:
        print(result["id"])


def list_items(store, args, _config):
    states = set(args.state) | ({"open"} if args.open else set())
    items = [
        item for item in store.scan(on_error=warn) if not states or item.state in states
    ]
    if args.json:
        rows = []
        for item in items:
            row = store.describe(item)
            del row["text"]
            rows.append(row)
        emit({"schema": "tray-list/5", "items": rows, "total": len(rows)})
        return
    for item in items:
        held = holds(item.body, item.parts) or "-"
        prefix = f"{item.id}  {item.state:<9}  {item.source:<5}  {held:<14}  "
        line = store.first_line(item) or placeholder(item.parts)
        print(prefix + fit(line, LIST_WIDTH - len(prefix)))


def size_text(size):
    if size is None:
        return "size unknown"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size / (1024 * 1024):.1f} MiB"


def part_lines(described, number):
    """The lines `tray show` prints for one part."""
    facts = [described["type"], size_text(described["size"])]
    if described["kind"] == "audio":
        if described["duration"] is not None:
            facts.insert(1, format_duration(described["duration"]))
        facts.append(f"transcript {described['transcript']}")
        title = "recording"
    else:
        if described["width"] and described["height"]:
            facts.insert(1, f"{described['width']}x{described['height']}")
        title = "photo"
    lines = [f"== Part {number}: {title}, {', '.join(facts)}"]
    lines.append(f"blob: {described['blob']}")
    lines.append(f"path: {described['path'] or '(purged)'}")
    if described["transcriber_output"]:
        lines.append(f"transcriber output: {described['transcriber_output']}")
    retry = described["transcribe"]
    if retry:
        lines.append(f"last error: {one_line(retry['last_error'] or '')}")
    text = described["transcript_text"]
    if text is not None:
        lines.append("transcript:")
        lines.extend(f"  {line}".rstrip() for line in text.rstrip("\n").split("\n"))
    return lines


def show(store, args, _config):
    _, raw, item = store.read(store.resolve(args.id))
    if args.json:
        emit(store.describe(item))
        return
    if item.parts and parse(raw, item.format).parts != item.parts:
        raw = render(item)
    sys.stdout.buffer.write(raw)
    if item.parts:
        lines = [] if raw.endswith(b"\n") else [""]
        for number, part in enumerate(item.parts, 1):
            lines += ["", *part_lines(store.describe_part(part), number)]
        sys.stdout.write("\n".join(lines) + "\n")


def path(store, args, _config):
    id = store.resolve(args.id)
    found = store.item_path(id)
    if found is None:
        raise ValueError(f"no item {id}")
    print(found)


def triage(store, args, _config):
    item = store.triage(
        store.resolve(args.id), args.state, args.target, args.note, amend=args.amend
    )
    if args.json:
        emit(store.describe(item))
    else:
        print(item.id)


def archive(store, args, _config):
    move = store.archive if args.command == "archive" else store.unarchive
    item, _ = move(store.resolve(args.id))
    if args.json:
        emit(store.describe(item))
    else:
        print(item.id)


def purge(store, args, config):
    result = store.purge(config["media_keep_days"], dry_run=args.dry_run, on_error=warn)
    if args.json:
        emit({"schema": "tray-purge/2", "dry_run": args.dry_run, **result})
    else:
        for id in result["purged"]:
            print(id)
        for blob in result["orphans"]:
            print(blob)


def transcribe(store, args, config):
    transcriber = Transcriber(store, config["transcriber"])
    if args.id:
        id = store.resolve(args.id)
        audio = [part for part in store.get(id).parts if part.kind == "audio"]
        if not audio:
            raise ValueError(f"item {id} has no audio to transcribe")
        chosen = [part.hex for part in audio if args.force or part.transcript != "done"]
        if not chosen:
            raise ValueError(f"item {id} is already transcribed; --force runs it again")
        results = [
            transcriber.attempt(hex, force=args.force) for hex in dict.fromkeys(chosen)
        ]
    elif args.force:
        raise ValueError("--force needs an ID")
    else:
        results = [
            transcriber.attempt(hex, scheduled=True)
            for hex in due_blobs(store, utc_now(), on_error=warn)
        ]
    if args.json:
        emit({"schema": "tray-transcribe/2", "results": [r.row() for r in results]})
    else:
        for result in results:
            print(result.line())


def serve(store, _args, config):
    service.serve(store, config)


def systemd_quote(value):
    """A path quoted as one systemd command-line word, with specifiers and
    variable expansion escaped."""
    text = str(value)
    if any(ord(character) < 32 or ord(character) == 127 for character in text):
        raise ValueError("unit paths cannot contain control characters")
    for old, new in (("\\", "\\\\"), ('"', '\\"'), ("%", "%%"), ("$", "$$")):
        text = text.replace(old, new)
    return f'"{text}"'


def render_units(executable, config=None, prefix="tray"):
    """The user units by file name, running executable with config, each
    unit's name starting with prefix in place of tray."""
    command = systemd_quote(Path(executable).absolute())
    if config is not None:
        command += " --config " + systemd_quote(Path(config).absolute())
    templates = files("tray").joinpath("units")
    units = {}
    for name in UNITS:
        text = templates.joinpath(name).read_text("utf-8")
        units[prefix + name.removeprefix("tray")] = text.replace("@TRAY@", command)
    return units


def unit(_store, args, _config):
    if args.checkout is not None:
        if not (args.checkout / "src" / "tray" / "cli.py").is_file():
            raise ValueError(f"{args.checkout} is not a tray checkout")
        if args.config is None:
            raise ValueError("the development copy needs a configuration of its own")
        executable = args.checkout / ".venv" / "bin" / "tray"
        units = render_units(executable, args.config, prefix=DEV_PREFIX)
    else:
        executable = args.executable or shutil.which("tray")
        if executable is None:
            raise ValueError("tray is not on PATH; name it with --executable")
        units = render_units(executable, args.config)
    if args.write is None:
        for name, text in units.items():
            sys.stdout.write(f"# ---- {name}\n{text}")
        return
    args.write.mkdir(parents=True, exist_ok=True)
    for name, text in units.items():
        (args.write / name).write_text(text, encoding="utf-8")
        print(args.write / name)


def hints(store, args, config):
    seed = config["hints"]
    if args.action == "add":
        labels = store.add_hint(args.label, seed)
    elif args.action == "remove":
        labels = store.remove_hint(args.label, seed)
    else:
        labels = store.hints(seed)
    if args.json:
        emit({"schema": HINTS_SCHEMA, "hints": labels})
    else:
        for label in labels:
            print(label)


def show_config(_store, args, config):
    if args.json:
        emit({"schema": "tray-config/6", **config})
    else:
        for key, value in config.items():
            print(f"{key} = {json.dumps(value)}")


class VersionAction(argparse.Action):
    """Prints tray's version, established only when asked for."""

    def __init__(self, option_strings, dest, **kwargs):
        super().__init__(
            option_strings, dest, nargs=0, help="print tray's version and exit"
        )

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"tray {version()}")
        parser.exit()


def parser():
    root = argparse.ArgumentParser(prog="tray", description=__doc__)
    root.add_argument("--version", action=VersionAction)
    root.add_argument("--config", help="config file (default: the XDG config path)")
    commands = root.add_subparsers(dest="command", metavar="COMMAND")

    add = commands.add_parser(
        "add", help="add a note: text from arguments or stdin, and attached files"
    )
    add.add_argument(
        "--hint", help="a label of what the note is for, such as a project"
    )
    add.add_argument(
        "--attach",
        action="append",
        default=[],
        metavar="FILE",
        help="a recording or photo to attach, repeatable",
    )
    add.add_argument("--source", choices=("cli", "emacs"), default="cli")
    add.add_argument("--id", help="the item ID, so a retry is the same item")
    add.add_argument("--json", action="store_true", help="print the receipt")
    add.add_argument(
        "text",
        nargs="*",
        help="the text; stdin when absent, unless files are attached from a terminal",
    )

    ls = commands.add_parser("list", help="list items, oldest first")
    ls.add_argument("--open", action="store_true", help="only open items")
    ls.add_argument(
        "--state",
        action="append",
        default=[],
        choices=STATES,
        help="only items in this state, repeatable",
    )
    ls.add_argument("--json", action="store_true")

    show = commands.add_parser("show", help="print an item")
    show.add_argument("id")
    show.add_argument("--json", action="store_true")

    path = commands.add_parser("path", help="print an item's file path")
    path.add_argument("id")

    triage = commands.add_parser("triage", help="record where an item went")
    triage.add_argument("id")
    triage.add_argument("--state", choices=TRIAGE_STATES)
    triage.add_argument(
        "--target",
        action="append",
        default=[],
        metavar="REF",
        help="<kind>:<address>, the address as the destination printed it; repeatable",
    )
    triage.add_argument("--note", help="one line about the decision")
    triage.add_argument(
        "--amend",
        action="store_true",
        help="correct a triaged item: replace its state, targets and note",
    )
    triage.add_argument("--json", action="store_true")

    for name, help in (
        ("archive", "take an open item out of the open list, untriaged"),
        ("unarchive", "bring an archived item back to open"),
    ):
        move = commands.add_parser(name, help=help)
        move.add_argument("id")
        move.add_argument("--json", action="store_true")

    purge = commands.add_parser(
        "purge", help="delete the media of old triaged notes and abandoned uploads"
    )
    purge.add_argument("--dry-run", action="store_true")
    purge.add_argument("--json", action="store_true")

    commands.add_parser("serve", help="run the intake service in the foreground")

    transcribe = commands.add_parser(
        "transcribe", help="transcribe one note's recordings now, or every due one"
    )
    transcribe.add_argument("id", nargs="?")
    transcribe.add_argument(
        "--force", action="store_true", help="transcribe a done item again"
    )
    transcribe.add_argument("--json", action="store_true")

    unit = commands.add_parser("unit", help="print the systemd user units")
    runs = unit.add_mutually_exclusive_group()
    runs.add_argument(
        "--executable", help="the tray program the units run (default: from PATH)"
    )
    runs.add_argument(
        "--checkout",
        type=Path,
        metavar="DIR",
        help="the development copy's units instead, running the checkout DIR",
    )
    unit.add_argument(
        "--write", type=Path, metavar="DIR", help="write the unit files into DIR"
    )

    hints = commands.add_parser(
        "hints", help="list the hint labels every client offers, or add or remove one"
    )
    hints.add_argument("--json", action="store_true", help="print the list")
    edits = hints.add_subparsers(dest="action", metavar="ACTION")
    for action, help in (
        ("add", "add a label at the end"),
        ("remove", "remove a label; notes that carry it keep it"),
    ):
        edit = edits.add_parser(action, help=help)
        edit.add_argument("label")
        edit.add_argument(
            "--json",
            action="store_true",
            default=argparse.SUPPRESS,
            help="print the list",
        )

    config = commands.add_parser("config", help="print the effective configuration")
    config.add_argument("--json", action="store_true")
    return root


COMMANDS = {
    "add": add,
    "list": list_items,
    "show": show,
    "path": path,
    "triage": triage,
    "archive": archive,
    "unarchive": archive,
    "purge": purge,
    "serve": serve,
    "transcribe": transcribe,
    "unit": unit,
    "hints": hints,
    "config": show_config,
}


def main():
    root = parser()
    args = root.parse_args()
    if args.command is None:
        sys.stdout.write(files("tray").joinpath("guide.md").read_text("utf-8"))
        return
    try:
        config = configuration.load(args.config)
        store = Store(config["data_dir"], format=config["format"])
        COMMANDS[args.command](store, args, config)
    except (ValueError, OSError) as error:
        root.exit(1, f"tray: {error}\n")
