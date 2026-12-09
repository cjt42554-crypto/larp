#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
out="$(realpath -m "${1:?usage: build-raster.sh OUTPUT_EXE}")"
mkdir -p "$(dirname "$out")"
compiler="${MINGW_GXX:-x86_64-w64-mingw32-g++-posix}"
"$compiler" -std=c++17 -O2 -static "$root/fixture/raster_readback.cpp" -o "$out" -ld3d12 -ldxgi -luuid
