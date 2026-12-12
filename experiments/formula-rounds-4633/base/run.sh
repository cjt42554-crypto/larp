#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
adapter="${1:?supply nvidia or radeon}"
stage="${2:?supply probe, values, diagnostic, forward or reverse}"
heap="${3:-1000000}"
label="${4:-$stage}"
[[ "$label" =~ ^[a-z0-9-]+$ ]]
case "$adapter" in
    nvidia) vendor=10de; pci=2d59 ;;
    radeon) vendor=1002; pci=13c0 ;;
    *) exit 2 ;;
esac
[[ "$heap" == 1000000 || "$heap" == 2097152 ]]

a="$root/shaders/$heap/mainline.dxil"
b="$root/shaders/$heap/pr.dxil"
mode=values
case "$stage" in
    probe) mode=probe; a="$root/shaders/rounding.dxil"; cases=(rounding-g1) ;;
    values) cases=(short-g1 short-g8 long-g1 long-g8 partial-g1 edge-g1 split-g1 zero-width-g1 zero-round-g1) ;;
    diagnostic) mode=diagnostic; cases=(slot-snapshot-g1 slot-chain-g1) ;;
    forward) mode=time; cases=(short-g1 long-g8 short-g8 long-g1) ;;
    reverse) mode=time; cases=(long-g1 short-g8 long-g8 short-g1) ;;
    *) exit 2 ;;
esac

capture="${FORMULA_CAPTURE:-$root/capture}"
mkdir -p -- "$capture/$adapter/$heap"
capture="$(realpath -e -- "$capture")"
probe="${FORMULA_PROBE:-$capture/$adapter/$heap/probe}"
rounding=nearest
if [[ "$stage" != probe ]]; then
    rounding="$(python3 -B "$root/rounding.py" "$probe/conversion.tsv")"
fi

wine="${FORMULA_WINE:-wine}"
runner="$(realpath -e -- "${FORMULA_RUNNER:-$root/formula.exe}")"
export WINEPREFIX="$(realpath -e -- "${FORMULA_PREFIX:?supply an isolated Wine prefix with DXVK and VKD3D-Proton}")"
export VK_DRIVER_FILES="${FORMULA_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG
unset VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH

out="$capture/$adapter/$heap/$label"
mkdir -- "$out"
export DXVK_LOG_PATH="$out"
if [[ "$stage" == values ]]; then
    mkdir -- "$out/shader-dumps"
    export VKD3D_SHADER_DUMP_PATH="$out/shader-dumps"
fi
printf '%s\n' "$stage" > "$out/stage"
printf '%s\n' "$rounding" > "$out/input-rounding"
printf '%s\n' "$heap" > "$out/heap-size"
(cd -- "$root" && sha256sum "${a#"$root/"}" "${b#"$root/"}" "$runner") > "$out/shader-inputs.sha256"
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }
inputs=()
for fixture in "${cases[@]}"; do
    inputs+=("$(windows_path "$root/input-$rounding/$fixture.bin")")
done
cd -- "$out"
date -u -Ins > started
trap 'status=$?; date -u -Ins > stopped; printf "%s\n" "$status" > status' EXIT
status=0
timeout --kill-after=4s 115s "$wine" "$runner" "$vendor" "$pci" "$heap" \
    "$(windows_path "$a")" "$(windows_path "$b")" "$(windows_path "$out")" \
    "$mode" "${inputs[@]}" > run.log 2>&1 || status=$?
if [[ "$status" != 0 && "$status" != 2 ]]; then
    tail -35 run.log >&2
    exit "$status"
fi
rg 'Found device:|ADAPTER |FIXTURE |COMPLETE ' run.log
if [[ "$stage" == probe ]]; then
    rg -q '^COMPLETE calibration\r?$' run.log
else
    rg -q "^COMPLETE $mode fixtures=${#cases[@]} checked=(yes|mismatch)\r?$" run.log
fi
exit "$status"
