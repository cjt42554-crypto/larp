#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
scratch="$(realpath "${1:?usage: run.sh SCRATCH emit|matrix|measure radeon|nvidia [args]}")"
mode="${2:?specify emit, matrix, or measure}"
adapter="${3:?specify radeon or nvidia}"
wine="${MED3_WINE:?set to the GE-Proton Wine executable}"
export WINEPREFIX="${MED3_WINEPREFIX:?set to the prepared GE-Proton D3D12 prefix}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VK_DRIVER_FILES="/usr/share/vulkan/icd.d/${adapter}_icd.json"
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0 VKD3D_CONFIG=
unset DISPLAY WAYLAND_DISPLAY LARP_SHADER_OPT LARP_DXIL LARP_WARP LARP_D3D12_DEBUG LARP_HOST_FLOAT
unset LARP_HOST_MAX_WAVE VKD3D_SHADER_DUMP_PATH RADV_DEBUG VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
case "$adapter" in
    radeon) export MED3_TIMING_WAVE=64 MED3_PROBE_PCI=1002:13c0 ;;
    nvidia) export MED3_TIMING_WAVE=32 MED3_PROBE_PCI=10de:2d59 ;;
    *) exit 2 ;;
esac
export MED3_TIMING_GUEST="$scratch/guest"
cd "$scratch"

validate_dxil() {
    [[ -n "${MED3_DXV:-}" ]] || return 0
    local shader
    for shader in "$1"/*.dxil; do
        "$MED3_DXV" -o "$shader.verified" "$shader"
        cmp "$shader" "$shader.verified"
    done
}

case "$mode" in
    emit)
        for side in base optimized; do
            export MED3_TIMING_OUTPUT="$scratch/$side/emitted/$adapter"
            mkdir -p "$MED3_TIMING_OUTPUT"
            timeout --kill-after=5s 30s "$wine" "$(cat "$side/test-exe.path")" \
                emit::buffer_tests::gpu::med3_timing::emit_med3_timing --exact --ignored --nocapture \
                > "$MED3_TIMING_OUTPUT/emit.log" 2>&1
            validate_dxil "$MED3_TIMING_OUTPUT"
        done
        ;;
    matrix)
        export MED3_PROBE_DIR="$scratch" MED3_PROBE_WAVE="${4:-32}" MED3_PROBE_FLOAT="${5:-0}"
        export MED3_COMPILE_ONLY=1 LARP_HOST_FLOAT="$MED3_PROBE_FLOAT"
        export MED3_PROBE_OUTPUT="compile$MED3_PROBE_WAVE/$adapter-$MED3_PROBE_FLOAT"
        mkdir -p "$MED3_PROBE_OUTPUT"
        timeout --kill-after=5s 30s "$wine" "$(cat optimized/test-exe.path)" \
            emit::buffer_tests::gpu::med3_mode_probe::probe_med3_modes --exact --ignored --nocapture --test-threads=1 \
            > "$MED3_PROBE_OUTPUT/console.log" 2>&1
        validate_dxil "$MED3_PROBE_OUTPUT"
        ;;
    measure)
        export MED3_TIMING_BASE="$scratch/base/emitted/$adapter"
        export MED3_TIMING_PATCH="$scratch/optimized/emitted/$adapter"
        export MED3_TIMING_GROUPS="$((65536 / MED3_TIMING_WAVE))"
        export MED3_TIMING_FIRST="${4:-0}"
        export MED3_TIMING_OUTPUT="$scratch/results/$adapter-$MED3_TIMING_FIRST"
        mkdir -p "$MED3_TIMING_OUTPUT/dump"
        export DXVK_LOG_PATH="$MED3_TIMING_OUTPUT" VKD3D_SHADER_DUMP_PATH="$MED3_TIMING_OUTPUT/dump"
        exe="$(cat optimized/test-exe.path)"
        (
            cd "$MED3_TIMING_OUTPUT"
            timeout --kill-after=5s 45s "$wine" "$exe" \
                emit::buffer_tests::gpu::med3_timing::time_med3_pairs --exact --ignored --nocapture > console.log 2>&1
        )
        ;;
    *) exit 2 ;;
esac
