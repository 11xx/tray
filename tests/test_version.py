import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import pytest
from packaging.version import Version

from tray import _version

PROJECT = Path(__file__).resolve().parents[1]
GIT = shutil.which("git")

needs_git = pytest.mark.skipif(not GIT, reason="Git fixtures require Git")


class GitSource:
    """A copy of the tray source as a fresh checkout holds it, with the
    phone app's C sources and no built module, in a Git repository of its
    own, whose commits are dated 2026-10-05 UTC unless a commit names
    another time."""

    def __init__(self, parent):
        self.parent = parent
        self.root = parent / "source"
        self.root.mkdir()
        for name in (
            "pyproject.toml",
            "hatch_build.py",
            ".gitignore",
            "README.md",
            "uv.lock",
        ):
            shutil.copyfile(PROJECT / name, self.root / name)
        shutil.copytree(
            PROJECT / "src",
            self.root / "src",
            ignore=shutil.ignore_patterns(
                "__pycache__", "_build_version.json", ".build-version-*", "tray.wasm"
            ),
        )
        shutil.copytree(PROJECT / "phone", self.root / "phone")
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.env.update(
            GIT_AUTHOR_DATE="2026-10-05T12:00:00+00:00",
            GIT_COMMITTER_DATE="2026-10-05T12:00:00+00:00",
        )
        self.git("init", "--quiet")
        self.commit()

    def git(self, *args):
        result = subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-C",
                str(self.root),
                *args,
            ],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def commit(self, when=None):
        if when:
            self.env.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        self.git("add", ".")
        self.git("commit", "--quiet", "--allow-empty", "-m", "Fixture")
        return self.git("rev-parse", "HEAD")

    def tag(self, version):
        self.git("tag", "--annotate", f"v{version}", "-m", "Fixture release")

    def identity(self):
        return _version.build_identity(self.root)["version"]

    def checkout_version(self, cwd=None, env=None):
        source_env = self.env | {"PYTHONPATH": str(self.root / "src")} | (env or {})
        result = subprocess.run(
            [sys.executable, "-m", "tray", "--version"],
            cwd=cwd or self.root,
            env=source_env,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip().removeprefix("tray ")


@pytest.fixture
def source(tmp_path):
    return GitSource(tmp_path)


@needs_git
def test_untagged_identity_is_deterministic_and_source_cli_uses_it(source):
    """With no release tag, the version is the HEAD commit's UTC date as the
    next release, a0.dev and the commits since the root, and the full
    revision; `tray --version` from the source prints it, from any
    directory. Rejects a fixed manifest version and a count from anywhere
    but the root."""
    revision = source.git("rev-parse", "HEAD")
    expected = f"2026.10.5a0.dev1+g{revision}"
    assert source.identity() == expected
    assert source.checkout_version(cwd=source.parent) == expected
    revision = source.commit()
    assert source.identity() == f"2026.10.5a0.dev2+g{revision}"


@needs_git
def test_clean_annotated_release_and_same_day_releases(source):
    """A clean checkout at an annotated release tag is that release; commits
    after it count from it toward the same day's next release, and same-day
    releases order numerically. Rejects a tagged release shown as a
    development build and v2026.10.5.10 sorted before v2026.10.5.2."""
    source.tag("2026.10.5")
    assert source.identity() == "2026.10.5"
    assert source.checkout_version() == "2026.10.5"
    revision = source.commit()
    assert source.identity() == f"2026.10.5.1a0.dev1+g{revision}"
    source.tag("2026.10.5.1")
    assert source.identity() == "2026.10.5.1"
    source.tag("2026.10.5.2")
    source.tag("2026.10.5.10")
    assert source.identity() == "2026.10.5.10"
    revision = source.commit()
    assert source.identity() == f"2026.10.5.11a0.dev1+g{revision}"


@needs_git
def test_later_commit_date_and_backward_clock(source):
    """The next release is the HEAD commit's UTC date, or the latest release
    plus one when that date is not later. Rejects a local-time date and a
    next release that sorts before the latest release."""
    source.tag("2026.10.5")
    revision = source.commit("2026-10-06T00:30:00+02:00")
    assert source.identity() == f"2026.10.5.1a0.dev1+g{revision}"
    revision = source.commit("2026-10-07T00:30:00+00:00")
    assert source.identity() == f"2026.10.7a0.dev2+g{revision}"
    revision = source.commit("2026-10-04T12:00:00+00:00")
    assert source.identity() == f"2026.10.5.1a0.dev3+g{revision}"


@needs_git
def test_dirty_tracked_staged_and_untracked_changes(source):
    """A tracked, staged or untracked change makes a tagged checkout a
    .dirty development build of the next release. Rejects a modified tree
    reported as the clean release."""
    source.tag("2026.10.5")
    revision = source.git("rev-parse", "HEAD")
    readme = source.root / "README.md"
    readme.write_text(readme.read_text() + "\nFixture edit\n")
    expected = f"2026.10.5.1a0.dev0+g{revision}.dirty"
    assert source.identity() == expected
    assert source.checkout_version() == expected
    source.git("add", "README.md")
    assert source.identity() == expected
    source.git("reset", "--quiet", "HEAD", "README.md")
    source.git("checkout", "--", "README.md")
    (source.root / "untracked.py").write_text("# Fixture\n")
    assert source.identity() == expected


@needs_git
def test_ignored_files_and_stale_frozen_identity_do_not_override_git(source):
    """In a checkout, Git decides the version: ignored files, a stale frozen
    identity and stale package metadata do not. Rejects a checkout that
    reports what an earlier build left behind."""
    source.tag("2026.10.5")
    frozen = source.root / "src/tray/_build_version.json"
    frozen.write_text('{"version": "0.1.0"}')
    metadata = source.root / "src/tray-stale.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: tray\nVersion: 0.1.0\n")
    (source.root / ".git/info/exclude").write_text("src/*.dist-info/\n")
    (source.root / "dist").mkdir()
    (source.root / "dist/fixture").write_text("Synthetic ignored content")
    assert source.identity() == "2026.10.5"
    assert source.checkout_version() == "2026.10.5"
    revision = source.commit()
    assert source.checkout_version() == f"2026.10.5.1a0.dev1+g{revision}"


@needs_git
def test_lightweight_unrelated_and_unreachable_tags_are_not_releases(source):
    """Only annotated CalVer v-tags reachable from HEAD are releases.
    Rejects a lightweight tag, a padded or non-CalVer tag, and a tag on
    another branch counted as a release."""
    source.git("tag", "v2026.10.5")
    source.git("tag", "--annotate", "v0.1.0", "-m", "Legacy fixture")
    source.git("tag", "--annotate", "v2026.10.05", "-m", "Padded fixture")
    revision = source.git("rev-parse", "HEAD")
    expected = f"2026.10.5a0.dev1+g{revision}"
    assert source.identity() == expected
    source.git("checkout", "--quiet", "-b", "future")
    source.commit()
    source.tag("2026.10.7")
    source.git("checkout", "--quiet", "--detach", revision)
    assert source.identity() == expected


@needs_git
def test_linked_worktree_uses_its_own_head(source):
    """A linked worktree's version follows its own HEAD. Rejects reading the
    main checkout's HEAD."""
    source.tag("2026.10.5")
    linked = source.parent / "linked"
    source.git("worktree", "add", "--quiet", "--detach", str(linked))
    assert _version.build_identity(linked)["version"] == "2026.10.5"
    source.commit()
    assert _version.build_identity(linked)["version"] == "2026.10.5"


@needs_git
def test_missing_git_shallow_history_and_invalid_tag_dates_fail(source):
    """A checkout without Git, a shallow clone and a release tag that is no
    date are refused. Rejects a commit count taken from truncated history
    and a release made of an impossible date."""
    with (
        patch.dict(os.environ, {"PATH": ""}),
        pytest.raises(_version.VersionError, match="Git is required"),
    ):
        source.identity()
    shallow = source.parent / "shallow"
    subprocess.run(
        ["git", "clone", "--quiet", "--depth=1", source.root.as_uri(), str(shallow)],
        env=source.env,
        check=True,
    )
    with pytest.raises(_version.VersionError, match="shallow"):
        _version.build_identity(shallow)
    source.tag("2026.13.5")
    with pytest.raises(_version.VersionError, match="Invalid CalVer"):
        source.identity()
    source.git("tag", "--delete", "v2026.13.5")
    source.git("tag", "v2026.13.5")
    with pytest.raises(_version.VersionError, match="Invalid CalVer"):
        source.identity()


@needs_git
def test_git_environment_cannot_redirect_source_identity(source):
    """GIT_DIR in the environment does not change which repository names
    the source. Rejects identity read from another repository."""
    source.tag("2026.10.5")
    with patch.dict(os.environ, {"GIT_DIR": str(source.parent / "missing")}):
        assert source.identity() == "2026.10.5"


@needs_git
def test_gitless_used_source_copy_rejects_stale_identity(source):
    """A source copy without Git and without sdist metadata has no version:
    `tray --version` fails. Rejects a stale frozen identity reported for
    source that has changed since."""
    identity = _version.build_identity(source.root)
    (source.root / "src/tray/_build_version.json").write_text(json.dumps(identity))
    source.commit("2026-10-06T12:00:00+00:00")
    (source.root / "src/tray/local.py").write_text("VALUE = 'copy edit'\n")
    shutil.rmtree(source.root / ".git")
    with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
        source.identity()
    result = subprocess.run(
        [sys.executable, "-m", "tray", "--version"],
        check=False,
        cwd=source.root,
        env=source.env | {"PYTHONPATH": str(source.root / "src")},
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "sdist PKG-INFO" in result.stderr


@needs_git
def test_checkout_requires_tracked_project_and_version_module(source):
    """A repository counts as tray's checkout only when it tracks tray's
    pyproject.toml and _version.py. Rejects identity taken from a
    repository that merely contains the files."""
    identity = _version.build_identity(source.root)
    (source.root / "src/tray/_build_version.json").write_text(json.dumps(identity))
    for filename in ("pyproject.toml", "src/tray/_version.py"):
        source.git("rm", "--cached", filename)
        with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
            source.identity()
        source.git("reset", "--quiet", "HEAD", filename)
    (source.root / "pyproject.toml").write_text('[project]\nname = "other-project"\n')
    with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
        source.identity()


def test_invalid_and_missing_frozen_identity_fail(tmp_path):
    """Without Git, the version is the frozen identity, and only when it is
    well formed, agrees with its own revision and dirtiness, and matches the
    sdist's PKG-INFO. Rejects a missing, malformed or contradicted frozen
    identity."""
    root = tmp_path
    (root / "pyproject.toml").write_text('[project]\nname = "tray"\n')
    frozen = root / "src/tray/_build_version.json"
    frozen.parent.mkdir(parents=True)
    with pytest.raises(_version.VersionError, match="No valid frozen"):
        _version.build_identity(root)
    for bad in ("not json", "[]", '{"schema": 2}', '{"schema": 1, "version": "0.1.0"}'):
        frozen.write_text(bad)
        with pytest.raises(_version.VersionError):
            _version.build_identity(root)
    identity = {
        "schema": 1,
        "version": "2026.10.5",
        "revision": "a" * 40,
        "dirty": False,
    }
    frozen.write_text(json.dumps(identity))
    with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
        _version.build_identity(root)
    (root / "PKG-INFO").write_text(
        "Metadata-Version: 2.4\nName: tray\nVersion: 2026.10.5\n"
    )
    assert _version.build_identity(root) == identity
    identity.update(version=f"2026.10.5.1a0.dev0+g{'a' * 40}.dirty", dirty=True)
    frozen.write_text(json.dumps(identity))
    with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
        _version.build_identity(root)
    (root / "PKG-INFO").write_text(f"Name: tray\nVersion: {identity['version']}\n")
    assert _version.build_identity(root) == identity
    for metadata in (
        f"Name: another\nVersion: {identity['version']}\n",
        f"Name: tray\nVersion: {identity['version']}\nVersion: {identity['version']}\n",
        "Name: tray\n",
        "not metadata",
    ):
        (root / "PKG-INFO").write_text(metadata)
        with pytest.raises(_version.VersionError, match="sdist PKG-INFO"):
            _version.build_identity(root)
    (root / "PKG-INFO").write_text(f"Name: tray\nVersion: {identity['version']}\n")
    for changes in ({"revision": "b" * 40}, {"dirty": False}, {"version": "2026.10.5"}):
        frozen.write_text(json.dumps(identity | changes))
        with pytest.raises(_version.VersionError):
            _version.build_identity(root)


def test_pep440_orders_same_day_releases_before_the_next_date():
    """Same-day releases sort after their day and before the next, and
    development builds before the release they lead to. Rejects a scheme
    whose versions PEP 440 orders otherwise."""
    ordered = [
        "2026.9.9",
        f"2026.9.9.1a0.dev3+g{'a' * 40}",
        "2026.9.9.1",
        "2026.9.9.2",
        "2026.9.9.10",
        f"2026.9.10a0.dev1+g{'a' * 40}.dirty",
        "2026.9.10",
    ]
    versions = [Version(value) for value in ordered]
    assert all(a < b for a, b in pairwise(versions))
    assert Version("2026.9.9.0") == Version("2026.9.9")


def test_an_apps_dirty_build_orders_as_its_version_whatever_its_digest():
    """The build a .dirty version names to the phone app, the version and 12
    hex digits of its files' digest, is a PEP 440 version that build_order
    takes and orders as the version itself, whatever the digits: letters,
    digits alone or a leading zero. A digest after a clean version, of
    another length or not hex is no tray build. Rejects a client gate that
    refuses a development app, or orders it by its digest, and a digest
    that app_build gives a clean version."""
    dirty = f"2026.11.10a0.dev9+g{'a' * 40}.dirty"
    for digest in ("0123456789ab", "000000000000", "999999999999", "abcdefabcdef"):
        build = f"{dirty}.{digest}"
        assert _version.build_order(build) == _version.build_order(dirty)
        assert Version(build) > Version(f"2026.11.10a0.dev8+g{'a' * 40}")
        assert Version(build) < Version("2026.11.10")
    files = [("index.html", b"page"), ("app.js", b"code")]
    built = _version.app_build(dirty, files)
    assert built.startswith(dirty + ".") and len(built) == len(dirty) + 13
    assert _version.build_order(built) == _version.build_order(dirty)
    assert _version.app_build(dirty, reversed(files)) == built
    clean = f"2026.11.10a0.dev9+g{'a' * 40}"
    assert _version.app_build(clean, files) == clean
    assert _version.app_build("2026.11.10", files) == "2026.11.10"
    for wrong in (
        f"{clean}.0123456789ab",
        "2026.11.10.0123456789ab",
        f"{dirty}.0123456789a",
        f"{dirty}.0123456789abc",
        f"{dirty}.0123456789AB",
        f"{dirty}.dirty",
    ):
        with pytest.raises(_version.VersionError):
            _version.build_order(wrong)


def test_cli_and_package_metadata_report_the_derived_version():
    """`tray --version` prints the version derived from where tray runs,
    and the installed package's metadata names the same one. Rejects a
    version fixed in the manifest or the code."""
    result = subprocess.run(
        [sys.executable, "-m", "tray", "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    derived = _version.version()
    assert result.stdout == f"tray {derived}\n"
    assert Version(derived)
    assert importlib.metadata.version("tray") == derived
    if (PROJECT / ".git").exists():
        assert derived == _version.build_identity(PROJECT)["version"]


def test_build_order_follows_pep_440_without_the_commit():
    """Builds order as PEP 440 orders them: by release, a development build
    before the release it leads to, its count in number order, so dev10
    follows dev9, and two builds that differ only by commit or .dirty are
    equal. Rejects an order by text, which puts dev10 before dev9 and a
    release before its own development builds, and one that tells builds
    apart by their commit."""
    a, b = "a" * 40, "b" * 64
    ordered = [
        "2026.11.9",
        f"2026.11.9.1a0.dev2+g{a}",
        "2026.11.9.1",
        f"2026.11.10a0.dev9+g{a}",
        f"2026.11.10a0.dev10+g{a}",
        "2026.11.10",
        "2026.11.10.2",
        "2026.11.10.10",
        "2026.12.1",
    ]
    keys = [_version.build_order(value) for value in ordered]
    assert all(x < y for x, y in pairwise(keys))
    assert all(Version(x) < Version(y) for x, y in pairwise(ordered))
    assert _version.build_order(f"2026.11.10a0.dev9+g{a}") == _version.build_order(
        f"2026.11.10a0.dev9+g{b}.dirty"
    )
    for wrong in ("2026.11", "2026.11.31", "2026.11.10a0.dev9", "next"):
        with pytest.raises(_version.VersionError):
            _version.build_order(wrong)
