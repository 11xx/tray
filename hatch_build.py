"""Embed the same identity used by Hatchling's package metadata, and the phone
app's screen module built from phone/ by phone/build.sh."""

import json
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        root = Path(self.root)
        package = "tray" if self.target_name == "wheel" else "src/tray"
        # An editable install runs src/tray in place, which serves the module
        # phone/build.sh last wrote there.
        if version != "editable":
            module = tempfile.TemporaryDirectory(prefix="tray-module-")
            built = subprocess.run(
                ["bash", str(root / "phone" / "build.sh"), module.name],
                check=False,
                capture_output=True,
                text=True,
            )
            sys.stderr.write(built.stderr)
            if built.returncode != 0:
                module.cleanup()
                raise RuntimeError(f"phone/build.sh could not build tray.wasm:\n{built.stderr}")
            build_data["force_include"][str(Path(module.name) / "tray.wasm")] = f"{package}/phone/tray.wasm"
            build_data["tray_module_directory"] = module
        resolver = runpy.run_path(str(root / "src" / "tray" / "_version.py"))
        identity = resolver["build_identity"](root)
        if identity["version"] != self.metadata.version:
            raise RuntimeError("tray identity changed during metadata preparation; rebuild from a stable tree")
        private = tempfile.TemporaryDirectory(prefix=".build-version-", dir=self.directory)
        destination = Path(private.name) / "_build_version.json"
        with destination.open("w", encoding="utf-8") as stream:
            json.dump(identity, stream, sort_keys=True)
            stream.write("\n")
        build_data["force_include"][str(destination)] = f"{package}/_build_version.json"
        build_data["tray_identity_directory"] = private

    def finalize(self, version, build_data, artifact_path):
        build_data.pop("tray_identity_directory").cleanup()
        if "tray_module_directory" in build_data:
            build_data.pop("tray_module_directory").cleanup()
