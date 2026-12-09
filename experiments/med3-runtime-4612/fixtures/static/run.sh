#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exe="$(realpath "${1:?pass the built Rust test executable}")"
out="$(realpath -m "${2:?pass a new output directory}")"
mkdir "$out"
export MED3_PROBE_DIR="$here" MED3_COMPILE_ONLY=1
for wave in 32 64; do
    for setting in 'radeon-0 1002:13c0 0' 'nvidia-0 10de:2d59 0' 'nvidia-4 10de:2d59 4'; do
        read -r label pci float <<< "$setting"
        output="$out/compile$wave/$label"
        mkdir -p "$output"
        (
            cd "$output"
            export MED3_PROBE_OUTPUT="$output" MED3_PROBE_PCI="$pci" MED3_PROBE_FLOAT="$float" LARP_HOST_FLOAT="$float" MED3_PROBE_WAVE="$wave"
            "${MED3_WINE:-wine}" "$exe" --ignored --exact --nocapture --test-threads=1 \
                emit::buffer_tests::gpu::med3_mode_probe::probe_med3_modes > console.log 2>&1
        )
    done
done
