#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?Expected baseline or marked}"
adapter="${2:?Expected radeon or nvidia}"
wave="${3:?Expected 32 or 64}"
case "$variant" in baseline|marked) ;; *) exit 2 ;; esac
case "$adapter-$wave" in
    radeon-32|radeon-64) export F16_GUEST_VENDOR=1002 ;;
    nvidia-32) export F16_GUEST_VENDOR=10de ;;
    *) exit 2 ;;
esac
wine="$(realpath "$(command -v "${F16_TEST_WINE:-wine}")")"
prefix="${F16_TEST_PREFIX:-${WINEPREFIX:?Set F16_TEST_PREFIX or WINEPREFIX}}"
export WINEPREFIX="$(cd "$prefix" && pwd)"
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export WINEDEBUG=-all VKD3D_DEBUG=info
export VK_DRIVER_FILES="$(realpath "${F16_TEST_ICD:?Vulkan ICD manifest}")"
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export MESA_SHADER_CACHE_DISABLE=true
unset DISPLAY WAYLAND_DISPLAY VKD3D_CONFIG VKD3D_DISABLE_EXTENSIONS VKD3D_FILTER_DEVICE_NAME
shape="lanes"
if [[ -n "${F16_GUEST_UNIFORM:-}" ]]; then
    shape="uniform"
fi
out="$here/results/$variant-$adapter-wave$wave"
if [[ "$shape" == uniform ]]; then
    out+="-$shape"
fi
cases="${F16_GUEST_CASES:-$here/inputs.txt}"
if [[ ! -f "$cases" && -z "${F16_GUEST_CASES:-}" ]]; then
    cases="$here/../inputs.txt"
fi
export WAVE64_CASES="$(realpath "$cases")" WAVE64_OUTPUT="$out"
export F16_GUEST_WAVE="$wave"
export DXVK_LOG_PATH="$out"
export VKD3D_SHADER_DUMP_PATH="$out/dump"
export VKD3D_SHADER_CACHE_PATH="Z:$out"
mkdir -p "$VKD3D_SHADER_DUMP_PATH"
cd "$out"
if ! timeout 45s "$wine" "$(cat "$here/$variant.path")" physical_guest_half_fma \
    --ignored --nocapture --test-threads=1 >"$out/run.log" 2>&1; then
    tail -n 35 "$out/run.log" >&2
    exit 1
fi
grep -E 'device=|dxgi_wave_|lane-control |arithmetic=|test result:' "$out/run.log"
