#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?usage: run.sh emit|radeon|nvidia base|pr}"
side="${2:?specify base or pr}"
[[ "$side" == base || "$side" == pr ]]
wine="${CUBE_MIP_WINE:?set CUBE_MIP_WINE to the GE-Proton wine binary}"
export WINEPREFIX="${CUBE_MIP_WINEPREFIX:?set CUBE_MIP_WINEPREFIX to a prepared Wine prefix}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0
unset DISPLAY WAYLAND_DISPLAY LARP_HOST_FLOAT LARP_HOST_WAVE_MAX LARP_HOST_MAX_WAVE LARP_SHADER_OPT LARP_DXIL
unset VKD3D_CONFIG VK_ICD_FILENAMES VK_ADD_DRIVER_FILES CUBE_MIP_EMIT_ONLY

case "$mode" in
    emit)
        export CUBE_MIP_EMIT_ONLY=1 CUBE_MIP_REPORT="offline/$side"
        ;;
    radeon|nvidia)
        export VK_DRIVER_FILES="/usr/share/vulkan/icd.d/${mode}_icd.json"
        if [[ "$mode" == radeon ]]; then
            export CUBE_MIP_PCI=1002:13c0
        else
            export CUBE_MIP_PCI=10de:2d59
        fi
        export CUBE_MIP_REPORT="physical/$mode/$side" CUBE_MIP_CONTROL=control.dxil
        ;;
    *) exit 2 ;;
esac

cd "$here"
mkdir -p "$CUBE_MIP_REPORT"
export DXVK_LOG_PATH="Z:$here/$CUBE_MIP_REPORT"
exe=( "$here/target-$side/x86_64-pc-windows-gnu/debug/deps/"larp_shader-*.exe )
[[ "${#exe[@]}" == 1 && -f "${exe[0]}" ]]
timeout --kill-after=5s 70s "$wine" "${exe[0]}" \
    emit::buffer_tests::gpu::cube_mip_followup::valid_cube_sample_lod_on_wine \
    --ignored --exact --nocapture --test-threads=1 2>&1 | tee "$CUBE_MIP_REPORT/console.log"
