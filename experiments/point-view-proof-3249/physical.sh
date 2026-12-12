#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle="$(cd "$(dirname "$0")" && pwd)"
out="$(cd "${POINT_WORK:-$bundle/out}" && pwd)"
gpu="${1:?supply radeon or nvidia}"
case "$gpu" in radeon|nvidia) ;; *) exit 2;; esac
export WINEPREFIX
WINEPREFIX="$(realpath -e "${POINT_PREFIX:?supply an isolated Wine prefix with DXVK and vkd3d-proton}")"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
export VK_DRIVER_FILES
VK_DRIVER_FILES="$(realpath -e "${POINT_ICD:-/usr/share/vulkan/icd.d/${gpu}_icd.json}")"
export POINT_VIEW_GPU="$gpu" TMPDIR="$out/tmp" XDG_CACHE_HOME="$out/cache"
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME"
(cd "$out";sha256sum --check build.sha256)
for arm in fallback original;do
    folder="$out/capture/$arm/$gpu"
    mkdir -p "$folder/dump"
    test ! -e "$folder/run.log"
    export VKD3D_SHADER_DUMP_PATH="$folder/dump" DXVK_LOG_PATH="$folder"
    export POINT_VIEW_DIR="Z:${folder//\//\\}"
    cd "$folder"
    timeout --kill-after=5 190 xvfb-run -a "${POINT_WINE:-wine}" "$out/$arm.exe" --test-threads=1 \
        --ignored --exact emit::buffer_tests::gpu::point_views::physical_point_view_levels --nocapture >run.log 2>&1
    grep -E 'Found device:|adapter=|POINT_LEVELS|test result:' run.log
    expected=11941
    if [[ "$arm" == first ]];then expected=23881;fi
    [[ $(wc -l <values.tsv) == "$expected" ]]
    for dx in *.dxil;do
        "${DXV:-dxv}" "$dx" >"$dx.validate" 2>&1
        "${DXC:-dxc}" -dumpbin "$dx" >"$dx.ir"
    done
done
