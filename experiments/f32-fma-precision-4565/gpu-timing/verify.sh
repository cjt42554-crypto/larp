#!/usr/bin/env bash
set -euo pipefail

here="${F32_TIMING_DIR:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)}"
dxc="${F32_TIMING_DXC:-dxc}"
dxv="${F32_TIMING_DXV:-dxv}"
cd "$here"
for adapter in radeon nvidia; do
    wave=64
    if [[ "$adapter" == nvidia ]]; then wave=32; fi
    for shape in fma-dependent fma-independent fmac-dependent fmac-independent; do
        for suffix in gcn bindings; do
            cmp "baseline/$adapter/$shape.$suffix" "exploratory/$adapter/$shape.$suffix"
        done
        for variant in baseline exploratory; do
            shader="$variant/$adapter/$shape"
            "$dxv" "$shader.dxil"
            "$dxc" -dumpbin "$shader.dxil" >"$shader.ll"
            rg -q "^; WaveSize=$wave\b" "$shader.ll"
            rg -q 'call i32 @dx.op.waveGetLaneIndex' "$shader.ll"
            count="$(rg -c 'call float @dx.op.tertiary.f32\(i32 46,' "$shader.ll")"
            precise="$(rg -c 'call float @dx.op.tertiary.f32\(i32 46,.*!dx.precise' "$shader.ll" || true)"
            want=0
            if [[ "$variant" == exploratory ]]; then want=32; fi
            [[ "$count" == 32 && "${precise:-0}" == "$want" ]]
            printf ' wave%s FMad=%s precise=%s ' "$wave" "$count" "$want"
            sha256sum "$shader.dxil"
        done
        patched="exploratory/$adapter/$shape.ll"
        node="$(rg -m1 -o '!dx\.precise ![0-9]+' "$patched" | cut -d '!' -f 3)"
        sed -e "s/, !dx.precise !$node//g" -e "/^!$node = !{i32 1}$/d" "$patched" |
            cmp "baseline/$adapter/$shape.ll" -
    done
done
