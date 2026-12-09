#!/usr/bin/env bash
set -euo pipefail

wine="$(realpath "${1:?usage: run-ge.sh GE_WINE TEST_EXE MODE OUTPUT}")"
exe="$(realpath "${2:?built unit test executable}")"
input="$(realpath "${3:?matched native input TSV}")"
out="$(realpath -m "${4:?readback directory}")"
: "${WINEPREFIX:?scratch Wine prefix from prepare-ge.sh}"
: "${MIP_ADAPTER:?physical PCI vendor:device}"
: "${VK_DRIVER_FILES:?absolute path to the selected Vulkan ICD file}"
: "${MIP_DXIL_DLL:?absolute path to the Microsoft validator dxil.dll}"
mkdir -p "$out/dump"
export MIP_INPUT="Z:$input"
test_case='emit::buffer_tests::gpu::boundary::compare_native_precision_inputs'
export WINEPREFIX MIP_ADAPTER VK_DRIVER_FILES
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 VKD3D_SHADER_DUMP_PATH="$out/dump"
export MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
validator="$(realpath "$MIP_DXIL_DLL")"
export LARP_DXIL="Z:$validator" MIP_OUTPUT="Z:$out"
unset MIP_CONTROL MIP_EMIT_ONLY
if [[ -n "${MIP_SIGNED_CONTROL:-}" ]]; then
    control="$(realpath "$MIP_SIGNED_CONTROL")"
    export MIP_CONTROL="Z:$control"
fi
cd -- "$out"
"$wine" "$exe" "$test_case" --exact --ignored --nocapture > run.log 2>&1
grep -E 'vkd3d-proton - build:|^ADAPTER |^test result:' run.log
test -s readback.tsv
