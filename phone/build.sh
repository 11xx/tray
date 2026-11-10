#!/usr/bin/env bash
# Builds the phone app's screen module, src/tray/phone/tray.wasm, from
# phone/kit and phone/ui, or into the directory given as the argument.
#
# The module is freestanding wasm32: no libc and no WASI. Clay is built
# without CLAY_WASM, whose export attributes would export Clay's own API and
# import its measurement under names of Clay's; the kit exports what kit.h
# lists and imports only kit.h's imports. It is optimised for size (-Os),
# which keeps it near two thirds of its 150 KB budget where -O2 fills it.
# The module is a build product, never committed: the package build and the
# tests run this script. The same sources and clang make the same bytes;
# TOOLCHAIN names the clang tray is built with, and another may make
# different bytes.
set -euo pipefail

TOOLCHAIN="clang version 23.1.1"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out_dir="${1:-$here/../src/tray/phone}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

missing=()
for tool in clang wasm-ld; do
  command -v "$tool" >/dev/null || missing+=("$tool")
done
if ((${#missing[@]})); then
  echo "build.sh: tray.wasm is built with clang and wasm-ld ($TOOLCHAIN); not on the path: ${missing[*]}" >&2
  exit 1
fi

clang_version="$(clang --version | head -n 1)"
case "$clang_version" in
  *"$TOOLCHAIN"*) ;;
  *) echo "build.sh: warning: $clang_version is not the recorded $TOOLCHAIN" >&2 ;;
esac

exports=(kit_state kit_layout kit_dock kit_tree kit_sections kit_field_rect kit_lines kit_field_content
         kit_activate kit_action kit_press kit_level kit_wake kit_palette kit_error)
cflags=(--target=wasm32 -nostdlib -ffreestanding -Os -mbulk-memory -std=c11
        -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers
        -fno-ident -ffile-prefix-map="$here"=phone -I "$here/kit")
link=(--no-entry --strip-all --export-memory -z stack-size=262144)
for name in "${exports[@]}"; do link+=("--export=$name"); done

objects=()
for source in kit/scene.c kit/mem.c ui/tray.c; do
  object="$work/$(basename "$source" .c).o"
  clang "${cflags[@]}" -c "$here/$source" -o "$object"
  objects+=("$object")
done
wasm-ld "${link[@]}" "${objects[@]}" -o "$work/tray.wasm"
mkdir -p "$out_dir"
cp "$work/tray.wasm" "$out_dir/tray.wasm"
