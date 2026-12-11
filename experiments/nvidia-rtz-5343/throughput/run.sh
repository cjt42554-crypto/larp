#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

mode="${1:?set emit, audit, or time}"
gpu="${2:?set nvidia or radeon}"
guest="${3:?set guest wave 32 or 64}"
case "$mode" in emit|audit|time) ;; *) exit 2 ;; esac
case "$gpu" in nvidia|radeon) ;; *) exit 2 ;; esac
case "$guest" in 32|64) ;; *) exit 2 ;; esac
work="$(cd -- "${RTZ_WORK_DIR:?set the prepared work directory}" && pwd)"
wine="$(realpath -e -- "$(command -v -- "${RTZ_WINE:-wine}")")"
dxc="${RTZ_DXC:-dxc}"
dxv="${RTZ_DXV:-dxv}"
dxil="$(realpath -e -- "${RTZ_DXIL_DLL:?set the Windows dxil.dll path}")"
prefix="$(realpath -e -- "${RTZ_WINE_PREFIX:?set the preconfigured Wine prefix for the selected device}")"
icd="$(realpath -e -- "${RTZ_VK_ICD:?set the Vulkan ICD JSON path for the selected GPU}")"
windows_path() { printf 'Z:%s\n' "${1//\//\\}"; }

test -d "$prefix/drive_c"
test -r "$dxil"
test -r "$icd"
export WINEPREFIX="$prefix" VK_DRIVER_FILES="$icd"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False' VKD3D_DEBUG=info
export MESA_SHADER_CACHE_DISABLE=true __GL_SHADER_DISK_CACHE=0
export LARP_DXIL="$(windows_path "$dxil")"
export RTZ_BENCH_GPU="$gpu" RTZ_BENCH_GUEST_WAVE="$guest" RTZ_BENCH_GUEST="$(windows_path "$work/guest")"
unset DISPLAY WAYLAND_DISPLAY LARP_WARP LARP_D3D12_DEBUG LARP_F16_RTZ_NATIVE LARP_FP16_FULL LARP_SHADER_OPT
unset LARP_HOST_FLOAT LARP_HOST_MAX_WAVE VK_ICD_FILENAMES VK_ADD_DRIVER_FILES RADV_DEBUG RADV_PERFTEST
unset VKD3D_CONFIG VKD3D_SHADER_OVERRIDE VKD3D_SHADER_DUMP_PATH RTZ_BENCH_MEASURE

invoke() {
    local test="$1" output="$2"
    mkdir -p "$output"
    export RTZ_BENCH_OUTPUT="$(windows_path "$output")" DXVK_LOG_PATH="$output"
    local exe
    exe="$(cat "$work/exe-head.path")"
    if ! (cd "$output" && timeout --kill-after=5s 120s "$wine" "$exe" --test-threads=1 \
        --exact "emit::buffer_tests::gpu::rtz_wave::$test" --ignored --nocapture) > "$output/device.log" 2>&1; then
        tail -n 35 "$output/device.log" >&2
        return 1
    fi
    rg '^DEVICE |^EMIT |^test result:|^test .* DEVICE ' "$output/device.log"
}

emit="$work/emit/$gpu/$guest"
case "$mode" in
    emit)
        for setting in off on; do (
            if [[ "$setting" == on ]]; then export LARP_F16_RTZ_NATIVE=1; fi
            invoke emit_rtz_wave "$emit/$setting"
            for operation in packed scalar; do
                for kind in timing audit; do
                    stem="$emit/$setting/$operation-$kind"
                    "$dxv" "$stem.dxil" > "$stem.dxv.log" 2>&1
                    "$dxc" -dumpbin "$stem.dxil" > "$stem.dxil.txt"
                    cmp "$emit/off/$operation-$kind.bindings" "$stem.bindings"
                done
            done
        ); done
        ;;
    audit|time)
        export RTZ_BENCH_EMIT="$(windows_path "$emit")"
        out="$work/capture/$gpu/$guest/$mode"
        mkdir -p "$out"
        if [[ "$mode" == time ]]; then
            export RTZ_BENCH_MEASURE=1
        else
            mkdir -p "$out/shader-dumps"
            export VKD3D_SHADER_DUMP_PATH="$out/shader-dumps"
            if [[ "$gpu" == radeon ]]; then
                export RADV_DEBUG=shaderstats,cs,nir,asm,nocache
            fi
        fi
        invoke replay_rtz_wave "$out"
        ;;
esac
