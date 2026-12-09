#!/usr/bin/env bash
set -euo pipefail

mode="${1:?usage: run-smoke.sh host|timing WINE_BIN PREFIX ICD EXE NEW_OUTPUT PCI EXPECTED [ITERATIONS] [DEADLINE]}"
wine="$(realpath "${2:?absolute Wine binary}")"
prefix="$(realpath "${3:?the Wine prefix for the test}")"
icd="$(realpath "${4:?the Vulkan ICD file for the chosen GPU}")"
exe="$(realpath "${5:?Windows test executable with any dependent runtime DLLs beside it}")"
output="$(realpath -m "${6:?new output directory}")"
pci="${7:?expected PCI vendor:device}"
expected="${8:?expected precision flag 1 or 0}"
iterations="${9:-1}"
deadline="${10:-0}"

case "$mode" in
    host) filter=host::fma_production_smoke::verify_precise_fma_policy_through_host ;;
    timing) filter=host::fma_calibration::measurements::time_fma_calibration ;;
    *) exit 2 ;;
esac

mkdir "$output"
mkdir "$output/dump"
cd "$output"
extra=()
if [[ "$mode" == timing && "$deadline" == 1 ]]; then
    extra+=(FMA_CALIBRATION_DEADLINE=1)
fi
env -u DISPLAY -u WAYLAND_DISPLAY -u VK_ICD_FILENAMES -u VK_ADD_DRIVER_FILES \
    -u VKD3D_SHADER_OVERRIDE -u DXVK_CONFIG_FILE -u FMA_CALIBRATION_DEADLINE \
    WINEPREFIX="$prefix" WINEDEBUG=-all,+loaddll \
    WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d' \
    VK_DRIVER_FILES="$icd" VKD3D_CONFIG= VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 \
    VKD3D_SHADER_DUMP_PATH="$output/dump" MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0 \
    DXVK_LOG_LEVEL=info DXVK_CONFIG='dxgi.hideNvidiaGpu = False' \
    LARP_FMA_VERIFY_PCI="$pci" LARP_FMA_VERIFY_PRECISE="$expected" \
    FMA_CALIBRATION_VENDOR="${pci%:*}" FMA_CALIBRATION_ENABLED="$expected" FMA_CALIBRATION_ITERATIONS="$iterations" \
    "${extra[@]}" timeout --kill-after=5s 25s "$wine" "$exe" "$filter" --exact --ignored --nocapture \
    > console.log 2>&1
rg 'PRODUCTION_FMA_HOST|CALIBRATION_DEVICE|STARTUP_CALIBRATION_US|FELL_BACK_US|vkd3d-proton - build:|test result:' console.log
