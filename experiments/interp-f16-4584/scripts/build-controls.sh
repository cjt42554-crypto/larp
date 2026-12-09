#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
dxc="$(realpath "${1:?usage: build-controls.sh DXC DXV CONTROL_MODULE_DIRECTORY}")"
dxv="$(realpath "${2:?DXV executable}")"
out="$(realpath -m "${3:?control module output directory}")"
mkdir -p "$out"
shader="$root/fixture/probe.hlsl"
for field in 0 1 2; do
    "$dxc" -T vs_6_6 -E vs_main -O3 -pack-prefix-stable -D "FIELD=$field" -Fo "$out/vertex-$field.dxil" "$shader"
done
"$dxc" -T gs_6_6 -E gs_main -O3 -pack-prefix-stable -Fo "$out/geometry.dxil" "$shader"

while IFS=$'\t' read -r key high clamp omod; do
    "$dxc" -T ps_6_6 -E ps_main -O3 -pack-prefix-stable -D "OUT_HIGH=$high" -D "OUT_CLAMP=$clamp" -D "OUT_MOD=$omod" \
        -Fo "$out/control-$key.dxil" "$shader"
done < <(tail -n +2 "$root/fixture/cases.tsv")
for module in "$out"/*.dxil; do
    "$dxv" "$module"
done
