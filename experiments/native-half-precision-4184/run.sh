#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
label="${1:?Expected radeon, nvidia or nvidia-explicit-denorm}"
case "$label" in
    radeon) export F16_TEST_VENDOR=1002 F16_TEST_WAVES=32,64 ;;
    nvidia|nvidia-explicit-denorm) export F16_TEST_VENDOR=10de F16_TEST_WAVES=32 ;;
    *) exit 2 ;;
esac
wine="$(realpath "$(command -v "${F16_TEST_WINE:-wine}")")"
prefix="${F16_TEST_PREFIX:-${WINEPREFIX:?Set F16_TEST_PREFIX or WINEPREFIX to a test prefix with vkd3d-proton and DXVK}}"
export WINEPREFIX="$(cd "$prefix" && pwd)"
test -d "$WINEPREFIX/drive_c/windows/system32"
out="${F16_TEST_RESULTS:-$here/repro-results}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
shaders="${F16_TEST_DXIL:-$here/repro-dxil}"
export F16_TEST_DXIL="$(cd "$shaders" && pwd)"
runner="${F16_TEST_RUNNER:-$(cat "$here/runner.path")}"
runner="$(realpath "$runner")"
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export WINEDEBUG=-all VKD3D_DEBUG=info
if [[ -n "${F16_TEST_ICD:-}" ]]; then
    export VK_DRIVER_FILES="$(realpath "$F16_TEST_ICD")"
fi
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export DXVK_LOG_PATH="$out/driver-$label"
export VKD3D_SHADER_DUMP_PATH="$out/driver-$label"
export VKD3D_SHADER_CACHE_PATH="Z:$out/driver-$label"
export MESA_SHADER_CACHE_DISABLE=true
unset DISPLAY WAYLAND_DISPLAY VKD3D_CONFIG VKD3D_DISABLE_EXTENSIONS VKD3D_FILTER_DEVICE_NAME
# Process-local A/B of vkd3d-proton's NVIDIA float-control workaround.
if [[ "$label" == nvidia-explicit-denorm ]]; then
    export VKD3D_CONFIG=skip_driver_workarounds
fi
export F16_TEST_DIR="$here" F16_TEST_OUTPUT="$out/d3d12-$label.tsv"
mkdir -p "$DXVK_LOG_PATH"
cd "$DXVK_LOG_PATH"
if ! timeout 45s "$wine" "$runner" readback_dxc_native_half \
    --ignored --nocapture --test-threads=1 >"$out/d3d12-$label.log" 2>&1; then
    tail -n 40 "$out/d3d12-$label.log" >&2
    exit 1
fi
grep -E 'ADAPTER|READ wave|test result:' "$out/d3d12-$label.log"
