#!/usr/bin/env bash
set -euo pipefail

here="${F32_TIMING_DIR:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)}"
wine="${F32_TIMING_WINE:?set F32_TIMING_WINE to the absolute Wine binary path}"
mode="${1:?expected emit or measure}"
adapter="${2:?expected radeon or nvidia}"
label="${3:?expected revision variant or run label}"
case "$label" in ''|*[!a-zA-Z0-9_-]*) exit 2;; esac
case "$adapter" in
    radeon) export F32_TIMING_WAVE=64 VKD3D_FILTER_DEVICE_NAME=RADV ;;
    nvidia) export F32_TIMING_WAVE=32 VKD3D_FILTER_DEVICE_NAME='RTX 5060' ;;
    *) exit 2;;
esac
export WINEPREFIX="${F32_TIMING_PREFIX:?set F32_TIMING_PREFIX to the Wine prefix with DXVK and VKD3D-Proton}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VK_DRIVER_FILES="${F32_TIMING_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export VKD3D_DEBUG=warn VKD3D_SHADER_CACHE=0 DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export MESA_SHADER_CACHE_DISABLE=true
unset DISPLAY WAYLAND_DISPLAY LARP_SHADER_OPT LARP_DXIL LARP_WARP LARP_D3D12_DEBUG
unset LARP_HOST_MAX_WAVE VKD3D_SHADER_DUMP_PATH RADV_DEBUG

cd "$here"
if [[ "$mode" == emit ]]; then
    case "$label" in baseline|exploratory|gated) ;; *) exit 2;; esac
    export F32_TIMING_OUTPUT="$label/$adapter"
    mkdir -p "$F32_TIMING_OUTPUT"
    timeout 30s "$wine" "$(cat "$label/exe.path")" emit_f32_timing --ignored --nocapture --test-threads=1 \
        >"$F32_TIMING_OUTPUT/emit.log" 2>&1
    rg 'test result:' "$F32_TIMING_OUTPUT/emit.log"
    exit
fi

[[ "$mode" == measure ]]
version="${F32_TIMING_CANDIDATE:-exploratory}"
case "$version" in exploratory|gated) ;; *) exit 2;; esac
export F32_TIMING_BASE="baseline/$adapter" F32_TIMING_PATCH="$version/$adapter" F32_TIMING_EXPECTED=oracle
export F32_TIMING_GROUPS="${4:-$(( 131072 / F32_TIMING_WAVE ))}" F32_TIMING_FIRST="${5:-0}"
export F32_TIMING_OUTPUT="results/$adapter/$label"
mkdir -p "$F32_TIMING_OUTPUT"
export DXVK_LOG_PATH="$here/$F32_TIMING_OUTPUT"
export VKD3D_SHADER_CACHE_PATH="Z:$here/$F32_TIMING_OUTPUT"
if [[ "${F32_TIMING_DIAGNOSTIC:-0}" == 1 ]]; then
    export VKD3D_SHADER_DUMP_PATH="$here/$F32_TIMING_OUTPUT/spirv"
    mkdir -p "$VKD3D_SHADER_DUMP_PATH"
    if [[ "$adapter" == radeon ]]; then
        export RADV_DEBUG=shaders
    fi
fi
timeout 45s "$wine" "$(cat baseline/exe.path)" time_f32_pairs --ignored --nocapture --test-threads=1 \
    >"$F32_TIMING_OUTPUT/console.log" 2>&1
rg 'DEVICE |RESULT |test result:' "$F32_TIMING_OUTPUT/console.log"
