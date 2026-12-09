#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?expected emit or measure}"
adapter="${2:?expected radeon or nvidia}"
case "$adapter" in
    radeon) export MED3_TIMING_WAVE=64 ;;
    nvidia) export MED3_TIMING_WAVE=32 ;;
    *) exit 2 ;;
esac
wine="$(realpath "$(command -v "${MED3_WINE:-wine}")")"
prefix="${MED3_WINEPREFIX:-${WINEPREFIX:?Set MED3_WINEPREFIX or WINEPREFIX}}"
export WINEPREFIX="$(cd "$prefix" && pwd)"
export MED3_TIMING_GUEST="$here/guest"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0 VKD3D_CONFIG=
unset DISPLAY WAYLAND_DISPLAY LARP_SHADER_OPT LARP_DXIL LARP_WARP LARP_D3D12_DEBUG LARP_HOST_FLOAT
unset LARP_HOST_MAX_WAVE VKD3D_SHADER_DUMP_PATH RADV_DEBUG VK_DRIVER_FILES VK_ICD_FILENAMES VK_ADD_DRIVER_FILES
if [[ -n "${MED3_ICD:-}" ]]; then
    export VK_DRIVER_FILES="$(realpath "$MED3_ICD")"
fi

if [[ "$mode" == emit ]]; then
    variant="${3:?expected base, frozen or committed}"
    case "$variant" in base|frozen|committed) ;; *) exit 2 ;; esac
    export MED3_TIMING_OUTPUT="$here/$variant/$adapter"
    mkdir "$MED3_TIMING_OUTPUT"
    cd "$MED3_TIMING_OUTPUT"
    timeout --kill-after=5s 30s "$wine" "$(cat "$here/$variant/exe.path")" \
        emit::buffer_tests::gpu::med3_timing::emit_med3_timing --exact --ignored --nocapture > emit.log 2>&1
    grep 'test result: ok. 1 passed' emit.log
    exit
fi

[[ "$mode" == measure ]]
label="${3:?expected a new run label}"
case "$label" in ''|*[!a-zA-Z0-9_-]*) exit 2 ;; esac
variant="${MED3_TIMING_CANDIDATE:-committed}"
case "$variant" in frozen|committed) ;; *) exit 2 ;; esac
export MED3_TIMING_BASE="$here/base/$adapter" MED3_TIMING_PATCH="$here/$variant/$adapter"
export MED3_TIMING_FIRST="${4:-0}" MED3_TIMING_OUTPUT="$here/repro-results/$adapter/$label"
mkdir -p "$here/repro-results/$adapter"
mkdir "$MED3_TIMING_OUTPUT"
export DXVK_LOG_PATH="$MED3_TIMING_OUTPUT"
export VKD3D_SHADER_DUMP_PATH="$MED3_TIMING_OUTPUT/dump"
mkdir "$VKD3D_SHADER_DUMP_PATH"
if [[ "$adapter" == radeon && "${MED3_RADV_ISA:-0}" == 1 ]]; then
    export RADV_DEBUG=shaders
fi
cd "$MED3_TIMING_OUTPUT"
timeout --kill-after=5s 45s "$wine" "$(cat "$here/base/exe.path")" \
    emit::buffer_tests::gpu::med3_timing::time_med3_pairs --exact --ignored --nocapture > console.log 2>&1
grep -E 'DEVICE |RESULT |test result:' console.log
