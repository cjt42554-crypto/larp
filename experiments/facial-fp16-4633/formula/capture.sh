#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
build="$(realpath -e -- "${1:?set the build directory}")"
captures="$(realpath -m -- "${2:?set the capture root}")"
adapter="${3:?choose radeon or nvidia}"
mode="${4:?choose probe, values, time, time-reverse or time-reverse-audit}"
case "$adapter" in
    radeon) pci=1002:13c0 ;;
    nvidia) pci=10de:2d59 ;;
    *) exit 2 ;;
esac
pci="${FORMULA_PCI:-$pci}"
if [[ ! "$pci" =~ ^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$ ]]; then exit 2; fi
export WINEPREFIX="${WINEPREFIX:?set a prepared Wine/VKD3D-Proton prefix}"
export VK_DRIVER_FILES="${VK_DRIVER_FILES:?set the Vulkan ICD for this adapter}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG

wine="${FORMULA_WINE:-wine}"
prior="$build/prior.dxil"
input="$build/input-nearest"
if [[ "$mode" != probe ]]; then
    detected="$(python3 -B "$source_dir/rounding.py" "$captures/$adapter/probe/conversion.tsv")"
    input="$build/input-$detected"
fi
case "$mode" in
    probe)
        test_case=probe
        prior="$build/rounding.dxil"
        fixtures=(rounding-g1)
        ;;
    values)
        test_case=values
        fixtures=(rounding-g1 snapshot-g1 snapshot-g4 short-g1 short-g8 long-g1 long-g8)
        ;;
    time)
        test_case=time
        fixtures=(short-g1 long-g8 short-g8 long-g1)
        ;;
    time-reverse|time-reverse-audit)
        test_case=time
        fixtures=(long-g1 short-g8 long-g8 short-g1)
        ;;
    *) exit 2 ;;
esac

output="$captures/$adapter/$mode"
mkdir -p -- "$captures/$adapter"
mkdir -- "$output"
export VKD3D_SHADER_DUMP_PATH="$output" DXVK_LOG_PATH="$output"
windows() { printf 'Z:%s\n' "${1//\//\\}"; }
inputs=()
for name in "${fixtures[@]}"; do inputs+=("$(windows "$input/$name.bin")"); done

cd -- "$output"
TZ=America/Los_Angeles date -Ins > started
trap 'TZ=America/Los_Angeles date -Ins > stopped' EXIT
if ! timeout --kill-after=3s 85s "$wine" "$build/formula.exe" "${pci%%:*}" "${pci#*:}" \
    "$(windows "$prior")" "$(windows "$build/head.dxil")" \
    "$(windows "$output")" "$test_case" "${inputs[@]}" > run.log 2>&1; then
    tail -35 run.log
    exit 1
fi
grep -E 'Found device:|ADAPTER |FIXTURE ' run.log | tail -10
