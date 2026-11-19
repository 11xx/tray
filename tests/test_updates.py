"""scripts/update_stable.py and scripts/update_dev.py, run against stand-ins
for git's signature check, uv, systemctl, the installed tray and the
service's GET /settings."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")
LOGIN = "person@example.com"

pytestmark = pytest.mark.skipif(not GIT, reason="the update scripts need Git")

# Each stand-in reads and writes the files of the machine it plays a part
# in, under $STUB_DIR: what it was asked to do, as JSON lines in
# <name>.log, the installed wheel in `installed`, the build the service
# answers with in `served`, the versions whose service fails to start in
# `broken`, and the commits without a good signature in `unsigned`. The
# development copy's `tray --version` prints `dev_version`, and its service
# answers with `dev_build`, or `dev_version` without one.
STUBS = {
    "git": """
if "verify-commit" in sys.argv:
    unsigned = (stub / "unsigned").read_text().split() if (stub / "unsigned").exists() else []
    sys.exit(1 if sys.argv[-1] in unsigned else 0)
os.execv(os.environ["STUB_GIT"], ["git", *sys.argv[1:]])
""",
    "uv": """
args = sys.argv[1:]
if args[0] == "build":
    out, source = Path(args[args.index("--out-dir") + 1]), Path(args[-1])
    git = lambda *a: subprocess.run([os.environ["STUB_GIT"], "-C", source, *a],
        capture_output=True, text=True, check=True).stdout.strip()
    head = git("rev-parse", "HEAD")
    record({"source": str(source), "cwd": os.getcwd(), "head": head,
            "status": git("status", "--porcelain"),
            "marker": (source / "marker.txt").read_text()})
    out.mkdir(parents=True, exist_ok=True)
    make_wheel(out, f"2026.11.10a0.dev1+g{head}")
elif args[:2] == ["tool", "install"]:
    record({"install": args[-1]})
    (stub / "installed").write_text(args[-1])
else:
    record({"args": args})
""",
    "systemctl": """
record({"args": sys.argv[1:]})
unit = sys.argv[-1]
if unit == "tray.service" and (stub / "installed").exists():
    version = wheel_version((stub / "installed").read_text())
    broken = (stub / "broken").read_text().split() if (stub / "broken").exists() else []
    serve("" if version in broken else version)
elif unit == "tray-dev.service":
    built = stub / "dev_build"
    serve((built if built.exists() else stub / "dev_version").read_text())
""",
    "tray": """
if sys.argv[1:] == ["--version"]:
    version = (stub / "dev_version").read_text() if "STUB_DEV" in os.environ else (
        wheel_version((stub / "installed").read_text()))
    print("tray " + version)
elif sys.argv[-2:] == ["config", "--json"]:
    print(json.dumps({"listen": os.environ["STUB_LISTEN"], "allowed_logins": [os.environ["STUB_LOGIN"]]}))
else:
    sys.exit(2)
""",
}

PRELUDE = """
import json, os, subprocess, sys, time, zipfile
from pathlib import Path
stub = Path(os.environ["STUB_DIR"])
name = Path(sys.argv[0]).name
def record(entry):
    with open(stub / f"{name}.log", "a") as log:
        log.write(json.dumps(entry) + "\\n")
def make_wheel(out, version):
    path = out / f"tray-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as wheel:
        wheel.writestr(f"tray-{version}.dist-info/METADATA",
                       f"Metadata-Version: 2.4\\nName: tray\\nVersion: {version}\\n")
    return path
def wheel_version(path):
    with zipfile.ZipFile(path) as wheel:
        [meta] = [n for n in wheel.namelist() if n.endswith("METADATA")]
        return wheel.read(meta).decode().split("Version: ")[-1].strip()
def serve(version):
    delay = float(os.environ.get("STUB_START_DELAY", "0.5"))
    (stub / "served").write_text(json.dumps({"version": version, "at": time.time() + delay}))
"""


class Service(BaseHTTPRequestHandler):
    """GET /settings as the service answers it: the build in `served`, for
    the allowed login, once that build has started; 503 while none has."""

    def do_GET(self):
        served = self.server.stub / "served"
        state = json.loads(served.read_text()) if served.exists() else None
        if state and time.time() >= state["at"]:
            self.server.current = state["version"]
        version = self.server.current
        if self.path != "/settings" or self.headers["Tailscale-User-Login"] != LOGIN:
            self.send_response(403)
        elif not version:
            self.send_response(503)
        else:
            self.server.answers.append(version)
            body = json.dumps({"version": version}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.end_headers()

    def log_message(self, *args):
        pass


class Machine:
    """A checkout holding the update scripts in a Git repository of its
    own, the stand-ins on PATH, and a service answering on loopback."""

    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.stub = tmp_path / "stub"
        self.bin = tmp_path / "bin"
        self.root = tmp_path / "checkout"
        self.cache = tmp_path / "cache"
        for directory in (self.stub, self.bin, self.root / "scripts"):
            directory.mkdir(parents=True)
        for name, body in STUBS.items():
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n{PRELUDE}\n{body}")
            path.chmod(0o755)
        for name in ("update_stable.py", "update_dev.py", "copies.py"):
            shutil.copy(PROJECT / "scripts" / name, self.root / "scripts" / name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
        self.server.stub, self.server.current, self.server.answers = self.stub, "", []
        threading.Thread(
            target=self.server.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "XDG_CACHE_HOME": str(self.cache),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "STUB_DIR": str(self.stub),
            "STUB_GIT": GIT,
            "STUB_LISTEN": f"127.0.0.1:{self.server.server_address[1]}",
            "STUB_LOGIN": LOGIN,
        }
        self.git("init", "--quiet")

    def git(self, *args):
        return subprocess.run(
            [
                GIT,
                "-c",
                "user.name=T",
                "-c",
                "user.email=t@example.com",
                "-c",
                "commit.gpgsign=false",
                "-C",
                self.root,
                *args,
            ],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, marker):
        (self.root / "marker.txt").write_text(marker)
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", marker)
        return self.git("rev-parse", "HEAD")

    def install(self, commit):
        """Install commit's build as the running stable copy, the way it
        was installed before any update."""
        out = self.tmp / "installed-before"
        out.mkdir()
        version = f"2026.11.10a0.dev1+g{commit}"
        wheel = out / f"tray-{version}-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr(
                f"tray-{version}.dist-info/METADATA", f"Version: {version}\n"
            )
        (self.stub / "installed").write_text(str(wheel))
        self.server.current = version
        return version

    def log(self, name):
        path = self.stub / f"{name}.log"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def stable(self, *args):
        return self.script("update_stable.py", *args)

    def script(self, name, *args, **env):
        return subprocess.run(
            [sys.executable, self.root / "scripts" / name, "--timeout", "2", *args],
            env={**self.env, **env},
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )


@pytest.fixture
def machine(tmp_path):
    machine = Machine(tmp_path)
    yield machine
    machine.server.shutdown()


def test_stable_update_refuses_an_unsigned_revision(machine):
    """A revision whose commit has no good signature is refused before
    anything is built, installed or restarted. Rejects an update that
    installs a build nobody signed."""
    first = machine.commit("first")
    machine.install(first)
    second = machine.commit("second")
    (machine.stub / "unsigned").write_text(second)
    result = machine.stable("HEAD")
    assert result.returncode == 1
    assert "has no good signature" in result.stderr
    assert machine.log("uv") == [] and machine.log("systemctl") == []


def test_dev_update_waits_for_the_build_of_its_dirty_checkout(machine):
    """With uncommitted changes, the development copy is updated once its
    service names the checkout's .dirty version with a digest of the app's
    files after it, and the update says that build; a build of another
    commit with the same digest is not the update. Rejects an update that
    waits for the bare version, which a .dirty service never names, and one
    that takes a .dirty build by its digest alone."""
    (machine.root / "phone").mkdir()
    (machine.root / "phone" / "build.sh").write_text("exit 0\n")
    (machine.root / ".venv" / "bin").mkdir(parents=True)
    (machine.root / ".venv" / "bin" / "tray").symlink_to(machine.bin / "tray")
    dirty = f"2026.11.10a0.dev1+g{'a' * 40}.dirty"
    (machine.stub / "dev_version").write_text(dirty)
    (machine.stub / "dev_build").write_text(f"{dirty}.0123456789ab")
    result = machine.script("update_dev.py", STUB_DEV="1")
    assert result.returncode == 0, result.stderr
    assert f"runs {dirty}.0123456789ab" in result.stderr
    assert ["--user", "restart", "tray-dev.service"] in [
        entry["args"] for entry in machine.log("systemctl")
    ]
    # systemctl restart returns once the old copy has stopped.
    machine.server.current = ""
    other = f"2026.11.10a0.dev1+g{'b' * 40}.dirty.0123456789ab"
    (machine.stub / "dev_build").write_text(other)
    result = machine.script(
        "update_dev.py", "--timeout", "0", STUB_DEV="1", STUB_START_DELAY="0"
    )
    assert result.returncode == 1
    assert f"answered with {other}, not {dirty}" in result.stderr
