import json
import subprocess
import sys
from pathlib import Path

import pytest

ID = "20261103T231620Z-7f3k"

ITEM_KEYS = [
    "schema",
    "id",
    "path",
    "format",
    "created",
    "source",
    "hint",
    "state",
    "targets",
    "triaged",
    "note",
    "transcript",
    "audio",
    "duration",
    "duration_seconds",
    "transcriber_output",
    "transcribe",
    "purged",
    "digest",
    "body",
]
CONFIG_KEYS = [
    "schema",
    "format",
    "data_dir",
    "audio_keep_days",
    "destinations",
    "transcriber",
    "bitrate",
    "allowed_logins",
    "listen",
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
    assert (one["body"], one["source"], one["hint"]) == ("buy milk", "cli", "arc mahaf")
    assert (two["body"], two["source"], two["hint"]) == (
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
        (["--source", "phone-voice", "hello"], None, 2),
        (["--source", "phone-text", "hello"], None, 2),
        (["--id", "not-an-id", "hello"], None, 1),
    ],
)
def test_add_refuses_empty_text_and_phone_sources(tray, args, stdin, code):
    """Empty or whitespace-only text is refused, and phone sources belong to
    the service. Rejects empty items and spoofed phone intake."""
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
        "id": ID,
        "sha256": first["sha256"],
        "state": "open",
        "transcript": "none",
        "created": True,
    }
    assert again == {**first, "created": False}
    result = tray("add", "--id", ID, "other text", check=False)
    assert result.returncode == 1
    assert "different payload" in result.stderr


def test_json_contract_keys(tray, tmp_path):
    """show --json, list --json and config --json have exactly the documented
    keys in order. Rejects key drift that the Emacs package and the service
    would trip on."""
    tray("add", "--id", ID, "--hint", "arc", input="\n\n  first words  \nmore\n")
    show = tray("show", ID, "--json")
    assert list(show) == ITEM_KEYS
    data_dir = tmp_path / "ai" / "tray"
    assert show == {
        "schema": "tray-item/1",
        "id": ID,
        "path": str(data_dir / "items" / f"{ID}.md"),
        "format": "md",
        "created": show["created"],
        "source": "cli",
        "hint": "arc",
        "state": "open",
        "targets": [],
        "triaged": None,
        "note": None,
        "transcript": "none",
        "audio": None,
        "duration": None,
        "duration_seconds": None,
        "transcriber_output": None,
        "transcribe": None,
        "purged": None,
        "digest": show["digest"],
        "body": "\n\n  first words  \nmore\n",
    }
    assert show["created"].endswith("Z") and show["digest"].startswith("sha256:")

    listing = tray("list", "--json")
    assert list(listing) == ["schema", "items", "total"]
    assert listing["schema"] == "tray-list/1" and listing["total"] == 1
    row = listing["items"][0]
    assert list(row) == [key for key in ITEM_KEYS if key != "body"] + ["first_line"]
    assert row["first_line"] == "first words"

    config = tray("config", "--json")
    assert list(config) == CONFIG_KEYS
    assert config["schema"] == "tray-config/1"
    assert config["data_dir"] == str(data_dir)


def test_show_json_reports_audio_and_transcriber_output(tray, tmp_path, env):
    """audio and transcriber_output are absolute paths while they exist and
    null once purged; duration_seconds follows duration. Rejects a contract
    that points at deleted files."""
    code = (
        "import sys; from tray.store import Store; "
        "Store(sys.argv[1]).create('phone-voice', audio=b'webm', "
        f"id='{ID}', duration=125)"
    )
    data_dir = tmp_path / "ai" / "tray"
    subprocess.run([sys.executable, "-c", code, str(data_dir)], check=True, env=env)
    output = data_dir / "audio" / f"{ID}.transcript"
    output.mkdir()
    show = tray("show", ID, "--json")
    assert show["audio"] == str(data_dir / "audio" / f"{ID}.webm")
    assert show["transcriber_output"] == str(output)
    assert (show["duration"], show["duration_seconds"]) == ("2:05", 125)
    assert (show["transcript"], show["body"]) == ("pending", "")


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
        "arc:tray:a.md",
        "--target",
        "karst:lib:rec",
        "--note",
        "two entries",
        "--json",
    )
    assert (result["state"], result["targets"], result["note"]) == (
        "filed",
        ["arc:tray:a.md", "karst:lib:rec"],
        "two entries",
    )
    assert [item["id"] for item in tray("list", "--open", "--json")["items"]] == [other]
    rows = tray("list").stdout.splitlines()
    assert rows[0] == f"{ID}  filed      cli          first"
    assert rows[1].startswith(f"{other}  open       cli          second item word")
    assert len(rows[1]) == 100 and rows[1].endswith("…")
    refused = tray("triage", other, "--state", "filed", check=False)
    assert refused.returncode == 1 and refused.stderr.startswith("tray: ")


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


def test_purge_through_the_cli_uses_audio_keep_days(tray, tmp_path, env):
    """purge removes the audio of items triaged longer ago than
    audio_keep_days and reports their IDs. Rejects a purge that ignores the
    configured window."""
    config = tmp_path / "config" / "tray" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("audio_keep_days = 0\n")
    code = (
        "import sys; from datetime import UTC, datetime; "
        "from tray.store import Store; s = Store(sys.argv[1]); "
        f"s.create('phone-voice', audio=b'webm', id='{ID}'); "
        f"s.triage('{ID}', state='done', now=datetime(2026, 1, 1, tzinfo=UTC))"
    )
    data_dir = tmp_path / "ai" / "tray"
    subprocess.run([sys.executable, "-c", code, str(data_dir)], check=True, env=env)
    assert tray("purge", "--dry-run", "--json")["purged"] == [ID]
    assert (data_dir / "audio" / f"{ID}.webm").exists()
    assert tray("purge").stdout == f"{ID}\n"
    assert not (data_dir / "audio" / f"{ID}.webm").exists()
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
