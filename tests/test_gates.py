"""scripts/gates.py: the gates a change's paths can affect."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT / "scripts/gates.py"
GATES = ["test", "phone", "lint", "emacs"]


def select(paths, gates=GATES):
    request = {
        "schema": "arc-gate-delta/1",
        "source_tree": "a" * 40,
        "target_tree": "b" * 40,
        "paths": paths,
        "gates": gates,
    }
    done = subprocess.run(
        [sys.executable, SCRIPT],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        check=True,
    )
    reply = json.loads(done.stdout)
    assert reply["schema"] == "arc-gate-selection/1"
    assert reply["complete"] is True
    assert reply["request"] == request
    return reply["gates"]


@pytest.mark.parametrize(
    "paths, gates",
    [
        (["emacs/tray.el", "tests/emacs/tray-test.el"], ["test", "emacs"]),
        (["tests/emacs/fixtures/list.json"], ["emacs"]),
        (["CHANGELOG.md", "README.md"], []),
        (["src/tray/guide.md", "CHANGELOG.md"], ["test"]),
        (["src/tray/service.py"], ["test", "phone", "lint"]),
        (["src/tray/phone/app.js"], ["test", "phone"]),
        (["phone/ui/tray.c"], ["phone"]),
        (["tests/phone/test_list.py"], ["phone", "lint"]),
        (["tests/test_store.py"], ["test", "lint"]),
        (["hatch_build.py"], ["test", "lint"]),
    ],
)
def test_a_change_selects_the_gates_its_paths_can_affect(paths, gates):
    """Each kind of file selects the gates that exercise it and no other.
    Rejects an Emacs change that runs the browser tests, and a service
    change that skips them."""
    assert select(paths) == gates


@pytest.mark.parametrize("path", ["pyproject.toml", "uv.lock", "Makefile", "src/x.c"])
def test_a_path_no_rule_names_selects_every_gate(path):
    """A file of a kind no rule names runs every gate, also beside files
    that select few. Rejects a new kind of file gated by nothing."""
    assert select(["CHANGELOG.md", path]) == GATES


def test_only_declared_gates_are_named():
    """The answer names no gate the request did not declare, which arc would
    refuse. Rejects a rule naming a gate the project dropped."""
    assert select(["src/tray/service.py"], ["lint", "other"]) == ["lint"]


def test_a_request_it_cannot_read_is_answered_incomplete():
    """Input that is not a delta gets an incomplete answer, on which arc runs
    every gate. Rejects a selection made from a request it did not read."""
    for text in ("", "{}", '{"schema": "arc-gate-delta/2", "paths": [], "gates": []}'):
        done = subprocess.run(
            [sys.executable, SCRIPT],
            input=text,
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(done.stdout)["complete"] is False


def test_every_tracked_file_is_named_by_a_rule_or_gated_in_full():
    """Each tracked file either matches a rule or is one of the few gated in
    full on purpose. Rejects a tracked file that silently runs every gate."""
    tracked = subprocess.run(
        ["git", "-C", PROJECT, "ls-files"], check=False, capture_output=True, text=True
    )
    if tracked.returncode:
        pytest.skip("not a Git checkout")
    spec = importlib.util.spec_from_file_location("gates", SCRIPT)
    gates = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gates)
    in_full = {
        path
        for path in tracked.stdout.splitlines()
        if gates.affected([path], GATES) == GATES
    }
    assert in_full == {".gitignore", "pyproject.toml", "uv.lock"}
