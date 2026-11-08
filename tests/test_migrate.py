"""The tray-store/1 to tray-store/2 migration, on a copy of a v1 fixture."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tray.store import Store

ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "store-v1"
SCRIPT = ROOT / "scripts" / "migrate_store.py"
TRANSCRIPT = ROOT / "tests" / "fixtures" / "transcribe" / "job" / "transcript.md"
SPOKEN = (
    "Remember to file the tray note. It goes to the arc journal.\n\n"
    "A second thought after a pause.\n"
)


def load_script():
    spec = importlib.util.spec_from_file_location("migrate_store", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tree(root):
    """Every file under root with its bytes, by relative path."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def v1(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(FIXTURE, data)
    data.chmod(0o700)
    return data


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def test_the_migration_converts_a_v1_store_keeping_every_property(v1):
    """A v1 store of an untouched voice item, a transcribed one with its
    transcriber output, a triaged and purged one, a text item and a failed
    one becomes tray-store/2: each voice item a note with one audio part
    whose recording, transcript, output and retry entry move under its
    blob, each body the person's text only, and every state, target, note,
    time, hint and unknown property kept, an arc target taking arc's own
    address; a dry run first changes nothing,
    and a second run changes nothing. Rejects a migration that loses a
    property, leaves a transcript in a body, or is not idempotent."""
    before = tree(v1)
    original = {path.stem: path.read_bytes() for path in (v1 / "items").iterdir()}
    dry = run("--dry-run", v1)
    assert dry.returncode == 0, dry.stderr
    assert "dry run: 5 items would be converted; nothing changed" in dry.stdout
    assert (
        "  target arc:tray:20261003T081500Z-phone-scroll-todo"
        " -> arc:tray::20261003T081500Z-phone-scroll-todo.md"
    ) in dry.stdout
    assert tree(v1) == before

    done = run(v1)
    assert done.returncode == 0, done.stderr
    assert "converted 5 items to tray-store/2" in done.stdout
    store = Store(v1)
    notes = {item.id: item for item in store.scan()}
    assert sorted(notes) == sorted(original)
    assert (v1 / "version").read_text() == "tray-store/2\n"
    assert not (v1 / "audio").exists()
    assert not (v1 / "state" / "transcribe.json").exists()

    untouched = notes["20261101T090000Z-v0ce"]
    [part] = untouched.parts
    recording = before["audio/20261101T090000Z-v0ce.webm"]
    assert (untouched.source, untouched.hint, untouched.state, untouched.body) == (
        "phone",
        "arc",
        "open",
        "",
    )
    assert untouched.created == datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    assert (part.blob, part.size, part.duration, part.transcript) == (
        f"sha256:{sha(recording)}",
        len(recording),
        42,
        "pending",
    )
    assert store.blob_path(part.hex).read_bytes() == recording

    spoken = notes["20261102T100000Z-tr4n"]
    [part] = spoken.parts
    assert (spoken.body, spoken.note, spoken.format, part.transcript) == (
        "",
        "which project?",
        "org",
        "done",
    )
    assert spoken.extra == (("CATEGORY", "ideas"),)
    assert store.transcript_text(part.hex) == SPOKEN
    job = v1 / "transcripts" / part.hex / "local" / "job"
    assert (job / "transcript.md").read_bytes() == TRANSCRIPT.read_bytes()
    assert store.first_line(spoken) == SPOKEN.split("\n")[0]

    filed = notes["20261003T080000Z-p0rg"]
    [part] = filed.parts
    assert (filed.state, filed.targets, filed.note, filed.hint) == (
        "filed",
        ("arc:tray::20261003T081500Z-phone-scroll-todo.md", "karst:lib:rec-12"),
        "filed as a todo",
        "tray",
    )
    assert (filed.triaged, filed.purged) == (
        datetime(2026, 10, 3, 9, 0, tzinfo=UTC),
        datetime(2026, 11, 4, 3, 0, tzinfo=UTC),
    )
    assert (filed.body, part.size, part.duration) == ("", None, 7)
    assert store.blob_path(part.hex) is None
    assert store.transcript_text(part.hex) == "Make the phone list scroll faster.\n"
    old_digest = original["20261003T080000Z-p0rg"].split(b'digest: "')[1][:71]
    assert part.blob.encode() == old_digest

    typed = notes["20261104T120000Z-t3xt"]
    assert (typed.parts, typed.body, typed.source, typed.hint, typed.state) == (
        (),
        "buy oat milk\n\nand bread\n",
        "cli",
        "karst",
        "done",
    )
    assert typed.triaged == datetime(2026, 11, 5, 8, 0, tzinfo=UTC)

    failed = notes["20261106T070000Z-f41l"]
    [part] = failed.parts
    assert part.transcript == "failed"
    entry = json.loads((v1 / "state" / f"{part.hex}.json").read_text())
    assert entry == {
        "schema": "tray-transcribe-state/2",
        "attempts": 2,
        "next_at": "2026-11-06T07:06:00Z",
        "last_exit": 4,
        "last_error": "backend unavailable",
    }

    after = tree(v1)
    again = run(v1)
    assert again.returncode == 0
    assert "already tray-store/2; nothing to do" in again.stdout
    assert tree(v1) == after


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            "arc:tray:20261003T081500Z-phone-scroll-todo",
            "arc:tray::20261003T081500Z-phone-scroll-todo.md",
        ),
        (
            "arc:tray:20261003T081500Z-phone-scroll-todo.md",
            "arc:tray::20261003T081500Z-phone-scroll-todo.md",
        ),
        ("arc:tray:evd-7f3k", "arc:tray::evd-7f3k"),
        ("arc:tray::20261003T081500Z-x.md", "arc:tray::20261003T081500Z-x.md"),
        ("karst:lib:rec-12", "karst:lib:rec-12"),
    ],
)
def test_arc_targets_take_arcs_address_grammar(old, new):
    """An arc target of the form arc:<project>:<entry> becomes arc's
    address arc:<project>::<entry>, an artifact stem gaining .md once and an
    entry ID kept as it is; targets already in arc's grammar and other
    destinations' targets are untouched. Rejects stems arc refuses to
    resolve, a doubled .md, and rewriting Karst's addresses."""
    assert load_script().arc_address(old) == new


def test_the_migration_finishes_an_interrupted_run(v1):
    """A run cut off after converting one item whole and moving the next
    one's files is finished by running again, with the same result as one
    whole run.
    Rejects a migration that strands a half-converted store."""
    whole = v1.parent / "whole"
    shutil.copytree(v1, whole)
    assert run(whole).returncode == 0
    script = load_script()
    store = Store(v1)
    plans = script.plan_store(store)
    for name in ("blobs", "transcripts"):
        (v1 / name).mkdir(mode=0o700)
    # The first item converted whole, the second cut off after its moves.
    for plan in plans[:2]:
        for source, destination in plan.moves:
            source.rename(destination)
    for path, data in plans[0].writes:
        store.write(path, data)
    store.write(plans[0].path, script.render(plans[0].item))
    assert run(v1).returncode == 0
    assert tree(v1) == tree(whole)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda root: (root / "version").write_text("tray-store/3\n"), "tray-store/3"),
        (lambda root: (root / "photos").mkdir(), "not a tray-store/1"),
        (lambda root: shutil.rmtree(root / "items"), "not a tray-store/1"),
        (
            lambda root: (root / "items" / "20261104T120000Z-t3xt.md").write_text(
                '---\nid: "20261104T120000Z-t3xt"\nsource: "fax"\ntranscript: "none"\n---\n'
            ),
            "unknown source",
        ),
    ],
)
def test_the_migration_refuses_a_store_it_does_not_recognise(v1, change, message):
    """A directory of another version, with entries tray-store/1 never has,
    without items, or with an item it cannot read is refused with a message
    and left exactly as it was. Rejects converting what it does not know."""
    change(v1)
    before = tree(v1)
    result = run(v1)
    assert result.returncode == 1
    assert message in result.stderr
    assert tree(v1) == before
