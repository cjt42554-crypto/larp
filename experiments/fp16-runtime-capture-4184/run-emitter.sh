#!/usr/bin/env bash
set -euo pipefail
study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
width="${1:?expected 32 or 64}"
mode="${2:?expected gpu, emit, or cpu}"
case "$width" in
    32) adapter=nvidia; pci=2d59 ;;
    64) adapter=radeon; pci=13c0 ;;
    *) exit 2 ;;
esac
case "$mode" in
    gpu) test=read_fp16_wave_fixture; ignored=(--ignored) ;;
    emit) test=emit_fp16_wave_fixture; ignored=(--ignored) ;;
    cpu) test=fp16_wave_probe::tests; ignored=() ;;
    *) exit 2 ;;
esac
export FP16_EMITTER_WIDTH="$width" FP16_EMITTER_PCI="${FP16_EMITTER_PCI:-$pci}"
export FP16_EMITTER_OUTPUT="$study/results/emitter-$width-$mode"
export FP16_APPEND_READBACK="${FP16_APPEND_READBACK:-$study/append-readbacks/diagnostics-$width-gpu}"
export WINEPREFIX="${FP16_TEST_PREFIX:-$study/../heap/prefix}"
export VK_DRIVER_FILES="${FP16_TEST_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_SHADER_CACHE=0 VKD3D_DEBUG=info
unset DISPLAY WAYLAND_DISPLAY VKD3D_CONFIG VKD3D_SHADER_DUMP_PATH LARP_HOST_MAX_WAVE LARP_SHADER_OPT
mkdir -p "$FP16_EMITTER_OUTPUT"
export DXVK_LOG_PATH="$FP16_EMITTER_OUTPUT"
cd "$FP16_EMITTER_OUTPUT"
wine="${FP16_TEST_WINE:-$HOME/.local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine}"
timeout 45s "$wine" "$(cat "$study/exe-emitter-witness.txt")" "$test" "${ignored[@]}" --nocapture --test-threads=1 \
    > "$FP16_EMITTER_OUTPUT/run.log" 2>&1
rg '^DEVICE|^CAPTURE|^test .*\.\.\.|test result: ok\. [1-9]' "$FP16_EMITTER_OUTPUT/run.log"
