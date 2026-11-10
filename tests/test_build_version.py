import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from email.parser import Parser

import pytest
from test_version import PROJECT, GitSource

UV = shutil.which("uv")
TOOLCHAIN = re.search(
    r'^TOOLCHAIN="(.+)"$', (PROJECT / "phone/build.sh").read_text(), re.MULTILINE
).group(1)

pytestmark = pytest.mark.skipif(
    not all(map(shutil.which, ("uv", "git", "clang", "wasm-ld"))),
    reason="Build fixtures require uv, Git, clang and wasm-ld",
)


def path_without(directory, *names):
    """A PATH of one directory holding every command on this PATH but NAMES."""
    directory.mkdir()
    for entry in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(entry):
            continue
        for command in os.scandir(entry):
            linked = directory / command.name
            if (
                command.name not in names
                and not linked.exists()
                and command.is_file()
                and os.access(command.path, os.X_OK)
            ):
                linked.symlink_to(command.path)
    return str(directory)


# Runs in an installed tray with no Git on the path.
PROBE = """\
import importlib.metadata as metadata
import json
import shutil
from tray import _version

assert shutil.which('git') is None
assert not metadata.requires('tray')
assert _version.version() == metadata.version('tray')
print(json.dumps({'version': _version.version(), 'metadata': metadata.version('tray')}))
"""

INTERLEAVING = """\
import json, sys, tarfile, zipfile
from email.parser import Parser
from pathlib import Path
from unittest.mock import patch
from hatchling.builders.plugin.interface import BuilderInterface
from hatchling.builders.wheel import WheelBuilder
from hatchling.builders.sdist import SdistBuilder

root, output, kind = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
builder_type = SdistBuilder if kind == 'sdist' else WheelBuilder
build_version = 'editable' if kind == 'editable' else 'standard'
first = builder_type(str(root))
shared = root / 'src/tray/_build_version.json'
real = BuilderInterface.recurse_forced_files
private_paths, artifacts, versions = [], [], []

def forced(self, inclusion_map):
    sources = [Path(source) for source, member in inclusion_map.items()
               if member.endswith('/_build_version.json')]
    assert len(sources) == 1, inclusion_map
    private = sources[0]
    assert private != shared
    private_paths.append(private)
    if self is first:
        stale = json.loads(private.read_text())
        stale['version'] = stale['version'].replace('a0.dev', 'a0.dev9', 1)
        shared.write_text(json.dumps(stale))
        with (root / 'README.md').open('a') as stream:
            stream.write('\\nConcurrent fixture edit\\n')
        second = builder_type(str(root))
        artifacts.append(next(second.build(directory=str(output / 'second'), versions=[build_version])))
        versions.append(second.metadata.version)
    yield from real(self, inclusion_map)

with patch.object(BuilderInterface, 'recurse_forced_files', forced):
    artifacts.append(next(first.build(directory=str(output / 'first'), versions=[build_version])))
    versions.append(first.metadata.version)

assert versions[0] != versions[1], versions
assert len(set(private_paths)) == 2, private_paths
assert all(not path.parent.exists() for path in private_paths), private_paths
for artifact, expected in zip(artifacts, versions):
    if kind == 'sdist':
        with tarfile.open(artifact) as archive:
            names = archive.getnames()
            frozen_names = [name for name in names if name.endswith('/src/tray/_build_version.json')]
            assert len(frozen_names) == 1, frozen_names
            identity = json.load(archive.extractfile(frozen_names[0]))
            meta_name = next(name for name in names if name.endswith('/PKG-INFO'))
            metadata = Parser().parsestr(archive.extractfile(meta_name).read().decode())
    else:
        with zipfile.ZipFile(artifact) as archive:
            names = archive.namelist()
            assert names.count('tray/_build_version.json') == 1
            identity = json.loads(archive.read('tray/_build_version.json'))
            meta_name = next(name for name in names if name.endswith('/METADATA'))
            metadata = Parser().parsestr(archive.read(meta_name).decode())
    assert metadata['Version'] == identity['version'] == expected
    assert not metadata.get_all('Requires-Dist')
    assert not any('.build-version-' in name for name in names), names
print(json.dumps({'kind': kind, 'versions': versions, 'private_files': len(private_paths)}))
"""


class Builds(GitSource):
    def run_command(self, args, cwd=None, env=None):
        result = subprocess.run(
            args,
            check=False,
            cwd=cwd or self.parent,
            env=env or self.env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout.strip()

    def build(self, source, output, *options, env=None):
        self.run_command(
            [
                UV,
                "build",
                "--offline",
                "--no-config",
                "--python",
                sys.executable,
                "--out-dir",
                str(output),
                *options,
                str(source),
            ],
            env=env,
        )


@pytest.fixture
def builds(tmp_path):
    return Builds(tmp_path)


def test_wheel_and_sdist_rebuild_keep_identity_without_git_or_checkout(builds):
    """A wheel and an sdist carry the version they were built at, untagged,
    released, released twice the same day and dirty; a wheel rebuilt from
    the sdist without Git, the sdist's source run without Git, and both
    wheels installed report it too, through `tray --version` and package
    metadata. Rejects a build that loses its identity away from Git or
    derives another one from wherever it is installed."""
    artifacts = []
    for label in ("untagged", "release", "same-day", "dirty"):
        if label == "release":
            builds.tag("2026.10.5")
        elif label == "same-day":
            builds.commit()
            builds.tag("2026.10.5.1")
        elif label == "dirty":
            (builds.root / "src/tray/fixture.py").write_text("VALUE = 'local change'\n")
        expected = builds.identity()
        output = builds.parent / label
        builds.build(builds.root, output, "--wheel")
        builds.build(builds.root, output, "--sdist")
        wheel = next(output.glob("*.whl"))
        sdist = next(output.glob("*.tar.gz"))
        with zipfile.ZipFile(wheel) as archive:
            meta_name = next(
                name
                for name in archive.namelist()
                if name.endswith(".dist-info/METADATA")
            )
            meta = Parser().parsestr(archive.read(meta_name).decode())
            frozen = json.loads(archive.read("tray/_build_version.json"))
            assert meta["Version"] == expected, label
            assert frozen["version"] == expected, label
        with tarfile.open(sdist) as archive:
            names = archive.getnames()
            meta_name = next(name for name in names if name.endswith("/PKG-INFO"))
            meta = Parser().parsestr(archive.extractfile(meta_name).read().decode())
            frozen_name = next(
                name for name in names if name.endswith("/src/tray/_build_version.json")
            )
            assert meta["Version"] == expected, label
            assert json.load(archive.extractfile(frozen_name))["version"] == expected, (
                label
            )
            assert any(name.endswith("/hatch_build.py") for name in names), label
        artifacts.append((label, expected, wheel, sdist))

    shutil.rmtree(builds.root)
    outside = builds.parent / "unrelated"
    outside.mkdir()
    builds.run_command(["git", "init", "--quiet", str(outside)])
    temporary = outside / "scratch"
    temporary.mkdir()
    no_git = builds.env | {
        "PATH": path_without(builds.parent / "no-git", "git"),
        "PYTHONPATH": "",
        "TMPDIR": str(temporary),
    }
    assert shutil.which("git", path=no_git["PATH"]) is None
    for label, expected, wheel, sdist in artifacts:
        rebuilt = outside / f"rebuilt-{label}"
        builds.build(sdist, rebuilt, "--wheel", env=no_git)
        rebuilt_wheel = next(rebuilt.glob("*.whl"))
        with tarfile.open(sdist) as archive:
            extracted = outside / f"extracted-{label}"
            archive.extractall(extracted, filter="data")
            source = next(extracted.iterdir())
        env = no_git | {"PYTHONPATH": str(source / "src")}
        value = builds.run_command(
            [sys.executable, "-m", "tray", "--version"], cwd=outside, env=env
        )
        assert value == f"tray {expected}", label

        for kind, artifact in (("wheel", wheel), ("rebuilt-sdist", rebuilt_wheel)):
            venv = outside / f"venv-{label}-{kind}"
            builds.run_command(
                [
                    UV,
                    "venv",
                    "--offline",
                    "--no-config",
                    "--python",
                    sys.executable,
                    str(venv),
                ],
                env=no_git,
            )
            python = venv / "bin/python"
            builds.run_command(
                [
                    UV,
                    "pip",
                    "install",
                    "--offline",
                    "--no-config",
                    "--no-deps",
                    "--python",
                    str(python),
                    str(artifact),
                ],
                env=no_git,
            )
            working = outside / f"run-{label}-{kind}"
            working.mkdir()
            env = no_git | {"PATH": str(venv / "bin")}
            probe = json.loads(
                builds.run_command([str(python), "-c", PROBE], cwd=working, env=env)
            )
            assert probe == {"version": expected, "metadata": expected}, (label, kind)
            value = builds.run_command(
                [str(venv / "bin/tray"), "--version"], cwd=working, env=env
            )
            assert value == f"tray {expected}", (label, kind)


def test_uv_editable_metadata_follows_commits_tags_and_dirty_transitions(builds):
    """`uv run` in a checkout reports the checkout's version through the
    code and the package metadata alike, after each commit, tag and edit.
    Rejects metadata frozen at the first install of the checkout."""
    probe = (
        "import json, importlib.metadata as m; from tray import _version; "
        "print(json.dumps([_version.version(), m.version('tray')]))"
    )

    def check():
        expected = builds.identity()
        output = builds.run_command(
            [
                UV,
                "run",
                "--offline",
                "--project",
                str(builds.root),
                "--python",
                sys.executable,
                "python",
                "-c",
                probe,
            ]
        )
        assert json.loads(output) == [expected, expected]

    builds.tag("2026.10.5")
    check()
    readme = builds.root / "README.md"
    original = readme.read_bytes()
    readme.write_bytes(original + b"\nFixture edit\n")
    check()
    readme.write_bytes(original)
    check()
    builds.commit()
    check()
    builds.tag("2026.10.5.1")
    check()


@pytest.mark.parametrize("kind", ["wheel", "editable", "sdist"])
def test_archive_identity_is_private_across_interleaved_builds(builds, kind):
    """Each build freezes its own identity in a private file, so a second
    build that starts while the first runs neither reads nor overwrites the
    first's. Rejects a shared _build_version.json in the source tree."""
    output = builds.parent / f"interleaved-{kind}"
    result = builds.run_command(
        [
            UV,
            "run",
            "--offline",
            "--no-project",
            "--with",
            "hatchling>=1.27,<2",
            "--with",
            "editables",
            "--python",
            sys.executable,
            "python",
            "-c",
            INTERLEAVING,
            str(builds.root),
            str(output),
            kind,
        ]
    )
    receipt = json.loads(result)
    assert receipt["kind"] == kind
    assert receipt["private_files"] == 2
    assert receipt["versions"][0] != receipt["versions"][1]


def test_build_does_not_create_shared_checkout_identity(builds):
    """Building leaves the checkout clean: no _build_version.json in the
    source and no private identity directory in the output. Rejects a build
    that dirties the tree whose version it just named."""
    shared = builds.root / "src/tray/_build_version.json"
    assert not shared.exists()
    output = builds.parent / "private-output"
    builds.build(builds.root, output, "--wheel", "--sdist")
    assert not shared.exists()
    assert not list(output.glob(".build-version-*"))
    assert builds.git("status", "--porcelain") == ""


@pytest.mark.parametrize(
    "layout",
    ["unrelated-project", "tracked-module", "untracked-module", "linked-worktree"],
)
def test_target_src_wheel_ignores_unrelated_checkout_with_or_without_git(
    builds, layout
):
    """A wheel installed into a src directory of some other repository
    reports the version it was built at, with Git on the path or not.
    Rejects deriving the version from the repository it lands in."""
    expected = builds.identity()
    output = builds.parent / "artifacts"
    builds.build(builds.root, output, "--wheel")
    wheel = next(output.glob("*.whl"))
    deploy = builds.parent / layout
    deploy.mkdir()
    builds.run_command(["git", "init", "--quiet", str(deploy)])
    target = deploy / "src"
    builds.run_command(
        [
            UV,
            "pip",
            "install",
            "--offline",
            "--no-config",
            "--no-deps",
            "--python",
            sys.executable,
            "--target",
            str(target),
            str(wheel),
        ]
    )
    (deploy / ".gitignore").write_text("src/\n")
    name = "tray" if layout == "untracked-module" else "other-project"
    (deploy / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n')
    args = [
        "git",
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=/dev/null",
        "-C",
        str(deploy),
    ]
    builds.run_command([*args, "add", ".gitignore", "pyproject.toml"])
    if layout == "tracked-module":
        builds.run_command([*args, "add", "--force", "src/tray/_version.py"])
    builds.run_command([*args, "commit", "--quiet", "-m", "Fixture deploy"])
    if layout == "linked-worktree":
        linked = deploy.with_name("deploy-linked")
        builds.run_command(
            [*args, "worktree", "add", "--quiet", "--detach", str(linked)]
        )
        target = linked / "src"
        builds.run_command(
            [
                UV,
                "pip",
                "install",
                "--offline",
                "--no-config",
                "--no-deps",
                "--python",
                sys.executable,
                "--target",
                str(target),
                str(wheel),
            ]
        )
    probe = (
        "import importlib.metadata as m; from tray import _version; "
        "assert _version.version() == m.version('tray'); print(_version.version())"
    )
    env = builds.env | {"PYTHONPATH": str(target)}
    assert builds.run_command([sys.executable, "-c", probe], env=env) == expected
    assert (
        builds.run_command([sys.executable, "-c", probe], env=env | {"PATH": ""})
        == expected
    )


def test_the_package_carries_the_module_phone_build_makes(builds):
    """A fresh checkout's wheel holds tray/phone/tray.wasm, and its sdist
    src/tray/phone/tray.wasm with phone/'s sources, the bytes phone/build.sh
    makes; a wheel built from the sdist without Git builds them again. The
    checkout gains no module of its own. Rejects a package without the
    screen module, or with a module other than the sources build."""
    module = builds.root / "src/tray/phone/tray.wasm"
    assert not module.exists()
    reference = builds.parent / "reference"
    builds.run_command(["bash", str(builds.root / "phone/build.sh"), str(reference)])
    expected = (reference / "tray.wasm").read_bytes()
    output = builds.parent / "artifacts"
    builds.build(builds.root, output, "--wheel", "--sdist")
    assert not module.exists()
    with zipfile.ZipFile(next(output.glob("*.whl"))) as archive:
        assert archive.read("tray/phone/tray.wasm") == expected
    sdist = next(output.glob("*.tar.gz"))
    with tarfile.open(sdist) as archive:
        names = {name.split("/", 1)[1]: name for name in archive.getnames()}
        assert archive.extractfile(names["src/tray/phone/tray.wasm"]).read() == expected
        assert {"phone/build.sh", "phone/kit/kit.h", "phone/ui/tray.c"} <= set(names)
    rebuilt = builds.parent / "rebuilt"
    env = builds.env | {"PATH": path_without(builds.parent / "no-git", "git")}
    builds.build(sdist, rebuilt, "--wheel", env=env)
    with zipfile.ZipFile(next(rebuilt.glob("*.whl"))) as archive:
        assert archive.read("tray/phone/tray.wasm") == expected


def test_a_build_without_clang_fails_naming_the_toolchain(builds):
    """Building the package with no clang on the path fails before any
    artifact, with a message naming clang and wasm-ld and the recorded
    toolchain. Rejects a package built without its screen module and a
    failure that leaves the person guessing which tools it wants."""
    output = builds.parent / "artifacts"
    env = builds.env | {"PATH": path_without(builds.parent / "no-clang", "clang")}
    result = subprocess.run(
        [UV, "build", "--offline", "--no-config", "--python", sys.executable]
        + ["--wheel", "--out-dir", str(output), str(builds.root)],
        check=False,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    message = f"tray.wasm is built with clang and wasm-ld ({TOOLCHAIN}); not on the path: clang"
    assert message in result.stderr, result.stderr
    assert not list(output.glob("*.whl"))
