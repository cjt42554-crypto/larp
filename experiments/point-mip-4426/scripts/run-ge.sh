#!/usr/bin/env bash
set -euo pipefail

wine="$(realpath "${1:?usage: run-ge.sh GE_WINE TEST_EXE MODE OUTPUT}")"
exe="$(realpath "${2:?built unit test executable}")"
mode="${3:?point, wide-point, or mip-linear}"
out="$(realpath -m "${4:?readback directory}")"
: "${WINEPREFIX:?scratch Wine prefix from prepare-ge.sh}"
: "${MIP_ADAPTER:?physical PCI vendor:device}"
: "${VK_DRIVER_FILES:?absolute path to the selected Vulkan ICD file}"
: "${MIP_DXIL_DLL:?absolute path to the Microsoft validator dxil.dll}"
fixture="$(cd -- "$(dirname -- "$0")/../fixture" && pwd)"
mkdir -p "$out/dump"
case "$mode" in
    point|wide-point)
        args=()
        if [[ "$mode" == wide-point ]]; then args=(--stress); fi
        python3 "$fixture/cases.py" "${args[@]}" --output "$out/inputs.tsv"
        export MIP_INPUT="Z:$out/inputs.tsv"
        test_case='emit::buffer_tests::gpu::mip_samples::sample_mip_matrix'
        ;;
    mip-linear)
        test_case='emit::buffer_tests::gpu::mip_samples::mip_blend::sample_linear_mips'
        ;;
    *) exit 1 ;;
esac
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
test -s readback.tsv || test -s mip-linear.tsv
