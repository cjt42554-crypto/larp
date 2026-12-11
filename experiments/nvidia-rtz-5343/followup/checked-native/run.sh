#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

scratch="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
driver="${1:?set nvidia or radeon}"
role="${2:?set head or corrected}"
phase="${3:?set emit or readback}"
case "$role" in head|corrected) ;; *) exit 2 ;; esac
case "$driver" in
    nvidia) export RTZ_PROBE_PCI=10de:2d59 ;;
    radeon) export RTZ_PROBE_PCI=1002:13c0 ;;
    *) exit 2 ;;
esac
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }
wine="${RTZ_WINE:-wine}"
export WINEPREFIX="$(realpath -e "${RTZ_PREFIX:?set the provisioned Wine prefix}")"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
if [[ -n "${RTZ_WINDOWS_DXIL:-}" ]]; then
    export LARP_DXIL="$(windows_path "$(realpath -e "$RTZ_WINDOWS_DXIL")")"
fi
export RTZ_PROBE_GUEST="$(windows_path "$scratch/guest")"
unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_D3D12_DEBUG LARP_F16_RTZ_NATIVE LARP_FP16_FULL LARP_SHADER_OPT
unset LARP_HOST_FLOAT LARP_HOST_MAX_WAVE VK_ICD_FILENAMES VK_ADD_DRIVER_FILES RADV_DEBUG VKD3D_CONFIG VKD3D_SHADER_OVERRIDE
exe="$(cat "$scratch/exe-$role.path")"
case "$phase" in
    emit)
        test_case=rtz_production_emit
        export VK_DRIVER_FILES="$scratch/no-physical-icd.json"
        ;;
    readback)
        test_case=rtz_production_readback
        export VK_DRIVER_FILES="$(realpath -e "${RTZ_VULKAN_ICD:?set the Vulkan ICD JSON for this adapter}")"
        ;;
    *) exit 2 ;;
esac
unset RTZ_PROBE_STRICT
if [[ "$role" == corrected ]]; then export RTZ_PROBE_STRICT=1; fi

for mode in unset on; do (
    if [[ "$mode" == on ]]; then export LARP_F16_RTZ_NATIVE=1; fi
    out="$scratch/$phase/$role/$driver/$mode"
    mkdir -p "$out/shader-dumps"
    cd "$out"
    export RTZ_PROBE_OUTPUT="$(windows_path "$out")" DXVK_LOG_PATH="$out" VKD3D_SHADER_DUMP_PATH="$out/shader-dumps"
    if ! timeout --kill-after=5s 60s "$wine" "$exe" --test-threads=1 --exact "emit::buffer_tests::gpu::rtz_native_5343::$test_case" --ignored --nocapture > readback.log 2>&1; then
        tail -n 30 readback.log
        exit 1
    fi
    rg 'Found device:|^adapter=|inputs=|^test result:' readback.log
    for stage in packed mode-rtz mode-rne; do
        "${RTZ_DXV:-dxv}" "$stage.dxil" > "$stage.dxv.log" 2>&1
        "${RTZ_DXC:-dxc}" -dumpbin "$stage.dxil" > "$stage.dxil.txt"
    done
); done
