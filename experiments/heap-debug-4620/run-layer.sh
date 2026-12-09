#!/usr/bin/env bash
set -euo pipefail

fixture="$(realpath -- "${HEAP_FIXTURE_DIR:?directory containing baseline.path and fixed.path}")"
wine="${HEAP_TEST_WINE:?Wine or Proton executable}"
prefix="$(realpath -- "${HEAP_TEST_PREFIX:?preconfigured D3D12/DXGI Wine prefix}")"
results="$(realpath -m -- "${HEAP_RESULTS_DIR:?scratch output directory}")"
adapter="${1:?radeon or nvidia}"
variant="${2:?baseline or fixed}"
mode="${3:-layer}"
shift "$(( $# < 3 ? $# : 3 ))"
if [[ $# -eq 0 ]]; then
    set -- injected_transient_oom_then_retry existing_fit_survives_transient_oom
fi
case "$variant" in baseline|fixed) ;; *) exit 2 ;; esac
case "$adapter" in
    radeon) export HEAP_FAULT_VENDOR=1002 ;;
    nvidia) export HEAP_FAULT_VENDOR=10de ;;
    *) exit 2 ;;
esac

unset DISPLAY WAYLAND_DISPLAY VKD3D_FILTER_DEVICE_NAME VK_LAYER_SETTINGS_PATH VK_ADD_LAYER_PATH
unset VK_INSTANCE_LAYERS VK_LOADER_LAYERS_ENABLE VK_LOADER_LAYERS_DISABLE VK_LAYER_PATH HEAP_D3D12_DEBUG
export WINEPREFIX="$prefix"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VK_DRIVER_FILES="${HEAP_TEST_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export VKD3D_DEBUG=info VKD3D_CONFIG=vk_debug VK_LOADER_DEBUG=layer,warn
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' HEAP_FAULT_EXPECT="$variant"
case "$mode" in
    layer)
        layer_root="$(realpath -- "${HEAP_LAYER_ROOT:?extracted Ubuntu validation layers package}")"
        export VK_LAYER_PATH="$layer_root/usr/share/vulkan/explicit_layer.d"
        export LD_LIBRARY_PATH="$layer_root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
        export VK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validation
        ;;
    no-layer-control) : ;;
    *) exit 2 ;;
esac

out="$results/$adapter/$variant/$mode"
mkdir -p "$out"
export DXVK_LOG_PATH="$out"
export VKD3D_SHADER_CACHE_PATH="Z:$out"
cd "$out"
for scenario; do
    case "$scenario" in
        injected_transient_oom_then_retry|existing_fit_survives_transient_oom|healthy_placed_buffer_control) ;;
        *) exit 2 ;;
    esac
    log="$out/$scenario.log"
    timeout 30s "$wine" "$(cat "$fixture/$variant.path")" \
        "heaps::heap_recovery_fixture::$scenario" \
        --ignored --exact --nocapture --test-threads=1 >"$log" 2>&1
    rg 'DEVICE |^HEAP |^CALL |^PLACED_|^TEARDOWN |test result:|Validation layers (seem|do not seem)' "$log"
    rg -q 'test result: ok\. 1 passed; 0 failed' "$log"
    if [[ "$mode" == layer ]]; then
        rg -q 'Validation layers seem to be loaded correctly' "$log"
        rg -q 'Insert instance layer "VK_LAYER_KHRONOS_validation"' "$log"
        rg -q 'Inserted device layer "VK_LAYER_KHRONOS_validation"' "$log"
    else
        rg -q 'Validation layers do not seem to be loaded correctly' "$log"
        if rg -q '(Insert instance|Inserted device) layer "VK_LAYER_KHRONOS_validation"' "$log"; then
            exit 1
        fi
    fi
done
