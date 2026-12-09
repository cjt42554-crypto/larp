#!/usr/bin/env bash
set -euo pipefail

fixture="$(cd -- "$(dirname -- "$0")/../fixture" && pwd)"
dxc="$(realpath "${1:?usage: build-control.sh DXC DXV DESTINATION}")"
dxv="$(realpath "${2:?DXV executable}")"
out="$(realpath -m "${3:?signed control destination}")"
mkdir -p "$(dirname "$out")"
"$dxc" -T cs_6_6 -E main -O3 -Fo "$out" "$fixture/sample.hlsl"
"$dxv" "$out"
printf '%s  %s\n' 33f9e59a76f48db5fd652af4eb9dfea75acca3fbd0906dcd37f95daa25d87bf2 "$out" | sha256sum -c -
