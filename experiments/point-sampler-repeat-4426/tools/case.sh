#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

scratch="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?set emit, signed-check, check or time}"
driver="${2:?set radeon or nvidia}"
case "$driver" in radeon|nvidia) ;; *) exit 2 ;; esac
wine="${MIP_WINE:-wine}"
export WINEPREFIX="$(realpath -e "${MIP_WINEPREFIX:?set the provisioned Wine prefix}")"
if [[ "$mode" == emit ]]; then
    export VK_DRIVER_FILES="$scratch/no-physical-icd.json"
else
    export VK_DRIVER_FILES="$(realpath -e "${MIP_VULKAN_ICD:?set the Vulkan ICD JSON for this adapter}")"
fi
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }

export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
if [[ -n "${MIP_WINDOWS_DXIL:-}" ]]; then
    export LARP_DXIL="$(windows_path "$(realpath -e "$MIP_WINDOWS_DXIL")")"
fi
export MIP_TIMING_GPU="$driver" MIP_TIMING_GUEST="$(windows_path "$scratch/guest")"
unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_D3D12_DEBUG LARP_HOST_FLOAT LARP_HOST_MAX_WAVE LARP_SHADER_OPT
unset VK_ICD_FILENAMES VK_ADD_DRIVER_FILES RADV_DEBUG VKD3D_CONFIG MIP_TIMING_MEASURE VKD3D_SHADER_DUMP_PATH VKD3D_SHADER_OVERRIDE

invoke() {
    local role="$1" test="$2" output="$3" logfile="$4"
    mkdir -p "$output"
    export MIP_TIMING_OUTPUT="$(windows_path "$output")" DXVK_LOG_PATH="$output"
    local exe
    exe="$(cat "$scratch/exe-$role.path")"
    if ! timeout --kill-after=5s 150s "$wine" "$exe" --test-threads=1 --exact "emit::buffer_tests::gpu::$test" --ignored --nocapture > "$output/$logfile" 2>&1; then
        tail -35 "$output/$logfile"
        return 1
    fi
    rg 'readback width=|test result:|adapter=' "$output/$logfile"
}

output="$scratch/capture/$driver"
case "$mode" in
    emit)
        for role in signed hybrid; do
            invoke "$role" mip_timing::emit_mip_timing "$output/$role" emit.log
            for taps in 1 4; do
                stem="$output/$role/tap$taps"
                "${MIP_DXV:-dxv}" "$stem.dxil" > "$stem.dxv.log" 2>&1
                "${MIP_DXC:-dxc}" -dumpbin "$stem.dxil" > "$stem.dxil.txt"
                calls="$(rg -c '^  .* call .*@dx.op.sampleLevel.f32\(' "$stem.dxil.txt")"
                [[ "$calls" == "$taps" ]]
            done
        done
        for taps in 1 4; do
            cmp "$output/signed/tap$taps.bindings" "$output/hybrid/tap$taps.bindings"
        done
        ;;
    signed-check)
        for role in signed hybrid; do
            invoke "$role" mip_hybrid_check::signed_address_modes_preserve_the_selected_cell "$output/address-$role" check.log
        done
        cmp "$output/address-signed/signed.tsv" "$output/address-hybrid/signed.tsv"
        ;;
    check) invoke signed mip_timing::check_or_time_mip_pairs "$output" check.log ;;
    time)
        export MIP_TIMING_MEASURE=1
        invoke signed mip_timing::check_or_time_mip_pairs "$output" time.log
        test -s "$output/pairs.tsv"
        ;;
    *) exit 2 ;;
esac
