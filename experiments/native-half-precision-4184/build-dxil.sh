#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
dxc="$(realpath "$(command -v "${1:-dxc}")")"
dxv="$(realpath "$(command -v "${2:-dxv}")")"
out="${3:-$here/repro-dxil}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
cd "$here"
"$dxc" --version
for wave in 32 64; do
    for variant in mad precise-mad precise-separate; do
        definitions=()
        case "$variant" in
            precise-mad) definitions=(-D PRECISE_MAD=1) ;;
            precise-separate) definitions=(-D PRECISE_SEPARATE=1) ;;
        esac
        path="$out/${variant}-wave${wave}"
        "$dxc" -T cs_6_6 -E main -HV 2021 -O3 -enable-16bit-types \
            -D "TEST_WAVE=$wave" "${definitions[@]}" -Fo "$path-raw.dxil" probe.hlsl
        "$dxv" -o "$path.dxil" "$path-raw.dxil"
        "$dxc" -dumpbin "$path.dxil" > "$path.ll"
    done
done
