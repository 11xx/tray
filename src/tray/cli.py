"""The tray command line. Run it without arguments for the guide."""

import argparse
import json
import shutil
import sys
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

from . import config as configuration
from . import service
from .item import MAX_BODY, first_line, one_line
from .store import TRIAGE_STATES, Store, utc_now
from .transcribe import Transcriber, due_ids

LIST_WIDTH = 100
UNITS = ("tray.service", "tray-purge.service", "tray-purge.timer")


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


def add(store, args, _config):
    text = " ".join(args.text) if args.text else read_stdin()
    if not text.strip():
        raise ValueError("the text is empty")
    result = store.create(args.source, body_text=text, hint=args.hint, id=args.id)
    if args.json:
        emit(result)
    else:
        print(result["id"])


def list_items(store, args, _config):
    items = [
        item
        for item in store.scan(on_error=warn)
        if not args.open or item.state == "open"
    ]
    if args.json:
        rows = []
        retries = store.retries()
        for item in items:
            row = store.describe(item, retries)
            del row["body"]
            rows.append({**row, "first_line": first_line(item.body)})
        emit({"schema": "tray-list/1", "items": rows, "total": len(rows)})
        return
    for item in items:
        prefix = f"{item.id}  {item.state:<9}  {item.source:<11}  "
        print(prefix + fit(first_line(item.body), LIST_WIDTH - len(prefix)))


def show(store, args, _config):
    _, raw, item = store.read(args.id)
    if args.json:
        emit(store.describe(item))
    else:
        sys.stdout.buffer.write(raw)


def path(store, args, _config):
    found = store.item_path(args.id)
    if found is None:
        raise ValueError(f"no item {args.id}")
    print(found)


def triage(store, args, _config):
    item = store.triage(args.id, args.state, args.target, args.note)
    if args.json:
        emit(store.describe(item))
    else:
        print(item.id)


def purge(store, args, config):
    ids = store.purge(config["audio_keep_days"], dry_run=args.dry_run, on_error=warn)
    if args.json:
        emit({"schema": "tray-purge/1", "dry_run": args.dry_run, "purged": ids})
    else:
        for id in ids:
            print(id)


def transcribe(store, args, config):
    transcriber = Transcriber(store, config["transcriber"])
    if args.id:
        results = [transcriber.attempt(args.id, force=args.force)]
    elif args.force:
        raise ValueError("--force needs an ID")
    else:
        results = [
            transcriber.attempt(id, scheduled=True)
            for id in due_ids(store, utc_now(), on_error=warn)
        ]
    if args.json:
        rows = [{"id": r.id, "outcome": r.outcome, "exit": r.exit} for r in results]
        emit({"schema": "tray-transcribe/1", "results": rows})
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


def render_units(executable, config=None):
    """The user units by file name, running executable with config."""
    command = systemd_quote(Path(executable).absolute())
    if config is not None:
        command += " --config " + systemd_quote(Path(config).absolute())
    templates = files("tray").joinpath("units")
    return {
        name: templates.joinpath(name).read_text("utf-8").replace("@TRAY@", command)
        for name in UNITS
    }


def unit(_store, args, _config):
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


def show_config(_store, args, config):
    if args.json:
        emit({"schema": "tray-config/1", **config})
    else:
        for key, value in config.items():
            print(f"{key} = {json.dumps(value)}")


def parser():
    root = argparse.ArgumentParser(prog="tray", description=__doc__)
    root.add_argument(
        "--version", action="version", version="%(prog)s " + version("tray")
    )
    root.add_argument("--config", help="config file (default: the XDG config path)")
    commands = root.add_subparsers(dest="command", metavar="COMMAND")

    add = commands.add_parser("add", help="add an item from arguments or stdin")
    add.add_argument("--hint", help="where you think the item belongs")
    add.add_argument("--source", choices=("cli", "emacs"), default="cli")
    add.add_argument("--id", help="the item ID, so a retry is the same item")
    add.add_argument("--json", action="store_true", help="print the receipt")
    add.add_argument("text", nargs="*", help="the text; stdin when absent")

    ls = commands.add_parser("list", help="list items, oldest first")
    ls.add_argument("--open", action="store_true", help="only open items")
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
        help="kind:place:reference, repeatable",
    )
    triage.add_argument("--note", help="one line about the decision")
    triage.add_argument("--json", action="store_true")

    purge = commands.add_parser("purge", help="delete old audio of triaged items")
    purge.add_argument("--dry-run", action="store_true")
    purge.add_argument("--json", action="store_true")

    commands.add_parser("serve", help="run the intake service in the foreground")

    transcribe = commands.add_parser(
        "transcribe", help="transcribe one item now, or every due item"
    )
    transcribe.add_argument("id", nargs="?")
    transcribe.add_argument(
        "--force", action="store_true", help="transcribe a done item again"
    )
    transcribe.add_argument("--json", action="store_true")

    unit = commands.add_parser("unit", help="print the systemd user units")
    unit.add_argument(
        "--executable", help="the tray program the units run (default: from PATH)"
    )
    unit.add_argument(
        "--write", type=Path, metavar="DIR", help="write the unit files into DIR"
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
    "purge": purge,
    "serve": serve,
    "transcribe": transcribe,
    "unit": unit,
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
