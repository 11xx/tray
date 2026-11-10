#!/usr/bin/env python3
"""Update the stable copy, the installed tray that tray.service runs, to a
signed revision of this checkout, or undo the last update.

    scripts/update_stable.py REVISION [--config PATH] [--timeout SECONDS]
    scripts/update_stable.py --undo [--config PATH] [--timeout SECONDS]

REVISION is a commit or a tag. Each step stops the update with a message
when it fails:

1. The revision's commit must have a good signature (`git verify-commit`).
2. Its wheel is built from a fresh clone at that commit under
   $XDG_CACHE_HOME/tray/stable/, never from the working tree. The build
   needs clang and wasm-ld.
3. The wheel installed now is kept there too, rebuilt from its own commit
   the first time, so the update can be undone.
4. The new wheel is installed (`uv tool install --reinstall`), tray.service
   restarts, and the update is done when GET /settings names its version.
5. When the service does not come back with that version, the kept wheel is
   installed again and tray.service restarted.

--undo installs the kept wheel the same way, and keeps the one it replaces,
so a second --undo redoes the update. --config names the configuration
tray.service runs with, when its unit passes one.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from email.parser import Parser
from pathlib import Path

from copies import Stop, answered_build, run, say, settings_request

ROOT = Path(__file__).resolve().parents[1]
UNIT = "tray.service"
# A build between releases names its commit, and .dirty when its tree had
# changes.
BUILT_FROM = re.compile(r"\+g([0-9a-f]{40}|[0-9a-f]{64})(\.dirty)?$")


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME", "")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".cache"
    return root / "tray" / "stable"


def commit_of(revision):
    found = subprocess.run(
        [
            "git",
            "-C",
            ROOT,
            "rev-parse",
            "--verify",
            "--quiet",
            f"{revision}^{{commit}}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if found.returncode != 0:
        raise Stop(f"this checkout has no commit {revision!r}")
    return found.stdout.strip()


def verify(revision, commit):
    checked = subprocess.run(
        ["git", "-C", ROOT, "verify-commit", commit],
        check=False,
        capture_output=True,
        text=True,
    )
    if checked.returncode != 0:
        raise Stop(
            f"{revision} ({commit[:12]}) has no good signature, so it is not "
            f"installed:\n{checked.stderr.strip()}"
        )


def wheel_version(wheel):
    with zipfile.ZipFile(wheel) as archive:
        [name] = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
        metadata = archive.read(name).decode("utf-8")
    return Parser().parsestr(metadata, headersonly=True)["Version"]


def build(commit, cache):
    """Build commit's wheel from a fresh clone and keep it under cache."""
    missing = [tool for tool in ("clang", "wasm-ld") if shutil.which(tool) is None]
    if missing:
        raise Stop(
            f"building tray needs clang and wasm-ld; not on PATH: {' '.join(missing)}"
        )
    export, out = cache / "export", cache / "out"
    for directory in (export, out):
        shutil.rmtree(directory, ignore_errors=True)
    try:
        run("git", "clone", "--quiet", "--no-checkout", ROOT, export)
        run("git", "-C", export, "checkout", "--quiet", "--detach", commit)
        run("uv", "build", "--wheel", "--out-dir", out, export, cwd=export)
        [wheel] = out.glob("tray-*.whl")
        kept = cache / "wheels" / wheel.name
        kept.parent.mkdir(parents=True, exist_ok=True)
        wheel.replace(kept)
    finally:
        for directory in (export, out):
            shutil.rmtree(directory, ignore_errors=True)
    return {"version": wheel_version(kept), "wheel": str(kept)}


def installed_version(tray):
    return run(tray, "--version").removeprefix("tray ")


def read_state(cache):
    try:
        return json.loads((cache / "state.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"installed": None, "previous": None}


def write_state(cache, installed, previous):
    """Record the installed and kept wheels, and delete every other one."""
    state = cache / "state.json"
    staged = state.with_suffix(".new")
    staged.write_text(
        json.dumps({"installed": installed, "previous": previous}, indent=2) + "\n",
        encoding="utf-8",
    )
    staged.replace(state)
    kept = {Path(entry["wheel"]).name for entry in (installed, previous) if entry}
    for wheel in (cache / "wheels").glob("*.whl"):
        if wheel.name not in kept:
            wheel.unlink()


def keep_installed(state, version, cache):
    """The installed build's wheel: the one the last update installed, or
    rebuilt from the commit or release tag its version names."""
    recorded = state["installed"]
    if (
        recorded
        and recorded["version"] == version
        and Path(recorded["wheel"]).is_file()
    ):
        return recorded
    match = BUILT_FROM.search(version)
    if match and match[2]:
        raise Stop(
            f"the installed tray {version} was built from a tree with changes, "
            "so it cannot be rebuilt to undo this update; install a build of a "
            "commit first"
        )
    revision = match[1] if match else f"v{version}"
    say("update_stable", f"keeping the installed {version}: building {revision}")
    kept = build(commit_of(revision), cache)
    if kept["version"] != version:
        raise Stop(f"{revision} builds {kept['version']}, not the installed {version}")
    return kept


def switch(to, back, request, timeout):
    """Install to and restart; when the service does not answer with its
    version, install back and restart, and stop saying so."""
    try:
        run("uv", "tool", "install", "--reinstall", to["wheel"])
        run("systemctl", "--user", "restart", UNIT)
        seen = answered_build(request, to["version"], timeout)
        if seen == to["version"]:
            return
        problem = (
            f"{UNIT} answered with {seen or 'nothing'}, not {to['version']}, "
            f"within {timeout:g} s"
        )
    except Stop as failure:
        problem = str(failure)
    say("update_stable", f"{problem}\nputting {back['version']} back")
    run("uv", "tool", "install", "--reinstall", back["wheel"])
    run("systemctl", "--user", "restart", UNIT)
    if answered_build(request, back["version"], timeout) != back["version"]:
        raise Stop(
            f"{back['version']} is installed again, but {UNIT} does not answer "
            f"with it either; see journalctl --user -u {UNIT}"
        )
    raise Stop(f"rolled back: {UNIT} runs {back['version']} again")


def update(revision, tray, request, timeout, cache):
    commit = commit_of(revision)
    verify(revision, commit)
    version = installed_version(tray)
    state = read_state(cache)
    previous = keep_installed(state, version, cache)
    say("update_stable", f"building {revision} ({commit[:12]})")
    new = build(commit, cache)
    if new["version"] == version:
        write_state(cache, previous, state["previous"])
        say("update_stable", f"{version} is already installed")
        return
    try:
        switch(new, previous, request, timeout)
    except Stop:
        write_state(cache, previous, state["previous"])
        raise
    write_state(cache, new, previous)
    say("update_stable", f"{UNIT} runs {new['version']}; --undo puts {version} back")


def undo(tray, request, timeout, cache):
    state = read_state(cache)
    installed, previous = state["installed"], state["previous"]
    if not previous:
        raise Stop("no update to undo")
    version = installed_version(tray)
    if version != installed["version"]:
        raise Stop(
            f"the installed tray is {version}, not the {installed['version']} "
            "the last update installed, so there is no update to undo"
        )
    switch(previous, installed, request, timeout)
    write_state(cache, previous, installed)
    say(
        "update_stable",
        f"{UNIT} runs {previous['version']}; --undo puts {version} back",
    )


def main():
    parser = argparse.ArgumentParser(
        description="Update the stable tray to a signed revision, or undo the last update."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("revision", nargs="?", help="a commit or a tag")
    target.add_argument("--undo", action="store_true", help="undo the last update")
    parser.add_argument("--config", help="the configuration tray.service runs with")
    parser.add_argument(
        "--timeout", type=float, default=60, help="seconds to wait for the service (60)"
    )
    args = parser.parse_args()
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    try:
        tray = shutil.which("tray")
        if tray is None:
            raise Stop("no tray on PATH: install the stable copy first")
        config = ["--config", args.config] if args.config else []
        request = settings_request(run(tray, *config, "config", "--json"))
        if args.undo:
            undo(tray, request, args.timeout, cache)
        else:
            update(args.revision, tray, request, args.timeout, cache)
    except Stop as stop:
        say("update_stable", str(stop))
        sys.exit(1)


if __name__ == "__main__":
    main()
