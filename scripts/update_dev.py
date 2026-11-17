#!/usr/bin/env python3
"""Update the development copy, tray-dev.service, to this checkout.

    scripts/update_dev.py [--config PATH] [--timeout SECONDS]

It rebuilds the screen module (phone/build.sh), syncs the checkout's
environment (uv sync), restarts tray-dev.service and nothing else, and is
done when the copy's GET /settings names a build of the version the
checkout's `.venv/bin/tray --version` prints (copies.builds). --config is the
configuration tray-dev.service runs with, by default
$XDG_CONFIG_HOME/tray/dev.toml.
"""

import argparse
import os
import sys
from pathlib import Path

from copies import Stop, answered_build, builds, run, say, settings_request

ROOT = Path(__file__).resolve().parents[1]
UNIT = "tray-dev.service"


def default_config():
    base = os.environ.get("XDG_CONFIG_HOME", "")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".config"
    return root / "tray" / "dev.toml"


def main():
    parser = argparse.ArgumentParser(
        description="Update the development copy to this checkout."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=default_config(),
        help="the configuration tray-dev.service runs with",
    )
    parser.add_argument(
        "--timeout", type=float, default=60, help="seconds to wait for the service (60)"
    )
    args = parser.parse_args()
    tray = ROOT / ".venv" / "bin" / "tray"
    try:
        say("update_dev", "building the screen module")
        run("bash", ROOT / "phone" / "build.sh")
        run("uv", "sync", "--locked", "--project", ROOT, cwd=ROOT)
        version = run(tray, "--version").removeprefix("tray ")
        request = settings_request(
            run(tray, "--config", args.config, "config", "--json")
        )
        run("systemctl", "--user", "restart", UNIT)
        seen = answered_build(request, version, args.timeout)
        if not builds(seen, version):
            raise Stop(
                f"{UNIT} answered with {seen or 'nothing'}, not {version}, within "
                f"{args.timeout:g} s; see journalctl --user -u {UNIT}"
            )
    except Stop as stop:
        say("update_dev", str(stop))
        sys.exit(1)
    say("update_dev", f"{UNIT} runs {seen}")


if __name__ == "__main__":
    main()
