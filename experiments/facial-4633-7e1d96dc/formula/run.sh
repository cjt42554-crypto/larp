#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

adapter="${1:?set nvidia or radeon}"
stage="${2:?set probe, values, guard, hazard, forward, or reverse}"
label="${3:-$stage}"
[[ "$label" =~ ^[a-z0-9-]+$ ]]
case "$adapter" in
    nvidia) vendor=10de; pci=2d59; rounding=nearest ;;
    radeon) vendor=1002; pci=13c0; rounding=toward-zero ;;
    *) exit 2 ;;
esac

head="$root/shaders/head.dxil"
a="$root/shaders/control.dxil"
mode=values
case "$stage" in
    probe) mode=probe; a="$root/shaders/rounding.dxil"; cases=(rounding-g1) ;;
    values) cases=(short-g1 short-g8 long-g1 long-g8) ;;
    guard) a="$head"; cases=(snapshot-g1 snapshot-g4) ;;
    hazard) cases=(snapshot-g1 snapshot-g4) ;;
    forward) mode=time; cases=(short-g1 long-g8 short-g8 long-g1) ;;
    reverse) mode=time; cases=(long-g1 short-g8 long-g8 short-g1) ;;
    *) exit 2 ;;
esac

wine="${FORMULA_WINE:-wine}"
runner="$(realpath -e -- "${FORMULA_RUNNER:-$root/formula.exe}")"
export WINEPREFIX="$(realpath -e -- "${FORMULA_PREFIX:?set an isolated Wine prefix with DXVK and VKD3D-Proton}")"
export VK_DRIVER_FILES="${FORMULA_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH

mkdir -p -- "$root/capture/$adapter"
out="$root/capture/$adapter/$label"
mkdir -- "$out"
export DXVK_LOG_PATH="$out"
if [[ "$stage" == values ]]; then
    mkdir -- "$out/shader-dumps"
    export VKD3D_SHADER_DUMP_PATH="$out/shader-dumps"
fi
printf '%s\n' "$stage" > "$out/stage"
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }
inputs=()
for fixture in "${cases[@]}"; do
    inputs+=("$(windows_path "$root/input-$rounding/$fixture.bin")")
done
cd -- "$out"
TZ=America/Los_Angeles date -Ins > started
trap 'status=$?; TZ=America/Los_Angeles date -Ins > stopped; printf "%s\n" "$status" > status' EXIT
if timeout --kill-after=4s 100s "$wine" "$runner" "$vendor" "$pci" \
    "$(windows_path "$a")" "$(windows_path "$head")" "$(windows_path "$out")" \
    "$mode" "${inputs[@]}" > run.log 2>&1; then
    rg 'Found device:|ADAPTER |FIXTURE ' run.log
else
    status=$?
    tail -35 run.log >&2
    exit "$status"
fi
