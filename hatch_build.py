"""Embed the same identity used by Hatchling's package metadata."""

import json
import runpy
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        resolver = runpy.run_path(str(root / "src" / "tray" / "_version.py"))
        identity = resolver["build_identity"](root)
        if identity["version"] != self.metadata.version:
            raise RuntimeError("tray identity changed during metadata preparation; rebuild from a stable tree")
        private = tempfile.TemporaryDirectory(prefix=".build-version-", dir=self.directory)
        destination = Path(private.name) / "_build_version.json"
        with destination.open("w", encoding="utf-8") as stream:
            json.dump(identity, stream, sort_keys=True)
            stream.write("\n")
        member = "tray/_build_version.json" if self.target_name == "wheel" else "src/tray/_build_version.json"
        build_data["force_include"][str(destination)] = member
        build_data["tray_identity_directory"] = private

    def finalize(self, version, build_data, artifact_path):
        build_data.pop("tray_identity_directory").cleanup()
