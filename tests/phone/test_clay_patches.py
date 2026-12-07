"""Regression tests for tray's patched vendored Clay header and WASM artifact."""

import shutil
import subprocess
from pathlib import Path

import pytest
from test_kit import WASM, wasm_interface

ROOT = Path(__file__).parents[2]
CLAY_INCLUDE = ROOT / "phone" / "kit"
C_TEST = Path(__file__).parent / "clay_patches_test.c"
EXPECTED_IMPORTS = {
    ("kit", "measure_text"),
    ("kit", "line_height"),
    ("kit", "now_ms"),
}
MAX_NO_DEBUG_WASM_BYTES = 125 * 1024


@pytest.mark.parametrize(
    "defines",
    [
        ["-DCLAY_DISABLE_DEBUG_VIEW"],
        ["-DCLAY_DISABLE_SIMD"],
    ],
    ids=["simd-no-debug-view", "scalar-with-debug-view"],
)
def test_clay_patch_conformance(tmp_path, defines):
    """Vendored clay.h passes C11 conformance checks under both SIMD+no-debug
    and scalar+debug configurations: compile-time debug-view exclusion,
    configurable scroll-container capacity above ten, ID-checked scroll
    tracking across ephemeral arena resets and swapback cleanup, word-cache
    free-list reclamation and failure unwinding, exact measurement-cache key
    equality across 32-bit hash collisions, asymmetric length-mixed hashing,
    and trailing-space overhang wrapping."""
    clang = shutil.which("clang")
    if not clang:
        pytest.skip("clang is not installed")
    binary = tmp_path / "clay_patches_test"
    compile_result = subprocess.run(
        [
            clang,
            "-std=c11",
            "-O0",
            "-Wall",
            "-Wextra",
            "-Wno-unused-parameter",
            "-Wno-missing-field-initializers",
            "-Werror",
            *defines,
            f"-I{CLAY_INCLUDE}",
            str(C_TEST),
            "-o",
            str(binary),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert compile_result.returncode == 0, compile_result.stderr
    run_result = subprocess.run(
        [str(binary)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert run_result.returncode == 0, run_result.stderr


def test_tray_wasm_excludes_debug_view_and_keeps_exact_imports(screen_module):
    """With CLAY_DISABLE_DEBUG_VIEW enabled in phone/compile_flags.txt,
    tray.wasm stays under 125 KB, contains no debug-view UI strings, and
    preserves the exact three kit imports."""
    assert screen_module == WASM
    data = WASM.read_bytes()
    assert len(data) <= MAX_NO_DEBUG_WASM_BYTES, len(data)
    for forbidden in (b"Clay Debug Tools", b"Clay__DebugView", b"Pointer Capture Mode"):
        assert forbidden not in data, forbidden
    imports, _ = wasm_interface(data)
    assert imports == EXPECTED_IMPORTS
