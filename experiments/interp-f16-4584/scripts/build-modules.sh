#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
dxv="$(realpath "${1:?usage: build-modules.sh DXV SCRATCH MODE}")"
scratch="$(realpath "${2:?scratch dir with sources from prepare.py}")"
role="${3:?base, split or overlap}"
case "$role" in base|split|overlap) ;; *) exit 1 ;; esac
out="$scratch/modules/$role"
mkdir -p "$out"
export INTERP_CASES="$root/fixture/cases.tsv" INTERP_OUTPUT="$out"
export CARGO_TARGET_DIR="$scratch/targets/$role" CARGO_PROFILE_TEST_DEBUG=0
cd -- "$scratch/sources/$role"
cargo +1.99.1 test --locked -p larp-shader --lib \
    emit::lower::raster_emit::write_pixel_shaders_for_raster_readback -- --exact --ignored --nocapture
for raw in "$out"/guest-*-raw.dxil; do
    "$dxv" -o "${raw%-raw.dxil}.dxil" "$raw"
done
