"""Regression tests for tray's vendored gishur layout engine and WASM artifact."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_kit import WASM, WIDTH, node_named, run, state, wasm_interface

ROOT = Path(__file__).parents[2]
PHONE_DIR = ROOT / "phone"
GISHUR_DIR = PHONE_DIR / "kit" / "gishur"
C_TEST = Path(__file__).parent / "gishur_kit_test.c"
EXPECTED_IMPORTS = {
    ("kit", "measure_text"),
    ("kit", "line_height"),
    ("kit", "now_ms"),
}
EXPECTED_EXPORTS = {
    "memory",
    "kit_state",
    "kit_layout",
    "kit_dock",
    "kit_tree",
    "kit_sections",
    "kit_field_rect",
    "kit_lines",
    "kit_field_content",
    "kit_activate",
    "kit_action",
    "kit_press",
    "kit_level",
    "kit_wake",
    "kit_palette",
    "kit_error",
}
MAX_GISHUR_WASM_BYTES = 115 * 1024  # strict ceiling well under the 150 KB budget


def test_vendored_gishur_c11_conformance(tmp_path):
    """Vendored gishur passes strict C11 checks covering >10 simultaneous
    scroll containers, ID-isolated scroll state across frames, exact text
    cache key equality and invalidation, atomic frame preservation on
    capacity/depth exhaustion, and popover anchor + clip-min-whole layout."""
    clang = shutil.which("clang")
    if not clang:
        pytest.skip("clang is not installed")
    binary = tmp_path / "gishur_kit_test"
    compile_result = subprocess.run(
        [
            clang,
            "-std=c11",
            "-ffp-contract=off",
            "-O0",
            "-Wall",
            "-Wextra",
            "-Wpedantic",
            "-Wshadow",
            "-Wconversion",
            "-Wstrict-prototypes",
            "-Wmissing-prototypes",
            "-Werror",
            "-DGISHUR_BASE_PREFIX=tray_gishur_base_",
            f"-I{GISHUR_DIR / 'include'}",
            f"-I{GISHUR_DIR}",
            str(GISHUR_DIR / "gishur_unity.c"),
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


def test_tray_wasm_budget_exact_interface_and_zero_clay(screen_module):
    """tray.wasm built on gishur stays within its size ceiling, preserves the
    exact 3 kit imports and 16 exports, and leaves zero Clay references in
    phone/ or the binary."""
    assert screen_module == WASM
    data = WASM.read_bytes()
    assert len(data) <= MAX_GISHUR_WASM_BYTES, len(data)
    for forbidden in (b"Clay Debug Tools", b"Clay__DebugView", b"Pointer Capture Mode"):
        assert forbidden not in data, forbidden
    imports, exports = wasm_interface(data)
    assert imports == EXPECTED_IMPORTS
    assert exports == EXPECTED_EXPORTS

    assert not (PHONE_DIR / "kit" / "clay.h").exists()
    pattern = re.compile(r"clay", re.IGNORECASE)
    for path in sorted(PHONE_DIR.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        assert not pattern.search(text), f"unexpected Clay reference in {path}"


def test_trailing_space_overhang_and_clip_scroll_in_module(node):
    """An opened note whose first two words fit the 372 px reading column only
    when the trailing space hangs past the margin wraps onto 2 lines rather
    than 3, and a dock with 14 multi-word labels keeps every label chip
    uncompressed inside its horizontal scrolling clip."""
    # At WIDTH=412, open_row room is 372 px; kit.mjs measures 17*0.55=9.35 px/char.
    # 20 + 1 + 18 = 39 chars (364.65 px <= 372), while with trailing space 40 chars = 374 px > 372.
    body = f"{'a' * 20} {'b' * 18} {'c' * 10}"
    labels = [f"label group {i}" for i in range(14)]
    recent = [{"text": "note", "when": "12:00", "source": "text", "state": "open"}]
    [frame, updated] = run(
        node,
        [
            {
                "state": state(
                    destinations=labels,
                    recent=recent,
                    expanded=0,
                    body=body,
                )
            },
            {"layout": WIDTH},
            {
                "state": state(
                    destinations=labels,
                    recent=recent,
                    expanded=0,
                    body="WWWWW",
                )
            },
            {"layout": WIDTH},
        ],
    )

    body_lines = [
        c
        for c in frame["content"]["commands"]
        if c["kind"] == 3 and c["text"].startswith(("aaaa", "bbbb", "cccc"))
    ]
    assert [c["text"] for c in body_lines] == [f"{'a' * 20} {'b' * 18}", "c" * 10]

    clips = [
        c for c in frame["dock"]["commands"] if c["kind"] == 4 and c["scrolls"] == 1
    ]
    assert len(clips) == 1
    chips = [node_named(frame, name, role=3) for name in labels]
    assert all(chip["h"] == 48 for chip in chips)
    assert [chip["x"] for chip in chips] == sorted(chip["x"] for chip in chips)
    assert chips[-1]["x"] + chips[-1]["w"] > WIDTH

    assert "WWWWW" in [
        c["text"] for c in updated["content"]["commands"] if c["kind"] == 3
    ]
