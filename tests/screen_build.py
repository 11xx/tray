"""The phone app's screen module, as phone/build.sh writes it.

Tests and the scripts in scripts/ serve src/tray in place, so they serve the
module phone/build.sh last wrote to src/tray/phone/tray.wasm. `built` is the
one rule for when that module is built again.
"""

import fcntl
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[1]
MODULE = ROOT / "src" / "tray" / "phone" / "tray.wasm"


class Unbuildable(RuntimeError):
    """The module needs building and clang or wasm-ld is not installed."""


def built():
    """MODULE, built by phone/build.sh when it is missing or older than any
    file under phone/. Raises Unbuildable without the toolchain, and
    RuntimeError when the build fails. One process builds at a time, so
    test workers starting together build it once."""
    with open(ROOT / "phone" / "build.sh") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _built()


def _built():
    newest = max(
        path.stat().st_mtime for path in (ROOT / "phone").rglob("*") if path.is_file()
    )
    if MODULE.exists() and MODULE.stat().st_mtime >= newest:
        return MODULE
    if not (shutil.which("clang") and shutil.which("wasm-ld")):
        raise Unbuildable(
            "tray.wasm is out of date and clang or wasm-ld is not installed"
        )
    result = subprocess.run(
        ["bash", str(ROOT / "phone" / "build.sh")],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"phone/build.sh failed:\n{result.stderr}")
    return MODULE
