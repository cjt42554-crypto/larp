#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

kit="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
scratch="$(realpath -e -- "${FP16_ARM_WORK:-$kit}")"
role="${1:?set full or boundary}"
adapter="${2:?set radeon or nvidia}"
mode="${3:?set emit or readback}"
case "$role" in full|boundary) ;; *) exit 2 ;; esac
case "$adapter" in radeon|nvidia) ;; *) exit 2 ;; esac

export WINEPREFIX="$(realpath -e -- "${FP16_ARM_PREFIX:?set the provisioned D3D12 Wine prefix}")"
unset FP16_ARM_EMIT_ONLY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
case "$mode" in
    emit)
        export FP16_ARM_EMIT_ONLY=1
        export VK_DRIVER_FILES="$scratch/no-physical-icd.json"
        ;;
    readback) export VK_DRIVER_FILES="$(realpath -e -- "${FP16_ARM_ICD:?set the selected Vulkan ICD}")" ;;
    *) exit 2 ;;
esac

windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true
if [[ -n "${FP16_ARM_DXIL:-}" ]]; then
    export LARP_DXIL="$(windows_path "$(realpath -e -- "$FP16_ARM_DXIL")")"
fi
unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_HOST_FLOAT LARP_SHADER_OPT LARP_HOST_MAX_WAVE
unset RADV_DEBUG VKD3D_CONFIG VKD3D_SHADER_OVERRIDE

out="$scratch/$mode/$role/$adapter"
mkdir -p -- "$out"
cd -- "$out"
export FP16_ARM_ADAPTER="$adapter" FP16_ARM_OUTPUT="$(windows_path "$out")" DXVK_LOG_PATH="$out"
test=emit::buffer_tests::gpu::fused_half_multiply_add_rounds_once
exe="$scratch/executables/oracle-$role.exe"
timeout --kill-after=5s 90s "${FP16_ARM_WINE:-wine}" "$exe" --exact "$test" --ignored --test-threads=1 --nocapture > result.log 2>&1 || {
    tail -n 32 result.log
    exit 1
}
rg -e '^adapter=' -e '^test result:' result.log
for dxil in ./*.dxil; do
    "${FP16_ARM_DXV:-dxv}" "$dxil" > "$dxil.validation.log" 2>&1
    "${FP16_ARM_DXC:-dxc}" -dumpbin "$dxil" > "$dxil.txt"
done
