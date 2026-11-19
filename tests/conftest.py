import json
import os
import shlex
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest
import screen_build
from notes import digest, note

from tray.store import Store


@pytest.fixture(scope="session")
def screen_module():
    """src/tray/phone/tray.wasm, built once per session by
    screen_build.built when it is missing or stale."""
    try:
        return screen_build.built()
    except screen_build.Unbuildable as reason:
        pytest.skip(str(reason))
    except RuntimeError as failure:
        pytest.fail(str(failure), pytrace=False)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def env(tmp_path):
    """Environment for the CLI with config and data under tmp_path."""
    return {
        **os.environ,
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_AI_HOME": str(tmp_path / "ai"),
    }


@pytest.fixture
def tray(env):
    """Run the tray CLI in a subprocess; parse stdout as JSON when --json is given."""

    def run(*args, input=None, check=True):
        result = subprocess.run(
            [sys.executable, "-m", "tray", *args],
            input=input,
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        if check and result.returncode != 0:
            raise AssertionError(f"tray {args} failed: {result.stderr}")
        if check and "--json" in args:
            return json.loads(result.stdout)
        return result

    return run


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def make_stub(tmp_path):
    """Write an executable stand-in for ai-transcribe with fixed behaviour and
    return its path; its runs are counted in the file at path.count."""

    def make(exit=0, sleep=0, name="ai-transcribe", stdout=None):
        path = tmp_path / "bin" / name
        path.parent.mkdir(exist_ok=True)
        settings = {
            "STUB_EXIT": str(exit),
            "STUB_SLEEP": str(sleep),
            "STUB_COUNT": str(path) + ".count",
        }
        if stdout is not None:
            settings["STUB_STDOUT"] = stdout
        assignments = " ".join(f"{k}={shlex.quote(v)}" for k, v in settings.items())
        stub = FIXTURES / "transcribe" / "stub.py"
        path.write_text(
            "#!/bin/sh\n"
            f"exec env {assignments} {shlex.quote(sys.executable)} "
            f'{shlex.quote(str(stub))} "$@"\n'
        )
        path.chmod(0o755)
        return path

    return make


@pytest.fixture
def real_notes(tmp_path, monkeypatch):
    configured = os.environ.get("TRAY_TEST_AI_TRANSCRIBE")
    if not configured:
        pytest.skip(
            "set TRAY_TEST_AI_TRANSCRIBE to the fixture-capable ai-transcribe executable"
        )
    executable = Path(configured)
    assert executable.is_absolute() and os.access(executable, os.X_OK), configured
    roots = {
        name: tmp_path / name
        for name in (
            "HOME",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
            "TMPDIR",
        )
    }
    for name, path in roots.items():
        path.mkdir(mode=0o700)
        monkeypatch.setenv(name, str(path))
    for key in tuple(os.environ):
        if key.startswith("AI_TRANSCRIBE_") or key in {
            "OPENAI_API_KEY",
            "OPENROUTER_API_KEY",
            "ELEVENLABS_API_KEY",
            "HF_TOKEN",
        }:
            monkeypatch.delenv(key)
    settings = roots["XDG_CONFIG_HOME"] / "ai-transcribe" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text('[setups.notes.routing]\nbackend = "fixture"\noffline = true\n')
    script = tmp_path / "notes.json"
    monkeypatch.setenv("AI_TRANSCRIBE_FIXTURE", str(script))

    default_id = "20261108T120000Z-v01c"

    @cache
    def media(id):
        frequency = 220 + sum(id.encode())
        output = tmp_path / f"{id}.webm"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={frequency}:duration=12",
                "-c:a",
                "libopus",
                str(output),
            ],
            check=True,
            timeout=20,
        )
        return output.read_bytes()

    class Notes:
        program = executable

        def cli(self, store, id=default_id, *, program=executable):
            config = tmp_path / "tray.toml"
            config.write_text(
                f"transcriber = {json.dumps(str(program))}\n"
                f"data_dir = {json.dumps(str(store.root))}\n"
            )
            return subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tray",
                    "--config",
                    str(config),
                    "transcribe",
                    id,
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout.strip()

        def reading(self, segments):
            script.write_text(
                json.dumps(
                    {
                        "schema": "ai-transcribe-fixture/1",
                        "windows": [{"language": "en", "segments": segments}],
                    }
                )
            )
            script.chmod(0o600)

        def recording(self, id=default_id):
            return media(id)

        def blob(self, id=default_id):
            return digest(self.recording(id))

        def voice(self, store, id=default_id, text=""):
            note(store, text, audio=[self.recording(id)], source="phone", id=id)

        def calls(self):
            ledger = roots["XDG_STATE_HOME"] / "ai-transcribe" / "usage.jsonl"
            return (
                [json.loads(line) for line in ledger.read_text().splitlines()]
                if ledger.exists()
                else []
            )

    fixture = Notes()
    fixture.reading(
        [
            {"text": "Remember to file the tray note.", "start": 0.1, "end": 3.2},
            {"text": "It goes to the arc journal.", "start": 4.1, "end": 6.0},
            {"text": "A second thought after a pause.", "start": 8.6, "end": 11.5},
        ]
    )
    return fixture
