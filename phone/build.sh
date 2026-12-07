#!/usr/bin/env bash
# Builds the phone app's screen module, src/tray/phone/tray.wasm, from
# phone/kit and phone/ui, or into the directory given as the argument.
#
# The module is freestanding wasm32: no libc and no WASI. The kit embeds
# gishur as a single translation unit (kit/gishur/gishur_unity.c) with
# floating-point contraction disabled (-ffp-contract=off); the linked module
# exports only what kit.h lists and imports only kit.h's imports. It is
# optimised for size (-Os), keeping it well within its 150 KB budget.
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
# The language flags live in compile_flags.txt, one to a line, which clangd
# reads too, so an editor checks the sources as they are built; its include
# paths are relative to this directory.
cflags=()
while IFS= read -r flag; do
  [[ "$flag" == -I* ]] && flag="-I$here/${flag#-I}"
  cflags+=("$flag")
done <"$here/compile_flags.txt"
cflags+=(-Os -fno-ident -ffile-prefix-map="$here"=phone)
link=(--no-entry --strip-all --export-memory -z stack-size=262144)
for name in "${exports[@]}"; do link+=("--export=$name"); done

objects=()
for source in kit/gishur/gishur_unity.c kit/scene.c kit/mem.c ui/tray.c; do
  object="$work/$(basename "$source" .c).o"
  clang "${cflags[@]}" -c "$here/$source" -o "$object"
  objects+=("$object")
done
wasm-ld "${link[@]}" "${objects[@]}" -o "$work/tray.wasm"
mkdir -p "$out_dir"
cp "$work/tray.wasm" "$out_dir/tray.wasm"
