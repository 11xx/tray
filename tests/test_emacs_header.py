import re
import shutil
import subprocess
from pathlib import Path

from packaging.version import Version

PROJECT = Path(__file__).resolve().parents[1]
RELEASE = re.compile(r"[1-9][0-9]{3}\.[1-9][0-9]?\.[1-9][0-9]?(?:\.[1-9][0-9]*)?")


def emacs_header():
    text = (PROJECT / "emacs/tray.el").read_text(encoding="utf-8")
    return re.search(r"^;; Version: (.+)$", text, re.MULTILINE)[1]


def test_emacs_header_names_the_latest_release():
    """tray.el's Version: header is a CalVer release and, in a checkout with
    a release tag, the latest one reachable from HEAD. Rejects a header
    left behind at an older release, or one that is not CalVer."""
    header = emacs_header()
    assert RELEASE.fullmatch(header)
    if not shutil.which("git") or not (PROJECT / ".git").exists():
        return
    tags = subprocess.run(
        [
            "git",
            "-C",
            str(PROJECT),
            "for-each-ref",
            "--merged=HEAD",
            "--format=%(objecttype) %(refname:strip=2)",
            "refs/tags/v*",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("\n")
    releases = [
        tag[1:]
        for kind, _, tag in (entry.partition(" ") for entry in tags if entry)
        if kind == "tag" and RELEASE.fullmatch(tag[1:])
    ]
    if releases:
        assert header == max(releases, key=Version)
