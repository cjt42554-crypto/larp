#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail

fixture="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
workspace="$(dirname -- "$fixture")"
label="${1:?usage: run.sh LABEL amd|nv MASK 32|64 physical|emit}"
device="${2:?GPU name}"
mask="${3:?LARP_HOST_FLOAT option}"
wave="${4:?guest wave width}"
kind="${5:?physical or emit}"
wine_bin="${MED3_WINE:-$HOME/.local/share/gta6-test/GE-Proton11-16-x86_64/files/bin/wine}"

export WINEPREFIX="${MED3_WINEPREFIX:-$workspace/pipeline/code-review/tooling/prefix-hardware}"
export WINEDEBUG=-all WINEDLLOVERRIDES='d3d12,d3d12core,dxgi=n;mscoree=d;mshtml=d'
export LARP_HOST_FLOAT="$mask" MED3_PROBE_FLOAT="$mask" MED3_PROBE_DIR=. MED3_PROBE_WAVE="$wave"
export MED3_PROBE_OUTPUT="$device-$mask-$wave-$kind"
unset DISPLAY WAYLAND_DISPLAY MED3_COMPILE_ONLY
case "$device" in
    amd)
        export MED3_PROBE_PCI=1002:13c0
        export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/radeon_icd.json
        ;;
    nv)
        export MED3_PROBE_PCI=10de:2d59
        export VK_DRIVER_FILES=/usr/share/vulkan/icd.d/nvidia_icd.json
        ;;
    *) exit 2 ;;
esac

if [[ "$kind" == emit ]]; then
    export MED3_COMPILE_ONLY=1 VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json
elif [[ "$kind" != physical ]]; then
    exit 2
fi

cd "$fixture/runs/$label"
timeout 45s "$wine_bin" ./probe.exe --ignored --nocapture --test-threads=1 probe_med3_modes \
    2>&1 | tee "$MED3_PROBE_OUTPUT.log"
