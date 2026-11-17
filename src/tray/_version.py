"""Resolve checkout identity or the identity frozen into a distribution."""

import hashlib
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterable
from datetime import UTC, date, datetime
from email.parser import Parser
from functools import cache
from pathlib import Path

_RELEASE = r"[1-9][0-9]{3}\.[1-9][0-9]?\.[1-9][0-9]?(?:\.[1-9][0-9]*)?"
_VERSION = re.compile(
    rf"({_RELEASE})(?:a0\.dev(0|[1-9][0-9]*)\+g([0-9a-f]{{40}}|[0-9a-f]{{64}})(\.dirty)?)?"
)
# A .dirty version stands for every state of its tree, so the build the
# service names to the phone app follows it with a digest of the app's files
# (app_build), this many hex digits long.
_APP_DIGITS = 12
_BUILD = re.compile(rf"{_VERSION.pattern}(?:(?<=\.dirty)\.[0-9a-f]{{{_APP_DIGITS}}})?")
_FROZEN = "_build_version.json"


class VersionError(RuntimeError):
    """The available source cannot establish a build identity."""


def _release(value: str) -> tuple[int, ...]:
    if not re.fullmatch(_RELEASE, value):
        raise VersionError(f"Invalid CalVer release: {value!r}")
    parts = tuple(map(int, value.split(".")))
    try:
        date(*parts[:3])
    except ValueError as exc:
        raise VersionError(f"Invalid CalVer release: {value!r}") from exc
    return parts if len(parts) == 4 else (*parts, 0)


def build_order(value: str) -> tuple[int, ...]:
    """A key that orders tray versions and the builds app_build names as PEP
    440 does: by release, then a development build of a release before the
    release itself, then by its count. The commit, .dirty and the app's
    digest do not count. A value that is neither raises VersionError."""
    match = _BUILD.fullmatch(value)
    if not match:
        raise VersionError(f"Invalid tray version: {value!r}")
    development = match[2]
    if development is None:
        return (*_release(match[1]), 1, 0)
    return (*_release(match[1]), 0, int(development))


def app_build(value: str, files: Iterable[tuple[str, bytes]]) -> str:
    """The build a service of tray version value names to the phone app whose
    files it serves, each a path and its bytes: the version itself, and
    after a .dirty one, a digest of the files in path order, so that each
    state of a tree with uncommitted changes is a build of its own."""
    if not value.endswith(".dirty"):
        return value
    digest = hashlib.sha256()
    for path, data in sorted(files):
        digest.update(f"{path}\0{len(data)}\0".encode())
        digest.update(data)
    return f"{value}.{digest.hexdigest()[:_APP_DIGITS]}"


def _git(root: Path, *args: str) -> str:
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise VersionError("Git is required to identify a tray checkout") from exc
    except subprocess.CalledProcessError as exc:
        raise VersionError(
            f"Cannot establish tray Git identity: {exc.stderr.strip()}"
        ) from exc
    return result.stdout.strip()


def _owns_checkout(root: Path) -> bool:
    if not (root / ".git").exists() or not _is_project(root):
        return False
    if Path(_git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise VersionError("The Git repository must belong to the tray source root")
    files = {"pyproject.toml", "src/tray/_version.py"}
    return (
        set(_git(root, "ls-files", "--cached", "--", *sorted(files)).splitlines())
        == files
    )


def _is_project(root: Path) -> bool:
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    metadata = project.get("project")
    return isinstance(metadata, dict) and metadata.get("name") == "tray"


def _git_identity(root: Path) -> dict:
    if _git(root, "rev-parse", "--is-shallow-repository") == "true":
        raise VersionError(
            "Cannot establish tray identity from shallow history; deepen the checkout"
        )
    revision = _git(root, "rev-parse", "HEAD")
    dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=normal"))
    releases = []
    tags = _git(
        root,
        "for-each-ref",
        "--merged=HEAD",
        "--format=%(objecttype) %(refname:strip=2)",
        "refs/tags/v*",
    )
    for entry in tags.splitlines():
        kind, tag = entry.split(" ", 1)
        if not re.fullmatch(_RELEASE, tag[1:]):
            continue
        parts = _release(tag[1:])
        if kind == "tag":
            releases.append((parts, tag))
    latest = max(releases, default=None)
    anchor = latest[1] if latest else None
    if (
        anchor
        and not dirty
        and _git(root, "rev-parse", f"{anchor}^{{commit}}") == revision
    ):
        value = anchor[1:]
    else:
        head_date = datetime.fromtimestamp(
            int(_git(root, "show", "-s", "--format=%ct", "HEAD")), UTC
        ).date()
        next_parts = (head_date.year, head_date.month, head_date.day)
        if latest and next_parts <= latest[0][:3]:
            next_parts = (*latest[0][:3], latest[0][3] + 1)
        next_release = ".".join(map(str, next_parts))
        count = _git(
            root, "rev-list", "--count", f"{anchor}..HEAD" if anchor else "HEAD"
        )
        value = f"{next_release}a0.dev{count}+g{revision}" + (".dirty" if dirty else "")
    return {"schema": 1, "version": value, "revision": revision, "dirty": dirty}


def _frozen_identity(path: Path) -> dict:
    try:
        identity = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VersionError(
            "No valid frozen tray identity; use a Git checkout or a built wheel/sdist"
        ) from exc
    if not isinstance(identity, dict) or identity.get("schema") != 1:
        raise VersionError("Invalid frozen tray identity schema")
    value = identity.get("version")
    match = _VERSION.fullmatch(value) if isinstance(value, str) else None
    revision, dirty = identity.get("revision"), identity.get("dirty")
    if (
        not match
        or not isinstance(revision, str)
        or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision)
        or type(dirty) is not bool
    ):
        raise VersionError("Invalid frozen tray identity")
    _release(match[1])
    if (match[3] and match[3] != revision) or bool(match[4]) != dirty:
        raise VersionError("Frozen tray version disagrees with its provenance")
    return identity


def build_identity(root: Path) -> dict:
    """A source root's own Git takes precedence over embedded build data."""
    if _owns_checkout(root):
        return _git_identity(root)
    return _sdist_identity(root)


def _metadata_matches(path: Path, identity: dict) -> bool:
    try:
        metadata = Parser().parsestr(path.read_text(encoding="utf-8"), headersonly=True)
    except (OSError, ValueError):
        return False
    return metadata.get_all("Name") == ["tray"] and metadata.get_all("Version") == [
        identity["version"]
    ]


def _sdist_identity(root: Path) -> dict:
    identity = _frozen_identity(root / "src" / "tray" / _FROZEN)
    if not _is_project(root) or not _metadata_matches(root / "PKG-INFO", identity):
        raise VersionError(
            "Gitless tray source requires sdist PKG-INFO matching its frozen version"
        )
    return identity


def _wheel_identity(module: Path) -> dict | None:
    metadata = list(module.parent.parent.glob("tray-*.dist-info"))
    if metadata:
        identity = _frozen_identity(module.with_name(_FROZEN))
        if any(_metadata_matches(path / "METADATA", identity) for path in metadata):
            return identity
    return None


@cache
def version() -> str:
    """The running tray's version, established once per process."""
    module = Path(__file__).resolve()
    root = module.parents[2]
    if (root / "src" / "tray" / "_version.py").resolve() == module:
        try:
            owned = _owns_checkout(root)
        except VersionError:
            identity = _wheel_identity(module)
            if identity is None:
                raise
            return identity["version"]
        if owned:
            return _git_identity(root)["version"]
        identity = _wheel_identity(module)
        if identity is not None:
            return identity["version"]
        return _sdist_identity(root)["version"]
    return _frozen_identity(module.with_name(_FROZEN))["version"]
