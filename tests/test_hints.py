"""The hint labels: one list kept in the store, seeded by the configuration,
which the service, the CLI and Emacs all read and the phone edits."""

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_service import LOGIN, put, request

from tray.changes import fingerprint
from tray.config import defaults, load
from tray.service import Server
from tray.store import MAX_HINTS, HintConflict, HintRefused, Store, UnknownHint

ROOT = Path(__file__).resolve().parents[1]
SEED = ["arc", "karst", "garden"]


def post(port, action, body, login=LOGIN):
    data = json.dumps(body).encode()
    headers = [("Content-Type", "application/json")]
    status, _, answer = request(port, "POST", f"/hints/{action}", data, headers, login)
    return status, json.loads(answer)


def hint(label, **fields):
    return {"schema": "tray-hint/1", "hint": label, **fields}


def settings(port):
    return json.loads(request(port, "GET", "/settings")[2])["hints"]


@pytest.fixture
def service(tmp_path):
    """A server over a store in TMP_PATH/data, its configuration seeding the
    hints with SEED; answers (store, port)."""
    store = Store(tmp_path / "data")
    server = Server(
        ("127.0.0.1", 0),
        store,
        [LOGIN],
        log=lambda line: None,
        config={**defaults(), "hints": SEED},
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield store, server.server_address[1]
    server.shutdown()
    server.server_close()


def test_the_config_seeds_the_hints_and_an_edit_then_wins(tmp_path, monkeypatch):
    """hints in the configuration seeds the list, destinations does when
    hints is absent, and the store follows the seed until the list is first
    edited; from then on the store's list is the list, whatever the seed
    says. Rejects a configured destinations list that is dropped, a seed
    that overrides an edit, and an edit lost when the configuration
    changes."""
    monkeypatch.setenv("XDG_AI_HOME", str(tmp_path / "ai"))
    config = tmp_path / "config.toml"
    config.write_text('destinations = ["arc", "garden"]\n')
    assert load(config)["hints"] == ["arc", "garden"]
    assert "destinations" not in load(config)
    config.write_text('destinations = ["arc"]\nhints = ["mahaf", "idea"]\n')
    assert load(config)["hints"] == ["mahaf", "idea"]

    store = Store(tmp_path / "data")
    assert store.hints(SEED) == SEED
    assert store.hints(["arc", " tray ", "Arc"]) == ["arc", "tray"]
    assert store.add_hint("tray", SEED) == [*SEED, "tray"]
    assert store.hints(["something", "else"]) == [*SEED, "tray"]
    assert store.remove_hint("arc", ["arc"]) == ["karst", "garden", "tray"]
    assert store.hints(()) == ["karst", "garden", "tray"]
    assert Store(tmp_path / "data").hints(SEED) == ["karst", "garden", "tray"]


def test_an_empty_duplicate_or_invalid_label_is_refused(service):
    """An empty or blank label, one the list holds in any case, one past
    the list's most, a place that is no place and a body of another shape
    are refused, and removing a label the list does not hold is too; none
    changes the list. Rejects a list that takes blanks or near-duplicates,
    grows without end, or loses a label to a malformed request."""
    store, port = service
    for body in (
        hint(""),
        hint("   "),
        hint("\n\t"),
        hint(3),
        hint("tray", at=-1),
        hint("tray", at="end"),
        hint("tray", at=True),
        hint("tray", extra=1),
        {"schema": "tray-hint/2", "hint": "tray"},
        {"hint": "tray"},
    ):
        assert post(port, "add", body)[0] == 400, body
    for label in ("garden", "Garden", " GARDEN "):
        status, answer = post(port, "add", hint(label))
        assert (status, answer["error"]) == (409, f"{label.strip()} is already a hint")
    assert post(port, "remove", hint("nowhere"))[0] == 404
    assert post(port, "remove", hint("arc", at=0))[0] == 400
    assert settings(port) == SEED
    assert not store.path("hints.json").exists()

    for n in range(MAX_HINTS - len(SEED)):
        assert post(port, "add", hint(f"label {n}"))[0] == 200
    assert post(port, "add", hint("one more"))[0] == 409
    assert len(settings(port)) == MAX_HINTS
    with pytest.raises(HintRefused):
        store.add_hint(" ", SEED)
    with pytest.raises(HintConflict):
        store.add_hint("ARC", SEED)
    with pytest.raises(UnknownHint):
        store.remove_hint("nowhere", SEED)


def test_the_service_refuses_an_edit_from_outside_the_allowed_logins(service):
    """POST /hints/add and /hints/remove need a login from allowed_logins,
    as every route but /readyz does: another login, or none, is 403 and
    changes nothing. Rejects hint edits open to anyone who reaches the
    service."""
    store, port = service
    for login in ("someone@else.example", None):
        assert post(port, "add", hint("tray"), login=login)[0] == 403
        assert post(port, "remove", hint("arc"), login=login)[0] == 403
    assert settings(port) == SEED
    assert not store.path("hints.json").exists()


def test_a_note_keeps_a_hint_later_removed(service):
    """A note keeps its hint whatever happens to the list: a stored note
    keeps a label removed after it arrived, and a note queued before the
    removal and sent after it is stored with its hint as sent. Rejects
    notes rewritten, or refused, for a hint the list no longer holds."""
    store, port = service
    assert put(port, "20261110T120000Z-aaaa", "stored first", hint="garden")[0] == 201
    assert post(port, "remove", hint("garden"))[0] == 200
    assert put(port, "20261110T120100Z-bbbb", "queued before", hint="garden")[0] == 201
    assert [item.hint for item in store.scan()] == ["garden", "garden"]
    assert "garden" not in settings(port)


def tray_command(tmp_path, data):
    """A program that runs this checkout's tray over the store DATA with
    SEED configured, for Emacs and the CLI."""
    config = tmp_path / "config.toml"
    config.write_text(
        f"data_dir = {json.dumps(str(data))}\nhints = {json.dumps(SEED)}\n"
    )
    program = tmp_path / "tray"
    program.write_text(
        f'#!/bin/sh\nexec {sys.executable} -m tray --config {config} "$@"\n'
    )
    program.chmod(0o755)
    return program


def emacs_hints(program):
    """The labels Emacs completes the hint over, tray-program being PROGRAM."""
    source = (
        f"(progn (require 'tray) (setq tray-program {json.dumps(str(program))})"
        " (princ (json-serialize (vconcat (tray--hints)))))"
    )
    answer = subprocess.run(
        ["emacs", "--batch", "-Q", "-L", str(ROOT / "emacs"), "--eval", source],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    return json.loads(answer.stdout)


@pytest.mark.skipif(shutil.which("emacs") is None, reason="emacs is not installed")
def test_the_phone_edits_the_hints_and_emacs_and_the_cli_see_them(service, tmp_path):
    """A label the phone adds is in the list the CLI prints and Emacs
    completes over, at the end; one the phone removes leaves both, and
    adding it back at its place, as the phone's Undo does, restores the list
    as it was. Rejects a phone list the other clients never see, Emacs
    reading the configuration's seed, and an Undo that moves the label."""
    store, port = service
    program = tray_command(tmp_path, store.root)

    def cli():
        answer = subprocess.run(
            [program, "hints", "--json"], capture_output=True, text=True, check=True
        )
        return json.loads(answer.stdout)

    status, answer = post(port, "add", hint("mahaf"))
    assert (status, answer) == (
        200,
        {"schema": "tray-hints/1", "hints": [*SEED, "mahaf"]},
    )
    assert cli()["hints"] == [*SEED, "mahaf"]
    assert emacs_hints(program) == [*SEED, "mahaf"]

    assert post(port, "remove", hint("karst"))[1]["hints"] == ["arc", "garden", "mahaf"]
    assert cli()["hints"] == emacs_hints(program) == ["arc", "garden", "mahaf"]
    assert post(port, "add", hint("karst", at=1))[1]["hints"] == [*SEED, "mahaf"]
    assert settings(port) == cli()["hints"] == [*SEED, "mahaf"]


def test_an_edit_moves_the_generation(service):
    """A change to the hint list moves the store's generation, as a change
    to an item does, so a phone listening to /events fetches the list again.
    Rejects a list edited in Emacs or a shell that a phone never sees."""
    store, port = service
    assert put(port, "20261110T120000Z-aaaa", "a note")[0] == 201
    before = fingerprint(store)
    store.add_hint("tray", SEED)
    assert fingerprint(store) != before
