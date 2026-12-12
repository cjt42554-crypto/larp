#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
bundle=$(cd -- "$(dirname "$0")" && pwd)
out=$(realpath -e "${FDIV_BUILD_OUTPUT:-$bundle/out}")
wine="${FDIV_WINE:-wine}"
export WINEPREFIX
WINEPREFIX=$(realpath -e "${FDIV_PREFIX:?provide an isolated Wine prefix with D3D12 support}")
test -f "$WINEPREFIX/system.reg"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VK_ADD_DRIVER_FILES VKD3D_CONFIG RADV_DEBUG VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE RADV_PERFTEST VKD3D_SHADER_CACHE_PATH
testname=emit::buffer_tests::gpu::fdiv_gpu::fdiv_legacy_guard_readback_pass2
mkdir "$out/results"
for mode in update source-zero; do
    exe="$out/$mode/fdiv-readback-pass2.exe"
    logs="$out/$mode/logs"
    mkdir "$logs"
    cd "$logs"
    for run in 1 2 3; do
        for gpu in radeon nvidia; do
            case "$gpu" in
                radeon) export VK_DRIVER_FILES="${FDIV_RADV_ICD:-/usr/share/vulkan/icd.d/radeon_icd.json}" ;;
                nvidia) export VK_DRIVER_FILES="${FDIV_NVIDIA_ICD:-/usr/share/vulkan/icd.d/nvidia_icd.json}" ;;
            esac
            name="$gpu-fdiv-readback-pass2-$run.log"
            status=0
            timeout --kill-after=5 120 xvfb-run -a "$wine" "$exe" --test-threads=1 --ignored --exact "$testname" --nocapture > "$name" 2>&1 || status=$?
            printf '%s %s %s exit=%s\n' "$mode" "$gpu" "$run" "$status"
            [[ "$status" == 0 || "$status" == 101 ]]
            grep '^FDIV_.*SUMMARY' "$name"
        done
    done
    prefix=
    if [[ "$mode" == source-zero ]]; then prefix=alt-; fi
    for table in runs cases; do
        status=0
        python3 -B "$bundle/verify_gpu_logs.py" --table "$table" {radeon,nvidia}-fdiv-readback-pass2-{1,2,3}.log \
            >"$out/results/$prefix$table.tsv" || status=$?
        [[ "$status" == 0 || "$status" == 1 ]]
    done
done
python3 -B "$bundle/check_results.py" "$out/results"
