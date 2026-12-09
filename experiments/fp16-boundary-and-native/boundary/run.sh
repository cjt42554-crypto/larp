#!/usr/bin/env bash
set -euo pipefail

study="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
mode="${1:?expected emit, readback, or timing}"
adapter="${2:?expected radeon or nvidia}"
label="${3:?expected base, candidate, ordinary, or midpoints}"
scenario="${4:-plain}"
case "$adapter" in
    radeon) wave=64 pci=13c0 ;;
    nvidia) wave=32 pci=2d59 ;;
    *) exit 2 ;;
esac
wine="${HALF_BOUNDARY_WINE:-wine}"
export WINEPREFIX="${HALF_BOUNDARY_PREFIX:?set the D3D12-capable Wine prefix}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VK_DRIVER_FILES="${HALF_BOUNDARY_ICD:-/usr/share/vulkan/icd.d/${adapter}_icd.json}"
export DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
export VKD3D_DEBUG=info VKD3D_SHADER_CACHE=0 MESA_SHADER_CACHE_DISABLE=true
export HALF_BOUNDARY_WAVE="$wave" HALF_TIMING_WAVE="$wave" HALF_BOUNDARY_PCI_DEVICE="$pci"
unset DISPLAY WAYLAND_DISPLAY HALF_BOUNDARY_CLAMP HALF_BOUNDARY_OMOD HALF_BOUNDARY_CHARACTERIZE_BASE
unset VKD3D_SHADER_DUMP_PATH VKD3D_CONFIG LARP_HOST_MAX_WAVE LARP_SHADER_OPT
case "$scenario" in
    plain) export HALF_BOUNDARY_CASES=fma-cases.txt ;;
    half-clamp)
        export HALF_BOUNDARY_CASES=half-clamp.txt
        export HALF_BOUNDARY_OMOD=3 HALF_BOUNDARY_CLAMP=1
        ;;
    *) exit 2 ;;
esac
cd "$study"
case "$mode" in
    emit)
        case "$label" in base|candidate) ;; *) exit 2 ;; esac
        export HALF_BOUNDARY_OUTPUT="emit/$adapter/$label/$scenario"
        export HALF_TIMING_OUTPUT="emit/$adapter/$label/timing"
        mkdir -p -- "$HALF_BOUNDARY_OUTPUT" "$HALF_TIMING_OUTPUT"
        exe="$(cat "exe-$label.txt")"
        timeout 40s "$wine" "$exe" emit_physical_wave_half_dxil --ignored --nocapture --test-threads=1 > "$HALF_BOUNDARY_OUTPUT/log.txt" 2>&1
        if [[ "$scenario" == plain ]]; then
            timeout 40s "$wine" "$exe" emit_packed_timing --ignored --nocapture --test-threads=1 > "$HALF_TIMING_OUTPUT/log.txt" 2>&1
        fi
        rg 'test result:' "$HALF_BOUNDARY_OUTPUT/log.txt"
        ;;
    readback)
        case "$label" in base|candidate) ;; *) exit 2 ;; esac
        export HALF_BOUNDARY_OUTPUT="results/$adapter/$label/$scenario"
        mkdir -p -- "$HALF_BOUNDARY_OUTPUT/spirv"
        export DXVK_LOG_PATH="$study/$HALF_BOUNDARY_OUTPUT"
        export VKD3D_SHADER_CACHE_PATH="Z:$DXVK_LOG_PATH"
        export VKD3D_SHADER_DUMP_PATH="$DXVK_LOG_PATH/spirv"
        exe="$(cat "exe-$label.txt")"
        timeout 75s "$wine" "$exe" physical_wave_half_fma --ignored --nocapture --test-threads=1 > "$HALF_BOUNDARY_OUTPUT/log.txt" 2>&1
        rg 'pci=|wave_min|lane-control|arithm|test result:' "$HALF_BOUNDARY_OUTPUT/log.txt"
        ;;
    timing)
        case "$label" in ordinary|midpoints) ;; *) exit 2 ;; esac
        export HALF_TIMING_OUTPUT="results/$adapter/timing-$label"
        if [[ "${HALF_BOUNDARY_DIAGNOSTIC:-0}" == 1 ]]; then
            export HALF_TIMING_OUTPUT="$HALF_TIMING_OUTPUT-trace"
        fi
        export HALF_TIMING_INPUT="$(awk -F '\t' -v label="$label" '$1==label {print $3; exit}' timing-occupancy.tsv)"
        export HALF_TIMING_BASE="emit/$adapter/base/timing" HALF_TIMING_PATCH="emit/$adapter/candidate/timing"
        export HALF_TIMING_EXPECTED="oracle/$label"
        export HALF_TIMING_GROUPS="${HALF_BOUNDARY_GROUPS:-$((32768 / wave))}"
        export HALF_TIMING_FIRST="${HALF_BOUNDARY_FIRST:-0}"
        mkdir -p -- "$HALF_TIMING_OUTPUT"
        export DXVK_LOG_PATH="$study/$HALF_TIMING_OUTPUT"
        export VKD3D_SHADER_CACHE_PATH="Z:$DXVK_LOG_PATH"
        if [[ "${HALF_BOUNDARY_DIAGNOSTIC:-0}" == 1 ]]; then
            mkdir -p -- "$DXVK_LOG_PATH/spirv"
            export VKD3D_SHADER_DUMP_PATH="$DXVK_LOG_PATH/spirv"
            if [[ "$adapter" == radeon ]]; then
                export RADV_DEBUG=shaders
            fi
        fi
        exe="$(cat exe-base.txt)"
        timeout 65s "$wine" "$exe" time_packed_pairs --ignored --nocapture --test-threads=1 > "$HALF_TIMING_OUTPUT/log.txt" 2>&1
        rg 'DEVICE |RESULT |test result:' "$HALF_TIMING_OUTPUT/log.txt"
        ;;
    *) exit 2 ;;
esac
