import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tray.store import Store

ROOT = Path(__file__).parents[1]
SCREEN_MODULE = ROOT / "src" / "tray" / "phone" / "tray.wasm"


@pytest.fixture(scope="session")
def screen_module():
    """src/tray/phone/tray.wasm, which phone/build.sh writes there; built
    once per session when it is missing or older than any file under
    phone/."""
    sources = (ROOT / "phone").rglob("*")
    newest = max(path.stat().st_mtime for path in sources if path.is_file())
    if SCREEN_MODULE.exists() and SCREEN_MODULE.stat().st_mtime >= newest:
        return SCREEN_MODULE
    if not (shutil.which("clang") and shutil.which("wasm-ld")):
        pytest.skip("tray.wasm is out of date and clang or wasm-ld is not installed")
    built = subprocess.run(
        ["bash", str(ROOT / "phone" / "build.sh")],
        check=False,
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        pytest.fail(f"phone/build.sh failed:\n{built.stderr}", pytrace=False)
    return SCREEN_MODULE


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

    def make(exit=0, sleep=0, silent=False, name="ai-transcribe"):
        path = tmp_path / "bin" / name
        path.parent.mkdir(exist_ok=True)
        settings = {
            "STUB_EXIT": str(exit),
            "STUB_SLEEP": str(sleep),
            "STUB_COUNT": str(path) + ".count",
            "STUB_SILENT": "1" if silent else "",
        }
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
