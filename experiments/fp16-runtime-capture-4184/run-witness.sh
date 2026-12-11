#!/usr/bin/env bash
set -euo pipefail
study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
adapter="${1:?expected nvidia or radeon}"
mode="${2:?expected late, sync, wrap, or cpu}"
case "$adapter" in
    nvidia) pci=10de:2d59 ;;
    radeon) pci=1002:13c0 ;;
    *) exit 2 ;;
esac
case "$mode" in
    late) label=normal_compute_late_submission_keeps_two_windows_isolated; ignored=(--ignored); binary=witness ;;
    sync) label=normal_compute_sync_histogram_scaling_and_fallback; ignored=(--ignored); binary=witness ;;
    wrap) label=normal_compute_rejects_wrapped_histogram; ignored=(--ignored); binary=witness; export FP16_HISTOGRAM_TEST_WRAP=1 ;;
    cpu) label=fp16_wave_capture::tests; ignored=(); binary=diagnostics ;;
    *) exit 2 ;;
esac
export FP16_RUNTIME_FIXTURES="$study/authored-fixtures" FP16_RUNTIME_PCI="$pci"
export WINEPREFIX="${FP16_TEST_PREFIX:-$study/../heap/prefix}"
export VK_DRIVER_FILES="${FP16_TEST_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export FP16_RUNTIME_PCI="$pci" LARP_FP16_WAVE_CAPTURE=1 LARP_SHADER_REPLACE=0
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_SHADER_CACHE=0 VKD3D_DEBUG=info
unset DISPLAY WAYLAND_DISPLAY LARP_TIMING LARP_SHADER_SAVE LARP_PIPELINE_WAIT_MS
out="$study/results/$adapter-$mode"
mkdir -p "$out"
export DXVK_LOG_PATH="$out"
cd "$out"
wine="${FP16_TEST_WINE:-$HOME/.local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine}"
timeout 45s "$wine" "$(cat "$study/exe-$binary.txt")" "$label" "${ignored[@]}" --nocapture --test-threads=1 \
    > "$out/run.log" 2>&1
rg '^DEVICE|^WINDOW|^SYNC|^LATE|^WRAP|test result: ok\. [1-9]' "$out/run.log"
