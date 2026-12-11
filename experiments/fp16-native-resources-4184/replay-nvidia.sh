#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

compiler="$(realpath "${1:?usage: replay-nvidia.sh PSO_COMPILER ORIGINAL_NVIDIA_EMIT_DIR FOSSILIZE_CMAKE_BUILD OUTPUT_DIR}")"
original="$(realpath "${2:?set the directory containing base/timing and candidate/timing}")"
fossilize="$(realpath "${3:?set the Fossilize build directory}")"
mkdir -p -- "${4:?set a fresh output directory}"
output="$(realpath -- "$4")"
wine="${STATS_WINE:-wine}"
export WINEPREFIX="${STATS_PREFIX:?set a prepared D3D12 Wine prefix}"
export VK_DRIVER_FILES="${STATS_NV_ICD:?set the NVIDIA ICD JSON}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export VKD3D_DEBUG=info DXVK_CONFIG='dxgi.hideNvidiaGpu = False'
unset DISPLAY WAYLAND_DISPLAY VK_ICD_FILENAMES VKD3D_CONFIG

for shape in dependent independent; do
    for path in base candidate; do
        dxil="$original/$path/timing/$shape.dxil"
        cd "$output"
        dir="$shape-$path"
        mkdir -p -- "$dir/dump" "$dir/archive-spirv"
        cd "$dir"
        (
            export VK_LAYER_PATH="$fossilize/layer" VK_INSTANCE_LAYERS=VK_LAYER_fossilize FOSSILIZE=1
            export FOSSILIZE_DUMP_PATH="$PWD/fossil" VKD3D_SHADER_DUMP_PATH="$PWD/dump"
            export VKD3D_SHADER_CACHE_PATH="Z:$PWD" DXVK_LOG_PATH="$PWD"
            timeout 45s "$wine" "$compiler" "Z:$dxil" 10de 2d59 > compile.log 2>&1
        )
        grep -E 'ADAPTER |PSO_READY ' compile.log
        unset VK_LAYER_PATH VK_INSTANCE_LAYERS FOSSILIZE
        shopt -s nullglob
        archives=(*.foz)
        if (( ${#archives[@]} != 1 )); then
            printf '%s\n' 'Expected one Fossilize archive per compilation.' >&2
            exit 1
        fi
        timeout 45s "$fossilize/cli/fossilize-replay" --enable-pipeline-stats pipeline-stats.csv --num-threads 1 \
            "${archives[0]}" > replay.log 2>&1
        "$fossilize/cli/fossilize-disasm" --target asm --dump-compute-spirv --output archive-spirv \
            "${archives[0]}" > archive-extract.log 2>&1
    done
done
