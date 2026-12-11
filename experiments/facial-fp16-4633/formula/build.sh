#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
build="$(realpath -m -- "${1:?set the output directory}")"
dxc="${DXC:-dxc}"
dxv="${DXV:-dxv}"
compiler="${CXX:-x86_64-w64-mingw32-g++}"
mkdir -p -- "$build"

for role in prior head; do
    "$dxc" -nologo -T cs_6_6 -E main -HV 2021 -O3 -Qstrip_reflect -Qstrip_debug \
        -DLARP_VIEW_HEAP_SIZE=1000000u "$source_dir/hlsl/$role.hlsl" -Fo "$build/$role.dxil"
    "$dxv" "$build/$role.dxil"
done
"$dxc" -nologo -T cs_6_6 -E main -HV 2021 -O3 -Qstrip_reflect -Qstrip_debug \
    "$source_dir/rounding.hlsl" -Fo "$build/rounding.dxil"
"$dxv" "$build/rounding.dxil"
"$compiler" -std=c++20 -O2 -static -Wall -Wextra -Wpedantic "$source_dir/run.cpp" \
    -ld3d12 -ldxgi -luuid -o "$build/formula.exe"

for rounding in nearest toward-zero; do
    python3 -B "$source_dir/fixture.py" --rounding "$rounding" "$build/input-$rounding"
done
