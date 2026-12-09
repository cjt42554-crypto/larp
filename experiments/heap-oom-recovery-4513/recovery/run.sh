#!/usr/bin/env bash
set -euo pipefail

here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
variant="${1:?Expected baseline or fixed}"
adapter="${2:?Expected radeon or nvidia}"
case "$variant" in baseline|fixed) ;; *) exit 2 ;; esac
case "$adapter" in
    radeon) export HEAP_FAULT_VENDOR=1002 ;;
    nvidia) export HEAP_FAULT_VENDOR=10de ;;
    *) exit 2 ;;
esac
export HEAP_FAULT_EXPECT="$variant"
wine="$(realpath "$(command -v "${HEAP_TEST_WINE:-wine}")")"
prefix="${HEAP_TEST_PREFIX:-${WINEPREFIX:?Set HEAP_TEST_PREFIX or WINEPREFIX}}"
export WINEPREFIX="$(cd "$prefix" && pwd)"
export WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export WINEDEBUG=-all VKD3D_DEBUG=info
if [[ -n "${HEAP_TEST_ICD:-}" ]]; then
    export VK_DRIVER_FILES="$(realpath "$HEAP_TEST_ICD")"
fi
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
unset DISPLAY WAYLAND_DISPLAY VKD3D_CONFIG VKD3D_FILTER_DEVICE_NAME
out="$here/results/$variant-$adapter"
mkdir -p "$out"
export DXVK_LOG_PATH="$out"
export VKD3D_SHADER_CACHE_PATH="Z:$out"
cd "$out"
for scenario in injected_transient_oom_then_retry existing_fit_survives_transient_oom; do
    path="$out/$scenario.log"
    if ! timeout 25s "$wine" "$(cat "$here/$variant.path")" \
        "heaps::heap_recovery_fixture::$scenario" \
        --ignored --exact --nocapture --test-threads=1 >"$path" 2>&1; then
        tail -n 40 "$path" >&2
        exit 1
    fi
    grep -E 'DEVICE |^HEAP |^CALL |^TEARDOWN |test result:' "$path"
    grep -q 'test result: ok. 1 passed' "$path"
done
