#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo="${1:?supply a local larpcity/larp repository containing both revisions}"
dxc="${DXC:-dxc}"
dxv="${DXV:-dxv}"
cxx="${FORMULA_CXX:-x86_64-w64-mingw32-g++}"
python3 -B "$root/compile.py" "$repo" --dxc "$dxc" --dxv "$dxv"
"$cxx" --version > "$root/cxx-version.txt"
"$cxx" -std=c++20 -O2 -static -Wall -Wextra "$root/run.cpp" -o "$root/formula.exe" -ld3d12 -ldxgi -luuid
for rounding in nearest toward-zero; do
    python3 -B "$root/fixture.py" "$root/input-$rounding" --rounding "$rounding" > "$root/fixture-$rounding.log"
done
(cd -- "$root" && sha256sum formula.exe shaders/rounding.dxil > binaries.sha256)
