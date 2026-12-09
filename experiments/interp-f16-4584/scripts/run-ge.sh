#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "$0")/.." && pwd)"
scratch="$(realpath "${INTERP_WORK_DIR:-$root}")"
wine="$(realpath "${1:?usage: run-ge.sh GE_WINE VARIANT AMD_OR_NVIDIA}")"
role="${2:?base, split or overlap}"
gpu="${3:?radeon or nvidia}"
case "$role" in base|split|overlap) ;; *) exit 1 ;; esac
case "$gpu" in
    radeon) adapter=1002:13c0 ;;
    nvidia) adapter=10de:2d59 ;;
    *) exit 1 ;;
esac
out="$scratch/results/$gpu/$role"
mkdir -p "$out/dump"
export WINEPREFIX="$scratch/prefix-ge"
export VK_DRIVER_FILES="/usr/share/vulkan/icd.d/${gpu}_icd.json"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 VKD3D_SHADER_DUMP_PATH="$out/dump"
export MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
cd -- "$out"
timeout 90s "$wine" "$scratch/interp-raster.exe" "Z:$scratch/modules/$role" "Z:$scratch/modules/control" \
    "Z:$root/fixture/cases.tsv" "$adapter" > readback.tsv 2> run.log || {
    tail -25 run.log
    exit 1
}
grep -E 'vkd3d-proton - build:|^ADAPTER ' run.log
test "$(wc -l < readback.tsv)" -eq 3457
