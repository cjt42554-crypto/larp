#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

compiler="$(realpath "${1:?usage: replay-radv.sh PSO_COMPILER ORIGINAL_RADEON_EMIT_DIR OUTPUT_DIR}")"
original="$(realpath "${2:?set the directory containing base/timing and candidate/timing}")"
mkdir -p -- "${3:?set a fresh output directory}"
output="$(realpath -- "$3")"
wine="${STATS_WINE:-wine}"
export WINEPREFIX="${STATS_PREFIX:?set a prepared D3D12 Wine prefix}"
export VK_DRIVER_FILES="${STATS_RADV_ICD:?set the RADV ICD JSON}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_DEBUG=info DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export RADV_DEBUG=shaderstats,cs,nir,asm,nocache MESA_SHADER_CACHE_DISABLE=true
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VKD3D_CONFIG RADV_PERFTEST

for shape in dependent independent; do
    for path in base candidate; do
        dxil="$original/$path/timing/$shape.dxil"
        cd "$output"
        dir="$shape-$path"
        mkdir -p -- "$dir/spirv"
        cd "$dir"
        export DXVK_LOG_PATH="$PWD" VKD3D_SHADER_DUMP_PATH="$PWD/spirv"
        export VKD3D_SHADER_CACHE_PATH="Z:$PWD"
        timeout 45s "$wine" "$compiler" "Z:$dxil" 1002 13c0 > compile.log 2>&1
        grep -E 'ADAPTER |PSO_READY ' compile.log
    done
done
