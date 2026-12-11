#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

compiler="$(realpath -e -- "${1:?set the path to pso_compile.exe}")"
baseline="$(realpath -e -- "${2:?set the path to the original l0-guest_listed.dxil}")"
corrected="$(realpath -e -- "${3:?set the path to the corrected l0-guest_listed.dxil}")"
output="$(realpath -m -- "${4:?set a new output directory}")"
wine="${POINT_REPLAY_WINE:-wine}"

export WINEPREFIX="${WINEPREFIX:?use a separate prepared Wine prefix}"
export VK_DRIVER_FILES="${VK_DRIVER_FILES:?select the Radeon Vulkan ICD}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true
export RADV_DEBUG=shaderstats,cs,nir,asm,nocache
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VKD3D_CONFIG RADV_PERFTEST

for role in baseline corrected; do
    case "$role" in
        baseline) shader="$baseline" ;;
        corrected) shader="$corrected" ;;
    esac
    destination="$output/$role"
    mkdir -p -- "$destination"
    (
        cd -- "$destination"
        export DXVK_LOG_PATH="$destination" VKD3D_SHADER_DUMP_PATH="$destination"
        timeout 45s "$wine" "$compiler" "Z:$shader" 1002 13c0 > compile.log 2>&1
        grep -E 'ADAPTER |PSO_READY ' compile.log
    )
done
