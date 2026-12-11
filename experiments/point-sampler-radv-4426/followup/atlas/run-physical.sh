#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
exe=$(realpath -e -- "${1:?provide the Windows larp-shader test executable}")
output=$(realpath -m -- "${2:?provide the TSV output path}")
export ATLAS_PCI=${3:?provide the physical PCI ID such as 1002:13c0}
export WINEPREFIX=${WINEPREFIX:?select a DXVK and vkd3d-proton prefix}
export VK_DRIVER_FILES=${VK_DRIVER_FILES:?set the physical ICD manifest}
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true
export ATLAS_OUTPUT="Z:${output//\//\\}"
unset LARP_WARP LARP_HOST_FLOAT LARP_HOST_MAX_WAVE LARP_SHADER_OPT
mkdir -p -- "$(dirname -- "$output")"
cd -- "$(dirname -- "$output")"
"${ATLAS_WINE:-wine}" "$exe" --exact emit::buffer_tests::gpu::atlas_corners::track_corner_and_guard_coordinates \
    --ignored --nocapture --test-threads=1
