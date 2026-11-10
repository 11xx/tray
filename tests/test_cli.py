import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from notes import AUDIO, digest, note, png

from tray.store import Store

ID = "20261103T231620Z-7f3k"

ITEM_KEYS = [
    "schema",
    "id",
    "path",
    "format",
    "created",
    "source",
    "device",
    "hint",
    "state",
    "targets",
    "triaged",
    "discarded_by",
    "note",
    "purged",
    "digest",
    "first_line",
    "parts",
    "text",
]
PART_KEYS = [
    "kind",
    "blob",
    "type",
    "size",
    "duration",
    "width",
    "height",
    "transcript",
    "transcript_text",
    "path",
    "transcriber_output",
    "transcribe",
]
CONFIG_KEYS = [
    "schema",
    "format",
    "data_dir",
    "media_keep_days",
    "hints",
    "transcriber",
    "bitrate",
    "undo_seconds",
    "discard_hold_ms",
    "allowed_logins",
    "listen",
    "instance_label",
]


def test_bare_tray_prints_the_triage_guide(tray):
    """Bare tray prints the guide, which carries the triage procedure: the
    ledger check through arc's intake source, filing with the item as source and
    key, and the never-guess rule. Rejects a missing procedure and a procedure
    that dedups only inside one session."""
    result = tray()
    assert result.returncode == 0
    guide = result.stdout
    assert "## For agents: Triage" in guide
    assert "arc journal source --intake tray --item <ID>" in guide
    assert "--source 'intake=tray item=<ID>' --item-key <n>" in guide
    assert "harness=" not in guide
    assert "Never guess a project." in guide
    assert "tray list --open --json" in guide
    assert "--item-key" in guide


def test_version(tray):
    """--version prints the program and its version. Rejects a missing flag."""
    assert tray("--version").stdout.startswith("tray 20")


def test_add_from_arguments_and_stdin(tray, env):
    """add joins arguments with single spaces, or takes stdin verbatim when
    there are none, and prints the ID. Rejects dropped or reshaped text."""
    first = tray("add", "--hint", "  arc \n mahaf ", "buy", "milk").stdout.strip()
    second = tray("add", "--source", "emacs", input="line one\n\nline two\n\n")
    second = second.stdout.strip()
    one = tray("show", first, "--json")
    two = tray("show", second, "--json")
    assert (one["text"], one["source"], one["hint"]) == ("buy milk", "cli", "arc mahaf")
    assert (two["text"], two["source"], two["hint"]) == (
        "line one\n\nline two\n\n",
        "emacs",
        None,
    )
    assert tray("list", "--json")["total"] == 2


@pytest.mark.parametrize(
    ("args", "stdin", "code"),
    [
        ([], "", 1),
        ([], "  \n\t\n", 1),
        (["  ", ""], None, 1),
        (["--source", "phone", "hello"], None, 2),
        (["--id", "not-an-id", "hello"], None, 1),
    ],
)
def test_add_refuses_empty_text_and_phone_sources(tray, args, stdin, code):
    """Empty or whitespace-only text with nothing attached is refused, and
    the phone source belongs to the service. Rejects empty notes and spoofed
    phone intake."""
    result = tray("add", *args, input=stdin, check=False)
    assert result.returncode == code
    assert result.stderr.startswith("tray: " if code == 1 else "usage:")
    assert not tray("list", "--json")["items"]


def test_add_with_an_id_is_idempotent(tray):
    """add --id repeated with the same text gives the same receipt with
    created false, and different text is refused. Rejects duplicate items."""
    first = tray("add", "--id", ID, "--json", "same text")
    again = tray("add", "--id", ID, "--json", "same text")
    assert first == {
        "schema": "tray-receipt/2",
        "id": ID,
        "digest": first["digest"],
        "state": "open",
        "created": True,
    }
    assert again == {**first, "created": False}
    result = tray("add", "--id", ID, "other text", check=False)
    assert result.returncode == 1
    assert "different manifest" in result.stderr


def test_json_contract_keys(tray, tmp_path):
    """show --json, list --json and config --json have exactly the documented
    keys in order, parts included. Rejects key drift that the Emacs package
    and the service would trip on."""
    tray("add", "--id", ID, "--hint", "arc", input="\n\n  first words  \nmore\n")
    show = tray("show", ID, "--json")
    assert list(show) == ITEM_KEYS
    data_dir = tmp_path / "ai" / "tray"
    assert show == {
        "schema": "tray-item/3",
        "id": ID,
        "path": str(data_dir / "items" / f"{ID}.md"),
        "format": "md",
        "created": show["created"],
        "source": "cli",
        "device": None,
        "hint": "arc",
        "state": "open",
        "targets": [],
        "triaged": None,
        "discarded_by": None,
        "note": None,
        "purged": None,
        "digest": show["digest"],
        "first_line": "first words",
        "parts": [],
        "text": "\n\n  first words  \nmore\n",
    }
    assert show["created"].endswith("Z") and show["digest"].startswith("sha256:")

    listing = tray("list", "--json")
    assert list(listing) == ["schema", "items", "total"]
    assert listing["schema"] == "tray-list/3" and listing["total"] == 1
    row = listing["items"][0]
    assert list(row) == [key for key in ITEM_KEYS if key != "text"]
    assert row["first_line"] == "first words"

    config = tray("config", "--json")
    assert list(config) == CONFIG_KEYS
    assert config["schema"] == "tray-config/5"
    assert config["data_dir"] == str(data_dir)


def test_add_attaches_a_photo_and_a_recording_to_one_note(tray, tmp_path):
    """tray add --attach with an image and a recording makes one note with
    the text and two parts, in the order given, each pointing at its stored
    blob with its type and size, and the image with its pixel size; list
    says what the note holds. Rejects a note per file and blobs stored under
    another name."""
    photo, sound = tmp_path / "photo.png", tmp_path / "memo.webm"
    photo.write_bytes(png(5, 4))
    sound.write_bytes(AUDIO)
    receipt = tray(
        "add", "--attach", str(photo), "--attach", str(sound), "--json", "look"
    )
    shown = tray("show", receipt["id"], "--json")
    assert shown["text"] == "look"
    assert [list(part) for part in shown["parts"]] == [PART_KEYS, PART_KEYS]
    image, audio = shown["parts"]
    blobs = tmp_path / "ai" / "tray" / "blobs"
    assert image == {
        "kind": "image",
        "blob": f"sha256:{digest(png(5, 4))}",
        "type": "image/png",
        "size": len(png(5, 4)),
        "duration": None,
        "width": 5,
        "height": 4,
        "transcript": None,
        "transcript_text": None,
        "path": str(blobs / f"{digest(png(5, 4))}.png"),
        "transcriber_output": None,
        "transcribe": None,
    }
    assert (audio["kind"], audio["type"], audio["transcript"], audio["path"]) == (
        "audio",
        "audio/webm",
        "pending",
        str(blobs / f"{digest(AUDIO)}.webm"),
    )
    assert tray("list", "--json")["total"] == 1
    row = tray("list").stdout
    assert row.startswith(f"{receipt['id']}  open       cli    text+voice+photo  look")
    plain = tray("show", receipt["id"]).stdout
    assert "== Part 1: photo, image/png, 5x4" in plain
    assert f"path: {blobs / digest(AUDIO)}.webm" in plain

    photo_only = tray("add", "--attach", str(photo), "--json", input="")
    assert tray("show", photo_only["id"], "--json")["parts"][0]["blob"] == image["blob"]
    assert sorted(path.name for path in blobs.iterdir()) == sorted(
        [f"{digest(png(5, 4))}.png", f"{digest(AUDIO)}.webm"]
    )


def test_add_refuses_a_file_of_another_type_before_any_write(tray, tmp_path):
    """A file whose bytes are not an allowed type is refused, naming it, and
    nothing is written: no blob for the good file beside it and no note.
    Rejects a half-stored note."""
    good, bad = tmp_path / "photo.png", tmp_path / "notes.pdf"
    good.write_bytes(png())
    bad.write_bytes(b"%PDF-1.7 not media")
    result = tray(
        "add", "--attach", str(good), "--attach", str(bad), "words", check=False
    )
    assert result.returncode == 1 and str(bad) in result.stderr
    assert "allowed type" in result.stderr
    data_dir = tmp_path / "ai" / "tray"
    assert not data_dir.exists() or not list((data_dir / "blobs").iterdir())
    assert tray("list", "--json")["items"] == []


def test_the_cli_refuses_a_tray_store_1_data_dir(tray, tmp_path):
    """Every store command refuses a data directory laid out as
    tray-store/1, naming the migration, and changes nothing in it. Rejects
    reading or writing a store of the old layout."""
    data_dir = tmp_path / "ai" / "tray"
    (data_dir / "items").mkdir(parents=True)
    (data_dir / "audio").mkdir()
    data_dir.chmod(0o700)
    for args in (["list"], ["add", "x"], ["show", ID], ["purge"], ["transcribe"]):
        result = tray(*args, check=False)
        assert result.returncode == 1, args
        assert "tray-store/1" in result.stderr and "migrate_store.py" in result.stderr
    assert sorted(path.name for path in data_dir.iterdir()) == [
        ".lock",
        "audio",
        "items",
    ]


def test_show_json_reports_parts_paths_and_purges(tray, tmp_path):
    """A part's path and transcriber_output are absolute paths while they
    exist and null once purged, and duration is whole seconds. Rejects a
    contract that points at deleted files."""
    data_dir = tmp_path / "ai" / "tray"
    store = Store(data_dir)
    note(store, audio=[AUDIO], source="phone", id=ID, duration=125)
    output = data_dir / "transcripts" / digest(AUDIO)
    output.mkdir()
    [part] = tray("show", ID, "--json")["parts"]
    assert part["path"] == str(data_dir / "blobs" / f"{digest(AUDIO)}.webm")
    assert part["transcriber_output"] == str(output)
    assert (part["duration"], part["transcript"]) == (125, "pending")
    assert "audio/webm, 2:05" in tray("show", ID).stdout
    store.triage(ID, state="done", now=datetime(2026, 1, 1, tzinfo=UTC))
    tray("purge")
    [part] = tray("show", ID, "--json")["parts"]
    assert (part["path"], part["transcriber_output"]) == (None, None)
    assert "path: (purged)" in tray("show", ID).stdout


def test_show_prints_the_file_verbatim_and_path_prints_its_path(tray, tmp_path, env):
    """show prints the item file byte for byte and path its absolute path.
    Rejects a reformatted show."""
    tray("add", "--id", ID, input="text\r\nwith CRLF and no final newline")
    path = tray("path", ID).stdout.strip()
    assert path == str(tmp_path / "ai" / "tray" / "items" / f"{ID}.md")
    shown = subprocess.run(
        [sys.executable, "-m", "tray", "show", ID],
        capture_output=True,
        check=True,
        env=env,
    ).stdout
    assert shown == Path(path).read_bytes()
    assert shown.endswith(b"\n\ntext\r\nwith CRLF and no final newline")


def test_triage_and_list_through_the_cli(tray):
    """triage records state, targets and note; list --open hides triaged items
    and the text list prints one row per item. Rejects a CLI that ignores
    repeated --target."""
    tray("add", "--id", ID, "first")
    other = tray("add", "second item " + "word " * 40).stdout.strip()
    result = tray(
        "triage",
        ID,
        "--state",
        "filed",
        "--target",
        "arc:tray::a.md",
        "--target",
        "karst:lib:rec",
        "--note",
        "two entries",
        "--json",
    )
    assert (result["state"], result["targets"], result["note"]) == (
        "filed",
        ["arc:tray::a.md", "karst:lib:rec"],
        "two entries",
    )
    assert [item["id"] for item in tray("list", "--open", "--json")["items"]] == [other]
    rows = tray("list").stdout.splitlines()
    assert rows[0] == f"{ID}  filed      cli    text            first"
    assert rows[1].startswith(f"{other}  open       cli    text            second item")
    assert len(rows[1]) == 100 and rows[1].endswith("…")
    refused = tray("triage", other, "--state", "filed", check=False)
    assert refused.returncode == 1 and refused.stderr.startswith("tray: ")


def test_triage_amend_corrects_a_filed_item_through_the_cli(tray):
    """tray triage --amend replaces a filed item's targets and note and
    sets triaged anew, while the same call without --amend is refused and
    changes nothing. Rejects a CLI that refiles silently or cannot correct
    a wrong target."""
    tray("add", "--id", ID, "first")
    first = tray(
        "triage",
        ID,
        "--state",
        "filed",
        "--target",
        "arc:tray::wrong.md",
        "--note",
        "filed",
        "--json",
    )
    again = ["triage", ID, "--state", "filed", "--target", "arc:arc::right.md"]
    refused = tray(*again, check=False)
    assert refused.returncode == 1 and "--amend" in refused.stderr
    assert tray("show", ID, "--json") == first
    amended = tray(*again, "--amend", "--json")
    assert (amended["state"], amended["targets"], amended["note"]) == (
        "filed",
        ["arc:arc::right.md"],
        None,
    )
    assert amended["triaged"] >= first["triaged"]


def test_list_skips_a_malformed_item_and_show_names_it(tray, tmp_path):
    """A malformed item file makes show fail naming the file and is skipped by
    list with one warning line. Rejects one bad file hiding the whole tray."""
    tray("add", "--id", ID, "fine")
    bad_id = "20261103T231621Z-0bad"
    bad = tmp_path / "ai" / "tray" / "items" / f"{bad_id}.org"
    bad.write_text(":PROPERTIES:\n:ID: " + bad_id + "\n:END:\n\nbody\n")
    listing = tray("list", "--json", check=False)
    assert listing.returncode == 0
    assert [item["id"] for item in json.loads(listing.stdout)["items"]] == [ID]
    assert listing.stderr.count("\n") == 1 and str(bad) in listing.stderr
    shown = tray("show", bad_id, check=False)
    assert shown.returncode == 1 and str(bad) in shown.stderr


def test_purge_through_the_cli_uses_media_keep_days(tray, tmp_path):
    """purge removes the media of notes triaged longer ago than
    media_keep_days and reports their IDs. Rejects a purge that ignores the
    configured window."""
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("media_keep_days = 0\n")
    data_dir = tmp_path / "ai" / "tray"
    store = Store(data_dir)
    note(store, audio=[AUDIO], source="phone", id=ID)
    store.triage(ID, state="done", now=datetime(2026, 1, 1, tzinfo=UTC))
    blob = data_dir / "blobs" / f"{digest(AUDIO)}.webm"
    assert tray("purge", "--dry-run", "--json") == {
        "schema": "tray-purge/2",
        "dry_run": True,
        "purged": [ID],
        "orphans": [],
    }
    assert blob.exists()
    assert tray("purge").stdout == f"{ID}\n"
    assert not blob.exists()
    assert tray("show", ID, "--json")["purged"] is not None
    assert tray("purge", "--json")["purged"] == []


@pytest.mark.parametrize(
    ("text", "key"),
    [("colour = 1", "colour"), ('listen = "0.0.0.0:8740"', "listen")],
)
def test_the_cli_refuses_a_bad_config_naming_the_key(tray, tmp_path, text, key):
    """A config with an unknown key or a non-loopback listen address stops
    every command with an error naming the key. Rejects running on a config
    that was not understood."""
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(text + "\n")
    for args in (["config", "--json"], ["list"]):
        result = tray(*args, check=False)
        assert result.returncode == 1
        assert result.stderr.startswith("tray: ") and key in result.stderr


def test_config_flag_overrides_the_default_path(tray, tmp_path):
    """--config PATH is read instead of the XDG path. Rejects an ignored flag."""
    other = tmp_path / "other.toml"
    other.write_text('format = "org"\n')
    assert tray("--config", str(other), "config", "--json")["format"] == "org"
    tray("--config", str(other), "add", "--id", ID, "org item")
    assert tray("path", ID).stdout.strip().endswith(f"{ID}.org")


def test_a_unique_tail_stands_for_its_note(tray):
    """show, path, triage and transcribe take a note's bare four-character
    tail for its full ID when one note has it. Rejects a CLI that refuses the
    tail as an invalid ID, or acts on another note."""
    full = "20261110T090000Z-o9fa"
    tray("add", "--id", full, "the note")
    tray("add", "--id", "20261110T090100Z-7f3k", "another note")
    assert tray("show", "o9fa", "--json")["id"] == full
    assert tray("path", "o9fa").stdout.strip().endswith(f"{full}.md")
    assert tray("triage", "o9fa", "--state", "done").stdout.strip() == full
    assert tray("show", full, "--json")["state"] == "done"
    refused = tray("transcribe", "o9fa", check=False)
    assert refused.stderr == f"tray: item {full} has no audio to transcribe\n"


def test_a_shared_tail_is_refused_naming_each_note_newest_first(tray):
    """A tail several notes share is refused, naming each full ID newest
    first and asking for the full ID, and nothing is triaged. Rejects picking
    one of them, and an error that leaves the person to find the IDs."""
    older, newer = "20261109T080000Z-7f3k", "20261110T080000Z-7f3k"
    tray("add", "--id", newer, "newer")
    tray("add", "--id", older, "older")
    refused = tray("triage", "7f3k", "--state", "done", check=False)
    assert refused.returncode == 1
    assert refused.stderr == (
        f"tray: several notes end in 7f3k: {newer}, {older}; give the full ID\n"
    )
    assert [item["state"] for item in tray("list", "--json")["items"]] == [
        "open",
        "open",
    ]


def test_a_tail_in_capitals_or_with_look_alikes_finds_its_note(tray):
    """A tail typed in capitals finds its note, and one typed with o for 0,
    or i or l for 1, finds the note whose tail has the digit once no note
    matches it as typed. Rejects a case-sensitive match, a mapping that
    shadows a note whose tail has the letter, and a tail nothing matches
    reported as anything but a missing note."""
    tray("add", "--id", "20261110T090000Z-o9fa", "letter o")
    tray("add", "--id", "20261110T090100Z-0k1z", "digits")
    assert tray("show", "O9FA", "--json")["id"] == "20261110T090000Z-o9fa"
    assert tray("show", "ok1z", "--json")["id"] == "20261110T090100Z-0k1z"
    assert tray("show", "OKLZ", "--json")["id"] == "20261110T090100Z-0k1z"
    assert tray("show", "0kiz", "--json")["id"] == "20261110T090100Z-0k1z"
    missing = tray("show", "zzzz", check=False)
    assert (missing.returncode, missing.stderr) == (1, "tray: no item zzzz\n")


def test_add_id_still_takes_only_a_full_id(tray):
    """add --id creates a note under the ID given, so a bare tail is refused
    even when a note has it. Rejects add resolving the tail to that note."""
    tray("add", "--id", "20261110T090000Z-o9fa", "the note")
    refused = tray("add", "--id", "o9fa", "another", check=False)
    assert refused.returncode == 1 and "invalid item ID 'o9fa'" in refused.stderr
    assert len(tray("list", "--json")["items"]) == 1
