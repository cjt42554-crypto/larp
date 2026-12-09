#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?usage: build-dxil.sh OUTPUT_DIRECTORY}"
mkdir -p -- "$out"
for width in 32 64; do
    "${DXC:-dxc}" -T cs_6_6 -E main -O3 -Gis -D "PROBE_WAVE=$width" \
        -Fo "$out/probe-$width.dxil" -Fc "$out/probe-$width.ll" "$source_dir/probe.hlsl"
    "${DXV:-dxv}" "$out/probe-$width.dxil"
done
