#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

exe="$(realpath -e -- "${1:?path to the larp-shader test executable}")"
controls="$(realpath -e -- "${2:?directory with c0.dxil, c1.dxil and c2.dxil}")"
output="$(realpath -m -- "${3:?output directory}")"
export POINT_PROBE_PCI="${4:?selected physical PCI ID VV:DD}"
mode="${5:-guest}"
test_case=emit::buffer_tests::gpu::point_probe::point_boundary_replay
case "$mode" in
    guest) unset POINT_PROBE_CONTROLS ;;
    controls) export POINT_PROBE_CONTROLS=1 ;;
    signed)
        unset POINT_PROBE_CONTROLS
        test_case=emit::buffer_tests::gpu::point_probe::signed::signed_address_modes_preserve_the_selected_cell
        ;;
    *) exit 2 ;;
esac
mkdir -p -- "$output"

windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }

export WINEPREFIX="${WINEPREFIX:?path to a Wine prefix with vkd3d-proton and DXVK}"
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true WINEDEBUG=-all
export VKD3D_SHADER_DUMP_PATH="$output"
export POINT_PROBE_DXC="$(windows_path "$controls/c0.dxil")"
export POINT_PROBE_DXC_SHIFT="$(windows_path "$controls/c1.dxil")"
export POINT_PROBE_DXC_CENTER="$(windows_path "$controls/c2.dxil")"
export POINT_PROBE_OUTPUT="$(windows_path "$output")"
unset LARP_WARP LARP_HOST_FLOAT LARP_HOST_MAX_WAVE LARP_SHADER_OPT

cd -- "$output"
"${POINT_REPLAY_WINE:-wine}" "$exe" --exact "$test_case" \
    --ignored --test-threads=1 --nocapture
