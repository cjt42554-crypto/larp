#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "$0")" && pwd)"
dxc=$1
dxv=$2
mkdir -p "$here/dxil"
for variant in mad precise-mad precise-separate; do
    defs=()
    case "$variant" in
        precise-mad) defs=(-D PRECISE_MAD=1) ;;
        precise-separate) defs=(-D PRECISE_SEPARATE=1) ;;
    esac
    "$dxc" -T cs_6_0 -E main -O3 "${defs[@]}" -Fo "$here/dxil/$variant-raw.dxil" "$here/probe.hlsl"
    "$dxv" -o "$here/dxil/$variant.dxil" "$here/dxil/$variant-raw.dxil"
    "$dxc" -dumpbin "$here/dxil/$variant.dxil" > "$here/dxil/$variant.ll"
done
