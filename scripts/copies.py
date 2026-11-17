"""What update_stable.py and update_dev.py share: running a step, where a
copy of the service answers, and waiting until it answers with a build.

A copy names its build in GET /settings's `version`: the version `tray
--version` prints, and after a .dirty one a digest of the app's files. The
request goes straight to loopback with the first of the copy's
`allowed_logins`, as `tailscale serve` would send it.
"""

import json
import re
import subprocess
import sys
import time
import urllib.request

LOGIN_HEADER = "Tailscale-User-Login"


class Stop(Exception):
    """A step failed; the message says which and why."""


def run(*command, cwd=None):
    """A command's output; a failure stops with its error output."""
    result = subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip()
        raise Stop(f"{' '.join(map(str, command))} failed:\n{output}")
    return result.stdout.strip()


def say(script, message):
    print(f"{script}: {message}", file=sys.stderr, flush=True)


def settings_request(config_json):
    """The GET /settings request for a copy, from `tray config --json`."""
    config = json.loads(config_json)
    if not config["allowed_logins"]:
        raise Stop(
            "allowed_logins is empty, so the service refuses every request that "
            "would name its build"
        )
    host, _, port = config["listen"].rpartition(":")
    host = host.removeprefix("[").removesuffix("]")
    if ":" in host:
        host = f"[{host}]"
    return urllib.request.Request(
        f"http://{host}:{port}/settings",
        headers={LOGIN_HEADER: config["allowed_logins"][0]},
    )


def builds(seen, version):
    """Whether seen, the build a copy names, is one of version: the version
    itself, or a .dirty one with the app's digest after it."""
    if seen == version:
        return True
    return (
        version.endswith(".dirty")
        and isinstance(seen, str)
        and re.fullmatch(re.escape(version) + r"\.[0-9a-f]{12}", seen) is not None
    )


def answered_build(request, version, timeout):
    """Wait up to timeout seconds for the copy to name a build of version;
    the last build it named, or None when it never answered."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    seen = None
    while True:
        try:
            with opener.open(request, timeout=2) as answer:
                seen = json.load(answer).get("version")
        except (OSError, ValueError):
            pass
        if builds(seen, version) or time.monotonic() >= deadline:
            return seen
        time.sleep(0.25)
