import json
import os
import subprocess
import sys

import pytest

from tray.store import Store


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
