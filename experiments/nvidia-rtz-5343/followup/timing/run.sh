#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

scratch="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?set emit, check or time}"
gpu="${2:?set nvidia or radeon}"
case "$gpu" in nvidia|radeon) ;; *) exit 2 ;; esac
wine="${RTZ_WINE:-wine}"
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }

export WINEPREFIX="$(realpath -e "${RTZ_WINEPREFIX:?set the provisioned Wine prefix}")"
export VK_DRIVER_FILES="$(realpath -e "${RTZ_VULKAN_ICD:?set the Vulkan ICD JSON for the selected adapter}")"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
if [[ -n "${RTZ_WINDOWS_DXIL:-}" ]]; then
    export LARP_DXIL="$(windows_path "$(realpath -e "$RTZ_WINDOWS_DXIL")")"
fi
export RTZ_BENCH_GPU="$gpu" RTZ_BENCH_GUEST="$(windows_path "$scratch/guest")"
unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_D3D12_DEBUG LARP_F16_RTZ_NATIVE LARP_FP16_FULL LARP_SHADER_OPT
unset LARP_HOST_FLOAT LARP_HOST_MAX_WAVE VK_ICD_FILENAMES VK_ADD_DRIVER_FILES RADV_DEBUG VKD3D_CONFIG VKD3D_SHADER_OVERRIDE VKD3D_SHADER_DUMP_PATH RTZ_BENCH_MEASURE

invoke() {
    local role="$1" test="$2" output="$3" log="$4"
    mkdir -p "$output"
    export RTZ_BENCH_OUTPUT="$(windows_path "$output")" DXVK_LOG_PATH="$output"
    local exe
    exe="$(cat "$scratch/exe-$role.path")"
    if ! timeout --kill-after=5s 120s "$wine" "$exe" --test-threads=1 --exact "emit::buffer_tests::gpu::rtz_timing::$test" --ignored --nocapture > "$output/$log" 2>&1; then
        tail -n 35 "$output/$log"
        return 1
    fi
    rg '^DEVICE |EMIT role=|^READBACK |^test result:' "$output/$log"
}

emit="$scratch/emit/$gpu"
case "$mode" in
    emit)
        roles=(integer)
        if [[ "$gpu" == nvidia ]]; then roles+=(corrected); fi
        if [[ -s "$scratch/exe-scaled.path" ]]; then roles+=(scaled); fi
        for role in "${roles[@]}"; do (
            export RTZ_BENCH_ROLE="$role"
            if [[ "$role" == corrected ]]; then export LARP_F16_RTZ_NATIVE=1; fi
            invoke "$role" emit_rtz_timing "$emit/$role" emit.log
            stem="$emit/$role/packed"
            "${RTZ_DXV:-dxv}" "$stem.dxil" > "$stem.dxv.log" 2>&1
            "${RTZ_DXC:-dxc}" -dumpbin "$stem.dxil" > "$stem.dxil.txt"
            cmp "$emit/integer/packed.bindings" "$stem.bindings"
        ); done
        ;;
    check|time)
        candidate="${3:?set corrected or scaled}"
        case "$candidate" in corrected|scaled) ;; *) exit 2 ;; esac
        export RTZ_BENCH_EMIT="$(windows_path "$emit")" RTZ_BENCH_ROLE="$candidate"
        out="$scratch/capture/$gpu/$candidate"
        if [[ "$mode" == time ]]; then
            export RTZ_BENCH_MEASURE=1
        else
            mkdir -p "$out/shader-dumps"
            export VKD3D_SHADER_DUMP_PATH="$out/shader-dumps"
        fi
        invoke integer replay_rtz_timing "$out" "$mode.log"
        ;;
    *) exit 2 ;;
esac
