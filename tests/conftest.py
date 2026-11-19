import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import screen_build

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
